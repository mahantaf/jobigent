"""
The job table: HANDLERS, enqueue, claim, run, retry, parking and recovery.
Implements docs/architecture.md §2.1.

A handler is fn(payload, *, conn, job_id) -> dict, named in HANDLERS by import
path and imported the first time its kind runs. The worker (worker.py) calls
run_next in a loop; everything about how a job moves between states is here.
Every write goes through db.insert and db.update, so JSON is encoded in one
place (§1).
"""

import datetime as dt
import importlib
import json
import sqlite3
import traceback
from typing import Callable

from jobagent import db

# kind -> "module:function", its agent. Only kinds whose agent is built; each step that
# builds one adds it. A kind's module is imported the first time it runs, so a job
# loads only its own agent's dependencies (§2.1).
HANDLERS: dict[str, str] = {
    "poll_all": "jobagent.agents.poll:poll_all",
    "discover_company": "jobagent.agents.discover:discover_company",
    "ingest_url": "jobagent.agents.discover:ingest_url",
    "research_company": "jobagent.research:research_company",
    "check_open": "jobagent.agents.open_check:check_open",
    "triage_posting": "jobagent.agents.triage:triage_posting",
    "check_evidence": "jobagent.agents.triage:check_evidence",
    "tailor_resume": "jobagent.agents.tailor:tailor_resume",
    "review_resume": "jobagent.agents.review:review_resume",
    "revise_resume": "jobagent.agents.tailor:revise_resume",
    "tailor_answer": "jobagent.agents.tailor:tailor_answer",
    "fill_application": "jobagent.agents.apply:fill_application",
}

# Every §2.1 kind, built or not: an enqueue item must name one (§2.1).
KINDS = ("poll_all", "discover_company", "ingest_url", "research_company", "check_open", "triage_posting",
         "check_evidence", "tailor_resume", "review_resume", "revise_resume", "tailor_answer", "tailor_cover_letter", "fill_application")
# The kinds whose policy.token_ceiling entry may be absent (§7; issue 710): a kind added after the profiles were written
# that makes no model call, so no ceiling is ever read for it; an entry present is checked as any other.
CEILING_OPTIONAL = ("research_company", "check_open")   # the open check too (issue 1278)

# The worker's lanes (§2.1, Lanes; issue 244): the fetch lane claims only the kinds that fetch over HTTP and make no
# model call, the main lane every other kind, so a kind added later runs in the main lane unless it is named here.
FETCH_KINDS = ("poll_all", "discover_company", "ingest_url", "research_company",   # company research (issue 710)
               "check_open")                                                        # the open check (issue 1278)
# The triage lane (issue 376) claims only the triages and the evidence checks, and runs as several
# processes at once, its slots, each named triage-<n> (slot_name); the main lane no longer claims them.
TRIAGE_KINDS = ("triage_posting", "check_evidence")
# The page kinds (issue 2084) are the main lane's, and a triage slot but the first claims them too while no
# triage or check is claimable (takes_pages), so up to four pages are made at once on the server. None opens a browser.
PAGE_KINDS = ("tailor_resume", "revise_resume", "review_resume")
MAIN, FETCH, TRIAGE = "main", "fetch", "triage"
LANES = (MAIN, FETCH, TRIAGE)
# The kinds whose Claude calls a day job stores for a batch under policy.day_batch (§2.1, Batches, day and night; issue
# 2077): db.BATCHED_KINDS, which says why the form's answers are not among them.
DAY_BATCH_KINDS = db.BATCHED_KINDS
LANE: str | None = None                              # the lane this process's worker runs, set by worker.main (§2.1)

RETRY_DELAYS = (60, 300)                             # seconds: after the first failure, then any later (§2.1)
NO_RETRY = {"fill_application"}                      # parks instead of failing; max_attempts 1 (§2.1)
ENQUEUE_KEYS = {"kind", "payload", "priority"}       # an enqueue item; priority is optional (§2.1)

# The claim order (§2.1, Priority): console work at CONSOLE_PRIORITY and up, then poll_all and
# discover_company at BACKGROUND however enqueued, then a fresh posting's triage or check at minus
# its company's wave, then the backlog's at BACKLOG further down; no wave reads as NO_WAVE, after
# every wave. db.MAX_WAVE keeps the bands apart. Within a priority a check is claimed first.
CONSOLE_PRIORITY = 10                                # work you start from the console (§2.1)
BACKGROUND = 0                                       # poll_all and discover_company (§2.1)
FRESH_HOURS = 48                                     # a polled posting is fresh this long from first_seen (§2.1)
NO_WAVE = db.MAX_WAVE + 1                            # 1000: a company in no wave ranks after every wave
BACKLOG = 1000                                       # how far below the fresh band the backlog starts
PLACED_KINDS = ("triage_posting", "check_evidence")  # the jobs that take their posting's place (§2.1)
_PLACE = f"""(-IFNULL(c.wave, {NO_WAVE})
              - CASE WHEN p.source = 'poll'
                          AND p.first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-{FRESH_HOURS} hours')
                     THEN 0 ELSE {BACKLOG} END)"""


class NeedsInput(Exception):
    """Raised by an agent to park its job as needs_input (§2.1). `enqueue`, enqueue items as a result names them, are
    the job's successors all the same, enqueued as it parks: the first text of a form under the whole-text writer
    queues the form's other texts whether or not its own text parks (issue 1167)."""

    def __init__(self, reason: str, *, field: str | None = None, screenshot_path: str | None = None,
                 detail: dict | None = None, enqueue: list[dict] | None = None):
        super().__init__(reason)
        self.reason, self.field, self.screenshot_path, self.detail = reason, field, screenshot_path, detail
        self.enqueue = list(enqueue or [])

    def result(self) -> dict:
        result = {"reason": self.reason, "field": self.field, "screenshot_path": self.screenshot_path}
        if self.detail is not None:
            result["detail"] = self.detail
        return result


class Defer(Exception):
    """Raised by llm.py at the day's cost ceiling or on a connection error: the job
    goes back to queued until run_after, attempts unchanged, keeping {reason,
    run_after} as its result (§2.1 Budget, Connection errors). `held`, a budget held by its outstanding
    reserves: {night, reserve}, or {day, reserve} for the day's (issue 2077), whose budget it is and what the call would
    have reserved, kept in the result beside them, so the worker lifts the job the same night or day once that much is
    free again (llm.lift_held, llm.lift_held_day; issue 1014)."""

    def __init__(self, reason: str, *, run_after: str, held: dict | None = None):
        super().__init__(reason)
        self.reason, self.run_after, self.held = reason, run_after, held

    def result(self) -> dict:
        return {"reason": self.reason, "run_after": self.run_after, **(self.held or {})}


class AwaitBatch(BaseException):
    """Raised by llm.call for a call stored for the night's next batch, or the day's (§2.1, Batches, day and night): the job
    waits, `waiting`, never claimed, until the batch holding its request ends, then runs again from its start and
    replays the replies it has. A BaseException, as Cancelled is, so no agent's `except Exception` goes on without it."""

    def __init__(self, request_id: int):
        super().__init__(request_id)
        self.request_id = request_id

    def result(self) -> dict:
        return {"reason": BATCH, "request_id": self.request_id}


BATCH = "batch"                                      # the reason a waiting job keeps (§2.1, Batches, day and night)


class Cancelled(BaseException):
    """Raised at a stop point of a job you cancelled while it ran (§2.1, Cancelling). A BaseException, as
    KeyboardInterrupt is, so no agent's `except Exception` catches it and goes on: a tailor's kept page
    never lands on the way out. Only run_job catches it."""


CANCELLED = "cancelled"                              # the reason a cancelled job keeps (§2.1, Cancelling)
CANCELLED_SAID = "Cancelled by you."
CANCELLED_AT_ONCE = ("queued", "held", "waiting")    # pending, so dismissed at once (§2.1, Cancelling)
NOT_STOPPED = ("fill_application",)                  # a running fill may have submitted: never stopped part way
_RUNNING: tuple[sqlite3.Connection, int] | None = None   # the job run_job is running, for stop_point() (§2.1)
runs = 0                                             # run_job's runs in this process: llm.call keys a run's requests on it (§2.1)


