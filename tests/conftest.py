"""Shared test setup. pytest loads this file automatically before running the tests.

Every test runs isolated, with no manual setup:
- no HEBREW_DOCTOR_* variable from the developer's shell, and no .env file, is read;
- the allowed folder and the journal are temporary folders that pytest deletes;
- the clipboard is a fake one, so the tests also run on a machine without a GUI;
- retries do not really wait.
"""

from __future__ import annotations

import os
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from hebrew_doctor import config
from hebrew_doctor.config import Settings, get_settings
from hebrew_doctor.utils import deadline

MakeZip = Callable[[Path, dict[str, bytes], str], Path]


class RawNameInfo(zipfile.ZipInfo):
    """A ZIP entry whose name is stored as exact bytes, without the UTF-8 flag.

    Python always marks non-English names as UTF-8. Old ZIP programs did not, so to
    test them we override the (internal) method that turns the name into bytes.
    """

    raw_name: bytes

    def _encodeFilenameFlags(self) -> tuple[bytes, int]:
        return self.raw_name, self.flag_bits & ~0x800


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Tests marked windows_only are skipped on other systems instead of failing."""
    if sys.platform != "win32":
        skip = pytest.mark.skip(reason="needs Windows")
        for item in items:
            if "windows_only" in item.keywords:
                item.add_marker(skip)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """An empty folder that the server is allowed to work in during the test."""
    folder = tmp_path / "workspace"
    folder.mkdir()
    return folder


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Runs before every test: nothing from outside, journal and allowed folder in tmp_path."""
    for name in list(os.environ):
        if name.startswith(config.ENV_PREFIX):
            monkeypatch.delenv(name)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "no-such.env")
    monkeypatch.setenv("HEBREW_DOCTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HEBREW_DOCTOR_ALLOWED_DIRS", str(workspace))
    get_settings.cache_clear()
    deadline.reset_shutdown()
    yield
    get_settings.cache_clear()
    deadline.reset_shutdown()


@pytest.fixture
def settings() -> Settings:
    """The settings every module sees in this test. Change a field with mocker.patch.object(settings, ...)."""
    return get_settings()


@pytest.fixture(autouse=True)
def fake_clipboard(mocker: MockerFixture) -> dict[str, str]:
    """The clipboard is a variable: no test touches the real one."""
    store = {"text": ""}
    mocker.patch("pyperclip.paste", side_effect=lambda: store["text"])
    mocker.patch("pyperclip.copy", side_effect=lambda text: store.update(text=text))
    return store


@pytest.fixture(autouse=True)
def no_real_sleep(mocker: MockerFixture) -> MagicMock:
    """Retries of blocked files do not really wait."""
    return mocker.patch("hebrew_doctor.utils.retry.sleep")


@pytest.fixture
def fake_clock(mocker: MockerFixture) -> dict[str, float]:
    """Time that only moves when the test moves it: clock['now'] += 200."""
    clock = {"now": 1000.0}
    mocker.patch("hebrew_doctor.utils.deadline.monotonic", side_effect=lambda: clock["now"])
    return clock


@pytest.fixture
def make_zip() -> MakeZip:
    """Returns a function that writes a ZIP whose names are saved in an old encoding.

    make_zip(path, {"דוחות/סיכום.txt": b"..."}, "cp862")
    """

    def _make(path: Path, files: dict[str, bytes], encoding: str) -> Path:
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in files.items():
                raw = name.encode(encoding)
                info = RawNameInfo(raw.decode("cp437"))
                info.raw_name = raw
                zf.writestr(info, data)
        return path

    return _make
