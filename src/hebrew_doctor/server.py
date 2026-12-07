"""The MCP server: wires the repair modules to tools that Claude can call.

No repair logic lives here. Every tool checks its paths against the allowed folders,
calls the modules, carries out changes through a journal operation (so they can be
undone), and returns a short, structured answer.
"""

from __future__ import annotations

import functools
import zipfile
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__, clipboard, journal
from .clipboard import ClipboardError
from .encoding import TEXT_EXTENSIONS, UTF8_BOM, convert, diagnose_bytes, diagnose_file
from .filenames import (
    ExtractError,
    Rename,
    apply_renames,
    extract_zip,
    find_source_zip,
    lost_reason,
    plan_extract,
    plan_from_zip,
    plan_renames,
    suggest_name,
    unique_path,
    windows_safe,
)
from .journal import JournalError
from .layout import convert_layout
from .reverse import fix_reversed as fix_reversed_text
from .safety import SafetyError, allowed_dirs, is_within, resolve_allowed

MAX_ITEMS = 50  # longest list in one answer

INSTRUCTIONS = """\
Hebrew Doctor repairs common Hebrew problems on the user's computer:
- gibberish in files ('ùìåí', '×©×œ×•×')          -> fix_encoding
- text typed with the wrong keyboard ('akuo')      -> fix_layout
- reversed Hebrew copied from a PDF ('םולש')       -> fix_reversed
- broken file names after unzipping ('Öîàì.txt')  -> fix_filenames
- names whose letters became '?' or '_'            -> restore_names_from_zip, or rename_path
When it is not clear what is wrong in a folder, start with scan_folder.

Tools that change files take dry_run, which is true by default. Always call them with
dry_run=true first, show the user the preview, and call again with dry_run=false only
after the user agrees. Every real change gets an op_id; undo(op_id) reverses it.
Paths must be absolute and inside the folders the user allowed.
"""

server = MCPServer("hebrew-doctor", instructions=INSTRUCTIONS, version=__version__)

READ_ONLY = ToolAnnotations(read_only_hint=True)

# Errors whose messages were written for the user. Anything else stays hidden by MCP.
_FRIENDLY_ERRORS = (SafetyError, JournalError, ClipboardError, ExtractError, ValueError, OSError, zipfile.BadZipFile)

PathArg = Annotated[str, Field(description="Absolute path, for example D:\\Docs\\list.csv")]
DryRunArg = Annotated[
    bool,
    Field(description="true (default): only show what would change. false: really change, after the user agreed."),
]


