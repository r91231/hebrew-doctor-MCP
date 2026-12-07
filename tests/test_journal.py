"""Tests for journal.py: backups, the change journal, and undo.

conftest.py points the journal at a temporary folder, so these tests never
touch the real journal in AppData.
"""

from pathlib import Path

import pytest

from hebrew_doctor.journal import (
    JournalError,
    commit,
    journal_path,
    list_operations,
    sha256_bytes,
    start_operation,
    undo,
)

ORIGINAL = "ùìåí òåìí".encode("cp1252")  # gibberish, as a broken file would contain
FIXED = "שלום עולם".encode("utf-8")


def fix_file(path: Path, new_data: bytes = FIXED) -> str:
    """Change one file the way a tool would, and return the operation id."""
    op = start_operation("test_tool", "change one file")
    op.apply_content_change(path, new_data)
    assert commit(op)
    return op.op_id


# ---------- content changes ----------


def test_change_and_undo_restores_the_original(workspace, tmp_path):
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


def test_atomic_write_leaves_no_temporary_files(workspace):
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    fix_file(f)
    assert [p.name for p in workspace.iterdir()] == ["list.csv"]


def test_undo_does_not_overwrite_later_edits(workspace):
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


def test_rename_and_undo(workspace):
    old = workspace / "°ΘσΣ.txt"
    old.write_text("x", encoding="utf-8")
    new = workspace / "דוח.txt"

    op = start_operation("test_tool", "rename")
    op.apply_rename(old, new)
    commit(op)
    assert new.exists() and not old.exists()

    undo(op.op_id)
    assert old.exists() and not new.exists()


def test_undo_runs_in_reverse_order(workspace):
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


def ignore_case_only_renames(monkeypatch):
    """Make os.rename behave like on a FAT32 drive: a case-only change silently does nothing."""
    import os

    from hebrew_doctor import journal

    real_rename = journal.os.rename

    def fat32_rename(src, dst):
        if os.path.normcase(str(src)) == os.path.normcase(str(dst)) and str(src) != str(dst):
            return  # no error, and no change
        real_rename(src, dst)

    monkeypatch.setattr(journal.os, "rename", fat32_rename)


def test_case_only_rename_and_undo_on_a_fat32_drive(workspace, monkeypatch):
    ignore_case_only_renames(monkeypatch)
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


def test_rename_to_a_taken_name_is_refused(workspace):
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


def test_rename_is_retried_when_windows_blocks_it_for_a_moment(workspace, monkeypatch):
    from hebrew_doctor import journal

    monkeypatch.setattr(journal, "RETRY_DELAYS", (0, 0, 0))  # no real waiting in tests
    real_rename = journal.os.rename
    attempts = []

    def blocked_twice(src, dst):
        attempts.append(1)
        if len(attempts) <= 2:
            raise PermissionError("[WinError 5] Access is denied")  # like an antivirus holding the folder
        real_rename(src, dst)

    monkeypatch.setattr(journal.os, "rename", blocked_twice)
    old = workspace / "°ΘσΣ"
    old.mkdir()

    op = start_operation("test_tool", "rename")
    op.apply_rename(old, workspace / "דוחות")
    assert len(attempts) == 3
    assert (workspace / "דוחות").exists()
    assert len(op.changes) == 1


def test_lasting_block_gives_up_and_records_nothing(workspace, monkeypatch):
    from hebrew_doctor import journal

    monkeypatch.setattr(journal, "RETRY_DELAYS", (0, 0))

    def always_blocked(src, dst):
        raise PermissionError("[WinError 5] Access is denied")

    monkeypatch.setattr(journal.os, "rename", always_blocked)
    old = workspace / "°ΘσΣ"
    old.mkdir()

    op = start_operation("test_tool", "rename")
    with pytest.raises(PermissionError):
        op.apply_rename(old, workspace / "דוחות")
    assert old.exists()
    assert op.changes == []


# ---------- the journal itself ----------


def test_undo_twice_is_refused(workspace):
    f = workspace / "list.csv"
    f.write_bytes(ORIGINAL)
    op_id = fix_file(f)
    undo(op_id)
    with pytest.raises(JournalError, match="already undone"):
        undo(op_id)


def test_undo_unknown_id_is_refused():
    with pytest.raises(JournalError, match="No operation"):
        undo("20260101-000000-dead")


def test_empty_operation_is_not_recorded():
    op = start_operation("test_tool", "nothing to do")
    assert commit(op) is False
    assert list_operations() == []


def test_list_operations_newest_first_with_undone_flag(workspace):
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


# ---------- files and folders created by a tool (zip extraction) ----------


def test_undo_removes_created_files_but_keeps_edited_ones(workspace):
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
