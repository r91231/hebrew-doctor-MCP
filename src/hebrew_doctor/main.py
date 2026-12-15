"""Entry point: Claude Desktop runs `hebrew-doctor`, which talks MCP through stdin/stdout."""

from __future__ import annotations

import logging
import signal
import sys
from types import FrameType

from . import tools  # noqa: F401  # registers every tool on the server
from .config import get_settings
from .server import server

__all__ = ["main", "server"]  # server with its tools registered: what tests and clients import
from .utils.deadline import request_shutdown

log = logging.getLogger("hebrew_doctor")


def _on_signal(signum: int, frame: FrameType | None) -> None:
    """Graceful stop: running tools stop at their next checkpoint and commit their journal."""
    request_shutdown()
    raise KeyboardInterrupt


def main() -> None:
    """Start the server. A wrong setting stops it right away, with the field's name."""
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        get_settings()
    except Exception as exc:  # pydantic ValidationError: name the field, then stop
        print(f"hebrew-doctor: invalid configuration (.env or environment):\n{exc}", file=sys.stderr)
        raise SystemExit(2) from None
    signal.signal(signal.SIGTERM, _on_signal)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        request_shutdown()  # stdin closed or interrupted: let running tools stop cleanly


if __name__ == "__main__":
    main()
