"""
python -m jobagent.worker: the process that drains the job table, one per lane.
Implements docs/architecture.md §2.1.

Three lanes (§2.1, Lanes; issues 244 and 376): `--lane fetch` claims only jobs.FETCH_KINDS, which fetch over HTTP and
make no model call; `--lane triage --slot <n>` claims jobs.TRIAGE_KINDS, the triages and the evidence checks, runs as
several slots at once (TRIAGE_SLOTS), and in every slot but the first makes a page too, jobs.PAGE_KINDS, when none of
those is claimable (issue 2084); with no flag the main lane claims every other kind. Each worker, a lane's one or a
triage slot, has its own lock, heartbeat and pause file beside the database and recovers only its own jobs at start;
llm.call refuses inside the fetch lane, which needs no API key and never sends or checks a batch. Only the
main lane queues the night; the night's batches and the day's are sent and checked by whichever of the main lane and the slots is free, one
at a time (batch_round).

On start it checks the policy (§7) and the API key, and exits non-zero naming
each missing knob and a missing key in one line, so either stops the worker
once instead of failing every job. launchd keeps it alive and logs that line
to LOG_PATH; on Linux systemd does, to the journal log_where() names (§8).
`--check-policy` runs only the policy check and prints the gaps' names, never a
value (the server's setup script, docs/server.md).
Then it takes the lock beside the database, runs migrate (§1), recovers jobs a
crash left running, and only then keeps touching the lock, so the API can tell
a worker is alive (§2.1, Recovery) and never shows a crash-left row as running.
It claims and runs jobs one at a time, pausing after five connection errors in a
row (§2.1, Connection errors). While the Nightly switch is on and its window open it
queues the night's run once, and claims overnight jobs only then (#67, §2.1, Overnight); once a minute it dismisses a
night job the night run didn't take (jobs.dismiss_untaken, issue 945). On each loop it looks at the
batches, the night's and the day's: sends a round of the calls waiting for one, and checks each batch in flight (§2.1,
Batches, day and night). Its connection is patient: a locked database
delays a transaction, with a log line, and never ends the worker (§1). It does not catch Ctrl-C or SIGTERM: an interrupted
job is recovered at the next start.
"""

import fcntl
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable, TextIO

from jobagent import db, jobs, llm

IDLE_SLEEP = 2                                       # seconds between looks at an empty table (§2.1)
UNTAKEN_EVERY = 60                                   # seconds between the main lane's looks for untaken night jobs (#945)
HEARTBEAT_SECONDS = 5                                # how often the worker touches its lock file (§2.1)
ALIVE_SECONDS = 15                                   # a lock file touched this recently means a worker (§2.1)
CONNECTION_PAUSE_AFTER = 5                           # connection errors in a row, every job's together (§2.1)
CONNECTION_PAUSE_SECONDS = 900                       # how long the worker then waits (§2.1)
PAUSE_SLICE = 5                                      # seconds between looks at stop() during a pause
LOG_DIR = Path.home() / "Library" / "Logs" / "jobagent"   # every scheduled agent's log (§8)
LOG_PATH = LOG_DIR / "worker.log"                    # where the scheduled worker leaves its reasons (§5, §8)
TRIAGE_SLOTS = {"linux": 4, "darwin": 2}             # triage slots: four on the server, two on the Mac (§2.1, Lanes; §8)


def triage_slots(platform: str = sys.platform) -> int:
    """How many triage slots this machine runs (§2.1, Lanes): four on the server (Linux), two on the Mac, whose two
    cores would otherwise throttle; two on any other platform."""
    return TRIAGE_SLOTS["linux" if platform.startswith("linux") else "darwin"]


def slot_names(platform: str = sys.platform) -> list[str]:
    """The triage slots' worker names on this machine, triage-1 to triage-<n> (§2.1, Lanes)."""
    return [jobs.slot_name(n) for n in range(1, triage_slots(platform) + 1)]


