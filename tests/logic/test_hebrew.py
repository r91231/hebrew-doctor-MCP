"""Tests for hebrew.py: recognising Hebrew letters and measuring how Hebrew a text is."""

import pytest

from hebrew_doctor.logic.hebrew import (
    FINAL_LETTERS,
    has_hebrew,
    hebrew_count,
    hebrew_ratio,
    is_hebrew_char,
    is_hebrew_letter,
)


def test_ratio_all_hebrew() -> None:
    assert hebrew_ratio("שלום") == 1.0


def test_ratio_gibberish_and_english_are_zero() -> None:
    assert hebrew_ratio("ùìåí") == 0.0
    assert hebrew_ratio("hello") == 0.0


def test_ratio_mixed_text_counts_only_letters() -> None:
    # 4 Hebrew letters + 2 English letters; spaces and digits are ignored.
    assert hebrew_ratio("שלום hi 2026") == pytest.approx(4 / 6)


def test_ratio_without_letters_does_not_crash() -> None:
    assert hebrew_ratio("") == 0.0
    assert hebrew_ratio("123 !!") == 0.0


def test_final_letters_are_hebrew_letters() -> None:
    for ch in FINAL_LETTERS:
        assert is_hebrew_letter(ch)


def test_niqqud_is_hebrew_char_but_not_a_letter() -> None:
    qamats = "ָ"  # the vowel sign under ב in בָּ
    assert is_hebrew_char(qamats)
    assert not is_hebrew_letter(qamats)


def test_count_and_has_hebrew() -> None:
    assert hebrew_count("שלום hi") == 4
    assert has_hebrew("abc ש")
    assert not has_hebrew("abc 123")
