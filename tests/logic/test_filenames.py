"""Tests for logic/filenames.py and logic/zip_names.py: broken Hebrew file names from ZIP files."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.config import Settings
from hebrew_doctor.logic import filenames, journal
from hebrew_doctor.logic.filenames import apply_renames, lost_reason, plan_renames, suggest_name
from hebrew_doctor.logic.zip_names import (
    extract_zip,
    find_source_zip,
    plan_extract,
    plan_from_zip,
    read_zip_names,
)
from hebrew_doctor.models.errors import ExtractError
from hebrew_doctor.models.filenames import Rename
from hebrew_doctor.utils.paths import windows_safe

from ..conftest import MakeZip

FILES = {
    "דוחות/סיכום.txt": b"summary",
    "דוחות/2026/מאזן.csv": b"a,b,c",
    "שלום.txt": b"hello!",
}
HEBREW_TREE = ["דוחות", "דוחות/2026", "דוחות/2026/מאזן.csv", "דוחות/סיכום.txt", "שלום.txt"]
ENCODINGS = ["cp862", "cp1255", "utf-8"]


def tree(folder: Path) -> list[str]:
    """Every path under a folder, with '/' between folders, sorted."""
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def extract_the_old_way(zip_path: Path, dest: Path) -> None:
    """What an old program does: read every name as cp437, producing gibberish names."""
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = dest / info.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))


def make_lost_names(folder: Path, files: dict[str, bytes]) -> None:
    """What other programs do: every Hebrew letter became '_'."""
    for name, data in files.items():
        broken = "".join("_" if ord(ch) > 127 else ch for ch in name)
        target = folder / broken
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def run(renames: list[Rename]) -> str:
    """Apply renames inside a journal operation, return its id."""
    op = journal.start_operation("test_tool")
    done, failed = apply_renames(renames, op)
    journal.commit(op)
    assert failed == []
    return op.op_id


# ---------- one name ----------


@pytest.mark.parametrize(
    "gibberish, expected",
    [
        ("Öîàì.txt", "שלום.txt"),  # saved as cp862, read as cp437
        ("∙∞σφ.txt", "שלום.txt"),  # saved as cp1255, read as cp437
        ("╫⌐╫£╫ò╫¥.txt", "שלום.txt"),  # saved as UTF-8, read as cp437
        ("ùìåí.txt", "שלום.txt"),  # saved as cp1255, read as Western (cp1252)
    ],
)
def test_suggest_name(gibberish: str, expected: str) -> None:
    suggestion = suggest_name(gibberish)
    assert suggestion is not None and suggestion.name == expected


@pytest.mark.parametrize("name", ["report.pdf", "café.txt", "שלום.txt", "Σχέδιο.docx", "____.txt"])
def test_names_that_are_left_alone(name: str) -> None:
    assert suggest_name(name) is None


def test_windows_safe() -> None:
    assert windows_safe('דו"ח.pdf') == "דו״ח.pdf"  # gershayim
    assert windows_safe("a<b>c:d|e?f*.txt") == "a_b_c_d_e_f_.txt"
    assert windows_safe("שם עם נקודה.") == "שם עם נקודה"
    assert windows_safe("CON.txt") == "_CON.txt"
    assert windows_safe("שלום.txt") == "שלום.txt"


# ---------- gibberish names on disk ----------


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_fix_gibberish_names_and_undo(workspace: Path, make_zip: MakeZip, encoding: str) -> None:
    zip_path = make_zip(workspace / "a.zip", FILES, encoding)
    out = workspace / "out"
    extract_the_old_way(zip_path, out)
    before = tree(out)
    assert not any("ש" in p for p in before)  # really broken

    plan = plan_renames(out)
    assert plan.renames[-1].old.parent == out  # top-level names come last
    op_id = run(plan.renames)
    assert tree(out) == HEBREW_TREE

    journal.undo(op_id)
    assert tree(out) == before


def test_plan_changes_nothing(workspace: Path, make_zip: MakeZip) -> None:
    out = workspace / "out"
    extract_the_old_way(make_zip(workspace / "a.zip", FILES, "cp862"), out)
    before = tree(out)
    plan_renames(out)
    assert tree(out) == before


def test_taken_name_gets_a_number(workspace: Path) -> None:
    (workspace / "Öîàì.txt").write_text("broken", encoding="utf-8")
    (workspace / "שלום.txt").write_text("already here", encoding="utf-8")
    run(plan_renames(workspace).renames)
    assert (workspace / "שלום (1).txt").read_text(encoding="utf-8") == "broken"
    assert (workspace / "שלום.txt").read_text(encoding="utf-8") == "already here"


def test_question_marks_are_reported_as_unrecoverable(workspace: Path, mocker: MockerFixture) -> None:
    # Windows does not allow '?' in names, so check the decision without creating such a file.
    folder = workspace / "f"
    folder.mkdir()
    walk = mocker.patch.object(filenames, "_walk", return_value=[folder / "????.txt"])
    plan = plan_renames(folder)
    walk.assert_called_once_with(folder, True)
    assert plan.renames == []
    assert plan.unrecoverable[0]["path"].endswith("????.txt")


@pytest.mark.parametrize(
    "name, lost",
    [
        ("????.txt", True),
        ("____.txt", True),
        ("____ _____.txt", True),
        ("_____", True),  # a folder
        ("____ 2026.csv", True),
        ("my_file.txt", False),  # an ordinary name with an underscore
        ("__init__.py", False),
        ("report_2026.pdf", False),
        ("_.txt", False),  # a single underscore says too little
    ],
)
def test_lost_reason(name: str, lost: bool) -> None:
    assert (lost_reason(name) is not None) == lost


def test_underscore_names_are_reported_as_lost(workspace: Path, make_zip: MakeZip) -> None:
    make_lost_names(workspace / "lost", FILES)
    plan = plan_renames(workspace / "lost")
    lost = sorted(Path(item["path"]).relative_to(workspace / "lost").as_posix() for item in plan.unrecoverable)
    assert lost == sorted(["_____", "_____/_____.txt", "_____/2026/____.csv", "____.txt"])
    assert all("probably lost" in item["reason"] for item in plan.unrecoverable)


# ---------- recovering lost names from the original ZIP ----------


def test_zip_names_are_read_in_the_right_encoding(workspace: Path, make_zip: MakeZip) -> None:
    for encoding in ENCODINGS:
        listing = read_zip_names(make_zip(workspace / f"{encoding}.zip", FILES, encoding))
        assert listing.encoding == encoding
        assert sorted(e.path for e in listing.entries) == HEBREW_TREE


def test_recover_lost_names_from_zip_and_undo(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", FILES, "cp862")
    lost = workspace / "lost"
    make_lost_names(lost, FILES)
    before = tree(lost)

    plan = plan_from_zip(lost, zip_path)
    assert plan.ambiguous == []
    op_id = run(plan.renames)
    assert tree(lost) == HEBREW_TREE

    journal.undo(op_id)
    assert tree(lost) == before


def test_folder_that_is_itself_inside_the_zip(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", FILES, "cp862")
    make_lost_names(workspace / "lost", FILES)
    folder = workspace / "lost" / "_____"  # this is "דוחות" from the ZIP

    run(plan_from_zip(folder, zip_path).renames)
    assert tree(workspace / "lost" / "דוחות") == ["2026", "2026/מאזן.csv", "סיכום.txt"]


def test_gershayim_from_zip_become_hebrew_gershayim(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {'דו"ח.pdf': b"pdf"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "_____.pdf").write_bytes(b"pdf")
    run(plan_from_zip(workspace / "lost", zip_path).renames)
    assert tree(workspace / "lost") == ["דו״ח.pdf"]


def test_same_pattern_and_size_is_ambiguous(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"12345", "עולם.txt": b"abcde"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "____.txt").write_bytes(b"xxxxx")  # could be either one

    plan = plan_from_zip(workspace / "lost", zip_path)
    assert plan.renames == []
    assert sorted(plan.ambiguous[0]["options"]) == ["עולם.txt", "שלום.txt"]


def test_size_decides_between_similar_names(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"12345", "עולם.txt": b"abc"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "____.txt").write_bytes(b"xyz")  # 3 bytes, like עולם.txt
    run(plan_from_zip(workspace / "lost", zip_path).renames)
    assert tree(workspace / "lost") == ["עולם.txt"]


def test_identical_content_decides_between_same_size_files(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"12345", "עולם.txt": b"abcde"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "____.txt").write_bytes(b"abcde")  # same size as both, same content as עולם.txt
    run(plan_from_zip(workspace / "lost", zip_path).renames)
    assert tree(workspace / "lost") == ["עולם.txt"]


def test_csv_that_got_a_bom_is_still_recognised(workspace: Path, make_zip: MakeZip) -> None:
    # The case found by hand: fix_encoding added a BOM (3 bytes), so the size no longer matched.
    zip_path = make_zip(workspace / "a.zip", FILES, "cp862")
    lost = workspace / "lost"
    make_lost_names(lost, FILES)
    csv = lost / "_____" / "2026" / "____.csv"
    csv.write_bytes(b"\xef\xbb\xbf" + csv.read_bytes())

    plan = plan_from_zip(lost, zip_path)
    csv_rename = next(r for r in plan.renames if r.old == csv)
    assert csv_rename.new_name == "מאזן.csv"
    assert "signature" in csv_rename.reason
    run(plan.renames)
    assert tree(lost) == HEBREW_TREE


def test_changed_file_is_matched_by_name_and_place_with_a_note(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"short"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "____.txt").write_bytes(b"much longer content now")
    plan = plan_from_zip(workspace / "lost", zip_path)
    assert plan.renames[0].new_name == "שלום.txt"
    assert "size differs" in plan.renames[0].reason


def test_broken_name_with_no_match_is_reported(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"x"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "____.pdf").write_bytes(b"x")  # no PDF in the ZIP
    (workspace / "lost" / "notes.txt").write_bytes(b"x")  # an ordinary name: not reported

    plan = plan_from_zip(workspace / "lost", zip_path)
    assert plan.renames == []
    assert [Path(u["path"]).name for u in plan.unmatched] == ["____.pdf"]


def test_underscores_cannot_stand_for_more_letters(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", {"שלום.txt": b"x"}, "cp862")
    (workspace / "lost").mkdir()
    (workspace / "lost" / "__.txt").write_bytes(b"x")  # 2 lost letters cannot be the 4 of שלום
    assert plan_from_zip(workspace / "lost", zip_path).renames == []


def test_find_source_zip(workspace: Path, make_zip: MakeZip) -> None:
    make_zip(workspace / "other.zip", {"משהו אחר.txt": b"x"}, "cp862")
    right = make_zip(workspace / "right.zip", FILES, "cp862")
    make_lost_names(workspace / "lost", FILES)
    assert find_source_zip(workspace / "lost", []) == right


def test_find_source_zip_none(workspace: Path) -> None:
    make_lost_names(workspace / "lost", FILES)
    assert find_source_zip(workspace / "lost", []) is None


# ---------- extracting again ----------


def test_extract_with_correct_names_and_undo(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", FILES, "cp1255")
    dest = workspace / "clean"

    plan = plan_extract(zip_path, dest)
    assert not dest.exists()  # planning changes nothing
    op = journal.start_operation("extract_zip")
    assert extract_zip(plan, op) == []
    journal.commit(op)
    assert tree(dest) == HEBREW_TREE
    assert (dest / "שלום.txt").read_bytes() == b"hello!"

    journal.undo(op.op_id)
    assert not dest.exists()


def test_extract_refuses_a_folder_that_is_not_empty(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "a.zip", FILES, "cp862")
    dest = workspace / "busy"
    dest.mkdir()
    (dest / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ExtractError, match="not an empty folder"):
        plan_extract(zip_path, dest)


def test_extract_skips_paths_that_escape_the_folder(workspace: Path, make_zip: MakeZip) -> None:
    zip_path = make_zip(workspace / "evil.zip", {"../escaped.txt": b"x", "ok.txt": b"y"}, "cp862")
    plan = plan_extract(zip_path, workspace / "dest")
    op = journal.start_operation("extract_zip")
    problems = extract_zip(plan, op)
    journal.commit(op)
    assert not (workspace / "escaped.txt").exists()
    assert tree(workspace / "dest") == ["ok.txt"]
    assert any("unsafe" in p for p in problems)


def test_extract_refuses_huge_zip(workspace: Path, make_zip: MakeZip, settings: Settings, mocker: MockerFixture) -> None:
    mocker.patch.object(type(settings), "max_extract", new_callable=mocker.PropertyMock, return_value=3)  # 3 bytes
    zip_path = make_zip(workspace / "a.zip", FILES, "cp862")
    with pytest.raises(ExtractError, match="limit") as caught:
        plan_extract(zip_path, workspace / "dest")
    assert caught.value.code == "extract_failed"
    assert "MAX_EXTRACT_GB" in caught.value.hint


def test_extract_stopped_in_the_middle_leaves_no_partial_file(
    workspace: Path, make_zip: MakeZip, settings: Settings, mocker: MockerFixture
) -> None:
    zip_path = make_zip(workspace / "a.zip", {"a.txt": b"x" * 10, "b.txt": b"y" * 10}, "cp862")
    plan = plan_extract(zip_path, workspace / "dest")
    # Allow the first file (10 bytes), stop inside the second.
    mocker.patch.object(type(settings), "max_extract", new_callable=mocker.PropertyMock, return_value=15)
    op = journal.start_operation("extract_zip")
    with pytest.raises(ExtractError, match="Extraction stopped"):
        extract_zip(plan, op)
    journal.commit(op)
    assert tree(workspace / "dest") == ["a.txt"]  # whole files only
    assert [c["type"] for c in op.changes].count("create_file") == 1