def worker_names(platform: str = sys.platform) -> list[str]:
    """Every worker this machine runs, by name: the main lane's, the fetch lane's and each triage slot (§2.1, §8)."""
    return [jobs.MAIN, jobs.FETCH, *slot_names(platform)]


def unit_name(lane: str = jobs.MAIN) -> str:
    """A worker's service name after the checkout's prefix (§8): worker for the main lane, worker-fetch for the fetch
    lane, worker-triage-<n> for a triage slot. `lane` is a worker's name: main, fetch or triage-<n>."""
    jobs.worker_lane(lane)                           # an unknown worker is refused
    return "worker" if lane == jobs.MAIN else f"worker-{lane}"


def log_where(root: str | Path = db.ROOT, platform: str = sys.platform, lane: str = jobs.MAIN) -> str:
    """Where a worker's scheduled lines are read (§5, §8): its log file on macOS (worker.log, worker-fetch.log,
    worker-triage-1.log); on Linux, the journal of this checkout's unit for the worker, named after the checkout's
    folder (jobagent-worker, jobagent-dev-worker, jobagent-worker-fetch, jobagent-worker-triage-1)."""
    if platform == "darwin":
        return str(LOG_DIR / f"{unit_name(lane)}.log")
    return f"journalctl --user -u {Path(root).name}-{unit_name(lane)}"


def _beside(path: str | Path, suffix: str, lane: str) -> Path:
    jobs.worker_lane(lane)                           # an unknown worker is refused
    return Path(f"{path}{'' if lane == jobs.MAIN else '.' + lane}.{suffix}")


def lock_path(path: str | Path, lane: str = jobs.MAIN) -> Path:
    """A worker's lock beside the database: data/pipeline.db.lock for the main lane, data/pipeline.db.fetch.lock for
    the fetch lane, data/pipeline.db.triage-<n>.lock for a triage slot (§2.1, Lanes). `lane` is the worker's name."""
    return _beside(path, "lock", lane)


def hold_lock(path: str | Path, lane: str = jobs.MAIN) -> TextIO:
    """Take the lane's exclusive worker lock for the database at `path` and return the
    open file that holds it. Another holder, a worker of the same lane, makes this exit non-zero (§2.1)."""
    handle = open(lock_path(path, lane), "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise SystemExit(f"another worker holds {lock_path(path, lane)}: "
                         f"{'triage slot ' + lane if jobs.worker_lane(lane) == jobs.TRIAGE else f'a {lane}-lane worker'}"
                         f" already runs")
    return handle


def heartbeat(path: str | Path, lane: str = jobs.MAIN) -> threading.Thread:
    """Touch the lane's lock file now, then every HEARTBEAT_SECONDS from a daemon thread,
    for as long as the process lives (§2.1, Recovery)."""
    lock, every = lock_path(path, lane), HEARTBEAT_SECONDS
    os.utime(lock)

    def beat():
        while True:
            time.sleep(every)
            try:
                os.utime(lock)
            except OSError:                          # gone for a moment: the next beat tries again
                pass

    thread = threading.Thread(target=beat, name="heartbeat", daemon=True)
    thread.start()
    return thread


def alive(path: str | Path, lane: str = jobs.MAIN) -> bool:
    """Whether a worker of `lane` is running on the database at `path`: its lock file was
    touched under ALIVE_SECONDS ago (§2.1, Recovery). Reads only the file's
    mtime and never touches the lock."""
    try:
        touched = lock_path(path, lane).stat().st_mtime
    except OSError:
        return False
    return time.time() - touched < ALIVE_SECONDS


def pause_path(path: str | Path, lane: str = jobs.MAIN) -> Path:
    """A worker's pause file beside the database: data/pipeline.db.pause for the main lane,
    data/pipeline.db.fetch.pause for the fetch lane, data/pipeline.db.triage-<n>.pause for a triage slot, each
    gitignored (§2.1)."""
    return _beside(path, "pause", lane)


def paused_until(path: str | Path, lane: str = jobs.MAIN) -> str | None:
    """When a lane's pause on the database at `path` ends, or None: the file holds the UTC
    time, and one that has passed, as a killed worker leaves it, is no pause (§2.1, §5)."""
    try:
        until = pause_path(path, lane).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return until if until > time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) else None


