"""Tests for utils/output.py: answers are cut to the size limits, and say where."""

from __future__ import annotations

from typing import Any

from hebrew_doctor.utils.output import clip_text, enforce_size, json_size


def envelope(data: Any, message: str = "done") -> dict[str, Any]:
    return {"success": True, "status": "success", "message": message, "data": data, "error": None,
            "truncated": False, "truncation": None}


def limits(**overrides: int) -> dict[str, int]:
    values = {"field_limit": 1000, "text_limit": 20_000, "max_bytes": 65_536}
    values.update(overrides)
    return values


def test_a_small_answer_is_not_touched() -> None:
    answer = envelope({"text": "שלום", "op_id": "x"})
    out = enforce_size(answer, **limits())
    assert out["truncated"] is False and out["truncation"] is None
    assert out["data"] == {"text": "שלום", "op_id": "x"}


def test_clip_text_marks_the_cut() -> None:
    out = clip_text("א" * 100, 30)
    assert len(out) <= 30
    assert out.endswith("chars]") and "cut" in out
    assert out.startswith("א")
    assert clip_text("short", 30) == "short"


def test_a_long_field_is_cut_and_reported() -> None:
    out = enforce_size(envelope({"items": [{"before": "x" * 5000}]}), **limits())
    assert len(out["data"]["items"][0]["before"]) <= 1000
    assert out["truncated"] is True
    assert out["truncation"]["fields"] == ["data.items[0].before"]


def test_the_main_text_has_its_own_larger_limit() -> None:
    out = enforce_size(envelope({"text": "y" * 5000}), **limits())
    assert out["data"]["text"] == "y" * 5000  # 5000 < text limit
    out = enforce_size(envelope({"text": "y" * 50_000}), **limits())
    assert len(out["data"]["text"]) <= 20_000
    assert out["truncation"]["fields"] == ["data.text"]


def test_the_whole_answer_fits_and_keeps_what_matters() -> None:
    rows = [{"path": f"D:\\תיקייה\\קובץ {i}.txt", "reason": "שם בג'יבריש " * 20} for i in range(500)]
    answer = envelope({"op_id": "20261215-101500-a1b2", "renames": {"total": 500, "items": rows, "truncated": False}})
    assert json_size(answer) > 200_000
    out = enforce_size(answer, **limits(max_bytes=8192))
    assert json_size(out) <= 8192
    assert out["data"]["op_id"] == "20261215-101500-a1b2"
    assert out["data"]["renames"]["total"] == 500  # the real count stays
    assert out["data"]["renames"]["truncated"] is True
    assert len(out["data"]["renames"]["items"]) < 500
    assert out["success"] is True and out["status"] == "success"
    assert out["truncation"]["original_bytes"] > out["truncation"]["returned_bytes"]
    assert "output was cut" in out["message"]


def test_hebrew_is_measured_in_bytes() -> None:
    # 3000 Hebrew letters are 6000 bytes: over a 5000-byte limit even though only 3000 characters.
    answer = envelope({"text": "ש" * 3000})
    out = enforce_size(answer, **limits(max_bytes=5000))
    assert json_size(out) <= 5000
    assert out["truncated"] is True


def test_the_error_hint_is_never_cut() -> None:
    hint = "h" * 1500
    answer = {"success": False, "status": "error", "message": "m", "data": None,
              "error": {"code": "timeout", "message": "x" * 1500, "hint": hint, "details": None},
              "truncated": False, "truncation": None}
    out = enforce_size(answer, **limits())
    assert out["error"]["hint"] == hint
    assert len(out["error"]["message"]) <= 1000
