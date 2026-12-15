"""Tools for the journal: list_operations and undo."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from ..logic import journal
from ..models.inputs import ListOperationsInput, UndoInput
from ..models.outputs import ListOperationsData, UndoData
from ..models.response import Status, ToolResponse
from ..server import READ_ONLY, server
from ..utils.concurrency import exclusive_write, to_thread
from ._framework import ok, page, respond


@server.tool(annotations=READ_ONLY)
@respond()
async def list_operations(
    limit: Annotated[int, Field(description="How many recent operations to show (1-200).")] = 20,
) -> ToolResponse[ListOperationsData]:
    """The most recent changes this server made, newest first, with their op_id.

    Use it to find the op_id when the user asks to undo something.
    """
    args = ListOperationsInput(limit=limit)
    operations = await to_thread(journal.list_operations, args.limit)
    message = f"{len(operations)} recent operation(s)." if operations else "No changes were made yet."
    return ok(ListOperationsData(operations=page(operations)), message, "success" if operations else "no_changes")


@server.tool()
@respond(time_limit="none")  # never stopped halfway: a half-done undo is worse than a slow one
async def undo(
    op_id: Annotated[str, Field(description="The op_id from a tool result or from list_operations.")],
) -> ToolResponse[UndoData]:
    """Reverse an earlier change: restore files from their backups and give back old names.

    Files the user edited after the change are not overwritten; they are listed under
    'skipped' with the place of the backup.
    """
    args = UndoInput(op_id=op_id)
    async with exclusive_write():
        result = await to_thread(journal.undo, args.op_id)
    restored, skipped = result["restored"], result["skipped"]
    status: Status = "success" if not skipped else ("partial" if restored else "no_changes")
    message = f"Reversed {len(restored)} change(s)." + (f" {len(skipped)} were kept: see skipped." if skipped else "")
    return ok(UndoData(op_id=result["op_id"], restored=page(restored), skipped=page(skipped)), message, status)