def pause(path: str | Path | None, stop: Callable[[], bool], *, sleep: Callable[[float], None] = time.sleep,
          lane: str = jobs.MAIN) -> None:
    """Wait out a run of connection errors, or a triage slot's 429 (§2.1, Lanes): a log line, the file Activity reads,
    CONNECTION_PAUSE_SECONDS asleep unless stop() comes first, then the count and the 429 start over (§2.1)."""
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + CONNECTION_PAUSE_SECONDS))
    why = (f"{llm.connection_failures} connection errors in a row" if llm.connection_failures >= CONNECTION_PAUSE_AFTER
           else "a 429 from the API")
    print(f"{why}: paused until {until}", flush=True)
    if path is not None:
        pause_path(path, lane).write_text(until, encoding="utf-8")
    try:
        waited = 0
        while waited < CONNECTION_PAUSE_SECONDS and not stop():
            sleep(PAUSE_SLICE)
            waited += PAUSE_SLICE
    finally:
        if path is not None:
            pause_path(path, lane).unlink(missing_ok=True)
        llm.connection_failures = 0
        llm.rate_limited = False


def rounds_path(path: str | Path) -> Path:
    """The batch rounds' own lock beside the database, data/pipeline.db.rounds.lock, holding when each batch in flight
    was last looked at (§2.1, Batches, day and night; issue 2084)."""
    return Path(f"{path}.rounds.lock")


def batch_round(conn, path: str | Path | None) -> None:
    """One look at the batches (llm.rounds) by a free worker, the main lane's or a triage slot's: under the rounds' lock,
    so two never send or settle at once, and nothing while another holds it. The lock file carries llm's last look at
    each batch from one worker to the next, so a batch is still read once a minute, not once a minute by each (§2.1,
    Batches, day and night; issue 2084). With no path, as tests call run, the look alone."""
    if path is None:
        llm.rounds(conn)
        return
    with open(os.open(rounds_path(path), os.O_RDWR | os.O_CREAT, 0o644), "r+", encoding="utf-8") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:                      # another worker is at it
            return
        before = held.read()
        try:
            looks = json.loads(before) if before else {}
        except ValueError:                           # a worker killed as it wrote: every batch is looked at now
            looks = {}
        llm.take_looks(looks)
        try:
            llm.rounds(conn)
        finally:
            after = json.dumps(llm.looks())
            if after != before:
                held.seek(0)
                held.truncate()
                held.write(after)
                held.flush()


