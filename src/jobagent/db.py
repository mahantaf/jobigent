"""
Schema, connection, migrations, transactions, row access and seeding.
Implements the design document, §1, and the queries the agents share: postings
written and expired as §2.3 says, and successors read from state (§2.1).

A REDUCED MODULE. The connection, the transactions, the migration loop and the
row access (connect, begin, transaction, migrate, insert, update, get, decode,
now) are the working system's functions, most of them line for line and the
rest less the lines that serve features not published. The schema is not:
the working system's is about fifty migrations over twenty tables, and this
file holds one migration of four tables, company, posting, job and llm_call,
each with the columns this release's code reads or writes. The shared queries
are the ones polling and triage need, without the parts that belong to stages
not published yet (copies of one posting at several locations, the queue,
archiving, waves, the console's read models).

The schema is written out as SQL so it reads the way the database stores it.
"""

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]            # the repository root (§1)


def config_dir() -> Path:
    """Where the candidate's files are read from: JOBAGENT_CONFIG, or the invented example. Read when called."""
    return Path(os.environ.get("JOBAGENT_CONFIG") or ROOT / "examples" / "candidate")


def default_path() -> Path:
    """The database file: JOBAGENT_DB, or var/jobigent.db under the repository. Read when called."""
    return Path(os.environ.get("JOBAGENT_DB") or ROOT / "var" / "jobigent.db")


NOW = "(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
# A value for update(): the UPDATE's own clock, NOW in its SQL. SQLite reads 'now' once per statement, so every column
# set to STAMP in one update agrees (§1).
STAMP = object()

ADD_COLUMN = re.compile(r"^\s*ALTER TABLE (\w+) ADD COLUMN (\w+)\b", re.I)


def run_statement(conn: sqlite3.Connection, statement: str) -> None:
    """One migration statement; an ADD COLUMN whose column the table already holds is skipped, so a migration run again
    over its own work changes nothing (§1)."""
    if (m := ADD_COLUMN.match(statement)) and m[2] in {r[1] for r in conn.execute(f"PRAGMA table_info({m[1]})")}:
        return
    conn.execute(statement)


