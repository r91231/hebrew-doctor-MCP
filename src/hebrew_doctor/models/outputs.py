"""The 'data' of every tool's answer. MCP publishes each one as part of the tool's output schema."""

from __future__ import annotations

from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from .filenames import AmbiguousName, LostName, UnmatchedName
from .journal import OperationSummary
from .response import Page
from .results import EncodingProblem, ReversedFile, UnclearFile


class RenamePreview(TypedDict):
    path: str
    new_name: str
    reason: str


class RenameDone(TypedDict):
    old_path: str
    new_path: str


class EncodingPreview(EncodingProblem):
    note: str


class WordChange(TypedDict):
    before: str
    after: str


class LineChange(TypedDict):
    line: int
    before: str
    after: str


class ToolData(BaseModel):
    """Base for every tool's data."""


class ScanFolderData(ToolData):
    folder: str
    encoding_problems: Page[EncodingProblem]
    reversed_text: Page[ReversedFile]
    broken_names: Page[RenamePreview]
    lost_names: Page[LostName]
    skipped_large_files: Page[str]
    fix_with: dict[str, str] = Field(description="The tool that fixes each kind of finding.")


class FixEncodingData(ToolData):
    to_fix: Page[EncodingPreview]
    left_alone: Page[UnclearFile]
    fixed: Page[str] | None = None
    failed: list[str] = Field(default_factory=list)
    op_id: str | None = None


class FixLayoutData(ToolData):
    text: str
    changes: Page[WordChange]
    written_to_clipboard: bool


class FixReversedData(ToolData):
    text: str | None = Field(None, description="The fixed text (for text or the clipboard).")
    path: str | None = Field(None, description="The fixed file (for path).")
    changed_lines: Page[LineChange]
    written_to_clipboard: bool = False
    op_id: str | None = None


class FixFilenamesData(ToolData):
    renames: Page[RenamePreview]
    lost_names: Page[LostName]
    renamed: Page[RenameDone] | None = None
    failed: list[str] = Field(default_factory=list)
    op_id: str | None = None


class RestoreNamesData(ToolData):
    zip: str | None = Field(None, description="The ZIP the names come from; null when none was found.")
    renames: Page[RenamePreview] | None = None
    unclear: Page[AmbiguousName] | None = None
    not_found_in_zip: Page[UnmatchedName] | None = None
    lost_names: Page[LostName] | None = Field(None, description="When no ZIP was found: the names that need one.")
    renamed: Page[RenameDone] | None = None
    failed: list[str] = Field(default_factory=list)
    op_id: str | None = None


class ExtractZipData(ToolData):
    zip: str
    dest: str
    names_encoding: str
    files: int
    total_size: int
    examples: Page[str]
    skipped: Page[str]
    problems: list[str] = Field(default_factory=list)
    op_id: str | None = None


class RenamePathData(ToolData):
    old_path: str
    new_path: str
    op_id: str | None = None
    failed: list[str] = Field(default_factory=list)


class ListOperationsData(ToolData):
    operations: Page[OperationSummary]


class UndoData(ToolData):
    op_id: str
    restored: Page[str]
    skipped: Page[str] = Field(description="Changes that were not reversed, with where their backup is.")
