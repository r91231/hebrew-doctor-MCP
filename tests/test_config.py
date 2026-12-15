"""Tests for config.py: settings from the environment and from a .env file."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import Field, SecretStr, ValidationError

from hebrew_doctor import config
from hebrew_doctor.config import Settings, get_settings


def write_env(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_values_are_read_from_a_dot_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = tmp_path / "מסמכים", tmp_path / "הורדות"
    env = write_env(
        tmp_path / ".env",
        f'HEBREW_DOCTOR_ALLOWED_DIRS={first}; "{second}"\nHEBREW_DOCTOR_MAX_ITEMS=7\nHEBREW_DOCTOR_TOOL_TIMEOUT=5.5\n',
    )
    monkeypatch.delenv("HEBREW_DOCTOR_ALLOWED_DIRS")
    monkeypatch.setattr(config, "ENV_FILE", env)
    get_settings.cache_clear()
    s = get_settings()
    assert s.allowed_dirs == [first.resolve(), second.resolve()]
    assert s.max_items == 7
    assert s.tool_timeout == 5.5


def test_an_environment_variable_wins_over_dot_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = write_env(tmp_path / ".env", "HEBREW_DOCTOR_MAX_ITEMS=7\n")
    monkeypatch.setattr(config, "ENV_FILE", env)
    monkeypatch.setenv("HEBREW_DOCTOR_MAX_ITEMS", "9")
    get_settings.cache_clear()
    assert get_settings().max_items == 9


def test_defaults_without_dot_env() -> None:
    s = get_settings()
    assert (s.max_items, s.max_output_bytes, s.tool_timeout) == (50, 65_536, 120)


@pytest.mark.parametrize(
    "name, value", [("MAX_ITEMS", "abc"), ("MAX_ITEMS", "0"), ("TOOL_TIMEOUT", "-1"), ("MAX_OUTPUT_BYTES", "10")]
)
def test_an_invalid_value_names_the_field(name: str, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(f"HEBREW_DOCTOR_{name}", value)
    with pytest.raises(ValidationError) as caught:
        Settings()
    assert caught.value.errors()[0]["loc"] == (name.lower(),)


def test_empty_data_dir_means_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEBREW_DOCTOR_DATA_DIR", "")
    assert Settings().data_dir is None


class _WithSecret(Settings):
    api_key: SecretStr = Field(SecretStr(""))


def test_a_secret_is_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEBREW_DOCTOR_API_KEY", "s3cr3t-value")
    s = _WithSecret()
    assert s.api_key.get_secret_value() == "s3cr3t-value"
    assert "s3cr3t-value" not in repr(s)
    assert "s3cr3t-value" not in str(s.model_dump())
    assert "s3cr3t-value" not in s.model_dump_json()
