"""Hebrew names and ZIP files: read a ZIP's names correctly, recover lost names from it, extract it again.

Names whose letters became '?' or '_' can only be recovered from the original ZIP:
plan_from_zip() matches the folder on disk to the list of names inside the ZIP, by
place in the folder tree and by the letters that survived; content and size decide
between similar names.

Functions named plan_* only look and never change anything. extract_zip() changes
the disk, always through a journal Operation so it can be undone.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Final

from ..config import get_settings
from ..models.errors import ExtractError, OperationTimeout
from ..models.filenames import (
    AmbiguousName,
    ExtractPlan,
    ExtractResult,
    Rename,
    RenamePlan,
    UnmatchedName,
    ZipEntry,
    ZipListing,
)
from ..utils.deadline import checkpoint
from ..utils.fs import CHUNK, crc32_file, starts_with
from ..utils.paths import is_within, path_key, same_name, unique_path, windows_safe
from . import journal
from .encoding import UTF8_BOM, plausible_hebrew, read_as_cp1252
from .filenames import deepest_first, looks_broken
from .hebrew import has_hebrew

_ZIP_ENCODINGS: Final[tuple[str, ...]] = ("utf-8", "cp862", "cp1255")
_UTF8_FLAG: Final = 0x800
_WILDCARDS: Final = "?_�"  # in names on disk: any letter may hide here
MAX_ZIPS_TO_SEARCH: Final = 200


# ---------- reading a ZIP ----------


def _decode_all(infos: list[zipfile.ZipInfo], encoding: str) -> list[str] | None:
    names: list[str] = []
    for info in infos:
        if info.flag_bits & _UTF8_FLAG:
            names.append(info.filename)
            continue
        try:
            names.append(info.filename.encode("cp437").decode(encoding))
        except (UnicodeEncodeError, UnicodeDecodeError):
            return None
    return names


def _component_misreads(component_cp437: str) -> tuple[str, ...]:
    """How one name may look after a wrong guess: as cp437, or as Western (cp1252) text."""
    raw = component_cp437.encode("cp437")
    return (component_cp437, read_as_cp1252(raw))


def read_zip_names(zip_path: str | Path) -> ZipListing:
    """List the files in a ZIP with their names in the right encoding."""
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()

    # Python reads unmarked names as cp437. Pick the encoding that makes them real Hebrew.
    best_encoding, best_names, best_score = "cp437", [i.filename for i in infos], 0
    for encoding in _ZIP_ENCODINGS:
        names = _decode_all(infos, encoding)
        if names is None:
            continue
        score = sum(1 for n in names if has_hebrew(n) and plausible_hebrew(n))
        if score > best_score:
            best_encoding, best_names, best_score = encoding, names, score

    entries: dict[str, ZipEntry] = {}
    for index, (info, name) in enumerate(zip(infos, best_names)):
        path = name.replace("\\", "/").strip("/")
        if not path:
            continue
        misread: tuple[str, ...] = ()
        if not info.flag_bits & _UTF8_FLAG:
            misread = _component_misreads(PurePosixPath(info.filename.replace("\\", "/").strip("/")).name)
        is_dir = info.is_dir()
        entries[path] = ZipEntry(
            path, is_dir, 0 if is_dir else info.file_size, misread, index, None if is_dir else info.CRC
        )

    # Folders are often not listed on their own: add them from the files' paths.
    for path in list(entries):
        parent = PurePosixPath(path).parent
        while str(parent) not in (".", ""):
            entries.setdefault(str(parent), ZipEntry(str(parent), True, 0))
            parent = parent.parent
    return ZipListing(best_encoding, list(entries.values()))


# ---------- matching a folder on disk to a ZIP ----------


def _wildcard_pattern(disk_name: str) -> re.Pattern[str] | None:
    if not any(ch in _WILDCARDS for ch in disk_name):
        return None
    # Every lost letter left at least one '_' or '?', so n of them stand for 1 to n letters.
    parts = re.split(f"([{re.escape(_WILDCARDS)}]+)", disk_name)
    regex = "".join(f".{{1,{len(p)}}}" if i % 2 else re.escape(p) for i, p in enumerate(parts))
    return re.compile(regex, re.IGNORECASE | re.DOTALL)


def _name_matches(disk_name: str, entry: ZipEntry) -> bool:
    if same_name(disk_name, entry.name) or same_name(disk_name, windows_safe(entry.name)):
        return True
    if any(same_name(disk_name, m) for m in entry.misread):
        return True
    pattern = _wildcard_pattern(disk_name)
    return bool(pattern and pattern.fullmatch(entry.name))


@dataclass
class _Match:
    renames: list[Rename] = field(default_factory=list)
    ambiguous: list[AmbiguousName] = field(default_factory=list)
    unmatched: list[UnmatchedName] = field(default_factory=list)
    matched: int = 0


def _same_size(path: Path, size: int, entry: ZipEntry) -> bool:
    """Same size as in the ZIP, or 3 bytes more because a UTF-8 signature (BOM) was added."""
    if size == entry.size:
        return True
    if size == entry.size + len(UTF8_BOM):
        return starts_with(path, UTF8_BOM)
    return False


def _narrow_by_content(path: Path, options: list[ZipEntry]) -> list[ZipEntry]:
    """Several ZIP files fit the name: prefer identical content, then the same size."""
    size = path.stat().st_size
    same_size = [e for e in options if _same_size(path, size, e)]
    if len(same_size) > 1 and any(e.size == size for e in same_size):
        crc = crc32_file(path)
        identical = [e for e in same_size if e.size == size and e.crc == crc]
        if len(identical) == 1:
            return identical
    return same_size or options


def _size_note(path: Path, entry: ZipEntry) -> str:
    if path.is_dir() or entry.size == path.stat().st_size:
        return ""
    if _same_size(path, path.stat().st_size, entry):
        return " (a UTF-8 signature was added after extraction)"
    return " (size differs from the ZIP: the file was changed after extraction)"


def _match_dir(disk_dir: Path, zip_dir: str, children: dict[str, list[ZipEntry]], reason: str, out: _Match) -> None:
    checkpoint(str(disk_dir))
    try:
        disk_children = sorted(disk_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    available = list(children.get(zip_dir, []))

    # Exact names first, so they are not taken by a wildcard match.
    pending: list[Path] = []
    for child in disk_children:
        exact = next((e for e in available if e.is_dir == child.is_dir() and same_name(child.name, e.name)), None)
        if exact:
            available.remove(exact)
            out.matched += 1
            if child.is_dir():
                _match_dir(child, exact.path, children, reason, out)
        else:
            pending.append(child)

    for child in pending:
        checkpoint(str(child))
        is_dir = child.is_dir()
        options = [e for e in available if e.is_dir == is_dir and _name_matches(child.name, e)]
        if len(options) > 1 and not is_dir:
            options = _narrow_by_content(child, options)
        if len(options) == 1:
            entry = options[0]
            available.remove(entry)
            out.matched += 1
            new_name = windows_safe(entry.name)
            if new_name != child.name:
                out.renames.append(Rename(child, new_name, reason + _size_note(child, entry)))
            if is_dir:
                _match_dir(child, entry.path, children, reason, out)
        elif len(options) > 1:
            out.ambiguous.append({"path": str(child), "options": [e.name for e in options]})
        elif looks_broken(child.name):
            out.unmatched.append({"path": str(child), "reason": "Nothing in the ZIP matches this name and place."})


def _children(listing: ZipListing) -> dict[str, list[ZipEntry]]:
    children: dict[str, list[ZipEntry]] = {}
    for e in listing.entries:
        children.setdefault(e.parent, []).append(e)
    return children


def _match(folder: Path, listing: ZipListing, zip_name: str) -> _Match:
    """Try both ways the folder may relate to the ZIP, and keep the one that matches more."""
    children = _children(listing)
    reason = f"zip: {zip_name}"

    # 1. The folder holds the ZIP's contents.
    best = _Match()
    _match_dir(folder, "", children, reason, best)

    # 2. The folder is one of the ZIP's top-level folders.
    for top in children.get("", []):
        if not top.is_dir or not (same_name(folder.name, top.name) or _name_matches(folder.name, top)):
            continue
        attempt = _Match(matched=1)
        _match_dir(folder, top.path, children, reason, attempt)
        new_name = windows_safe(top.name)
        if new_name != folder.name:
            attempt.renames.append(Rename(folder, new_name, reason))
        if attempt.matched > best.matched:
            best = attempt
    return best


def plan_from_zip(folder: str | Path, zip_path: str | Path) -> RenamePlan:
    """Rename broken names under a folder to the names stored in the original ZIP. Changes nothing."""
    folder, zip_path = Path(folder), Path(zip_path)
    match = _match(folder, read_zip_names(zip_path), zip_path.name)
    return RenamePlan(renames=deepest_first(match.renames), ambiguous=match.ambiguous, unmatched=match.unmatched)


def find_source_zip(folder: str | Path, search_dirs: list[Path]) -> Path | None:
    """The ZIP file in the folder's parent or in the given folders that best matches the folder."""
    folder = Path(folder)
    seen: set[str] = set()
    zips: list[Path] = []
    for d in [folder.parent, *search_dirs]:
        try:
            for z in Path(d).glob("*.zip"):
                key = path_key(z.resolve())
                if key not in seen:
                    seen.add(key)
                    zips.append(z)
        except OSError:
            continue
    best: Path | None = None
    best_score = 0
    for z in zips[:MAX_ZIPS_TO_SEARCH]:
        checkpoint(str(z))
        try:
            listing = read_zip_names(z)
        except (zipfile.BadZipFile, OSError):
            continue
        match = _match(folder, listing, z.name)
        score = match.matched + len(match.renames)  # names that needed fixing count double
        if match.renames and score > best_score:
            best, best_score = z, score
    return best