def run(conn, *, idle_sleep: float = IDLE_SLEEP, stop: Callable[[], bool] = lambda: False, path: str | Path | None = None,
        lane: str | None = None, by: str | None = None) -> None:
    """Run jobs until stop() is true, sleeping when none can be claimed and
    pausing after CONNECTION_PAUSE_AFTER connection errors in a row (§2.1), and a triage slot after a 429 too. With
    `lane`, only that lane's kinds (§2.1, Lanes); the fetch lane neither queues the night's run nor sends or checks a
    batch, and claims none of the night's jobs; a triage slot never queues the night, does a round of its batches when it
    has nothing to claim (batch_round), and claims the night's jobs only while the night is open. A 429 a page's call met
    never pauses a slot, as it never pauses the main lane (issue 2084). `by` is the worker's name (main, fetch,
    triage-<n>), written on each job it claims and naming its pause file. Lane None, as tests call it, claims every kind."""
    name = by or lane or jobs.MAIN
    untaken_at = 0.0                                 # the main lane looks at once, then each UNTAKEN_EVERY seconds
    while not stop():
        if llm.connection_failures >= CONNECTION_PAUSE_AFTER or (lane == jobs.TRIAGE and llm.rate_limited):
            pause(path, stop, lane=name)
            continue
        if lane == jobs.FETCH:
            if jobs.run_next(conn, overnight=False, lane=lane, by=by) is None:
                time.sleep(idle_sleep)
            continue
        if lane == jobs.TRIAGE:                      # only the main lane queues the night (§2.1)
            ran = jobs.run_next(conn, overnight=llm.tonight(conn)["open"], lane=lane, by=by)
            if ran is None:                          # free: a round of the batches, which the main lane may be too busy for
                batch_round(conn, path)
                time.sleep(idle_sleep)
            elif llm.rate_limited and db.get(conn, "job", ran)["kind"] in jobs.PAGE_KINDS:
                llm.rate_limited = False             # a page behaves as in the main lane, which no 429 pauses (issue 2084)
            continue
        night = llm.tonight(conn)                    # the Nightly switch, read on each claim (#67, §2.1)
        if night["open"]:                            # the night's run, and each posting ready since, once a night (#129)
            jobs.queue_night(conn, night["night"])
        if time.monotonic() >= untaken_at:           # a night job the night run didn't take, dismissed (issue 945)
            untaken_at = time.monotonic() + UNTAKEN_EVERY
            for job_id in jobs.dismiss_untaken(conn, night):
                print(f"job {job_id}: dismissed, {jobs.UNTAKEN_SAID[0].lower()}{jobs.UNTAKEN_SAID[1:]}", flush=True)
        batch_round(conn, path)                      # a round sent, a batch checked, a pending request released (§2.1)
        if jobs.run_next(conn, overnight=night["open"], lane=lane, by=by) is None:   # off, no budget or outside the window: none overnight
            time.sleep(idle_sleep)


def start_errors(lane: str = jobs.MAIN) -> list[str]:
    """What stops the worker before it takes the lock: the policy's errors and, in the main and triage lanes, a
    missing key, every one of them (§2.1). The fetch lane makes no model call, so it needs no key (§2.1, Lanes). The
    triage lane, while jev_before_triage is on, needs Jev's price and the gateway's key too (§2.4; issue 528), and under
    title_read report or decide those and the description read's lines and price (§7; issue 1695)."""
    errors = []
    try:
        llm.check_policy()
    except Exception as e:                           # a missing file, block or knob, or any error reading it
        errors.append(str(e))
    if lane != jobs.FETCH:
        try:
            llm.check_key()
        except ValueError as e:
            errors.append(str(e))
    if lane == jobs.TRIAGE:                          # Jev before each triage: its price and key, or no triage at all (#528)
        try:
            # title_read's hold everything jev_before_triage's do, so only one of the two is named
            errors += llm.title_read_errors() or llm.jev_before_triage_errors()
        except Exception:                            # an unreadable policy is named by check_policy above
            pass
    return errors


def title_read_line_errors(pol: dict) -> list[str]:
    """The profile's lines title_read report or decide needs and lacks (issue 1748; §7), each named: llm.title_read_errors'
    `models`, `max_tokens` and `prices` lines, without the gateway's key or the registry, which no policy holds. Settings
    and `--check-policy` ask it, so the switch is never on where every triage slot would refuse its next start."""
    return [e for e in llm.title_read_errors(pol) if e.startswith(("models.", "max_tokens.", "prices."))]


def policy_gaps(path: str | Path | None = None) -> list[str]:
    """The worker's policy check (§2.1) as names alone, never a value: each §7 knob the profile lacks or holds as the
    wrong type, or one line saying the profile can't be read, naming only the error's type. The server's setup script
    runs it before it installs a checkout's services (docs/server.md), since a profile's text is never printed."""
    try:
        pol = llm.policy(path)
    except Exception as e:                           # a missing file, a YAML error (whose message quotes the text), no block
        return [f"config/profile.yaml can't be read as a policy ({type(e).__name__})"]
    errors = llm.knob_errors(pol) + llm.jev_price_errors(pol) + title_read_line_errors(pol)   # no key: no env here
    return list(dict.fromkeys(error.split(" (", 1)[0] for error in errors))   # Jev's price once, whichever switches ask


