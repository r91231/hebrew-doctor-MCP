"""Restrict the server to folders the user explicitly allowed."""

from __future__ import annotations

import os
from pathlib import Path

ALLOWED_DIRS_ENV = "HEBREW_DOCTOR_ALLOWED_DIRS"


class SafetyError(Exception):
    """A path is outside the allowed folders, or no folders were configured."""


def allowed_dirs() -> list[Path]:
    """Folders listed in HEBREW_DOCTOR_ALLOWED_DIRS, separated by ';'."""
    raw = os.environ.get(ALLOWED_DIRS_ENV, "")
    dirs = []
    for part in raw.split(";"):
        part = part.strip().strip('"')
        if part:
            dirs.append(Path(part).expanduser().resolve())
    return dirs


def _key(path: Path) -> str:
    return os.path.normcase(str(path))


def is_within(path: Path, root: Path) -> bool:
    p, r = _key(path), _key(root)
    if p == r:
        return True
    return p.startswith(r.rstrip("\\/") + os.sep)


def resolve_allowed(path: str | Path, must_exist: bool = True) -> Path:
    """Resolve a user-supplied path and make sure it lies inside an allowed folder.

    Resolving first means '..' segments and links that lead outside are caught.
    """
    dirs = allowed_dirs()
    if not dirs:
        raise SafetyError(
            f"No allowed folders are configured. Set the environment variable {ALLOWED_DIRS_ENV} "
            "to a ';'-separated list of folders (for example in claude_desktop_config.json)."
        )
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise SafetyError(f"Please give an absolute path, not '{path}'.")
    p = p.resolve()
    if not any(is_within(p, d) for d in dirs):
        allowed = "; ".join(str(d) for d in dirs)
        raise SafetyError(f"'{p}' is outside the allowed folders ({allowed}).")
    if must_exist and not p.exists():
        raise SafetyError(f"'{p}' does not exist.")
    return p
