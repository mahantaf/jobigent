"""
The wall-clock checks' readings (docs/architecture.md §6, Proof, the new interface: The motion checks;
tests/ui/load_retry.py). The load average is faked; nothing waits.
"""

import os

import pytest

from tests import route_budget
from tests.ui import load_retry


def frames(*drawn):
    """Drawn frames, each (ms, top), of one element."""
    return [{"t": t, "tr": {"row": {"top": top}}} for t, top in drawn]


JUMP = frames((0, 0), (16, 100))                                                # one step, all of the move
STALLED = frames((0, 0), (16, 5), (32, 10), (62, 95), (78, 100))                # 85% of it, after a 30 ms stall


@pytest.mark.parametrize("miss", [
    lambda: load_retry.within(2089, high=2000, said="the work, ms"),
    lambda: load_retry.holds(False, "the wait"),
    lambda: load_retry.no_jump(JUMP, "row", reduced=False),
    lambda: load_retry.no_jump(STALLED, "row", reduced=False),
    lambda: route_budget.held([0.31], 0.3, "GET /api/tonight"),
])
def test_a_failed_reading_gives_the_load_it_was_read_at(monkeypatch, miss):
    monkeypatch.setattr(os, "cpu_count", lambda: 112)
    monkeypatch.setattr(os, "getloadavg", lambda: (71.3, 50.0, 40.0))
    with pytest.raises(AssertionError) as e:
        miss()
    assert "71.3" in str(e.value) and "112" in str(e.value)
