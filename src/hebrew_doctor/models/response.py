"""The one envelope every tool answers with, for success and for errors alike.

    {"success": true, "status": "preview", "message": "3 files would be converted to UTF-8.",
     "data": {...}, "error": null, "truncated": false, "truncation": null}

status:
    preview     dry_run=true and something would change
    no_changes  nothing to fix (dry run or real)
    success     everything was done; data.op_id is set for changes
    partial     some items were done and some failed (success stays true; see data.failed)
    error       success is false and error is set
"""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .errors import ErrorCode

Status = Literal["success", "preview", "no_changes", "partial", "error"]

DataT = TypeVar("DataT")
ItemT = TypeVar("ItemT")


class Page(BaseModel, Generic[ItemT]):
    """A list cut to the item limit, with the full count."""

    total: int = Field(description="How many there are in all.")
    items: list[ItemT] = Field(description="The first of them, up to the item limit.")
    truncated: bool = Field(description="True when items holds fewer than total.")


class ErrorInfo(BaseModel):
    code: ErrorCode = Field(description="A fixed code to react to.")
    message: str = Field(description="What went wrong, written for the user.")
    hint: str = Field(description="What to do now to recover.")
    details: list[dict[str, str]] | None = Field(None, description="For invalid_input: one {field, message} per problem.")


class Truncation(BaseModel):
    fields: list[str] = Field(description="Where the answer was cut, for example 'data.text'.")
    original_bytes: int = Field(description="Size of the full answer as UTF-8 JSON.")
    returned_bytes: int = Field(description="Size of the answer that was returned.")


class ToolResponse(BaseModel, Generic[DataT]):
    model_config = ConfigDict(extra="forbid")

    success: bool
    status: Status
    message: str = Field(description="One short sentence: what happened.")
    data: DataT | None = None
    error: ErrorInfo | None = None
    truncated: bool = Field(False, description="True if any part of this answer was cut to fit the size limits.")
    truncation: Truncation | None = None


# The keys every answer has, in this order.
RESPONSE_KEYS: tuple[str, ...] = tuple(ToolResponse.model_fields)

JSONDict = dict[str, Any]
