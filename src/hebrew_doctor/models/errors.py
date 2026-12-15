"""Every error the server reports on purpose, each with a fixed code and a recovery hint.

The code is stable, so Claude (or any client) can react to it. The message says what went
wrong and the hint says what to do next. A raise site that knows more passes a more
specific code or hint, for example:

    raise SafetyError(msg, code="outside_allowed", hint=f"Use a path inside: {allowed}")
"""

from __future__ import annotations

from typing import Any, Literal

ErrorCode = Literal[
    "invalid_input",
    "not_configured",
    "outside_allowed",
    "not_found",
    "not_a_folder",
    "not_a_file",
    "needs_encoding_fix",
    "file_locked",
    "file_error",
    "bad_zip",
    "extract_failed",
    "clipboard_error",
    "op_not_found",
    "already_undone",
    "undo_failed",
    "timeout",
    "shutting_down",
    "invalid_command",
    "command_not_found",
    "command_timeout",
    "command_failed",
    "internal_error",
]

# The hint for every code, used when a raise site gives none.
DEFAULT_HINTS: dict[ErrorCode, str] = {
    "invalid_input": "Fix the fields listed in details and call again.",
    "not_configured": "Ask the user to set HEBREW_DOCTOR_ALLOWED_DIRS (folders separated by ';') "
    "in the .env file or the MCP config, then restart Claude.",
    "outside_allowed": "Use a path inside the allowed folders, or ask the user to add the folder "
    "to HEBREW_DOCTOR_ALLOWED_DIRS.",
    "not_found": "Check the spelling of the path; call scan_folder on the parent folder to see what is there.",
    "not_a_folder": "Give the path of a folder, not of a file.",
    "not_a_file": "Give the path of a file, not of a folder.",
    "needs_encoding_fix": "Run fix_encoding on this file first, then call fix_reversed again.",
    "file_locked": "Ask the user to close the file (for example in Excel or Word) and call again.",
    "file_error": "Check that the file exists and is not read-only, then call again.",
    "bad_zip": "The ZIP is damaged or is not a ZIP file. Ask the user for another copy.",
    "extract_failed": "Choose a new or empty destination folder.",
    "clipboard_error": "Pass the text in the 'text' argument instead of use_clipboard.",
    "op_not_found": "Call list_operations to get valid op_id values.",
    "already_undone": "Nothing to do: this change was already undone.",
    "undo_failed": "Call list_operations to check the operation, then try again.",
    "timeout": "Call again on the same path to continue (finished items are skipped), "
    "or work on a smaller folder or with recursive=false.",
    "shutting_down": "The server is shutting down. Call again after it restarts.",
    "invalid_command": "This is a server bug: a command must be a list of strings.",
    "command_not_found": "Check that the program is installed and on PATH.",
    "command_timeout": "Try again; the program did not answer in time.",
    "command_failed": "Check the program's error output in the message and try again.",
    "internal_error": "Unexpected error. Try again; if it repeats, tell the user which tool and input failed.",
}


class HebrewDoctorError(Exception):
    """Base class: an error whose message was written for the user."""

    code: ErrorCode = "internal_error"

    def __init__(self, message: str, *, code: ErrorCode | None = None, hint: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.hint: str = hint or DEFAULT_HINTS[self.code]
        self.details: list[dict[str, str]] | None = None
        self.progress: dict[str, Any] | None = None  # set on a timeout: what was done before stopping

    @property
    def message(self) -> str:
        return str(self)


class InvalidInputError(HebrewDoctorError, ValueError):
    code: ErrorCode = "invalid_input"


class SafetyError(HebrewDoctorError):
    """A path is outside the allowed folders, does not exist, or no folders were configured."""

    code: ErrorCode = "outside_allowed"


class JournalError(HebrewDoctorError):
    code: ErrorCode = "undo_failed"


class ClipboardError(HebrewDoctorError):
    """The clipboard could not be read or written."""

    code: ErrorCode = "clipboard_error"


class ExtractError(HebrewDoctorError):
    code: ErrorCode = "extract_failed"


class CommandError(HebrewDoctorError):
    code: ErrorCode = "command_failed"


class OperationTimeout(HebrewDoctorError):
    """A long operation stopped at a checkpoint because its time ran out (or the server is stopping)."""

    code: ErrorCode = "timeout"

    def __init__(self, message: str, *, code: ErrorCode | None = None, hint: str | None = None, stage: str = "") -> None:
        super().__init__(message, code=code, hint=hint)
        self.stage = stage
