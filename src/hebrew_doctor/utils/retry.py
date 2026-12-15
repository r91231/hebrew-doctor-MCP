"""Retry an action that Windows blocks for a moment."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from time import sleep  # a module name of its own, so tests can patch it without touching time.sleep
from typing import TypeVar

T = TypeVar("T")

# Windows sometimes blocks a file for a moment, for example while an antivirus scans a
# file that was just renamed. Such blocks (PermissionError) are retried after these pauses.
RETRY_DELAYS: tuple[float, ...] = (0.1, 0.2, 0.4, 0.8, 1.5)


def with_retry(action: Callable[[], T], delays: Sequence[float] | None = None) -> T:
    """Run action; on PermissionError wait and try again. The last try raises its error."""
    for delay in RETRY_DELAYS if delays is None else delays:
        try:
            return action()
        except PermissionError:
            sleep(delay)
    return action()
