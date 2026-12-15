"""The whole code base passes mypy in strict mode (settings in pyproject.toml), as part of `uv run pytest`."""

from __future__ import annotations

from pathlib import Path

import pytest
from mypy import api

ROOT = Path(__file__).resolve().parents[1]


def test_mypy_strict_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)  # mypy reads [tool.mypy] and its file list from the project folder
    out, err, status = api.run([])
    assert status == 0, out + err
