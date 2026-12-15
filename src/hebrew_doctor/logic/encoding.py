"""Detect Hebrew text files with a wrong or legacy encoding, and convert them to UTF-8.

Three kinds of gibberish are recognised:

1. legacy_cp1255    The file is stored in the old Windows Hebrew encoding (cp1255).
                    Programs that guess a Western encoding show it as "ùìåí".
2. mojibake_cp1255  Someone opened such a file, saw "ùìåí" and saved it: the
                    gibberish itself is now stored, as valid UTF-8.
3. mojibake_utf8    The opposite: UTF-8 Hebrew that was read as Western and saved,
                    so it shows as "×©×œ×•×".

diagnose_bytes() and convert() only work on bytes in memory and never touch the disk.
plan_encoding_fixes() reads files and changes nothing; apply_encoding_fixes() writes,
always through a journal Operation so the change can be undone.

Known limit: a file that mixes correct Hebrew with saved gibberish is reported as
correct, because the fix is decided for the whole file at once.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from ..config import get_settings
from ..models.errors import OperationTimeout
from ..models.results import Confidence, Diagnosis, DiagnosisKind, EncodingFixResult, EncodingPlan
from ..utils.deadline import checkpoint
from ..utils.paths import iter_files
from . import journal
from .hebrew import has_hebrew, is_hebrew_char

TEXT_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {".txt", ".csv", ".srt", ".sub", ".vtt", ".md", ".html", ".htm", ".xml", ".json", ".ini", ".log"}
)
UTF8_BOM: Final = b"\xef\xbb\xbf"


# ---------- a lenient cp1252 (Western) table ----------
# cp1252 has five bytes with no character (0x81, 0x8D, 0x8F, 0x90, 0x9D). Programs that
# misread a file usually turn them into invisible control characters with the same number.
# Python's own cp1252 refuses them, so build a table that accepts them in both directions.

_BYTE_TO_CP1252: list[str] = []
for _b in range(256):
    try:
        _BYTE_TO_CP1252.append(bytes([_b]).decode("cp1252"))
    except UnicodeDecodeError:
        _BYTE_TO_CP1252.append(chr(_b))
_CP1252_TO_BYTE = {ch: b for b, ch in enumerate(_BYTE_TO_CP1252)}


def read_as_cp1252(data: bytes) -> str:
    """How a program that assumes the Western encoding shows these bytes."""
    return "".join(map(_BYTE_TO_CP1252.__getitem__, data))


def cp1252_bytes(text: str) -> bytes | None:
    """Turn text back into the bytes it was read from as Western text; None if impossible."""
    try:
        return bytes(map(_CP1252_TO_BYTE.__getitem__, text))
    except KeyError:
        return None


def _try_decode(data: bytes | None, encoding: str) -> str | None:
    if data is None:
        return None
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


# ---------- does a candidate fix look like real Hebrew? ----------

# A word: letters, plus Hebrew vowel marks so that niqqud does not split words.
_WORD = re.compile(r"(?:[^\W\d_]|[֑-ׇ])+")


def _word_stats(text: str) -> tuple[int, int]:
    """(Hebrew words, mixed words). A mixed word has both Hebrew and other letters, like 'cafי'."""
    hebrew_words = mixed_words = 0
    for word in _WORD.findall(text):
        hebrew = has_hebrew(word)
        other = any(ch.isalpha() and not is_hebrew_char(ch) for ch in word)
        if hebrew and other:
            mixed_words += 1
        elif hebrew:
            hebrew_words += 1
    return hebrew_words, mixed_words


def plausible_hebrew(text: str) -> Confidence | None:
    """'high' or 'medium' if the text reads as real Hebrew, otherwise None.

    Guards against "fixing" French or Spanish text: there the special letters turn
    into single Hebrew letters stuck inside foreign words ("Où" -> "Oש").
    """
    hebrew_words, mixed_words = _word_stats(text)
    if hebrew_words == 0:
        return None
    if mixed_words * 10 > hebrew_words:  # more than 10% of the words are mixed
        return None
    non_ascii = [ch for ch in text if ord(ch) > 127]
    if non_ascii and sum(map(is_hebrew_char, non_ascii)) / len(non_ascii) < 0.5:
        return None
    return "high" if hebrew_words >= 3 and mixed_words == 0 else "medium"


# ---------- diagnosis ----------


def _sample(before: str, after: str, width: int = 80) -> tuple[str, str]:
    """The first line that contains Hebrew after the fix, before and after."""
    before_lines, after_lines = before.splitlines(), after.splitlines()
    for i, line in enumerate(after_lines):
        if has_hebrew(line) and i < len(before_lines):
            return before_lines[i].strip()[:width], line.strip()[:width]
    return before[:width], after[:width]


def _detector_guess(data: bytes) -> str | None:
    """A second opinion from charset-normalizer. Shown in the preview, never used to decide."""
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(data[:200_000]).best()
        return str(best.encoding) if best else None
    except Exception:  # a second opinion only: never let it break the diagnosis
        return None


def _fixable(
    kind: DiagnosisKind, source: str, before: str, after: str, confidence: Confidence, add_bom: bool, data: bytes
) -> Diagnosis:
    sample_before, sample_after = _sample(before, after)
    return Diagnosis(
        kind=kind,
        source_encoding=source,
        confidence=confidence,
        sample_before=sample_before,
        sample_after=sample_after,
        add_bom=add_bom,
        detector_guess=_detector_guess(data) if kind == "legacy_cp1255" else None,
    )


def diagnose_bytes(data: bytes, is_csv: bool = False) -> Diagnosis:
    """Decide what kind of text these bytes are, and whether they can be fixed. Changes nothing."""
    if not data:
        return Diagnosis("empty")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return Diagnosis("utf16")
    if b"\x00" in data:
        return Diagnosis("binary")
    if max(data) < 128:
        return Diagnosis("ascii")

    text = _try_decode(data, "utf-8-sig")
    if text is None:
        # Not valid UTF-8: an old single-byte encoding. Is it Hebrew?
        hebrew = _try_decode(data, "cp1255")
        confidence = plausible_hebrew(hebrew) if hebrew is not None else None
        if hebrew is not None and confidence:
            return _fixable("legacy_cp1255", "cp1255", read_as_cp1252(data), hebrew, confidence, is_csv, data)
        return Diagnosis("legacy_other", detector_guess=_detector_guess(data))

    # Valid UTF-8. Real Hebrew can not be turned into cp1252 bytes, so these checks
    # only succeed for text made of Western-looking gibberish.
    raw = cp1252_bytes(text)
    candidates: tuple[tuple[DiagnosisKind, str], ...] = (("mojibake_utf8", "utf-8"), ("mojibake_cp1255", "cp1255"))
    for kind, source in candidates:
        fixed = _try_decode(raw, source)
        if fixed is None:
            continue
        fixed = fixed.removeprefix("﻿")
        confidence = plausible_hebrew(fixed)
        if confidence:
            return _fixable(kind, source, text, fixed, confidence, is_csv, data)

    if is_csv and has_hebrew(text) and not data.startswith(UTF8_BOM):
        sample = _sample(text, text)
        return Diagnosis("csv_missing_bom", "utf-8", "high", sample[0], sample[1], add_bom=True)
    return Diagnosis("utf8_ok")


def fixed_text(data: bytes, kind: DiagnosisKind) -> str:
    """The corrected text for a fixable kind."""
    if kind == "legacy_cp1255":
        return data.decode("cp1255")
    text = data.decode("utf-8-sig")
    if kind == "csv_missing_bom":
        return text
    if kind in ("mojibake_cp1255", "mojibake_utf8"):
        source = "cp1255" if kind == "mojibake_cp1255" else "utf-8"
        raw = cp1252_bytes(text)
        if raw is None:
            raise ValueError("The text can no longer be turned back into its original bytes.")
        return raw.decode(source).removeprefix("﻿")
    raise ValueError(f"'{kind}' is not something that can be fixed.")


def convert(data: bytes, diagnosis: Diagnosis) -> bytes:
    """The file's new bytes: UTF-8, with a BOM for CSV files. Line endings are kept as they were."""
    if not diagnosis.needs_fix:
        raise ValueError(f"Nothing to fix: {diagnosis.note}")
    out = fixed_text(data, diagnosis.kind).encode("utf-8")
    return UTF8_BOM + out if diagnosis.add_bom else out


