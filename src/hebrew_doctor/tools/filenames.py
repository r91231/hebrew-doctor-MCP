"""Tools for file names and ZIP files: fix_filenames, restore_names_from_zip, extract_zip_hebrew, rename_path."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from ..logic.filenames import apply_renames_with_journal, plan_path, plan_renames, rename_one
from ..logic.safety import allowed_dirs, resolve_allowed
from ..logic.zip_names import extract_with_journal, plan_extract, search_and_plan
from ..models.inputs import ExtractZipInput, FixFilenamesInput, RenamePathInput, RestoreNamesInput
from ..models.outputs import ExtractZipData, FixFilenamesData, RenamePathData, RestoreNamesData
from ..models.response import Status, ToolResponse
from ..server import server
from ..utils.concurrency import exclusive_write, to_thread
from ._args import DryRunArg, PathArg
from ._framework import change_status, finish, ok, page, respond
from ._presenters import renames_done, renames_preview


@server.tool()
@respond()
async def fix_filenames(path: PathArg, recursive: bool = True, dry_run: DryRunArg = True) -> ToolResponse[FixFilenamesData]:
    """Rename files and folders whose Hebrew names became gibberish, usually after unzipping.

    Use for names like 'Öîàì.txt', '∙∞σφ.txt' or '╫⌐╫£╫ò╫¥.txt'. Works on one file or a
    folder (the folder's own name included). Names whose letters became '?' cannot be
    guessed: they are listed under lost_names; use restore_names_from_zip for them.

    Always call first with dry_run=true, show the list of new names, and call again with
    dry_run=false only after the user agrees. Undo with the op_id.
    """
    args = FixFilenamesInput(path=path, recursive=recursive, dry_run=dry_run)
    target = await to_thread(resolve_allowed, args.path)
    plan = await to_thread(plan_path, target, args.recursive)
    data = FixFilenamesData(renames=renames_preview(plan.renames), lost_names=page(plan.unrecoverable))
    if args.dry_run or not plan.renames:
        n = len(plan.renames)
        message = f"{n} name(s) would be fixed." if n else "No gibberish names found."
        if plan.unrecoverable:
            message += f" {len(plan.unrecoverable)} name(s) lost their letters: see lost_names."
        return ok(data, message, change_status(args.dry_run, n))

    async with exclusive_write():
        result = await to_thread(apply_renames_with_journal, "fix_filenames", "Fix gibberish names", plan.renames)
    data.renamed, data.failed, data.op_id = renames_done(result.done), result.failed, result.op_id
    status = change_status(False, len(result.done), len(result.failed))
    return finish(data, f"Renamed {len(result.done)} of {len(plan.renames)} name(s).", status, result.failed)


@server.tool()
@respond(time_limit="extract")
async def restore_names_from_zip(
    folder: PathArg,
    zip_path: Annotated[str | None, Field(description="The original ZIP. Leave empty to search for it.")] = None,
    dry_run: DryRunArg = True,
) -> ToolResponse[RestoreNamesData]:
    """Recover names whose letters were lost ('____.txt', '????') from the original ZIP file.

    Matches every file in the folder to the ZIP by its place in the folder tree and the
    letters that survived; when several fit, the content and size decide. Renames in
    place (no re-extraction, so edits the user made are kept). Without zip_path,
    searches the folder's parent and the allowed folders for the ZIP. Unclear matches
    are listed under 'unclear', broken names with no match under 'not_found_in_zip';
    neither is renamed. A rename whose reason mentions a size difference matched by
    name and place only: point it out to the user.

    Always call first with dry_run=true, show the list, and call again with
    dry_run=false only after the user agrees. Undo with the op_id.
    """
    args = RestoreNamesInput(folder=folder, zip_path=zip_path, dry_run=dry_run)
    target = await to_thread(resolve_allowed, args.folder, kind="folder")
    given = await to_thread(resolve_allowed, args.zip_path, kind="file") if args.zip_path else None
    zip_file, plan = await to_thread(search_and_plan, target, given, allowed_dirs())

    if zip_file is None:
        lost = await to_thread(plan_renames, target)
        return ok(
            RestoreNamesData(lost_names=page(lost.unrecoverable)),
            "No matching ZIP file was found. Ask the user where the original ZIP is, "
            "or ask for the right names and use rename_path.",
            "no_changes",
        )

    data = RestoreNamesData(
        zip=str(zip_file),
        renames=renames_preview(plan.renames),
        unclear=page(plan.ambiguous),
        not_found_in_zip=page(plan.unmatched),
    )
    if args.dry_run or not plan.renames:
        n = len(plan.renames)
        message = f"{n} name(s) would be restored from {zip_file.name}." if n else f"Nothing to restore from {zip_file.name}."
        return ok(data, message, change_status(args.dry_run, n))

    async with exclusive_write():
        result = await to_thread(
            apply_renames_with_journal, "restore_names_from_zip", f"Restore names from {zip_file.name}", plan.renames
        )
    data.renamed, data.failed, data.op_id = renames_done(result.done), result.failed, result.op_id
    status = change_status(False, len(result.done), len(result.failed))
    return finish(data, f"Restored {len(result.done)} of {len(plan.renames)} name(s) from {zip_file.name}.", status,
                  result.failed)


@server.tool()
@respond(time_limit="extract")
async def extract_zip_hebrew(
    zip_path: PathArg,
    dest: Annotated[str, Field(description="Absolute path of a new or empty folder to extract into.")],
    dry_run: DryRunArg = True,
) -> ToolResponse[ExtractZipData]:
    """Extract a ZIP file again, this time with correct Hebrew names.

    For a ZIP whose names come out as gibberish or '?' in other programs. Extracts into
    a new or empty folder only. Paths that try to leave the folder are skipped, and
    ZIPs larger than the size limit (2 GB by default) are refused.

    Always call first with dry_run=true, and with dry_run=false only after the user
    agrees. undo with the op_id removes what was extracted (files edited since are kept).
    """
    args = ExtractZipInput(zip_path=zip_path, dest=dest, dry_run=dry_run)
    zip_file = await to_thread(resolve_allowed, args.zip_path, kind="file")
    destination = await to_thread(resolve_allowed, args.dest, must_exist=False)
    plan = await to_thread(plan_extract, zip_file, destination)
    data = ExtractZipData(
        zip=str(zip_file),
        dest=str(destination),
        names_encoding=plan.encoding,
        files=len(plan.files),
        total_size=plan.total_size,
        examples=page([str(t.relative_to(destination)) for _, t in plan.files]),
        skipped=page(plan.skipped),
    )
    if args.dry_run or not plan.files:
        n = len(plan.files)
        message = f"{n} file(s) would be extracted to '{destination}'." if n else "The ZIP has no files to extract."
        return ok(data, message, change_status(args.dry_run, n))

    async with exclusive_write():
        result = await to_thread(extract_with_journal, plan)
    data.problems, data.op_id = result.problems, result.op_id
    status: Status = "partial" if result.problems and len(result.problems) > len(plan.skipped) else "success"
    return ok(data, f"Extracted {len(plan.files)} file(s) to '{destination}'.", status)


@server.tool()
@respond()
async def rename_path(
    path: PathArg,
    new_name: Annotated[str, Field(description="The new name only, without folders, for example 'דוחות'.")],
    dry_run: DryRunArg = True,
) -> ToolResponse[RenamePathData]:
    """Rename one file or folder to a name the user gives.

    For names that cannot be recovered automatically (letters lost and no ZIP). Characters
    Windows does not allow are replaced ('"' becomes '״'). If the name is taken, a number
    is added. Call with dry_run=true first; undo with the op_id.
    """
    args = RenamePathInput(path=path, new_name=new_name, dry_run=dry_run)
    source = await to_thread(resolve_allowed, args.path)
    rename = await to_thread(rename_one, source, args.new_name)
    data = RenamePathData(old_path=str(source), new_path=str(rename.new))
    if args.dry_run:
        return ok(data, f"'{source.name}' would be renamed to '{rename.new_name}'.", "preview")

    async with exclusive_write():
        result = await to_thread(apply_renames_with_journal, "rename_path", f"Rename {source.name}", [rename])
    data.op_id, data.failed = result.op_id, result.failed
    if result.done:
        data.new_path = result.done[0][1]
    status = change_status(False, len(result.done), len(result.failed))
    return finish(data, f"Renamed '{source.name}' to '{rename.new_name}'." if result.done else "The rename failed.",
                  status, result.failed)
