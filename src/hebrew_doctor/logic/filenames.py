"""Repair Hebrew file and folder names that came out of a ZIP file as gibberish.

A ZIP file stores every name as bytes. Unless the ZIP marks a name as UTF-8, programs
read it with the old DOS table cp437, but the name was often really saved as cp862
(DOS Hebrew), cp1255 (Windows Hebrew) or UTF-8. "שלום" then shows as "Öîàì", "·∞σφ"
or "╫⌐╫£╫ò╫¥". Those names still hold every byte, so suggest_name() can turn them back.

Names with "?" (or "_" on Windows) lost their letters for good. They can only be
recovered from the original ZIP file: see zip_names.py.

Functions named plan_* only look and never change anything. apply_renames() changes
the disk, always through a journal Operation so it can be undone.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Final

from ..models.errors import OperationTimeout
from ..models.filenames import Rename, RenamePlan, RenameResult, Suggestion
from ..utils.deadline import checkpoint
from ..utils.paths import unique_path, windows_safe
from . import journal
from .encoding import cp1252_bytes, plausible_hebrew
from .hebrew import has_hebrew, is_hebrew_char

# (how the name was misread, what it really was), most reliable first.
_CANDIDATES: Final[tuple[tuple[str, str], ...]] = (
    ("cp437", "utf-8"),
    ("cp437", "cp862"),
    ("cp437", "cp1255"),
    ("cp1252", "cp1255"),
    ("cp1252", "utf-8"),
)
_LOST: Final = "?�"  # letters that could not be shown


# ---------- one name ----------


def _misread_bytes(name: str, misread_as: str) -> bytes | None:
    if misread_as == "cp1252":
        return cp1252_bytes(name)
    try:
        return name.encode(misread_as)
    except UnicodeEncodeError:
        return None


def _mostly_hebrew(text: str) -> bool:
    non_ascii = [ch for ch in text if ord(ch) > 127]
    return bool(non_ascii) and sum(map(is_hebrew_char, non_ascii)) / len(non_ascii) >= 0.9


def suggest_name(name: str) -> Suggestion | None:
    """A Hebrew name hidden in a gibberish name, or None if there is no good suggestion."""
    if name.isascii() or has_hebrew(name):
        return None
    best: Suggestion | None = None
    for misread_as, real in _CANDIDATES:
        raw = _misread_bytes(name, misread_as)
        if raw is None:
            continue
        try:
            fixed = raw.decode(real)
        except UnicodeDecodeError:
            continue
        confidence = plausible_hebrew(fixed)
        if not confidence or not _mostly_hebrew(fixed):
            continue
        if best is None or (confidence == "high" and best.confidence != "high"):
            best = Suggestion(fixed, misread_as, real, confidence)
    return best


def lost_reason(name: str) -> str | None:
    """Why the letters of this name look lost, or None if they do not.

    '?' always means lost letters. '_' is common in ordinary names ("my_file.txt"), so it
    counts only when the name has a run of underscores and no letters at all ("____ 2026.txt").
    """
    if any(ch in _LOST for ch in name):
        return "Letters were replaced by '?'."
    stem = PurePosixPath(name).stem or name
    if "__" in stem and not any(ch.isalpha() for ch in stem):
        return "The name is only '_' (with digits or spaces): its letters were probably lost."
    return None


def is_unrecoverable(name: str) -> bool:
    """The letters were lost: the name can only be recovered from the original ZIP."""
    return lost_reason(name) is not None


def looks_broken(name: str) -> bool:
    """Gibberish or lost letters: a name that needs fixing."""
    return is_unrecoverable(name) or suggest_name(name) is not None


def rename_for(path: Path) -> Rename | None:
    """The rename that fixes one gibberish name, or None."""
    suggestion = suggest_name(path.name)
    if suggestion is None:
        return None
    new_name = windows_safe(suggestion.name)
    if new_name == path.name:
        return None
    return Rename(path, new_name, f"{suggestion.misread_as} -> {suggestion.real_encoding}")


# ---------- plans ----------


def folder_contents(path: Path, limit: int = 10) -> list[str]:
    if not path.is_dir():
        return []
    try:
        return sorted(p.name for p in path.iterdir())[:limit]
    except OSError:
        return []


def deepest_first(renames: list[Rename]) -> list[Rename]:
    return sorted(renames, key=lambda r: len(r.old.parts), reverse=True)


def _walk(folder: Path, recursive: bool) -> list[Path]:
    paths = [folder]
    if recursive:
        for root, dirs, files in os.walk(folder):
            checkpoint(root)
            paths.extend(Path(root) / name for name in dirs + files)
    else:
        paths.extend(folder.iterdir())
    return paths


def plan_renames(folder: str | Path, recursive: bool = True) -> RenamePlan:
    """Find gibberish names under a folder (the folder itself included). Changes nothing."""
    folder = Path(folder)
    plan = RenamePlan()
    for path in _walk(folder, recursive):
        checkpoint(str(path))
        reason = lost_reason(path.name)
        if reason:
            plan.unrecoverable.append({"path": str(path), "reason": reason, "contents": folder_contents(path)})
            continue
        rename = rename_for(path)
        if rename:
            plan.renames.append(rename)
    plan.renames = deepest_first(plan.renames)
    return plan


def plan_path(target: Path, recursive: bool = True) -> RenamePlan:
    """A rename plan for a folder (with everything under it) or for a single file."""
    if target.is_dir():
        return plan_renames(target, recursive)
    plan = RenamePlan()
    rename = rename_for(target)
    if rename:
        plan.renames.append(rename)
    reason = lost_reason(target.name)
    if reason:
        plan.unrecoverable.append({"path": str(target), "reason": reason, "contents": []})
    return plan


def apply_renames(renames: list[Rename], op: journal.Operation) -> tuple[list[tuple[str, str]], list[str]]:
    """Carry out a plan (deepest first). Returns (done as (old, new), failures)."""
    done: list[tuple[str, str]] = []
    failed: list[str] = []
    for r in renames:
        checkpoint(str(r.old))
        target = unique_path(r.new, r.old)
        try:
            op.apply_rename(r.old, target)
            done.append((str(r.old), str(target)))
        except OperationTimeout:
            raise
        except Exception as exc:  # one locked file should not stop the rest
            failed.append(f"{r.old}: {exc}")
    return done, failed


def apply_renames_with_journal(tool: str, action: str, renames: list[Rename]) -> RenameResult:
    """apply_renames inside one journal operation, whose description says what really happened."""
    op = journal.start_operation(tool, action)
    result = RenameResult()
    try:
        result.done, result.failed = apply_renames(renames, op)
    except OperationTimeout as exc:
        done = [(c.get("old_path", ""), c.get("new_path", "")) for c in op.changes]
        exc.progress = {"op_id": op.op_id if op.changes else None, "done": len(done), "total": len(renames),
                        "stopped_at": exc.stage}
        raise
    finally:
        # Described after the fact, so the journal says what really happened.
        op.description = f"{action} ({len(op.changes)} of {len(renames)} names)"
        journal.commit(op)
    result.op_id = op.op_id if result.done else None
    return result


def rename_one(source: Path, new_name: str) -> Rename:
    """The rename of one path to a name the user gave: made Windows-safe, and numbered if taken."""
    target = unique_path(source.with_name(windows_safe(new_name)), source)
    return Rename(source, target.name, "by request")