def stop_point(conn: sqlite3.Connection | None = None, job_id: int | None = None) -> None:
    """Raise Cancelled when the job was asked to stop (§2.1, Cancelling): before and after each model call
    (llm.call), before each compile and each tailor pass, and in the transaction that lands a page. With no
    job given, the job run_job is running, and nothing when it runs none (a compile outside a job)."""
    if job_id is None:
        if _RUNNING is None:
            return
        conn, job_id = _RUNNING
    found = conn.execute("SELECT cancel_requested_at FROM job WHERE id = ?", (job_id,)).fetchone()
    if found is not None and found[0] is not None:
        raise Cancelled(job_id)


def spend(conn: sqlite3.Connection, job_id: int) -> dict:
    """What a job's model calls spent, every run of it: {calls, tokens, cost}, tokens as the job's ceiling counts them
    and cost in dollars, a timed-out call at its timeout_cost (§2.1 Budget, Cancelling)."""
    calls, tokens, dollars = conn.execute(
        """SELECT count(*), COALESCE(SUM(COALESCE(tokens_in, 0) + COALESCE(cache_read_tokens, 0)
                  + COALESCE(cache_write_tokens, 0) + COALESCE(tokens_out, 0)), 0),
                  COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0)
           FROM llm_call WHERE job_id = ?""", (job_id,)).fetchone()
    return {"calls": calls, "tokens": tokens, "cost": round(dollars, 6)}


PROGRESS = "progress"                                # the running job's result key its progress numbers ride in (§5, Progress)
IN_FLIGHT = "in_flight"                              # and the key of what its model call in flight may cost (llm.take_room, §2.1 Budget)
PASS_KEYS = ("pass", "passes")                       # a tailor's: the pass it is on and the passes it may take (issue 457)


def write_progress(conn: sqlite3.Connection, job_id: int | None, **numbers: int) -> None:
    """Write a running job's progress numbers into its result, under PROGRESS, as it goes (§5, Progress; issue 457):
    a tailor's pass and passes, a fill's filled and fields. Only while the job is running: the result its run ends with
    replaces them, and a claim starts every run at an empty result. Nothing for no job (a pass a bench runs). Read by
    no decision the pipeline makes; committed at once unless the caller holds a transaction open, which then keeps it."""
    if job_id is None:
        return
    with db.transaction(conn):
        conn.execute(f"""UPDATE job SET result = json_set(CASE WHEN json_valid(result) AND json_type(result) = 'object'
                                                          THEN result ELSE '{{}}' END, '$.{PROGRESS}', json(?))
                         WHERE id = ? AND state = 'running'""", (json.dumps(numbers), job_id))


def progress(job: dict) -> dict:
    """A job's progress numbers while it runs, {} otherwise or when it has none (§5, Progress)."""
    found = job.get("result") if job.get("state") == "running" else None
    found = found.get(PROGRESS) if isinstance(found, dict) else None
    return found if isinstance(found, dict) else {}


def with_pass(conn: sqlite3.Connection, items: list[dict]) -> list[dict]:
    """Each running job of `items` (a dict with its `id`) gains `pass` and `passes` while its tailor's progress names
    them: GET /api/jobs and Activity's running jobs (§5, issue 457). An item holding its row's state and result is read
    as it is; the rest in one query for the lot. The items, changed in place."""
    ids = [i["id"] for i in items if isinstance(i.get("id"), int) and not ("state" in i and "result" in i)]
    found = {}
    if ids:
        rows = conn.execute(f"SELECT id, state, result FROM job WHERE state = 'running' AND id IN ({', '.join('?' * len(ids))})",
                            ids).fetchall()
        found = {r["id"]: progress(db.decode("job", r)) for r in rows}
    for item in items:
        numbers = progress(item) if "state" in item and "result" in item else found.get(item.get("id")) or {}
        if all(type(numbers.get(k)) is int for k in PASS_KEYS):
            item.update({k: numbers[k] for k in PASS_KEYS})
    return items


def cancel(conn: sqlite3.Connection, job_id: int) -> str:
    """Cancel a job (§2.1, Cancelling): a queued or held one is dismissed at once, "Cancelled by you." with what it
    spent; a running one is marked to stop at its next stop point, and its state is still running. Returns the
    job's state after. Any other state raises ValueError saying why, and so does a running form fill."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        if job["state"] in CANCELLED_AT_ONCE:
            _end_cancelled(conn, job_id, was=job["state"])
            return "dismissed"
        if job["state"] == "running":
            if job["kind"] in NOT_STOPPED:
                raise ValueError("This job is filling a form, which can't stop part way: it may already have "
                                 "submitted. Let it finish.")
            if job["cancel_requested_at"] is None:
                db.update(conn, "job", job_id, {"cancel_requested_at": _now(conn)})
            return "running"
        if job["state"] == "needs_input":
            raise ValueError("This job is parked in Needs you, not running: Dismiss ends it.")
        raise ValueError(f"This job has already finished ({job['state'].replace('_', ' ')}): there is nothing to cancel.")


def _end_cancelled(conn: sqlite3.Connection, job_id: int, *, was: str, kept: dict | None = None,
                   error: str | None = None, reason: str = CANCELLED, said: str = CANCELLED_SAID) -> None:
    """The job dismissed as you cancelled it, inside the caller's transaction: finished now, its result the
    reason, "Cancelled by you.", the state it was in and what it spent; `kept`, a handler's own result that
    came back after the cancel, beside it (§2.1, Cancelling). `reason` and `said`, another reason's: the worker's
    dismissal of a night job the night run didn't take (dismiss_untaken, issue 945)."""
    waited = db.pick_waited(conn, job_id)            # read before the result is replaced (§2.5, issue 376)
    result = {"reason": reason, "said": said, "was": was, "spent": spend(conn, job_id)}
    if kept is not None:
        result["kept"] = {k: v for k, v in kept.items() if k != "enqueue"}
    fields = {"state": "dismissed", "result": result, "finished_at": _now(conn), "run_after": None,
              "connection_deferred_at": None}
    if error is not None:
        fields["error"] = error
    db.update(conn, "job", job_id, fields)
    db.end_requests(conn, job_id)                    # a request not yet sent never is (§2.1, Batches, day and night)
    if not waited and (pick := _picked_at_end(conn, job_id)):   # a cancelled triage or check still lets its company pick (issue 235)
        db.update(conn, "job", job_id, {"result": {**result, **pick}})
    job = db.get(conn, "job", job_id)
    if job["kind"] == "tailor_resume" and isinstance(job["payload"], dict):
        unselect(conn, job["payload"].get("posting_id"), job["payload"].get(db.PICKED_FROM))


