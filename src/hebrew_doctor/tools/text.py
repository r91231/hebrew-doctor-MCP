"""Tools that fix text: fix_layout and fix_reversed."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from ..logic.layout import convert_layout
from ..logic.reverse import apply_reversed_file, fix_reversed as fix_reversed_text, plan_reversed_file
from ..logic.safety import resolve_allowed
from ..models.inputs import FixLayoutInput, FixReversedInput
from ..models.outputs import FixLayoutData, FixReversedData
from ..models.response import ToolResponse
from ..server import server
from ..utils import clipboard
from ..utils.concurrency import exclusive_write, to_thread
from ._args import DryRunArg, WriteClipboardArg
from ._framework import change_status, ok, respond
from ._presenters import line_changes, word_changes


async def _source_text(text: str | None) -> str:
    """The text given, or else the text on the clipboard (the input model checked that one of them was asked for)."""
    if text is not None:
        return text
    return await to_thread(clipboard.read_clipboard)


@server.tool()
@respond()
async def fix_layout(
    text: Annotated[str | None, Field(description="The text to fix. Leave empty to use the clipboard.")] = None,
    use_clipboard: bool = False,
    direction: Annotated[
        str, Field(description="auto (decide per word), to_hebrew (convert every English-letter word), to_english")
    ] = "auto",
    write_clipboard: WriteClipboardArg = False,
) -> ToolResponse[FixLayoutData]:
    """Fix text typed with the wrong keyboard language: 'akuo' -> 'שלום', 'יקךךם' -> 'hello'.

    Use when letters look random because Hebrew was typed while the keyboard was in
    English, or the other way round. Not for reversed Hebrew ('םולש'): use fix_reversed.
    Only the wrong words change; correct words, numbers and links are kept. Changes no
    files. With use_clipboard=true it reads the copied text; with write_clipboard=true
    the result replaces the clipboard so the user can paste it.
    """
    args = FixLayoutInput(text=text, use_clipboard=use_clipboard, direction=direction,
                          write_clipboard=write_clipboard)
    source = await _source_text(args.text)
    result = convert_layout(source, args.direction)  # pure computation: no I/O
    written = args.write_clipboard and result.changed
    if written:
        await to_thread(clipboard.write_clipboard, result.text)
    n = len(result.changes)
    message = f"Fixed {n} word(s)." if n else "Every word was already typed correctly."
    data = FixLayoutData(text=result.text, changes=word_changes(result.changes), written_to_clipboard=written)
    return ok(data, message, "success" if n else "no_changes")



@server.tool()
@respond()
async def fix_reversed(
    text: Annotated[str | None, Field(description="The text to fix.")] = None,
    path: Annotated[str | None, Field(description="Absolute path of a UTF-8 text file to fix instead.")] = None,
    use_clipboard: bool = False,
    force: Annotated[bool, Field(description="Treat every Hebrew line as reversed (the user knows it came from a PDF).")] = False,
    write_clipboard: WriteClipboardArg = False,
    dry_run: DryRunArg = True,
) -> ToolResponse[FixReversedData]:
    """Fix Hebrew that came out reversed, usually when copied from a PDF: 'םולש' -> 'שלום'.

    Reverses only the Hebrew; numbers, English, and dates stay correct, and brackets are
    mirrored. Lines that are already correct are left alone. Use on text, on the
    clipboard, or on a file. Not for 'akuo'-style text: use fix_layout.

    For a file: call first with dry_run=true, show the changed lines, and call again with
    dry_run=false only after the user agrees (a backup is kept; undo with the op_id).
    dry_run does not apply to text or the clipboard, which change no files.
    """
    args = FixReversedInput(text=text, path=path, use_clipboard=use_clipboard, force=force,
                            write_clipboard=write_clipboard, dry_run=dry_run)
    if args.path is not None:
        f = await to_thread(resolve_allowed, args.path, kind="file")
        result = await to_thread(plan_reversed_file, f, args.force)
        op_id: str | None = None
        if not args.dry_run and result.changed:
            async with exclusive_write():
                result, op_id = await to_thread(apply_reversed_file, f, args.force)
        n = len(result.changes)
        status = change_status(args.dry_run, n)
        verb = "would be fixed" if args.dry_run else "were fixed"
        message = f"{n} reversed line(s) {verb} in '{f.name}'." if n else f"No reversed lines in '{f.name}'."
        return ok(FixReversedData(path=str(f), changed_lines=line_changes(result.changes), op_id=op_id), message, status)

    source = await _source_text(args.text)
    result = fix_reversed_text(source, force=args.force)  # pure computation: no I/O
    written = args.write_clipboard and result.changed
    if written:
        await to_thread(clipboard.write_clipboard, result.text)
    n = len(result.changes)
    message = f"Fixed {n} reversed line(s)." if n else "No reversed lines found."
    data = FixReversedData(text=result.text, changed_lines=line_changes(result.changes), written_to_clipboard=written)
    return ok(data, message, "success" if n else "no_changes")
