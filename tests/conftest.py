"""Shared test setup. pytest loads this file automatically before running the tests.

Every test runs in its own temporary folder, so tests never touch the real
journal, real backups or real user files.
"""

import zipfile
from pathlib import Path

import pytest


class RawNameInfo(zipfile.ZipInfo):
    """A ZIP entry whose name is stored as exact bytes, without the UTF-8 flag.

    Python always marks non-English names as UTF-8. Old ZIP programs did not, so to
    test them we override the (internal) method that turns the name into bytes.
    """

    raw_name: bytes

    def _encodeFilenameFlags(self):
        return self.raw_name, self.flag_bits & ~0x800


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """An empty folder that the server is allowed to work in during the test."""
    folder = tmp_path / "workspace"
    folder.mkdir()
    return folder


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs before every test: point the journal and the allowed folders at temporary folders."""
    monkeypatch.setenv("HEBREW_DOCTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HEBREW_DOCTOR_ALLOWED_DIRS", str(workspace))


@pytest.fixture
def make_zip():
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
