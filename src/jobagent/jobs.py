"""
The job table: HANDLERS, enqueue, claim, run, retry, parking and recovery.
Implements the design document, §2.1.

A handler is fn(payload, *, conn, job_id) -> dict, named in HANDLERS by import
path and imported the first time its kind runs. The worker (worker.py) calls
run_next in a loop; everything about how a job moves between states is here.
Every write goes through db.insert and db.update, so JSON is encoded in one
place (§1).

A REDUCED MODULE. The functions here are the working system's, with the
branches cut that belong to parts not published yet: cancelling a running job,
the overnight run and its batches, the priority bands that order a night's
triages, the dismissal of jobs for archived postings, and the triage slots
(the triage lane here is one worker). HANDLERS names the three kinds this
release holds an agent for; the working system has eleven.
"""

import importlib
import sqlite3
import traceback
from typing import Callable

from jobagent import db

# kind -> "module:function", its agent. Only kinds whose agent is built; each step that
# builds one adds it. A kind's module is imported the first time it runs, so a job
# loads only its own agent's dependencies (§2.1).
HANDLERS: dict[str, str] = {
    "poll_all": "jobagent.agents.poll:poll_all",
    "triage_posting": "jobagent.agents.triage:triage_posting",
    "check_evidence": "jobagent.agents.triage:check_evidence",
}

# Every kind an enqueue item may name in this release (§2.1).
KINDS = ("poll_all", "triage_posting", "check_evidence")

# The worker's lanes (§2.1, Lanes): the fetch lane claims only the kinds that fetch over HTTP and make no
# model call, the triage lane the triages and the evidence checks, the main lane every other kind, so a kind
# added later runs in the main lane unless it is named here.
FETCH_KINDS = ("poll_all",)
TRIAGE_KINDS = ("triage_posting", "check_evidence")
MAIN, FETCH, TRIAGE = "main", "fetch", "triage"
LANES = (MAIN, FETCH, TRIAGE)
LANE: str | None = None                              # the lane this process's worker runs, set by worker.main (§2.1)

RETRY_DELAYS = (60, 300)                             # seconds: after the first failure, then any later (§2.1)
ENQUEUE_KEYS = {"kind", "payload", "priority"}       # an enqueue item; priority is optional (§2.1)
BACKGROUND = 0                                       # poll_all, and whatever it enqueues (§2.1)


class NeedsInput(Exception):
    """Raised by an agent to park its job as needs_input (§2.1)."""

    def __init__(self, reason: str, *, field: str | None = None, screenshot_path: str | None = None,
                 detail: dict | None = None):
        super().__init__(reason)
        self.reason, self.field, self.screenshot_path, self.detail = reason, field, screenshot_path, detail

    def result(self) -> dict:
        result = {"reason": self.reason, "field": self.field, "screenshot_path": self.screenshot_path}
        if self.detail is not None:
            result["detail"] = self.detail
        return result


class Defer(Exception):
    """Raised to put a job back to queued until run_after, attempts unchanged, keeping {reason, run_after} as its
    result (§2.1): not a failure, a wait."""

    def __init__(self, reason: str, *, run_after: str):
        super().__init__(reason)
        self.reason, self.run_after = reason, run_after

    def result(self) -> dict:
        return {"reason": self.reason, "run_after": self.run_after}


def handler(kind: str) -> Callable[..., dict]:
    """The function HANDLERS names for a kind, its module imported on first use (§2.1)."""
    module, _, name = HANDLERS[kind].partition(":")
    return getattr(importlib.import_module(module), name)


def enqueue(conn: sqlite3.Connection, kind: str, payload: dict | None = None, *,
            priority: int = 0, parent_job_id: int | None = None, run_after: str | None = None) -> int:
    """Insert a queued job and return its id (§2.1)."""
    row = {"kind": kind, "payload": {} if payload is None else payload,
           "priority": priority, "parent_job_id": parent_job_id}
    if run_after is not None:
        row["run_after"] = run_after
    return db.insert(conn, "job", row)


def enqueue_poll(conn: sqlite3.Connection, *, priority: int = 0) -> tuple[int, bool]:
    """A poll_all, unless one is already queued or running: (its id, whether it is new) (§2.3)."""
    with db.transaction(conn):
        found = conn.execute("SELECT id FROM job WHERE kind = 'poll_all' AND state IN ('queued', 'running')"
                             " ORDER BY id LIMIT 1").fetchone()
        if found is not None:
            return found["id"], False
        return enqueue(conn, "poll_all", priority=priority), True


def lane_of(kind: str) -> str:
    """The lane that claims a kind (§2.1, Lanes): FETCH for FETCH_KINDS, TRIAGE for TRIAGE_KINDS, MAIN for every other."""
    return FETCH if kind in FETCH_KINDS else TRIAGE if kind in TRIAGE_KINDS else MAIN


