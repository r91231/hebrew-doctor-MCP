"""Input validation for every tool, with pydantic.

Each tool keeps a flat signature (so Claude sees simple arguments) and builds one of
these models as its first step. A ValidationError becomes an 'invalid_input' answer
with one detail per field, inside the same envelope as every other answer.

Whether a path lies inside the allowed folders is NOT checked here: that is a security
check that depends on the disk, and it stays in logic/safety.py.
"""

from __future__ import annotations

import re
from pathlib import PureWindowsPath, PurePosixPath
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .results import Direction

# The op_id format of logic/journal.start_operation: 20261215-101500-a1b2
OP_ID_PATTERN = r"^\d{8}-\d{6}-[0-9a-f]{4}$"
_FORBIDDEN_IN_NAME = re.compile(r"[\\/]")


def _strip_quotes(value: str) -> str:
    return value.strip().strip('"').strip()


def _must_be_absolute(value: str) -> str:
    value = _strip_quotes(value)
    if not value:
        raise ValueError("must not be empty")
    if not (PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute()):
        raise ValueError(f"must be an absolute path (like D:\\Docs\\file.txt), not '{value}'")
    return value


def _no_folders_no_dots(value: str) -> str:
    if _FORBIDDEN_IN_NAME.search(value):
        raise ValueError("must be a name only, without folders ('/' or '\\')")
    if value in (".", ".."):
        raise ValueError("must be a real name, not '.' or '..'")
    return value


AbsolutePath = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1), AfterValidator(_must_be_absolute)]
FileName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255), AfterValidator(_no_folders_no_dots)
]
def _op_id_format(value: str) -> str:
    if not re.fullmatch(OP_ID_PATTERN, value):
        raise ValueError(f"must look like 20261215-101500-a1b2 (an op_id from list_operations), not '{value}'")
    return value


OpId = Annotated[str, StringConstraints(strip_whitespace=True), AfterValidator(_op_id_format)]


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScanFolderInput(ToolInput):
    path: AbsolutePath
    recursive: bool = True


class FixEncodingInput(ToolInput):
    path: AbsolutePath
    recursive: bool = True
    dry_run: bool = True


class FixFilenamesInput(ToolInput):
    path: AbsolutePath
    recursive: bool = True
    dry_run: bool = True


class FixLayoutInput(ToolInput):
    text: str | None = None
    use_clipboard: bool = False
    direction: Direction = "auto"
    write_clipboard: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if self.text is not None and self.use_clipboard:
            raise ValueError("give either text or use_clipboard=true, not both")
        if self.text is None and not self.use_clipboard:
            raise ValueError("nothing to fix: give text, or set use_clipboard=true to use the copied text")
        return self


class FixReversedInput(ToolInput):
    text: str | None = None
    path: AbsolutePath | None = None
    use_clipboard: bool = False
    force: bool = False
    write_clipboard: bool = False
    dry_run: bool = True

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        given = sum([self.text is not None, self.path is not None, self.use_clipboard])
        if given > 1:
            raise ValueError("give only one of path, text or use_clipboard=true")
        if given == 0:
            raise ValueError("nothing to fix: give text, path, or set use_clipboard=true to use the copied text")
        return self


class RestoreNamesInput(ToolInput):
    folder: AbsolutePath
    zip_path: AbsolutePath | None = None
    dry_run: bool = True


class ExtractZipInput(ToolInput):
    zip_path: AbsolutePath
    dest: AbsolutePath
    dry_run: bool = True


class RenamePathInput(ToolInput):
    path: AbsolutePath
    new_name: FileName
    dry_run: bool = True


class ListOperationsInput(ToolInput):
    limit: int = Field(20, ge=1, le=200)


class UndoInput(ToolInput):
    op_id: OpId
