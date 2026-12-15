"""The documentation does not go out of date: every tool, parameter, error code and setting is in it."""

from __future__ import annotations

import asyncio
import re
import typing
from pathlib import Path

import pytest

from hebrew_doctor.config import ENV_PREFIX, Settings
from hebrew_doctor.main import server
from hebrew_doctor.models.errors import ErrorCode

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
ENV_EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")
TOOLS = {t.name: t for t in asyncio.run(server.list_tools())}


def _sections(level: str) -> dict[str, str]:
    """'### name' -> the text up to the next heading of the same or a higher level."""
    parts = re.split(rf"^({level} .+)$", README, flags=re.MULTILINE)
    return {parts[i][len(level) + 1:].strip(): parts[i + 1].split("\n## ")[0] for i in range(1, len(parts), 2)}


TOOL_SECTIONS = {name: text for name, text in _sections("###").items() if re.fullmatch(r"[a-z_]+", name)}


def _table_names(text: str) -> set[str]:
    """The `name` in the first column of every table row."""
    return set(re.findall(r"^\| `([^`]+)` \|", text, flags=re.MULTILINE))


def test_every_tool_has_a_section_and_no_section_is_left_over() -> None:
    assert set(TOOL_SECTIONS) == set(TOOLS)


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_every_parameter_is_in_the_tools_table(name: str) -> None:
    parameters = set(TOOLS[name].input_schema.get("properties", {}))
    assert parameters == _table_names(TOOL_SECTIONS[name]), f"the parameter table of '### {name}'"


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_required_parameters_are_marked(name: str) -> None:
    for parameter in TOOLS[name].input_schema.get("required", []):
        assert re.search(rf"^\| `{parameter}` \| \w+ \| חובה \|", TOOL_SECTIONS[name], flags=re.MULTILINE), parameter


def test_every_error_code_is_in_the_table() -> None:
    codes = set(typing.get_args(ErrorCode))
    table = _table_names(_sections("##")["קודי שגיאה"])
    assert codes == table


def _env_names() -> set[str]:
    return {f"{ENV_PREFIX}{name.upper()}" for name in Settings.model_fields}


def test_every_setting_is_in_the_env_table() -> None:
    assert _env_names() == _table_names(_sections("###")["קובץ ‎.env"])


def test_every_setting_is_in_env_example() -> None:
    in_example = set(re.findall(rf"^({ENV_PREFIX}\w+)=", ENV_EXAMPLE, flags=re.MULTILINE))
    assert _env_names() == in_example
