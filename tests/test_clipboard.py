"""Tests for clipboard.py. A fake clipboard is used, so the real one is never touched."""

import pyperclip
import pytest

from hebrew_doctor.clipboard import ClipboardError, read_clipboard, write_clipboard


@pytest.fixture
def fake_clipboard(monkeypatch):
    """Replace the real clipboard with a variable for the length of one test."""
    store = {"text": ""}
    monkeypatch.setattr(pyperclip, "paste", lambda: store["text"])
    monkeypatch.setattr(pyperclip, "copy", lambda text: store.update(text=text))
    return store


def broken(*args):
    raise pyperclip.PyperclipException("no clipboard available")


def test_write_then_read(fake_clipboard):
    write_clipboard("שלום\nמה שלומך?")
    assert fake_clipboard["text"] == "שלום\nמה שלומך?"
    assert read_clipboard() == "שלום\nמה שלומך?"


def test_empty_clipboard(fake_clipboard):
    with pytest.raises(ClipboardError, match="empty"):
        read_clipboard()


def test_read_failure_becomes_clipboard_error(monkeypatch):
    monkeypatch.setattr(pyperclip, "paste", broken)
    with pytest.raises(ClipboardError, match="Could not read"):
        read_clipboard()


def test_write_failure_becomes_clipboard_error(monkeypatch):
    monkeypatch.setattr(pyperclip, "copy", broken)
    with pytest.raises(ClipboardError, match="Could not write"):
        write_clipboard("שלום")
