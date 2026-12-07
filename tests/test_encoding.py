"""Tests for encoding.py: recognising gibberish and converting it back to Hebrew UTF-8."""

import pytest

from hebrew_doctor import encoding
from hebrew_doctor.encoding import (
    UTF8_BOM,
    convert,
    diagnose_bytes,
    diagnose_file,
    read_as_cp1252,
)

HEBREW = "שלום עולם\r\nזו שורה שנייה בקובץ"
FRENCH = "Où est le café? Très bien, merci à vous."


def legacy(text: str = HEBREW) -> bytes:
    """A file saved in the old Windows Hebrew encoding (case 1)."""
    return text.encode("cp1255")


def saved_gibberish(text: str = HEBREW) -> bytes:
    """Someone opened a cp1255 file, saw 'ùìåí' and saved it as UTF-8 (case 2)."""
    return read_as_cp1252(text.encode("cp1255")).encode("utf-8")


def saved_x_gibberish(text: str = HEBREW) -> bytes:
    """UTF-8 Hebrew read as Western ('×©×œ×•×') and saved as UTF-8 (case 3)."""
    return read_as_cp1252(text.encode("utf-8")).encode("utf-8")


# ---------- the three kinds of gibberish ----------


@pytest.mark.parametrize(
    "make, kind",
    [
        (legacy, "legacy_cp1255"),
        (saved_gibberish, "mojibake_cp1255"),
        (saved_x_gibberish, "mojibake_utf8"),
    ],
)
def test_gibberish_is_recognised_and_fixed_exactly(make, kind):
    data = make()
    d = diagnose_bytes(data)
    assert d.kind == kind
    assert d.needs_fix
    assert d.confidence == "high"
    assert convert(data, d).decode("utf-8") == HEBREW


def test_preview_shows_a_line_before_and_after():
    d = diagnose_bytes(legacy())
    assert d.sample_before == "ùìåí òåìí"
    assert d.sample_after == "שלום עולם"


def test_short_text_gets_medium_confidence():
    d = diagnose_bytes(legacy("שלום"))
    assert d.kind == "legacy_cp1255"
    assert d.confidence == "medium"


def test_saved_gibberish_with_a_bom_inside_is_not_doubled():
    data = read_as_cp1252(UTF8_BOM + HEBREW.encode("utf-8")).encode("utf-8")  # starts with "ï»¿"
    d = diagnose_bytes(data)
    assert d.kind == "mojibake_utf8"
    assert convert(data, d).decode("utf-8") == HEBREW


# ---------- details that must survive the conversion ----------


@pytest.mark.parametrize("newline", ["\r\n", "\n"])
def test_line_endings_are_kept(newline):
    text = f"שורה ראשונה{newline}שורה שנייה{newline}שורה שלישית{newline}"
    out = convert(legacy(text), diagnose_bytes(legacy(text)))
    assert out.decode("utf-8") == text


def test_niqqud_survives():
    text = "שָׁלוֹם עוֹלָם וּמְלוֹאוֹ"
    d = diagnose_bytes(legacy(text))
    assert d.kind == "legacy_cp1255"
    assert convert(legacy(text), d).decode("utf-8") == text


def test_english_and_digits_inside_hebrew_survive():
    text = "הזמנה 2026 מ-Amazon, סכום 99.90 ש\"ח"
    d = diagnose_bytes(legacy(text))
    assert convert(legacy(text), d).decode("utf-8") == text


# ---------- files that must NOT be touched ----------


def test_good_utf8_hebrew_is_left_alone():
    d = diagnose_bytes(HEBREW.encode("utf-8"))
    assert d.kind == "utf8_ok"
    assert not d.needs_fix


def test_french_utf8_is_not_turned_into_hebrew():
    assert diagnose_bytes(FRENCH.encode("utf-8")).kind == "utf8_ok"


def test_french_in_western_encoding_is_not_turned_into_hebrew():
    assert diagnose_bytes(FRENCH.encode("cp1252")).kind == "legacy_other"


@pytest.mark.parametrize(
    "data, kind",
    [
        (b"", "empty"),
        (b"hello world 123", "ascii"),
        ("שלום".encode("utf-16"), "utf16"),
        (b"PK\x03\x04\x00\x00binary", "binary"),
    ],
)
def test_other_kinds(data, kind):
    d = diagnose_bytes(data)
    assert d.kind == kind
    assert not d.needs_fix


def test_convert_refuses_when_there_is_nothing_to_fix():
    data = HEBREW.encode("utf-8")
    with pytest.raises(ValueError, match="Nothing to fix"):
        convert(data, diagnose_bytes(data))


# ---------- CSV files and Excel ----------


def test_csv_gets_a_bom_so_excel_reads_it():
    d = diagnose_bytes(legacy(), is_csv=True)
    out = convert(legacy(), d)
    assert out.startswith(UTF8_BOM)
    assert out[len(UTF8_BOM):].decode("utf-8") == HEBREW


def test_good_utf8_csv_without_bom_only_gets_a_bom():
    data = HEBREW.encode("utf-8")
    d = diagnose_bytes(data, is_csv=True)
    assert d.kind == "csv_missing_bom"
    assert convert(data, d) == UTF8_BOM + data


def test_good_utf8_csv_with_bom_is_left_alone():
    assert diagnose_bytes(UTF8_BOM + HEBREW.encode("utf-8"), is_csv=True).kind == "utf8_ok"


# ---------- diagnose_file on real files ----------


def test_diagnose_file_csv_and_txt(workspace):
    csv = workspace / "רשימה.csv"
    txt = workspace / "כתוביות.srt"
    csv.write_bytes(legacy())
    txt.write_bytes(legacy())

    d_csv = diagnose_file(csv)
    d_txt = diagnose_file(txt)
    assert d_csv.add_bom and convert(csv.read_bytes(), d_csv).startswith(UTF8_BOM)
    assert not d_txt.add_bom and not convert(txt.read_bytes(), d_txt).startswith(UTF8_BOM)


def test_diagnose_file_does_not_change_the_file(workspace):
    f = workspace / "a.txt"
    f.write_bytes(legacy())
    diagnose_file(f)
    assert f.read_bytes() == legacy()


def test_unsupported_extension_is_skipped(workspace):
    f = workspace / "מסמך.docx"
    f.write_bytes(legacy())
    assert diagnose_file(f).kind == "unsupported"


def test_large_file_is_skipped(workspace, monkeypatch):
    monkeypatch.setattr(encoding, "MAX_SIZE", 10)  # pretend the limit is 10 bytes
    f = workspace / "a.txt"
    f.write_bytes(legacy())
    assert diagnose_file(f).kind == "too_large"