# ---------- extracting again ----------


def _limit_text(max_bytes: int) -> str:
    gb = max_bytes / 1024**3
    return f"{gb:g} GB" if gb >= 1 else f"{max_bytes:,} bytes"


def plan_extract(zip_path: str | Path, dest: str | Path) -> ExtractPlan:
    """Check a ZIP and work out where every file goes. Changes nothing."""
    zip_path, dest = Path(zip_path), Path(dest)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ExtractError(f"'{dest}' already exists and is not an empty folder. Choose a new folder.")

    listing = read_zip_names(zip_path)
    plan = ExtractPlan(zip_path, dest, listing.encoding)
    dirs: set[Path] = set()
    for entry in listing.entries:
        parts = PurePosixPath(entry.path).parts
        if not parts or ".." in parts or parts[0].endswith(":") or entry.path.startswith("/"):
            plan.skipped.append(f"{entry.path}: unsafe path, skipped")  # "Zip Slip"
            continue
        target = dest.joinpath(*(windows_safe(p) for p in parts))
        if not is_within(target.resolve(), dest.resolve()):
            plan.skipped.append(f"{entry.path}: unsafe path, skipped")
            continue
        if entry.is_dir:
            dirs.add(target)
        else:
            plan.files.append((entry, target))
            plan.total_size += entry.size
        parent = target.parent
        while parent != dest and is_within(parent, dest):
            dirs.add(parent)
            parent = parent.parent

    max_extract = get_settings().max_extract
    if plan.total_size > max_extract:
        raise ExtractError(
            f"The ZIP would extract to {plan.total_size:,} bytes, more than the {_limit_text(max_extract)} limit.",
            hint="This ZIP is too large to extract here. Raise HEBREW_DOCTOR_MAX_EXTRACT_GB, or extract it with another program.",
        )
    plan.dirs = sorted(dirs, key=lambda p: len(p.parts))
    return plan


