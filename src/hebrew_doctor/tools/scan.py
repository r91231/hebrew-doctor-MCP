"""Tool: scan_folder."""

from __future__ import annotations

from ..logic import scan
from ..logic.safety import resolve_allowed
from ..models.inputs import ScanFolderInput
from ..models.outputs import ScanFolderData
from ..models.response import ToolResponse
from ..server import READ_ONLY, server
from ..utils.concurrency import to_thread
from ._args import PathArg
from ._framework import ok, respond
from ._presenters import present_scan


@server.tool(annotations=READ_ONLY)
@respond()
async def scan_folder(path: PathArg, recursive: bool = True) -> ToolResponse[ScanFolderData]:
    """Check a folder for Hebrew problems without changing anything.

    Reports: text files with gibberish encoding ('ùìåí'), text files with reversed
    Hebrew lines ('םולש'), file names in gibberish ('Öîàì.txt'), and names whose
    letters were lost ('????.txt', '____.txt'). Use it first when the user says something is wrong
    in a folder but it is not clear what. Each finding names the tool that fixes it.
    """
    args = ScanFolderInput(path=path, recursive=recursive)
    folder = await to_thread(resolve_allowed, args.path, kind="folder")
    report = await to_thread(scan.scan_folder, folder, args.recursive)
    count = report.problem_count
    message = f"Found {count} problem(s) in '{folder.name}'." if count else f"No Hebrew problems found in '{folder.name}'."
    return ok(present_scan(report), message, status="success" if count else "no_changes")
