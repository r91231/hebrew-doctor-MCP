"""Shared helpers for recognising Hebrew text."""

from __future__ import annotations

FINAL_LETTERS = frozenset("ךםןףץ")
FINAL_TO_REGULAR = {"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"}
# Letters that have a separate final form, so they should not end a word.
REGULAR_WITH_FINAL = frozenset(FINAL_TO_REGULAR.values())


def is_hebrew_letter(ch: str) -> bool:
    """True for the 27 Hebrew letters (א-ת, including final forms)."""
    return "א" <= ch <= "ת"


def is_hebrew_char(ch: str) -> bool:
    """True for any character in the Hebrew Unicode blocks (letters, niqqud, punctuation)."""
    return "֐" <= ch <= "׿" or "יִ" <= ch <= "ﭏ"


def hebrew_count(text: str) -> int:
    return sum(1 for ch in text if is_hebrew_letter(ch))


def has_hebrew(text: str) -> bool:
    return any(is_hebrew_letter(ch) for ch in text)


def hebrew_ratio(text: str) -> float:
    """Share of Hebrew letters among all letters in the text (0.0 when there are no letters)."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for ch in letters if is_hebrew_letter(ch)) / len(letters)