# One tuple of statements per migration; MIGRATIONS[n] takes user_version n to n + 1.
# Statements run one at a time: executescript would commit the open transaction.
MIGRATIONS = [
    (
        """CREATE TABLE company (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            name               TEXT NOT NULL,
            ats                TEXT,
            ats_slug           TEXT,
            careers_url        TEXT,
            resolution_method  TEXT CHECK (resolution_method IN
                                   ('api_probe', 'careers_scan', 'search_agent', 'browser_agent', 'manual')),
            resolved_at        TEXT,
            last_polled_at     TEXT,
            empty_streak       INTEGER NOT NULL DEFAULT 0,
            status             TEXT NOT NULL DEFAULT 'active'
                                   CHECK (status IN ('active', 'needs_review', 'dormant')),
            UNIQUE (user_id, name COLLATE NOCASE)
        ) STRICT""",
        f"""CREATE TABLE posting (
            id                   INTEGER PRIMARY KEY,
            user_id              INTEGER NOT NULL DEFAULT 1,
            company_id           INTEGER REFERENCES company(id),
            url                  TEXT NOT NULL,
            title                TEXT,
            location             TEXT,
            remote               INTEGER CHECK (remote IN (0, 1)),
            source               TEXT NOT NULL CHECK (source IN ('poll', 'discovery', 'manual')),
            jd_text              TEXT,
            jd_html              TEXT,
            jd_fetched_at        TEXT,
            first_seen           TEXT NOT NULL DEFAULT {NOW},
            last_seen            TEXT NOT NULL DEFAULT {NOW},
            triage_verdict       TEXT CHECK (triage_verdict IN ('apply', 'consider', 'skip', 'blocked')),
            triage_score         INTEGER CHECK (triage_score BETWEEN 0 AND 100),
            triage_flags         TEXT NOT NULL DEFAULT '[]',
            triage_rationale     TEXT,
            triage_fields        TEXT NOT NULL DEFAULT '{{}}',
            triage_scoring       TEXT NOT NULL DEFAULT '{{}}',
            triage_block_hash    TEXT,
            triage_model         TEXT,
            triage_prompt_hash   TEXT,
            triage_at            TEXT,
            evidence_fields      TEXT NOT NULL DEFAULT '{{}}',
            evidence_scoring     TEXT NOT NULL DEFAULT '{{}}',
            evidence_model       TEXT,
            evidence_prompt_hash TEXT,
            evidence_at          TEXT,
            state                TEXT NOT NULL DEFAULT 'discovered'
                                     CHECK (state IN ('discovered', 'triaged', 'queued', 'tailored',
                                                      'applied', 'rejected', 'expired')),
            UNIQUE (user_id, url)
        ) STRICT""",
        f"""CREATE TABLE job (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL CHECK (kind IN ('poll_all', 'triage_posting', 'check_evidence')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input', 'dismissed')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT,
            claimed_by         TEXT
        ) STRICT""",
        f"""CREATE TABLE llm_call (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            job_id             INTEGER REFERENCES job(id),
            prompt             TEXT NOT NULL,
            prompt_hash        TEXT NOT NULL,
            input_hash         TEXT,
            model              TEXT NOT NULL,
            effort             TEXT,
            tokens_in          INTEGER,
            tokens_out         INTEGER,
            cache_read_tokens  INTEGER,
            cache_write_tokens INTEGER,
            created_at         TEXT NOT NULL DEFAULT {NOW}
        ) STRICT""",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
        "CREATE INDEX posting_company ON posting (company_id)",
        # one board belongs to one company; NULL slugs repeat freely (§1)
        "CREATE UNIQUE INDEX company_slug ON company (user_id, ats, ats_slug COLLATE NOCASE)",
    ),
]

JSON_COLUMNS = {
    "company": set(),
    "posting": {"triage_flags", "triage_fields", "triage_scoring", "evidence_fields", "evidence_scoring"},
    "job": {"payload", "result"},
    "llm_call": set(),
}

BUSY_TIMEOUT_MS = 5000                               # how long one statement waits on another writer (§1)
BUSY_WAIT_FIRST = 1                                  # seconds a patient BEGIN IMMEDIATE first waits on a locked database (§1)
BUSY_WAIT_CAP = 60                                   # the longest it waits between tries; it never gives up (§1)
MIGRATION_WAIT_MS = 30_000                           # how long a migration waits for the write lock (§1)
busy_sleep = time.sleep                              # what a patient connection waits with; tests replace it


class Patient(sqlite3.Connection):
    """The worker's connection: its transactions wait out a locked database instead of raising (§1, Transactions)."""


def connect(path: str | Path | None = None, *, patient: bool = False) -> sqlite3.Connection:
    """Open the database: autocommit, rows as sqlite3.Row. A write of several rows uses transaction().
    patient=True gives the worker's connection, whose BEGIN IMMEDIATE waits out a locked database (§1).
    No path is default_path(), read when called. The file's folder is made when it is missing."""
    path = default_path() if path is None else path
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, factory=Patient if patient else sqlite3.Connection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def locked(e: sqlite3.OperationalError) -> bool:
    """Is this the error a database another connection is writing gives once busy_timeout runs out?"""
    return "database is locked" in str(e) or "database is busy" in str(e)


def begin(conn: sqlite3.Connection) -> None:
    """BEGIN IMMEDIATE. On a patient connection a locked database is waited out: BUSY_WAIT_FIRST seconds,
    then twice as long each try up to BUSY_WAIT_CAP, one log line each, never raising. Nothing has happened
    before BEGIN, so trying it again is always safe (§1, Transactions)."""
    tries, wait = 0, BUSY_WAIT_FIRST
    while True:
        try:
            conn.execute("BEGIN IMMEDIATE")
            return
        except sqlite3.OperationalError as e:
            if not isinstance(conn, Patient) or not locked(e):
                raise
            tries += 1
            print(f"database busy at BEGIN IMMEDIATE: waiting {wait} s (try {tries})", flush=True)
            busy_sleep(wait)
            wait = min(wait * 2, BUSY_WAIT_CAP)


