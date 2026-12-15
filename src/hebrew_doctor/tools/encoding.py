"""Tool: fix_encoding."""

from __future__ import annotations

from ..logic.encoding import apply_encoding_fixes, plan_encoding_fixes
from ..logic.safety import resolve_allowed
from ..models.inputs import FixEncodingInput
from ..models.outputs import FixEncodingData
from ..models.response import ToolResponse
from ..server import server
from ..utils.concurrency import exclusive_write, to_thread
from ._args import DryRunArg, PathArg
from ._framework import change_status, finish, ok, page, respond
from ._presenters import encoding_preview


@server.tool()
@respond()
async def fix_encoding(path: PathArg, recursive: bool = True, dry_run: DryRunArg = True) -> ToolResponse[FixEncodingData]:
    """Convert Hebrew text files that show as gibberish to UTF-8.

    Use when Hebrew shows as 'ùìåí òåìí' or '×©×œ×•×', for example a CSV that opens
    badly in Excel, old subtitles (.srt) or old .txt files. Works on one file or a
    whole folder. CSV files also get a UTF-8 signature so Excel reads them. Files that
    are already fine, or not clearly Hebrew, are left alone.

    Always call first with dry_run=true, show the before/after lines to the user, and
    call again with dry_run=false only after the user agrees. A backup is kept and the
    result's op_id can be passed to undo.
    """
    args = FixEncodingInput(path=path, recursive=recursive, dry_run=dry_run)
    target = await to_thread(resolve_allowed, args.path)
    plan = await to_thread(plan_encoding_fixes, target, args.recursive)
    data = FixEncodingData(
        to_fix=page([encoding_preview(str(f), d) for f, d in plan.to_fix]),
        left_alone=page(plan.unclear),
    )
    if args.dry_run or not plan.to_fix:
        n = len(plan.to_fix)
        message = f"{n} file(s) would be converted to UTF-8." if n else "No file needs converting."
        return ok(data, message, change_status(args.dry_run, n))

    async with exclusive_write():
        result = await to_thread(apply_encoding_fixes, plan)
    data.fixed, data.failed, data.op_id = page(result.fixed), result.failed, result.op_id
    status = change_status(False, len(result.fixed), len(result.failed))
    return finish(data, f"Converted {len(result.fixed)} of {len(plan.to_fix)} file(s) to UTF-8.", status, result.failed)
