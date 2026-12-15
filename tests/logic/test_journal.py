"""Tests for logic/journal.py: backups, the change journal, and undo.

conftest.py points the journal at a temporary folder, so these tests never
touch the real journal in AppData.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.logic.journal import commit, journal_path, list_operations, start_operation, undo
from hebrew_doctor.models.errors import JournalError
from hebrew_doctor.utils import retry
from hebrew_doctor.utils.fs import sha256_bytes

ORIGINAL = "ùìåí òåìí".encode("cp1252")  # gibberish, as a broken file would contain
FIXED = "שלום עולם".encode("utf-8")


def fix_file(path: Path, new_data: bytes = FIXED) -> str:
    """Change one file the way a tool would, and return the operation id."""
    op = start_operation("test_tool", "change one file")
    op.apply_content_change(path, new_data)
    assert commit(op)
    return op.op_id


# ---------- content changes ----------


def test_change_and_undo_restores_the_original(workspace: Path, tmp_path: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)

    op_id = fix_file(f)
    assert f.read_bytes() == FIXED

    report = undo(op_id)
    assert f.read_bytes() == ORIGINAL
    assert sha256_bytes(f.read_bytes()) == sha256_bytes(ORIGINAL)
    assert len(report["restored"]) == 1
    assert report["skipped"] == []
    # The journal lives in the temporary data folder, not in the real AppData.
    assert journal_path().is_relative_to(tmp_path)


def test_atomic_write_leaves_no_temporary_files(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    fix_file(f)
    assert [p.name for p in workspace.iterdir()] == ["list.csv"]


def test_undo_does_not_overwrite_later_edits(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    op_id = fix_file(f)

    users_work = "שלום עולם, ועוד שורה שהמשתמשת הוסיפה".encode("utf-8")
    f.write_bytes(users_work)

    report = undo(op_id)
    assert f.read_bytes() == users_work  # the user's work survived
    assert report["restored"] == []
    assert len(report["skipped"]) == 1
    assert "edited after the fix" in report["skipped"][0]

    # The backup is kept, and still holds the original content.
    backup = Path(report["skipped"][0].split("Backup kept at ")[1].rstrip("."))
    assert backup.read_bytes() == ORIGINAL


# ---------- renames ----------


def test_rename_and_undo(workspace: Path) -> None:
    old = workspace / "°ΘσΣ.txt"
    old.write_text("x", encoding="utf-8")
    new = workspace / "דוח.txt"

    op = start_operation("test_tool", "rename")
    op.apply_rename(old, new)
    commit(op)
    assert new.exists() and not old.exists()

    undo(op.op_id)
    assert old.exists() and not new.exists()


def test_undo_runs_in_reverse_order(workspace: Path) -> None:
    # Rename a folder, then a file inside the renamed folder.
    old_dir = workspace / "°ΘσΣ"
    old_dir.mkdir()
    (old_dir / "a.txt").write_text("x", encoding="utf-8")
    new_dir = workspace / "דוחות"

    op = start_operation("test_tool", "rename folder and file")
    op.apply_rename(old_dir, new_dir)
    op.apply_rename(new_dir / "a.txt", new_dir / "סיכום.txt")
    commit(op)
    assert (new_dir / "סיכום.txt").exists()

    report = undo(op.op_id)
    # If undo ran in the wrong order, the folder would be renamed back first
    # and the file path "דוחות\סיכום.txt" would no longer exist.
    assert report["skipped"] == []
    assert (old_dir / "a.txt").exists()
    assert not new_dir.exists()


def fat32_rename(mocker: MockerFixture) -> MagicMock:
    """Make os.rename behave like on a FAT32 drive: a case-only change silently does nothing."""
    real_rename = os.rename

    def rename(src: str | Path, dst: str | Path) -> None:
        if os.path.normcase(str(src)) == os.path.normcase(str(dst)) and str(src) != str(dst):
            return  # no error, and no change
        real_rename(src, dst)

    return mocker.patch("hebrew_doctor.utils.fs.os.rename", side_effect=rename)


@pytest.mark.windows_only
def test_case_only_rename_and_undo_on_a_fat32_drive(workspace: Path, mocker: MockerFixture) -> None:
    fat32_rename(mocker)
    old = workspace / "eti details.docx"
    old.write_text("x", encoding="utf-8")
    new = workspace / "Eti details.docx"

    op = start_operation("test_tool", "rename")
    op.apply_rename(old, new)
    commit(op)
    assert [p.name for p in workspace.iterdir()] == ["Eti details.docx"]  # no temporary file left

    report = undo(op.op_id)
    assert report["skipped"] == []
    assert [p.name for p in workspace.iterdir()] == ["eti details.docx"]


def test_rename_to_a_taken_name_is_refused(workspace: Path) -> None:
    old = workspace / "a.txt"
    old.write_text("first", encoding="utf-8")
    taken = workspace / "b.txt"
    taken.write_text("second", encoding="utf-8")

    op = start_operation("test_tool", "rename")
    with pytest.raises(JournalError, match="already taken"):
        op.apply_rename(old, taken)

    assert old.read_text(encoding="utf-8") == "first"
    assert taken.read_text(encoding="utf-8") == "second"  # not overwritten
    assert op.changes == []  # nothing was recorded


def test_rename_is_retried_when_windows_blocks_it_for_a_moment(
    workspace: Path, mocker: MockerFixture, no_real_sleep: MagicMock
) -> None:
    real_rename = os.rename
    attempts = 0

    def blocked_twice(src: Path, dst: Path) -> None:
        """Like an antivirus holding the folder: blocked twice, then it works."""
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            raise PermissionError("[WinError 5] Access is denied")
        real_rename(src, dst)

    rename = mocker.patch("hebrew_doctor.utils.fs.os.rename", side_effect=blocked_twice)
    old = workspace / "°ΘσΣ"
    old.mkdir()
    new = workspace / "דוחות"

    op = start_operation("test_tool", "rename")
    op.apply_rename(old, new)
    assert rename.call_count == 3
    assert new.exists()
    assert len(op.changes) == 1
    # It waited the first two pauses of the retry schedule, and no more.
    assert [c.args[0] for c in no_real_sleep.call_args_list] == list(retry.RETRY_DELAYS[:2])


def test_lasting_block_gives_up_and_records_nothing(
    workspace: Path, mocker: MockerFixture, no_real_sleep: MagicMock
) -> None:
    mocker.patch.object(retry, "RETRY_DELAYS", (0.1, 0.2))
    rename = mocker.patch("hebrew_doctor.utils.fs.os.rename", side_effect=PermissionError("[WinError 5] Access is denied"))
    old = workspace / "°ΘσΣ"
    old.mkdir()

    op = start_operation("test_tool", "rename")
    with pytest.raises(PermissionError):
        op.apply_rename(old, workspace / "דוחות")
    assert rename.call_count == 3  # two retries and a last try
    assert no_real_sleep.call_count == 2
    assert old.exists()
    assert op.changes == []


# ---------- the journal itself ----------


def test_undo_twice_is_refused(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    op_id = fix_file(f)
    undo(op_id)
    with pytest.raises(JournalError, match="already undone") as caught:
        undo(op_id)
    assert caught.value.code == "already_undone"


def test_undo_unknown_id_is_refused() -> None:
    with pytest.raises(JournalError, match="No operation") as caught:
        undo("20260101-000000-dead")
    assert caught.value.code == "op_not_found"
    assert "list_operations" in caught.value.hint


def test_empty_operation_is_not_recorded() -> None:
    op = start_operation("test_tool", "nothing to do")
    assert commit(op) is False
    assert list_operations() == []


def test_list_operations_newest_first_with_undone_flag(workspace: Path) -> None:
    first = workspace / "first.csv"
    second = workspace / "second.csv"
    first.write_bytes(ORIGINAL)
    second.write_bytes(ORIGINAL)

    first_id = fix_file(first)
    second_id = fix_file(second)
    undo(first_id)

    ops = list_operations()
    assert [o["op_id"] for o in ops] == [second_id, first_id]
    assert ops[0]["undone"] is False
    assert ops[1]["undone"] is True
    assert ops[0]["changes"] == 1


def test_a_broken_line_in_the_journal_is_skipped(workspace: Path) -> None:
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    op_id = fix_file(f)
    with open(journal_path(), "a", encoding="utf-8") as j:
        j.write("{not json\n")
    assert [o["op_id"] for o in list_operations()] == [op_id]


# ---------- files and folders created by a tool (zip extraction) ----------


def test_undo_removes_created_files_but_keeps_edited_ones(workspace: Path) -> None:
    folder = workspace / "extracted"
    folder.mkdir()
    untouched = folder / "a.txt"
    edited = folder / "b.txt"
    untouched.write_bytes(FIXED)
    edited.write_bytes(FIXED)

    op = start_operation("test_tool", "extract")
    op.record_created_dir(folder)
    op.record_created_file(untouched, sha256_bytes(FIXED))
    op.record_created_file(edited, sha256_bytes(FIXED))
    commit(op)

    edited.write_text("the user changed this", encoding="utf-8")

    report = undo(op.op_id)
    assert not untouched.exists()  # removed
    assert edited.exists()  # kept, because it was edited
    assert folder.exists()  # kept, because it is not empty
    assert len(report["skipped"]) == 2
