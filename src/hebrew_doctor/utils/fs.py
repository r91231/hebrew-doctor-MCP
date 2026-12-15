"""File-system helpers: atomic writes, renames that work on every drive, hashes."""

from __future__ import annotations

import hashlib
import os
import secrets
import tempfile
import zlib
from pathlib import Path
from typing import Final

from .retry import with_retry

CHUNK: Final = 1 << 20  # 1 MB


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def crc32_file(path: Path) -> int:
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            crc = zlib.crc32(chunk, crc)
    return crc


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write to a temporary file in the same folder, then replace the target in one step."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".hebrew-doctor-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        with_retry(lambda: os.replace(tmp, path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def same_entry(a: Path, b: Path) -> bool:
    """True when a and b are the same directory entry (e.g. a case-only rename on Windows)."""
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def name_on_disk(path: Path) -> str | None:
    """The entry's name exactly as the folder stores it (with its real letter case)."""
    try:
        names = os.listdir(path.parent)
    except OSError:
        return None
    if path.name in names:
        return path.name
    key = os.path.normcase(path.name)
    return next((n for n in names if os.path.normcase(n) == key), None)


def rename_entry(old: Path, new: Path) -> None:
    """Rename old to new, including a change of letter case only ('eti.txt' -> 'Eti.txt').

    On FAT32 and exFAT drives os.rename ignores a case-only change without any error,
    so such a rename goes through a temporary name in the same folder. Afterwards the
    folder is checked, so a rename that did not happen is never reported as done.
    """
    old, new = Path(old), Path(new)
    case_only = old.parent == new.parent and old.name != new.name and same_entry(old, new)
    if not case_only:
        with_retry(lambda: os.rename(old, new))
        return
    tmp = old.with_name(f".hebrew-doctor-{secrets.token_hex(4)}.tmp")
    with_retry(lambda: os.rename(old, tmp))
    try:
        with_retry(lambda: os.rename(tmp, new))
    except BaseException:
        os.rename(tmp, old)  # give the old name back
        raise
    if name_on_disk(new) != new.name:
        raise OSError(f"Renaming '{old.name}' to '{new.name}' did not take effect on this drive.")


def starts_with(path: Path, prefix: bytes) -> bool:
    with open(path, "rb") as f:
        return f.read(len(prefix)) == prefix
