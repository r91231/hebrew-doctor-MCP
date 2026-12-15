"""Keep the event loop free: blocking work runs in worker threads.

    result = await to_thread(plan_renames, folder, recursive)

Read-only work runs in parallel (up to max_workers threads). Work that changes files
holds exclusive_write(), so two operations never change the same files, or the journal,
at the same time.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Final, ParamSpec, TypeVar

import anyio

from ..config import get_settings
from .deadline import current as current_deadline

P = ParamSpec("P")
T = TypeVar("T")

CANCEL_GRACE: Final = 10.0  # seconds to wait, after a cancel, for the worker to reach a checkpoint


class _LoopLocal:
    """A limiter and a lock for the running event loop (tests start a new loop per call)."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._limiter: anyio.CapacityLimiter | None = None
        self._write_lock: anyio.Lock | None = None

    def _refresh(self) -> None:
        loop = asyncio.get_running_loop()
        if loop is not self._loop:
            self._loop = loop
            self._limiter = anyio.CapacityLimiter(get_settings().max_workers)
            self._write_lock = anyio.Lock()

    @property
    def limiter(self) -> anyio.CapacityLimiter:
        self._refresh()
        assert self._limiter is not None
        return self._limiter

    @property
    def write_lock(self) -> anyio.Lock:
        self._refresh()
        assert self._write_lock is not None
        return self._write_lock


_state = _LoopLocal()


async def to_thread(func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run blocking code in a worker thread. The context (and so the deadline) goes with it.

    When the request is cancelled (by the client, or by the hard backstop), the deadline
    is cancelled too, so the thread stops at its next checkpoint. The caller then waits a
    little, shielded, for the thread to finish, so its journal entry is always written.
    """
    finished = threading.Event()

    def run() -> T:
        try:
            return func(*args, **kwargs)
        finally:
            finished.set()

    try:
        return await anyio.to_thread.run_sync(run, abandon_on_cancel=True, limiter=_state.limiter)
    except anyio.get_cancelled_exc_class():
        d = current_deadline()
        if d is not None:
            d.cancel()
        with anyio.CancelScope(shield=True), anyio.move_on_after(CANCEL_GRACE):
            while not finished.is_set():
                await anyio.sleep(0.05)
        raise


@asynccontextmanager
async def exclusive_write() -> AsyncIterator[None]:
    """Only one operation that changes files at a time."""
    async with _state.write_lock:
        yield