@contextmanager
def transaction(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE, then COMMIT, or ROLLBACK on an exception. Inside a
    transaction already open, join it and leave the outcome to the outer block."""
    if conn.in_transaction:
        yield conn
        return
    begin(conn)
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def migrate(conn: sqlite3.Connection) -> int:
    """Apply every migration past user_version. Safe to re-run, and safe for two
    processes at once: user_version is re-read under BEGIN IMMEDIATE. Returns the
    version the database ends at. A broken reference rolls back and raises
    sqlite3.IntegrityError; a user_version newer than MIGRATIONS raises RuntimeError.
    Its transaction waits up to MIGRATION_WAIT_MS for the write lock."""
    conn.execute(f"PRAGMA busy_timeout = {MIGRATION_WAIT_MS}")
    try:
        return _migrate_sql(conn)
    finally:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


def _migrate_sql(conn: sqlite3.Connection) -> int:
    """Every SQL migration past user_version, in one transaction. Returns the user_version its own transaction
    stopped at, never one read after its COMMIT (§1)."""
    conn.execute("PRAGMA foreign_keys = OFF")          # a no-op inside a transaction (§1)
    try:
        begin(conn)                                    # its own, never joined: foreign keys must be off
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError(f"database is at user_version {version}; this code knows {len(MIGRATIONS)}")
            for number in range(version, len(MIGRATIONS)):
                for statement in MIGRATIONS[number]:
                    run_statement(conn, statement)
                conn.execute(f"PRAGMA user_version = {number + 1}")
                version = number + 1
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(f"foreign_key_check after migration: {[tuple(r) for r in broken]}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return version


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if table not in JSON_COLUMNS:
        raise ValueError(f"no such table in §1: {table!r}")
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


class MissingRow(LookupError):
    """No row with that id (§1). A LookupError, so callers that catch that still do."""


def to_json(value) -> str | None:
    """How a JSON column's value is stored: None stays NULL. insert and update
    write through it, and the worker checks a handler's result with it (§1, §2.1)."""
    return None if value is None else json.dumps(value, ensure_ascii=False)


def insert(conn: sqlite3.Connection, table: str, row: dict) -> int:
    """Insert one row and return its id. JSON columns are encoded here; None
    stays NULL, so a NOT NULL JSON column refuses it."""
    columns = _columns(conn, table)
    if unknown := set(row) - columns:
        raise ValueError(f"{table} has no columns {sorted(unknown)}")
    names = list(row)
    values = [to_json(row[n]) if n in JSON_COLUMNS[table] else row[n] for n in names]
    if not names:
        return conn.execute(f"INSERT INTO {table} DEFAULT VALUES").lastrowid
    cur = conn.execute(
        f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", values)
    return cur.lastrowid


def update(conn: sqlite3.Connection, table: str, row_id: int, fields: dict) -> None:
    """Set some columns of one row. JSON columns are encoded as insert does, and a column given
    STAMP takes the statement's own clock; an unknown column or no fields raises ValueError, a
    missing id LookupError."""
    columns = _columns(conn, table)
    if unknown := set(fields) - columns:
        raise ValueError(f"{table} has no columns {sorted(unknown)}")
    if not fields:
        raise ValueError(f"no columns to update in {table}")
    names = list(fields)
    values = [to_json(fields[n]) if n in JSON_COLUMNS[table] else fields[n] for n in names if fields[n] is not STAMP]
    sets = ", ".join(f"{n} = {NOW}" if fields[n] is STAMP else f"{n} = ?" for n in names)
    cur = conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*values, row_id])
    if cur.rowcount == 0:
        raise MissingRow(f"{table} has no row {row_id}")


