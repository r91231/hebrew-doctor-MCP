"""Fix text that was typed with the wrong keyboard language: "akuo" -> "שלום", and back.

Every key has an English and a Hebrew character. When the wrong language is active,
the right keys are pressed but the other character comes out, so no information is
lost: we look up which key produced each character and type it again in the other
language.

The text is handled word by word, so a sentence where only some words came out wrong
is fixed correctly. For each word two scores are compared: how much the word looks
like English as it is, and how much it looks like Hebrew after conversion (or the
other way round for Hebrew letters). Clear cases decide on their own; unclear words
follow the language of the rest of the text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Final

from ..models.results import DIRECTIONS, Direction, LayoutResult
from .hebrew import FINAL_LETTERS, REGULAR_WITH_FINAL, is_hebrew_letter

# ---------- the standard Hebrew keyboard (SI-1452) ----------

EN_TO_HE: Final[dict[str, str]] = {
    # top row
    "q": "/", "w": "'", "e": "ק", "r": "ר", "t": "א", "y": "ט", "u": "ו", "i": "ן", "o": "ם", "p": "פ",
    # middle row
    "a": "ש", "s": "ד", "d": "ג", "f": "כ", "g": "ע", "h": "י", "j": "ח", "k": "ל", "l": "ך", ";": "ף", "'": ",",
    # bottom row
    "z": "ז", "x": "ס", "c": "ב", "v": "ה", "b": "נ", "n": "מ", "m": "צ", ",": "ת", ".": "ץ", "/": ".",
}
HE_TO_EN: Final[dict[str, str]] = {he: en for en, he in EN_TO_HE.items()}

# Punctuation the user may really have meant at the end of a word ("akuo," = "שלום,").
_TRAILING_PUNCT = re.compile(r"^(.*?)([,.;:!?]*)$", re.DOTALL)

# ---------- small dictionaries of very common words ----------

COMMON_ENGLISH: Final[frozenset[str]] = frozenset(
    """
    a about above after again all also always am an and any are as ask at back be because been before
    being best better big book both but buy by call came can car case change check city come could day
    did do does done don't down each email end even every excel file files find first folder for found
    free from full get give go going good got great had has have he hello help her here hi him his home
    how i i'm if in info into is it it's its just keep know last later let life like line link list little
    long look love made mail make man many may me meet more most much must my name need never new next
    nice no not note now number of off office ok okay old on one only open or order other our out over
    page part pdf people phone place please point price print problem put read really report right said
    same save say see send sent set she should show side since so some sorry start still stop such sure
    system take talk team tell test text than thank thanks that the their them then there these they
    thing things think this those through time to today together too try two up update us use user very
    want was way we week well were what when where which while who why will windows with without word
    work world would write year yes yet you your zip
    """.split()
)

COMMON_HEBREW: Final[frozenset[str]] = frozenset(
    """
    של את על זה זו זאת לא כן מה מי אני אתה הוא היא אנחנו הם הן עם גם כל יש אין אם או רק עוד אבל כי אז
    לי לך לו לה לנו להם שלי שלך שלו שלה שלנו שלהם תודה בבקשה שלום היום מחר אתמול עכשיו כאן פה שם איך
    למה מתי איפה כמה טוב רע גדול קטן הרבה מאוד אחד אחת שתי שלוש ארבע חמש יום ימים שבוע חודש שנה שעה
    דקה בית ספר ספרים עבודה קובץ קבצים מחשב תיקייה טלפון הודעה מייל אפשר צריך רוצה יכול יודע חושב
    אומר עושה הולך בא נותן לוקח רואה שומע כותב קורא אמר היה היתה יהיה להיות לעשות ללכת לבוא לכתוב
    לשלוח שלחתי קיבלתי ערב בוקר לילה שבת חג משפחה אבא אמא ילד ילדים איש אישה כבר עדיין אחרי לפני בין
    אצל אל כמו בלי זמן דבר דברים אנשים מקום תורה ברוך השם בעזרת מזל ביחד נכון בסדר סליחה רגע
    """.split()
)
_HEBREW_PREFIXES = "והבלמשכ"

# Letter pairs that are common in English. Hebrew typed on an English keyboard
# ("akuo", "ag,u,") is full of pairs that English rarely uses.
_ENGLISH_BIGRAMS = frozenset(
    """
    th he in er an re on at en nd ti es or te of ed is it al ar st to nt ng se ha as ou io le ve co me de
    hi ri ro ic ne ea ra ce li ch ll be ma si om ur ca el ta la ns di fo ho pe ec pr no ct us ac ot il tr
    ly nc et ut ss so rs un lo wa ge ie wh ee wi em ad ol rt po we na ul ni ts mo ow pa im mi ai sh ir su
    id os iv ia am fi ci vi pl ig tu ev ld ry mp fe bl ab gh ty op wo sa ay ex ke fr oo av ag if ap gr od
    bo sp rd do uc bu ei ov by rm ep tt oc fa ef cu rn sc gi da yo cr cl du ga qu ue ff ba ey ls va um pp
    ua up lu go ht ru ug ds lt pi rc rr eg au ck ew mu br bi pt ak pu ok ys ft wn ms ks ps ny
    """.split()
)
_VOWELS = frozenset("aeiouy")


# ---------- character conversion (no decisions) ----------


def to_hebrew(text: str) -> str:
    """Type the same keys again with the Hebrew keyboard."""
    return "".join(EN_TO_HE.get(ch.lower(), ch) for ch in text)


def to_english(text: str) -> str:
    """Type the same keys again with the English keyboard."""
    return "".join(HE_TO_EN.get(ch, ch) for ch in text)


# ---------- how much does a word look like each language? ----------


def _split_trailing(word: str) -> tuple[str, str]:
    match = _TRAILING_PUNCT.match(word)
    assert match is not None  # the pattern matches every string
    body, trail = match.groups()
    return body, trail


def _core(word: str, is_letter: Callable[[str], bool]) -> str:
    """The word without punctuation at its edges."""
    start, end = 0, len(word)
    while start < end and not is_letter(word[start]):
        start += 1
    while end > start and not is_letter(word[end - 1]):
        end -= 1
    return word[start:end]


def _is_latin(ch: str) -> bool:
    return ch.isascii() and ch.isalpha()


def _in_common_english(w: str) -> bool:
    if w in COMMON_ENGLISH:
        return True
    for suffix in ("s", "es", "ed", "ing", "ly", "er"):
        if w.endswith(suffix) and w[: -len(suffix)] in COMMON_ENGLISH:
            return True
    return False


def english_word_score(word: str) -> int:
    """Positive: looks like English. Negative: does not."""
    core = _core(word, _is_latin)
    if not core:
        return 0
    w = core.lower()
    score = 0
    if _in_common_english(w):
        score += 4
    # Punctuation inside a word ("ag,u,") is typical for Hebrew typed in English.
    # An apostrophe is fine in English words like "don't".
    inside = [ch for ch in w if not _is_latin(ch)]
    if any(ch != "'" for ch in inside):
        score -= 3
    letters = "".join(ch for ch in w if _is_latin(ch))
    if len(letters) >= 2 and not any(ch in _VOWELS for ch in letters):
        score -= 2
    if len(letters) >= 3:
        pairs = [letters[i : i + 2] for i in range(len(letters) - 1)]
        cover = sum(p in _ENGLISH_BIGRAMS for p in pairs) / len(pairs)
        if cover >= 0.75:
            score += 2
        elif cover < 0.5:
            score -= 2
    if core.isupper() and len(letters) >= 2:
        score += 2  # all capitals: probably an abbreviation like PDF
    return score


def _in_common_hebrew(w: str) -> bool:
    if w in COMMON_HEBREW:
        return True
    # Up to two one-letter prefixes: "והקובץ" = ו + ה + קובץ
    for n in (1, 2):
        if len(w) > n + 1 and all(ch in _HEBREW_PREFIXES for ch in w[:n]) and w[n:] in COMMON_HEBREW:
            return True
    return False


def hebrew_word_score(word: str) -> int:
    """Positive: looks like Hebrew. Negative: does not."""
    core = _core(word, is_hebrew_letter)
    if not core:
        return 0
    score = 0
    if _in_common_hebrew(core):
        score += 4
    for i, ch in enumerate(core[:-1]):
        if ch in FINAL_LETTERS:
            score -= 3  # a final letter in the middle of a word ("יקךךם")
        elif not is_hebrew_letter(ch) and ch not in "'\"":
            score -= 2  # punctuation inside a word
    if len(core) >= 2:
        if core[-1] in REGULAR_WITH_FINAL:
            score -= 1  # "כ" where "ך" was expected
        elif core[-1] in FINAL_LETTERS:
            score += 1
    return score


# ---------- converting one word ----------


def _best_hebrew(word: str) -> str:
    """The word typed in Hebrew. Trailing ',' '.' ';' are kept as punctuation if that reads better."""
    full = to_hebrew(word)
    body, trail = _split_trailing(word)
    if trail and body:
        kept = to_hebrew(body) + trail
        if hebrew_word_score(kept) > hebrew_word_score(full):
            return kept
    return full


def _best_english(word: str) -> str:
    """The word typed in English. Trailing punctuation is kept unless converting it reads better."""
    full = to_english(word)
    body, trail = _split_trailing(word)
    if trail and body:
        kept = to_english(body) + trail
        if english_word_score(full) > english_word_score(kept):
            return full
        return kept
    return full


def _skip(chunk: str) -> bool:
    """Numbers, links, e-mail addresses and paths are never converted."""
    lowered = chunk.lower()
    return (
        any(ch.isdigit() for ch in chunk)
        or "@" in chunk
        or "://" in chunk
        or lowered.startswith("www.")
        or "\\" in chunk
    )


# ---------- the whole text ----------


_DECISIVE: Final = 2


def convert_layout(text: str, direction: Direction = "auto") -> LayoutResult:
    """Fix words typed with the wrong keyboard language.

    direction: "auto" decides for every word; "to_hebrew" converts every English-letter
    word; "to_english" converts every Hebrew word.
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {', '.join(DIRECTIONS)}.")

    parts = re.split(r"(\s+)", text)  # words, with the spaces between them kept
    decisions: dict[int, str] = {}  # part index -> converted word
    unclear: list[tuple[int, str, str]] = []  # (index, script, converted)
    votes = {"hebrew": 0, "english": 0}  # which language the writer meant

    for i, chunk in enumerate(parts):
        if not chunk or chunk.isspace() or _skip(chunk):
            continue
        latin = any(_is_latin(ch) for ch in chunk)
        hebrew = any(is_hebrew_letter(ch) for ch in chunk)
        if latin == hebrew:  # no letters, or a mix like "ב-PDF": leave it
            continue

        if latin:
            converted = _best_hebrew(chunk)
            if direction == "to_hebrew":
                decisions[i] = converted
                continue
            if direction == "to_english":
                continue
            diff = hebrew_word_score(converted) - english_word_score(chunk)
            if diff >= _DECISIVE:
                decisions[i] = converted
                votes["hebrew"] += 1
            elif diff <= -_DECISIVE:
                votes["english"] += 1
            else:
                unclear.append((i, "latin", converted))
        else:
            converted = _best_english(chunk)
            if direction == "to_english":
                decisions[i] = converted
                continue
            if direction == "to_hebrew":
                continue
            diff = english_word_score(converted) - hebrew_word_score(chunk)
            if diff >= _DECISIVE:
                decisions[i] = converted
                votes["english"] += 1
            elif diff <= -_DECISIVE:
                votes["hebrew"] += 1
            else:
                unclear.append((i, "hebrew", converted))

    # Unclear words follow the rest of the text. With no other words to go by, an
    # English-letter word is converted (the user asked for a fix), a Hebrew word is kept.
    for i, script, converted in unclear:
        if script == "latin" and votes["hebrew"] >= votes["english"]:
            decisions[i] = converted
        elif script == "hebrew" and votes["english"] > votes["hebrew"]:
            decisions[i] = converted

    changes: list[tuple[str, str]] = []
    for i, converted in sorted(decisions.items()):
        if converted != parts[i]:
            changes.append((parts[i], converted))
            parts[i] = converted
    return LayoutResult("".join(parts), changes)
