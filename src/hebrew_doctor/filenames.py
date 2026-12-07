"""Repair Hebrew file and folder names that came out of a ZIP file as gibberish.

A ZIP file stores every name as bytes. Unless the ZIP marks a name as UTF-8, programs
read it with the old DOS table cp437, but the name was often really saved as cp862
(DOS Hebrew), cp1255 (Windows Hebrew) or UTF-8. "שלום" then shows as "Öîàì", "·∞σφ"
or "╫⌐╫£╫ò╫¥". Those names still hold every byte, so suggest_name() can turn them back.

Names with "?" (or "_" on Windows) lost their letters for good. They can only be
recovered from the original ZIP file: plan_from_zip() matches the folder on disk to
the list of names inside the ZIP.

Functions named plan_* only look and never change anything. apply_renames() and
extract_zip() change the disk, always through a journal Operation so they can be undone.
"""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .encoding import UTF8_BOM, cp1252_bytes, plausible_hebrew, read_as_cp1252
from .hebrew import has_hebrew, is_hebrew_char
from .journal import Operation
from .safety import is_within

# (how the name was misread, what it really was), most reliable first.
_CANDIDATES = [
    ("cp437", "utf-8"),
    ("cp437", "cp862"),
    ("cp437", "cp1255"),
    ("cp1252", "cp1255"),
    ("cp1252", "utf-8"),
]
_ZIP_ENCODINGS = ("utf-8", "cp862", "cp1255")
_UTF8_FLAG = 0x800
_LOST = "?�"  # letters that could not be shown
_WILDCARDS = "?_�"  # in names on disk: any letter may hide here
_WINDOWS_FORBIDDEN = '<>:"/\\|?*'
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
MAX_EXTRACT = 2 * 1024**3  # 2 GB
MAX_ZIPS_TO_SEARCH = 200


# ---------- one name ----------


@dataclass
class Suggestion:
    name: str
    misread_as: str
    real_encoding: str
    confidence: str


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


def windows_safe(name: str) -> str:
    """Make a name legal on Windows. '"' becomes the Hebrew gershayim '״' (as in דו״ח)."""
    out = []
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


# ---------- plans ----------


@dataclass
class Rename:
    old: Path
    new_name: str
    reason: str  # e.g. "cp437 -> cp862" or "zip: דוחות.zip"

    @property
    def new(self) -> Path:
        return self.old.with_name(self.new_name)


@dataclass
class RenamePlan:
    renames: list[Rename] = field(default_factory=list)  # deepest first
    unrecoverable: list[dict] = field(default_factory=list)  # {"path", "reason", "contents"}
    ambiguous: list[dict] = field(default_factory=list)  # {"path", "options"}
    unmatched: list[dict] = field(default_factory=list)  # broken names with nothing like them in the ZIP


def _contents(path: Path, limit: int = 10) -> list[str]:
    if not path.is_dir():
        return []
    try:
        return sorted(p.name for p in path.iterdir())[:limit]
    except OSError:
        return []


def _deepest_first(renames: list[Rename]) -> list[Rename]:
    return sorted(renames, key=lambda r: len(r.old.parts), reverse=True)


def _walk(folder: Path, recursive: bool) -> list[Path]:
    paths = [folder]
    if recursive:
        for root, dirs, files in os.walk(folder):
            paths.extend(Path(root) / name for name in dirs + files)
    else:
        paths.extend(folder.iterdir())
    return paths


def plan_renames(folder: str | Path, recursive: bool = True) -> RenamePlan:
    """Find gibberish names under a folder (the folder itself included). Changes nothing."""
    folder = Path(folder)
    plan = RenamePlan()
    for path in _walk(folder, recursive):
        name = path.name
        reason = lost_reason(name)
        if reason:
            plan.unrecoverable.append({"path": str(path), "reason": reason, "contents": _contents(path)})
            continue
        suggestion = suggest_name(name)
        if suggestion:
            new_name = windows_safe(suggestion.name)
            if new_name != name:
                plan.renames.append(Rename(path, new_name, f"{suggestion.misread_as} -> {suggestion.real_encoding}"))
    plan.renames = _deepest_first(plan.renames)
    return plan


def apply_renames(renames: list[Rename], op: Operation) -> tuple[list[tuple[str, str]], list[str]]:
    """Carry out a plan (deepest first). Returns (done as (old, new), failures)."""
    done, failed = [], []
    for r in renames:
        target = unique_path(r.new, r.old)
        try:
            op.apply_rename(r.old, target)
            done.append((str(r.old), str(target)))
        except Exception as exc:  # one locked file should not stop the rest
            failed.append(f"{r.old}: {exc}")
    return done, failed


# ---------- reading a ZIP ----------


@dataclass
class ZipEntry:
    path: str  # with '/' between folders, no trailing '/'
    is_dir: bool
    size: int
    misread: tuple[str, ...] = ()  # how programs that guessed wrong may have shown the name
    index: int | None = None  # position in the ZIP; None for folders that are only implied
    crc: int | None = None  # fingerprint of the content, as stored in the ZIP

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name

    @property
    def parent(self) -> str:
        parent = str(PurePosixPath(self.path).parent)
        return "" if parent == "." else parent