def _extract_one(zf: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path, written: int, max_extract: int) -> tuple[str, int]:
    """Copy one entry to a new file. Returns (sha256, bytes written so far). A partial file is removed."""
    h = hashlib.sha256()
    try:
        with zf.open(info) as src, open(target, "xb") as dst:
            for chunk in iter(lambda: src.read(CHUNK), b""):
                written += len(chunk)
                if written > max_extract:
                    raise ExtractError(f"Extraction stopped: more than {_limit_text(max_extract)} came out of the ZIP.")
                h.update(chunk)
                dst.write(chunk)
                checkpoint(str(target))
    except BaseException:
        # Only whole files are left behind: a file cut in the middle is removed.
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return h.hexdigest(), written


def extract_zip(plan: ExtractPlan, op: journal.Operation) -> list[str]:
    """Extract as planned, recording every created folder and file. Returns problems, if any."""
    problems = list(plan.skipped)
    if not plan.dest.exists():
        plan.dest.mkdir(parents=True)
        op.record_created_dir(plan.dest)
    for d in plan.dirs:
        if not d.exists():
            d.mkdir()
            op.record_created_dir(d)

    written = 0
    max_extract = get_settings().max_extract
    with zipfile.ZipFile(plan.zip_path) as zf:
        infos = zf.infolist()
        for entry, target in plan.files:
            checkpoint(str(target))
            target = unique_path(target)
            assert entry.index is not None  # files always come from the ZIP's own list
            try:
                sha, written = _extract_one(zf, infos[entry.index], target, written, max_extract)
            except (ExtractError, OperationTimeout):
                raise
            except (RuntimeError, OSError, zipfile.BadZipFile) as exc:  # e.g. a password-protected file
                problems.append(f"{entry.path}: {exc}")
                continue
            op.record_created_file(target, sha)
    return problems


def extract_with_journal(plan: ExtractPlan) -> ExtractResult:
    """extract_zip inside one journal operation."""
    op = journal.start_operation("extract_zip_hebrew", f"Extract {plan.zip_path.name} to {plan.dest}")
    try:
        problems = extract_zip(plan, op)
    except OperationTimeout as exc:
        files = sum(1 for c in op.changes if c.get("type") == "create_file")
        exc.progress = {"op_id": op.op_id if op.changes else None, "done": files, "total": len(plan.files),
                        "stopped_at": exc.stage}
        raise
    finally:
        journal.commit(op)
    return ExtractResult(files=len(plan.files), problems=problems, op_id=op.op_id if op.changes else None)


def search_and_plan(folder: Path, zip_path: Path | None, search_dirs: list[Path]) -> tuple[Path | None, RenamePlan]:
    """Find the ZIP (unless given) and plan the renames from it. Returns (zip, plan); zip None if not found."""
    if zip_path is None:
        found = find_source_zip(folder, search_dirs)
        allowed = found is not None and any(is_within(found.resolve(), d) for d in search_dirs)
        if not allowed or found is None:
            return None, RenamePlan()
        zip_path = found
    return zip_path, plan_from_zip(folder, zip_path)
