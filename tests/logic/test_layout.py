"""Tests for layout.py: text typed with the wrong keyboard language."""

import pytest

from hebrew_doctor.logic.layout import convert_layout, to_english, to_hebrew

# Real sentences. The wrong-keyboard versions are made from them with the keyboard table,
# exactly as they would come out if the wrong language had been active.
HEBREW_SENTENCES = [
    "שלום",
    "שלום, מה שלומך?",
    "שלחתי לך את הקובץ אתמול בערב.",
    "תודה רבה על העזרה",
    "אני צריך לשלוח את הדוח עד מחר",
    "מה קורה איתך היום",
    "הישיבה תתחיל בשעה שמונה",
    "ברוך השם הכל בסדר",
    "שבתות",
    "מחשב",
]
ENGLISH_SENTENCES = [
    "hello",
    "hello, how are you?",
    "i sent you the file yesterday.",
    "please check the pdf and the zip file",
    "this is a test",
]
CORRECT_ENGLISH = [
    "Hello, how are you?",
    "I sent you the file yesterday.",
    "Please check the PDF and the ZIP file",
    "this is a test",
    "Meeting starts at 8 tomorrow",
]


# ---------- the key table itself ----------


def test_the_classic_example() -> None:
    assert to_hebrew("akuo") == "שלום"
    assert to_english("שלום") == "akuo"


def test_punctuation_keys() -> None:
    # On the Hebrew keyboard ת ץ ף sit on , . ;  and the comma and period moved to ' and /
    assert to_hebrew(",.;") == "תץף"
    assert to_hebrew("'/") == ",."


def test_capital_letters_are_the_same_keys() -> None:
    assert to_hebrew("AKUO") == "שלום"


# ---------- whole sentences ----------


@pytest.mark.parametrize("sentence", HEBREW_SENTENCES)
def test_hebrew_typed_on_english_keyboard_is_fixed(sentence: str) -> None:
    typed = to_english(sentence)
    assert convert_layout(typed).text == sentence


@pytest.mark.parametrize("sentence", ENGLISH_SENTENCES)
def test_english_typed_on_hebrew_keyboard_is_fixed(sentence: str) -> None:
    typed = to_hebrew(sentence)
    assert convert_layout(typed).text == sentence


@pytest.mark.parametrize("sentence", HEBREW_SENTENCES + CORRECT_ENGLISH)
def test_correct_text_is_left_alone(sentence: str) -> None:
    result = convert_layout(sentence)
    assert result.text == sentence
    assert not result.changed


# ---------- single words and punctuation ----------


def test_hello_is_not_turned_into_hebrew() -> None:
    assert convert_layout("hello").text == "hello"


def test_comma_after_a_word_stays_a_comma() -> None:
    # "שלוםת" has ם in the middle of the word, so the comma is kept as a comma.
    assert convert_layout("akuo,").text == "שלום,"


def test_commas_inside_a_word_are_the_letter_tav() -> None:
    assert convert_layout("ac,u,").text == "שבתות"


def test_all_capitals_from_caps_lock() -> None:
    assert convert_layout("AKUO").text == "שלום"


# ---------- mixed text ----------


def test_only_the_wrong_word_is_fixed_in_mixed_text() -> None:
    result = convert_layout("שלחתי לך את הקובץ ac,u, PDF")
    assert result.text == "שלחתי לך את הקובץ שבתות PDF"
    assert result.changes == [("ac,u,", "שבתות")]


def test_links_emails_and_numbers_are_never_converted() -> None:
    text = "akuo www.example.com a@b.com 2026 C:\\Users"
    assert convert_layout(text, direction="to_hebrew").text == "שלום www.example.com a@b.com 2026 C:\\Users"


def test_spaces_and_new_lines_are_kept() -> None:
    assert convert_layout("akuo\n\nnv   akunl?").text == "שלום\n\nמה   שלומך?"


# ---------- forced direction ----------


def test_to_hebrew_converts_every_english_word() -> None:
    # In "auto" PDF would be kept as an abbreviation; here the user asked for Hebrew.
    assert convert_layout("PDF hello", direction="to_hebrew").text == "פגכ יקךךם"


def test_to_hebrew_leaves_hebrew_alone() -> None:
    assert convert_layout("שלום akuo", direction="to_hebrew").text == "שלום שלום"


def test_to_english_converts_every_hebrew_word() -> None:
    assert convert_layout("שלום hello", direction="to_english").text == "akuo hello"


def test_unknown_direction_is_refused() -> None:
    with pytest.raises(ValueError, match="direction"):
        convert_layout("akuo", direction="sideways")  # type: ignore[arg-type]  # a wrong value on purpose


def test_changes_list_shows_before_and_after() -> None:
    result = convert_layout("akuo nv akunl")
    assert result.changes == [("akuo", "שלום"), ("nv", "מה"), ("akunl", "שלומך")]
