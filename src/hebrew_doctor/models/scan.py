"""What scanning a folder found."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .filenames import RenamePlan
from .results import EncodingProblem, ReversedFile


@dataclass
class ScanReport:
    folder: Path
    encoding_problems: list[EncodingProblem] = field(default_factory=list)
    reversed_files: list[ReversedFile] = field(default_factory=list)
    skipped_large: list[str] = field(default_factory=list)
    names: RenamePlan = field(default_factory=RenamePlan)

    @property
    def problem_count(self) -> int:
        return (
            len(self.encoding_problems)
            + len(self.reversed_files)
            + len(self.names.renames)
            + len(self.names.unrecoverable)
        )
