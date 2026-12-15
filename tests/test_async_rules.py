"""The event loop only waits: inside an async tool, blocking work always goes through to_thread."""

from __future__ import annotations

import ast
import asyncio

import pytest

from .source import PACKAGE, SRC, Module, dotted, modules

# Called on the loop on purpose: pure computation on a short string, or reading settings that are already loaded.
PURE: set[str] = {
    f"{PACKAGE}.logic.layout.convert_layout",
    f"{PACKAGE}.logic.reverse.fix_reversed",
    f"{PACKAGE}.logic.safety.allowed_dirs",
    f"{PACKAGE}.utils.deadline.deadline",  # only sets a ContextVar
}
# Awaitable helpers of utils/concurrency: they are the way to leave the loop.
ASYNC_HELPERS: set[str] = {f"{PACKAGE}.utils.concurrency.to_thread", f"{PACKAGE}.utils.concurrency.exclusive_write"}
BLOCKING_MODULES = {"os", "shutil", "zipfile", "pyperclip", "subprocess", "tempfile", "io"}
BLOCKING_CALLS = {"open", "time.sleep", "input"}
BLOCKING_METHODS = {"read_text", "read_bytes", "write_text", "write_bytes", "iterdir", "rglob", "glob", "unlink",
                    "rename", "replace", "mkdir", "stat", "exists", "is_file", "is_dir", "resolve"}
RUNS_A_LOOP = {"asyncio.run", "anyio.run"}


def _async_functions(module: Module) -> list[ast.AsyncFunctionDef]:
    return [n for n in ast.walk(module.tree) if isinstance(n, ast.AsyncFunctionDef)]


def _blocking_calls(module: Module, func: ast.AsyncFunctionDef) -> list[str]:
    names = module.names()
    found: list[str] = []
    for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
        name = dotted(call.func)
        head, _, rest = name.partition(".")
        origin = names.get(head, head)
        full = f"{origin}.{rest}" if rest else origin
        internal = full.startswith((f"{PACKAGE}.logic.", f"{PACKAGE}.utils."))
        if (
            name in BLOCKING_CALLS
            or origin.split(".")[0] in BLOCKING_MODULES
            or (internal and full not in PURE | ASYNC_HELPERS)
            or (isinstance(call.func, ast.Attribute) and call.func.attr in BLOCKING_METHODS)
        ):
            found.append(f"line {call.lineno}: {name}()")
    return found


TOOL_MODULES = [m for m in modules() if m.layer == "tools"]


@pytest.mark.parametrize("module", TOOL_MODULES, ids=lambda m: m.rel)
def test_async_tools_do_not_block_the_loop(module: Module) -> None:
    wrong = [f"{f.name} {c}" for f in _async_functions(module) for c in _blocking_calls(module, f)]
    assert wrong == [], "pass the function to `await to_thread(...)` instead of calling it"


def test_every_tool_is_async() -> None:
    from hebrew_doctor.main import server

    async_names = {f.name for m in TOOL_MODULES for f in _async_functions(m)}
    tools = {t.name for t in asyncio.run(server.list_tools())}
    assert tools and tools <= async_names


@pytest.mark.parametrize("module", modules(), ids=lambda m: m.rel)
def test_only_main_starts_an_event_loop(module: Module) -> None:
    if module.rel == "main.py":
        return
    starts = [f"line {n.lineno}" for n in ast.walk(module.tree)
              if isinstance(n, ast.Call) and dotted(n.func) in RUNS_A_LOOP]
    assert starts == []


def test_the_rule_catches_a_blocking_call() -> None:
    """The checker itself works: a direct call to logic inside an async def is reported."""
    source = (
        "from ..logic import journal\n"
        "from ..logic.encoding import plan_encoding_fixes\n"
        "from ..utils.concurrency import to_thread\n"
        "async def tool(p):\n"
        "    await to_thread(plan_encoding_fixes, p)\n"
        "    journal.list_operations(5)\n"
        "    plan_encoding_fixes(p)\n"
        "    p.read_text()\n"
    )
    module = Module(SRC / "tools" / "fake.py", f"{PACKAGE}.tools.fake", ast.parse(source))
    found = _blocking_calls(module, _async_functions(module)[0])
    assert [f.split(":")[0] for f in found] == ["line 6", "line 7", "line 8"]