def check_policy_main(path: str | Path | None = None, out=None, db_path: str | Path | None = None) -> int:
    """python -m jobagent.worker --check-policy: each gap on its own line and exit 1, or nothing and exit 0. It checks
    the policy the worker would run under, so the console's settings are this checkout's own database's (§7, issue 284)."""
    with llm.settings_at(db.DEFAULT_PATH if db_path is None else db_path):
        gaps = policy_gaps(path)
    for gap in gaps:
        print(gap, file=out or sys.stdout)
    return 1 if gaps else 0


def main(path: str | Path | None = None, lane: str = jobs.MAIN, slot: int | None = None) -> None:
    path = db.DEFAULT_PATH if path is None else path     # read when called: a test's fence covers it (issue 358)
    jobs.lane_kinds(lane, ())                        # an unknown lane is refused before anything else
    if (lane == jobs.TRIAGE) != (slot is not None):
        raise SystemExit("the triage lane runs as slots, --lane triage --slot <n>, and no other lane takes --slot")
    name = jobs.slot_name(slot) if lane == jobs.TRIAGE else lane   # the worker's name: its files and claimed_by
    with llm.settings_at(path):                      # the console's settings are its own database's (§7, issue 178)
        if errors := start_errors(lane):             # before the lock: a refusal touches no file (§2.1)
            raise SystemExit(f"worker not started: {'; '.join(errors)}")
        lock = hold_lock(path, name)                 # before recover: it is only safe with one worker per name
        jobs.LANE = lane                             # llm.call refuses inside the fetch lane (§2.1, Lanes)
        conn = db.connect(path, patient=True)          # waits out a locked database, never exits on one (§1)
        db.migrate(conn)                             # any worker may migrate first: migrate is safe for several at once (§1)
        live = live_slots(conn, path) if lane == jobs.TRIAGE else []
        jobs.recover(conn, lane, by=name, live=live)   # its own only: another lane's or live slot's running jobs are theirs
        pause_path(path, name).unlink(missing_ok=True)   # a killed worker's; this one has had no error yet
        heartbeat(path, name)                        # after recover: a crash-left row never reads as running (§2.1)
        try:
            run(conn, path=path, lane=lane, by=name)
        finally:
            conn.close()
            lock.close()


def live_slots(conn, path: str | Path) -> list[str]:
    """The triage slots running a job now, a triage, a check or a page, whose heartbeat is fresh (alive): a starting slot
    leaves their jobs alone (§2.1, Lanes; jobs.recover)."""
    names = [r[0] for r in conn.execute("SELECT DISTINCT claimed_by FROM job WHERE state = 'running'"
                                        " AND claimed_by IS NOT NULL")]
    out = []
    for name in names:
        try:
            if jobs.worker_lane(name) == jobs.TRIAGE and alive(path, name):
                out.append(name)
        except ValueError:                           # a name no worker has: no live slot holds it
            continue
    return out


def worker_args(argv: list[str]) -> tuple[str, int | None]:
    """(lane, slot) from the flags: none is the main lane, `--lane fetch` the fetch lane, `--lane triage --slot <n>`
    a triage slot, n from 1; anything else exits naming the forms (§2.1, Lanes)."""
    if not argv:
        return jobs.MAIN, None
    if len(argv) == 2 and argv[0] == "--lane" and argv[1] in (jobs.MAIN, jobs.FETCH):
        return argv[1], None
    if (len(argv) == 4 and argv[:2] == ["--lane", jobs.TRIAGE] and argv[2] == "--slot" and argv[3].isdigit()
            and int(argv[3]) >= 1):
        return jobs.TRIAGE, int(argv[3])
    raise SystemExit("usage: python -m jobagent.worker [--lane main|fetch | --lane triage --slot <n>] | --check-policy")


def lane_arg(argv: list[str]) -> str:
    """The lane the flags name (worker_args), or the main lane with no flag (§2.1)."""
    return worker_args(argv)[0]


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-policy"]:            # the setup script's check: names only (docs/server.md)
        sys.exit(check_policy_main())
    lane, slot = worker_args(sys.argv[1:])
    main(lane=lane, slot=slot)
