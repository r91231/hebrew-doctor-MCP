"""Tests for utils/deadline.py: long loops stop cleanly at a checkpoint."""

from __future__ import annotations

import pytest

from hebrew_doctor.models.errors import OperationTimeout
from hebrew_doctor.utils.deadline import checkpoint, current, deadline, request_shutdown


def test_no_deadline_means_no_limit(fake_clock: dict[str, float]) -> None:
    fake_clock["now"] += 10**6
    checkpoint("anything")  # does nothing


def test_checkpoint_stops_when_time_is_up(fake_clock: dict[str, float]) -> None:
    with deadline(10):
        checkpoint("first")
        fake_clock["now"] += 11
        with pytest.raises(OperationTimeout) as caught:
            checkpoint("D:\\a.txt")
    assert caught.value.code == "timeout"
    assert caught.value.stage == "D:\\a.txt"
    assert "10 seconds" in caught.value.message


def test_deadline_is_restored_after_the_block() -> None:
    with deadline(5) as d:
        assert current() is d
    assert current() is None


def test_cancel_stops_at_the_next_checkpoint() -> None:
    with deadline(100) as d:
        assert d is not None
        d.cancel()
        with pytest.raises(OperationTimeout, match="cancelled"):
            checkpoint()


def test_shutdown_stops_every_loop() -> None:
    request_shutdown()
    with pytest.raises(OperationTimeout) as caught:
        checkpoint()
    assert caught.value.code == "shutting_down"
