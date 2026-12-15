"""Path helpers that know nothing about Hebrew: containment, Windows-legal names, free names, file lists."""

from __future__ import annotations

import os
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Final

from .deadline import checkpoint

_WINDOWS_FORBIDDEN: Final = '<>:"/\\|?*'
_WINDOWS_RESERVED: Final[frozenset[str]] = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)


def path_key(path: Path | str) -> str:
    """The path as the file system compares it (Windows ignores letter case)."""
    return os.path.normcase(str(path))


def same_name(a: str, b: str) -> bool:
    return os.path.normcase(a) == os.path.normcase(b)


def is_within(path: Path, root: Path) -> bool:
    """True if path is root itself or lies under it. Both should already be resolved."""
    p, r = path_key(path), path_key(root)
    if p == r:
        return True
    return p.startswith(r.rstrip("\\/") + os.sep)


def windows_safe(name: str) -> str:
    """Make a name legal on Windows. '"' becomes the Hebrew gershayim '״' (as in דו״ח)."""
    out: list[str] = []
    for ch in name:
        if ch == '"':
            out.append("״")
        elif ch in _WINDOWS_FORBIDDEN or ord(ch) < 32:
            out.append("_")
        else:
            out.append(ch)
    safe = "".join(out).rstrip(" .") or "_"
    if safe.split(".")[0].upper() in _WINDOWS_RESERVED:
        safe = "_" + safe
    return safe


def unique_path(target: Path, source: Path | None = None) -> Path:
    """target, or 'name (1).ext', 'name (2).ext'... if the name is taken by another file."""

    def free(p: Path) -> bool:
        if not p.exists():
            return True
        try:
            return source is not None and os.path.samefile(p, source)
        except OSError:
            return False

    if free(target):
        return target
    stem, suffix = (target.stem, target.suffix) if target.suffix and not target.is_dir() else (target.name, "")
    n = 1
    while not free(target.with_name(f"{stem} ({n}){suffix}")):
        n += 1
    return target.with_name(f"{stem} ({n}){suffix}")


def iter_files(path: Path, recursive: bool, extensions: Collection[str] | None = None) -> list[Path]:
    """The file itself, or the files in a folder (sorted), optionally only these extensions (lower case, with dot)."""
    if path.is_file():
        return [path]
    found: Iterator[Path] = path.rglob("*") if recursive else path.iterdir()
    files: list[Path] = []
    for p in found:
        checkpoint("listing files")
        if p.is_file() and (extensions is None or p.suffix.lower() in extensions):
            files.append(p)
    return sorted(files)
