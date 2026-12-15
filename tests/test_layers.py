"""The layers stay separate: tool definitions → business logic → utilities → models.

main → tools → logic → utils → models. A layer imports only from the layers below it.
"""

from __future__ import annotations

import ast

import pytest

from .source import PACKAGE, Module, modules

# What each layer may import from inside the package.
ALLOWED: dict[str, set[str]] = {
    "models": {"models"},
    "utils": {"utils", "models", "config"},
    "logic": {"logic", "utils", "models", "config"},
    "tools": {"tools", "logic", "utils", "models", "config", "server"},
    "server": {"__init__"},
    "config": set(),
    "main": {"tools", "server", "config", "utils"},
    "__init__": set(),
}

# The tools layer never touches the disk, processes or the clipboard itself.
TOOLS_FORBIDDEN = {"os", "shutil", "subprocess", "pyperclip", "zipfile", "tempfile", "io"}
TOOLS_EXCEPTIONS = {"_framework.py": {"zipfile"}}  # only to recognize zipfile.BadZipFile as bad_zip

# The business logic knows nothing about MCP or the shape of tool inputs and answers.
LOGIC_FORBIDDEN = {"mcp", f"{PACKAGE}.models.inputs", f"{PACKAGE}.models.response", f"{PACKAGE}.models.outputs"}


def _layer_of(name: str) -> str | None:
    parts = name.split(".")
    if parts[0] != PACKAGE:
        return None
    layers = {m.layer for m in modules()}
    return parts[1] if len(parts) > 1 and parts[1] in layers else "__init__"  # "hebrew_doctor.__version__"


@pytest.mark.parametrize("module", modules(), ids=lambda m: m.rel)
def test_imports_go_down_the_layers(module: Module) -> None:
    wrong = [
        f"line {line}: {target}"
        for target, line in module.imports()
        if (layer := _layer_of(target)) is not None and layer not in ALLOWED[module.layer]
    ]
    assert wrong == [], f"{module.rel} ({module.layer}) may import only {sorted(ALLOWED[module.layer])}"


@pytest.mark.parametrize("module", [m for m in modules() if m.layer == "tools"], ids=lambda m: m.rel)
def test_tools_do_no_io_themselves(module: Module) -> None:
    allowed = TOOLS_EXCEPTIONS.get(module.path.name, set())
    wrong = [
        f"line {line}: {target}"
        for target, line in module.imports()
        if target.split(".")[0] in TOOLS_FORBIDDEN - allowed
    ]
    opens = [f"line {n.lineno}: open()" for n in ast.walk(module.tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"]
    assert wrong + opens == [], "file, process and clipboard work belongs in logic/ or utils/"


@pytest.mark.parametrize("module", [m for m in modules() if m.layer == "logic"], ids=lambda m: m.rel)
def test_logic_knows_nothing_about_mcp(module: Module) -> None:
    wrong = [
        f"line {line}: {target}"
        for target, line in module.imports()
        if target.split(".")[0] in LOGIC_FORBIDDEN or target in LOGIC_FORBIDDEN
    ]
    assert wrong == []


@pytest.mark.parametrize(
    "module",
    [m for m in modules() if m.layer == "tools" and not m.path.name.startswith("_")],
    ids=lambda m: m.rel,
)
def test_tool_definitions_have_no_loops(module: Module) -> None:
    """A loop in a tool definition is business logic that leaked out of logic/."""
    loops = [f"line {n.lineno}" for n in ast.walk(module.tree) if isinstance(n, (ast.For, ast.AsyncFor, ast.While))]
    assert loops == [], f"move the loop in {module.rel} into logic/"


def test_every_layer_is_checked() -> None:
    assert {m.layer for m in modules()} <= set(ALLOWED)
