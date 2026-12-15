"""The event loop stays free: blocking work runs in threads, read-only work in parallel, writes one at a time."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.main import server
from hebrew_doctor.models.results import Diagnosis, EncodingFixResult, EncodingPlan
from hebrew_doctor.models.scan import ScanReport as Report

LEGACY = "שלום עולם".encode("cp1255")


async def acall(name: str, **arguments: Any) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    answer: dict[str, Any] = json.loads(result.content[0].text)  # type: ignore[union-attr]
    return answer


def test_the_server_answers_while_a_long_tool_runs(workspace: Path, mocker: MockerFixture) -> None:
    def slow_scan(folder: Path, recursive: bool) -> Report:
        time.sleep(1.5)  # blocking work, in its worker thread
        return Report(folder=folder)

    mocker.patch("hebrew_doctor.tools.scan.scan.scan_folder", side_effect=slow_scan)

    async def main() -> float:
        async with anyio.create_task_group() as tg:
            tg.start_soon(partial(acall, "scan_folder", path=str(workspace)))
            await anyio.sleep(0.2)
            started = time.monotonic()
            await acall("list_operations")
            took = time.monotonic() - started
        return took

    assert asyncio.run(main()) < 0.5


def test_read_only_tools_run_in_parallel(workspace: Path, mocker: MockerFixture) -> None:
    running, most = 0, 0
    lock = threading.Lock()

    def scan(folder: Path, recursive: bool) -> Report:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.3)
        with lock:
            running -= 1
        return Report(folder=folder)

    mocker.patch("hebrew_doctor.tools.scan.scan.scan_folder", side_effect=scan)

    async def main() -> None:
        async with anyio.create_task_group() as tg:
            for _ in range(4):
                tg.start_soon(partial(acall, "scan_folder", path=str(workspace)))

    asyncio.run(main())
    assert most == 4


def test_changing_tools_run_one_after_the_other(workspace: Path, mocker: MockerFixture) -> None:
    events: list[str] = []

    def plan(target: Path, recursive: bool) -> EncodingPlan:
        return EncodingPlan(to_fix=[(target / "a.txt", Diagnosis("legacy_cp1255", "cp1255", "high"))])

    def apply(p: EncodingPlan) -> EncodingFixResult:
        events.append("start")
        time.sleep(0.2)
        events.append("end")
        return EncodingFixResult(fixed=["a"], op_id="20261215-101500-a1b2")

    mocker.patch("hebrew_doctor.tools.encoding.plan_encoding_fixes", side_effect=plan)
    mocker.patch("hebrew_doctor.tools.encoding.apply_encoding_fixes", side_effect=apply)

    async def main() -> None:
        async with anyio.create_task_group() as tg:
            for _ in range(3):
                tg.start_soon(partial(acall, "fix_encoding", path=str(workspace), dry_run=False))

    asyncio.run(main())
    assert events == ["start", "end"] * 3  # never two at once


def test_a_cancelled_request_still_writes_its_journal(workspace: Path) -> None:
    for i in range(30):
        (workspace / f"{i:02}.txt").write_bytes(LEGACY * 2000)

    async def main() -> None:
        with anyio.move_on_after(0.05):
            await acall("fix_encoding", path=str(workspace), dry_run=False)

    asyncio.run(main())
    ops = asyncio.run(acall("list_operations"))["data"]["operations"]["items"]
    changed = [f for f in workspace.iterdir() if f.read_bytes() != LEGACY * 2000]
    if changed:  # whatever was changed before the cancel is journaled, so undo can reverse it
        assert ops and ops[0]["changes"] == len(changed)
        asyncio.run(acall("undo", op_id=ops[0]["op_id"]))
        assert all(f.read_bytes() == LEGACY * 2000 for f in workspace.iterdir())


def test_no_slow_step_on_the_event_loop(workspace: Path, caplog: pytest.LogCaptureFixture) -> None:
    """asyncio debug mode warns when one step of the loop takes long: blocking work must be in threads."""
    for i in range(20):
        (workspace / f"{i:02}.txt").write_bytes(LEGACY * 5000)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        loop.slow_callback_duration = 0.1
        await acall("scan_folder", path=str(workspace))
        await acall("fix_encoding", path=str(workspace), dry_run=False)

    with caplog.at_level(logging.WARNING, logger="asyncio"):
        asyncio.run(main(), debug=True)
    slow = [r.getMessage() for r in caplog.records if "took" in r.getMessage()]
    assert slow == []