@dataclass
class ZipListing:
    encoding: str  # the encoding chosen for names that are not marked as UTF-8
    entries: list[ZipEntry]


def _decode_all(infos: list[zipfile.ZipInfo], encoding: str) -> list[str] | None:
    names = []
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


def _wildcard_pattern(disk_name: str) -> re.Pattern | None:
    if not any(ch in _WILDCARDS for ch in disk_name):
        return None
    # Every lost letter left at least one '_' or '?', so n of them stand for 1 to n letters.
    parts = re.split(f"([{re.escape(_WILDCARDS)}]+)", disk_name)
    regex = "".join(f".{{1,{len(p)}}}" if i % 2 else re.escape(p) for i, p in enumerate(parts))
    return re.compile(regex, re.IGNORECASE | re.DOTALL)


def _same_name(a: str, b: str) -> bool:
    return os.path.normcase(a) == os.path.normcase(b)


def _name_matches(disk_name: str, entry: ZipEntry) -> bool:
    if _same_name(disk_name, entry.name) or _same_name(disk_name, windows_safe(entry.name)):
        return True
    if any(_same_name(disk_name, m) for m in entry.misread):
        return True
    pattern = _wildcard_pattern(disk_name)
    return bool(pattern and pattern.fullmatch(entry.name))


@dataclass
class _Match:
    renames: list[Rename] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)
    matched: int = 0


def _crc32(path: Path) -> int:
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            crc = zlib.crc32(chunk, crc)
    return crc


def _same_size(path: Path, size: int, entry: ZipEntry) -> bool:
    """Same size as in the ZIP, or 3 bytes more because a UTF-8 signature (BOM) was added."""
    if size == entry.size:
        return True
    if size == entry.size + len(UTF8_BOM):
        with open(path, "rb") as f:
            return f.read(len(UTF8_BOM)) == UTF8_BOM
    return False


def _narrow_by_content(path: Path, options: list[ZipEntry]) -> list[ZipEntry]:
    """Several ZIP files fit the name: prefer identical content, then the same size."""
    size = path.stat().st_size
    same_size = [e for e in options if _same_size(path, size, e)]
    if len(same_size) > 1 and any(e.size == size for e in same_size):
        crc = _crc32(path)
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
    try:
        disk_children = sorted(disk_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    available = list(children.get(zip_dir, []))

    # Exact names first, so they are not taken by a wildcard match.
    pending = []
    for child in disk_children:
        exact = next((e for e in available if e.is_dir == child.is_dir() and _same_name(child.name, e.name)), None)
        if exact:
            available.remove(exact)
            out.matched += 1
            if child.is_dir():
                _match_dir(child, exact.path, children, reason, out)
        else:
            pending.append(child)

    for child in pending:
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
        if not top.is_dir or not (_same_name(folder.name, top.name) or _name_matches(folder.name, top)):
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
    return RenamePlan(renames=_deepest_first(match.renames), ambiguous=match.ambiguous, unmatched=match.unmatched)


def find_source_zip(folder: str | Path, search_dirs: list[Path]) -> Path | None:
    """The ZIP file in the folder's parent or in the given folders that best matches the folder."""
    folder = Path(folder)
    seen, zips = set(), []
    for d in [folder.parent, *search_dirs]:
        try:
            for z in Path(d).glob("*.zip"):
                key = os.path.normcase(str(z.resolve()))
                if key not in seen:
                    seen.add(key)
                    zips.append(z)
        except OSError:
            continue
    best, best_score = None, 0
    for z in zips[:MAX_ZIPS_TO_SEARCH]:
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


@dataclass
class ExtractPlan:
    zip_path: Path
    dest: Path
    encoding: str
    files: list[tuple[ZipEntry, Path]] = field(default_factory=list)
    dirs: list[Path] = field(default_factory=list)  # parents first
    total_size: int = 0
    skipped: list[str] = field(default_factory=list)


class ExtractError(Exception):
    pass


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

    if plan.total_size > MAX_EXTRACT:
        raise ExtractError(f"The ZIP would extract to {plan.total_size:,} bytes, more than the 2 GB limit.")
    plan.dirs = sorted(dirs, key=lambda p: len(p.parts))
    return plan


def extract_zip(plan: ExtractPlan, op: Operation) -> list[str]:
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
    with zipfile.ZipFile(plan.zip_path) as zf:
        infos = zf.infolist()
        for entry, target in plan.files:
            target = unique_path(target)
            h = hashlib.sha256()
            try:
                with zf.open(infos[entry.index]) as src, open(target, "xb") as dst:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        written += len(chunk)
                        if written > MAX_EXTRACT:
                            raise ExtractError("Extraction stopped: more than 2 GB came out of the ZIP.")
                        h.update(chunk)
                        dst.write(chunk)
            except ExtractError:
                op.record_created_file(target, h.hexdigest())
                raise
            except (RuntimeError, OSError, zipfile.BadZipFile) as exc:  # e.g. a password-protected file
                problems.append(f"{entry.path}: {exc}")
                if target.exists():
                    target.unlink()
                continue
            op.record_created_file(target, h.hexdigest())
    return problems
