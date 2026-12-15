"""What every tool shares: the answer envelope, error mapping, time limits and the size limit.

    @server.tool()
    @respond()
    async def fix_something(path: str, dry_run: bool = True) -> ToolResponse[FixSomethingData]:
        args = FixSomethingInput(path=path, dry_run=dry_run)     # pydantic validation
        ...
        return ok(data, "3 files would change.", status="preview")

respond() turns every outcome into the same envelope (models/response.py):
- a ToolResponse from the tool: cut to the size limits, returned as structured content;
- any exception: an 'error' envelope with code, message and hint, and isError=true.
It also puts the tool under a time limit (utils/deadline.py) with a hard backstop.
"""

from __future__ import annotations

import functools
import json
import logging
import zipfile
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Final, Literal, ParamSpec, TypeVar

import anyio
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from ..config import get_settings
from ..models.errors import DEFAULT_HINTS, ErrorCode, HebrewDoctorError
from ..models.response import ErrorInfo, Page, Status, ToolResponse
from ..utils.deadline import Deadline, deadline
from ..utils.output import enforce_size

P = ParamSpec("P")
T = TypeVar("T")

log = logging.getLogger("hebrew_doctor")

TimeLimit = Literal["tool", "extract", "none"]
BACKSTOP_GRACE: Final = 30.0  # seconds after the deadline before the hard backstop answers


# ---------- building answers ----------


def page(items: Sequence[T]) -> Page[T]:
    """A list cut to max_items, with the full count."""
    limit = get_settings().max_items
    return Page(total=len(items), items=list(items[:limit]), truncated=len(items) > limit)


def ok(data: T, message: str, status: Status = "success") -> ToolResponse[T]:
    return ToolResponse(success=True, status=status, message=message, data=data)


def change_status(dry_run: bool, would_change: int, failed: int = 0) -> Status:
    """preview / no_changes / success / partial, the same way in every tool."""
    if would_change == 0 and failed == 0:
        return "no_changes"
    if dry_run:
        return "preview"
    if failed and would_change:
        return "partial"
    if failed:
        return "error"
    return "success"


def finish(data: T, message: str, status: Status, failed: Sequence[str] = ()) -> ToolResponse[T]:
    """ok(), or an error when every item failed (the data still says what was tried)."""
    if status == "error":
        first = f" First failure: {failed[0]}" if failed else ""
        return fail("file_error", message + first, data=data)
    return ok(data, message, status)


def fail(code: ErrorCode, message: str, hint: str | None = None, *, details: list[dict[str, str]] | None = None,
         data: Any = None) -> ToolResponse[Any]:
    return ToolResponse(
        success=False,
        status="error",
        message=message,
        data=data,
        error=ErrorInfo(code=code, message=message, hint=hint or DEFAULT_HINTS[code], details=details),
    )


def _validation_details(exc: ValidationError) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    for e in exc.errors():
        field = ".".join(str(p) for p in e["loc"]) or "input"
        message = str(e["msg"]).removeprefix("Value error, ")
        details.append({"field": field, "message": message})
    return details


def error_response(exc: BaseException) -> ToolResponse[Any]:
    """Map an exception to an error envelope. Unexpected exceptions never show their details."""
    if isinstance(exc, ValidationError):
        details = _validation_details(exc)
        summary = "; ".join(f"{d['field']}: {d['message']}" for d in details)
        return fail("invalid_input", f"Invalid input: {summary}", details=details)
    if isinstance(exc, HebrewDoctorError):
        return fail(exc.code, exc.message, exc.hint, details=exc.details, data=exc.progress)
    if isinstance(exc, PermissionError):
        return fail("file_locked", f"The file is locked or not accessible: {exc}")
    if isinstance(exc, zipfile.BadZipFile):
        return fail("bad_zip", f"Not a valid ZIP file: {exc}")
    if isinstance(exc, OSError):
        return fail("file_error", f"A file operation failed: {exc}")
    if isinstance(exc, ValueError):
        return fail("invalid_input", str(exc))
    log.error("Unexpected error in a tool", exc_info=exc)  # stderr only, never to the client
    return fail("internal_error", "An unexpected error happened inside the server.")


def _timeout_message(exc: HebrewDoctorError, d: Deadline | None) -> None:
    """Add the progress to a timeout message: 'Stopped after 120 seconds: 37 of 120 done.'"""
    progress = exc.progress or {}
    if "done" in progress and "total" in progress:
        exc.args = (f"{exc.message} {progress['done']} of {progress['total']} were done before stopping.",)
        if progress.get("op_id"):
            exc.hint = (f"The finished part is saved (undo with op_id {progress['op_id']}). {exc.hint}")


# ---------- sending answers ----------


def to_result(response: ToolResponse[Any]) -> CallToolResult:
    """The envelope, cut to the size limits, as MCP structured content plus the same JSON as text."""
    settings = get_settings()
    answer = enforce_size(
        response.model_dump(mode="json", by_alias=True),
        field_limit=settings.max_field_chars,
        text_limit=settings.max_text_chars,
        max_bytes=settings.max_output_bytes,
    )
    if answer["truncated"] and isinstance(answer.get("data"), dict) and "data.text" in answer["truncation"]["fields"]:
        if answer["data"].get("written_to_clipboard"):
            answer["message"] += " The full text was put on the clipboard; only its start is shown here."
        else:
            answer["message"] += (" The text is too long to return. Call again with write_clipboard=true, "
                                  "or save it to a file and use path=.")
    text = json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=answer,
        is_error=not answer["success"],
    )


def _seconds(limit: TimeLimit) -> float | None:
    settings = get_settings()
    if limit == "tool":
        return settings.tool_timeout
    if limit == "extract":
        return settings.extract_timeout
    return None


def respond(time_limit: TimeLimit = "tool") -> Callable[
    [Callable[P, Awaitable[ToolResponse[T]]]], Callable[P, Awaitable[CallToolResult]]
]:
    """Wrap a tool: time limit, error envelope, size limit. The tool's signature is kept for MCP."""

    def decorate(func: Callable[P, Awaitable[ToolResponse[T]]]) -> Callable[P, Awaitable[CallToolResult]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
            seconds = _seconds(time_limit)
            with deadline(seconds) as d:
                try:
                    with anyio.fail_after(seconds + BACKSTOP_GRACE if seconds is not None else None):
                        response: ToolResponse[Any] = await func(*args, **kwargs)
                except TimeoutError:
                    # The hard backstop: one step is stuck (a disk that does not answer, say).
                    # The worker stops by itself at its next checkpoint.
                    if d is not None:
                        d.cancel()
                    response = fail(
                        "timeout",
                        f"The operation did not stop within {seconds:g} seconds.",
                        "The operation is still stopping; call list_operations in a minute to see what was done.",
                    )
                except Exception as exc:  # every error becomes an envelope
                    if isinstance(exc, HebrewDoctorError) and exc.code in ("timeout", "shutting_down"):
                        _timeout_message(exc, d)
                    response = error_response(exc)
            return to_result(response)

        return wrapper

    return decorate
