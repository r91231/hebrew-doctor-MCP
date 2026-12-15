"""The package builds and contains exactly what it should: the code, its types and the command, no tests or secrets."""

from __future__ import annotations

import email
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

import hebrew_doctor

ROOT = Path(__file__).resolve().parents[1]
NEVER_SHIPPED = ("tests/", "playground/", ".env", ".backup/", ".mcp.json", ".playground-journal/", "__pycache__")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    out = tmp_path_factory.mktemp("dist")
    subprocess.run([uv, "build", "--out-dir", str(out), str(ROOT)], check=True, capture_output=True, shell=False)
    wheel = next(out.glob("*.whl"))
    sdist = next(out.glob("*.tar.gz"))
    return wheel, sdist


def test_the_wheel_has_the_code_types_and_command(built: tuple[Path, Path]) -> None:
    with zipfile.ZipFile(built[0]) as zf:
        names = zf.namelist()
        entry_points = next(n for n in names if n.endswith(".dist-info/entry_points.txt"))
        assert "hebrew-doctor = hebrew_doctor.main:main" in zf.read(entry_points).decode()
    for part in ("main.py", "server.py", "config.py", "py.typed", "tools/scan.py", "logic/journal.py",
                 "utils/process.py", "models/response.py"):
        assert f"hebrew_doctor/{part}" in names


def test_the_wheel_has_no_tests_or_secrets(built: tuple[Path, Path]) -> None:
    with zipfile.ZipFile(built[0]) as zf:
        names = zf.namelist()
    assert not [n for n in names if any(bad in n for bad in NEVER_SHIPPED)]
    assert all(n.startswith(("hebrew_doctor/", "hebrew_doctor-")) for n in names)


def test_the_sdist_has_no_secrets(built: tuple[Path, Path]) -> None:
    with tarfile.open(built[1]) as tf:
        names = [n.split("/", 1)[1] for n in tf.getnames() if "/" in n]
    assert ".env.example" in names and "LICENSE" in names and "README.md" in names
    assert not [n for n in names if n in (".env", ".mcp.json") or n.startswith(("playground/", ".backup/"))]


def test_the_version_comes_from_the_package(built: tuple[Path, Path]) -> None:
    with zipfile.ZipFile(built[0]) as zf:
        metadata = next(n for n in zf.namelist() if n.endswith(".dist-info/METADATA"))
        message = email.message_from_bytes(zf.read(metadata))
    assert message["Version"] == hebrew_doctor.__version__
    assert message["Name"] == "hebrew-doctor"
    assert message["License-Expression"] == "MIT"
