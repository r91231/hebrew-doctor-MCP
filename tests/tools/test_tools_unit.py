"""Unit tests for the tools layer, with the logic mocked: no disk, only what the tools themselves do.

They check that a dry run never writes, that changes go through the journal, the status
of each outcome, how every kind of error becomes code + message + hint, the size limit
and the time limit.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from pytest_mock import MockerFixture

from hebrew_doctor.config import Settings
from hebrew_doctor.main import server
from hebrew_doctor.models.errors import (
    ClipboardError,
    ExtractError,
    JournalError,
    OperationTimeout,
    SafetyError,
)
from hebrew_doctor.models.results import Diagnosis, EncodingFixResult, EncodingPlan, LayoutResult
from hebrew_doctor.tools import text as text_tool
from hebrew_doctor.tools._framework import error_response

TOOLS = "hebrew_doctor.tools"


def call(name: str, **arguments: Any) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(name, arguments))
    answer: dict[str, Any] = json.loads(result.content[0].text)  # type: ignore[union-attr]
    return answer


@pytest.fixture
def target(mocker: MockerFixture, workspace: Path) -> Path:
    """resolve_allowed is mocked too: the tools layer alone is under test."""
    path = workspace / "list.csv"
    mocker.patch(f"{TOOLS}.encoding.resolve_allowed", return_value=path)
    return path


def a_plan(path: Path, n: int = 1) -> EncodingPlan:
    d = Diagnosis("legacy_cp1255", "cp1255", "high", "ùìåí", "שלום")
    return EncodingPlan(to_fix=[(path.with_name(f"{i}.csv"), d) for i in range(n)])


# ---------- dry run, journal, status ----------


def test_dry_run_never_applies(mocker: MockerFixture, target: Path) -> None:
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", return_value=a_plan(target, 3))
    apply = mocker.patch(f"{TOOLS}.encoding.apply_encoding_fixes")
    answer = call("fix_encoding", path=str(target))
    apply.assert_not_called()
    assert answer["status"] == "preview"
    assert answer["data"]["to_fix"]["total"] == 3


def test_real_run_applies_once(mocker: MockerFixture, target: Path) -> None:
    plan = a_plan(target, 2)
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", return_value=plan)
    apply = mocker.patch(
        f"{TOOLS}.encoding.apply_encoding_fixes",
        return_value=EncodingFixResult(fixed=["a", "b"], op_id="20261215-101500-a1b2"),
    )
    answer = call("fix_encoding", path=str(target), dry_run=False)
    apply.assert_called_once_with(plan)
    assert answer["status"] == "success"
    assert answer["data"]["op_id"] == "20261215-101500-a1b2"


@pytest.mark.parametrize(
    "fixed, failed, status, success",
    [(["a"], ["b: locked"], "partial", True), ([], ["a: locked"], "error", False)],
)
def test_partial_and_failed_runs(
    mocker: MockerFixture, target: Path, fixed: list[str], failed: list[str], status: str, success: bool
) -> None:
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", return_value=a_plan(target, 2))
    mocker.patch(f"{TOOLS}.encoding.apply_encoding_fixes", return_value=EncodingFixResult(fixed=fixed, failed=failed))
    answer = call("fix_encoding", path=str(target), dry_run=False)
    assert (answer["status"], answer["success"]) == (status, success)
    assert answer["data"]["failed"] == failed  # what failed is reported even on an error


def test_nothing_to_fix(mocker: MockerFixture, target: Path) -> None:
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", return_value=EncodingPlan())
    apply = mocker.patch(f"{TOOLS}.encoding.apply_encoding_fixes")
    assert call("fix_encoding", path=str(target), dry_run=False)["status"] == "no_changes"
    apply.assert_not_called()


def test_the_real_apply_always_commits_the_journal(mocker: MockerFixture, workspace: Path) -> None:
    """Through the real logic, with the journal mocked: commit even when writing fails."""
    from hebrew_doctor.logic import encoding as logic

    f = workspace / "a.csv"
    f.write_bytes("שלום".encode("cp1255"))
    op = MagicMock(op_id="20261215-101500-a1b2", changes=[])
    op.apply_content_change.side_effect = OSError("disk full")
    mocker.patch("hebrew_doctor.logic.journal.start_operation", return_value=op)
    commit = mocker.patch("hebrew_doctor.logic.journal.commit")
    result = logic.apply_encoding_fixes(logic.plan_encoding_fixes(f, recursive=False))
    commit.assert_called_once_with(op)
    assert result.failed and "disk full" in result.failed[0]


# ---------- error mapping ----------


@pytest.mark.parametrize(
    "exc, code, hint_has",
    [
        (SafetyError("outside", code="outside_allowed", hint="Use a path inside: D:\\x"), "outside_allowed", "D:\\x"),
        (SafetyError("none", code="not_configured"), "not_configured", "HEBREW_DOCTOR_ALLOWED_DIRS"),
        (SafetyError("missing", code="not_found"), "not_found", "scan_folder"),
        (PermissionError("[WinError 32] used by another process"), "file_locked", "close the file"),
        (OSError("read-only"), "file_error", "read-only"),
        (zipfile.BadZipFile("bad"), "bad_zip", "another copy"),
        (ExtractError("busy"), "extract_failed", "empty destination"),
        (ClipboardError("no clipboard"), "clipboard_error", "'text' argument"),
        (JournalError("x", code="op_not_found"), "op_not_found", "list_operations"),
        (JournalError("x", code="already_undone"), "already_undone", "already undone"),
        (ValueError("bad value"), "invalid_input", "details"),
        (RuntimeError("secret internal detail"), "internal_error", "Try again"),
    ],
)
def test_every_error_has_code_message_and_hint(
    mocker: MockerFixture, target: Path, exc: Exception, code: str, hint_has: str
) -> None:
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", side_effect=exc)
    answer = call("fix_encoding", path=str(target))
    assert answer["success"] is False and answer["status"] == "error"
    assert answer["error"]["code"] == code
    assert answer["error"]["message"]
    assert hint_has in answer["error"]["hint"]
    assert "secret internal detail" not in json.dumps(answer)  # unexpected errors stay on the server


def test_validation_error_lists_every_field() -> None:
    from hebrew_doctor.models.inputs import RenamePathInput

    with pytest.raises(ValidationError) as caught:
        RenamePathInput(path="relative", new_name="../x")
    response = error_response(caught.value)
    assert response.error is not None
    assert response.error.code == "invalid_input"
    assert {d["field"] for d in response.error.details or []} == {"path", "new_name"}


# ---------- size limit ----------


def test_a_huge_text_is_cut_with_a_flag(mocker: MockerFixture, settings: Settings) -> None:
    big = "שלום " * 20_000  # 100K characters
    mocker.patch.object(text_tool, "convert_layout", return_value=LayoutResult(big, [("a", "ש")]))
    answer = call("fix_layout", text="akuo")
    assert answer["truncated"] is True
    assert answer["truncation"]["fields"] == ["data.text"]
    assert len(answer["data"]["text"]) <= settings.max_text_chars
    assert "write_clipboard=true" in answer["message"]


def test_a_cut_text_says_the_clipboard_has_all_of_it(
    mocker: MockerFixture, fake_clipboard: dict[str, str]
) -> None:
    big = "שלום " * 20_000
    mocker.patch.object(text_tool, "convert_layout", return_value=LayoutResult(big, [("a", "ש")]))
    answer = call("fix_layout", text="akuo", write_clipboard=True)
    assert fake_clipboard["text"] == big  # the clipboard holds the whole text
    assert "clipboard" in answer["message"]


def test_small_answers_are_not_flagged() -> None:
    answer = call("fix_layout", text="akuo")
    assert answer["truncated"] is False and answer["truncation"] is None


def test_the_answer_fits_the_byte_limit(mocker: MockerFixture, settings: Settings) -> None:
    mocker.patch.object(settings, "max_output_bytes", 8192)
    big = [{"op_id": f"20261215-101500-{i:04x}", "tool": "fix_encoding", "description": "ש" * 900,
            "time": "2026-12-15T10:15:00", "changes": 1, "undone": False} for i in range(50)]
    mocker.patch("hebrew_doctor.logic.journal.list_operations", return_value=big)
    result = asyncio.run(server.call_tool("list_operations", {}))
    text = result.content[0].text  # type: ignore[union-attr]
    assert len(text.encode("utf-8")) <= 8192
    assert json.loads(text)["truncated"] is True


# ---------- time limit ----------


def test_timeout_reports_progress_and_how_to_continue(mocker: MockerFixture, target: Path) -> None:
    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", return_value=a_plan(target, 20))
    stop = OperationTimeout("Stopped after 120 seconds.", stage="D:\\x\\6.csv")
    stop.progress = {"op_id": "20261215-101500-a1b2", "done": 5, "total": 20, "stopped_at": "D:\\x\\6.csv"}
    mocker.patch(f"{TOOLS}.encoding.apply_encoding_fixes", side_effect=stop)
    answer = call("fix_encoding", path=str(target), dry_run=False)
    assert answer["error"]["code"] == "timeout"
    assert "5 of 20" in answer["message"]
    assert answer["data"]["op_id"] == "20261215-101500-a1b2"
    assert "undo" in answer["error"]["hint"] and "Call again" in answer["error"]["hint"]


def test_the_tool_runs_under_the_configured_deadline(mocker: MockerFixture, target: Path, settings: Settings) -> None:
    from hebrew_doctor.utils import deadline

    mocker.patch.object(settings, "tool_timeout", 7)
    seen: list[float | None] = []

    def plan(*_: object) -> EncodingPlan:
        d = deadline.current()
        seen.append(d.seconds if d else None)
        return EncodingPlan()

    mocker.patch(f"{TOOLS}.encoding.plan_encoding_fixes", side_effect=plan)
    call("fix_encoding", path=str(target))
    assert seen == [7]  # the deadline reached the worker thread


def test_undo_has_no_deadline(mocker: MockerFixture) -> None:
    from hebrew_doctor.utils import deadline

    seen: list[object] = []

    def undo(op_id: str) -> dict[str, Any]:
        seen.append(deadline.current())
        return {"op_id": op_id, "restored": [], "skipped": []}

    mocker.patch("hebrew_doctor.logic.journal.undo", side_effect=undo)
    call("undo", op_id="20261215-101500-a1b2")
    assert seen == [None]
