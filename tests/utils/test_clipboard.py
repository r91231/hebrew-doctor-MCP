"""Tests for utils/clipboard.py. The fake clipboard from conftest.py is used, so the real one is never touched."""

from __future__ import annotations

import pyperclip
import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.models.errors import ClipboardError
from hebrew_doctor.utils.clipboard import read_clipboard, write_clipboard


def test_write_then_read(fake_clipboard: dict[str, str]) -> None:
    write_clipboard("שלום\nמה שלומך?")
    assert fake_clipboard["text"] == "שלום\nמה שלומך?"
    assert read_clipboard() == "שלום\nמה שלומך?"


def test_empty_clipboard() -> None:
    with pytest.raises(ClipboardError, match="empty") as caught:
        read_clipboard()
    assert caught.value.code == "clipboard_error"
    assert "text" in caught.value.hint


def test_read_failure_becomes_clipboard_error(mocker: MockerFixture) -> None:
    paste = mocker.patch("pyperclip.paste", side_effect=pyperclip.PyperclipException("no clipboard available"))
    with pytest.raises(ClipboardError, match="Could not read"):
        read_clipboard()
    paste.assert_called_once_with()


def test_write_failure_becomes_clipboard_error(mocker: MockerFixture) -> None:
    copy = mocker.patch("pyperclip.copy", side_effect=pyperclip.PyperclipException("no clipboard available"))
    with pytest.raises(ClipboardError, match="Could not write"):
        write_clipboard("שלום")
    copy.assert_called_once_with("שלום")
