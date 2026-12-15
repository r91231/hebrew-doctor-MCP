"""Tests for logic/safety.py: the server may only touch files inside the allowed folders."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.config import Settings
from hebrew_doctor.logic.safety import resolve_allowed
from hebrew_doctor.models.errors import SafetyError


def make_file(path: Path) -> Path:
    """Create a small file (and its folders) and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("שלום", encoding="utf-8")
    return path


def test_file_inside_allowed_folder_is_accepted(workspace: Path) -> None:
    f = make_file(workspace / "a.txt")
    assert resolve_allowed(f) == f.resolve()


def test_file_outside_allowed_folder_is_rejected(tmp_path: Path, workspace: Path) -> None:
    f = make_file(tmp_path / "outside" / "a.txt")
    with pytest.raises(SafetyError, match="outside the allowed folders") as caught:
        resolve_allowed(f)
    assert caught.value.code == "outside_allowed"
    assert str(workspace.resolve()) in caught.value.hint  # the hint names the allowed folders


def test_escaping_with_dot_dot_is_rejected(tmp_path: Path, workspace: Path) -> None:
    make_file(tmp_path / "outside" / "a.txt")
    sneaky = workspace / ".." / "outside" / "a.txt"  # looks like it starts in workspace
    with pytest.raises(SafetyError, match="outside the allowed folders"):
        resolve_allowed(sneaky)


def test_folder_with_similar_name_is_rejected(tmp_path: Path) -> None:
    # "workspace2" starts with the same letters as the allowed "workspace", but it is a different folder.
    f = make_file(tmp_path / "workspace2" / "a.txt")
    with pytest.raises(SafetyError, match="outside the allowed folders"):
        resolve_allowed(f)


def test_relative_path_is_rejected() -> None:
    with pytest.raises(SafetyError, match="absolute path"):
        resolve_allowed("a.txt")


def test_no_allowed_folders_configured(workspace: Path, settings: Settings, mocker: MockerFixture) -> None:
    mocker.patch.object(settings, "allowed_dirs", [])
    f = make_file(workspace / "a.txt")
    with pytest.raises(SafetyError, match="HEBREW_DOCTOR_ALLOWED_DIRS") as caught:
        resolve_allowed(f)
    assert caught.value.code == "not_configured"
    assert ".env" in caught.value.hint


def test_missing_file(workspace: Path) -> None:
    missing = workspace / "missing.txt"
    with pytest.raises(SafetyError, match="does not exist") as caught:
        resolve_allowed(missing)
    assert caught.value.code == "not_found"
    # Allowed when the caller says the path may not exist yet (e.g. a folder to extract into).
    assert resolve_allowed(missing, must_exist=False) == missing.resolve()


def test_kind_of_path_is_checked(workspace: Path) -> None:
    f = make_file(workspace / "a.txt")
    with pytest.raises(SafetyError) as caught:
        resolve_allowed(f, kind="folder")
    assert caught.value.code == "not_a_folder"
    with pytest.raises(SafetyError) as caught:
        resolve_allowed(workspace, kind="file")
    assert caught.value.code == "not_a_file"


def test_several_allowed_folders(tmp_path: Path, settings: Settings, mocker: MockerFixture) -> None:
    first = make_file(tmp_path / "first" / "a.txt")
    second = make_file(tmp_path / "second" / "b.txt")
    mocker.patch.object(settings, "allowed_dirs", [first.parent.resolve(), second.parent.resolve()])
    assert resolve_allowed(first) == first.resolve()
    assert resolve_allowed(second) == second.resolve()


@pytest.mark.windows_only
def test_letter_case_is_ignored_on_windows(workspace: Path) -> None:
    f = make_file(workspace / "a.txt")
    assert resolve_allowed(Path(str(f).upper())) is not None