def unselect(conn: sqlite3.Connection, posting_id, picked: dict | None = None) -> None:
    """A cancelled tailor leaves no trace in the Queue (fix round 1 of #23): a posting it left `queued`, with no other
    tailor pending, goes back to what it was before Tailor or the chain picked it, inside the caller's transaction.
    `picked`, the job's payload.picked_from (fix round 4), is exact: the state the pick found, and the archive mark the
    pick cleared, put back. A job queued before that record keeps fix round 3's rule: `tailored` while it has an unsent
    page (a re-tailor), else the state triage gives its verdict (triage.STATE: `triaged` for apply and consider,
    `rejected` for skip, and `rejected` for blocked), else `discovered` (one you added and sent straight to the
    tailor), its archive mark left cleared (§2.1, Cancelling; fix round 3)."""
    if type(posting_id) is not int:
        return
    found = conn.execute("SELECT state, triage_verdict FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if found is None or found["state"] != "queued" or db.pending_tailor(conn, posting_id):
        return
    if isinstance(picked, dict) and isinstance(picked.get("state"), str):
        fields = {"state": picked["state"]}
        if picked.get("archived_at"):                # the pick brought it out of the archive: it goes back in
            fields["archived_at"] = picked["archived_at"]
        db.update(conn, "posting", posting_id, fields)
        return
    from jobagent.agents import triage                # on use: triage imports this module
    page = db.unsent_application(conn, posting_id)
    verdict = found["triage_verdict"]
    back = ("tailored" if page and page["resume_path"] else "discovered" if verdict is None
            else triage.STATE.get(verdict, "rejected"))   # blocked, the one verdict not in STATE, is rejected (§2.4)
    db.update(conn, "posting", posting_id, {"state": back})


def _cancelled(conn: sqlite3.Connection, job_id: int, *, error: str | None = None) -> bool:
    """A job that ran to an end other than done while asked to stop is dismissed as cancelled, in its own
    transaction; whether it was (§2.1, Cancelling)."""
    with db.transaction(conn):
        if db.get(conn, "job", job_id)["cancel_requested_at"] is None:
            return False
        _end_cancelled(conn, job_id, was="running", error=error)
        return True


def handler(kind: str) -> Callable[..., dict]:
    """The function HANDLERS names for a kind, its module imported on first use (§2.1)."""
    module, _, name = HANDLERS[kind].partition(":")
    return getattr(importlib.import_module(module), name)


OVERNIGHT_FIRST = "triage_posting"                  # the one kind a Tonight add starts overnight (§2.1, Overnight)
OVERNIGHT_REVIEW = ("review_resume", "revise_resume")   # a structural Revise's page, landed, reviewed overnight (issue #96)


def enqueue(conn: sqlite3.Connection, kind: str, payload: dict | None = None, *,
            priority: int = 0, parent_job_id: int | None = None, overnight: bool = False,
            run_after: str | None = None) -> int:
    """Insert a queued job and return its id. fill_application gets max_attempts 1 (§2.1). A successor of a job the user asked
    for at once is at once too (`at_once`, §2.1, Batches, day and night; issue 2077), whoever enqueues it, and never
    overnight, whatever its caller read of the parent before the user asked.
    Only a triage_posting may start overnight; any other kind only as the successor of an
    overnight job, so nothing but the work you added spends the night's budget (§2.1, Overnight), and a review_resume
    as the successor of the revise_resume whose structurally revised page you landed (issue #96)."""
    parent = conn.execute("SELECT * FROM job WHERE id = ?", (parent_job_id,)).fetchone() if parent_job_id is not None else None
    at_once = parent is not None and "at_once" in parent.keys() and bool(parent["at_once"])   # an older schema has none
    if at_once:
        overnight, run_after = False, None
    if overnight and kind != OVERNIGHT_FIRST and not (parent is not None and (
            parent["overnight"] or (kind, parent["kind"]) == OVERNIGHT_REVIEW)):
        raise ValueError(f"a {kind} job can be overnight only as the successor of an overnight job (§2.1, Overnight)")
    row = {"kind": kind, "payload": {} if payload is None else payload,
           "priority": priority, "parent_job_id": parent_job_id}
    if overnight:                                    # only when set: an older schema has neither column
        row["overnight"] = 1
    if at_once:                                      # only when set, as overnight
        row["at_once"] = 1
    if run_after is not None:
        row["run_after"] = run_after
    if kind in NO_RETRY:
        row["max_attempts"] = 1
    return db.insert(conn, "job", row)


# ------------------------------------------------------------- the night (§2.1, Overnight)

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"                   # §1's timestamps

def clock() -> dt.datetime:
    """Now, in UTC: the night's functions read it, and a test sets it (§2.1, Overnight)."""
    return dt.datetime.now(dt.timezone.utc)


def _utc(at: dt.datetime | None) -> dt.datetime:
    return (at or clock()).astimezone(dt.timezone.utc)


def _local_time(at: int | str) -> dt.time:
    """A night's local time: an hour, as policy.overnight_start was, or the switch's "HH:MM" (#67, §2.1, Overnight)."""
    if isinstance(at, int):
        return dt.time(at)
    hours, minutes = at.split(":")
    return dt.time(int(hours), int(minutes))


def night_start(day: dt.date, at: int | str) -> dt.datetime:
    """The night that starts on `day` at `at`, local on the machine's own zone, in UTC (§2.1, Overnight):
    a time that happens twice is its first, and one that doesn't happen reads with the offset before
    the change, as Python reads a naive local time with fold 0."""
    return dt.datetime.combine(day, _local_time(at)).astimezone(dt.timezone.utc)


def current_night(at: int | str, now: dt.datetime | None = None) -> str:
    """The latest night start at or before now, as §1's timestamp: the night a call is charged to."""
    now = _utc(now)
    day = now.astimezone().date()
    start = night_start(day, at)
    if start > now:
        start = night_start(day - dt.timedelta(days=1), at)
    return start.strftime(TIME_FORMAT)


def next_night(at: int | str, now: dt.datetime | None = None) -> str:
    """The first night start after now, as §1's timestamp: when a Tonight job may first be claimed."""
    now = _utc(now)
    day = now.astimezone().date()
    start = night_start(day, at)
    if start <= now:
        start = night_start(day + dt.timedelta(days=1), at)
    return start.strftime(TIME_FORMAT)


def _parsed(stamp: str) -> dt.datetime:
    return dt.datetime.strptime(stamp, TIME_FORMAT).replace(tzinfo=dt.timezone.utc)


def night_end(start: str, starts: str, ends: str) -> str:
    """When the window that began at `start` (§1's timestamp) closes: `ends`, local, on the start's own day when it
    comes later that day, else on the next, so 10 PM to 9 AM crosses midnight (#67, §2.1, Overnight)."""
    begun = _parsed(start).astimezone()
    day = begun.date() if _local_time(ends) > _local_time(starts) else begun.date() + dt.timedelta(days=1)
    return night_start(day, ends).strftime(TIME_FORMAT)


def night_day(starts: str, ends: str, now: dt.datetime | None = None) -> str:
    """When the night's day that holds now began (§2.4, Spend per company; issue 1028): the latest end of the Nightly
    window at or before now, so the evening's poll and the night after it are one day, and a window that closes at 9 AM
    starts the next day at 9 AM. As §1's timestamp."""
    now = _utc(now)
    start = current_night(starts, now)
    end = night_end(start, starts, ends)
    if _parsed(end) <= now:
        return end
    return night_end(current_night(starts, _parsed(start) - dt.timedelta(seconds=1)), starts, ends)


def in_window(starts: str, ends: str, now: dt.datetime | None = None) -> bool:
    """Is now inside a night's window, from its start up to, not at, its end (#67, §2.1, Overnight)?"""
    now = _utc(now)
    return now < _parsed(night_end(current_night(starts, now), starts, ends))


# A night job the night run didn't take (issue 945, §2.1, Overnight): a page job queued for the night, never claimed,
# is dismissed by the main worker a full day after the night run was switched off, or 48 hours after it was queued
# while the night run is on, and its posting goes back to what it was before the night picked it (unselect).
UNTAKEN = "night_untaken"                            # the reason it keeps
UNTAKEN_SAID = "The night run didn't take it."
UNTAKEN_KINDS = db.PAGE_JOB_KINDS                    # the page's jobs: never a triage or check, whose end picks (§2.5)
UNTAKEN_OFF_HOURS = 24                               # after the switch went off
UNTAKEN_ON_HOURS = 48                                # after it was queued, the switch on


def untaken_cutoff(conn: sqlite3.Connection, night: dict, now: dt.datetime | None = None) -> str | None:
    """The latest created_at a night job may have and still be dismissed now as untaken (issue 945): with the night run
    on (`night`, llm.tonight's reading: on, and a budget set), UNTAKEN_ON_HOURS ago; with it off, UNTAKEN_OFF_HOURS
    ago, and only once it has been off that long, from the switch's last save (nightly.updated_at; never saved, it was
    never on); else None, nothing yet."""
    now = _utc(now)
    if night["on"] and night["budget"] is not None:
        return (now - dt.timedelta(hours=UNTAKEN_ON_HOURS)).strftime(TIME_FORMAT)
    day = now - dt.timedelta(hours=UNTAKEN_OFF_HOURS)
    row = db.nightly_row(conn)
    off_since = row["updated_at"] if row else None
    if off_since is not None and _parsed(off_since) > day:
        return None
    return day.strftime(TIME_FORMAT)


def dismiss_untaken(conn: sqlite3.Connection, night: dict, now: dt.datetime | None = None) -> list[int]:
    """Each night job the night run didn't take (issue 945, §2.1, Overnight): a job of UNTAKEN_KINDS, queued for the
    night (overnight, state queued) and created at or before untaken_cutoff, dismissed with the reason UNTAKEN, "The
    night run didn't take it.", and, for a tailor, its posting put back as Cancel puts it back (unselect), each in its
    own transaction. `night` is llm.tonight's reading. The ids it dismissed."""
    cutoff = untaken_cutoff(conn, night, now)
    if cutoff is None:
        return []
    ids = [r[0] for r in conn.execute(
        f"""SELECT id FROM job WHERE state = 'queued' AND overnight = 1 AND created_at <= ?
              AND kind IN ({', '.join('?' * len(UNTAKEN_KINDS))}) ORDER BY id""", (cutoff, *UNTAKEN_KINDS))]
    done = []
    for job_id in ids:
        with db.transaction(conn):
            job = db.get(conn, "job", job_id)
            if job["state"] != "queued" or not job["overnight"]:   # claimed or lifted since the read
                continue
            _end_cancelled(conn, job_id, was="queued", reason=UNTAKEN, said=UNTAKEN_SAID)
        done.append(job_id)
    return done


NIGHT_POLLER_BATCH = 20                              # the poller's postings one night's batch takes (issue 290, §2.1)
NIGHT_STAGE_ONE = ("triage_posting", "check_evidence")   # the night's first stage, which a batch waits on (issue 290)
_LIVE = ("queued", "running", "waiting")             # a job a batch waits on (issue 290)


def queue_night(conn: sqlite3.Connection, night: str) -> list[int]:
    """The night's run (#67, #129, §2.1, Overnight) for the night starting at `night` while the switch is on: a chain
    triage_posting, overnight, at CONSOLE_PRIORITY, for every posting Triage all would queue with no filters that no
    triage has tried since that start and whose company is not full (db.night_ready, issue 983), an override kept, in the triage order (db.night_ready, §2.4). The worker asks on every loop
    inside the open window, so a posting that becomes ready after the run was first queued, an add at bedtime, joins it
    that night, once: its own job is the record. The night is kept in nightly.queued_night. With policy.night_poller
    on and none of yours left (night_poller_batch), the poller's next batch, at priority 0 (issue 290). The ids it queued;
    none when the switch is off or nothing is left to take. A loop with nothing to take writes nothing. Yours are read
    once on the fast path and once in the transaction, never again by night_poller_batch (issue 317)."""
    row = db.nightly_row(conn)
    if row is None or not row["enabled"] or (row["queued_night"] == night and not db.night_ready(conn, night)
                                             and not night_poller_batch(conn, night, yours_empty=True)):
        return []                                    # the usual loop: no write lock taken
    with db.transaction(conn):
        row = db.nightly_row(conn)
        if row is None or not row["enabled"]:
            return []
        ready = db.night_ready(conn, night)
        priority = CONSOLE_PRIORITY
        if not ready:
            ready, priority = night_poller_batch(conn, night, yours_empty=True), 0
        overridden = db.overridden_ids(conn) if ready else set()
        ids = [enqueue(conn, OVERNIGHT_FIRST, {"posting_id": p, "chain": True,
                                                **({"skip_gate_1": True} if p in overridden else {})},
                       priority=priority, overnight=True)
               for p in ready]
        if row["queued_night"] != night:
            conn.execute("UPDATE nightly SET queued_night = ? WHERE id = ?", (night, row["id"]))
    return ids


def night_poller_batch(conn: sqlite3.Connection, night: str, *, yours_empty: bool = False) -> list[int]:
    """The poller's postings the night that began at `night` takes next (issue 290, §2.1, Overnight): with
    policy.night_poller on, while none of yours is ready (db.night_ready), no overnight job at CONSOLE_PRIORITY or
    above is queued, running or waiting, and no overnight triage or check is (an earlier batch's first stage), the
    first NIGHT_POLLER_BATCH of db.night_poller_ready; else none. So triage runs at most one batch ahead of the pages.
    `yours_empty`: the caller has just read db.night_ready and found it empty, so it isn't read again (issue 317); and
    the ordered read runs only once db.night_poller_any says one of the poller's is ready. Read-only."""
    from jobagent import llm                         # llm imports this module, so the knob is read here (§7)
    if not llm.night_poller() or (not yours_empty and db.night_ready(conn, night)):
        return []
    busy = conn.execute(
        f"""SELECT 1 FROM job WHERE overnight = 1 AND state IN ({', '.join('?' * len(_LIVE))})
              AND (priority >= ? OR kind IN ({', '.join('?' * len(NIGHT_STAGE_ONE))})) LIMIT 1""",
        (*_LIVE, CONSOLE_PRIORITY, *NIGHT_STAGE_ONE)).fetchone()
    if busy or not db.night_poller_any(conn, night):
        return []
    return db.night_poller_ready(conn, night)[:NIGHT_POLLER_BATCH]


def enqueue_poll(conn: sqlite3.Connection, *, priority: int = 0) -> tuple[int, bool]:
    """A poll_all already queued or running, its priority raised to at least
    `priority`, else a new one; (its id, whether it is new). POST /api/poll and
    cli poll both call it, so a second click or a late night never doubles a
    poll (§2.1, §5)."""
    with db.transaction(conn):
        pending = conn.execute("SELECT id FROM job WHERE kind = 'poll_all' AND state IN ('queued', 'running')"
                               f" AND {db.TOP_POLL} ORDER BY id DESC LIMIT 1").fetchone()   # a YC batch is no poll (issue 180)
        if pending:
            conn.execute("UPDATE job SET priority = max(priority, ?) WHERE id = ?", (priority, pending["id"]))
            return pending["id"], False
        return enqueue(conn, "poll_all", priority=priority), True


def enqueue_check_open(conn: sqlite3.Connection, *, priority: int = 0) -> tuple[int, bool]:
    """A check_open already queued or running, its priority raised to at least `priority`, else a new one; (its id,
    whether it is new). The night's timer and cli check-open both call it, so a night never runs two (§2.3, issue
    1278): a run still handing its rest on counts as running."""
    with db.transaction(conn):
        pending = conn.execute("SELECT id FROM job WHERE kind = 'check_open' AND state IN ('queued', 'running')"
                               " ORDER BY id DESC LIMIT 1").fetchone()
        if pending:
            conn.execute("UPDATE job SET priority = max(priority, ?) WHERE id = ?", (priority, pending["id"]))
            return pending["id"], False
        return enqueue(conn, "check_open", priority=priority), True


def places(conn: sqlite3.Connection, posting_ids: list[int]) -> dict[int, int]:
    """Each posting's place in the claim order, in one query (§2.1, Priority):
    fresh (written by poll_all, first_seen under FRESH_HOURS old) at minus its
    company's wave, else the backlog, BACKLOG further down."""
    if not posting_ids:
        return {}
    found = {r["id"]: r["place"] for r in conn.execute(
        f"""SELECT p.id, {_PLACE} AS place FROM posting p LEFT JOIN company c ON c.id = p.company_id
            WHERE p.id IN (SELECT value FROM json_each(?))""", (db.to_json(list(posting_ids)),))}
    return {pid: found.get(pid, -NO_WAVE - BACKLOG) for pid in posting_ids}


def placed(conn: sqlite3.Connection, kind: str, payloads: list[dict]) -> list[dict]:
    """Enqueue items of `kind`, one per payload, each at its posting's place (§2.1)."""
    at = places(conn, [p["posting_id"] for p in payloads])
    return [{"kind": kind, "payload": p, "priority": at[p["posting_id"]]} for p in payloads]


def replace(conn: sqlite3.Connection) -> int:
    """Move every queued triage_posting and check_evidence job under
    CONSOLE_PRIORITY to its posting's place now, in one transaction, so an
    edited wave and a fresh posting that aged follow; a job at CONSOLE_PRIORITY
    or above is never lowered (§2.1, §2.3). Returns how many it placed."""
    with db.transaction(conn):
        cur = conn.execute(
            f"""UPDATE job SET priority = IFNULL((
                    SELECT {_PLACE} FROM posting p LEFT JOIN company c ON c.id = p.company_id
                    WHERE p.id = json_extract(job.payload, '$.posting_id')), {-NO_WAVE - BACKLOG})
                WHERE state = 'queued' AND kind IN ({', '.join('?' * len(PLACED_KINDS))}) AND priority < ?""",
            (*PLACED_KINDS, CONSOLE_PRIORITY))
        return cur.rowcount


CONNECTION_ERRORS = ("anthropic.APIConnectionError", "anthropic.APITimeoutError")   # a traceback's last line (§2.1)
CONNECTION_ERROR = "connection_error"                # the reason a connection deferral keeps (§2.1)


def hold_backlog(conn: sqlite3.Connection) -> int:
    """Every queued triage_posting the poller made to held, where the claim never looks:
    its parent chain reaches a poll_all, nothing on the chain was started from the
    console (priority 10 or more), and neither was it lifted (§2.1, The backlog). How many."""
    with db.transaction(conn):
        ids = [r[0] for r in conn.execute(
            f"""WITH RECURSIVE up(start, parent, kind, priority) AS (
                    SELECT id, parent_job_id, kind, priority FROM job
                    WHERE kind = 'triage_posting' AND state = 'queued' AND priority < {CONSOLE_PRIORITY}
                    UNION ALL
                    SELECT up.start, j.parent_job_id, j.kind, j.priority FROM up JOIN job j ON j.id = up.parent)
                SELECT start FROM up GROUP BY start
                HAVING SUM(kind = 'poll_all') > 0 AND MAX(priority) < {CONSOLE_PRIORITY}""")]
        for job_id in ids:
            db.update(conn, "job", job_id, {"state": "held", "run_after": None, "result": {}, "connection_deferred_at": None})
    return len(ids)


def hold_failed(conn: sqlite3.Connection) -> tuple[int, int]:
    """The failed triage_posting jobs whose last error was a connection error to held,
    attempts back to 0, since the outage spent them and not the job, and error kept.
    Only when db.triage_payloads would give the posting a successor today, and the
    posting's newest triage job is this one: anything else would triage what state says
    to leave alone. (held, left failed) (§2.1, The backlog)."""
    moved = left = 0
    with db.transaction(conn):
        for job in conn.execute("""SELECT id, error, json_extract(payload, '$.posting_id') AS posting_id FROM job
                                   WHERE kind = 'triage_posting' AND state = 'failed' ORDER BY id DESC""").fetchall():
            lines = (job["error"] or "").strip().splitlines()
            if not lines or not lines[-1].startswith(CONNECTION_ERRORS):
                continue
            if db.latest_job(conn, "triage_posting", job["posting_id"])["id"] != job["id"] \
                    or not db.triage_payloads(conn, posting_id=job["posting_id"]):
                left += 1
                continue
            db.update(conn, "job", job["id"], {"state": "held", "attempts": 0, "finished_at": None, "run_after": None, "result": {}})
            moved += 1
    return moved, left


def release_backlog(conn: sqlite3.Connection, *, night: str | None = None) -> int:
    """Every held job back to queued, claimable at once, then to its posting's place now (§2.1, The backlog);
    a held overnight job stays overnight, due at `night`, the next night's start, never at once, and with
    no night, as when no nightly budget is set, it stays held (§2.1, Overnight). How many it released."""
    with db.transaction(conn):                       # one transaction: no claim can see a job at its old place
        count = conn.execute("UPDATE job SET state = 'queued', run_after = CASE WHEN overnight = 1 THEN ? END"
                             " WHERE state = 'held' AND (overnight = 0 OR ? IS NOT NULL)", (night, night)).rowcount
        replace(conn)                                # joins this transaction
    return count


def lane_of(kind: str) -> str:
    """The lane that claims a kind (§2.1, Lanes): FETCH for FETCH_KINDS, TRIAGE for TRIAGE_KINDS, MAIN for every other."""
    return FETCH if kind in FETCH_KINDS else TRIAGE if kind in TRIAGE_KINDS else MAIN


def slot_name(slot: int) -> str:
    """A triage slot's worker name, triage-<n> from 1: its files, its unit and job.claimed_by (§2.1, Lanes)."""
    if type(slot) is not int or slot < 1:
        raise ValueError(f"no triage slot {slot!r}: slots count from 1 (§2.1, Lanes)")
    return f"{TRIAGE}-{slot}"


def worker_lane(name: str) -> str:
    """The lane of a worker's name (§2.1, Lanes): main and fetch are their lanes' one worker; triage-<n> is a slot of
    the triage lane. Anything else, the triage lane's bare name included, is refused."""
    if name in (MAIN, FETCH):
        return name
    prefix, _, n = str(name).partition("-")
    if prefix == TRIAGE and n.isdigit() and not n.startswith("0"):
        return TRIAGE
    raise ValueError(f"no worker {name!r}: the workers are main, fetch and triage-<n> (§2.1, Lanes)")


def lane_kinds(lane: str | None, kinds=None) -> list[str]:
    """Of `kinds` (HANDLERS by default), those `lane` claims; every one for lane None (§2.1, Lanes)."""
    if lane is not None and lane not in LANES:
        raise ValueError(f"no lane {lane!r}: the lanes are {', '.join(LANES)} (§2.1, Lanes)")
    return [k for k in (HANDLERS if kinds is None else kinds) if lane is None or lane_of(k) == lane]


def lane_where(lane: str | None) -> tuple[str, list[str]]:
    """A job's lane as SQL over `kind`, with its parameters: any kind for lane None (§2.1, Lanes). The main lane is
    every kind but FETCH_KINDS, named or not, so a kind with no handler yet is still the main lane's."""
    lane_kinds(lane, ())                             # an unknown lane is refused here too
    if lane is None:
        return "1", []
    if lane == MAIN:
        others = FETCH_KINDS + TRIAGE_KINDS
        return f"kind NOT IN ({', '.join('?' * len(others))})", list(others)
    kinds = FETCH_KINDS if lane == FETCH else TRIAGE_KINDS
    return f"kind IN ({', '.join('?' * len(kinds))})", list(kinds)


def takes_pages(name: str | None) -> bool:
    """Does this worker, a triage slot, claim PAGE_KINDS when no triage or check is claimable (§2.1, Lanes; issue 2084)?
    Every slot but the first, which only ever triages, so a triage you press never waits for a page."""
    return name is not None and worker_lane(name) == TRIAGE and name != slot_name(1)


_BY_SLOT = f"IFNULL(claimed_by, '') LIKE '{TRIAGE}-%'"   # claimed by a triage slot, as SQL
_IS_PAGE = f"kind IN ({', '.join(repr(k) for k in PAGE_KINDS)})"


def worker_where(name: str) -> tuple[str, list[str]]:
    """One worker's jobs as SQL, with its parameters (§5, Activity): a lane's kinds for main and fetch, less the pages a
    triage slot claimed for main, and for a triage slot the triages, checks and pages it claimed itself
    (job.claimed_by)."""
    lane = worker_lane(name)
    where, params = lane_where(lane)
    if lane == TRIAGE:
        return f"({where} OR {_IS_PAGE}) AND claimed_by = ?", [*params, name]
    if lane == MAIN:
        return f"{where} AND NOT ({_IS_PAGE} AND {_BY_SLOT})", params
    return where, params


def is_workers(name: str, kind: str, claimed_by: str | None) -> bool:
    """Is a job of `kind` that `claimed_by` claimed one of this worker's: worker_where, in Python (§5, Tonight)."""
    lane = worker_lane(name)
    if lane == TRIAGE:
        return claimed_by == name
    return lane_of(kind) == lane and not (kind in PAGE_KINDS and (claimed_by or "").startswith(f"{TRIAGE}-"))


class FetchLaneCall(RuntimeError):
    """A model call made inside the fetch lane, which makes none (§2.1, Lanes): its job fails like any other error."""


def refuse_in_fetch_lane(conn: sqlite3.Connection, job_id: int | None) -> None:
    """llm.call's and llm.decide's lane check (§2.1, Lanes): inside a fetch-lane worker, refuse, naming the job's kind."""
    if LANE != FETCH:
        return
    kind = None
    if job_id is not None:
        row = conn.execute("SELECT kind FROM job WHERE id = ?", (job_id,)).fetchone()
        kind = row["kind"] if row is not None else None
    raise FetchLaneCall(f"a model call inside the fetch lane, from a {kind or 'job-less'} call: the fetch lane makes "
                        f"no model call (§2.1, Lanes)")


# One posting's page jobs run one at a time, whichever workers claim them (issue 2084, §2.1, The claim): a job of
# db.PAGE_JOB_KINDS whose posting has one running is not claimable. The form's answers and a fill count beside the tailor,
# the revision and the review, since each reads the page's files, which a landing replaces.
_PAGE_JOB = f"kind IN ({', '.join(repr(k) for k in db.PAGE_JOB_KINDS)})"
_POSTING_FREE = f"""(NOT {_PAGE_JOB} OR IFNULL(json_extract(payload, '$.posting_id'), -1) NOT IN (
                    SELECT json_extract(b.payload, '$.posting_id') FROM job b WHERE b.state = 'running' AND b.{_PAGE_JOB}
                      AND json_extract(b.payload, '$.posting_id') IS NOT NULL))"""


def _claimable(overnight: bool = True, lane: str | None = None, by: str | None = None) -> tuple[str, list[str]]:
    """The claim's condition: queued, a kind with a handler, in `lane` when one is named, run_after come, and an
    overnight job only while the night has a budget (§2.1, Overnight), except one of FETCH_KINDS, which spends no
    budget and is claimable at any hour as a day job of its kind is, its overnight flag kept as a record (issue 1130).
    claim and claimable share it, so Activity can't disagree with the claim (§5). `by`, the claiming worker's name: a
    slot that takes pages claims PAGE_KINDS too. A page job whose posting has one running waits (_POSTING_FREE)."""
    kinds = lane_kinds(lane) + ([k for k in PAGE_KINDS if k in HANDLERS] if lane == TRIAGE and takes_pages(by) else [])
    if not kinds:                                    # no kind with a handler in this lane: nothing matches
        return "0", []
    night = "" if overnight else f" AND (overnight = 0 OR kind IN ({', '.join('?' * len(FETCH_KINDS))}))"
    return (f"""state = 'queued' AND kind IN ({', '.join('?' * len(kinds))})
                AND (run_after IS NULL OR run_after <= {db.NOW}){night} AND {_POSTING_FREE}""",
            [*kinds, *(() if overnight else FETCH_KINDS)])


# The claim's order (§2.1): priority, then, among overnight jobs, the night's stages (#67): its triages and checks
# first, a page's review before any other tailor, so each review follows its own tailor, and the tailors highest fit
# first by the fit (db.fit_sql, so a reply from before step 5d is no fit), a posting with no fit last, so a budget that
# runs out leaves the weakest untailored; then a check before any other kind, oldest first.
CLAIM_ORDER = f"""priority DESC,
    CASE WHEN overnight = 1 AND kind = 'review_resume' THEN 1 WHEN overnight = 1 AND kind = 'tailor_resume' THEN 2
         ELSE 0 END,
    kind = 'check_evidence' DESC,
    CASE WHEN overnight = 1 AND kind = 'tailor_resume' THEN
         (SELECT {db.fit_sql('posting')} FROM posting WHERE posting.id = json_extract(job.payload, '$.posting_id')) END DESC,
    created_at, id"""


def claim(conn: sqlite3.Connection, *, overnight: bool = True, lane: str | None = None,
          by: str | None = None) -> dict | None:
    """Take the first queued job with a handler whose run_after has come, in CLAIM_ORDER (priority DESC, the
    night's stages, check_evidence first, created_at, id), and set it running, clearing run_after and
    the result a deferred job kept while it waited (§2.1). With overnight False, as while
    policy.nightly_budget is absent, no overnight job is taken (§2.1, Overnight). With a lane, only that lane's kinds
    (§2.1, Lanes); the one BEGIN IMMEDIATE transaction keeps two workers, of two lanes or two triage slots, from taking
    one job. `by`, the claiming worker's name (main, fetch, triage-<n>), goes into job.claimed_by, so a slot's start
    recovers only its own (recover); a slot that takes pages (takes_pages) takes one only when no triage or check is
    claimable. None when there is none."""
    if not HANDLERS:
        return None
    where, kinds = _claimable(overnight, lane, by)
    order = f"{_IS_PAGE}, {CLAIM_ORDER}" if lane == TRIAGE else CLAIM_ORDER   # a slot's triages and checks first, always
    with db.transaction(conn):
        found = conn.execute(f"""SELECT id FROM job WHERE {where} ORDER BY {order} LIMIT 1""", kinds).fetchone()
        if found is None:
            return None
        db.update(conn, "job", found["id"], {"state": "running", "started_at": _now(conn), "run_after": None,
                                               "result": {}, "claimed_by": by})
        return db.get(conn, "job", found["id"])


def claim_job(conn: sqlite3.Connection, job_id: int) -> dict:
    """Set this one job running as the claim would, whatever else is queued: the benchmark's
    way to run the job it enqueued and no other (§2.1, §2.6)."""
    with db.transaction(conn):
        db.update(conn, "job", job_id, {"state": "running", "started_at": _now(conn), "run_after": None, "result": {},
                                        "claimed_by": None})
        return db.get(conn, "job", job_id)


TRIAGE_NOW = "triage_now"                             # a link added under policy.add_triage now: triaged once fetched (issue 178)
NIGHT = "night"                                       # a Tonight link's ingest_url payload: the start its triage waits for (§2.1)
HOLD = "hold"                                         # an auto link added while nothing runs tonight: ingest_url enqueues nothing (issue 214)
TONIGHT_ASKED = "tonight_asked"                       # a Tonight link: the user's asking, its posting triaged tonight whoever added it (issue 1017)
ARCHIVED = "archived"                                 # the reason a job for an archived posting was dismissed (§2.1)
COPY = "copy"                                         # the reason a job for a copy was dismissed (issue 194, §2.1)
BY_HAND = "by_hand"                                   # the reason a by-hand company's fill was dismissed; its form is drafted like any company's (issues 362, 549)


def _named_posting(conn: sqlite3.Connection, job: dict):
    posting_id = job["payload"].get("posting_id") if isinstance(job["payload"], dict) else None
    if type(posting_id) is not int:
        return None
    return conn.execute("SELECT archived_at, copy_of FROM posting WHERE id = ?", (posting_id,)).fetchone()


def archived_posting(conn: sqlite3.Connection, job: dict) -> bool:
    """Does the job's payload.posting_id name an archived posting (§2.1)?"""
    found = _named_posting(conn, job)
    return bool(found and found["archived_at"])


def copy_posting(conn: sqlite3.Connection, job: dict) -> bool:
    """Does the job's payload.posting_id name a copy, which nothing runs for (issue 194, §2.1)?"""
    found = _named_posting(conn, job)
    return bool(found and found["copy_of"] is not None)


def by_hand_job(conn: sqlite3.Connection, job: dict) -> bool:
    """Is the job a fill (db.BY_HAND_KINDS) whose payload.posting_id names a posting of a company on
    policy.by_hand_companies (issue 362, §2.1, The chain; its form's drafts run since issue 549)? Any other kind is never
    read against the list."""
    if job["kind"] not in db.BY_HAND_KINDS or not isinstance(job["payload"], dict):
        return False
    return db.by_hand_posting(conn, job["payload"].get("posting_id"))


def run_job(conn: sqlite3.Connection, job: dict) -> None:
    """Run a claimed job's handler and record what happened: done with its
    successors, parked, deferred, retried or failed (§2.1). A handler that won't import
    fails its job like any other error. A job naming an archived posting is dismissed, its
    handler never run: nothing runs for an archived posting (§2.1), nothing for a copy, reason COPY (issue 194), and no
    fill for a by-hand company's posting, reason BY_HAND (by_hand_job, issues 362 and 549). A
    job you cancelled while it ran ends dismissed, whichever way it ended, with no successor (§2.1, Cancelling)."""
    if (reason := ARCHIVED if archived_posting(conn, job) else COPY if copy_posting(conn, job)
            else BY_HAND if by_hand_job(conn, job) else None):
        with db.transaction(conn):
            db.update(conn, "job", job["id"], {"state": "dismissed", "result": {"reason": reason},
                                               "finished_at": _now(conn)})
            if pick := _picked_at_end(conn, job["id"]):   # a dismissed triage or check lets its company pick (issue 1127)
                db.update(conn, "job", job["id"], {"result": {"reason": reason, **pick}})
        return
    global _RUNNING, runs
    _RUNNING, runs = (conn, job["id"]), runs + 1
    try:
        result = handler(job["kind"])(job["payload"], conn=conn, job_id=job["id"])
    except Cancelled:                                # it saw your cancel at a stop point (§2.1, Cancelling)
        _rollback_open(conn)
        with db.transaction(conn):
            _end_cancelled(conn, job["id"], was="running")
        return
    except NeedsInput as parked:
        _rollback_open(conn)
        if not _cancelled(conn, job["id"]):
            broken = _broken_contract(conn, {"enqueue": parked.enqueue}) if parked.enqueue else None
            if broken:
                _record_failure(conn, job["id"], f"broken contract: {broken}", reason="failed", retry=False)
            else:
                with db.transaction(conn):           # NeedsInput's enqueue: successors as a done job's (issue 1167),
                    # and the park with them, so a crash never leaves them queued by a job still running (issue 2179)
                    for item in parked.enqueue:
                        enqueue(conn, item["kind"], item["payload"], priority=item.get("priority", job["priority"]),
                                parent_job_id=job["id"], overnight=bool(job["overnight"]))
                    _park(conn, job["id"], parked.result())
        return
    except AwaitBatch as waiting:                    # its request waits for the next batch (§2.1, Batches, day and night)
        _rollback_open(conn)
        if _cancelled(conn, job["id"]):
            return
        with db.transaction(conn):
            db.update(conn, "job", job["id"], {"state": "waiting", "result": waiting.result(), "finished_at": None,
                                               "run_after": None})
            if not db.request_out(conn, waiting.request_id):   # let go, or answered, before this: nothing would wake it
                wake(conn, job["id"])
        return
    except Defer as deferred:
        _rollback_open(conn)
        if _cancelled(conn, job["id"]):
            return
        with db.transaction(conn):                   # not a failure: attempts stays; the one result kept while queued
            fields = {"state": "queued", "result": deferred.result(), "finished_at": None, "run_after": deferred.run_after}
            if deferred.reason == CONNECTION_ERROR:      # the outage's start, kept until no job waits: the alarm is on from
                fields["connection_deferred_at"] = (db.get(conn, "job", job["id"])["connection_deferred_at"]   # then (§2.1, §5)
                                                    or db.outage_since(conn) or _now(conn))
            db.update(conn, "job", job["id"], fields)
        return
    except Exception:
        error = traceback.format_exc()
        _rollback_open(conn)
        if not _cancelled(conn, job["id"], error=error):
            _record_failure(conn, job["id"], error, reason="failed")
        return
    finally:
        _RUNNING = None
    broken = _broken_contract(conn, result)
    if broken:
        _rollback_open(conn)
        if not _cancelled(conn, job["id"], error=f"broken contract: {broken}"):
            _record_failure(conn, job["id"], f"broken contract: {broken}", reason="failed", retry=False)
        return
    night = job["payload"].get(NIGHT) if isinstance(job["payload"], dict) else None
    with db.transaction(conn):                       # validated: an error here is bookkeeping and ends the worker
        if db.get(conn, "job", job["id"])["cancel_requested_at"] is not None:   # past its last stop point: no successor
            _end_cancelled(conn, job["id"], was="running", kept=result)
            return
        for item in result.get("enqueue", []):
            # A successor inherits its parent's priority and overnight; a Tonight link's ingest_url ran at
            # once, and the triage it enqueues starts the night, claimable from the start it names (§2.1).
            starts = not job["overnight"] and night is not None and item["kind"] == OVERNIGHT_FIRST
            enqueue(conn, item["kind"], item["payload"], priority=item.get("priority", job["priority"]),
                    parent_job_id=job["id"], overnight=bool(job["overnight"]) or starts,
                    run_after=night if starts else None)
        db.update(conn, "job", job["id"], {"state": "done", "result": result, "finished_at": _now(conn)})
        db.end_requests(conn, job["id"])


def wake(conn: sqlite3.Connection, job_id: int) -> bool:
    """A job waiting for a batch back to queued, claimable now, inside the caller's transaction, to run from its start
    and replay the replies it has (§2.1, Batches, day and night). Whether it was waiting."""
    return conn.execute(f"UPDATE job SET state = 'queued', run_after = {db.NOW}, result = '{{}}', finished_at = NULL"
                        " WHERE id = ? AND state = 'waiting'", (job_id,)).rowcount == 1


NOW_KINDS = (*db.PAID_KINDS, "ingest_url", "research_company")   # Now takes a job that calls a model, or leads to one that does
NOW_STATES = ("queued", "waiting", "running")
NOW_REFUSED = "This job isn't queued or waiting, so there is nothing to send now."


def go_now(conn: sqlite3.Connection, job_id: int) -> bool:
    """A job the user asked for now (POST /api/jobs/:id/now, and a route's `now`; §2.1, Batches, day and night; issue 2077), in
    one transaction, the caller's when one is open: `at_once`, so its later calls and its successors' never wait for a
    batch; console work, off the night and claimable now, a Tonight link's triage at once too; and a request stored and not
    yet sent goes at the standard price on the run it wakes. One already in a batch is paid for, so the job waits for it
    and is never asked twice. A running job, between two of its waits, takes it for its next call. False, changing
    nothing, for a job in another state or of a kind with no model call."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        if job["state"] not in NOW_STATES or job["kind"] not in NOW_KINDS:
            return False
        conn.execute(f"""UPDATE job SET at_once = 1, overnight = 0, priority = max(priority, ?),
                             payload = CASE WHEN json_valid(payload) THEN json_remove(payload, '$.{NIGHT}') ELSE payload END,
                             run_after = CASE WHEN state = 'queued' THEN {db.NOW} ELSE run_after END,
                             result = CASE WHEN state = 'queued' THEN '{{}}' ELSE result END WHERE id = ?""",
                     (CONSOLE_PRIORITY, job_id))
        conn.execute("UPDATE batch_request SET state = 'standard' WHERE job_id = ? AND state = 'pending'", (job_id,))
        if not db.request_out(conn, job_id=job_id):
            wake(conn, job_id)                       # a job in any other state is left as it is
        return True


def claimable(conn: sqlite3.Connection, *, overnight: bool = True, lane: str | None = None, by: str | None = None) -> int:
    """How many jobs the claim could take now, in `lane` when one is named, as worker `by` (§2.1)."""
    if not HANDLERS:
        return 0
    where, kinds = _claimable(overnight, lane, by)
    return conn.execute(f"SELECT count(*) FROM job WHERE {where}", kinds).fetchone()[0]


def claimable_since(conn: sqlite3.Connection, *, overnight: bool = True, lane: str | None = None,
                    by: str | None = None) -> str | None:
    """The earliest moment a claimable job, in `lane` when one is named, as worker `by`, became claimable: the later of
    its created_at and run_after (§5, Activity). None when none is."""
    if not HANDLERS:
        return None
    where, kinds = _claimable(overnight, lane, by)
    return conn.execute(f"SELECT min(max(created_at, IFNULL(run_after, created_at))) FROM job WHERE {where}",
                        kinds).fetchone()[0]


def run_next(conn: sqlite3.Connection, *, overnight: bool = True, lane: str | None = None,
             by: str | None = None) -> int | None:
    """Claim one job, of `lane`'s kinds when one is named, as worker `by`, and run it. Returns its id, or None when
    none can be claimed."""
    job = claim(conn, overnight=overnight, lane=lane, by=by)
    if job is None:
        return None
    run_job(conn, job)
    return job["id"]


def recover(conn: sqlite3.Connection, lane: str | None = None, *, by: str | None = None,
            live: tuple[str, ...] | list[str] = ()) -> list[int]:
    """Apply the retry rule to every job left running by a crash, except one you
    cancelled, which ends cancelled (§2.1, Cancelling). Called once at worker
    start, under that lane's worker lock, for that lane's kinds only, so a lane starting never recovers a job the
    other lane's worker is running (§2.1, Lanes); lane None recovers every kind. A triage slot, `by` its name, recovers
    only the triage lane's running jobs it claimed itself, and those no live slot holds: claimed by no slot (before
    issue 376, or by hand) or by a slot not in `live`, the slots whose heartbeat is fresh; never one another live slot
    is running. A page a slot claimed (PAGE_KINDS, issue 2084) is recovered as its triages are, by a slot's start and
    never by the main lane's, and a page the main lane claimed only by the main lane's. Returns the ids recovered."""
    where, params = lane_where(lane)
    if lane == TRIAGE:
        where = f"({where} OR ({_IS_PAGE} AND {_BY_SLOT}))"
    elif lane == MAIN:
        where, params = worker_where(MAIN)
    others = [name for name in live if name != by] if lane == TRIAGE else []
    if others:                                       # another live slot's running jobs are its own
        where = f"{where} AND (claimed_by IS NULL OR claimed_by NOT IN ({', '.join('?' * len(others))}))"
        params = [*params, *others]
    with db.transaction(conn):
        rows = conn.execute(f"SELECT id, cancel_requested_at FROM job WHERE state = 'running' AND {where} ORDER BY id",
                            params).fetchall()
        ids = [r["id"] for r in rows]
        for row in rows:
            if row["cancel_requested_at"] is not None:   # you cancelled it: it ends cancelled, never retried (§2.1)
                _end_cancelled(conn, row["id"], was="running")
            else:
                _record_failure(conn, row["id"], "crashed: left running when the worker stopped", reason="crashed")
    return ids


class UnlistedAnswer(ValueError):
    """An answer naming a field the parked job didn't list: refused, the message naming the field, never a value (§2.1)."""