def friendly(func):
    """Pass our own error messages on to Claude, instead of a bare 'Error executing tool'."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _FRIENDLY_ERRORS as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


# ---------- helpers ----------


def _limit(items: list) -> dict[str, Any]:
    """A list cut to MAX_ITEMS entries, with the full count."""
    out: dict[str, Any] = {"total": len(items), "items": items[:MAX_ITEMS]}
    if len(items) > MAX_ITEMS:
        out["note"] = f"Showing the first {MAX_ITEMS} of {len(items)}."
    return out


def _text_files(path: Path, recursive: bool) -> list[Path]:
    """The file itself, or the text files (by extension) in a folder."""
    if path.is_file():
        return [path]
    found = path.rglob("*") if recursive else path.iterdir()
    return sorted(p for p in found if p.is_file() and p.suffix.lower() in TEXT_EXTENSIONS)


def _input_text(text: str | None, use_clipboard: bool) -> str:
    if text is not None and use_clipboard:
        raise ToolError("Give either text or use_clipboard=true, not both.")
    if text is not None:
        return text
    if use_clipboard:
        return clipboard.read_clipboard()
    raise ToolError("Nothing to fix: give text, or set use_clipboard=true to use the copied text.")


def _folder(path: str) -> Path:
    folder = resolve_allowed(path)
    if not folder.is_dir():
        raise ToolError(f"'{folder}' is not a folder.")
    return folder


def _renames_preview(renames: list[Rename]) -> list[dict[str, str]]:
    return [{"path": str(r.old), "new_name": r.new_name, "reason": r.reason} for r in renames]


def _apply(tool: str, action: str, renames: list[Rename]) -> dict[str, Any]:
    op = journal.start_operation(tool, action)
    done, failed = [], []
    try:
        done, failed = apply_renames(renames, op)
    finally:
        # Described after the fact, so the journal says what really happened.
        op.description = f"{action} ({len(op.changes)} of {len(renames)} names)"
        journal.commit(op)
    return {
        "dry_run": False,
        "renamed": _limit([{"from": a, "to": b} for a, b in done]),
        "failed": failed,
        "op_id": op.op_id if done else None,
    }


# ---------- tools ----------


@server.tool(annotations=READ_ONLY)
@friendly
def scan_folder(path: PathArg, recursive: bool = True) -> dict:
    """Check a folder for Hebrew problems without changing anything.

    Reports: text files with gibberish encoding ('ùìåí'), text files with reversed
    Hebrew lines ('םולש'), file names in gibberish ('Öîàì.txt'), and names whose
    letters were lost ('????.txt', '____.txt'). Use it first when the user says something is wrong
    in a folder but it is not clear what. Each finding names the tool that fixes it.
    """
    folder = _folder(path)
    encoding_problems, reversed_files, skipped = [], [], []
    for f in _text_files(folder, recursive):
        d = diagnose_file(f)
        if d.needs_fix:
            encoding_problems.append(
                {"path": str(f), "problem": d.kind, "confidence": d.confidence, "before": d.sample_before, "after": d.sample_after}
            )
            continue
        if d.kind == "too_large":
            skipped.append(str(f))
            continue
        try:
            text = f.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            continue
        result = fix_reversed_text(text)
        if result.changed:
            line, before, after = result.changes[0]
            reversed_files.append(
                {"path": str(f), "reversed_lines": len(result.changes), "example_before": before, "example_after": after}
            )

    names = plan_renames(folder, recursive)
    return {
        "folder": str(folder),
        "encoding_problems": _limit(encoding_problems),
        "reversed_text": _limit(reversed_files),
        "broken_names": _limit(_renames_preview(names.renames)),
        "lost_names": _limit(names.unrecoverable),
        "skipped_large_files": skipped,
        "fix_with": {
            "encoding_problems": "fix_encoding",
            "reversed_text": "fix_reversed with path",
            "broken_names": "fix_filenames",
            "lost_names": "restore_names_from_zip (needs the original ZIP) or rename_path",
        },
    }


@server.tool()
@friendly
def fix_encoding(path: PathArg, recursive: bool = True, dry_run: DryRunArg = True) -> dict:
    """Convert Hebrew text files that show as gibberish to UTF-8.

    Use when Hebrew shows as 'ùìåí òåìí' or '×©×œ×•×', for example a CSV that opens
    badly in Excel, old subtitles (.srt) or old .txt files. Works on one file or a
    whole folder. CSV files also get a UTF-8 signature so Excel reads them. Files that
    are already fine, or not clearly Hebrew, are left alone.

    Always call first with dry_run=true, show the before/after lines to the user, and
    call again with dry_run=false only after the user agrees. A backup is kept and the
    result's op_id can be passed to undo.
    """
    target = resolve_allowed(path)
    to_fix, unclear, failed = [], [], []
    for f in _text_files(target, recursive):
        d = diagnose_file(f)
        if d.needs_fix:
            to_fix.append((f, d))
        elif d.kind == "legacy_other" or (target.is_file() and d.kind in ("unsupported", "too_large")):
            unclear.append({"path": str(f), "reason": d.note})

    preview = [
        {"path": str(f), "problem": d.kind, "confidence": d.confidence, "before": d.sample_before, "after": d.sample_after, "note": d.note}
        for f, d in to_fix
    ]
    if dry_run or not to_fix:
        return {"dry_run": dry_run, "to_fix": _limit(preview), "left_alone": _limit(unclear)}

    op = journal.start_operation("fix_encoding", "Convert files to UTF-8")
    fixed = []
    try:
        for f, _ in to_fix:
            try:
                data = f.read_bytes()
                d = diagnose_bytes(data, is_csv=f.suffix.lower() == ".csv")  # again: the file may have changed
                if d.needs_fix:
                    op.apply_content_change(f, convert(data, d))
                    fixed.append(str(f))
            except OSError as exc:
                failed.append(f"{f}: {exc}")
    finally:
        op.description = f"Convert {len(op.changes)} of {len(to_fix)} file(s) to UTF-8"
        journal.commit(op)
    return {"dry_run": False, "fixed": _limit(fixed), "failed": failed, "op_id": op.op_id if fixed else None}


@server.tool()
@friendly
def fix_layout(
    text: Annotated[str | None, Field(description="The text to fix. Leave empty to use the clipboard.")] = None,
    use_clipboard: bool = False,
    direction: Annotated[
        str, Field(description="auto (decide per word), to_hebrew (convert every English-letter word), to_english")
    ] = "auto",
    write_clipboard: Annotated[bool, Field(description="Put the fixed text on the clipboard (replaces it).")] = False,
) -> dict:
    """Fix text typed with the wrong keyboard language: 'akuo' -> 'שלום', 'יקךךם' -> 'hello'.

    Use when letters look random because Hebrew was typed while the keyboard was in
    English, or the other way round. Not for reversed Hebrew ('םולש'): use fix_reversed.
    Only the wrong words change; correct words, numbers and links are kept. Changes no
    files. With use_clipboard=true it reads the copied text; with write_clipboard=true
    the result replaces the clipboard so the user can paste it.
    """
    source = _input_text(text, use_clipboard)
    result = convert_layout(source, direction)
    if write_clipboard and result.changed:
        clipboard.write_clipboard(result.text)
    return {
        "text": result.text,
        "changes": _limit([{"before": b, "after": a} for b, a in result.changes]),
        "written_to_clipboard": write_clipboard and result.changed,
    }


@server.tool()
@friendly
def fix_reversed(
    text: Annotated[str | None, Field(description="The text to fix.")] = None,
    path: Annotated[str | None, Field(description="Absolute path of a UTF-8 text file to fix instead.")] = None,
    use_clipboard: bool = False,
    force: Annotated[bool, Field(description="Treat every Hebrew line as reversed (the user knows it came from a PDF).")] = False,
    write_clipboard: Annotated[bool, Field(description="Put the fixed text on the clipboard (replaces it).")] = False,
    dry_run: DryRunArg = True,
) -> dict:
    """Fix Hebrew that came out reversed, usually when copied from a PDF: 'םולש' -> 'שלום'.

    Reverses only the Hebrew; numbers, English, and dates stay correct, and brackets are
    mirrored. Lines that are already correct are left alone. Use on text, on the
    clipboard, or on a file. Not for 'akuo'-style text: use fix_layout.

    For a file: call first with dry_run=true, show the changed lines, and call again with
    dry_run=false only after the user agrees (a backup is kept; undo with the op_id).
    dry_run does not apply to text or the clipboard, which change no files.
    """
    if path is not None:
        if text is not None or use_clipboard:
            raise ToolError("Give either path, text or use_clipboard=true, only one.")
        f = resolve_allowed(path)
        if not f.is_file():
            raise ToolError(f"'{f}' is not a file.")
        data = f.read_bytes()
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ToolError(f"'{f.name}' is not a UTF-8 text file. Run fix_encoding on it first.") from None
        result = fix_reversed_text(content, force=force)
        preview = _limit([{"line": n, "before": b, "after": a} for n, b, a in result.changes])
        if dry_run or not result.changed:
            return {"dry_run": dry_run, "path": str(f), "changed_lines": preview}
        new_data = (UTF8_BOM if data.startswith(UTF8_BOM) else b"") + result.text.encode("utf-8")
        op = journal.start_operation("fix_reversed", f"Fix reversed Hebrew in {f.name}")
        try:
            op.apply_content_change(f, new_data)
        finally:
            journal.commit(op)
        return {"dry_run": False, "path": str(f), "changed_lines": preview, "op_id": op.op_id}

    source = _input_text(text, use_clipboard)
    result = fix_reversed_text(source, force=force)
    if write_clipboard and result.changed:
        clipboard.write_clipboard(result.text)
    return {
        "text": result.text,
        "changed_lines": _limit([{"line": n, "before": b, "after": a} for n, b, a in result.changes]),
        "written_to_clipboard": write_clipboard and result.changed,
    }


@server.tool()
@friendly
def fix_filenames(path: PathArg, recursive: bool = True, dry_run: DryRunArg = True) -> dict:
    """Rename files and folders whose Hebrew names became gibberish, usually after unzipping.

    Use for names like 'Öîàì.txt', '∙∞σφ.txt' or '╫⌐╫£╫ò╫¥.txt'. Works on one file or a
    folder (the folder's own name included). Names whose letters became '?' cannot be
    guessed: they are listed under lost_names; use restore_names_from_zip for them.

    Always call first with dry_run=true, show the list of new names, and call again with
    dry_run=false only after the user agrees. Undo with the op_id.
    """
    target = resolve_allowed(path)
    if target.is_dir():
        plan = plan_renames(target, recursive)
        renames, lost = plan.renames, plan.unrecoverable
    else:
        suggestion = suggest_name(target.name)
        renames = [Rename(target, windows_safe(suggestion.name), f"{suggestion.misread_as} -> {suggestion.real_encoding}")] if suggestion else []
        reason = lost_reason(target.name)
        lost = [{"path": str(target), "reason": reason, "contents": []}] if reason else []

    if dry_run or not renames:
        return {"dry_run": dry_run, "renames": _limit(_renames_preview(renames)), "lost_names": _limit(lost)}
    return _apply("fix_filenames", "Fix gibberish names", renames)


@server.tool()
@friendly
def restore_names_from_zip(
    folder: PathArg,
    zip_path: Annotated[str | None, Field(description="The original ZIP. Leave empty to search for it.")] = None,
    dry_run: DryRunArg = True,
) -> dict:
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
    target = _folder(folder)
    if zip_path is not None:
        zip_file = resolve_allowed(zip_path)
    else:
        found = find_source_zip(target, allowed_dirs())
        zip_file = found if found and any(is_within(found.resolve(), d) for d in allowed_dirs()) else None
        if zip_file is None:
            lost = plan_renames(target).unrecoverable
            return {
                "found_zip": None,
                "message": "No matching ZIP file was found. Ask the user where the original ZIP is, "
                "or ask for the right names and use rename_path.",
                "lost_names": _limit(lost),
            }

    plan = plan_from_zip(target, zip_file)
    if dry_run or not plan.renames:
        return {
            "dry_run": dry_run,
            "zip": str(zip_file),
            "renames": _limit(_renames_preview(plan.renames)),
            "unclear": _limit(plan.ambiguous),
            "not_found_in_zip": _limit(plan.unmatched),
        }
    result = _apply("restore_names_from_zip", f"Restore names from {zip_file.name}", plan.renames)
    result["zip"] = str(zip_file)
    result["unclear"] = _limit(plan.ambiguous)
    result["not_found_in_zip"] = _limit(plan.unmatched)
    return result


@server.tool()
@friendly
def extract_zip_hebrew(
    zip_path: PathArg,
    dest: Annotated[str, Field(description="Absolute path of a new or empty folder to extract into.")],
    dry_run: DryRunArg = True,
) -> dict:
    """Extract a ZIP file again, this time with correct Hebrew names.

    For a ZIP whose names come out as gibberish or '?' in other programs. Extracts into
    a new or empty folder only. Paths that try to leave the folder are skipped, and
    ZIPs larger than 2 GB are refused.

    Always call first with dry_run=true, and with dry_run=false only after the user
    agrees. undo with the op_id removes what was extracted (files edited since are kept).
    """
    zip_file = resolve_allowed(zip_path)
    destination = resolve_allowed(dest, must_exist=False)
    plan = plan_extract(zip_file, destination)
    if dry_run:
        return {
            "dry_run": True,
            "names_encoding": plan.encoding,
            "files": len(plan.files),
            "total_size": plan.total_size,
            "examples": [str(t.relative_to(destination)) for _, t in plan.files[:MAX_ITEMS]],
            "skipped": plan.skipped,
        }
    op = journal.start_operation("extract_zip_hebrew", f"Extract {zip_file.name} to {destination}")
    try:
        problems = extract_zip(plan, op)
    finally:
        journal.commit(op)
    return {"dry_run": False, "dest": str(destination), "files": len(plan.files), "problems": problems, "op_id": op.op_id}


@server.tool()
@friendly
def rename_path(
    path: PathArg,
    new_name: Annotated[str, Field(description="The new name only, without folders, for example 'דוחות'.")],
    dry_run: DryRunArg = True,
) -> dict:
    """Rename one file or folder to a name the user gives.

    For names that cannot be recovered automatically (letters lost and no ZIP). Characters
    Windows does not allow are replaced ('"' becomes '״'). If the name is taken, a number
    is added. Call with dry_run=true first; undo with the op_id.
    """
    source = resolve_allowed(path)
    if "/" in new_name or "\\" in new_name:
        raise ToolError("new_name must be a name only, without folders.")
    target = unique_path(source.with_name(windows_safe(new_name)), source)
    if dry_run:
        return {"dry_run": True, "from": str(source), "to": str(target)}
    return _apply("rename_path", f"Rename {source.name}", [Rename(source, target.name, "by request")])


@server.tool(annotations=READ_ONLY)
@friendly
def list_operations(limit: int = 20) -> list[dict]:
    """The most recent changes this server made, newest first, with their op_id.

    Use it to find the op_id when the user asks to undo something.
    """
    return journal.list_operations(limit)


@server.tool()
@friendly
def undo(op_id: Annotated[str, Field(description="The op_id from a tool result or from list_operations.")]) -> dict:
    """Reverse an earlier change: restore files from their backups and give back old names.

    Files the user edited after the change are not overwritten; they are listed under
    'skipped' with the place of the backup.
    """
    return journal.undo(op_id)


def main() -> None:
    """Start the server. Claude Desktop runs this and talks to it through stdin/stdout."""
    server.run()


if __name__ == "__main__":
    main()