def diagnose_file(path: str | Path) -> Diagnosis:
    """Read a file from disk and diagnose it. Skips unsupported types and very large files."""
    path = Path(path)
    if path.suffix.lower() not in TEXT_EXTENSIONS:
        return Diagnosis("unsupported")
    if path.stat().st_size > get_settings().max_file_size:
        return Diagnosis("too_large")
    return diagnose_bytes(path.read_bytes(), is_csv=path.suffix.lower() == ".csv")


def text_files(path: Path, recursive: bool) -> list[Path]:
    """The file itself, or the text files (by extension) in a folder."""
    return iter_files(path, recursive, TEXT_EXTENSIONS)


# ---------- many files ----------


def plan_encoding_fixes(target: Path, recursive: bool) -> EncodingPlan:
    """Which files under target need converting, and which are unclear. Changes nothing."""
    plan = EncodingPlan()
    single_file = target.is_file()
    for f in text_files(target, recursive):
        checkpoint(str(f))
        d = diagnose_file(f)
        if d.needs_fix:
            plan.to_fix.append((f, d))
        elif d.kind == "legacy_other" or (single_file and d.kind in ("unsupported", "too_large")):
            plan.unclear.append({"path": str(f), "reason": d.note})
    return plan


def apply_encoding_fixes(plan: EncodingPlan) -> EncodingFixResult:
    """Convert the planned files to UTF-8, with backups and one journal entry.

    Each file is diagnosed again just before it is written, because it may have changed
    since the plan. If the time runs out, the files already done stay done and recorded:
    the OperationTimeout carries the progress.
    """
    result = EncodingFixResult()
    op = journal.start_operation("fix_encoding", "Convert files to UTF-8")
    total = len(plan.to_fix)
    try:
        for f, _ in plan.to_fix:
            checkpoint(str(f))
            try:
                data = f.read_bytes()
                d = diagnose_bytes(data, is_csv=f.suffix.lower() == ".csv")
                if d.needs_fix:
                    op.apply_content_change(f, convert(data, d))
                    result.fixed.append(str(f))
            except OSError as exc:
                result.failed.append(f"{f}: {exc}")
    except OperationTimeout as exc:
        exc.progress = {"op_id": op.op_id if op.changes else None, "done": len(result.fixed), "total": total,
                        "stopped_at": exc.stage, "failed": result.failed}
        raise
    finally:
        op.description = f"Convert {len(op.changes)} of {total} file(s) to UTF-8"
        journal.commit(op)
    result.op_id = op.op_id if op.changes else None
    return result