def get(conn: sqlite3.Connection, table: str, row_id: int) -> dict:
    """One row by id, JSON columns decoded. A missing id raises LookupError."""
    _columns(conn, table)
    found = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if found is None:
        raise MissingRow(f"{table} has no row {row_id}")
    return decode(table, found)


def decode(table: str, row: sqlite3.Row, skip=()) -> dict:
    """A row as a dict, the table's JSON columns decoded but those in `skip`, which a caller leaves out unread;
    columns joined from elsewhere pass through as they are."""
    return {k: json.loads(row[k]) if k in JSON_COLUMNS[table] and k not in skip and row[k] is not None else row[k]
            for k in row.keys()}


def now(conn: sqlite3.Connection) -> str:
    """SQLite's clock in §1's timestamp format."""
    return conn.execute(f"SELECT {NOW}").fetchone()[0]


# ------------------------------------------------------------- queries the agents share (§2.1, §2.3, §2.4)

# A posting's state when it reappears after expiring, by its verdict (§2.3).
UNEXPIRED = {None: "discovered", "blocked": "rejected", "skip": "rejected",
             "apply": "triaged", "consider": "triaged"}
URL_START = ("http://", "https://")                  # a seed line's careers URL (§1)
PENDING = ("queued", "running", "needs_input")       # a job still to finish, so nothing enqueues a second (§2.1)
TRIAGE_FAILURES = 2                                    # failed triage jobs after which none is enqueued (§2.1)
CHECK_FAILURES = 2                                     # failed checks of one triage after which none is enqueued (§2.4)
CHECKED_VERDICTS = ("apply", "consider")               # the model verdicts the evidence check reads (§2.4)
QUEUE_STATES = ("triaged", "queued", "tailored")      # the states a posting waiting for the user can be in (§2.5)
MISMATCH_FLAG = "verdict_score_mismatch"            # triage's flag for a verdict and a score that disagree (§2.4)
CHECK_LOWERED_FLAG = "check_lowered_verdict"        # the check lowered a queued or tailored posting's verdict (§2.4)
ELIGIBILITY_FLAG = "eligibility_to_check"           # a required eligibility part not met (§2.4)
# How gate 1's rationales start, one per rule, so a reader can tell its decisions apart (§2.4, §5).
GATE_1_RATIONALES = {"hard_stop": "hard stop: ", "outside_us": "outside the US: ", "short_term": "short-term role: ",
                     "off_target": "off-target title: ",
                     "not_engineering": "Skip: the title names no engineering or research work.",
                     "off_field": "outside your field: "}


def gate_1_decided(row: dict) -> bool:
    """A verdict with no model behind it: a hard-stop block or a gate-1 skip (§5)."""
    return row["triage_verdict"] is not None and row["triage_model"] is None


def company_by_name(conn: sqlite3.Connection, name: str) -> dict | None:
    found = conn.execute("SELECT id FROM company WHERE user_id = 1 AND name = ? COLLATE NOCASE",
                         (name,)).fetchone()
    return get(conn, "company", found["id"]) if found else None


def company_by_slug(conn: sqlite3.Connection, ats: str, slug: str) -> dict | None:
    """Slugs match case-insensitively (§5)."""
    found = conn.execute("SELECT id FROM company WHERE user_id = 1 AND ats = ? AND ats_slug = ? COLLATE NOCASE"
                         " ORDER BY id LIMIT 1", (ats, slug)).fetchone()
    return get(conn, "company", found["id"]) if found else None


def posting_by_url(conn: sqlite3.Connection, url: str) -> dict | None:
    found = conn.execute("SELECT id FROM posting WHERE user_id = 1 AND url = ?", (url,)).fetchone()
    return get(conn, "posting", found["id"]) if found else None


