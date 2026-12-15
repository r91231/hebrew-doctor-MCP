"""Keep every answer within the size limits, and say clearly where it was cut.

Three limits (all in .env): every single string (max_field_chars), the main 'data.text'
(max_text_chars), and the whole answer as UTF-8 JSON (max_output_bytes). Lists are halved
first; only then is the longest string shortened. Some keys are never cut.

Only the answer is cut. The real work (files, clipboard, journal) is never affected,
and every list keeps its real 'total'.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Final

MARKER: Final = "…[cut {n} chars]"
TEXT_PATH: Final = "data.text"
# Never shortened: what a client needs to react, and to undo.
PROTECTED: Final[frozenset[str]] = frozenset(
    {"success", "status", "data.op_id", "error.code", "error.hint", "truncated"}
)
_RESERVE: Final = 600  # room for the 'truncation' record and the note in 'message'

JSON = Any


def json_size(value: JSON) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def clip_text(text: str, limit: int) -> str:
    """text, or its start plus a marker that says how much was cut. The result is at most limit chars."""
    if len(text) <= limit:
        return text
    cut = len(text) - limit
    while True:
        marker = MARKER.format(n=cut)
        keep = max(0, limit - len(marker))
        if len(text) - keep == cut:
            return text[:keep] + marker
        cut = len(text) - keep


@dataclass
class _Cuts:
    fields: list[str] = field(default_factory=list)

    def add(self, path: str) -> None:
        if path not in self.fields:
            self.fields.append(path)


def _clip_strings(value: JSON, path: str, field_limit: int, text_limit: int, cuts: _Cuts) -> JSON:
    if isinstance(value, str):
        if path in PROTECTED:
            return value
        limit = text_limit if path == TEXT_PATH else field_limit
        if len(value) > limit:
            cuts.add(path)
            return clip_text(value, limit)
        return value
    if isinstance(value, dict):
        return {k: _clip_strings(v, f"{path}.{k}" if path else k, field_limit, text_limit, cuts) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip_strings(v, f"{path}[{i}]", field_limit, text_limit, cuts) for i, v in enumerate(value)]
    return value


def _lists(value: JSON, path: str, parent: dict[str, Any] | None) -> list[tuple[str, list[Any], dict[str, Any] | None]]:
    """Every non-empty list, with its path and the dict that holds it."""
    found: list[tuple[str, list[Any], dict[str, Any] | None]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            found.extend(_lists(v, f"{path}.{k}" if path else k, value))
    elif isinstance(value, list):
        if value:
            found.append((path, value, parent))
        for i, v in enumerate(value):
            found.extend(_lists(v, f"{path}[{i}]", None))
    return found


def _strings(value: JSON, path: str) -> list[tuple[str, str, Any, Any]]:
    """Every string that may be cut: (path, text, container, key)."""
    found: list[tuple[str, str, Any, Any]] = []
    items: list[tuple[Any, Any]] = list(value.items()) if isinstance(value, dict) else list(enumerate(value)) if isinstance(value, list) else []
    for k, v in items:
        p = (f"{path}.{k}" if path else str(k)) if isinstance(value, dict) else f"{path}[{k}]"
        if isinstance(v, str) and p not in PROTECTED:
            found.append((p, v, value, k))
        elif isinstance(v, dict | list):
            found.extend(_strings(v, p))
    return found


def enforce_size(
    answer: dict[str, Any], *, field_limit: int, text_limit: int, max_bytes: int
) -> dict[str, Any]:
    """Return the answer cut to the limits, with 'truncated' and 'truncation' filled in."""
    original = json_size(answer)
    cuts = _Cuts()
    out: dict[str, Any] = _clip_strings(answer, "", field_limit, text_limit, cuts)
    budget = max(1024, max_bytes - _RESERVE)

    # Halve the largest list (by size) until the answer fits.
    for _ in range(200):
        if json_size(out) <= budget:
            break
        lists = [(p, lst, parent) for p, lst, parent in _lists(out.get("data"), "data", out)]
        lists += [(p, lst, parent) for p, lst, parent in _lists(out.get("error"), "error", out)]
        if not lists:
            break
        path, lst, parent = max(lists, key=lambda item: json_size(item[1]))
        del lst[len(lst) // 2 :]
        cuts.add(path)
        if parent is not None and {"total", "items", "truncated"} <= parent.keys() and path.endswith(".items"):
            parent["truncated"] = True

    # Still too big: shorten the longest string until it fits.
    for _ in range(50):
        excess = json_size(out) - budget
        if excess <= 0:
            break
        candidates = _strings(out, "")
        if not candidates:
            break
        path, text, container, key = max(candidates, key=lambda c: len(c[1].encode("utf-8")))
        # Hebrew is 2 bytes per letter: cut by bytes, at least by the excess.
        keep_bytes = max(0, len(text.encode("utf-8")) - excess - 40)
        keep = len(text.encode("utf-8")[:keep_bytes].decode("utf-8", errors="ignore"))
        container[key] = clip_text(text, keep)
        cuts.add(path)

    if cuts.fields:
        out["truncated"] = True
        out["truncation"] = {"fields": cuts.fields, "original_bytes": original, "returned_bytes": 0}
        out["message"] = f"{out.get('message', '')} (output was cut: {', '.join(cuts.fields[:5])})".strip()
        out["truncation"]["returned_bytes"] = json_size(out)
    else:
        out["truncated"] = False
        out["truncation"] = None
    return out
