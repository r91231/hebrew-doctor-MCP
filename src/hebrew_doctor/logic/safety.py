"""Restrict the server to folders the user explicitly allowed."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from ..config import ENV_PREFIX, get_settings
from ..models.errors import SafetyError
from ..utils.paths import is_within

ALLOWED_DIRS_ENV = f"{ENV_PREFIX}ALLOWED_DIRS"

PathKind = Literal["any", "file", "folder"]


def allowed_dirs() -> list[Path]:
    """The folders in HEBREW_DOCTOR_ALLOWED_DIRS (environment or .env), resolved."""
    return list(get_settings().allowed_dirs)


def resolve_allowed(path: str | Path, must_exist: bool = True, kind: PathKind = "any") -> Path:
    """Resolve a user-supplied path and make sure it lies inside an allowed folder.

    Resolving first means '..' segments and links that lead outside are caught.
    """
    dirs = allowed_dirs()
    if not dirs:
        raise SafetyError(
            f"No allowed folders are configured. Set {ALLOWED_DIRS_ENV} to a ';'-separated list of folders "
            "(in the .env file, or in claude_desktop_config.json).",
            code="not_configured",
        )
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise SafetyError(f"Please give an absolute path, not '{path}'.", code="invalid_input",
                          hint="Give the full path, for example D:\\Docs\\list.csv.")
    p = p.resolve()
    if not any(is_within(p, d) for d in dirs):
        allowed = "; ".join(str(d) for d in dirs)
        raise SafetyError(
            f"'{p}' is outside the allowed folders ({allowed}).",
            code="outside_allowed",
            hint=f"Use a path inside: {allowed}. Or ask the user to add the folder to {ALLOWED_DIRS_ENV}.",
        )
    if must_exist and not p.exists():
        raise SafetyError(f"'{p}' does not exist.", code="not_found")
    if kind == "folder" and p.exists() and not p.is_dir():
        raise SafetyError(f"'{p}' is not a folder.", code="not_a_folder")
    if kind == "file" and p.exists() and not p.is_file():
        raise SafetyError(f"'{p}' is not a file.", code="not_a_file")
    return p


def is_allowed(path: Path) -> bool:
    return any(is_within(path.resolve(), d) for d in allowed_dirs())
