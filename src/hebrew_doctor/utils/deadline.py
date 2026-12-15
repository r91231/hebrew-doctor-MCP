"""Cooperative time limits for long operations.

Python cannot safely kill a thread, and stopping in the middle of writing a file would
leave it broken. So long loops call checkpoint() between items. When the time is up (or
the server is shutting down, or the client cancelled), the next checkpoint raises
OperationTimeout. The operation then stops cleanly, keeps what it finished and records it
in the journal.

The deadline travels in a ContextVar, so logic functions need no extra parameter.
anyio copies the context into worker threads, so the deadline reaches them too.
"""

from __future__ import annotations

import threading
from time import monotonic  # a module name of its own, so tests can patch the clock without touching asyncio's
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from ..models.errors import OperationTimeout


class Deadline:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.started = monotonic()
        self._cancelled = threading.Event()  # set from the event loop, read in the worker thread

    @property
    def elapsed(self) -> float:
        return monotonic() - self.started

    def remaining(self) -> float:
        return max(0.0, self.seconds - self.elapsed)

    @property
    def expired(self) -> bool:
        return self._cancelled.is_set() or self.elapsed >= self.seconds

    def cancel(self) -> None:
        """Make the next checkpoint stop, for example when the client cancelled the request."""
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()


_current: ContextVar[Deadline | None] = ContextVar("hebrew_doctor_deadline", default=None)
_shutdown = threading.Event()  # set when the server shuts down


def current() -> Deadline | None:
    return _current.get()


@contextmanager
def deadline(seconds: float | None) -> Iterator[Deadline | None]:
    """Run the block under a time limit. None: no limit (used by undo, which must never stop halfway)."""
    d = Deadline(seconds) if seconds is not None else None
    token = _current.set(d)
    try:
        yield d
    finally:
        _current.reset(token)


def checkpoint(stage: str = "") -> None:
    """Call between items in every long loop. Does nothing when there is no deadline."""
    if _shutdown.is_set():
        raise OperationTimeout("The server is shutting down.", code="shutting_down", stage=stage)
    d = _current.get()
    if d is not None and d.expired:
        if d.cancelled:
            raise OperationTimeout("The request was cancelled.", stage=stage)
        raise OperationTimeout(f"Stopped after {d.seconds:g} seconds.", stage=stage)


def request_shutdown() -> None:
    _shutdown.set()


def shutting_down() -> bool:
    return _shutdown.is_set()


def reset_shutdown() -> None:
    """For tests."""
    _shutdown.clear()
