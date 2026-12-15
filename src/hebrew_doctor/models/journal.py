"""The shapes stored in journal.jsonl and returned by list_operations and undo."""

from __future__ import annotations

from typing import Literal

from typing_extensions import TypedDict  # pydantic needs this one on Python < 3.12

ChangeType = Literal["content", "rename", "create_file", "create_dir"]


class Change(TypedDict, total=False):
    type: ChangeType
    path: str  # content, create_file, create_dir
    backup: str  # content
    sha256_after: str  # content
    sha256: str  # create_file
    old_path: str  # rename
    new_path: str  # rename


class OperationEntry(TypedDict):
    kind: Literal["operation"]
    op_id: str
    tool: str
    description: str
    time: str
    changes: list[Change]


class UndoEntry(TypedDict):
    kind: Literal["undo"]
    op_id: str
    time: str
    restored: int
    skipped: int


class OperationSummary(TypedDict):
    op_id: str
    tool: str
    description: str
    time: str
    changes: int
    undone: bool


class UndoResult(TypedDict):
    op_id: str
    restored: list[str]
    skipped: list[str]
