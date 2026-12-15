"""Data for repairing file names: suggestions, rename plans, ZIP listings and extract plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing_extensions import TypedDict  # pydantic needs this one on Python < 3.12

from .results import Confidence


@dataclass
class Suggestion:
    name: str
    misread_as: str
    real_encoding: str
    confidence: Confidence


@dataclass
class Rename:
    old: Path
    new_name: str
    reason: str  # e.g. "cp437 -> cp862" or "zip: דוחות.zip"

    @property
    def new(self) -> Path:
        return self.old.with_name(self.new_name)


class LostName(TypedDict):
    path: str
    reason: str
    contents: list[str]  # a folder's first entries, to help the user recognise it


class AmbiguousName(TypedDict):
    path: str
    options: list[str]


class UnmatchedName(TypedDict):
    path: str
    reason: str


@dataclass
class RenamePlan:
    renames: list[Rename] = field(default_factory=list)  # deepest first
    unrecoverable: list[LostName] = field(default_factory=list)
    ambiguous: list[AmbiguousName] = field(default_factory=list)
    unmatched: list[UnmatchedName] = field(default_factory=list)  # broken names with nothing like them in the ZIP


@dataclass
class RenameResult:
    done: list[tuple[str, str]] = field(default_factory=list)  # (old path, new path)
    failed: list[str] = field(default_factory=list)
    op_id: str | None = None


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


@dataclass
class ExtractPlan:
    zip_path: Path
    dest: Path
    encoding: str
    files: list[tuple[ZipEntry, Path]] = field(default_factory=list)
    dirs: list[Path] = field(default_factory=list)  # parents first
    total_size: int = 0
    skipped: list[str] = field(default_factory=list)


@dataclass
class ExtractResult:
    files: int = 0
    problems: list[str] = field(default_factory=list)
    op_id: str | None = None
