"""The server's "black box": backups, a change journal, and undo.

Every tool that changes files does it through an Operation:

    op = start_operation("fix_encoding", "Convert 3 files")
    try:
        op.apply_content_change(path, new_bytes)   # backup + atomic write + record
        op.apply_rename(old, new)                  # rename + record
    finally:
        commit(op)                                 # one JSON line in journal.jsonl

undo(op_id) walks the changes in reverse. Before restoring a file it compares the
file's SHA-256 with the hash recorded right after the fix: if the user edited the
file since, it is left alone and the backup location is reported instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

DATA_DIR_ENV = "HEBREW_DOCTOR_DATA_DIR"


class JournalError(Exception):
    pass


def data_dir() -> Path:
    env = os.environ.get(DATA_DIR_ENV)
    if env:
        base = Path(env)
    elif os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "hebrew-doctor"
    else:
        base = Path.home() / ".hebrew-doctor"
    base.mkdir(parents=True, exist_ok=True)
    return base


def journal_path() -> Path:
    return data_dir() / "journal.jsonl"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# Windows sometimes blocks a file for a moment, for example while an antivirus scans a
# file that was just renamed. Such blocks (PermissionError) are retried after these pauses.
RETRY_DELAYS = (0.1, 0.2, 0.4, 0.8, 1.5)


def _with_retry(action):
    for delay in RETRY_DELAYS:
        try:
            return action()
        except PermissionError:
            time.sleep(delay)
    return action()  # last try: a lasting block raises its error


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write to a temporary file in the same folder, then replace the target in one step."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".hebrew-doctor-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        _with_retry(lambda: os.replace(tmp, path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _same_entry(a: Path, b: Path) -> bool:
    """True when a and b are the same directory entry (e.g. a case-only rename on Windows)."""
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def _name_on_disk(path: Path) -> str | None:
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
    case_only = old.parent == new.parent and old.name != new.name and _same_entry(old, new)
    if not case_only:
        _with_retry(lambda: os.rename(old, new))
        return
    tmp = old.with_name(f".hebrew-doctor-{secrets.token_hex(4)}.tmp")
    _with_retry(lambda: os.rename(old, tmp))
    try:
        _with_retry(lambda: os.rename(tmp, new))
    except BaseException:
        os.rename(tmp, old)  # give the old name back
        raise
    if _name_on_disk(new) != new.name:
        raise OSError(f"Renaming '{old.name}' to '{new.name}' did not take effect on this drive.")


@dataclass
class Operation:
    op_id: str
    tool: str
    description: str
    time: str
    changes: list[dict[str, Any]] = field(default_factory=list)

    @property
    def backup_dir(self) -> Path:
        return data_dir() / "backups" / self.op_id

    def backup_file(self, path: Path) -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        dest = self.backup_dir / f"{len(self.changes) + 1:04d}.bak"
        shutil.copy2(path, dest)
        return dest

    def apply_content_change(self, path: Path, new_data: bytes) -> None:
        path = Path(path)
        backup = self.backup_file(path)
        write_bytes_atomic(path, new_data)
        self.changes.append(
            {
                "type": "content",
                "path": str(path),
                "backup": str(backup),
                "sha256_after": sha256_bytes(new_data),
            }
        )

    def apply_rename(self, old: Path, new: Path) -> None:
        old, new = Path(old), Path(new)
        if new.exists() and not _same_entry(old, new):
            raise JournalError(f"Cannot rename '{old.name}' to '{new.name}': the name is already taken.")
        rename_entry(old, new)
        self.changes.append({"type": "rename", "old_path": str(old), "new_path": str(new)})

    def record_created_file(self, path: Path, sha256: str) -> None:
        self.changes.append({"type": "create_file", "path": str(path), "sha256": sha256})

    def record_created_dir(self, path: Path) -> None:
        self.changes.append({"type": "create_dir", "path": str(path)})


def start_operation(tool: str, description: str = "") -> Operation:
    now = datetime.now()
    op_id = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    return Operation(op_id=op_id, tool=tool, description=description, time=now.isoformat(timespec="seconds"))


def _append(entry: dict[str, Any]) -> None:
    with open(journal_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def commit(op: Operation) -> bool:
    """Write the operation to the journal. Operations with no changes are not recorded."""
    if not op.changes:
        return False
    _append(
        {
            "kind": "operation",
            "op_id": op.op_id,
            "tool": op.tool,
            "description": op.description,
            "time": op.time,
            "changes": op.changes,
        }
    )
    return True


def _entries() -> list[dict[str, Any]]:
    path = journal_path()
    if not path.exists():
        return []
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return entries


def list_operations(limit: int = 20) -> list[dict[str, Any]]:
    """Most recent operations first, with whether each was already undone."""
    entries = _entries()
    undone = {e["op_id"] for e in entries if e.get("kind") == "undo"}
    ops = [e for e in entries if e.get("kind") == "operation"]
    result = []
    for e in reversed(ops[-limit:] if limit > 0 else ops):
        result.append(
            {
                "op_id": e["op_id"],
                "tool": e["tool"],
                "description": e.get("description", ""),
                "time": e["time"],
                "changes": len(e["changes"]),
                "undone": e["op_id"] in undone,
            }
        )
    return result


def _undo_change(change: dict[str, Any]) -> tuple[bool, str]:
    kind = change["type"]
    if kind == "content":
        path, backup = Path(change["path"]), Path(change["backup"])
        if not backup.exists():
            return False, f"{path}: backup file is missing ({backup})."
        if not path.exists():
            return False, f"{path}: the file no longer exists. Backup kept at {backup}."
        if sha256_file(path) != change["sha256_after"]:
            return False, f"{path}: the file was edited after the fix, so it was not overwritten. Backup kept at {backup}."
        write_bytes_atomic(path, backup.read_bytes())
        return True, f"{path}: restored."
    if kind == "rename":
        old, new = Path(change["old_path"]), Path(change["new_path"])
        if not new.exists():
            return False, f"{new}: no longer exists, could not rename back to '{old.name}'."
        if old.exists() and not _same_entry(old, new):
            return False, f"{new}: could not rename back, '{old.name}' already exists."
        rename_entry(new, old)
        return True, f"{new.name} -> {old.name}"
    if kind == "create_file":
        path = Path(change["path"])
        if not path.exists():
            return True, f"{path}: already gone."
        if sha256_file(path) != change["sha256"]:
            return False, f"{path}: was edited after extraction, so it was not deleted."
        path.unlink()
        return True, f"{path}: removed."
    if kind == "create_dir":
        path = Path(change["path"])
        if not path.exists():
            return True, f"{path}: already gone."
        try:
            path.rmdir()
        except OSError:
            return False, f"{path}: folder is not empty, so it was kept."
        return True, f"{path}: removed."
    return False, f"Unknown change type '{kind}'."


def undo(op_id: str) -> dict[str, Any]:
    entries = _entries()
    op = next((e for e in entries if e.get("kind") == "operation" and e["op_id"] == op_id), None)
    if op is None:
        raise JournalError(f"No operation with id '{op_id}'. Use list_operations to see the ids.")
    if any(e.get("kind") == "undo" and e["op_id"] == op_id for e in entries):
        raise JournalError(f"Operation '{op_id}' was already undone.")

    restored, skipped = [], []
    for change in reversed(op["changes"]):
        try:
            ok, message = _undo_change(change)
        except OSError as exc:
            ok, message = False, f"{change.get('path') or change.get('new_path')}: {exc}"
        (restored if ok else skipped).append(message)

    _append(
        {
            "kind": "undo",
            "op_id": op_id,
            "time": datetime.now().isoformat(timespec="seconds"),
            "restored": len(restored),
            "skipped": len(skipped),
        }
    )
    return {"op_id": op_id, "restored": restored, "skipped": skipped}
