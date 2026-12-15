"""Helpers for the tests that read the source code (layers, no shell, async rules)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path

PACKAGE = "hebrew_doctor"
SRC = Path(__file__).resolve().parents[1] / "src" / PACKAGE


@dataclass(frozen=True)
class Module:
    path: Path
    name: str  # dotted, for example "hebrew_doctor.logic.journal"
    tree: ast.Module

    @property
    def rel(self) -> str:
        return self.path.relative_to(SRC).as_posix()

    @property
    def layer(self) -> str:
        """The first part after the package: 'tools', 'logic', 'utils', 'models', or a top-level module."""
        parts = self.name.split(".")
        return parts[1] if len(parts) > 1 else "__init__"

    def _from_target(self, node: ast.ImportFrom) -> str:
        package = self.name if self.path.name == "__init__.py" else self.name.rsplit(".", 1)[0]
        parts = package.split(".")
        base = parts[: len(parts) - node.level + 1] if node.level else []
        return ".".join([*base, *([node.module] if node.module else [])])

    def imports(self) -> Iterator[tuple[str, int]]:
        """(absolute module name, line) for every import, relative ones resolved."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield alias.name, node.lineno
            elif isinstance(node, ast.ImportFrom):
                target = self._from_target(node)
                if node.module is None:  # "from . import journal": each name is a module
                    for alias in node.names:
                        yield f"{target}.{alias.name}", node.lineno
                else:
                    yield target, node.lineno

    def names(self) -> dict[str, str]:
        """Local name -> what it is: {"journal": "hebrew_doctor.logic.journal", "os": "os", ...}."""
        found: dict[str, str] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom):
                target = self._from_target(node)
                for alias in node.names:
                    found[alias.asname or alias.name] = f"{target}.{alias.name}"
        return found


@cache
def modules() -> tuple[Module, ...]:
    found: list[Module] = []
    for path in sorted(SRC.rglob("*.py")):
        parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        found.append(Module(path, ".".join(parts), ast.parse(path.read_text(encoding="utf-8"), str(path))))
    return tuple(found)


def dotted(node: ast.expr) -> str:
    """'os.path.join' for an attribute chain, '' when it is not one."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = dotted(node.value)
        return f"{head}.{node.attr}" if head else ""
    return ""
