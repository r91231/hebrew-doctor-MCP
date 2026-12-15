"""Fix Hebrew that came out reversed when copied from a PDF: "םולש" -> "שלום".

Many PDFs store each line in display order (left to right, as it is drawn) instead
of reading order. Copied text then shows every Hebrew word backwards, while numbers
and English, which are drawn left to right anyway, stay correct.

The fix for one line:
1. Split the line into runs: Hebrew, left-to-right (English and numbers, together with
   the spaces and signs between them, like "Microsoft Word" or "3.5"), and neutral
   (spaces and punctuation).
2. Reverse the order of the runs.
3. Reverse the characters inside Hebrew and neutral runs (a letter keeps its niqqud),
   and mirror brackets. Left-to-right runs are kept as they are.

Doing this twice gives back the original line, which the tests rely on.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Final, Literal

from ..models.errors import HebrewDoctorError
from ..models.results import ReverseResult
from . import journal
from .encoding import UTF8_BOM
from .hebrew import FINAL_LETTERS, REGULAR_WITH_FINAL, has_hebrew, is_hebrew_letter
from .layout import COMMON_HEBREW

MIRROR: Final[dict[str, str]] = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<"}

# Signs that belong to the number next to them: "10%", "25°", "₪100", "$5".
_NUMBER_SIGNS: Final[frozenset[str]] = frozenset("%°₪$€")

RunKind = Literal["hebrew", "ltr", "neutral"]
HEBREW: Final[RunKind] = "hebrew"
LTR: Final[RunKind] = "ltr"
NEUTRAL: Final[RunKind] = "neutral"


# ---------- splitting a line ----------


def _units(line: str) -> list[str]:
    """Characters, with each vowel mark (niqqud) attached to the letter before it."""
    units: list[str] = []
    for ch in line:
        if units and unicodedata.category(ch).startswith("M"):
            units[-1] += ch
        else:
            units.append(ch)
    return units


def _kind(unit: str) -> RunKind:
    ch = unit[0]
    if is_hebrew_letter(ch) or ch in "׳״":  # letters, geresh and gershayim
        return HEBREW
    if ch.isalnum():
        return LTR
    return NEUTRAL


def split_runs(line: str) -> list[tuple[RunKind, list[str]]]:
    """Split a line into runs of (kind, units)."""
    units = _units(line)
    kinds: list[RunKind] = [_kind(u) for u in units]

    # Signs stuck to a number belong to it: "10%".
    for i, u in enumerate(units):
        if u in _NUMBER_SIGNS and (
            (i > 0 and units[i - 1][0].isdigit()) or (i + 1 < len(units) and units[i + 1][0].isdigit())
        ):
            kinds[i] = LTR

    runs: list[tuple[RunKind, list[str]]] = []
    for u, k in zip(units, kinds):
        if runs and runs[-1][0] == k:
            runs[-1][1].append(u)
        else:
            runs.append((k, [u]))

    # Spaces and signs between two left-to-right runs are part of them:
    # "Microsoft Word", "3.5", "14:30", "www.site.com".
    merged: list[tuple[RunKind, list[str]]] = []
    for i, (k, us) in enumerate(runs):
        between_ltr = k == NEUTRAL and 0 < i < len(runs) - 1 and runs[i - 1][0] == LTR and runs[i + 1][0] == LTR
        if between_ltr:
            k = LTR
        if merged and merged[-1][0] == LTR and k == LTR:
            merged[-1][1].extend(us)
        else:
            merged.append((k, list(us)))
    return merged


# ---------- fixing a line ----------


def fix_line(line: str) -> str:
    """Turn one line from display order into reading order (and back: doing it twice changes nothing)."""
    out: list[str] = []
    for kind, units in reversed(split_runs(line)):
        if kind == LTR:
            out.append("".join(units))
        else:
            out.append("".join(MIRROR.get(u, u) for u in reversed(units)))
    return "".join(out)


# ---------- does a line look reversed? ----------


def _hebrew_words(line: str) -> list[str]:
    words: list[str] = []
    current: list[str] = []
    for ch in line:
        if is_hebrew_letter(ch):
            current.append(ch)
        elif unicodedata.category(ch).startswith("M") and current:
            continue  # niqqud does not split a word
        else:
            if current:
                words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def reversal_score(line: str) -> int:
    """Positive: the line looks reversed. Negative: it looks correct. 0: no signs either way."""
    score = 0
    for word in _hebrew_words(line):
        if len(word) < 2:
            continue
        if word[0] in FINAL_LETTERS:
            score += 2  # "םולש": a final letter at the start of a word
        if word[-1] in FINAL_LETTERS:
            score -= 2  # "שלום": a final letter where it belongs
        elif word[-1] in REGULAR_WITH_FINAL:
            score += 1  # "בתכמ": a word that started with מ/נ/כ/פ/צ, now at the end
        if word in COMMON_HEBREW:
            score -= 1
        elif word[::-1] in COMMON_HEBREW:
            score += 1  # "הדות" is "תודה" backwards
    stripped = line.strip()
    if stripped and stripped[0] in ".,:;!?" and has_hebrew(stripped):
        score += 1  # ".םולש": the period of the sentence ended up at the start
    return score


# ---------- the whole text ----------


def _split_ending(line: str) -> tuple[str, str]:
    body = line.rstrip("\r\n")
    return body, line[len(body):]


def fix_reversed(text: str, force: bool = False) -> ReverseResult:
    """Fix every line that looks reversed. Line endings and line order are kept.

    Lines with no signs either way follow the rest of the text. With force=True every
    line that contains Hebrew is treated as reversed (the user knows it came from a PDF).
    """
    lines = text.splitlines(keepends=True)
    scores = [reversal_score(_split_ending(line)[0]) for line in lines]
    reversed_lines = sum(s > 0 for s in scores)
    correct_lines = sum(s < 0 for s in scores)
    document_is_reversed = reversed_lines > correct_lines

    out: list[str] = []
    changes: list[tuple[int, str, str]] = []
    for number, (line, score) in enumerate(zip(lines, scores), start=1):
        body, ending = _split_ending(line)
        should_fix = has_hebrew(body) and (force or score > 0 or (score == 0 and document_is_reversed))
        if should_fix:
            fixed = fix_line(body)
            if fixed != body:
                changes.append((number, body, fixed))
                body = fixed
        out.append(body + ending)
    return ReverseResult("".join(out), changes)


# ---------- a file ----------


def read_utf8_file(path: Path) -> tuple[bytes, str]:
    """The file's bytes and its text. Only UTF-8 files can be fixed in place."""
    data = path.read_bytes()
    try:
        return data, data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HebrewDoctorError(
            f"'{path.name}' is not a UTF-8 text file. Run fix_encoding on it first.", code="needs_encoding_fix"
        ) from None


def plan_reversed_file(path: Path, force: bool = False) -> ReverseResult:
    """What fix_reversed would change in a file. Changes nothing."""
    _, text = read_utf8_file(path)
    return fix_reversed(text, force=force)


def apply_reversed_file(path: Path, force: bool = False) -> tuple[ReverseResult, str | None]:
    """Fix the reversed lines in a file, with a backup and a journal entry. Returns (result, op_id)."""
    data, text = read_utf8_file(path)  # read again: the file may have changed since the preview
    result = fix_reversed(text, force=force)
    if not result.changed:
        return result, None
    new_data = (UTF8_BOM if data.startswith(UTF8_BOM) else b"") + result.text.encode("utf-8")
    op = journal.start_operation("fix_reversed", f"Fix reversed Hebrew in {path.name}")
    try:
        op.apply_content_change(path, new_data)
    finally:
        journal.commit(op)
    return result, op.op_id
