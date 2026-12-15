"""Tests for models/inputs.py: every tool's input is validated by pydantic before anything runs."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from hebrew_doctor.models.inputs import (
    ExtractZipInput,
    FixLayoutInput,
    FixReversedInput,
    ListOperationsInput,
    RenamePathInput,
    ScanFolderInput,
    UndoInput,
)

ABS = "D:\\Docs\\list.csv"


def fields_in_error(model: type[BaseModel], **values: Any) -> list[str]:
    with pytest.raises(ValidationError) as caught:
        model(**values)
    return [".".join(str(p) for p in e["loc"]) for e in caught.value.errors()]


@pytest.mark.parametrize("path", ["", "   ", "list.csv", "..\\list.csv", "Docs/list.csv"])
def test_path_must_be_absolute(path: str) -> None:
    assert fields_in_error(ScanFolderInput, path=path) == ["path"]


@pytest.mark.parametrize("path", ["D:\\Docs", "C:/Users/x", "/home/user/docs", '"D:\\Docs\\שלום"'])
def test_absolute_paths_are_accepted(path: str) -> None:
    assert ScanFolderInput(path=path).path == path.strip('"')


@pytest.mark.parametrize("name", ["../b.txt", "a/b.txt", "a\\b.txt", "..", ".", "", "x" * 256])
def test_new_name_must_be_a_name_only(name: str) -> None:
    assert fields_in_error(RenamePathInput, path=ABS, new_name=name) == ["new_name"]


def test_hebrew_new_name_is_fine() -> None:
    assert RenamePathInput(path=ABS, new_name='דו"ח 2026.pdf').new_name == 'דו"ח 2026.pdf'


def test_direction_must_be_one_of_three() -> None:
    assert fields_in_error(FixLayoutInput, text="x", direction="sideways") == ["direction"]
    for direction in ("auto", "to_hebrew", "to_english"):
        assert FixLayoutInput(text="x", direction=direction).direction == direction


@pytest.mark.parametrize("limit", [0, -1, 201])
def test_limit_must_be_in_range(limit: int) -> None:
    assert fields_in_error(ListOperationsInput, limit=limit) == ["limit"]


@pytest.mark.parametrize("op_id", ["", "abc", "2026-01-01", "20260101-000000-DEAD", "20260101-000000-dead; rm"])
def test_bad_op_id(op_id: str) -> None:
    assert fields_in_error(UndoInput, op_id=op_id) == ["op_id"]


def test_good_op_id() -> None:
    assert UndoInput(op_id=" 20261215-101500-a1b2 ").op_id == "20261215-101500-a1b2"


def test_fix_layout_needs_exactly_one_source() -> None:
    with pytest.raises(ValidationError, match="nothing to fix"):
        FixLayoutInput()
    with pytest.raises(ValidationError, match="not both"):
        FixLayoutInput(text="x", use_clipboard=True)


def test_fix_reversed_needs_exactly_one_source() -> None:
    with pytest.raises(ValidationError, match="only one"):
        FixReversedInput(text="x", path=ABS)
    with pytest.raises(ValidationError, match="nothing to fix"):
        FixReversedInput()
    assert FixReversedInput(path=ABS).path == ABS


def test_unknown_fields_are_refused() -> None:
    assert fields_in_error(ExtractZipInput, zip_path=ABS, dest=ABS, overwrite=True) == ["overwrite"]


def test_inputs_cannot_be_changed_after_validation() -> None:
    args = ScanFolderInput(path=ABS)
    with pytest.raises(ValidationError):
        args.path = "x"  # type: ignore[misc]
