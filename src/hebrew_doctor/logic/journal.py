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

import json
import secrets
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from ..config import get_settings
from ..models.errors import JournalError
from ..models.journal import Change, OperationEntry, OperationSummary, UndoEntry, UndoResult
from ..utils.fs import rename_entry, same_entry, sha256_bytes, sha256_file, write_bytes_atomic

# Guards journal.jsonl against two threads writing or reading at once.
_journal_lock = threading.Lock()


def data_dir() -> Path:
    base = get_settings().resolved_data_dir
    base.mkdir(parents=True, exist_ok=True)
    return base


def journal_path() -> Path:
    return data_dir() / "journal.jsonl"


@dataclass
class Operation:
    op_id: str
    tool: str
    description: str
    time: str
    changes: list[Change] = field(default_factory=list)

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
            {"type": "content", "path": str(path), "backup": str(backup), "sha256_after": sha256_bytes(new_data)}
        )

    def apply_rename(self, old: Path, new: Path) -> None:
        old, new = Path(old), Path(new)
        if new.exists() and not same_entry(old, new):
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


def _append(entry: OperationEntry | UndoEntry) -> None:
    with _journal_lock, open(journal_path(), "a", encoding="utf-8") as f:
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
    # Any: the lines are JSON from disk, checked by their "kind" before use.
    entries: list[dict[str, Any]] = []
    with _journal_lock, open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict) and "op_id" in entry:
                    entries.append(entry)
    return entries


def _operations(entries: list[dict[str, Any]]) -> list[OperationEntry]:
    return [cast(OperationEntry, e) for e in entries if e.get("kind") == "operation"]


def list_operations(limit: int = 20) -> list[OperationSummary]:
    """Most recent operations first, with whether each was already undone."""
    entries = _entries()
    undone = {e["op_id"] for e in entries if e.get("kind") == "undo"}
    ops = _operations(entries)
    result: list[OperationSummary] = []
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


def _undo_change(change: Change) -> tuple[bool, str]:
    kind = change.get("type")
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
        if old.exists() and not same_entry(old, new):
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


def undo(op_id: str) -> UndoResult:
    """Reverse an operation. Never stopped by a deadline: a half-done undo is worse than a slow one."""
    entries = _entries()
    op = next((e for e in _operations(entries) if e["op_id"] == op_id), None)
    if op is None:
        raise JournalError(f"No operation with id '{op_id}'. Use list_operations to see the ids.", code="op_not_found")
    if any(e.get("kind") == "undo" and e["op_id"] == op_id for e in entries):
        raise JournalError(f"Operation '{op_id}' was already undone.", code="already_undone")

    restored: list[str] = []
    skipped: list[str] = []
    for change in reversed(op["changes"]):
        try:
            done, message = _undo_change(change)
        except OSError as exc:
            done, message = False, f"{change.get('path') or change.get('new_path')}: {exc}"
        (restored if done else skipped).append(message)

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
