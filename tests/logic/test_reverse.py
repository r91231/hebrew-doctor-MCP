"""Tests for reverse.py: Hebrew that came out reversed when copied from a PDF."""

import pytest

from hebrew_doctor.logic.reverse import fix_line, fix_reversed, reversal_score, split_runs

# (as copied from the PDF, as it should read)
EXAMPLES = [
    ("םולש", "שלום"),
    ("?ךמולש המ ,םולש", "שלום, מה שלומך?"),
    ("םויה Microsoft Word תא יתחתפ", "פתחתי את Microsoft Word היום"),
    ("(חפסנ האר)", "(ראה נספח)"),
    ("10% לש החנה", "הנחה של 10%"),
    ("14:30 העשב 6.12.2026-ב השיגפ", "פגישה ב-6.12.2026 בשעה 14:30"),
    ("הבר הדות", "תודה רבה"),
]

CORRECT_LINES = [
    "שלום עולם",
    "שלום, מה שלומך?",
    "שילמתי 150 שקל",
    "פתחתי את Microsoft Word היום",
    "פגישה ב-6.12.2026 בשעה 14:30",
    "(ראה נספח)",
    "תודה רבה",
    "Hello world",
]


# ---------- single lines ----------


@pytest.mark.parametrize("copied, expected", EXAMPLES)
def test_reversed_line_is_fixed(copied: str, expected: str) -> None:
    assert fix_reversed(copied).text == expected


@pytest.mark.parametrize("line", CORRECT_LINES)
def test_correct_line_is_left_alone(line: str) -> None:
    result = fix_reversed(line)
    assert result.text == line
    assert not result.changed


@pytest.mark.parametrize("line", CORRECT_LINES + [copied for copied, _ in EXAMPLES])
def test_fixing_twice_gives_back_the_original(line: str) -> None:
    assert fix_line(fix_line(line)) == line


def test_numbers_are_not_reversed() -> None:
    # Reversing every character would give "051".
    assert fix_line("לקש 150 יתמליש") == "שילמתי 150 שקל"


def test_english_words_next_to_each_other_stay_together() -> None:
    runs = split_runs("םויה Microsoft Word תא")
    assert ("ltr", list("Microsoft Word")) in runs


def test_niqqud_stays_on_its_letter() -> None:
    line = "שָׁלוֹם עוֹלָם"
    copied = fix_line(line)
    assert copied.startswith("ם")  # reversed: the last letter comes first
    assert fix_reversed(copied).text == line


# ---------- deciding whether a line is reversed ----------


def test_scores() -> None:
    assert reversal_score("םולש םלוע") > 0  # final letters at the start of words
    assert reversal_score("שלום עולם") < 0  # final letters at the end of words
    assert reversal_score("לקש 150 יתמליש") == 0  # no signs either way


def test_line_without_signs_is_left_alone_on_its_own() -> None:
    assert fix_reversed("לקש 150 יתמליש").text == "לקש 150 יתמליש"


def test_line_without_signs_follows_the_rest_of_the_document() -> None:
    text = "םולש םלוע\nלקש 150 יתמליש\n"
    assert fix_reversed(text).text == "עולם שלום\nשילמתי 150 שקל\n"


def test_force_fixes_every_hebrew_line() -> None:
    assert fix_reversed("לקש 150 יתמליש", force=True).text == "שילמתי 150 שקל"


# ---------- whole documents ----------


def test_mixed_document_only_reversed_lines_change() -> None:
    text = "םולש םלוע\r\nהבר הדות\r\nEnglish line\r\nשלום לכולם\r\n"
    result = fix_reversed(text)
    assert result.text == "עולם שלום\r\nתודה רבה\r\nEnglish line\r\nשלום לכולם\r\n"
    assert result.changes == [(1, "םולש םלוע", "עולם שלום"), (2, "הבר הדות", "תודה רבה")]


def test_line_endings_and_empty_lines_are_kept() -> None:
    text = "םולש\n\nםלוע"
    assert fix_reversed(text).text == "שלום\n\nעולם"


def test_force_does_not_touch_lines_without_hebrew() -> None:
    text = "Hello (world) 123\nםולש"
    assert fix_reversed(text, force=True).text == "Hello (world) 123\nשלום"


def test_empty_text() -> None:
    result = fix_reversed("")
    assert result.text == ""
    assert not result.changed
