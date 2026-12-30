"""
GET /api/costs while a call is being saved. Tests docs/architecture.md §5: a step's cost and its `quoted` figures count the
same calls, whatever another process saves between two reads.

No network and no model: a scratch database.
"""

from jobagent import db


def call(conn, job: int) -> None:
    db.insert(conn, "llm_call", {"job_id": job, "prompt": "triage", "prompt_hash": "h", "model": "claude-sonnet-5-5",
                                 "cost": 0.02})


class SavedBetween:
    """A connection that saves one more call of the job right after each statement that reads the calls."""

    def __init__(self, conn, job: int):
        self.conn, self.job, self.saved = conn, job, 0

    def execute(self, sql, args=()):
        rows = self.conn.execute(sql, args).fetchall()
        if "llm_call" in sql:
            call(self.conn, self.job)
            self.saved += 1
        return Rows(rows)


class Rows(list):
    def fetchall(self):
        return self

    def fetchone(self):
        return self[0] if self else None


def test_a_call_saved_during_the_read_counts_in_both_figures_or_neither(conn):
    job = db.insert(conn, "job", {"kind": "triage_posting", "state": "running",
                                  "payload": {"posting_id": 1, "quoted": {"low": 0.1, "high": 0.4}}})
    call(conn, job)
    between = SavedBetween(conn, job)
    (step,) = db.costs(between, 7)["steps"]
    assert between.saved                             # a call was saved during the read
    assert step["cost"] == step["quoted"]["cost"] == 0.02