def listed_fields(job: dict) -> set[str]:
    """The field names a parked job asks you for: its `field` and each of `detail.fields` (§2.1, §2.7)."""
    result = job.get("result") or {}
    names = {result["field"]} if result.get("field") else set()
    return names | {f["name"] for f in (result.get("detail") or {}).get("fields") or [] if isinstance(f, dict) and f.get("name")}


def answer(conn: sqlite3.Connection, job_id: int, field: str | None = None, value=None, *,
           priority: int | None = None, answers: dict | None = None) -> None:
    """Resume a parked job: store a one-off answer in payload.answers[field],
    or with no field just requeue it, claimable from now, at `priority` or
    above when given, never lowered (§2.1). Only from needs_input, and only for a
    field the parked job listed: any other name raises UnlistedAnswer (the checks of bf77882)."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        if job["state"] != "needs_input":
            raise ValueError(f"This job is {job['state'].replace('_', ' ')}, not waiting in Needs you.")
        named = ([field] if field is not None else []) + list(answers or {})
        if unlisted := [n for n in named if n not in listed_fields(job)]:
            raise UnlistedAnswer(f"This job didn't ask for {', '.join(unlisted)}: answer only the fields it listed.")
        payload = job["payload"]
        if field is not None:
            payload.setdefault("answers", {})[field] = value
        for name, given in (answers or {}).items():  # several at once: a fill lists every field that needs you (§2.7)
            payload.setdefault("answers", {})[name] = given
        payload.pop(NIGHT, None)                     # an answer is console work: it runs now, on today's budget (§2.1, Overnight)
        fields = {"state": "queued", "payload": payload, "result": {}, "finished_at": None, "run_after": _now(conn),
                  "overnight": 0}
        if priority is not None:
            fields["priority"] = max(job["priority"], priority)
        db.update(conn, "job", job_id, fields)


def dismiss(conn: sqlite3.Connection, job_id: int) -> None:
    """End a parked job for good: dismissed, finished_at set, its result kept
    so the reason stays visible (§2.1, Dismissing). Only from needs_input. A triage or check runs its company's pick
    as it ends, as a cancelled or failed one does (_picked_at_end; §2.5; issue 1127), `pick` added to its result."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        if job["state"] != "needs_input":
            raise ValueError(f"This job is {job['state'].replace('_', ' ')}, not waiting in Needs you.")
        db.update(conn, "job", job_id, {"state": "dismissed", "finished_at": _now(conn)})
        if pick := _picked_at_end(conn, job_id):     # a dismissed triage or check lets its company pick (issue 1127)
            result = job["result"] if isinstance(job["result"], dict) else {}
            db.update(conn, "job", job_id, {"result": {**result, **pick}})


