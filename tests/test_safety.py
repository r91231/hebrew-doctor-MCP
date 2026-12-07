"""Tests for safety.py: the server may only touch files inside the allowed folders."""

import sys
from pathlib import Path

import pytest

from hebrew_doctor.safety import SafetyError, resolve_allowed


def make_file(path: Path) -> Path:
    """Create a small file (and its folders) and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("שלום", encoding="utf-8")
    return path


def test_file_inside_allowed_folder_is_accepted(workspace):
    f = make_file(workspace / "a.txt")
    assert resolve_allowed(f) == f.resolve()


def test_file_outside_allowed_folder_is_rejected(tmp_path):
    f = make_file(tmp_path / "outside" / "a.txt")
    with pytest.raises(SafetyError, match="outside the allowed folders"):
        resolve_allowed(f)


def test_escaping_with_dot_dot_is_rejected(tmp_path, workspace):
    make_file(tmp_path / "outside" / "a.txt")
    sneaky = workspace / ".." / "outside" / "a.txt"  # looks like it starts in workspace
    with pytest.raises(SafetyError, match="outside the allowed folders"):
        resolve_allowed(sneaky)


def test_folder_with_similar_name_is_rejected(tmp_path):
    # "workspace2" starts with the same letters as the allowed "workspace", but it is a different folder.
    f = make_file(tmp_path / "workspace2" / "a.txt")
    with pytest.raises(SafetyError, match="outside the allowed folders"):
        resolve_allowed(f)


def test_relative_path_is_rejected():
    with pytest.raises(SafetyError, match="absolute path"):
        resolve_allowed("a.txt")


def test_no_allowed_folders_configured(monkeypatch, workspace):
    monkeypatch.delenv("HEBREW_DOCTOR_ALLOWED_DIRS")
    f = make_file(workspace / "a.txt")
    with pytest.raises(SafetyError, match="HEBREW_DOCTOR_ALLOWED_DIRS"):
        resolve_allowed(f)


def test_missing_file(workspace):
    missing = workspace / "missing.txt"
    with pytest.raises(SafetyError, match="does not exist"):
        resolve_allowed(missing)
    # Allowed when the caller says the path may not exist yet (e.g. a folder to extract into).
    assert resolve_allowed(missing, must_exist=False) == missing.resolve()


def test_several_allowed_folders(tmp_path, monkeypatch):
    first = make_file(tmp_path / "first" / "a.txt")
    second = make_file(tmp_path / "second" / "b.txt")
    monkeypatch.setenv("HEBREW_DOCTOR_ALLOWED_DIRS", f"{first.parent};{second.parent}")
    assert resolve_allowed(first) == first.resolve()
    assert resolve_allowed(second) == second.resolve()


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows ignores letter case in paths")
def test_letter_case_is_ignored_on_windows(workspace):
    f = make_file(workspace / "a.txt")
    assert resolve_allowed(Path(str(f).upper())) is not None
