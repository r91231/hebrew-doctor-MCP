"""Tests for server.py: the tools as Claude calls them, through the MCP server.

The tools are called with server.call_tool(), exactly as Claude Desktop calls them,
so the error wrapper and the conversion of results to JSON are tested too.
"""

import asyncio
import json
import zipfile
from pathlib import Path

import pyperclip
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from hebrew_doctor.server import MAX_ITEMS, server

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


def call(name: str, **arguments):
    """Call a tool through the server and return its answer as Python data."""
    result = asyncio.run(server.call_tool(name, arguments))
    texts = [block.text for block in result.content]
    if len(texts) == 1:
        return json.loads(texts[0])
    return [json.loads(t) for t in texts]


def snapshot(folder: Path) -> dict[str, bytes | None]:
    """Every path under a folder with its content (None for folders)."""
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in sorted(folder.rglob("*"))
    }


# ---------- what Claude sees ----------


def test_all_tools_are_listed_with_descriptions():
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert set(tools) == ALL_TOOLS
    for tool in tools.values():
        assert tool.description and len(tool.description) > 40


def test_changing_tools_preview_by_default():
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    for name in CHANGING_TOOLS:
        assert tools[name].input_schema["properties"]["dry_run"]["default"] is True, name


def test_read_only_tools_are_marked():
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert tools["scan_folder"].annotations.read_only_hint
    assert tools["list_operations"].annotations.read_only_hint


# ---------- safety ----------


def test_dry_run_changes_nothing(workspace, make_zip):
    (workspace / "list.csv").write_bytes(LEGACY_CSV)
    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    (workspace / "rev.txt").write_text("םולש םלוע\n", encoding="utf-8")
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"x"}, "cp862")
    before = snapshot(workspace)

    call("fix_encoding", path=str(workspace))
    call("fix_filenames", path=str(workspace))
    call("fix_reversed", path=str(workspace / "rev.txt"))
    call("restore_names_from_zip", folder=str(workspace), zip_path=str(zip_path))
    call("extract_zip_hebrew", zip_path=str(zip_path), dest=str(workspace / "out"))
    call("rename_path", path=str(workspace / "list.csv"), new_name="רשימה.csv")

    assert snapshot(workspace) == before
    assert call("list_operations") == []


def test_path_outside_allowed_folders_is_refused(tmp_path):
    outside = tmp_path / "outside.csv"
    outside.write_bytes(LEGACY_CSV)
    with pytest.raises(ToolError, match="outside the allowed folders"):
        call("fix_encoding", path=str(outside), dry_run=False)
    assert outside.read_bytes() == LEGACY_CSV


