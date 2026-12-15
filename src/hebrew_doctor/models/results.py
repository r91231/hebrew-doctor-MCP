"""Results of the text logic: an encoding diagnosis, a keyboard-layout fix, a reversed-text fix, a scan."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from typing_extensions import TypedDict  # pydantic needs this one on Python < 3.12

DiagnosisKind = Literal[
    "empty",
    "ascii",
    "utf8_ok",
    "utf16",
    "binary",
    "legacy_cp1255",
    "mojibake_cp1255",
    "mojibake_utf8",
    "csv_missing_bom",
    "legacy_other",
    "unsupported",
    "too_large",
]
Confidence = Literal["high", "medium"]
Direction = Literal["auto", "to_hebrew", "to_english"]
DIRECTIONS: Final[tuple[Direction, ...]] = ("auto", "to_hebrew", "to_english")

# Kinds that convert() knows how to fix.
FIXABLE_KINDS: Final[frozenset[DiagnosisKind]] = frozenset(
    {"legacy_cp1255", "mojibake_cp1255", "mojibake_utf8", "csv_missing_bom"}
)

NOTES: Final[dict[DiagnosisKind, str]] = {
    "empty": "The file is empty.",
    "ascii": "Only English letters, digits and symbols: looks the same in every encoding.",
    "utf8_ok": "Valid UTF-8, nothing to fix.",
    "utf16": "A UTF-16 ('Unicode') file. Most programs open it correctly, so it is left alone.",
    "binary": "Not a text file.",
    "legacy_cp1255": "Old Windows Hebrew encoding (cp1255). Shows as gibberish like 'ùìåí' in many programs.",
    "mojibake_cp1255": "Gibberish like 'ùìåí' was saved into the file. It can be turned back into Hebrew.",
    "mojibake_utf8": "Gibberish like '×©×œ×•×' was saved into the file. It can be turned back into Hebrew.",
    "csv_missing_bom": "Valid UTF-8, but Excel will show gibberish without a UTF-8 signature (BOM). Adding it.",
    "legacy_other": "Not UTF-8 and not Hebrew cp1255. Left alone.",
    "unsupported": "This file type is not checked.",
    "too_large": "The file is larger than the size limit and was skipped.",
}


@dataclass
class Diagnosis:
    kind: DiagnosisKind
    source_encoding: str | None = None  # what the bytes really are, for the fixable kinds
    confidence: Confidence | None = None  # for the fixable kinds
    sample_before: str = ""  # one line as it looks now
    sample_after: str = ""  # the same line after the fix
    add_bom: bool = False  # write a UTF-8 signature (for CSV files, so Excel reads them)
    detector_guess: str | None = None  # charset-normalizer's opinion, for the preview only

    @property
    def needs_fix(self) -> bool:
        return self.kind in FIXABLE_KINDS

    @property
    def note(self) -> str:
        return NOTES.get(self.kind, "")


@dataclass
class LayoutResult:
    text: str
    changes: list[tuple[str, str]] = field(default_factory=list)  # (before, after) for every changed word

    @property
    def changed(self) -> bool:
        return bool(self.changes)


@dataclass
class ReverseResult:
    text: str
    changes: list[tuple[int, str, str]] = field(default_factory=list)  # (line number from 1, before, after)

    @property
    def changed(self) -> bool:
        return bool(self.changes)


# ---------- encoding fixes over many files ----------


@dataclass
class EncodingPlan:
    to_fix: list[tuple[Path, Diagnosis]] = field(default_factory=list)
    unclear: list[UnclearFile] = field(default_factory=list)


class UnclearFile(TypedDict):
    path: str
    reason: str


@dataclass
class EncodingFixResult:
    fixed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    op_id: str | None = None


# ---------- scanning a folder ----------


class EncodingProblem(TypedDict):
    path: str
    problem: DiagnosisKind
    confidence: Confidence | None
    before: str
    after: str


class ReversedFile(TypedDict):
    path: str
    reversed_lines: int
    example_before: str
    example_after: str


