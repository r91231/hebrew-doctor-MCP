"""Read and write the clipboard: a thin wrapper around pyperclip.

All clipboard access goes through here, so errors get a clear message and tests can
replace the clipboard with a fake one instead of touching the real one.
"""

from __future__ import annotations

import pyperclip


class ClipboardError(Exception):
    """The clipboard could not be read or written."""


def read_clipboard() -> str:
    """The text on the clipboard. Raises ClipboardError if there is no text."""
    try:
        text = pyperclip.paste()
    except pyperclip.PyperclipException as exc:
        raise ClipboardError(f"Could not read the clipboard: {exc}") from exc
    if not text:
        raise ClipboardError("The clipboard is empty or does not hold text (for example, it holds a picture).")
    return text


def write_clipboard(text: str) -> None:
    """Put text on the clipboard, replacing what was there."""
    try:
        pyperclip.copy(text)
    except pyperclip.PyperclipException as exc:
        raise ClipboardError(f"Could not write to the clipboard: {exc}") from exc