def add_postings(conn: sqlite3.Connection, company_id: int, postings: list[dict], *, source: str) -> dict:
    """Write canonical postings: a new URL is inserted with jd_fetched_at and last_seen now; a
    known one gets last_seen only, and leaves `expired` by its verdict (§2.3). This is the unconditional
    write: nothing has judged the posting yet, and nothing here asks whether it should be kept.
    Returns {"new": [ids], "seen": count}."""
    new, seen, stamp = [], 0, now(conn)
    with transaction(conn):
        for p in postings:
            known = posting_by_url(conn, p["url"])
            if known is None:
                remote = None if p["remote"] is None else int(p["remote"])
                new.append(insert(conn, "posting", {
                    "company_id": company_id, "url": p["url"], "title": p["title"],
                    "location": p["location"], "remote": remote, "source": source,
                    "jd_text": p["jd"], "jd_html": p.get("jd_html"), "jd_fetched_at": stamp, "last_seen": stamp}))
                continue
            seen += 1
            fields = {"last_seen": stamp}
            if known["state"] == "expired":
                fields["state"] = UNEXPIRED[known["triage_verdict"]]
            update(conn, "posting", known["id"], fields)
    return {"new": new, "seen": seen}


def expire_missing(conn: sqlite3.Connection, board: str, urls: set[str]) -> int:
    """Expire the postings a board no longer lists, except applied ones. Every
    posting whose canonical URL is on that board, starting with `board` (the same
    ATS and slug), can expire by it, whichever company it is attached to. A board
    that returned nothing expires nothing (§2.3). Returns the count."""
    if not urls:
        return 0
    rows = conn.execute("SELECT id, url FROM posting p WHERE substr(url, 1, length(?)) = ?"
                        " AND state NOT IN ('applied', 'expired')", (board, board)).fetchall()
    expired = 0
    with transaction(conn):
        for r in rows:
            if r["url"] not in urls:
                update(conn, "posting", r["id"], {"state": "expired"})
                expired += 1
    return expired


def untriaged(conn: sqlite3.Connection, *, company_id: int | None = None, posting_id: int | None = None) -> list[int]:
    """`discovered` postings that need a triage_posting job: none pending,
    fewer than two failed and none dismissed (§2.1). Optionally only one
    company's or one posting."""
    where, args = ["p.state = 'discovered'"], []
    if company_id is not None:
        where.append("p.company_id = ?")
        args.append(company_id)
    if posting_id is not None:
        where.append("p.id = ?")
        args.append(posting_id)
    jobs_for = ("FROM job j WHERE j.kind = 'triage_posting' "
                "AND json_extract(j.payload, '$.posting_id') = p.id")
    rows = conn.execute(
        f"""SELECT p.id FROM posting p
            WHERE {' AND '.join(where)}
              AND NOT EXISTS (SELECT 1 {jobs_for} AND j.state IN ({', '.join('?' * len(PENDING))}))
              AND (SELECT count(*) {jobs_for} AND j.state = 'failed') < ?
              AND NOT EXISTS (SELECT 1 {jobs_for} AND j.state = 'dismissed')
            ORDER BY p.id""", [*args, *PENDING, TRIAGE_FAILURES])
    return [r["id"] for r in rows]


def overridden(conn: sqlite3.Connection, posting_id: int) -> bool:
    """Did the posting's latest triage_posting job carry skip_gate_1 (§2.4, Overriding a false block)?"""
    row = conn.execute("""SELECT json_extract(payload, '$.skip_gate_1') FROM job WHERE kind = 'triage_posting'
                          AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC LIMIT 1""",
                       (posting_id,)).fetchone()
    return bool(row and row[0])


def triage_payloads(conn: sqlite3.Connection, **scope) -> list[dict]:
    """A triage_posting payload per untriaged posting, each inheriting
    skip_gate_1 from that posting's latest triage_posting job, so a re-enqueue
    from state never undoes an override (§2.3, §2.4)."""
    return [{"posting_id": posting_id, **({"skip_gate_1": True} if overridden(conn, posting_id) else {})}
            for posting_id in untriaged(conn, **scope)]