def finish_parked(conn: sqlite3.Connection, job_id: int, result: dict) -> None:
    """A parked job you settled by hand is done, with this result, inside the
    caller's transaction: Accept anyway (§2.6, §5). Only from needs_input."""
    job = db.get(conn, "job", job_id)
    if job["state"] != "needs_input":
        raise ValueError(f"This job is {job['state'].replace('_', ' ')}, not waiting in Needs you.")
    db.update(conn, "job", job_id, {"state": "done", "result": result, "finished_at": _now(conn)})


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
        db.end_requests(conn, job_id)                # an answer re-runs it afresh: its replies are never replayed (§2.1)


def _unconfirmed(conn: sqlite3.Connection, application_id, reason: str) -> None:
    """A submit that crashed or failed after its window opened (the job's result.window_opened, set as the wait starts):
    whether it went through is unknown, so the console asks
    "Did it go through?" (§2.7; the check of 67c1fb8). An application already sent is left alone."""
    if application_id is None:
        return
    row = db.get(conn, "application", application_id)
    if row["submitted_at"] is None:
        db.update(conn, "application", application_id, {"answers": {**(row["answers"] or {}),
                                                                    "unconfirmed": {"reason": reason, "at": _now(conn)}}})


def _record_failure(conn: sqlite3.Connection, job_id: int, error: str, *, reason: str, retry: bool = True) -> None:
    """attempts + 1; then queued with run_after pushed back while attempts
    remain and retry is allowed, else failed, or parked for NO_RETRY kinds (§2.1)."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        attempts = job["attempts"] + 1
        db.update(conn, "job", job_id, {"attempts": attempts})
        db.end_requests(conn, job_id)                # a retry asks afresh, never replaying the reply it failed on (§2.1)
        if retry and attempts < job["max_attempts"]:
            delay = RETRY_DELAYS[min(attempts, len(RETRY_DELAYS)) - 1]
            db.update(conn, "job", job_id, {"state": "queued", "result": {}, "error": error,
                                            "finished_at": None, "run_after": _now(conn, delay)})
        elif job["kind"] in NO_RETRY:
            _park(conn, job_id, {"reason": reason, "field": None, "screenshot_path": None}, error)
            if job["kind"] == "fill_application" and job["payload"].get("submit") is True \
                    and (job["result"] or {}).get("window_opened"):   # only once the user's window opened (§2.7)
                _unconfirmed(conn, job["payload"].get("application_id"), reason)
        else:
            db.update(conn, "job", job_id, {"state": "failed", "error": error, "finished_at": _now(conn), "connection_deferred_at": None})
            if isinstance(job["result"], dict) and {PROGRESS, IN_FLIGHT} & set(job["result"]):   # a running job's alone (issue 457)
                db.update(conn, "job", job_id, {"result": {k: v for k, v in job["result"].items() if k not in (PROGRESS, IN_FLIGHT)}})
            # failed for good: its company picks now (issue 235), unless this run already reached its pick and waited,
            # so another job of the company picks (issue 376)
            if not db.pick_waited(conn, job_id) and (pick := _picked_at_end(conn, job_id)):
                db.update(conn, "job", job_id, {"result": pick})


def _picked_at_end(conn: sqlite3.Connection, job_id: int) -> dict:
    """A triage_posting or check_evidence job that just failed for good, was cancelled or was dismissed (by you from
    Needs you, or by the claim for an archived posting or a copy, issue 1127) runs its company's pick, inside
    the caller's transaction, as a gate 1 skip does (triage.picked_at_end; §2.1, The chain; §2.5; issue 235): the
    tailors it enqueues are the job's successors, inheriting its priority and overnight. What it returns goes into the
    job's result, `pick`, so the pick can be traced; {} for any other kind. A pick that raises is rolled back to before
    it and recorded as `pick` `{failed}`, the error's last line, so the job's own end is still recorded."""
    job = db.get(conn, "job", job_id)
    if job["kind"] not in db.PICK_KINDS:
        return {}
    from jobagent.agents import triage                # on use: triage imports this module
    conn.execute("SAVEPOINT picked_at_end")
    try:
        found = triage.picked_at_end(conn, job)
    except Exception:
        conn.execute("ROLLBACK TO picked_at_end")
        conn.execute("RELEASE picked_at_end")
        return {"pick": {"failed": traceback.format_exc().strip().splitlines()[-1]}}
    conn.execute("RELEASE picked_at_end")
    for item in found.pop("enqueue", []):
        enqueue(conn, item["kind"], item["payload"], priority=job["priority"], parent_job_id=job_id,
                overnight=bool(job["overnight"]))
    return found