def lane_kinds(lane: str | None, kinds=None) -> list[str]:
    """Of `kinds` (HANDLERS by default), those `lane` claims; every one for lane None (§2.1, Lanes)."""
    if lane is not None and lane not in LANES:
        raise ValueError(f"no lane {lane!r}: the lanes are {', '.join(LANES)} (§2.1, Lanes)")
    return [k for k in (HANDLERS if kinds is None else kinds) if lane is None or lane_of(k) == lane]


def lane_where(lane: str | None) -> tuple[str, list[str]]:
    """A job's lane as SQL over `kind`, with its parameters: any kind for lane None (§2.1, Lanes). The main lane is
    every kind but FETCH_KINDS and TRIAGE_KINDS, named or not, so a kind with no handler yet is still the main lane's."""
    lane_kinds(lane, ())                             # an unknown lane is refused here too
    if lane is None:
        return "1", []
    if lane == MAIN:
        others = FETCH_KINDS + TRIAGE_KINDS
        return f"kind NOT IN ({', '.join('?' * len(others))})", list(others)
    kinds = FETCH_KINDS if lane == FETCH else TRIAGE_KINDS
    return f"kind IN ({', '.join('?' * len(kinds))})", list(kinds)


class FetchLaneCall(RuntimeError):
    """A model call made inside the fetch lane, which makes none (§2.1, Lanes): its job fails like any other error."""


def refuse_in_fetch_lane(conn: sqlite3.Connection, job_id: int | None) -> None:
    """llm.call's lane check (§2.1, Lanes): inside a fetch-lane worker, refuse, naming the job's kind."""
    if LANE != FETCH:
        return
    kind = None
    if job_id is not None:
        row = conn.execute("SELECT kind FROM job WHERE id = ?", (job_id,)).fetchone()
        kind = row["kind"] if row is not None else None
    raise FetchLaneCall(f"a model call inside the fetch lane, from a {kind or 'job-less'} call: the fetch lane makes "
                        f"no model call (§2.1, Lanes)")


def _claimable(lane: str | None = None) -> tuple[str, list[str]]:
    """The claim's condition: queued, a kind with a handler, in `lane` when one is named, and run_after come (§2.1).
    claim and claimable share it, so a count of waiting work can't disagree with the claim."""
    kinds = lane_kinds(lane)
    if not kinds:                                    # no kind with a handler in this lane: nothing matches
        return "0", []
    return (f"""state = 'queued' AND kind IN ({', '.join('?' * len(kinds))})
                AND (run_after IS NULL OR run_after <= {db.NOW})""", kinds)


# The claim's order (§2.1): priority, then a check before any other kind, oldest first.
CLAIM_ORDER = "priority DESC, kind = 'check_evidence' DESC, created_at, id"


def claim(conn: sqlite3.Connection, *, lane: str | None = None, by: str | None = None) -> dict | None:
    """Take the first queued job with a handler whose run_after has come, in CLAIM_ORDER, and set it running,
    clearing run_after and the result a deferred job kept while it waited (§2.1). With a lane, only that lane's
    kinds (§2.1, Lanes); the one BEGIN IMMEDIATE transaction keeps two workers from taking one job. `by`, the
    claiming worker's name, goes into job.claimed_by. None when there is none."""
    if not HANDLERS:
        return None
    where, kinds = _claimable(lane)
    with db.transaction(conn):
        found = conn.execute(f"""SELECT id FROM job WHERE {where} ORDER BY {CLAIM_ORDER} LIMIT 1""", kinds).fetchone()
        if found is None:
            return None
        db.update(conn, "job", found["id"], {"state": "running", "started_at": _now(conn), "run_after": None,
                                               "result": {}, "claimed_by": by})
        return db.get(conn, "job", found["id"])


def run_job(conn: sqlite3.Connection, job: dict) -> None:
    """Run a claimed job's handler and record what happened: done with its
    successors, parked, deferred, retried or failed (§2.1). A handler that won't import
    fails its job like any other error."""
    try:
        result = handler(job["kind"])(job["payload"], conn=conn, job_id=job["id"])
    except NeedsInput as parked:
        _rollback_open(conn)
        _park(conn, job["id"], parked.result())
        return
    except Defer as deferred:
        _rollback_open(conn)
        with db.transaction(conn):                   # not a failure: attempts stays; the one result kept while queued
            db.update(conn, "job", job["id"], {"state": "queued", "result": deferred.result(), "finished_at": None,
                                               "run_after": deferred.run_after})
        return
    except Exception:
        error = traceback.format_exc()
        _rollback_open(conn)
        _record_failure(conn, job["id"], error)
        return
    broken = _broken_contract(conn, result)
    if broken:
        _rollback_open(conn)
        _record_failure(conn, job["id"], f"broken contract: {broken}", retry=False)
        return
    with db.transaction(conn):                       # validated: an error here is bookkeeping and ends the worker
        for item in result.get("enqueue", []):       # a successor inherits its parent's priority (§2.1)
            enqueue(conn, item["kind"], item["payload"], priority=item.get("priority", job["priority"]),
                    parent_job_id=job["id"])
        db.update(conn, "job", job["id"], {"state": "done", "result": result, "finished_at": _now(conn)})