def checks_given_up(conn: sqlite3.Connection, posting_id: int, triage_at: str) -> bool:
    """Among the checks of a posting's current triage: one pending, two failed or one dismissed, so no other is
    enqueued (§2.1, §2.4)."""
    states = [r[0] for r in conn.execute(
        """SELECT state FROM job WHERE kind = 'check_evidence' AND json_extract(payload, '$.posting_id') = ?
           AND json_extract(payload, '$.triage_at') = ?""", (posting_id, triage_at))]
    return (any(s in PENDING for s in states) or states.count("failed") >= CHECK_FAILURES or "dismissed" in states)


def seed_companies(conn: sqlite3.Connection, path: str | Path, *, errors: list | None = None) -> list[int]:
    """Insert each name in the seed list not already in `company`, compared
    case-insensitively, and return the ids inserted (§1). A line may end with a
    URL, its careers_url, which also fills in an existing company that has none.
    A line that can't be read (a URL with no name before it, or a URL with no host)
    is skipped and appended to `errors` as {line, text, error}."""
    entries = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(None, 1)
        if line.startswith(URL_START):
            problem = "a URL with no name before it"
        elif len(parts) == 2 and parts[1].startswith(URL_START):
            problem = None if urlsplit(parts[1]).hostname else "a URL with no host"
            entry = (parts[0], parts[1])
        else:
            problem, entry = None, (line, None)
        if problem:
            if errors is not None:
                errors.append({"line": number, "text": line, "error": problem})
            continue
        entries.append(entry)
    inserted = []
    with transaction(conn):
        for name, url in entries:
            cur = conn.execute("INSERT INTO company (name, careers_url) VALUES (?, ?) ON CONFLICT DO NOTHING",
                               (name, url))
            if cur.rowcount:
                inserted.append(cur.lastrowid)
            elif url is not None:
                conn.execute("UPDATE company SET careers_url = ? WHERE user_id = 1 AND name = ? COLLATE NOCASE"
                             " AND careers_url IS NULL", (url, name))
    return inserted


def resolve_from_links(conn: sqlite3.Connection) -> list[int]:
    """PUBLIC RELEASE ONLY, standing in for discovery (§2.2), which is not published yet: an active company with no
    board whose careers_url is itself a board's address (ats.recognize reads it) gets that board, resolution_method
    `manual`. A board another company already holds is left alone. Returns the ids resolved."""
    from jobagent import ats                         # httpx and the adapters stay out of every other read

    resolved = []
    with transaction(conn):
        for row in conn.execute("SELECT id, careers_url FROM company WHERE status = 'active' AND ats_slug IS NULL"
                                " AND careers_url IS NOT NULL ORDER BY id").fetchall():
            found = ats.recognize(row["careers_url"])
            if found is None or found[0] not in ats.ADAPTERS or company_by_slug(conn, found[0], found[1]):
                continue
            update(conn, "company", row["id"], {"ats": found[0], "ats_slug": found[1], "resolution_method": "manual",
                                                "resolved_at": STAMP})
            resolved.append(row["id"])
    return resolved


def empty_boards(conn: sqlite3.Connection, streak: int) -> list[dict]:
    """The empty-board alarm (§5; an empty result is a state to explain): every active company whose board has
    returned nothing, or failed, on `streak` days or more."""
    return [dict(r) for r in conn.execute(
        """SELECT id AS company_id, name, ats, ats_slug AS slug, empty_streak FROM company
           WHERE status = 'active' AND ats_slug IS NOT NULL AND empty_streak >= ? ORDER BY id""", (streak,))]


def postings(conn: sqlite3.Connection) -> list[dict]:
    """Every posting with its company's name, best fit first, then the ones with no score, by id: what the command
    line lists."""
    rows = conn.execute("""SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id
                           ORDER BY p.triage_score IS NULL, p.triage_score DESC, p.id""")
    return [decode("posting", r) for r in rows]
