"""The tools as Claude calls them, through the MCP server, on real files in a temporary folder.

The tools are called with server.call_tool(), exactly as Claude Desktop calls them, so
the input validation, the envelope, the size limit and the conversion to JSON are tested
too. Only the clipboard (and the settings) are fakes; this is the proof that the layers
work together.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent
from pytest_mock import MockerFixture

from hebrew_doctor.config import Settings
from hebrew_doctor.main import server
from hebrew_doctor.models.response import RESPONSE_KEYS

from ..conftest import MakeZip

CHANGING_TOOLS = {
    "fix_encoding",
    "fix_reversed",
    "fix_filenames",
    "restore_names_from_zip",
    "extract_zip_hebrew",
    "rename_path",
}
ALL_TOOLS = CHANGING_TOOLS | {"scan_folder", "fix_layout", "list_operations", "undo"}

LEGACY_CSV = "שלום,עולם\r\nתודה,רבה\r\n".encode("cp1255")


def call(name: str, **arguments: Any) -> dict[str, Any]:
    """Call a tool through the server and return its whole answer (the envelope) as Python data."""
    result = asyncio.run(server.call_tool(name, arguments))
    assert isinstance(result, CallToolResult)
    texts = [block.text for block in result.content if isinstance(block, TextContent)]
    assert len(texts) == 1
    answer: dict[str, Any] = json.loads(texts[0])
    assert answer == result.structured_content  # the text and the structured content agree
    assert result.is_error is (not answer["success"])
    return answer


def call_ok(name: str, **arguments: Any) -> dict[str, Any]:
    """Call a tool that should succeed, and return its data."""
    answer = call(name, **arguments)
    assert answer["success"], answer
    data: dict[str, Any] = answer["data"]
    return data


def snapshot(folder: Path) -> dict[str, bytes | None]:
    """Every path under a folder with its content (None for folders)."""
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in sorted(folder.rglob("*"))
    }


# ---------- what Claude sees ----------


def test_all_tools_are_listed_with_descriptions() -> None:
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert set(tools) == ALL_TOOLS
    for tool in tools.values():
        assert tool.description and len(tool.description) > 40


def test_every_tool_publishes_the_envelope_as_output_schema() -> None:
    for tool in asyncio.run(server.list_tools()):
        assert tool.output_schema is not None, tool.name
        assert set(RESPONSE_KEYS) <= set(tool.output_schema["properties"]), tool.name


def test_changing_tools_preview_by_default() -> None:
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    for name in CHANGING_TOOLS:
        assert tools[name].input_schema["properties"]["dry_run"]["default"] is True, name


def test_read_only_tools_are_marked() -> None:
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    for name in ("scan_folder", "list_operations"):
        annotations = tools[name].annotations
        assert annotations is not None and annotations.read_only_hint


# ---------- the envelope ----------


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("fix_layout", {"text": "akuo"}),  # success
        ("fix_layout", {"text": "שלום"}),  # no_changes
        ("fix_layout", {}),  # error
        ("list_operations", {}),
        ("undo", {"op_id": "nope"}),
    ],
)
def test_every_answer_has_the_same_keys(name: str, arguments: dict[str, Any]) -> None:
    assert tuple(call(name, **arguments)) == RESPONSE_KEYS


def test_statuses(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(LEGACY_CSV)
    assert call("fix_encoding", path=str(f))["status"] == "preview"
    assert call("fix_encoding", path=str(f), dry_run=False)["status"] == "success"
    assert call("fix_encoding", path=str(f))["status"] == "no_changes"


# ---------- safety ----------


def test_dry_run_changes_nothing(workspace: Path, make_zip: MakeZip) -> None:
    (workspace / "list.csv").write_bytes(LEGACY_CSV)
    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    (workspace / "rev.txt").write_text("םולש םלוע\n", encoding="utf-8")
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"x"}, "cp862")
    before = snapshot(workspace)

    call_ok("fix_encoding", path=str(workspace))
    call_ok("fix_filenames", path=str(workspace))
    call_ok("fix_reversed", path=str(workspace / "rev.txt"))
    call_ok("restore_names_from_zip", folder=str(workspace), zip_path=str(zip_path))
    call_ok("extract_zip_hebrew", zip_path=str(zip_path), dest=str(workspace / "out"))
    call_ok("rename_path", path=str(workspace / "list.csv"), new_name="רשימה.csv")

    assert snapshot(workspace) == before
    assert call_ok("list_operations")["operations"]["total"] == 0


def test_path_outside_allowed_folders_is_refused(tmp_path: Path, workspace: Path) -> None:
    outside = tmp_path / "outside.csv"
    outside.write_bytes(LEGACY_CSV)
    answer = call("fix_encoding", path=str(outside), dry_run=False)
    assert answer["success"] is False
    assert answer["error"]["code"] == "outside_allowed"
    assert "outside the allowed folders" in answer["error"]["message"]
    assert str(workspace.resolve()) in answer["error"]["hint"]
    assert outside.read_bytes() == LEGACY_CSV


def test_rename_with_folders_in_the_name_is_refused(workspace: Path) -> None:
    (workspace / "a.txt").write_text("x", encoding="utf-8")
    answer = call("rename_path", path=str(workspace / "a.txt"), new_name="../b.txt", dry_run=False)
    assert answer["error"]["code"] == "invalid_input"
    assert answer["error"]["details"][0]["field"] == "new_name"
    assert "without folders" in answer["error"]["message"]


# ---------- full cycles ----------


def test_fix_encoding_then_undo(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(LEGACY_CSV)

    preview = call_ok("fix_encoding", path=str(f))
    assert preview["to_fix"]["items"][0]["after"] == "שלום,עולם"

    done = call_ok("fix_encoding", path=str(f), dry_run=False)
    assert f.read_bytes().startswith(b"\xef\xbb\xbf")  # CSV gets a BOM for Excel
    assert f.read_bytes()[3:].decode("utf-8") == "שלום,עולם\r\nתודה,רבה\r\n"

    ops = call_ok("list_operations")["operations"]["items"]
    assert ops[0]["op_id"] == done["op_id"]

    report = call_ok("undo", op_id=done["op_id"])
    assert report["restored"]["total"] == 1
    assert f.read_bytes() == LEGACY_CSV


def test_fix_reversed_file(workspace: Path) -> None:
    f = workspace / "rev.txt"
    original = "םולש םלוע\r\nEnglish\r\n".encode("utf-8")  # bytes: write_text would add extra \r on Windows
    f.write_bytes(original)
    result = call_ok("fix_reversed", path=str(f), dry_run=False)
    assert f.read_bytes().decode("utf-8") == "עולם שלום\r\nEnglish\r\n"
    call_ok("undo", op_id=result["op_id"])
    assert f.read_bytes() == original


def test_fix_reversed_on_a_file_that_is_not_utf8(workspace: Path) -> None:
    f = workspace / "old.txt"
    f.write_bytes("םולש".encode("cp1255"))
    answer = call("fix_reversed", path=str(f))
    assert answer["error"]["code"] == "needs_encoding_fix"
    assert "fix_encoding" in answer["error"]["hint"]


def test_restore_names_from_zip_finds_the_zip(workspace: Path, make_zip: MakeZip) -> None:
    make_zip(workspace / "a.zip", {"שלום.txt": b"hello"}, "cp862")
    lost = workspace / "lost"
    lost.mkdir()
    (lost / "____.txt").write_bytes(b"hello")

    result = call_ok("restore_names_from_zip", folder=str(lost), dry_run=False)
    assert Path(result["zip"]).name == "a.zip"
    assert [p.name for p in lost.iterdir()] == ["שלום.txt"]


def test_restore_names_without_a_zip_gives_instructions(workspace: Path) -> None:
    lost = workspace / "lost"
    lost.mkdir()
    (lost / "____.txt").write_bytes(b"hello")
    answer = call("restore_names_from_zip", folder=str(lost))
    assert answer["status"] == "no_changes"
    assert answer["data"]["zip"] is None
    assert "rename_path" in answer["message"]
    assert answer["data"]["lost_names"]["total"] == 1


def test_extract_zip_hebrew_then_undo(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"דוחות/סיכום.txt": b"x"}, "cp1255")
    dest = workspace / "out"
    result = call_ok("extract_zip_hebrew", zip_path=str(zip_path), dest=str(dest), dry_run=False)
    assert (dest / "דוחות" / "סיכום.txt").exists()
    call_ok("undo", op_id=result["op_id"])
    assert not dest.exists()


def test_undo_unknown_id(workspace: Path) -> None:
    answer = call("undo", op_id="20260101-000000-dead")
    assert answer["error"]["code"] == "op_not_found"
    assert "list_operations" in answer["error"]["hint"]


# ---------- text and clipboard ----------


def test_fix_layout_with_clipboard(fake_clipboard: dict[str, str]) -> None:
    fake_clipboard["text"] = "akuo nv akunl"
    result = call_ok("fix_layout", use_clipboard=True, write_clipboard=True)
    assert result["text"] == "שלום מה שלומך"
    assert result["written_to_clipboard"] is True
    assert fake_clipboard["text"] == "שלום מה שלומך"


def test_fix_layout_needs_some_text() -> None:
    answer = call("fix_layout")
    assert answer["error"]["code"] == "invalid_input"
    assert "Nothing to fix" in answer["message"] or "nothing to fix" in answer["message"]


def test_fix_layout_wrong_direction() -> None:
    answer = call("fix_layout", text="akuo", direction="sideways")
    assert answer["error"]["code"] == "invalid_input"
    assert answer["error"]["details"][0]["field"] == "direction"


def test_empty_clipboard_gives_a_hint() -> None:
    answer = call("fix_layout", use_clipboard=True)
    assert answer["error"]["code"] == "clipboard_error"
    assert "'text' argument" in answer["error"]["hint"]


def test_fix_reversed_text() -> None:
    assert call_ok("fix_reversed", text="?ךמולש המ ,םולש")["text"] == "שלום, מה שלומך?"


# ---------- scanning and long answers ----------


def test_scan_folder_reports_every_kind_of_problem(workspace: Path) -> None:
    (workspace / "list.csv").write_bytes(LEGACY_CSV)
    (workspace / "rev.txt").write_text("םולש םלוע\n", encoding="utf-8")
    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    before = snapshot(workspace)

    report = call_ok("scan_folder", path=str(workspace))
    assert report["encoding_problems"]["total"] == 1
    assert report["reversed_text"]["total"] == 1
    assert report["broken_names"]["items"][0]["new_name"] == "שלום.txt"
    assert snapshot(workspace) == before


def test_scan_folder_reports_underscore_names_as_lost(workspace: Path) -> None:
    (workspace / "____.txt").write_text("x", encoding="utf-8")
    (workspace / "my_file.txt").write_text("x", encoding="utf-8")
    report = call_ok("scan_folder", path=str(workspace))
    assert [Path(i["path"]).name for i in report["lost_names"]["items"]] == ["____.txt"]


def test_scan_folder_on_a_file_is_refused(workspace: Path) -> None:
    f = workspace / "a.txt"
    f.write_text("x", encoding="utf-8")
    assert call("scan_folder", path=str(f))["error"]["code"] == "not_a_folder"


def test_journal_description_counts_what_really_happened(workspace: Path, mocker: MockerFixture) -> None:
    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    (workspace / "ÄÇåÅ.txt").write_text("x", encoding="utf-8")
    real_rename = os.rename

    def one_is_locked(src: str, dst: str) -> None:
        if Path(src).name == "ÄÇåÅ.txt":
            raise PermissionError("[WinError 32] The file is being used by another process")
        real_rename(src, dst)

    mocker.patch("hebrew_doctor.utils.fs.os.rename", side_effect=one_is_locked)
    answer = call("fix_filenames", path=str(workspace), dry_run=False)
    assert answer["status"] == "partial" and answer["success"] is True
    assert len(answer["data"]["failed"]) == 1

    ops = call_ok("list_operations")["operations"]["items"]
    assert "(1 of 2 names)" in ops[0]["description"]


def test_long_lists_are_cut(workspace: Path, settings: Settings) -> None:
    for i in range(settings.max_items + 10):
        (workspace / f"Öîàì {i}.txt").write_text("x", encoding="utf-8")
    renames = call_ok("fix_filenames", path=str(workspace))["renames"]
    assert renames["total"] == settings.max_items + 10
    assert len(renames["items"]) == settings.max_items
    assert renames["truncated"] is True
