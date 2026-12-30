"""
The window of GET /api/costs. Tests docs/architecture.md §5: a step's cost and its `quoted` figures count the same calls,
whenever the clock moves between the reads.

No network and no model: a scratch database.
"""

import datetime as dt

import pytest

from jobagent import db

NOW = dt.datetime(2026, 12, 29, 12)


def stamp(at: dt.datetime) -> str:
    return f"{at:%Y-%m-%dT%H:%M:%SZ}"


class MovingClock:
    """A connection whose 'now' starts at NOW and is a second later at each statement that reads it."""

    def __init__(self, conn):
        self.conn, self.reads = conn, 0

    def execute(self, sql, args=()):
        if "'now'" in sql:
            sql = sql.replace("'now'", f"'{stamp(NOW + dt.timedelta(seconds=self.reads))}'")
            self.reads += 1
        return self.conn.execute(sql, args)


@pytest.mark.parametrize("days", db.COST_WINDOWS)
def test_a_quoted_call_on_the_edge_counts_in_both_figures(conn, days):
    job = db.insert(conn, "job", {"kind": "triage_posting", "state": "done",
                                  "payload": {"posting_id": 1, "quoted": {"low": 0.1, "high": 0.4}}})
    db.insert(conn, "llm_call", {"job_id": job, "prompt": "triage", "prompt_hash": "h", "model": "claude-sonnet-5-5",
                                 "cost": 0.02, "created_at": stamp(NOW - dt.timedelta(days=days))})
    clock = MovingClock(conn)
    (step,) = db.costs(clock, days)["steps"]
    assert clock.reads                               # the read went by this clock
    assert step["cost"] == 0.02 and step["quoted"] == {"jobs": 1, "low": 0.1, "high": 0.4, "cost": 0.02}
