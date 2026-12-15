"""System commands run only as a list of arguments, without a shell, and only through utils/process.py."""

from __future__ import annotations

import ast

import pytest

from .source import Module, dotted, modules

PROCESS_MODULE = "utils/process.py"
NEVER = {"os.system", "os.popen", "os.startfile", "os.spawnl", "os.spawnv", "os.spawnlp", "os.spawnvp"}


def _calls(module: Module) -> list[ast.Call]:
    return [n for n in ast.walk(module.tree) if isinstance(n, ast.Call)]


@pytest.mark.parametrize("module", modules(), ids=lambda m: m.rel)
def test_no_shell_true(module: Module) -> None:
    wrong = [
        f"line {c.lineno}"
        for c in _calls(module)
        for kw in c.keywords
        if kw.arg == "shell" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False)
    ]
    assert wrong == []


@pytest.mark.parametrize("module", modules(), ids=lambda m: m.rel)
def test_no_os_shell_functions(module: Module) -> None:
    wrong = [
        f"line {c.lineno}: {name}"
        for c in _calls(module)
        if (name := dotted(c.func)) in NEVER or name.startswith("os.exec")
    ]
    assert wrong == []


@pytest.mark.parametrize("module", modules(), ids=lambda m: m.rel)
def test_processes_start_only_in_utils_process(module: Module) -> None:
    if module.rel == PROCESS_MODULE:
        return
    starts = [
        f"line {c.lineno}: {name}"
        for c in _calls(module)
        if (name := dotted(c.func)).startswith(("subprocess.", "asyncio.create_subprocess", "anyio.run_process",
                                                "anyio.open_process"))
    ]
    imports = [f"line {line}: import {t}" for t, line in module.imports() if t.split(".")[0] == "subprocess"]
    assert starts + imports == [], "run commands with utils.process.run_command"


def test_run_command_gets_a_list_not_a_string() -> None:
    """Inside utils/process.py, the process is started from a list, never from a string or an f-string."""
    module = next(m for m in modules() if m.rel == PROCESS_MODULE)
    starts = [c for c in _calls(module) if dotted(c.func) in {"anyio.run_process", "subprocess.run", "subprocess.Popen"}]
    assert starts, "utils/process.py should start the process itself"
    for call in starts:
        first = call.args[0] if call.args else None
        assert not isinstance(first, (ast.Constant, ast.JoinedStr, ast.BinOp)), f"line {call.lineno}"
