"""The tests need no manual setup and never touch the developer's real files, settings or clipboard."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pyperclip

from hebrew_doctor import config
from hebrew_doctor.config import Settings
from hebrew_doctor.logic import journal
from hebrew_doctor.utils import retry


def test_settings_point_into_tmp_path(settings: Settings, tmp_path: Path) -> None:
    assert settings.allowed_dirs and all(d.is_relative_to(tmp_path) for d in settings.allowed_dirs)
    assert settings.data_dir is not None and settings.data_dir.is_relative_to(tmp_path)
    assert journal.data_dir().is_relative_to(tmp_path)


def test_no_env_file_is_read(tmp_path: Path) -> None:
    assert not config.ENV_FILE.exists()
    assert config.ENV_FILE.is_relative_to(tmp_path)


def test_only_the_test_variables_are_set(workspace: Path, tmp_path: Path) -> None:
    ours = {k: v for k, v in os.environ.items() if k.startswith(config.ENV_PREFIX)}
    assert ours == {
        "HEBREW_DOCTOR_ALLOWED_DIRS": str(workspace),
        "HEBREW_DOCTOR_DATA_DIR": str(tmp_path / "data"),
    }


def test_the_clipboard_is_fake(fake_clipboard: dict[str, str]) -> None:
    pyperclip.copy("שלום")
    assert fake_clipboard["text"] == "שלום"
    assert pyperclip.paste() == "שלום"


def test_retries_do_not_really_wait() -> None:
    calls = 0

    def blocked_once() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise PermissionError("busy")
        return "done"

    started = time.monotonic()
    assert retry.with_retry(blocked_once, delays=[30]) == "done"
    assert time.monotonic() - started < 1