def claimable(conn: sqlite3.Connection, *, lane: str | None = None) -> int:
    """How many jobs the claim could take now, in `lane` when one is named (§2.1)."""
    if not HANDLERS:
        return 0
    where, kinds = _claimable(lane)
    return conn.execute(f"SELECT count(*) FROM job WHERE {where}", kinds).fetchone()[0]


def run_next(conn: sqlite3.Connection, *, lane: str | None = None, by: str | None = None) -> int | None:
    """Claim one job, of `lane`'s kinds when one is named, as worker `by`, and run it. Returns its id, or None when
    none can be claimed."""
    job = claim(conn, lane=lane, by=by)
    if job is None:
        return None
    run_job(conn, job)
    return job["id"]


def recover(conn: sqlite3.Connection, lane: str | None = None) -> list[int]:
    """Apply the retry rule to every job left running by a crash. Called once at worker
    start, under that lane's worker lock, for that lane's kinds only, so a lane starting never recovers a job the
    other lane's worker is running (§2.1, Lanes); lane None recovers every kind. Returns the ids recovered."""
    where, params = lane_where(lane)
    with db.transaction(conn):
        ids = [r["id"] for r in conn.execute(f"SELECT id FROM job WHERE state = 'running' AND {where} ORDER BY id",
                                             params).fetchall()]
        for job_id in ids:
            _record_failure(conn, job_id, "crashed: left running when the worker stopped")
    return ids


def _broken_contract(conn: sqlite3.Connection, result) -> str | None:
    """What a returned result breaks of the handler contract, or None (§2.1)."""
    if conn.in_transaction:
        return "handler returned with a transaction open; rolled back"
    if not isinstance(result, dict):
        return f"handler returned {type(result).__name__}, not dict"
    try:
        db.to_json(result)                           # the encoder db.update stores it with
    except (TypeError, ValueError) as e:
        return f"result does not serialize to JSON: {e}"
    items = result.get("enqueue", [])
    if not isinstance(items, list):
        return f"enqueue is {type(items).__name__}, not a list"
    for item in items:
        if not isinstance(item, dict):
            return f"enqueue item is {type(item).__name__}, not dict"
        missing, unknown = {"kind", "payload"} - set(item), set(item) - ENQUEUE_KEYS
        if missing or unknown:
            return f"enqueue item {item!r}: missing {sorted(missing)}, unknown {sorted(unknown)}"
        if not isinstance(item["kind"], str) or item["kind"] not in KINDS:
            return f"enqueue item kind {item['kind']!r} is not a §2.1 kind"
        if not isinstance(item["payload"], dict):
            return f"enqueue item payload is {type(item['payload']).__name__}, not dict"
        priority = item.get("priority", 0)
        if not isinstance(priority, int) or isinstance(priority, bool):
            return f"enqueue item priority is {type(priority).__name__}, not int"
    return None


def _now(conn: sqlite3.Connection, seconds: int = 0) -> str:
    """SQLite's clock, in §1's timestamp format, `seconds` from now."""
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (f"+{seconds} seconds",)).fetchone()[0]


def _rollback_open(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.execute("ROLLBACK")


def _park(conn: sqlite3.Connection, job_id: int, result: dict, error: str | None = None) -> None:
    fields = {"state": "needs_input", "result": result, "finished_at": None}
    if error is not None:
        fields["error"] = error
    with db.transaction(conn):
        db.update(conn, "job", job_id, fields)


def _record_failure(conn: sqlite3.Connection, job_id: int, error: str, *, retry: bool = True) -> None:
    """attempts + 1; then queued with run_after pushed back while attempts
    remain and retry is allowed, else failed (§2.1)."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        attempts = job["attempts"] + 1
        db.update(conn, "job", job_id, {"attempts": attempts})
        if retry and attempts < job["max_attempts"]:
            delay = RETRY_DELAYS[min(attempts, len(RETRY_DELAYS)) - 1]
            db.update(conn, "job", job_id, {"state": "queued", "result": {}, "error": error,
                                            "finished_at": None, "run_after": _now(conn, delay)})
        else:
            db.update(conn, "job", job_id, {"state": "failed", "error": error, "finished_at": _now(conn)})