def test_rename_with_folders_in_the_name_is_refused(workspace):
    (workspace / "a.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ToolError, match="without folders"):
        call("rename_path", path=str(workspace / "a.txt"), new_name="../b.txt", dry_run=False)


# ---------- full cycles ----------


def test_fix_encoding_then_undo(workspace):
    f = workspace / "list.csv"
    f.write_bytes(LEGACY_CSV)

    preview = call("fix_encoding", path=str(f))
    assert preview["to_fix"]["items"][0]["after"] == "שלום,עולם"

    done = call("fix_encoding", path=str(f), dry_run=False)
    assert f.read_bytes().startswith(b"\xef\xbb\xbf")  # CSV gets a BOM for Excel
    assert f.read_bytes()[3:].decode("utf-8") == "שלום,עולם\r\nתודה,רבה\r\n"

    ops = call("list_operations")
    ops = ops if isinstance(ops, list) else [ops]
    assert ops[0]["op_id"] == done["op_id"]

    report = call("undo", op_id=done["op_id"])
    assert len(report["restored"]) == 1
    assert f.read_bytes() == LEGACY_CSV


def test_fix_reversed_file(workspace):
    f = workspace / "rev.txt"
    original = "םולש םלוע\r\nEnglish\r\n".encode("utf-8")  # bytes: write_text would add extra \r on Windows
    f.write_bytes(original)
    result = call("fix_reversed", path=str(f), dry_run=False)
    assert f.read_bytes().decode("utf-8") == "עולם שלום\r\nEnglish\r\n"
    call("undo", op_id=result["op_id"])
    assert f.read_bytes() == original


def test_fix_reversed_on_a_file_that_is_not_utf8(workspace):
    f = workspace / "old.txt"
    f.write_bytes("םולש".encode("cp1255"))
    with pytest.raises(ToolError, match="fix_encoding"):
        call("fix_reversed", path=str(f))


def test_restore_names_from_zip_finds_the_zip(workspace, make_zip):
    make_zip(workspace / "a.zip", {"שלום.txt": b"hello"}, "cp862")
    lost = workspace / "lost"
    lost.mkdir()
    (lost / "____.txt").write_bytes(b"hello")

    result = call("restore_names_from_zip", folder=str(lost), dry_run=False)
    assert Path(result["zip"]).name == "a.zip"
    assert [p.name for p in lost.iterdir()] == ["שלום.txt"]


def test_restore_names_without_a_zip_gives_instructions(workspace):
    lost = workspace / "lost"
    lost.mkdir()
    (lost / "____.txt").write_bytes(b"hello")
    result = call("restore_names_from_zip", folder=str(lost))
    assert result["found_zip"] is None
    assert "rename_path" in result["message"]


def test_extract_zip_hebrew_then_undo(workspace, make_zip):
    zip_path = make_zip(workspace / "a.zip", {"דוחות/סיכום.txt": b"x"}, "cp1255")
    dest = workspace / "out"
    result = call("extract_zip_hebrew", zip_path=str(zip_path), dest=str(dest), dry_run=False)
    assert (dest / "דוחות" / "סיכום.txt").exists()
    call("undo", op_id=result["op_id"])
    assert not dest.exists()


# ---------- text and clipboard ----------


def test_fix_layout_with_clipboard(monkeypatch):
    store = {"text": "akuo nv akunl"}
    monkeypatch.setattr(pyperclip, "paste", lambda: store["text"])
    monkeypatch.setattr(pyperclip, "copy", lambda text: store.update(text=text))

    result = call("fix_layout", use_clipboard=True, write_clipboard=True)
    assert result["text"] == "שלום מה שלומך"
    assert result["written_to_clipboard"] is True
    assert store["text"] == "שלום מה שלומך"


def test_fix_layout_needs_some_text():
    with pytest.raises(ToolError, match="Nothing to fix"):
        call("fix_layout")


def test_fix_reversed_text():
    assert call("fix_reversed", text="?ךמולש המ ,םולש")["text"] == "שלום, מה שלומך?"


# ---------- scanning and long answers ----------


def test_scan_folder_reports_every_kind_of_problem(workspace):
    (workspace / "list.csv").write_bytes(LEGACY_CSV)
    (workspace / "rev.txt").write_text("םולש םלוע\n", encoding="utf-8")
    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    before = snapshot(workspace)

    report = call("scan_folder", path=str(workspace))
    assert report["encoding_problems"]["total"] == 1
    assert report["reversed_text"]["total"] == 1
    assert report["broken_names"]["items"][0]["new_name"] == "שלום.txt"
    assert snapshot(workspace) == before


def test_scan_folder_reports_underscore_names_as_lost(workspace):
    (workspace / "____.txt").write_text("x", encoding="utf-8")
    (workspace / "my_file.txt").write_text("x", encoding="utf-8")
    report = call("scan_folder", path=str(workspace))
    assert [Path(i["path"]).name for i in report["lost_names"]["items"]] == ["____.txt"]


def test_journal_description_counts_what_really_happened(workspace, monkeypatch):
    from hebrew_doctor import journal

    (workspace / "Öîàì.txt").write_text("x", encoding="utf-8")
    (workspace / "ÄÇåÅ.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(journal, "RETRY_DELAYS", ())
    real_rename = journal.os.rename

    def one_is_locked(src, dst):
        if Path(src).name == "ÄÇåÅ.txt":
            raise PermissionError("[WinError 32] The file is being used by another process")
        real_rename(src, dst)

    monkeypatch.setattr(journal.os, "rename", one_is_locked)
    result = call("fix_filenames", path=str(workspace), dry_run=False)
    assert len(result["failed"]) == 1

    ops = call("list_operations")
    ops = ops if isinstance(ops, list) else [ops]
    assert "(1 of 2 names)" in ops[0]["description"]


def test_long_lists_are_cut(workspace):
    for i in range(MAX_ITEMS + 10):
        (workspace / f"Öîàì {i}.txt").write_text("x", encoding="utf-8")
    result = call("fix_filenames", path=str(workspace))
    assert result["renames"]["total"] == MAX_ITEMS + 10
    assert len(result["renames"]["items"]) == MAX_ITEMS
    assert "Showing the first" in result["renames"]["note"]
