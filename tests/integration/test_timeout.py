"""Time limits on real files: an operation stops cleanly, keeps what it finished, and can continue."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pytest_mock import MockerFixture

from hebrew_doctor.main import server
from hebrew_doctor.utils import deadline

LEGACY = "שלום עולם\r\nזו שורה שנייה".encode("cp1255")


def call(name: str, **arguments: Any) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(name, arguments))
    answer: dict[str, Any] = json.loads(result.content[0].text)  # type: ignore[union-attr]
    return answer


def stop_after(mocker: MockerFixture, module: str, n: int) -> None:
    """Make the checkpoints in a module stop the work after n of them passed."""
    real = deadline.checkpoint
    passed = 0

    def checkpoint(stage: str = "") -> None:
        nonlocal passed
        passed += 1
        if passed > n:
            with deadline.deadline(0):
                real(stage)
        real(stage)

    mocker.patch(f"hebrew_doctor.logic.{module}.checkpoint", side_effect=checkpoint)


def test_fix_encoding_stops_keeps_and_continues(workspace: Path, mocker: MockerFixture) -> None:
    for i in range(20):
        (workspace / f"{i:02}.txt").write_bytes(LEGACY)
    plan = call("fix_encoding", path=str(workspace))
    assert plan["data"]["to_fix"]["total"] == 20

    stop_after(mocker, "encoding", 20 + 5)  # 20 checkpoints while planning, then 5 files
    answer = call("fix_encoding", path=str(workspace), dry_run=False)
    assert answer["error"]["code"] == "timeout"
    progress = answer["data"]
    assert (progress["done"], progress["total"]) == (5, 20)
    assert "5 of 20" in answer["message"]
    fixed = [f for f in sorted(workspace.iterdir()) if f.read_bytes() != LEGACY]
    assert len(fixed) == 5

    # The finished part was journaled: undo restores exactly those 5.
    undo = call("undo", op_id=progress["op_id"])
    assert undo["data"]["restored"]["total"] == 5
    assert all(f.read_bytes() == LEGACY for f in workspace.iterdir())

    # Calling again continues; nothing special is needed.
    mocker.stopall()
    call("fix_encoding", path=str(workspace), dry_run=False)
    assert all(f.read_bytes() != LEGACY for f in workspace.iterdir())


def test_scan_folder_returns_what_it_found_so_far(workspace: Path, mocker: MockerFixture) -> None:
    for i in range(10):
        (workspace / f"{i:02}.txt").write_bytes(LEGACY)
    stop_after(mocker, "scan", 4)
    answer = call("scan_folder", path=str(workspace))
    assert answer["error"]["code"] == "timeout"
    assert answer["data"]["partial_results"]["encoding_problems"] == 4
    assert "smaller folder" in answer["error"]["hint"] or "recursive=false" in answer["error"]["hint"]


def test_undo_is_never_stopped(workspace: Path, settings: Any, mocker: MockerFixture) -> None:
    f = workspace / "a.txt"
    f.write_bytes(LEGACY)
    op_id = call("fix_encoding", path=str(f), dry_run=False)["data"]["op_id"]
    mocker.patch.object(settings, "tool_timeout", 0.000001)  # every other tool would stop at once
    assert call("undo", op_id=op_id)["success"] is True
    assert f.read_bytes() == LEGACY


def test_shutdown_stops_running_work(workspace: Path) -> None:
    (workspace / "a.txt").write_bytes(LEGACY)
    deadline.request_shutdown()
    answer = call("fix_encoding", path=str(workspace), dry_run=False)
    assert answer["error"]["code"] == "shutting_down"
    assert (workspace / "a.txt").read_bytes() == LEGACY
