"""
Schema, connection, migrations, transactions, row access and seeding.
Implements docs/architecture.md §1, and the queries the agents share: postings
written and expired as §2.3 says, successors from state (§2.1, §2.2), and the
natural-key lookups of §2.2 and §5. Also the API's read queries: the posting
list, the §2.5 queue, the tiles and the alarms of §5.

The schema is written out as SQL, one migration per entry in MIGRATIONS, so it
reads the way the database stores it. tests/test_architecture.py holds it to
both §1 blocks: every table, column, type, default, CHECK, key and index.
"""

import contextvars
import datetime as dt
import difflib
import json
import math
import re
import sqlite3
import statistics
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from jobagent import roles, search_index
from jobagent.verify import plain, scorecard

ROOT = Path(__file__).resolve().parents[2]            # the repository root; launchd starts in / (§1)
DEFAULT_PATH = ROOT / "data" / "pipeline.db"
DEFAULT_SEED_PATH = ROOT / "data" / "companies.txt"

NOW = "(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
# A value for update(): the UPDATE's own clock, NOW in its SQL. SQLite reads 'now' once per statement, and an
# AFTER trigger runs inside it, so a column set to STAMP and state_changed_at set by the trigger always agree (§1).
STAMP = object()

# The archive's cutoff (§1, migration 17): what existed when Robin asked for it. A posting whose last
# change of state, else its first sighting, is before it, and that isn't applied, was archived.
ARCHIVE_CUTOFF = "2026-11-05T03:27:00Z"
LEAD = "p.copy_of IS NULL"                           # a posting that is no copy (issue 194): every table shows a group's lead only (§5)
LIVE = f"p.archived_at IS NULL AND {LEAD}"           # not archived and no copy: everything but Show archived reads only these (§5)
ARCHIVED = "p.archived_at IS NOT NULL"
BROWSER_FILLED = "json_extract(a.answers, '$.browser.filled_at')"   # a form filled in his browser (issue 1011)
# A job naming an archived posting, for a query over job: nothing runs or alarms for one (§2.1, §5).
ARCHIVED_JOB = ("EXISTS (SELECT 1 FROM posting ap WHERE ap.id = json_extract(job.payload, '$.posting_id')"
                " AND ap.archived_at IS NOT NULL)")

# A later run of a job's own work (issue 2074, §5, failed_jobs), for a query over job: `l`, of the same kind and, for
# most kinds, the same posting. A form's texts are a job each, so a later draft of another question is not this one's
# run again, while one of the whole form is, and any later run reads the form a read couldn't; a review of the fixes
# alone is no whole review; and the kinds that name no posting are told apart by their company, their link or their poll.
_NO_POSTING = "('poll_all', 'check_open', 'discover_company', 'research_company')"
_SAME_POSTING = """json_extract(l.payload, '$.posting_id') = json_extract(job.payload, '$.posting_id')
  AND CASE job.kind
    WHEN 'tailor_answer' THEN json_extract(l.payload, '$.application_id') IS json_extract(job.payload, '$.application_id')
      AND (IFNULL(json_extract(job.payload, '$.draft'), 'read') NOT IN ('due', 'again', 'one')
           OR json_extract(l.payload, '$.draft') IN ('due', 'again')
           OR (json_extract(job.payload, '$.draft') = 'one' AND json_extract(l.payload, '$.draft') = 'one'
               AND json_extract(l.payload, '$.key') IS json_extract(job.payload, '$.key')
               AND json_extract(l.payload, '$.keys') IS json_extract(job.payload, '$.keys')))
    WHEN 'review_resume' THEN IFNULL(json_extract(l.payload, '$.fixes_only'), 0) <= IFNULL(json_extract(job.payload, '$.fixes_only'), 0)
    ELSE 1 END"""
_SAME_OTHER = """CASE job.kind
    WHEN 'poll_all' THEN CASE WHEN json_extract(job.payload, '$.yc_boards') IS NULL THEN json_extract(l.payload, '$.yc_boards') IS NULL
      ELSE json_extract(l.payload, '$.poll_job_id') > json_extract(job.payload, '$.poll_job_id') END
    WHEN 'check_open' THEN 1
    WHEN 'discover_company' THEN json_extract(l.payload, '$.name') = json_extract(job.payload, '$.name') COLLATE NOCASE
    WHEN 'research_company' THEN json_extract(l.payload, '$.company_id') = json_extract(job.payload, '$.company_id')
      AND (json_extract(job.payload, '$.then') IS NULL OR json_extract(l.payload, '$.then.payload.application_id')
                                                          IS json_extract(job.payload, '$.then.payload.application_id'))
    WHEN 'ingest_url' THEN json_extract(l.payload, '$.url') = json_extract(job.payload, '$.url')
    ELSE 0 END"""
_LATER_WITH = f"""FROM job l INDEXED BY job_posting WHERE job.kind NOT IN {_NO_POSTING} AND l.id > job.id AND l.kind = job.kind
  AND {_SAME_POSTING}"""
_LATER_WITHOUT = f"""FROM job l WHERE (job.kind IN {_NO_POSTING} OR json_extract(job.payload, '$.posting_id') IS NULL)
  AND l.id > job.id AND l.kind = job.kind AND {_SAME_OTHER}"""
# The draft a failed site read was holding up (its `then`), made by a later draft of the whole form: another read had made
# the company's research fresh, so Draft again queued the draft itself (research.ahead; issue 2146).
_LATER_DRAFT = """FROM job l INDEXED BY job_posting WHERE job.kind = 'research_company'
  AND json_extract(job.payload, '$.then.kind') = 'tailor_answer' AND l.id > job.id AND l.kind = 'tailor_answer'
  AND json_extract(l.payload, '$.posting_id') = json_extract(job.payload, '$.then.payload.posting_id')
  AND json_extract(l.payload, '$.application_id') = json_extract(job.payload, '$.then.payload.application_id')
  AND json_extract(l.payload, '$.draft') IN ('due', 'again')"""
# It ended, whichever way but dismissed: what stands is that run's end, not this one's failure.
_ENDED = "(l.state = 'needs_input' OR (l.state IN ('done', 'failed') AND l.finished_at >= job.finished_at))"
REPLACED_JOB = (f"(EXISTS (SELECT 1 {_LATER_WITH} AND {_ENDED}) OR EXISTS (SELECT 1 {_LATER_WITHOUT} AND {_ENDED})"
                f" OR EXISTS (SELECT 1 {_LATER_DRAFT} AND {_ENDED}))")

# The morning call (#155, §1, §5): one per page, set by hand. The first three are how a sent page went out, as it was
# tailored, after Revise with the review's fixes, or after his own changes with no review fix; dropped is a page he
# chose not to send, with one of DROP_REASONS: the role on a closer read, the page itself, the posting closed, other.
MORNING_CALLS = ("as_is", "review_fix", "own_change", "dropped")
SENT_CALLS = MORNING_CALLS[:3]
DROP_REASONS = ("role", "page", "closed", "other")
REVIEW_SCOPES = ("page", "bank", "fix")              # review_item.scope's CHECK (§1): a page's item, a bank bullet's, a proposed fix's
_SCOPES_SQL = ", ".join(f"'{scope}'" for scope in REVIEW_SCOPES)

ADD_COLUMN = re.compile(r"^\s*ALTER TABLE (\w+) ADD COLUMN (\w+)\b", re.I)


def run_statement(conn: sqlite3.Connection, statement: str) -> None:
    """One migration statement; an ADD COLUMN whose column the table already holds is skipped, so a migration run again
    over its own work changes nothing (§1). A callable is a fill written in Python, run on the connection, and safe to
    run again over its own work."""
    if callable(statement):
        statement(conn)
        return
    if (m := ADD_COLUMN.match(statement)) and m[2] in {r[1] for r in conn.execute(f"PRAGMA table_info({m[1]})")}:
        return
    conn.execute(statement)


# Migration 29's job columns, named in its copy, so that run again over a table with a column added since (migration
# 43's claimed_by) it still copies every row; the later migration adds the column back (§1).
JOB_29 = ("id, user_id, kind, payload, priority, parent_job_id, state, created_at, started_at, finished_at, result, "
          "error, attempts, max_attempts, run_after, connection_deferred_at, overnight, cancel_requested_at")
# Migration 48's: migration 29's and migration 43's claimed_by (§1).
JOB_48 = JOB_29 + ", claimed_by"
# Migration 70's, every column of `batch` and `batch_request` (§1, issue 2077).
BATCH_70 = "id, user_id, api_id, night_of, size, sent_at, ended_at, state, lead, canceled_at"
REQUEST_70 = ("id, user_id, job_id, night_of, request_key, seq, prompt, prompt_hash, model, input_hash, effort, thinking, "
              "schema_hash, max_tokens, reserve, params, state, outcome, batch_id, llm_call_id, reply, stored_at, delivered, "
              "block, answered_at")

def _place_sql() -> str:
    """Where a posting is applied to, as posting_funnel holds it (issue 1828): the ATS its form link, else its own link,
    names, for the plain Greenhouse, Lever and Ashby links SQL can read as ats.recognize does; for any other a JSON array
    of both links and the company, which _site reads. A change here needs a new index."""
    def named(link: str) -> str:
        green, lever, ashby = f"substr({link}, 34)", f"substr({link}, 23)", f"substr({link}, 26)"
        board = " AND ".join(("{0} GLOB '[A-Za-z0-9]*'", "{0} NOT GLOB '*[^A-Za-z0-9_./-]*'", "{0} NOT GLOB '*/*/*'"))
        return (f"WHEN substr({link}, 1, 33) = 'https://job-boards.greenhouse.io/' AND {green} GLOB '[A-Za-z0-9]*/jobs/[0-9]*'"
                f" AND {green} NOT GLOB '*[^A-Za-z0-9_/-]*' AND {green} NOT GLOB '*/*/*/*' AND {green} NOT GLOB '*/jobs/*[^0-9]*'"
                f" AND lower(substr({green}, 1, 6)) != 'embed/' THEN 'greenhouse'"
                f" WHEN substr({link}, 1, 22) = 'https://jobs.lever.co/' AND {board.format(lever)} THEN 'lever'"
                f" WHEN substr({link}, 1, 25) = 'https://jobs.ashbyhq.com/' AND {board.format(ashby)} THEN 'ashby'")
    rest = "json_array(apply_url, url, company_id)"
    return (f"CAST(CASE {named('apply_url')} WHEN IFNULL(apply_url, '') != '' THEN {rest}"
            f" {named('url')} ELSE {rest} END AS TEXT)")


_PLACE = _place_sql()
# Ends a subquery that a GROUP BY reads: never flattened, so its expressions come from its index. Grouped where they are
# read, SQLite works them out again from the row, and pages through every posting's text (issue 1828).
_APART = "LIMIT -1"


# Which of gate 1's rules skipped a posting, by its rationale's start, as posting_kinds holds it (issue 1828): the rule's
# name, a field skip's with its family's label after a colon; NULL for a posting it didn't skip. Its words are
# GATE_1_RATIONALES', held to them by tests/test_insights_reads.py: a change to those needs a new index.
_GATE_1_RULE = ("CASE WHEN triage_model IS NULL AND triage_verdict = 'skip' THEN CASE"
                " WHEN substr(triage_rationale, 1, 23) = 'requires US citizenship' THEN 'citizenship'"
                " WHEN substr(triage_rationale, 1, 16) = 'outside the US: ' THEN 'outside_us'"
                " WHEN substr(triage_rationale, 1, 17) = 'short-term role: ' THEN 'short_term'"
                " WHEN substr(triage_rationale, 1, 18) = 'off-target title: ' THEN 'off_target'"
                " WHEN substr(triage_rationale, 1, 54) = 'Skip: the title names no engineering or research work.'"
                " THEN 'not_engineering'"
                " WHEN substr(triage_rationale, 1, 20) = 'outside your field: ' THEN 'off_field:' ||"
                " substr(triage_rationale, 21, instr(substr(triage_rationale, 21) || ': ', ': ') - 1) END END")


# One tuple of statements per migration; MIGRATIONS[n] takes user_version n to n + 1.
# Statements run one at a time: executescript would commit the open transaction.
MIGRATIONS = [
    (
        """CREATE TABLE company (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            name               TEXT NOT NULL,
            domain             TEXT,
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
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            company_id         INTEGER REFERENCES company(id),
            url                TEXT NOT NULL,
            title              TEXT,
            location           TEXT,
            remote             INTEGER CHECK (remote IN (0, 1)),
            source             TEXT NOT NULL CHECK (source IN ('poll', 'discovery', 'manual')),
            jd_text            TEXT,
            jd_fetched_at      TEXT,
            first_seen         TEXT NOT NULL DEFAULT {NOW},
            last_seen          TEXT NOT NULL DEFAULT {NOW},
            triage_verdict     TEXT CHECK (triage_verdict IN ('apply', 'consider', 'skip', 'blocked')),
            triage_score       INTEGER CHECK (triage_score BETWEEN 0 AND 100),
            variant            TEXT,
            triage_flags       TEXT NOT NULL DEFAULT '[]',
            triage_rationale   TEXT,
            triage_fields      TEXT NOT NULL DEFAULT '{{}}',
            triage_model       TEXT,
            triage_prompt_hash TEXT,
            triage_at          TEXT,
            state              TEXT NOT NULL DEFAULT 'discovered'
                                   CHECK (state IN ('discovered', 'triaged', 'queued', 'tailored',
                                                    'applied', 'rejected', 'expired')),
            UNIQUE (user_id, url)
        ) STRICT""",
        """CREATE TABLE application (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            posting_id         INTEGER REFERENCES posting(id),
            resume_path        TEXT,
            cover_letter_path  TEXT,
            tailor_model       TEXT,
            tailor_prompt_hash TEXT,
            answers            TEXT NOT NULL DEFAULT '{}',
            screenshot_path    TEXT,
            review             TEXT NOT NULL DEFAULT '{}',
            review_score       REAL,
            review_verdict     TEXT,
            review_model       TEXT,
            review_prompt_hash TEXT,
            submitted_at       TEXT,
            submit_mode        TEXT CHECK (submit_mode IN ('auto', 'parked')),
            outcome            TEXT NOT NULL DEFAULT 'pending'
                                   CHECK (outcome IN ('pending', 'screen', 'onsite', 'offer', 'rejected'))
        ) STRICT""",
        f"""CREATE TABLE job (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'tailor_resume', 'review_resume',
                                                   'tailor_answer', 'tailor_cover_letter',
                                                   'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3
        ) STRICT""",
        """CREATE TABLE answer_bank (
            id                  INTEGER PRIMARY KEY,
            user_id             INTEGER NOT NULL DEFAULT 1,
            question_normalized TEXT,
            answer_text         TEXT,
            char_limit          INTEGER,
            posting_id_origin   INTEGER REFERENCES posting(id),
            times_used          INTEGER NOT NULL DEFAULT 0,
            last_used           TEXT,
            model               TEXT,
            prompt_hash         TEXT
        ) STRICT""",
        f"""CREATE TABLE llm_call (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            job_id             INTEGER REFERENCES job(id),
            prompt             TEXT NOT NULL,
            prompt_hash        TEXT NOT NULL,
            model              TEXT NOT NULL,
            tokens_in          INTEGER,
            tokens_out         INTEGER,
            created_at         TEXT NOT NULL DEFAULT {NOW}
        ) STRICT""",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
        "CREATE INDEX posting_company ON posting (company_id)",
    ),
    (
        "ALTER TABLE job ADD COLUMN run_after TEXT",      # when a retried job may be claimed (§2.1)
    ),
    (
        # one board belongs to one company; NULL slugs repeat freely (§1)
        "CREATE UNIQUE INDEX company_slug ON company (user_id, ats, ats_slug COLLATE NOCASE)",
    ),
    (
        "ALTER TABLE llm_call ADD COLUMN input_hash TEXT",  # the filled prompt, so a verdict traces to its ledger (§1, §3)
    ),
    (
        # job.state gains dismissed: an enum change is a table rebuild, done the §1 way (migrate turns
        # foreign keys off and runs foreign_key_check). Columns keep their order, so SELECT * copies them.
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'tailor_resume', 'review_resume',
                                                   'tailor_answer', 'tailor_cover_letter',
                                                   'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT
        ) STRICT""",
        "INSERT INTO job_new SELECT * FROM job",
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
    ),
    (
        # Step 5d (§1): how Python scored a triage and which candidate block it read; a call's cache
        # counts and dollars, tokens_in becoming plain input; the deferral reason names the cost ceiling.
        "ALTER TABLE posting ADD COLUMN triage_scoring TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE posting ADD COLUMN triage_block_hash TEXT",
        "ALTER TABLE llm_call ADD COLUMN cache_read_tokens INTEGER",
        "ALTER TABLE llm_call ADD COLUMN cache_write_tokens INTEGER",
        "ALTER TABLE llm_call ADD COLUMN cost REAL",
        """UPDATE job SET result = json_set(result, '$.reason', 'daily_cost_ceiling')
           WHERE state = 'queued' AND json_extract(result, '$.reason') = 'daily_token_ceiling'""",
    ),
    (
        # Step 5e (§1): what the evidence check writes, and job.kind gains check_evidence, rebuilt
        # the enum-change way as migration 5 did, every row and reference kept.
        "ALTER TABLE posting ADD COLUMN evidence_fields TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE posting ADD COLUMN evidence_scoring TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE posting ADD COLUMN evidence_model TEXT",
        "ALTER TABLE posting ADD COLUMN evidence_prompt_hash TEXT",
        "ALTER TABLE posting ADD COLUMN evidence_at TEXT",
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'tailor_answer', 'tailor_cover_letter',
                                                   'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT
        ) STRICT""",
        "INSERT INTO job_new SELECT * FROM job",
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
    ),
    (
        # Waves (§1): company.wave, NULL on every existing row, and each queued background triage
        # and check moved to its posting's place with no wave (§2.1, Priority), so the first poll
        # after it never waits behind them: -1000 fresh (polled, first_seen under 48 hours), else -2000.
        "ALTER TABLE company ADD COLUMN wave INTEGER CHECK (wave BETWEEN 1 AND 999)",
        """UPDATE job SET priority = IFNULL((
               SELECT CASE WHEN p.source = 'poll'
                                AND p.first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-48 hours')
                           THEN -1000 ELSE -2000 END
               FROM posting p WHERE p.id = json_extract(job.payload, '$.posting_id')), -2000)
           WHERE state = 'queued' AND kind IN ('triage_posting', 'check_evidence') AND priority < 10""",
    ),
    (
        # Revise on demand (§1, §2.6): job.kind gains revise_resume, rebuilt the enum-change way, every row and reference kept.
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'revise_resume', 'tailor_answer',
                                                   'tailor_cover_letter', 'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT
        ) STRICT""",
        "INSERT INTO job_new SELECT * FROM job",
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
    ),
    (
        # Knobs (§1, §3): the effort a call sent, and the part of its cache writes written at the 1-hour rate.
        "ALTER TABLE llm_call ADD COLUMN effort TEXT",
        "ALTER TABLE llm_call ADD COLUMN cache_write_1h_tokens INTEGER",
    ),
    (
        # The backlog (§1, §2.1): job.state gains held, rebuilt the enum-change way, every row and reference kept.
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'revise_resume', 'tailor_answer',
                                                   'tailor_cover_letter', 'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed', 'held')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT
        ) STRICT""",
        "INSERT INTO job_new SELECT * FROM job",
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
    ),
    (
        # A timed-out request may have been billed (§1, §2.1): the most it could have cost, which the day's spend counts.
        "ALTER TABLE llm_call ADD COLUMN timeout_cost REAL",
    ),
    (
        # The connection_errors alarm (§1, §2.1, §5): when a job first deferred on the connection, kept across its claims.
        "ALTER TABLE job ADD COLUMN connection_deferred_at TEXT",
    ),
    (
        # One requirement list per posting (§1, §2.6): triage's items, text and section only, eligibility rows left out.
        "ALTER TABLE posting ADD COLUMN requirement_list TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE posting ADD COLUMN requirement_list_model TEXT",
        "ALTER TABLE posting ADD COLUMN requirement_list_prompt_hash TEXT",
        """UPDATE posting SET requirement_list = (
               SELECT json_group_array(json_object('text', json_extract(r.value, '$.text'), 'section', json_extract(r.value, '$.section')))
               FROM json_each(posting.triage_fields, '$.requirements') r WHERE json_extract(r.value, '$.kind') <> 'eligibility')
           WHERE json_type(triage_fields, '$.requirements') = 'array'""",
    ),
    (
        # The posting's last change of state (§1, UI 1): set by its trigger, whoever writes state.
        "ALTER TABLE posting ADD COLUMN state_changed_at TEXT",
        f"""CREATE TRIGGER posting_state_changed AFTER UPDATE OF state ON posting
           WHEN NEW.state IS NOT OLD.state
           BEGIN UPDATE posting SET state_changed_at = {NOW} WHERE id = NEW.id; END""",
    ),
    (
        # An application sent by hand (§1, §5): submit_mode gains manual, rebuilt the enum-change way, every row kept.
        """CREATE TABLE application_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            posting_id         INTEGER REFERENCES posting(id),
            resume_path        TEXT,
            cover_letter_path  TEXT,
            tailor_model       TEXT,
            tailor_prompt_hash TEXT,
            answers            TEXT NOT NULL DEFAULT '{}',
            screenshot_path    TEXT,
            review             TEXT NOT NULL DEFAULT '{}',
            review_score       REAL,
            review_verdict     TEXT,
            review_model       TEXT,
            review_prompt_hash TEXT,
            submitted_at       TEXT,
            submit_mode        TEXT CHECK (submit_mode IN ('auto', 'parked', 'manual')),
            outcome            TEXT NOT NULL DEFAULT 'pending'
                                   CHECK (outcome IN ('pending', 'screen', 'onsite', 'offer', 'rejected'))
        ) STRICT""",
        "INSERT INTO application_new SELECT * FROM application",
        "DROP TABLE application",
        "ALTER TABLE application_new RENAME TO application",
    ),
    (
        # The archive (§1, §2.1): every posting not applied that existed at the cutoff, its state and triage
        # kept, and its queued, held and parked jobs dismissed, their results kept with archived: true. A
        # running job is left alone; the claim dismisses any job naming an archived posting (§2.1).
        "ALTER TABLE posting ADD COLUMN archived_at TEXT",
        f"""UPDATE posting SET archived_at = {NOW}
           WHERE state != 'applied' AND COALESCE(state_changed_at, first_seen) < '{ARCHIVE_CUTOFF}'""",
        # The mark lands on every job: a missing result reads as {}, and one that isn't an object is kept under result.
        f"""UPDATE job SET state = 'dismissed', finished_at = {NOW},
               result = json_set(CASE WHEN json_type(COALESCE(result, '{{}}')) = 'object' THEN COALESCE(result, '{{}}')
                                      ELSE json_object('result', json(result)) END, '$.archived', json('true'))
           WHERE state IN ('queued', 'held', 'needs_input')
             AND json_extract(payload, '$.posting_id') IN (SELECT id FROM posting WHERE archived_at IS NOT NULL)""",
    ),
    (
        # The overnight pipeline (§2.1, Overnight): a Tonight job, and the night a call was charged to.
        "ALTER TABLE job ADD COLUMN overnight INTEGER NOT NULL DEFAULT 0 CHECK (overnight IN (0, 1))",
        "ALTER TABLE llm_call ADD COLUMN night_of TEXT",
    ),
    (
        # Application notes (§1, §5, build 6c): Robin's notes on an application, a deleted one kept with deleted_at,
        # and one row per status change with the day it happened. No existing row changes; nothing is backfilled.
        f"""CREATE TABLE application_note (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            application_id     INTEGER NOT NULL REFERENCES application(id),
            text               TEXT NOT NULL,
            created_at         TEXT NOT NULL DEFAULT {NOW},
            edited_at          TEXT,
            deleted_at         TEXT
        ) STRICT""",
        "CREATE INDEX application_note_app ON application_note (application_id)",
        f"""CREATE TABLE application_outcome (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            application_id     INTEGER NOT NULL REFERENCES application(id),
            outcome            TEXT NOT NULL CHECK (outcome IN ('pending', 'screen', 'onsite', 'offer', 'rejected')),
            changed_at         TEXT NOT NULL,
            created_at         TEXT NOT NULL DEFAULT {NOW}
        ) STRICT""",
        "CREATE INDEX application_outcome_app ON application_outcome (application_id)",
    ),
    (
        # The review's call log (§1, §2.6, build 7.1): one row per item a review call answered, with its quote,
        # and the thinking mode each call sent (§3). No existing row changes; nothing is backfilled.
        "ALTER TABLE llm_call ADD COLUMN thinking TEXT",
        "ALTER TABLE llm_call ADD COLUMN schema_hash TEXT",
        f"""CREATE TABLE review_item (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            llm_call_id        INTEGER NOT NULL REFERENCES llm_call(id),
            scope              TEXT NOT NULL CHECK (scope IN ({_SCOPES_SQL})),
            application_id     INTEGER REFERENCES application(id),
            posting_id         INTEGER REFERENCES posting(id),
            page_hash          TEXT,
            factor             TEXT NOT NULL,
            item_key           TEXT,
            item_hash          TEXT,
            vote               INTEGER NOT NULL DEFAULT 1,
            answer             TEXT,
            quote              TEXT,
            quote_verified     INTEGER CHECK (quote_verified IN (0, 1)),
            reason             TEXT,
            bullet_id          TEXT,
            model              TEXT NOT NULL,
            prompt_hash        TEXT NOT NULL,
            created_at         TEXT NOT NULL DEFAULT {NOW}
        ) STRICT""",
        "CREATE INDEX review_item_call ON review_item (llm_call_id)",
        "CREATE INDEX review_item_item ON review_item (item_hash, factor)",
    ),
    # 21: owed_step, a data step still owed; its data step rescores every review stored before the checks in code (DATA_STEPS, §1)
    (
        f"""CREATE TABLE IF NOT EXISTS owed_step (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            name               TEXT    NOT NULL,
            why                TEXT    NOT NULL,
            created_at         TEXT    NOT NULL DEFAULT {NOW},
            UNIQUE (user_id, name)
        ) STRICT""",
    ),
    # 22: requirement extraction (build 7.5, §1, §2.6): where a posting's list came from, the extraction's view (lines, votes,
    # escalations, flags), the list it replaced, and the posting's HTML as its ATS gave it, stored only (§2.3)
    (
        "ALTER TABLE posting ADD COLUMN jd_html TEXT",
        "ALTER TABLE posting ADD COLUMN requirement_list_source TEXT CHECK (requirement_list_source IN ('triage', 'prompt', 'extractor'))",
        "ALTER TABLE posting ADD COLUMN requirement_extraction TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE posting ADD COLUMN requirement_list_previous TEXT NOT NULL DEFAULT '[]'",
        """UPDATE posting SET requirement_list_source = CASE WHEN requirement_list_model IS NOT NULL THEN 'prompt'
                                                            WHEN requirement_list <> '[]' THEN 'triage' END""",
    ),
    # 23: knockouts (build 7.6, §1, §2.6): a posting's hard minimums the record certainly fails, found before tailoring
    (
        "ALTER TABLE posting ADD COLUMN knockout TEXT NOT NULL DEFAULT '{}'",
    ),
    # 24: cancelling a job (#23, §1, §2.1): when you asked a running job to stop
    (
        "ALTER TABLE job ADD COLUMN cancel_requested_at TEXT",
    ),
    # 25: form questions (Robin, Nov 12; §1, §2.6, §2.7): the application's form as read, and the drafts written for it
    (
        "ALTER TABLE application ADD COLUMN form TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE application ADD COLUMN form_drafts TEXT NOT NULL DEFAULT '{}'",
    ),
    # 26: no schema change; its data step makes every stored skip by score with no scored row a consider (§1, §2.4)
    (),
    # 27: the Nightly switch (#67, §1, §2.1): on or off, its window's local hours, its budget, the night whose run it queued
    (
        f"""CREATE TABLE IF NOT EXISTS nightly (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            enabled            INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
            starts             TEXT    NOT NULL,
            ends               TEXT    NOT NULL,
            budget             REAL,
            queued_night       TEXT,
            updated_at         TEXT    NOT NULL DEFAULT {NOW},
            UNIQUE (user_id)
        ) STRICT""",
    ),
    # 28: the application link (#70, §1, §2.7): the posting's Greenhouse form when its own link points elsewhere, and where
    # it came from
    (
        "ALTER TABLE posting ADD COLUMN apply_url TEXT",
        "ALTER TABLE posting ADD COLUMN apply_url_source TEXT CHECK (apply_url_source IN ('link', 'embed', 'board', 'pasted'))",
    ),
    # 29: overnight batches (#97, §1, §2.1, §3): job.state gains waiting, rebuilt the enum-change way, every row and
    # reference kept; each batch sent, each request an overnight call stored for one, and the batch a call's row came from
    (
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url',
                                                   'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'revise_resume', 'tailor_answer',
                                                   'tailor_cover_letter', 'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed', 'held', 'waiting')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT,
            connection_deferred_at TEXT,
            overnight          INTEGER NOT NULL DEFAULT 0 CHECK (overnight IN (0, 1)),
            cancel_requested_at TEXT
        ) STRICT""",
        f"INSERT INTO job_new ({JOB_29}) SELECT {JOB_29} FROM job",   # named: run again over a later table, it still runs
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
        """CREATE TABLE IF NOT EXISTS batch (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            api_id             TEXT    NOT NULL,
            night_of           TEXT    NOT NULL,
            size               INTEGER NOT NULL,
            sent_at            TEXT    NOT NULL,
            ended_at           TEXT,
            state              TEXT    NOT NULL DEFAULT 'sent' CHECK (state IN ('sent', 'ended', 'canceled'))
        ) STRICT""",
        "ALTER TABLE llm_call ADD COLUMN batch_id INTEGER REFERENCES batch(id)",
        """CREATE TABLE IF NOT EXISTS batch_request (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            job_id             INTEGER NOT NULL REFERENCES job(id),
            night_of           TEXT    NOT NULL,
            request_key        TEXT    NOT NULL,
            seq                INTEGER NOT NULL DEFAULT 1,
            prompt             TEXT    NOT NULL,
            prompt_hash        TEXT    NOT NULL,
            model              TEXT    NOT NULL,
            input_hash         TEXT,
            effort             TEXT,
            thinking           TEXT,
            schema_hash        TEXT,
            max_tokens         INTEGER NOT NULL,
            reserve            REAL    NOT NULL,
            params             TEXT    NOT NULL DEFAULT '{}',
            state              TEXT    NOT NULL DEFAULT 'pending'
                                   CHECK (state IN ('pending', 'sent', 'done', 'standard', 'used', 'dropped')),
            outcome            TEXT    CHECK (outcome IN ('succeeded', 'errored', 'expired', 'canceled')),
            batch_id           INTEGER REFERENCES batch(id),
            llm_call_id        INTEGER REFERENCES llm_call(id),
            reply              TEXT    NOT NULL DEFAULT '{}',
            stored_at          TEXT    NOT NULL,
            delivered          TEXT
        ) STRICT""",
        "CREATE INDEX IF NOT EXISTS batch_request_job ON batch_request (job_id, state)",
    ),
    # 30: each call's thinking tokens (#132, §1, §3): the part of tokens_out the usage says was thinking, NULL where it said none
    (
        "ALTER TABLE llm_call ADD COLUMN thinking_tokens INTEGER",
    ),
    # 31: a batch's lead and its cancel (#139, §1, §2.1): the shared cached block a lead batch warms, when a batch was
    # canceled, and on each request its cached block's key (an hour's block only) and when its reply came in
    (
        "ALTER TABLE batch ADD COLUMN lead TEXT",
        "ALTER TABLE batch ADD COLUMN canceled_at TEXT",
        "ALTER TABLE batch_request ADD COLUMN block TEXT",
        "ALTER TABLE batch_request ADD COLUMN answered_at TEXT",
    ),
    # 32: the poller's mark (issue 171, §1, §2.3): waiting for a posting a poll or a discovery stored under
    # policy.poll_triage false, gated once gate 1 has read it; NULL for every other posting. A marked posting is
    # triaged only when you ask, whatever the knob later says
    (
        "ALTER TABLE posting ADD COLUMN poll_gate TEXT CHECK (poll_gate IN ('waiting', 'gated'))",
    ),
    # 33: the morning call (#155, §1, §5): how each page went out, or why it was dropped, set by hand
    (
        f"ALTER TABLE application ADD COLUMN morning_call TEXT CHECK (morning_call IN ({', '.join(repr(c) for c in MORNING_CALLS)}))",
        f"ALTER TABLE application ADD COLUMN drop_reason TEXT CHECK (drop_reason IN ({', '.join(repr(r) for r in DROP_REASONS)}))",
        "ALTER TABLE application ADD COLUMN drop_note TEXT",
        "ALTER TABLE application ADD COLUMN morning_call_at TEXT",
    ),
    # 34: Settings (issue 178, §1, §6, §7): each policy knob the console set, laid over the profile's, and each change
    (
        f"""CREATE TABLE IF NOT EXISTS setting (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            knob               TEXT    NOT NULL,
            value              TEXT    NOT NULL,
            updated_at         TEXT    NOT NULL DEFAULT {NOW},
            UNIQUE (user_id, knob)
        ) STRICT""",
        f"""CREATE TABLE IF NOT EXISTS setting_change (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            knob               TEXT    NOT NULL,
            action             TEXT    NOT NULL CHECK (action IN ('set', 'reset')),
            old                TEXT    NOT NULL,
            new                TEXT    NOT NULL,
            changed_at         TEXT    NOT NULL DEFAULT {NOW}
        ) STRICT""",
    ),
    # 35: an archived YC company (issue 180, §1, §2.3): set while its YC jobs page lists no jobs, so it raises no alarm
    # and isn't counted; still polled, and cleared the night a job appears
    (
        "ALTER TABLE company ADD COLUMN archived_at TEXT",
    ),
    # 36: role kinds and triage groups (issue 193, §1, §2.4): each posting's group and kind, read from its title in
    # Python (roles.py), set on every insert and filled here for every posting already stored
    (
        f"ALTER TABLE posting ADD COLUMN role_group TEXT CHECK (role_group IN ({', '.join(repr(g) for g in roles.ROLE_GROUPS)}))",
        f"ALTER TABLE posting ADD COLUMN role_kind TEXT CHECK (role_kind IN ({', '.join(repr(k) for k in roles.ROLE_KINDS)}))",
        lambda conn: fill_roles(conn),
    ),
    # 37: one job at several locations is one row (issue 194, §1, §2.3): a copy holds its group's lead, the lowest id;
    # NULL on every other posting, every existing row included until cli fold-copies folds it
    (
        "ALTER TABLE posting ADD COLUMN copy_of INTEGER REFERENCES posting(id)",
        "CREATE INDEX IF NOT EXISTS posting_copy ON posting (copy_of)",
    ),
    # 38: the gateway's own cost (issue 233, §1, §3): a decision call's dollars as Vercel's AI Gateway reported them, kept
    # left out of the public code: the working candidate's own material
    (
        "ALTER TABLE llm_call ADD COLUMN gateway_cost REAL",
    ),
    # 39: brought back by hand (issue 237, §1, §2.5): when Robin last brought the posting back from the archive, so no
    # company's pick archives it again; the mark a triage's payload carried before it (`kept`) copied here, at the
    # earliest such triage's created_at
    (
        "ALTER TABLE posting ADD COLUMN kept_at TEXT",
        """UPDATE posting SET kept_at = (
             SELECT MIN(j.created_at) FROM job j WHERE j.kind = 'triage_posting'
               AND json_extract(j.payload, '$.posting_id') = posting.id AND json_type(j.payload, '$.kept') = 'true')
           WHERE kept_at IS NULL AND id IN (
             SELECT json_extract(payload, '$.posting_id') FROM job WHERE kind = 'triage_posting'
               AND json_type(payload, '$.kept') = 'true')""",
    ),
    # 40: a company named from a link's slug reads as words (issue 295, §1, §2.3): data only, every company name holding
    # a percent escape decoded, unless another company already holds the decoded name
    (
        lambda conn: decode_company_names(conn),
    ),
    # 41: the console's reads (issue 309, §1, §5): a batch call's requests by the call they answered, so Activity's
    # night counts the replies paid for and never used without reading each request's params and reply; the calls by
    # the night they were charged to; and the postings by state, so the backlog, the queue and the night's ready
    # postings find theirs without paging through every posting's text
    (
        "CREATE INDEX IF NOT EXISTS batch_request_call ON batch_request (llm_call_id, state, delivered)",
        "CREATE INDEX IF NOT EXISTS llm_call_night ON llm_call (night_of)",
        "CREATE INDEX IF NOT EXISTS posting_state ON posting (state, archived_at, copy_of)",
    ),
    # 42: career-site searches (issue 373, §1, §2.3): each company's search links as Robin gave them, with his filters,
    # an empty list on every existing row; a company with searches is polled from them
    (
        "ALTER TABLE company ADD COLUMN searches TEXT NOT NULL DEFAULT '[]'",
    ),
    # 43: the worker that claimed a job (issue 376, §1, §2.1, Lanes): main, fetch or triage-<n>, so a triage slot's start
    # recovers only its own running jobs
    (
        "ALTER TABLE job ADD COLUMN claimed_by TEXT",
    ),
    # 44: undo (issue 453, §1, §5): the state a Skip found, which Restore returns the posting to, cleared by the trigger
    # once the posting leaves rejected; and what a record of sending changed, which undoing it puts back; NULL and {} on
    # every existing row
    (
        "ALTER TABLE posting ADD COLUMN skipped_from TEXT CHECK (skipped_from IN ('triaged', 'queued', 'tailored'))",
        """CREATE TRIGGER IF NOT EXISTS posting_skip_cleared AFTER UPDATE OF state ON posting
           WHEN NEW.state != 'rejected' AND NEW.skipped_from IS NOT NULL
           BEGIN UPDATE posting SET skipped_from = NULL WHERE id = NEW.id; END""",
        "ALTER TABLE application ADD COLUMN sent_record TEXT NOT NULL DEFAULT '{}'",
    ),
    # 45: the You page (issue 454, §1, §5): each other wording a saved answer was confirmed for, by one click, and each
    # "This is wrong" note, shown in Watch until he clears it; both empty on an existing database
    (
        f"""CREATE TABLE IF NOT EXISTS answer_wording (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            answer_id          INTEGER NOT NULL REFERENCES answer_bank(id),
            wording            TEXT    NOT NULL,
            wording_normalized TEXT    NOT NULL,
            created_at         TEXT    NOT NULL DEFAULT {NOW},
            UNIQUE (user_id, wording_normalized)
        ) STRICT""",
        f"""CREATE TABLE IF NOT EXISTS wrong_note (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            item               TEXT    NOT NULL,
            note               TEXT    NOT NULL,
            created_at         TEXT    NOT NULL DEFAULT {NOW},
            cleared_at         TEXT
        ) STRICT""",
    ),
    # 46: read notifications (issue 456, §1, §5; decision 22 of the console's plan): each notification he has read, by
    # its id, so the phone and the laptop agree; the notifications themselves are derived, never stored; empty on an
    # existing database
    (
        f"""CREATE TABLE IF NOT EXISTS notification_read (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            notification       TEXT    NOT NULL,
            read_at            TEXT    NOT NULL DEFAULT {NOW},
            UNIQUE (user_id, notification)
        ) STRICT""",
    ),
    # 47: the posting's sections (issue 708, §1, §2.6, The form questions): its blocks as Jev labelled them and each
    # section joined from them, for the answer writer; {} on every existing row until it is read
    (
        "ALTER TABLE posting ADD COLUMN sections TEXT NOT NULL DEFAULT '{}'",
    ),
    # 48: company research (issue 710, §1, §2.1, §2.6, The form questions: company research): job.kind gains
    # research_company, rebuilt the enum-change way, every row and reference kept; the company's research and YC's own
    # block about it, {} on every existing row; and each page of its own site the research read, or he pasted
    (
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url', 'research_company',
                                                   'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'revise_resume', 'tailor_answer',
                                                   'tailor_cover_letter', 'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed', 'held', 'waiting')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT,
            connection_deferred_at TEXT,
            overnight          INTEGER NOT NULL DEFAULT 0 CHECK (overnight IN (0, 1)),
            cancel_requested_at TEXT,
            claimed_by         TEXT
        ) STRICT""",
        f"INSERT INTO job_new ({JOB_48}) SELECT {JOB_48} FROM job",   # named, as migration 29's copy is
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
        "ALTER TABLE company ADD COLUMN research TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE company ADD COLUMN about TEXT NOT NULL DEFAULT '{}'",
        f"""CREATE TABLE IF NOT EXISTS company_page (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            company_id         INTEGER NOT NULL REFERENCES company(id),
            url                TEXT    NOT NULL,
            source             TEXT    NOT NULL CHECK (source IN ('site', 'pasted')),
            status             INTEGER,
            text               TEXT    NOT NULL DEFAULT '',
            text_hash          TEXT    NOT NULL,
            words              INTEGER NOT NULL DEFAULT 0,
            fetched_at         TEXT    NOT NULL DEFAULT {NOW}
        ) STRICT""",
        "CREATE INDEX IF NOT EXISTS company_page_company ON company_page (company_id)",
    ),
    # 49: the role's work (issue 742, §1, §2.6, The form questions: the role's work): the posting's work lines as Jev
    # ranked them, each line's evidence and the company's field, reused by every draft; {} on every existing row
    (
        "ALTER TABLE posting ADD COLUMN work TEXT NOT NULL DEFAULT '{}'",
    ),
    # 50: notes on a posting (issue 699, §1, §5; Robin, Nov 28): his own notes on a posting, shaped as application_note,
    # a deleted one kept with deleted_at; a note is never activity and changes no state; empty on an existing database
    (
        f"""CREATE TABLE IF NOT EXISTS posting_note (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            posting_id         INTEGER NOT NULL REFERENCES posting(id),
            text               TEXT NOT NULL,
            created_at         TEXT NOT NULL DEFAULT {NOW},
            edited_at          TEXT,
            deleted_at         TEXT
        ) STRICT""",
        "CREATE INDEX IF NOT EXISTS posting_note_posting ON posting_note (posting_id)",
    ),
    # 51: the list's narrow copy of each posting (issue 659, §1, §5): an index holding every posting column the Postings
    # list's filters, counts and sorts read (_LEAN), so its one pass over every posting reads the index and never pages
    # through a posting's jd_text and jd_html to reach them; changes no row
    (
        "CREATE INDEX IF NOT EXISTS posting_lean ON posting (copy_of, archived_at, state, triage_verdict, triage_score,"
        " triage_model, source, company_id, first_seen, triage_at, evidence_at, state_changed_at, title, triage_flags,"
        " triage_rationale, triage_fields, triage_scoring)",
    ),
    # 52: whether a call's reply was one its caller could use (issue 890, §1, §3): 1 for a reply that ended end_turn and
    # passed its schema (a decision call's, read as a decision), 0 for one that came back and didn't, NULL with no reply
    # and on every row before it; the bench's first paid run of a prompt reads it (§2.6)
    (
        "ALTER TABLE llm_call ADD COLUMN answered INTEGER",
    ),
    # 53: is it still open (issue 1278, §1, §2.1, §2.3): job.kind gains check_open, rebuilt the enum-change way, every
    # row and reference kept; and each posting's last open check, its result, when it was found closed and its unknowns
    # in a row, NULL and 0 on every existing row
    (
        f"""CREATE TABLE job_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            kind               TEXT NOT NULL
                                   CHECK (kind IN ('poll_all', 'discover_company', 'ingest_url', 'research_company',
                                                   'check_open', 'triage_posting', 'check_evidence', 'tailor_resume',
                                                   'review_resume', 'revise_resume', 'tailor_answer',
                                                   'tailor_cover_letter', 'fill_application')),
            payload            TEXT NOT NULL DEFAULT '{{}}',
            priority           INTEGER NOT NULL DEFAULT 0,
            parent_job_id      INTEGER REFERENCES job(id),
            state              TEXT NOT NULL DEFAULT 'queued'
                                   CHECK (state IN ('queued', 'running', 'done', 'failed', 'needs_input',
                                                    'dismissed', 'held', 'waiting')),
            created_at         TEXT NOT NULL DEFAULT {NOW},
            started_at         TEXT,
            finished_at        TEXT,
            result             TEXT NOT NULL DEFAULT '{{}}',
            error              TEXT,
            attempts           INTEGER NOT NULL DEFAULT 0,
            max_attempts       INTEGER NOT NULL DEFAULT 3,
            run_after          TEXT,
            connection_deferred_at TEXT,
            overnight          INTEGER NOT NULL DEFAULT 0 CHECK (overnight IN (0, 1)),
            cancel_requested_at TEXT,
            claimed_by         TEXT
        ) STRICT""",
        f"INSERT INTO job_new ({JOB_48}) SELECT {JOB_48} FROM job",   # named, as migration 48's copy is
        "DROP TABLE job",
        "ALTER TABLE job_new RENAME TO job",
        "CREATE INDEX job_claim ON job (state, priority DESC, created_at)",
        "ALTER TABLE posting ADD COLUMN open_checked_at TEXT",
        "ALTER TABLE posting ADD COLUMN open_result TEXT CHECK (open_result IN ('open', 'closed', 'unknown'))",
        "ALTER TABLE posting ADD COLUMN closed_at TEXT",
        "ALTER TABLE posting ADD COLUMN open_unknowns INTEGER NOT NULL DEFAULT 0",
    ),
    # 54: the board's own published date (issue 1376, §1, §2.3): an ISO date where Greenhouse, Lever or Ashby gives one,
    # written at discovery and on each poll that gives one; NULL on every existing row until its next poll
    (
        "ALTER TABLE posting ADD COLUMN published TEXT",
    ),
    # 55: the deadline read (issue 1377, §1, §2.3, The deadline): the last day to apply, an ISO date, where it came
    # from, and the read that found it, its lines, their probabilities, the model and the prompt's hash; NULL, NULL and
    # {} on every existing row, each read by the next open check's read or `cli deadlines --read`
    (
        "ALTER TABLE posting ADD COLUMN deadline TEXT",
        "ALTER TABLE posting ADD COLUMN deadline_source TEXT CHECK (deadline_source IN ('ats', 'description'))",
        "ALTER TABLE posting ADD COLUMN deadline_read TEXT NOT NULL DEFAULT '{}'",
    ),
    # 56: the console's slow pages (issue 1389, §1, §5): indexes only, no row changed; a job by its posting, so a page's
    # rows read their own jobs; a job by its creation, by its claimer, kind, start and finish, and by its finish,
    # Activity's night, workers and recent jobs; a posting by its closing, Activity's closed overnight, and by its verdict
    # and archive, the night's full archives by company; an application by its posting, Tonight's close calls. None
    # leads with job.kind or posting.archived_at, so a read of a kind's jobs in some states still seeks job_claim, and
    # of the live postings posting_state
    (
        "CREATE INDEX IF NOT EXISTS job_posting ON job (json_extract(payload, '$.posting_id'))",
        "CREATE INDEX IF NOT EXISTS job_created ON job (created_at)",
        "CREATE INDEX IF NOT EXISTS job_moved ON job (claimed_by, kind, started_at, finished_at)",
        "CREATE INDEX IF NOT EXISTS job_finished ON job (finished_at)",
        "CREATE INDEX IF NOT EXISTS posting_closed ON posting (closed_at)",
        "CREATE INDEX IF NOT EXISTS posting_untriaged ON posting (triage_verdict, archived_at)",
        "CREATE INDEX IF NOT EXISTS application_posting ON application (posting_id)",
    ),
    # 57: the title read (issue 1691, §1, §2.4): Jev's answers to the registry's title questions, kept on the posting so
    # a later triage asks them once; NULL on every existing row, and until a triage under policy.title_read writes it
    (
        "ALTER TABLE posting ADD COLUMN title_read TEXT",
    ),
    # 58: the text of overnight calls already answered (issue 1777, §1, §2.1): no schema; its data step empties the
    # finished requests' params once a dated backup holding them is off the server, owed until then (DATA_STEPS)
    (),
    # 59: what the notifications and the search read (issue 1823, §1, §5): indexes only, no row changed. Of `job`, the
    # night's polls, their YC batches, the runs YC stopped and the form fills done, each a partial index of those rows
    # alone; each posting's company and title by its id, and what a search shows of an application. Each statement that
    # reads one names it (INDEXED BY) and writes the index's own WHERE, or SQLite would not take it
    (
        "CREATE INDEX IF NOT EXISTS job_poll ON job (state, finished_at, id, started_at)"
        " WHERE kind = 'poll_all' AND json_extract(payload, '$.yc_boards') IS NULL",
        "CREATE INDEX IF NOT EXISTS job_poll_batch ON job (json_extract(payload, '$.poll_job_id')) WHERE kind = 'poll_all'",
        "CREATE INDEX IF NOT EXISTS job_yc_stop ON job (state)"
        " WHERE kind IN ('poll_all', 'discover_company', 'ingest_url', 'triage_posting') AND"
        " (json_extract(result, '$.yc_stop') IS NOT NULL OR json_extract(result, '$.detail.yc_stop') IS NOT NULL)",
        "CREATE INDEX IF NOT EXISTS job_filled ON job (finished_at) WHERE kind = 'fill_application' AND state = 'done'",
        "CREATE INDEX IF NOT EXISTS posting_search ON posting (id, company_id, title)",
        "CREATE INDEX IF NOT EXISTS application_search ON application (posting_id, submitted_at, submit_mode, outcome,"
        " review_score)",
    ),
    # 60: what the Postings list, Triage all and an opened posting read (issue 1826, §1, §5): indexes only, no row changed.
    # posting_listed and posting_listed_archived hold a live or an archived lead as the list's filters, counts and sorts
    # read it (_list_lean), a triage's JSON as the few values they take from it: `->>`, never json_extract, which SQLite
    # 3.45.1, the server's, doesn't answer from an index. The triages done and the checks they led to, for a triage's
    # estimate, and a job's calls, whose WHERE only a read of some jobs' calls says (_BY_JOB)
    (
        *(f"CREATE INDEX IF NOT EXISTS {name} ON posting (IFNULL(triage_verdict IN ('skip', 'blocked'), 0),"
          " id, state, triage_verdict, triage_score, source, company_id, first_seen,"
          " archived_at, copy_of, title, triage_flags, (triage_model IS NOT NULL), (evidence_at IS NOT NULL),"
          " json_type(triage_fields, '$.requirements'), CASE WHEN triage_model IS NOT NULL THEN"
          " triage_fields ->> '$.location_fit' WHEN triage_verdict IS NOT NULL AND"
          " substr(triage_rationale, 1, 16) = 'outside the US: ' THEN 'outside_us' END,"
          " CASE WHEN triage_model IS NOT NULL AND triage_verdict = 'skip' THEN"
          " IFNULL(triage_scoring ->> '$.verdict.reason' = 'score' AND triage_score >= 45, 0) ELSE 0 END,"
          " max(first_seen, IFNULL(triage_at, ''), IFNULL(evidence_at, ''), IFNULL(state_changed_at, '')))"
          f" WHERE copy_of IS NULL AND archived_at IS {kept}"
          for name, kept in (("posting_listed", "NULL"), ("posting_listed_archived", "NOT NULL"))),
        "CREATE INDEX IF NOT EXISTS job_triaged ON job (finished_at, id, started_at)"
        " WHERE kind = 'triage_posting' AND state = 'done'",
        "CREATE INDEX IF NOT EXISTS job_check_of ON job (parent_job_id, started_at, finished_at)"
        " WHERE kind = 'check_evidence' AND parent_job_id IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS llm_call_job ON llm_call (job_id) WHERE job_id > 0",
    ),
    # 61: an application's workspace reads only what it shows (issue 1827, §1, §5): indexes only, no row changed. All but
    # posting_brief, which a read seeks by id, are partial, each holding the rows one read is about, so SQLite takes one
    # only for a read that says its WHERE; the reads name theirs (INDEXED BY) where SQLite would choose a wider one. An
    # expression a read takes from its index is cast: SQLite 3.45, the server's, never takes a bare json_extract from one
    (
        "CREATE INDEX IF NOT EXISTS posting_brief ON posting (id, company_id, title, variant, triage_flags, archived_at)",
        "CREATE INDEX IF NOT EXISTS posting_own ON posting (state, triage_verdict, skipped_from)"
        " WHERE archived_at IS NULL AND copy_of IS NULL AND (source = 'manual' OR kept_at IS NOT NULL)",
        "CREATE INDEX IF NOT EXISTS posting_places ON posting (state, archived_at, copy_of, triage_verdict, triage_score,"
        " triage_model, evidence_at, company_id, variant, title, location, first_seen,"
        " CAST(json_extract(triage_fields, '$.location_fit') AS TEXT), json_type(triage_fields, '$.requirements'))"
        " WHERE archived_at IS NULL AND copy_of IS NULL AND state IN ('triaged', 'queued', 'tailored')",
        "CREATE INDEX IF NOT EXISTS application_sent ON application (submitted_at, outcome, posting_id)"
        " WHERE submitted_at IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS application_asking ON application (posting_id) WHERE submitted_at IS NULL"
        " AND ((json_type(answers, '$.unconfirmed') = 'object' AND json_extract(answers, '$.unconfirmed.answered') IS NULL)"
        " OR (json_extract(answers, '$.browser.token') IS NOT NULL AND json_extract(answers, '$.browser.ended') IS NULL))",
        "CREATE INDEX IF NOT EXISTS job_application ON job"
        " (COALESCE(CASE WHEN json_valid(payload) THEN json_extract(payload, '$.application_id') END,"
        " CASE WHEN json_valid(result) THEN json_extract(result, '$.application_id') END))"
        " WHERE COALESCE(CASE WHEN json_valid(payload) THEN json_extract(payload, '$.application_id') END,"
        " CASE WHEN json_valid(result) THEN json_extract(result, '$.application_id') END) IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS job_fills ON job (CAST(json_extract(payload, '$.posting_id') AS INTEGER), id)"
        " WHERE kind = 'fill_application'",
        "CREATE INDEX IF NOT EXISTS job_submits ON job (json_extract(payload, '$.application_id'), id)"
        " WHERE kind = 'fill_application' AND json_type(payload, '$.submit') = 'true'",
        "CREATE INDEX IF NOT EXISTS job_revises ON job (json_extract(payload, '$.posting_id'), id)"
        " WHERE kind = 'revise_resume'",
        "CREATE INDEX IF NOT EXISTS job_stopped ON job (kind, id)"
        " WHERE json_valid(payload) AND json_type(payload, '$.stops') = 'array'",
        "CREATE INDEX IF NOT EXISTS llm_call_job ON llm_call (job_id) WHERE job_id > 0",
    ),
    # 62: the Applications page read a page at a time (issue 1817, §1, §5): an index only, no row changed; an
    # application's short columns and what says an unsent one may be filled (FILLED_MAYBE), so finding, counting and
    # ordering them never reads their answers and reviews (their postings are named from 59's posting_search)
    (
        "CREATE INDEX IF NOT EXISTS application_short ON application (submitted_at, outcome, posting_id, submit_mode,"
        " json_extract(answers, '$.browser.token'), json_type(answers, '$.unconfirmed'))",
    ),
    # 63: Insights reads only what it counts (issue 1828, §1, §5): indexes only, no row changed. A posting as the funnel
    # groups it, its links kept as the site they name (_place_sql), a link only where SQL can't tell; a live lead as the
    # Stats view counts it, a gate 1 skip kept as its rule (_GATE_1_RULE); the triages the model read, by when; an
    # application's page, send, outcome and call; the tailors done, with the posting and the page each landed; and the
    # calls by when, with what a spend sums. `->>`, never json_extract, as migration 60's
    (
        f"CREATE INDEX IF NOT EXISTS posting_funnel ON posting (id, archived_at, copy_of, triage_verdict, variant, source,"
        f" first_seen, triage_at, {_PLACE})",
        "CREATE INDEX IF NOT EXISTS posting_kinds ON posting (role_kind, role_group, triage_verdict, state, source,"
        f" archived_at, copy_of, (triage_model IS NOT NULL), typeof(jd_fetched_at), {_GATE_1_RULE})"
        " WHERE archived_at IS NULL AND copy_of IS NULL",
        "CREATE INDEX IF NOT EXISTS posting_read ON posting (triage_at) WHERE triage_model IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS application_pages ON application (posting_id, (resume_path IS NOT NULL), submitted_at,"
        " outcome, morning_call, drop_reason)",
        "CREATE INDEX IF NOT EXISTS job_tailored ON job (finished_at, (payload ->> '$.posting_id'),"
        " CASE WHEN json_valid(result) AND result ->> '$.skipped' IS NULL THEN result ->> '$.application_id' END)"
        " WHERE kind = 'tailor_resume' AND state = 'done'",
        "CREATE INDEX IF NOT EXISTS job_fetches ON job (CAST(payload ->> '$.posting_id' AS INTEGER)) WHERE kind = 'ingest_url'",
        "CREATE INDEX IF NOT EXISTS llm_call_spent ON llm_call (created_at, job_id, prompt, cost, timeout_cost, night_of)",
    ),
    # 64: what every page refreshes (issue 1822, §1, §5): indexes only, no row changed; each holds the columns one read of
    # GET /api/activity, /api/stats or /api/nightly asks, and with a WHERE only the rows it counts, so the read opens none
    # of the rows it doesn't show and never a posting's long texts. A JSON value is held as ->> gives it: the server's
    # SQLite, 3.45.1, answers no json_extract from an index. docs/decisions/issue-1822.md names each one's read.
    # The queue's places, his own and the open applications are read from 61's indexes, the saved links from 63's job_fetches
    (
        """CREATE INDEX IF NOT EXISTS job_checks ON job (CAST(payload ->> '$.posting_id' AS INTEGER),
           payload ->> '$.triage_at', state, result ->> '$.skipped') WHERE kind = 'check_evidence'""",
        "CREATE INDEX IF NOT EXISTS job_overnight ON job (started_at) WHERE overnight = 1",
        "CREATE INDEX IF NOT EXISTS job_running ON job (claimed_by, kind, started_at) WHERE state = 'running'",
        """CREATE INDEX IF NOT EXISTS job_triages ON job (created_at, state,
           CAST(payload ->> '$.posting_id' AS INTEGER)) WHERE kind = 'triage_posting'""",
        """CREATE INDEX IF NOT EXISTS job_triage_starts ON job (started_at, CAST(payload ->> '$.posting_id' AS INTEGER))
           WHERE kind = 'triage_posting' AND started_at IS NOT NULL""",
        """CREATE INDEX IF NOT EXISTS job_last ON job (claimed_by, kind,
           max(IFNULL(started_at, ''), IFNULL(finished_at, '')))""",
        "CREATE INDEX IF NOT EXISTS application_unsent ON application (posting_id) WHERE submitted_at IS NULL",
        "CREATE INDEX IF NOT EXISTS llm_call_day ON llm_call (night_of, created_at)",
        "CREATE INDEX IF NOT EXISTS llm_call_triage ON llm_call (job_id) WHERE prompt = 'triage'",
        """CREATE INDEX IF NOT EXISTS llm_call_costed ON llm_call (prompt, id, cost, created_at)
           WHERE job_id IS NOT NULL AND cost > 0""",
        """CREATE INDEX IF NOT EXISTS llm_call_triages ON llm_call (prompt, created_at)
           WHERE prompt IN ('triage', 'evidence_check') AND job_id IS NOT NULL""",
        """CREATE INDEX IF NOT EXISTS posting_by_id ON posting (id, company_id, variant, source, kept_at, archived_at,
           copy_of)""",
        """CREATE INDEX IF NOT EXISTS posting_us ON posting (first_seen)
           WHERE json_extract(triage_fields, '$.location_fit') IN ('us', 'unclear') AND state != 'expired'
           AND archived_at IS NULL AND copy_of IS NULL""",
        """CREATE INDEX IF NOT EXISTS posting_unsure ON posting (title_read ->> '$.at', source, kept_at)
           WHERE state = 'discovered' AND triage_verdict IS NULL AND archived_at IS NULL AND copy_of IS NULL
           AND json_extract(title_read, '$.unsure') IS NOT NULL""",
        """CREATE INDEX IF NOT EXISTS posting_waiting ON posting (company_id, source, kept_at, poll_gate, jd_fetched_at)
           WHERE state = 'discovered' AND triage_verdict IS NULL AND archived_at IS NULL AND copy_of IS NULL""",
        """CREATE INDEX IF NOT EXISTS posting_unread ON posting (archived_at, company_id, source, kept_at, triage_rationale)
           WHERE triage_verdict IS NULL AND archived_at IS NOT NULL""",
        "CREATE INDEX IF NOT EXISTS posting_closings ON posting (closed_at, state) WHERE closed_at IS NOT NULL",
    ),
    # 65: what the queue, the alarms and the estimates read (issue 1824, §1, §5): indexes only, no row changed. A page's
    # application as a queue row shows it, its review's computed parts and never its reply; the jobs that made, reviewed
    # or revised a page, with what a row says of each; the done jobs of each paid kind and the Asks for fixes, by finish;
    # the Asks' calls; and the few rows an alarm names. Each statement that reads one names it (INDEXED BY) and writes
    # its WHERE. docs/decisions/issue-1824.md names each one's read
    (
        """CREATE INDEX IF NOT EXISTS application_latest ON application (posting_id, id, resume_path, review_score,
           review_verdict, CAST(json_object('engine', review -> '$.computed.engine',
           'borderline', review -> '$.computed.borderline', 'pessimistic', review -> '$.computed.pessimistic',
           'optimistic', review -> '$.computed.optimistic', 'reading', review -> '$.computed.reading',
           'core_mode', review -> '$.computed.core_mode', 'verdict', review -> '$.computed.verdict',
           'park_rule', review -> '$.computed.park_rule', 'uncovered_core', review -> '$.computed.uncovered_core',
           'unscored', review -> '$.computed.unscored',
           'deductions', review -> '$.computed.readings.score.deductions') AS TEXT)) WHERE id > 0""",
        """CREATE INDEX IF NOT EXISTS job_newest ON job (payload ->> '$.posting_id', kind, id, state, overnight,
           payload ->> '$.fixes_only', CASE WHEN kind = 'revise_resume' THEN result ->> '$.reason' END,
           CASE WHEN kind = 'tailor_resume' THEN result ->> '$.unexpected_stop' END)
           WHERE kind IN ('review_resume', 'revise_resume', 'tailor_resume')""",
        """CREATE INDEX IF NOT EXISTS job_paid ON job (kind, finished_at, id, started_at, payload ->> '$.fixes_only')
           WHERE state = 'done' AND kind IN ('check_evidence', 'tailor_resume', 'review_resume', 'revise_resume',
           'tailor_answer', 'tailor_cover_letter', 'fill_application')""",
        """CREATE INDEX IF NOT EXISTS job_asks ON job (finished_at, id, started_at)
           WHERE kind = 'review_resume' AND state = 'done' AND IFNULL(payload ->> '$.fixes_only', 0)""",
        "CREATE INDEX IF NOT EXISTS job_failed ON job (finished_at, id) WHERE state = 'failed'",
        """CREATE INDEX IF NOT EXISTS llm_call_asks ON llm_call (created_at, id, cost, batch_id, timeout_cost)
           WHERE prompt = 'review_fixes'""",
        """CREATE INDEX IF NOT EXISTS posting_unknown ON posting (open_unknowns, state, company_id, title, url,
           open_checked_at) WHERE open_unknowns > 0 AND archived_at IS NULL""",
        "CREATE INDEX IF NOT EXISTS company_streak ON company (empty_streak, status, ats_slug, archived_at)",
        "CREATE INDEX IF NOT EXISTS company_review ON company (name COLLATE NOCASE) WHERE status = 'needs_review'",
    ),
    # 66 (issue 1825, §1): what GET /api/tonight reads, each index named by its statement; no row changed.
    # posting_lane holds no long text, a model's rationale among it: SQLite reads the whole of an entry past a quarter
    # of a page each time a seek compares it.
    (
        """CREATE INDEX IF NOT EXISTS posting_close ON posting (json_type(triage_fields, '$.requirements'), triage_score,
           first_seen, company_id, title) WHERE archived_at IS NULL AND copy_of IS NULL AND state = 'triaged'
           AND triage_verdict = 'consider' AND source IS NOT 'manual' AND kept_at IS NULL""",
        """CREATE INDEX IF NOT EXISTS posting_lane ON posting (id, user_id, company_id, url, title, location, remote,
           source, jd_fetched_at, first_seen, last_seen, triage_verdict, triage_score, variant, triage_flags,
           CAST(CASE WHEN triage_model IS NULL THEN triage_rationale END AS TEXT), triage_model,
           triage_prompt_hash, triage_at, state, triage_block_hash, evidence_model, evidence_prompt_hash, evidence_at,
           requirement_list_model, requirement_list_prompt_hash, state_changed_at,
           archived_at, requirement_list_source, knockout, apply_url, apply_url_source, poll_gate, role_group, role_kind,
           copy_of, kept_at, skipped_from, open_checked_at, open_result, closed_at, open_unknowns, published, deadline,
           deadline_source, json_type(triage_fields, '$.requirements'),
           CAST(json_extract(triage_fields, '$.location_fit') AS TEXT)) WHERE archived_at IS NULL AND copy_of IS NULL
           AND (state IN ('triaged', 'queued', 'tailored') OR source = 'manual' OR kept_at IS NOT NULL)""",
        """CREATE INDEX IF NOT EXISTS posting_text ON posting (id) WHERE TRIM(COALESCE(jd_text, '')) <> ''""",
        "CREATE INDEX IF NOT EXISTS job_ended ON job (claimed_by, kind, finished_at)",
    ),
    # 67: the search index (issue 1916, §1, The search index): two FTS5 tables, the triggers that keep them, and the first
    # fill owed, which the API runs in small steps once it has started
    search_index.migration(),
    # 68: the search index's triggers made again (issue 1969): a value that isn't JSON no longer refuses its write. What
    # is indexed stays as it is, so no fill is owed
    search_index.made_again(),
    # 69: why a company's last search found no board, in words, and when (issue 2073, §1, §2.2): NULL on every row until
    # discovery gives up on it again, or he lets it go
    (
        "ALTER TABLE company ADD COLUMN review_reason TEXT",
        "ALTER TABLE company ADD COLUMN review_at TEXT",
    ),
    # 70: the day's batches (issue 2077, §1, §2.1): a job that is never to wait for one, `at_once`; a request and a batch
    # of the day, which name no night, so both tables are rebuilt with `night_of` free to be NULL; and when a job's first
    # request was stored, for the usual minutes GET /api/estimates gives, read without its reply
    (
        "ALTER TABLE job ADD COLUMN at_once INTEGER NOT NULL DEFAULT 0 CHECK (at_once IN (0, 1))",
        """CREATE TABLE batch_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            api_id             TEXT    NOT NULL,
            night_of           TEXT,
            size               INTEGER NOT NULL,
            sent_at            TEXT    NOT NULL,
            ended_at           TEXT,
            state              TEXT    NOT NULL DEFAULT 'sent' CHECK (state IN ('sent', 'ended', 'canceled')),
            lead               TEXT,
            canceled_at        TEXT
        ) STRICT""",
        f"INSERT INTO batch_new ({BATCH_70}) SELECT {BATCH_70} FROM batch",
        "DROP TABLE batch",
        "ALTER TABLE batch_new RENAME TO batch",
        """CREATE TABLE batch_request_new (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            job_id             INTEGER NOT NULL REFERENCES job(id),
            night_of           TEXT,
            request_key        TEXT    NOT NULL,
            seq                INTEGER NOT NULL DEFAULT 1,
            prompt             TEXT    NOT NULL,
            prompt_hash        TEXT    NOT NULL,
            model              TEXT    NOT NULL,
            input_hash         TEXT,
            effort             TEXT,
            thinking           TEXT,
            schema_hash        TEXT,
            max_tokens         INTEGER NOT NULL,
            reserve            REAL    NOT NULL,
            params             TEXT    NOT NULL DEFAULT '{}',
            state              TEXT    NOT NULL DEFAULT 'pending'
                                   CHECK (state IN ('pending', 'sent', 'done', 'standard', 'used', 'dropped')),
            outcome            TEXT    CHECK (outcome IN ('succeeded', 'errored', 'expired', 'canceled')),
            batch_id           INTEGER REFERENCES batch(id),
            llm_call_id        INTEGER REFERENCES llm_call(id),
            reply              TEXT    NOT NULL DEFAULT '{}',
            stored_at          TEXT    NOT NULL,
            delivered          TEXT,
            block              TEXT,
            answered_at        TEXT
        ) STRICT""",
        f"INSERT INTO batch_request_new ({REQUEST_70}) SELECT {REQUEST_70} FROM batch_request",
        "DROP TABLE batch_request",
        "ALTER TABLE batch_request_new RENAME TO batch_request",
        "CREATE INDEX batch_request_job ON batch_request (job_id, state)",
        "CREATE INDEX batch_request_call ON batch_request (llm_call_id, state, delivered)",
        "CREATE INDEX batch_request_stored ON batch_request (job_id, stored_at)",
    ),
    # 71: a company's no is `turned_down`, never `rejected`, the word for a posting set aside (issue 2515, §1): both tables
    # that hold an outcome rebuilt, each with its rows, dates, indexes and triggers
    (
        lambda conn: turn_down(conn, "application"),
        lambda conn: turn_down(conn, "application_outcome"),
    ),
    # 72: an outcome's note, who recorded it and when it was undone, and how an application was sent, when said (issue
    # 2516, §1); NULL on every row before it
    (
        "ALTER TABLE application_outcome ADD COLUMN note TEXT",
        "ALTER TABLE application_outcome ADD COLUMN logged_by TEXT CHECK (logged_by IN ('console', 'connector'))",
        "ALTER TABLE application_outcome ADD COLUMN undone_at TEXT",
        "ALTER TABLE application ADD COLUMN sent_via TEXT CHECK (sent_via IN ('direct', 'referral'))",
    ),
    # 73: each change the Claude connector made, with what it found and what it left, so its undo puts back exactly that
    # (issue 2517, §1)
    (
        f"""CREATE TABLE IF NOT EXISTS connector_write (
            id                 INTEGER PRIMARY KEY,
            user_id            INTEGER NOT NULL DEFAULT 1,
            tool               TEXT    NOT NULL CHECK (tool IN ('log_rejection', 'log_applied')),
            posting_id         INTEGER NOT NULL REFERENCES posting(id),
            application_id     INTEGER NOT NULL REFERENCES application(id),
            arguments          TEXT    NOT NULL DEFAULT '{{}}',
            before             TEXT    NOT NULL DEFAULT '{{}}',
            after              TEXT    NOT NULL DEFAULT '{{}}',
            created_at         TEXT    NOT NULL DEFAULT {NOW},
            undone_at          TEXT
        ) STRICT""",
    ),
]


def turn_down(conn: sqlite3.Connection, table: str) -> None:
    """Migration 71's rebuild of one table (§1, issue 2515), SQLite's documented way: the table as it stands with the
    outcome `rejected` named `turned_down` in its CHECK and its rows, every other value as it was, and the indexes and
    triggers the drop takes with it made again from their own words. Run again over its own work it changes nothing."""
    made = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
    new = made.replace("'offer', 'rejected')", "'offer', 'turned_down')")
    if new == made:
        return
    on_it = [r[0] for r in conn.execute("""SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger')
                                           AND sql IS NOT NULL ORDER BY type, rowid""", (table,))]
    columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    read = ["CASE outcome WHEN 'rejected' THEN 'turned_down' ELSE outcome END" if c == "outcome" else c for c in columns]
    conn.execute(re.sub(rf'^CREATE TABLE "?{table}"?', f"CREATE TABLE {table}_new", new))
    conn.execute(f"INSERT INTO {table}_new ({', '.join(columns)}) SELECT {', '.join(read)} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
    for statement in on_it:
        conn.execute(statement)


def decode_company_names(conn: sqlite3.Connection) -> dict:
    """Migration 40's fill (§1, issue 295): each company name holding a percent escape, as a link's slug named it,

left out of the public code: the working candidate's own material
"""
    decoded, left = [], []
    for r in conn.execute("SELECT id, name FROM company WHERE instr(name, '%') > 0 ORDER BY id").fetchall():
        name = unquote(r["name"])
        if name == r["name"]:
            continue                                   # a % that starts no escape, as in "100% Remote"
        holder = conn.execute("SELECT id FROM company WHERE user_id = 1 AND name = ? COLLATE NOCASE AND id != ?",
                              (name, r["id"])).fetchone()
        if holder is not None:
            print(f"migration 40: company {r['id']} {r['name']!r} left as it is: company {holder['id']} is already"
                  f" named {name!r}", flush=True)
            left.append((r["id"], holder["id"]))
            continue
        conn.execute("UPDATE company SET name = ? WHERE id = ?", (name, r["id"]))
        decoded.append(r["id"])
    return {"decoded": decoded, "left": left}


def fill_roles(conn: sqlite3.Connection) -> dict:
    """Every stored posting's role_group and role_kind read again from its title (roles.py, §2.4): migration 36's fill
    and cli recategorize's write. {read, changed}, how many postings it read and how many it changed."""
    rows = conn.execute("SELECT id, title, role_group, role_kind FROM posting ORDER BY id").fetchall()
    changed = [(new["role_group"], new["role_kind"], r["id"]) for r in rows
               if (new := roles.columns(r["title"])) != {"role_group": r["role_group"], "role_kind": r["role_kind"]}]
    conn.executemany("UPDATE posting SET role_group = ?, role_kind = ? WHERE id = ?", changed)
    return {"read": len(rows), "changed": len(changed)}

# Migrations with a Python data step: read with no write lock held, then written in the migration's one short
# transaction, which re-reads user_version first. MIGRATIONS[20] rescores older reviews (agents/review.py, §1, §2.6).
# DATA_STEPS names each migration's step; STEPS holds what each name does.
DATA_STEPS = {20: "rescore_reviews", 25: "no_scored_consider", 57: "empty_batch_text"}
MIGRATION_WAIT = 600                                 # seconds a start waits for another's migration or write to end (§1, issue 1558)
MIGRATION_TRY = 0.1                                  # seconds between its tries, as SQLite's own busy wait
OLDER_REVIEW = ("""SELECT 1 FROM application WHERE json_extract(review, '$.reply') IS NOT NULL
                   AND json_extract(review, '$.corrected') IS NULL AND json_extract(review, '$.unscored') IS NULL LIMIT 1""",
                """SELECT 1 FROM job WHERE result LIKE '%"reply"%' LIMIT 1""")



def _rescore_read(conn: sqlite3.Connection, *, pages=None, latex=None, checks=None) -> dict | None:
    """Migration 21's read: None, reading no input at all, when no older review exists (§1)."""
    if not any(conn.execute(sql).fetchone() for sql in OLDER_REVIEW):
        return None
    from jobagent.agents import review, tailor         # on use: only a database with an older review loads the checks
    return review.rescore_read(conn, pages=Path(pages or ROOT), latex=Path(latex or tailor.CONFIG / "latex"),
                               day=dt.date.today().isoformat(), checks=checks)


def _rescore_write(conn: sqlite3.Connection, plan: dict) -> int:
    from jobagent.agents import review
    return review.rescore_write(conn, plan) if plan["targets"] else 0   # none when the checks couldn't run: no row changes


def _rescore_said(plan: dict, wrote: int) -> str:
    return (f"{plan['rescored']} reviews rescored, {plan['unscored']} stored as unscored, {plan['sent']} left alone as sent, "
            f"{wrote} places written")


def _no_scored_read(conn: sqlite3.Connection, *, pages=None, latex=None, checks=None) -> dict | None:
    """Migration 26's read, with no model call: every model skip by score, its verdict recomputed from the stored
    reply as calibrate recomputes it; those with no scored row, now a consider (Robin, Nov 12, §2.4). None when
    there are none."""
    from jobagent.agents import triage                # triage imports db: here, on use
    found = []
    for r in conn.execute("""SELECT * FROM posting WHERE triage_model IS NOT NULL AND triage_verdict = 'skip'
                             AND json_extract(triage_scoring, '$.verdict.reason') = 'score' ORDER BY id"""):
        p = decode("posting", r)
        fields = p["triage_fields"] or {}
        if not fields.get("requirements") or "discipline" not in fields:
            continue
        rulings = (p["evidence_fields"] or {}).get("rulings", []) if p["evidence_at"] else None
        scored = triage.judged(fields, triage.scoring(
            fields, title=p["title"] or "", jd=p["jd_text"] or "", facts=triage.kept_facts(p["triage_scoring"]),
            rulings=rulings, projects=triage.kept_projects(p["triage_scoring"])))
        if scored["scored_rows"] or scored["verdict"]["reason"] != "no_scored":
            continue
        verdict = scored["verdict"]["verdict"]
        columns = {"triage_verdict": verdict, "triage_score": scored["score"], "triage_scoring": scored,
                   "triage_flags": triage.rechecked_flags(p["triage_flags"], fields, scored, verdict)}
        found.append({"id": p["id"], "read": (p["triage_at"], p["evidence_at"], p["state"]), "columns": columns})
    return {"ready": True, "why": None, "postings": found} if found else None


def _no_scored_write(conn: sqlite3.Connection, plan: dict) -> int:
    """Migration 26's write: each posting still as it was read, its state back to triaged where it was rejected."""
    wrote = 0
    for x in plan["postings"]:
        now = conn.execute("SELECT triage_at, evidence_at, state, triage_verdict FROM posting WHERE id = ?", (x["id"],)).fetchone()
        if now is None or (now["triage_at"], now["evidence_at"], now["state"]) != tuple(x["read"]) or now["triage_verdict"] != "skip":
            continue
        update(conn, "posting", x["id"], {**x["columns"], **({"state": "triaged"} if now["state"] == "rejected" else {})})
        wrote += 1
    return wrote


def _no_scored_said(plan: dict, wrote: int) -> str:
    return f"{len(plan['postings'])} skips by score with no scored row found, {wrote} made a consider"


def off_server_copy(conn: sqlite3.Connection) -> str | None:
    """When the newest dated copy of this database off the server was taken, a UTC timestamp, by the line
    scripts/backup-db.sh writes in ~/backups/daily-<checkout> once that copy's size is checked there; None with no such
    line, as for a database outside a server's checkout (docs/server.md, Backup and restore; issue 1777)."""
    path = Path(conn.execute("SELECT file FROM pragma_database_list WHERE name = 'main'").fetchone()[0] or "/").absolute()
    checkout = path.parent.parent                    # ~/jobagent/data/pipeline.db: ~/backups is beside the checkout
    try:
        at = (checkout.parent / "backups" / f"daily-{checkout.name}").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return at if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at) else None


def _batch_text_read(conn: sqlite3.Connection, *, pages=None, latex=None, checks=None) -> dict | None:
    """Migration 58's read: None when no finished request holds its text. Newest first, so it stops at the first one that
    does and never reads the text of the rest. Ready once a dated copy taken after that one was stored is off the server."""
    newest = conn.execute("""SELECT id, stored_at FROM batch_request WHERE state IN ('used', 'dropped') AND params != '{}'
                             ORDER BY id DESC LIMIT 1""").fetchone()
    if newest is None:
        return None
    copied = off_server_copy(conn)
    ready = copied is not None and copied > newest["stored_at"]
    return {"ready": ready, "through": newest["id"],
            "why": None if ready else "no dated copy of the database that holds this text is off the server yet"}


def _batch_text_write(conn: sqlite3.Connection, plan: dict) -> int:
    if not plan["ready"]:
        return 0
    return conn.execute("""UPDATE batch_request SET params = '{}'
                           WHERE state IN ('used', 'dropped') AND id <= ? AND params != '{}'""", (plan["through"],)).rowcount


def _batch_text_said(plan: dict, wrote: int) -> str:
    return f"the text of {wrote} finished overnight requests emptied"


# name -> (read, write, said): `read(conn, pages=, latex=, checks=)` with no lock held gives a plan, holding `ready`
# and `why`, or None with nothing to do; `write(conn, plan)` in the step's transaction gives the places written;
# `said(plan, wrote)` is what the start logs.
STEPS = {"rescore_reviews": (_rescore_read, _rescore_write, _rescore_said),
         "no_scored_consider": (_no_scored_read, _no_scored_write, _no_scored_said),
         "empty_batch_text": (_batch_text_read, _batch_text_write, _batch_text_said)}

SUBMIT_MODES = ("auto", "parked", "manual")             # §1
SENT_VIA = ("direct", "referral")                      # §1: how an application was sent, when said (issue 2516)
LOGGED_BY = ("console", "connector")                   # §1: who recorded an outcome (issue 2516)
CONNECTOR_TOOLS = ("log_rejection", "log_applied")     # §1: the Claude connector's tools that write (issue 2517)
OUTCOMES = ("pending", "screen", "onsite", "offer", "turned_down")   # §1; a posting's `rejected` is a skip, never this

# The columns §1 marks {} or []. insert, get and update are the only code that touches their JSON.
def review_items_on(conn: sqlite3.Connection, application_id: int, review: dict | None) -> None:
    """Name the application on the review_item rows of the review written onto it, by the llm_call its
    stored review names; a review stored before build 7.1, or none, names no call and changes nothing (§1)."""
    calls = (review or {}).get("llm_call_ids") or ([review["llm_call_id"]] if (review or {}).get("llm_call_id") is not None else [])
    for call in calls:                               # a v2 review names each of its calls; its page rows, never the bank's (build 7.3)
        conn.execute("UPDATE review_item SET application_id = ? WHERE llm_call_id = ? AND scope = 'page'", (application_id, call))


JSON_COLUMNS = {
    "company": {"searches", "research", "about"},
    "posting": {"triage_flags", "triage_fields", "triage_scoring", "evidence_fields", "evidence_scoring", "requirement_list",
                "requirement_extraction", "requirement_list_previous", "knockout", "sections", "work", "deadline_read",
                "title_read"},
    "application": {"answers", "review", "form", "form_drafts", "sent_record"},
    "job": {"payload", "result"},
    "answer_bank": set(),
    "answer_wording": set(),
    "llm_call": set(),
    "application_note": set(),
    "posting_note": set(),
    "application_outcome": set(),
    "connector_write": {"arguments", "before", "after"},
    "review_item": set(),
    "owed_step": set(),
    "nightly": set(),
    "batch": set(),
    "batch_request": {"params", "reply"},
    "setting": set(),
    "setting_change": set(),
    "wrong_note": set(),
    "notification_read": set(),
    "company_page": set(),
}


def file_under(stored: str | None, root: Path) -> Path | None:
    """A stored path as a file that resolves under `root` and exists, or None: the
    résumé route's containment check, and Accept anyway's (§5)."""
    path = (ROOT / (stored or "")).resolve()
    return path if stored and path.is_relative_to(Path(root).resolve()) and path.is_file() else None


BUSY_TIMEOUT_MS = 5000                               # how long one statement waits on another writer (§1)
BUSY_WAIT_FIRST = 1                                  # seconds a patient BEGIN IMMEDIATE first waits on a locked database (§1)
BUSY_WAIT_CAP = 60                                   # the longest it waits between tries; it never gives up (§1)
busy_sleep = time.sleep                              # what a patient connection, or a migration, waits with; tests replace it
busy_clock = time.monotonic                          # what a migration's wait is measured by; tests replace it


class Patient(sqlite3.Connection):
    """The worker's connection: its transactions wait out a locked database instead of raising (§1, Transactions)."""


def connect(path: str | Path | None = None, *, patient: bool = False) -> sqlite3.Connection:
    """Open the database: autocommit, rows as sqlite3.Row. Atomic writes use transaction().
    patient=True gives the worker's connection, whose BEGIN IMMEDIATE waits out a locked database (§1).
    No path is DEFAULT_PATH, read when called, so a test's fence covers the default too (issue 358)."""
    path = DEFAULT_PATH if path is None else path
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
    with _committed(conn):
        yield conn


@contextmanager
def _committed(conn: sqlite3.Connection):
    """The transaction already begun: COMMIT, or ROLLBACK on an exception."""
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


class Stopped(Exception):
    """A start told to stop while it waited for the write lock: no transaction is open (§1, issue 1614)."""


def _begin_migration(conn: sqlite3.Connection, done: int | None, stop: Callable[[], bool] | None = None) -> bool:
    """A migration's BEGIN IMMEDIATE (§1, issue 1558). While another connection holds the write lock it tries again
    every MIGRATION_TRY seconds, saying so once in the log, and returns False, with no transaction open, once the
    database is at `done` or past it: another start's migration did the work. Past MIGRATION_WAIT seconds it raises
    the lock's error, naming the wait; a patient connection, the worker's, waits on (§1, Transactions). `stop`, the
    API's, is asked between tries only, and once true raises Stopped (issue 1614)."""
    timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    began = None
    while True:
        conn.execute("PRAGMA busy_timeout = 0")        # the wait is this loop's, so it sees the version move
        try:
            conn.execute("BEGIN IMMEDIATE")
            return True
        except sqlite3.OperationalError as e:
            if not locked(e):
                raise
            error = e
        finally:
            conn.execute(f"PRAGMA busy_timeout = {timeout}")
        if began is None:
            began = busy_clock()
            limit = "for as long as it takes" if isinstance(conn, Patient) else f"up to {MIGRATION_WAIT} s"
            print(f"migrate: another process holds the database's write lock, waiting for it to end, {limit}", flush=True)
        elif busy_clock() - began >= MIGRATION_WAIT and not isinstance(conn, Patient):
            raise sqlite3.OperationalError(f"database is locked: another process still held the write lock after"
                                           f" {MIGRATION_WAIT} s, so this start did not migrate") from error
        if stop is not None and stop():
            raise Stopped("migrate: told to stop while waiting for the database's write lock, so this start did not migrate")
        busy_sleep(MIGRATION_TRY)
        if done is not None and conn.execute("PRAGMA user_version").fetchone()[0] >= done:
            return False


def migrate(conn: sqlite3.Connection, *, pages: str | Path | None = None, latex: str | Path | None = None, checks: dict | None = None,
            stop: Callable[[], bool] | None = None) -> int:
    """Apply every migration past user_version. Safe to re-run, and safe for two
    processes at once: user_version is re-read under BEGIN IMMEDIATE. Returns the
    version the database ends at. A broken reference rolls back and raises
    sqlite3.IntegrityError; a user_version newer than MIGRATIONS raises RuntimeError.
    A migration with a data step (DATA_STEPS) reads with no write lock held and writes in
    one short transaction that writes nothing when another process got there first;
    a step the checks couldn't run is recorded in owed_step and run again at each start
    until it can. `pages`, `latex` and `checks` are where it finds pages, the bank and
    resume-checks.yaml (the live service's own by default). A database already at the
    code's version, with no step owed, takes no write lock; one that isn't waits for the
    lock as _begin_migration says, and ends that wait with Stopped once `stop` returns true."""
    while True:
        version = _migrate_sql(conn, stop)
        if version >= len(MIGRATIONS):
            break
        _data_step(conn, version, pages=pages, latex=latex, checks=checks, stop=stop)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'owed_step'").fetchone():
        for (name,) in conn.execute("SELECT name FROM owed_step WHERE name != ?", (search_index.FILL,)).fetchall():   # the API's
            number = next((n for n, step in DATA_STEPS.items() if step == name), None)
            if number is None or name not in STEPS:   # no migration knows it: kept and logged, and the services still start
                print(f"owed step {name!r}: no migration knows it, so it stays owed and this start goes on", flush=True)
                continue
            _data_step(conn, number, pages=pages, latex=latex, checks=checks, owed=True, stop=stop)
    return version


def _known_version(conn: sqlite3.Connection) -> int:
    """The database's user_version, a plain read; one newer than MIGRATIONS raises RuntimeError."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(f"database is at user_version {version}; this code knows {len(MIGRATIONS)}")
    return version


def _migrate_sql(conn: sqlite3.Connection, stop: Callable[[], bool] | None = None) -> int:
    """Every SQL migration past user_version, in one transaction, up to the next data step; none, and no write
    lock, when the database is already at the code's version. Returns the
    user_version its own transaction stopped at, never one read after its COMMIT: by then another process may
    have run that data step and moved past it, a number with no data step (§1, issue 287)."""
    if (version := _known_version(conn)) == len(MIGRATIONS):
        return version                                 # nothing to do, found with no write lock (issue 1558)
    conn.execute("PRAGMA foreign_keys = OFF")          # a no-op inside a transaction (§1)
    conn.execute("PRAGMA legacy_alter_table = ON")     # a rebuilt table takes its name back while triggers name it (issue 1916)
    try:
        if not _begin_migration(conn, len(MIGRATIONS), stop):   # its own, never joined: foreign keys must be off
            return _known_version(conn)                # another start migrated it while this one waited
        with _committed(conn):
            version = first = _known_version(conn)     # read again under the lock
            for number in range(version, len(MIGRATIONS)):
                if number in DATA_STEPS:
                    break
                for statement in MIGRATIONS[number]:
                    run_statement(conn, statement)
                conn.execute(f"PRAGMA user_version = {number + 1}")
                version = number + 1
            if version > first:                        # the check reads every table: only after a migration (issue 1558)
                broken = conn.execute("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise sqlite3.IntegrityError(f"foreign_key_check after migration: {[tuple(r) for r in broken]}")
    finally:
        conn.execute("PRAGMA legacy_alter_table = OFF")
        conn.execute("PRAGMA foreign_keys = ON")
    return version


def _data_step(conn: sqlite3.Connection, number: int, *, pages=None, latex=None, checks=None, owed: bool = False,
               stop: Callable[[], bool] | None = None) -> None:
    """MIGRATIONS[number]'s data step (§1), STEPS[DATA_STEPS[number]]: its read with no lock held (migration 21's
    reading no input at all when no older review exists); then one short transaction that re-reads user_version, writes nothing if another process moved it past
    `number`, else writes the step's result and moves it to number + 1. When the plan isn't ready it changes no row,
    the schema still moves, and owed_step records the step as still owed; `owed` runs it again at a later start, its
    transaction writing only while the record stands, and clearing it once the plan is ready."""
    name = DATA_STEPS[number]
    read, write, said = STEPS[name]
    plan = read(conn, pages=pages, latex=latex, checks=checks)
    wrote = 0
    if not _begin_migration(conn, None if owed else number + 1, stop):
        return                                         # another start ran it while this one waited
    with _committed(conn):
        if owed:
            if not conn.execute("SELECT 1 FROM owed_step WHERE name = ?", (name,)).fetchone():
                return                                 # another start ran it first
        elif conn.execute("PRAGMA user_version").fetchone()[0] != number:
            return                                     # the API or the worker got there first: nothing written
        else:
            for statement in MIGRATIONS[number]:
                run_statement(conn, statement)
        if plan:
            wrote = write(conn, plan)
        if plan and not plan["ready"]:
            conn.execute("INSERT INTO owed_step (name, why) VALUES (?, ?) ON CONFLICT (user_id, name) DO UPDATE SET why = excluded.why",
                         (name, plan["why"]))
        else:
            conn.execute("DELETE FROM owed_step WHERE name = ?", (name,))
        if not owed:
            conn.execute(f"PRAGMA user_version = {number + 1}")
    if plan:
        print(f"migration {number + 1}{' (owed)' if owed else ''}: {said(plan, wrote)}"
              + ("" if plan["ready"] else f"; it is still owed: {plan['why']}"), flush=True)


def require_current(conn: sqlite3.Connection) -> int:
    """The database's user_version when it is the one this code migrates to;
    otherwise RuntimeError naming both, and nothing changed. The CLI's
    calibrate, retriage and compare never migrate: dev code pointed at the
    live database must not upgrade it under the running worker (§2.4)."""
    return _current_version(conn.execute("PRAGMA user_version").fetchone()[0])


def require_current_file(path: str | Path) -> int:
    """require_current, read before the database is opened for writing, so a
    refused database is never touched (§2.4): through a read-only connection,
    or, for a WAL database with no -wal file, from the file's header, where
    user_version is then current, since a read-only connection would create
    the -wal and -shm files."""
    path = Path(path)
    with open(path, "rb") as f:
        header = f.read(100)
    if len(header) == 100 and header[18:20] == b"\x02\x02" and not Path(f"{path}-wal").exists():
        return _current_version(int.from_bytes(header[60:64], "big", signed=True))
    ro = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return require_current(ro)
    finally:
        ro.close()


def read_only(path: str | Path, *, live: bool = False) -> sqlite3.Connection:
    """cli compare's connection to a source database, which it never writes
    (§2.4): mode=ro while a -wal exists, so a running worker's writes are seen;
    with no -wal no connection has it open, and a read-only connection would
    create the -wal and -shm files there, so it is opened immutable. Call
    require_current_file first. live=True is the console's settings read
    (llm.console_layer, §7, issue 358): always mode=ro, never immutable, so it
    takes SQLite's read lock and sees a whole state while the worker or the API
    writes; on a database that exists it may create the -wal and -shm files, as
    any reader does."""
    path = Path(path)
    flag = "mode=ro" if live or Path(f"{path}-wal").exists() else "immutable=1"
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?{flag}", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _current_version(version: int) -> int:
    if version != len(MIGRATIONS):
        raise RuntimeError(f"database is at user_version {version}, this code at {len(MIGRATIONS)};"
                           " start the worker or the API of the matching code to migrate it, never this command")
    return version


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if table not in JSON_COLUMNS:
        raise ValueError(f"no such table in §1: {table!r}")
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


class MissingRow(LookupError):
    """No row with that id (§1). A LookupError, so callers that catch that still
    do; the API maps only this to 404, never a KeyError (§5)."""


def to_json(value) -> str | None:
    """How a JSON column's value is stored: None stays NULL. insert and update
    write through it, and the worker checks a handler's result with it (§1, §2.1)."""
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _with_roles(table: str, row: dict, columns: set[str]) -> dict:
    """A posting's title written sets its role_group and role_kind from it (roles.py, §1, §2.4), unless the row names
    them; a database from before migration 36 has neither column, and gets neither."""
    if table != "posting" or "title" not in row or "role_kind" not in columns:
        return row
    return {**roles.columns(row["title"]), **row}


def insert(conn: sqlite3.Connection, table: str, row: dict) -> int:
    """Insert one row and return its id. JSON columns are encoded here; None
    stays NULL, so a NOT NULL JSON column refuses it."""
    columns = _columns(conn, table)
    if unknown := set(row) - columns:
        raise ValueError(f"{table} has no columns {sorted(unknown)}")
    row = _with_roles(table, row, columns)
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
    fields = _with_roles(table, fields, columns)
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
    keys, coded = row.keys(), JSON_COLUMNS[table]
    out = dict(zip(keys, row))                       # each value by its place: a Row finds a name by searching its columns
    if len(out) != len(keys):                        # a name joined in twice: the first one, as row[name] gives it
        out = {k: row[k] for k in keys}
    for k in coded & out.keys():
        if out[k] is not None and k not in skip:
            out[k] = json.loads(out[k])
    return out


def now(conn: sqlite3.Connection) -> str:
    """SQLite's clock in §1's timestamp format."""
    return conn.execute(f"SELECT {NOW}").fetchone()[0]


# ------------------------------------------------------------- queries the agents share (§2.2, §2.3, §5)

# A posting's state when it reappears after expiring, by its verdict (§2.3).
UNEXPIRED = {None: "discovered", "blocked": "rejected", "skip": "rejected",
             "apply": "triaged", "consider": "triaged"}

URL_START = ("http://", "https://")                  # a seed line's careers URL (§1)
WAVE_MARKER = re.compile(r"\[\s*wave\s+([0-9]+)\s*\]", re.I)   # a seed line starting a wave (§1)
MAX_WAVE = 999                                         # waves run 1 to 999, so the claim's bands hold (§1, §2.1)

PENDING = ("queued", "running", "needs_input", "held", "waiting")   # a job still to finish, so nothing enqueues a second (§2.1)
TRIAGE_FAILURES = 2                                    # failed triage jobs after which none is enqueued (§2.1)
CHECK_FAILURES = 2                                     # failed checks of one triage after which none is enqueued (§2.4)
CHECKED_VERDICTS = ("apply", "consider")               # the model verdicts the evidence check reads (§2.4)
HAND_SKIP_VERDICTS = ("apply", "consider")             # a rejected posting with one of these was skipped by hand (§2.4)


def hand_skip(p) -> bool:
    """A posting you skipped by hand: rejected with an apply or consider
    verdict, which only PATCH state=rejected makes; that verdict is what lets
    Undo skip restore it. cli retriage never chooses one, and calibrate --write
    leaves it whole (§2.4, §5)."""
    return p["state"] == "rejected" and p["triage_verdict"] in HAND_SKIP_VERDICTS


def title_read_current(posting: dict, blocks: list[dict]) -> bool:
    """Is the posting's title read (`title_read`, §1, migration 57; §2.4) the one `blocks` would give again: the hashes it
    kept are exactly theirs, `blocks` the registry's blocks that read asks (llm.decision_blocks' shape). A block
    reworded, added or taken out makes it old, a key line changed doesn't; a posting never read has none (issue 1691)."""
    read = posting.get("title_read")
    return bool(read) and read.get("hashes") == {b["id"]: b["hash"] for b in blocks}


def his_own(p) -> bool:
    """A posting he added (source manual) or brought back (kept_at set): the queue holds it whatever its verdict (§2.5,
    issue 1678)."""
    return p["source"] == roles.MANUAL or p["kept_at"] is not None


def ruled_out(p) -> bool:
    """Rejected by gate 1, a hard stop or triage, and not dropped by him since (`skipped_from`; §2.5, issue 1678)."""
    return p["state"] == "rejected" and p["triage_verdict"] in ("skip", "blocked") and p["skipped_from"] is None


def restore_to(conn: sqlite3.Connection, p: dict) -> str | None:
    """Where Restore returns a rejected posting (issue 453, decision 14; §2.4, §5): the state its Skip found
    (`skipped_from`), a posting with no verdict included; `queued` only while its tailor is still to finish, else where
    Cancel puts a queued posting whose tailor no longer runs, `tailored` with an unsent page that has its PDF and
    otherwise the state its verdict gives (UNEXPIRED), `rejected` included: the drop's mark clears and its verdict's skip
    stands (issue 1747). A hand skip from before the record (db.hand_skip, no
    `skipped_from`) goes to `triaged`, as it always did. One of his own (his_own) whose verdict is skip or blocked, dropped
    with no page, stays `rejected` and is back in the queue with its reason (§2.5, issue 1678). None for any other
    posting: there is no skip to undo."""
    if p["state"] != "rejected":
        return None
    was = p.get("skipped_from")
    if was is None:
        return "triaged" if hand_skip(p) else None
    if was == "triaged" and his_own(p) and UNEXPIRED.get(p["triage_verdict"]) == "rejected":
        return "rejected"
    if was != "queued" or pending_tailor(conn, p["id"]):
        return was
    page = unsent_application(conn, p["id"])
    return "tailored" if page and page["resume_path"] else UNEXPIRED.get(p["triage_verdict"], "rejected")


# A record of sending, undone (issue 453, decision 13; §5): what the record changed, kept in application.sent_record so
# POST /api/applications/:id/unsent puts each field back; the call's four fields are kept since a sent call (§1, the
# morning call) can't stand on an unsent page.
SENT_RECORD_FIELDS = ("submit_mode", "morning_call", "drop_reason", "drop_note", "morning_call_at", "sent_via")
SENT_CLEARS = ("archived_at", "skipped_from")        # the posting's marks a send clears, kept when set (issue 2516)
UNSENT_NOT_SENT = "This application hasn't been sent, so there is no send to undo."
UNSENT_OUTCOME = "It has an outcome, so it stays sent."
UNSENT_CONFIRMED = "The form's confirmation page showed it was sent, so it stays sent."
UNSENT_UNRECORDED = "This send was recorded before a send could be undone, so it stays sent."


def sent_record(app: dict, posting: dict, **more) -> dict:
    """What a record of sending is about to change, read before it writes (issue 453, §5): the application's
    submit_mode, call and sent_via, and the posting's state and its state_changed_at, with its archive and its skip's mark
    where it has them (SENT_CLEARS; issue 2516); `more` adds what that record alone changes."""
    return {**{k: app[k] for k in SENT_RECORD_FIELDS}, "state": posting["state"],
            "state_changed_at": posting["state_changed_at"],
            **{k: posting[k] for k in SENT_CLEARS if posting[k] is not None}, **more}


def unsend_refusal(app: dict, outcomes: bool) -> str | None:
    """Why a record of sending can't be undone, or None when it can (issue 453, decision 13; §5): an unsent page has
    nothing to undo; once an outcome is recorded (`outcomes`: a status change not undone, or an outcome other than pending)
    it stays sent; and a send with no record of what it changed, the filler's confirmed submit or one recorded before
    issue 453, can't be put back exactly, so it stays sent too."""
    if app["submitted_at"] is None:
        return UNSENT_NOT_SENT
    if outcomes or app["outcome"] != "pending":
        return UNSENT_OUTCOME
    if not app["sent_record"]:
        return UNSENT_CONFIRMED if (app["answers"] or {}).get("confirmation") else UNSENT_UNRECORDED
    return None

# v1 has one user. A lookup by a natural key (url, company name, slug) filters on
# user_id, since those keys are unique per user; a listing query is global on
# purpose (§1).


def company_by_name(conn: sqlite3.Connection, name: str) -> dict | None:
    found = conn.execute("SELECT id FROM company WHERE user_id = 1 AND name = ? COLLATE NOCASE",
                         (name,)).fetchone()
    return get(conn, "company", found["id"]) if found else None


def company_by_slug(conn: sqlite3.Connection, ats: str, slug: str) -> dict | None:
    """Slugs match case-insensitively (§5). An Ashby name with a space, asked for as `%20` (ats.ashby_board), is also the
    company's stored with a `+` or a bare space, as links were once kept (issue 2349)."""
    found = conn.execute("SELECT id FROM company WHERE user_id = 1 AND ats = ? AND ats_slug = ? COLLATE NOCASE"
                         " ORDER BY id LIMIT 1", (ats, slug)).fetchone()
    if found is None and ats == "ashby" and "%20" in slug:
        found = conn.execute("SELECT id FROM company WHERE user_id = 1 AND ats = ?"
                             " AND replace(replace(ats_slug, ' ', '%20'), '+', '%20') = ? COLLATE NOCASE"
                             " ORDER BY id LIMIT 1", (ats, slug)).fetchone()
    return get(conn, "company", found["id"]) if found else None


def posting_by_url(conn: sqlite3.Connection, url: str, *, nocase: bool = False) -> dict | None:
    """nocase for ingest_url, where slugs and Lever and Ashby ids match in any case (§5)."""
    found = conn.execute("SELECT id FROM posting WHERE user_id = 1 AND url = ?" + " COLLATE NOCASE" * nocase,
                         (url,)).fetchone()
    return get(conn, "posting", found["id"]) if found else None


# A link he added whose page isn't read yet (issue 1705, §5, How ingest_url ingests): the row the add saved, whose
# `jd_fetched_at` no read, paste or poll has written, and the ingest_url job naming it, written with it. No column says so:
# these do. It is never triaged, tailored, expired by a board or read by the open check until it has its description.
# typeof answers from the row's head, where IS NULL reads on past the posting's text (as _NIGHT_COUNTED), and the jobs'
# postings are one set, read once a statement and never once a posting (issue 309); a null in it would make NOT IN null.
UNFILLED_SQL = (f"(p.source = '{roles.MANUAL}' AND typeof(p.jd_fetched_at) = 'null' AND p.id IN ("
                "SELECT CAST(uj.payload ->> '$.posting_id' AS INTEGER) FROM job uj INDEXED BY job_fetches"
                " WHERE uj.kind = 'ingest_url' AND CAST(uj.payload ->> '$.posting_id' AS INTEGER) IS NOT NULL))")


def unfilled(conn: sqlite3.Connection, p) -> bool:
    """Is this posting a saved link whose page isn't read yet (UNFILLED_SQL)?"""
    return p["source"] == roles.MANUAL and p["jd_fetched_at"] is None and link_job(conn, p["id"]) is not None


def fill_posting(conn: sqlite3.Connection, posting_id: int, p: dict, company_id: int | None) -> None:
    """An unfilled posting takes what its page, its board or his paste gave, a canonical posting (§2.3), and its company
    (issue 1705, §5), inside the caller's transaction. It becomes readable now, so nothing from before counts as its triage."""
    stamp = now(conn)
    update(conn, "posting", posting_id, {
        "company_id": company_id, "url": p["url"], "title": p["title"], "location": p["location"],
        "remote": None if p["remote"] is None else int(p["remote"]), "jd_text": p["jd"], "jd_html": p.get("jd_html"),
        "jd_fetched_at": stamp, "last_seen": stamp, "published": p.get("published")})


def link_job(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest ingest_url job, the one that says how its page's read stands, or None (issue 1705, §5)."""
    found = latest_job(conn, "ingest_url", posting_id)
    return get(conn, "job", found["id"]) if found else None


def link_reads(conn: sqlite3.Connection, ids) -> dict[int, dict]:
    """How each unfilled posting among `ids` stands, by id (issue 1705, §5): `link_read` {state, said, reason, field,
    job_id, link}, from its newest ingest_url job and never kept on the posting. `reading` while that job is still to
    run or running, else `failed`, `said` its reason in words (plain.link_failed_said) and `field` what a parked one asks
    him for. A posting with its text has no entry."""
    out = {}
    among, given = _ids_sql(ids)
    for r in conn.execute(f"SELECT p.id, p.url FROM posting p WHERE p.id IN {among} AND {UNFILLED_SQL}", (given,)).fetchall():
        job = link_job(conn, r["id"])
        reading = job is not None and job["state"] in ("queued", "running", "held", "waiting")
        reason, said = (None, plain.READING) if reading else plain.link_failed_said(job)
        parked = job is not None and job["state"] == "needs_input"
        out[r["id"]] = {"state": "reading" if reading else "failed", "said": said, "reason": reason,
                        "field": (job["result"] or {}).get("field") if parked else None,
                        "job_id": job["id"] if job else None, "link": r["url"]}
    return out


def add_postings(conn: sqlite3.Connection, company_id: int, postings: list[dict], *, source: str,
                 marked: bool = False) -> dict:
    """Write canonical postings: a new URL is inserted with jd_fetched_at and last_seen now; a
    known one gets last_seen only, and leaves `expired` by its verdict unless it is
    archived, when only last_seen changes (§2.3). Either way `published`, the board's own published date, is written
    whenever the board gives one, and a board that gives none never clears it (issue 1376). `marked`, under policy.poll_triage
    false, stores each new one with poll_gate waiting in the same insert (issue 171). A new one that is a copy of an
    earlier one (copy_lead; never one you add, source manual) is inserted with copy_of its group's lead in the same
    insert, and a copy new or seen brings its expired lead back (revive_lead), so the row stays while any of its
    postings is on its board (issue 194). A board's URL no posting has exactly may be one he added in another letter case,
    typed for a board no company held yet: that posting is the known one, and takes the board's spelling, which
    expire_missing compares (issue 1747). Returns {"new": [ids], "copies": [ids], "seen": count}: `new` the new
    postings that are no copy, each a new row, and `copies` the new copies, each folded into a row."""
    new, copies, seen, stamp = [], [], 0, now(conn)
    his = None                                       # his postings' ids by their URLs in lower case, read at the first new URL
    with transaction(conn):
        for p in postings:
            known = posting_by_url(conn, p["url"])
            if known is None and source != "manual":
                if his is None:                      # one read a call, never one a new posting: no index folds case
                    his = {_nocase(r["url"]): r["id"] for r in conn.execute(
                        "SELECT id, url FROM posting WHERE user_id = 1 AND source = ? ORDER BY id DESC", (roles.MANUAL,))}
                if (typed := his.pop(_nocase(p["url"]), None)) is not None:
                    update(conn, "posting", typed, {"url": p["url"]})
                    known = get(conn, "posting", typed)
            if known is None:
                remote = None if p["remote"] is None else int(p["remote"])
                lead = None if source == "manual" else copy_lead(conn, company_id, p["title"], p["jd"], p["location"])
                posting_id = insert(conn, "posting", {
                    "company_id": company_id, "url": p["url"], "title": p["title"],
                    "location": p["location"], "remote": remote, "source": source,
                    "jd_text": p["jd"], "jd_html": p.get("jd_html"), "jd_fetched_at": stamp, "last_seen": stamp,
                    "published": p.get("published"),
                    **({"poll_gate": POLL_GATE_WAITING} if marked else {}),
                    **({"copy_of": lead} if lead is not None else {})})
                if lead is None:
                    new.append(posting_id)
                else:
                    copies.append(posting_id)
                    revive_lead(conn, lead)
                continue
            seen += 1
            if unfilled(conn, known) and (p["jd"] or "").strip():   # a link he added, unread: the board has it (issue 1705)
                from jobagent.agents import triage       # triage imports db: read at call time
                fill_posting(conn, known["id"], p, company_id)
                triage.block_on_add(conn, known["id"])
                settle_link_jobs(conn, known["id"])
                continue
            fields = {"last_seen": stamp}
            if p.get("published") is not None:               # the board's own date, as it says it today (issue 1376)
                fields["published"] = p["published"]
            if known["state"] == "expired" and known["archived_at"] is None:   # an archived one stays as it is (§2.3)
                fields["state"] = UNEXPIRED[known["triage_verdict"]]
            update(conn, "posting", known["id"], fields)
            if known["copy_of"] is not None:
                revive_lead(conn, known["copy_of"])
    return {"new": new, "copies": copies, "seen": seen}


def absorb_link(conn: sqlite3.Connection, saved_id: int, posting_id: int) -> None:
    """An unfilled posting gives way to the pasted posting its link is given to (issue 1705, §5), inside the caller's
    transaction: its notes and its ingest_url jobs become that posting's, its parked jobs end as its adds, and the empty
    row goes, since its URL, all it held, is the other's now. Refused for a posting with its text."""
    if not unfilled(conn, get(conn, "posting", saved_id)):
        raise ValueError(f"posting {saved_id} has its description: only a link whose page isn't read gives way (§5)")
    conn.execute("UPDATE posting_note SET posting_id = ? WHERE posting_id = ?", (posting_id, saved_id))
    conn.execute("UPDATE job SET payload = json_set(payload, '$.posting_id', ?) WHERE kind = 'ingest_url'"
                 " AND json_extract(payload, '$.posting_id') = ?", (posting_id, saved_id))
    settle_link_jobs(conn, posting_id)
    conn.execute("DELETE FROM posting WHERE id = ?", (saved_id,))


def settle_link_jobs(conn: sqlite3.Connection, posting_id: int, job_ids=None) -> list[int]:
    """The parked ingest_url jobs naming this posting, or `job_ids`, end `done` as its adds, `settled` true, inside the
    caller's transaction (issue 1705, §5): it has its description or its link another way, so nothing is left to ask, and
    a job that is done can't be answered. The ids settled."""
    if job_ids is None:
        job_ids = [r[0] for r in conn.execute(
            "SELECT id FROM job WHERE kind = 'ingest_url' AND state = 'needs_input'"
            " AND json_extract(payload, '$.posting_id') = ? ORDER BY id", (posting_id,))]
    for job_id in job_ids:
        update(conn, "job", job_id, {"state": "done", "finished_at": now(conn),
                                     "result": {"posting_id": posting_id, "created": False, "settled": True}})
    return list(job_ids)


# ------------------------------------------------------------- one job at several locations (issue 194, §2.3)

COPY_RATIO = 0.97                                    # descriptions at least this alike are one (difflib's ratio, issue 194)


def copy_text(text: str | None) -> str:
    """A title or description as the copy rule compares it (issue 194): case folded, whitespace collapsed."""
    return " ".join((text or "").casefold().split())


def same_description(a: str, b: str) -> bool:
    """Two descriptions, each already copy_text, that the copy rule reads as one: equal, or at least COPY_RATIO alike
    by difflib's ratio, so a line naming the office or its pay range doesn't split them (issue 194). Its two upper
    bounds first, the lengths' and then the characters' (issue 232), neither ever less than the ratio, so a pair either
    rules out is never compared in full and no fold changes."""
    if a == b:
        return True
    matcher = difflib.SequenceMatcher(None, a, b)
    return (matcher.real_quick_ratio() >= COPY_RATIO and matcher.quick_ratio() >= COPY_RATIO
            and matcher.ratio() >= COPY_RATIO)


# The copy rule's US cities (issue 262, §2.3), read by names_us_place, and by apply.us_place for a legal question's place
# (§2.7), so a city added here also changes which legal questions are answered. Gate 1 never reads them. The
# 100 largest US cities by population, then the tech hubs outside them, each a whole word in any case. A name that is
# also a city outside the US is in US_CITIES_ABROAD instead, and counts only with its state or its state's code beside
# it. A name holding a state ("New York", "Kansas City") is here although US_PLACE already reads it.
US_CITIES = (
    # the 100 largest (Census Bureau population estimates)
    "New York", "Los Angeles", "Chicago", "Houston", "Phoenix", "Philadelphia", "San Antonio", "San Diego", "Dallas",
    "Jacksonville", "Austin", "Fort Worth", "Columbus", "Charlotte", "Indianapolis", "San Francisco", "Seattle",
    "Denver", "Oklahoma City", "Nashville", "Washington", "El Paso", "Las Vegas", "Boston", "Detroit", "Portland",
    "Louisville", "Memphis", "Baltimore", "Milwaukee", "Albuquerque", "Tucson", "Fresno", "Sacramento", "Mesa",
    "Atlanta", "Kansas City", "Colorado Springs", "Omaha", "Raleigh", "Miami", "Virginia Beach", "Long Beach",
    "Oakland", "Minneapolis", "Bakersfield", "Tulsa", "Tampa", "Arlington", "Wichita", "Cleveland", "New Orleans",
    "Henderson", "Honolulu", "Anaheim", "Orlando", "Lexington", "Riverside", "Corpus Christi", "Cincinnati",
    "Pittsburgh", "St. Paul", "Greensboro", "Jersey City", "Plano", "North Las Vegas", "Anchorage", "Gilbert",
    "Madison", "Reno", "Chandler", "St. Louis", "Chula Vista", "Buffalo", "Fort Wayne", "Lubbock", "Laredo",
    "Port St. Lucie", "Glendale", "Irving", "Winston-Salem", "Chesapeake", "Garland", "Scottsdale", "Boise",
    "Hialeah", "Frisco", "Cape Coral", "Spokane", "Tacoma", "Fremont", "Santa Clarita", "San Bernardino", "Baton Rouge",
    "Modesto", "Fontana", "Moreno Valley", "Des Moines", "Fayetteville", "Salt Lake City", "Yonkers",
    # tech hubs outside them
    "Mountain View", "Palo Alto", "Menlo Park", "Sunnyvale", "Cupertino", "San Mateo", "Redwood City",
    "Redwood Shores", "South San Francisco", "Burlingame", "Foster City", "Milpitas", "Los Gatos", "Pleasanton",
    "Emeryville", "Berkeley", "Redmond", "Bellevue", "Boulder", "Santa Monica", "Culver City",
    "Playa Vista", "El Segundo", "Santa Barbara", "Somerville", "Ann Arbor", "Brooklyn", "Manhattan", "Hoboken",
    "Herndon", "Reston", "McLean", "Bethesda", "Princeton", "Cary", "Provo", "Lehi", "Chapel Hill")
US_CITY_SHORT = ("SF", "NYC", "LA", "DC", "SEA")      # whole capitalized words only
US_CITIES_ABROAD = {                                  # a city also outside the US: the states it counts beside
    "Cambridge": ("MA", "Massachusetts"), "Vancouver": ("WA", "Washington"), "Birmingham": ("AL", "Alabama"),
    "Durham": ("NC", "North Carolina"), "Lincoln": ("NE", "Nebraska"), "Richmond": ("VA", "Virginia", "CA", "California"),
    "Aurora": ("CO", "Colorado", "IL", "Illinois"), "San Jose": ("CA", "California"), "Santa Ana": ("CA", "California"),
    "Santa Clara": ("CA", "California"), "Tidewater": ("CA", "California"), "Stockton": ("CA", "California"),
    "Toledo": ("OH", "Ohio"), "Norfolk": ("VA", "Virginia"), "St. Petersburg": ("FL", "Florida"),
    "Newark": ("NJ", "New Jersey", "CA", "California", "DE", "Delaware"), "Rochester": ("NY", "New York", "MN", "Minnesota"),
    "Worcester": ("MA", "Massachusetts"), "Kirkland": ("WA", "Washington")}


def _city(name: str) -> str:
    """A city's name as a pattern: a space any whitespace, a hyphen any joining hyphen or a space, St. also St or Saint."""
    out = re.escape(name).replace(r"\ ", r"\s+").replace(r"\-", r"(?:[-‐‑–]|\s+)")
    return out.replace(r"St\.\s+", r"(?:St\.?|Saint)\s+")


def _alternatives(names) -> str:
    return "|".join(_city(n) for n in sorted(names, key=len, reverse=True))


US_CITY = (re.compile(rf"(?<!\w)(?:{_alternatives(US_CITIES)})(?!\w)", re.I),
           re.compile(rf"(?<!\w)(?:{'|'.join(US_CITY_SHORT)})(?!\w)"),
           *(re.compile(rf"(?<!\w)(?i:{_city(city)})\s*,?\s*(?:(?i:{_alternatives(s for s in states if len(s) > 2)})"
                        rf"|{'|'.join(s for s in states if len(s) == 2)})(?!\w)")
             for city, states in US_CITIES_ABROAD.items()))


def names_us_place(location: str | None) -> bool:
    """Does a location name a US place, invisible characters removed? As gate 1's location rule recognizes one
    (triage.US_PLACE, §2.4): a state or its code, the country, or US after a comma (issue 194, fix round 3); or a city
    in US_CITIES, a short form in US_CITY_SHORT, or a city of US_CITIES_ABROAD with its state beside it (issue 262).
    Toronto, London or Cambridge alone names none."""
    from jobagent import ats
    from jobagent.agents import triage                # triage imports db: read at call time
    text = ats.visible(location or "")
    return any(p.search(text) for p in (*triage.US_PLACE, *US_CITY))


def same_reading(a: str | None, b: str | None) -> bool:
    """Do two locations read alike for the copy rule (issue 194, §2.3): gate 1's location rule gives both the same
    reading, outside the US or not (triage.outside_us, fix round 1), and both name a US place or neither does
    (names_us_place, fix round 3). Only such postings fold, so a US posting is never hidden behind a lead outside the
    US, nor behind one whose location names no US place, which gate 1 passes and the model may read as non_us."""
    from jobagent.agents import triage
    return (triage.outside_us(a or "") == triage.outside_us(b or "")
            and names_us_place(a) == names_us_place(b))


def copy_lead(conn: sqlite3.Connection, company_id: int | None, title: str | None, jd: str | None,
              location: str | None = None, *, before: int | None = None) -> int | None:
    """The lead of the group a posting with this title, description and location joins, or None when it is a copy of
    nothing (issue 194, §2.3): the earliest of the company's postings not added by hand (source manual) whose title is
    equal once case is folded and whitespace collapsed, whose location gate 1's location rule reads alike
    (same_reading) and whose description is the same (same_description); its lead is its own copy_of, else its id.
    `before`, a stored posting's id, reads only postings older than it."""
    if company_id is None:
        return None
    want, text = copy_text(title), None
    for row in conn.execute("SELECT id, copy_of, title, location FROM posting WHERE company_id = ? AND source != 'manual'"
                            " AND (? IS NULL OR id < ?) ORDER BY id", (company_id, before, before)).fetchall():
        if copy_text(row["title"]) != want or not same_reading(row["location"], location):
            continue
        text = copy_text(jd) if text is None else text
        theirs = conn.execute("SELECT jd_text FROM posting WHERE id = ?", (row["id"],)).fetchone()[0]
        if same_description(text, copy_text(theirs)):
            return row["copy_of"] if row["copy_of"] is not None else row["id"]
    return None


def live_copy(conn: sqlite3.Connection, lead_id: int) -> bool:
    """Is any copy of this lead still on its board: not expired and not archived (issue 194)?"""
    return conn.execute("SELECT 1 FROM posting WHERE copy_of = ? AND state != 'expired' AND archived_at IS NULL"
                        " LIMIT 1", (lead_id,)).fetchone() is not None


def revive_lead(conn: sqlite3.Connection, lead_id: int) -> None:
    """An expired lead with a copy on its board leaves `expired` by its verdict, as a posting seen again does, unless it
    is archived (§2.3): the row reads expired only once every posting in its group has (issue 194). Its own link stays
    off its board (group_links)."""
    lead = conn.execute("SELECT state, archived_at, triage_verdict FROM posting WHERE id = ?", (lead_id,)).fetchone()
    if lead["state"] == "expired" and lead["archived_at"] is None and live_copy(conn, lead_id):
        update(conn, "posting", lead_id, {"state": UNEXPIRED[lead["triage_verdict"]]})


def group_links(lead: dict, copies: list[dict]) -> list[dict]:
    """A row's links (issue 194, §5): one {id, url, location} per posting of its group on its board, the lead first,
    then its copies by id. A copy is on its board while it isn't expired. The lead is while it isn't expired and was seen
    when its newest copy on its board was last seen (last_seen), since a lead off its board stays unexpired while a
    copy is on its (expire_missing). Every posting's link when none is on its board, so an expired row still shows
    them."""
    shown = lambda p: {"id": p["id"], "url": p["url"], "location": p["location"]}
    live = [c for c in copies if c["state"] != "expired"]
    newest = max((c["last_seen"] for c in live), default=None)
    lead_live = lead["state"] != "expired" and (newest is None or (lead.get("last_seen") or "") >= newest)
    links = ([lead] if lead_live else []) + live
    return [shown(p) for p in (links or [lead, *copies])]


def with_copies(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """Each row with its group (issue 194, §5): `copies`, its copies by id, each {id, url, location, state,
    first_seen, last_seen, on_board}, and `links`, group_links. A row with no copy has `copies` [] and its own link.
    One query for every row."""
    if not rows:
        return rows
    ids = [r["id"] for r in rows]
    found: dict[int, list[dict]] = {}
    for c in conn.execute("SELECT id, copy_of, url, location, state, first_seen, last_seen FROM posting"
                          " WHERE copy_of IN (SELECT value FROM json_each(?)) ORDER BY id", (json.dumps(ids),)):
        found.setdefault(c["copy_of"], []).append(dict(c))
    out = []
    for r in rows:
        copies = found.get(r["id"], [])
        out.append({**r, "links": group_links(r, copies),
                    "copies": [{k: v for k, v in c.items() if k != "copy_of"} | {"on_board": c["state"] != "expired"}
                               for c in copies]})
    return out


def expire_missing(conn: sqlite3.Connection, board: str, urls: set[str], *, nothing_listed: bool = False) -> int:
    """Expire the postings a board no longer lists, except applied and archived ones. Every
    posting whose canonical URL is on that board, starting with `board` (the same
    ATS and slug), can expire by it, whichever company it is attached to. A board
    that returned nothing expires nothing (§2.3), but a YC page that answered with no jobs, `nothing_listed`, expires
    every one (issue 180, fix round 2): YC answers a wrong slug with a 404. Copies expire first, and a lead stays
    unexpired while any copy of it is still on its board (live_copy), so its row stays (issue 194). Returns the count."""
    if not urls and not nothing_listed:
        return 0
    rows = conn.execute("SELECT id, url, copy_of FROM posting p WHERE substr(url, 1, length(?)) = ?"
                        " AND state NOT IN ('applied', 'expired') AND p.archived_at IS NULL"
                        f" AND NOT {UNFILLED_SQL}", (board, board)).fetchall()   # a saved link waits for its read (issue 1705)
    gone = sorted((r for r in rows if r["url"] not in urls), key=lambda r: (r["copy_of"] is None, r["id"]))
    expired = 0
    with transaction(conn):
        for r in gone:
            if r["copy_of"] is None and live_copy(conn, r["id"]):
                continue
            update(conn, "posting", r["id"], {"state": "expired"})
            expired += 1
    return expired


def fold_copies(conn: sqlite3.Connection, *, dry_run: bool = False) -> list[dict]:
    """cli fold-copies (issue 194, §2.3): fold what is already stored, as the insert folds a new posting, with no model
    call and no job. Each posting not added by hand, still untriaged (no verdict) and never given a triage_posting job,
    so nothing already judged is hidden, that is a copy of an earlier one (copy_text, same_reading, same_description)
    gets copy_of
    that one's lead, read as this run leaves it; one that led copies of its own hands them to its new lead. Then each
    lead revive_lead reads. One transaction; under dry_run nothing is written. Returns each group it folds into, lead
    first by id: {lead, company, title, location, copies: [{id, location, url}]}, the postings it folded there."""
    judged = {r[0] for r in conn.execute("SELECT DISTINCT CAST(json_extract(payload, '$.posting_id') AS INTEGER) FROM job"
                                         " WHERE kind = 'triage_posting' AND json_extract(payload, '$.posting_id') IS NOT NULL")}
    titled: dict[tuple, list[dict]] = {}
    for r in conn.execute("SELECT p.id, p.company_id, p.copy_of, p.title, p.location, p.url, p.triage_verdict,"
                          " c.name AS company FROM posting p JOIN company c ON c.id = p.company_id"
                          " WHERE p.source != 'manual' ORDER BY p.id"):
        titled.setdefault((r["company_id"], copy_text(r["title"])), []).append(dict(r))
    texts: dict[int, str] = {}

    def text(posting_id: int) -> str:                 # each description read once, and only for a title shared
        if posting_id not in texts:
            texts[posting_id] = copy_text(conn.execute("SELECT jd_text FROM posting WHERE id = ?",
                                                       (posting_id,)).fetchone()[0])
        return texts[posting_id]
    folded: dict[int, list[dict]] = {}
    changed: dict[int, int] = {}
    for rows in titled.values():
        for i, row in enumerate(rows):
            if row["copy_of"] is not None or row["id"] in judged or row["triage_verdict"] is not None:
                continue
            earlier = next((q for q in rows[:i] if same_reading(q["location"], row["location"])
                            and same_description(text(q["id"]), text(row["id"]))), None)
            if earlier is None:
                continue
            lead = earlier["copy_of"] if earlier["copy_of"] is not None else earlier["id"]
            for p in [row, *(q for q in rows if q["copy_of"] == row["id"])]:
                p["copy_of"] = changed[p["id"]] = lead
                for group in folded.values():         # a copy it led and this run folded moves with it
                    group[:] = [c for c in group if c["id"] != p["id"]]
                folded.setdefault(lead, []).append({"id": p["id"], "location": p["location"], "url": p["url"]})
    if not dry_run and changed:
        with transaction(conn):
            for posting_id, lead in changed.items():
                update(conn, "posting", posting_id, {"copy_of": lead})
            for lead in folded:
                revive_lead(conn, lead)
    leads = {r["id"]: r for rows in titled.values() for r in rows if r["id"] in folded}
    return [{"lead": lead, "company": leads[lead]["company"], "title": leads[lead]["title"],
             "location": leads[lead]["location"], "copies": sorted(copies, key=lambda c: c["id"])}
            for lead, copies in sorted(folded.items()) if copies]


POLL_GATE_WAITING, POLL_GATE_DONE = "waiting", "gated"   # posting.poll_gate (issue 171, §1, §2.3)

# A poll_all that is the night's poll, not one of the YC batches it enqueues (issue 180, §2.3): only it seeds, counts as
# the last poll and holds seed_errors; a batch carries yc_boards, the companies it reads, and poll_job_id, its poll's id.
TOP_POLL = "json_extract(payload, '$.yc_boards') IS NULL"
YC_STOP_KINDS = ("poll_all", "discover_company", "ingest_url", "triage_posting")   # the jobs that read YC pages;
#                                                      index job_yc_stop's WHERE names them too: a new one needs a new index


def yc_limited(conn: sqlite3.Connection) -> str | None:
    """When a 429's Retry-After ends, while it runs: the latest run_after of a queued job deferred `yc_limited`, the
    `after` of a queued YC batch waiting for one, or the `yc_after` an open check wrote in its payload, whatever became
    of that job (issue 1492); None once it has passed. Every job that reads YC defers to it before
    fetching, so no YC request goes out inside the wait (issue 180, §2.3)."""
    until = conn.execute(
        f"""SELECT max(until) FROM (
              SELECT run_after AS until FROM job WHERE state = 'queued' AND json_extract(result, '$.reason') = 'yc_limited'
              UNION ALL
              SELECT json_extract(payload, '$.after') FROM job WHERE state = 'queued' AND kind = 'poll_all'
                AND NOT ({TOP_POLL})
              UNION ALL
              SELECT json_extract(payload, '$.yc_after') FROM job WHERE kind = 'check_open')""").fetchone()[0]
    return until if until is not None and until > now(conn) else None


def yc_stopped(conn: sqlite3.Connection) -> dict | None:
    """The stop a 403 or a second 429 in a row from YC set, while it holds: {status, why, job_id, at}, the newest one
    any YC-reading job recorded (its result's yc_stop, or a parked one's detail.yc_stop) since the latest night's poll
    started; None when there is none, so the next poll clears it (issue 180, §2.3)."""
    since = conn.execute("SELECT max(started_at) FROM job INDEXED BY job_poll"
                         f" WHERE kind = 'poll_all' AND {TOP_POLL}").fetchone()[0]
    row = conn.execute(
        f"""SELECT id, COALESCE(finished_at, started_at) AS at,
                   COALESCE(json_extract(result, '$.yc_stop'), json_extract(result, '$.detail.yc_stop')) AS stop
            FROM job INDEXED BY job_yc_stop
            WHERE kind IN ({', '.join(f"'{k}'" for k in YC_STOP_KINDS)}) AND state IN ('done', 'needs_input')
              AND (json_extract(result, '$.yc_stop') IS NOT NULL OR json_extract(result, '$.detail.yc_stop') IS NOT NULL)
              AND (? IS NULL OR COALESCE(finished_at, started_at) >= ?)
            ORDER BY at DESC, id DESC LIMIT 1""", (since, since)).fetchone()
    if row is None:
        return None
    return {**json.loads(row["stop"]), "job_id": row["id"], "at": row["at"]}


def regate_ready(conn: sqlite3.Connection) -> list[int]:
    """The postings cli regate reads (issue 189, §2.4): untriaged (UNTRIAGED_SQL), not added by hand, not poll_gate
    waiting (gate_on_poll reads those), and never given a triage_posting job, so never sent to triage and never
    overridden. Oldest id first."""
    return [r[0] for r in conn.execute(
        f"""SELECT p.id FROM posting p WHERE {UNTRIAGED_SQL} AND p.source != 'manual'
              AND p.poll_gate IS NOT '{POLL_GATE_WAITING}'
              AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'triage_posting'
                                AND json_extract(j.payload, '$.posting_id') = p.id)
            ORDER BY p.id""")]


def poll_waiting(conn: sqlite3.Connection, *, company_id: int | None = None) -> list[int]:
    """The postings gate 1 still has to read at every poll and discovery, whatever policy.poll_triage says, the ones
    the poller marked while it was false (issue 171, §2.3): poll_gate waiting, still discovered and untriaged, not archived, no triage_posting job ever. Optionally one
    company's. From state, so a run cut off after storing them is gated by the next one; oldest id first."""
    where, args = [f"p.poll_gate = '{POLL_GATE_WAITING}'", "p.state = 'discovered'", "p.triage_verdict IS NULL",
                   "p.archived_at IS NULL", LEAD], []
    if company_id is not None:
        where.append("p.company_id = ?")
        args.append(company_id)
    rows = conn.execute(
        f"""SELECT p.id FROM posting p WHERE {' AND '.join(where)}
              AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'triage_posting'
                                AND json_extract(j.payload, '$.posting_id') = p.id)
            ORDER BY p.id""", args)
    return [r["id"] for r in rows]


def untriaged(conn: sqlite3.Connection, *, company_id: int | None = None,
              posting_id: int | None = None, started: bool = False) -> list[int]:
    """`discovered` postings that need a triage_posting job: none pending,
    fewer than two failed and none dismissed (§2.1). Optionally only one
    company's or one posting. `started`, for work you started from the console,
    asks only that none is pending (§2.1, Dismissing). A posting you added by hand (source manual) is triaged only
    when you ask (Robin, Nov 8): one with no triage job since it last became discovered (its state_changed_at, else
    first_seen) is never returned, so no poll, discovery or add enqueues one, and a job from before it was archived
    never counts as your asking (the check of 156343a); once you have asked, its triage follows these rules. A posting
    the poller marked (poll_gate set: stored under policy.poll_triage false, issue 171) is read the same way, whatever
    the knob says now, except that `started`, your adding it again, is your asking (§5, "you started it")."""
    where, args = ["p.state = 'discovered'", LIVE, f"NOT {UNFILLED_SQL}"], []   # never a link whose page isn't read (issue 1705)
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
              AND ((p.source != 'manual' AND (p.poll_gate IS NULL OR ?)) OR EXISTS (SELECT 1 {jobs_for}
                                                   AND j.created_at >= COALESCE(p.state_changed_at, p.first_seen)))
              AND NOT EXISTS (SELECT 1 {jobs_for} AND j.state IN ({', '.join('?' * len(PENDING))}))
              AND (? OR ((SELECT count(*) {jobs_for} AND j.state = 'failed') < ?
                         AND NOT EXISTS (SELECT 1 {jobs_for} AND j.state = 'dismissed')))
            ORDER BY p.id""", [*args, started, *PENDING, started, TRIAGE_FAILURES])
    return [r["id"] for r in rows]


def triage_payloads(conn: sqlite3.Connection, *, per_company: bool = False, **scope) -> list[dict]:
    """A triage_posting payload per untriaged posting, each inheriting
    skip_gate_1 from that posting's latest triage_posting job, so a re-enqueue
    from state never undoes an override (§2.3, §2.4). `per_company`, a poll's or a discovery's: each company's postings
    held to its room for the night's day, its best first (held_per_company, issue 1028)."""
    ids = untriaged(conn, **scope)
    if per_company:
        ids = held_per_company(conn, ids)
    return [{"posting_id": posting_id, **({"skip_gate_1": True} if overridden(conn, posting_id) else {})}
            for posting_id in ids]


def asked_triage(conn: sqlite3.Connection, posting_id: int) -> list[dict]:
    """The triage payload a one-click Add under policy.add_triage now starts (issue 178, Robin, Nov 19): the add is your
    asking, so a posting you added is triaged too, whatever the Nov 8 rule says of other paths. One payload, its override
    kept, for a posting untriaged, not archived and with no triage pending; else none."""
    row = conn.execute("SELECT * FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if row is None or not untriaged_posting(dict(row)) or pending_triage(conn, posting_id) or unfilled(conn, row):
        return []
    return [{"posting_id": posting_id, **({"skip_gate_1": True} if overridden(conn, posting_id) else {})}]


TONIGHT_RETRIAGE = ("discovered", "triaged", "rejected")   # what a Tonight add triages again, as cli retriage (issue 1017)


def tonight_triage(conn: sqlite3.Connection, posting_id: int) -> tuple[dict | None, str | None]:
    """What a Tonight add of a known posting starts (issue 1017, Robin, Dec 6; §2.1, Overnight; §5), inside the caller's
    transaction: (the triage payload, its override kept, None) or (None, why it starts nothing). The add is his asking,
    so a posting he added is triaged as any other (the Nov 8 rule covers only the automatic paths), and one already
    triaged, triaged or rejected with no triage pending, is triaged again as cli retriage does: back to discovered, its
    verdict kept until the new one lands or the night's unsure cap holds it (§2.4). Nothing starts for a copy (`copy`), an archived posting (`archived`), a
    triage already pending (`pending`), a posting he skipped by hand (`hand_skip`, which Undo skip restores) or one
    past triage, selected, tailored, sent or expired (`past_triage`)."""
    row = get(conn, "posting", posting_id)
    if row["copy_of"] is not None:
        return None, "copy"
    if row["archived_at"] is not None:
        return None, "archived"
    if pending_triage(conn, posting_id):
        return None, "pending"
    if hand_skip(row):
        return None, "hand_skip"
    if row["state"] not in TONIGHT_RETRIAGE:
        return None, "past_triage"
    if row["state"] != "discovered":
        update(conn, "posting", posting_id, {"state": "discovered"})
    return {"posting_id": posting_id, **({"skip_gate_1": True} if overridden(conn, posting_id) else {})}, None


def overridden(conn: sqlite3.Connection, posting_id: int) -> bool:
    """Does the posting's latest triage_posting job carry skip_gate_1: true (§2.4)?"""
    latest = conn.execute(
        """SELECT json_type(payload, '$.skip_gate_1') = 'true' AS skip FROM job
           WHERE kind = 'triage_posting' AND json_extract(payload, '$.posting_id') = ?
           ORDER BY id DESC LIMIT 1""", (posting_id,)).fetchone()
    return bool(latest and latest["skip"])


# The check_evidence jobs for a posting's current triage: a check of an earlier one never counts (§2.4).
_CHECKS_FOR = ("FROM job j WHERE j.kind = 'check_evidence' AND json_extract(j.payload, '$.posting_id') = p.id"
               " AND json_extract(j.payload, '$.triage_at') IS p.triage_at")
CHECK_OFF = "off"                                    # a check that ended with policy.evidence_check false (issue 150, §2.4)
# Why the check has failed for good, counted only where a check could still be to come, so the
# browse table's list never scans the job table for a posting no check reads: 'dismissed' when one
# was dismissed, 'failed' when two failed, 'off' when one ended skipped with the check switched off
# (issue 150), else NULL. One rule, read two ways: _GIVEN_UP asks for one posting's own jobs (job_posting, issue 1827), and
# _GIVEN_UP_JOINED reads _CHECKS, every posting's checks grouped in one pass, which a list joins once (issue 409).
_GIVEN_UP_WHEN = f"""p.evidence_at IS NULL AND p.triage_model IS NOT NULL
                       AND p.triage_verdict IN ({', '.join(f"'{v}'" for v in CHECKED_VERDICTS)})"""   # where one can be


def _given_up(dismissed: str, failed: str, off: str) -> str:
    return f"""CASE WHEN {_GIVEN_UP_WHEN}
                  THEN CASE WHEN {dismissed} THEN 'dismissed'
                            WHEN {failed} >= {CHECK_FAILURES} THEN 'failed'
                            WHEN {off} THEN '{CHECK_OFF}' END
                  END"""


# The same jobs found through job_posting (issue 1827): the + takes the id's column type off, which an index on JSON has not
_CHECKS_OF = _CHECKS_FOR.replace("FROM job j", "FROM job j INDEXED BY job_posting").replace("= p.id", "= +p.id")
_GIVEN_UP = _given_up(f"EXISTS (SELECT 1 {_CHECKS_OF} AND j.state = 'dismissed')",
                      f"(SELECT count(*) {_CHECKS_OF} AND j.state = 'failed')",
                      f"""EXISTS (SELECT 1 {_CHECKS_OF} AND j.state = 'done'
                                  AND json_extract(j.result, '$.skipped') = '{CHECK_OFF}')""")
# A helper's jobs of the postings `among` alone (issue 1389): `among` a list of posting ids written as SQL (_among), read
# through job_posting, the index on a job's posting_id, so a page's rows look up their own jobs and never group every job.
def _of(among: str | None) -> str:
    return f" AND json_extract(payload, '$.posting_id') IN {among}" if among else ""


def _among(ids) -> str:
    """Posting ids as SQL's list, each an integer, so nothing but a number reaches the statement (issue 1389). With no id
    it is `(NULL)`, which matches nothing: SQLite 3.45, the server's, refuses `IN ()` beside INDEXED BY with "no query
    solution" (issue 1888)."""
    return "(" + (", ".join(str(int(i)) for i in ids) or "NULL") + ")"


# Each posting's checks of each triage, grouped once: what _CHECKS_FOR finds for one posting, for all of them (issue 409),
# from job_checks alone, which holds the four values it reads, or a page's own through job_posting (issue 1822).
def _checks(among: str | None = None) -> str:
    about, triage = "CAST(payload ->> '$.posting_id' AS INTEGER)", "payload ->> '$.triage_at'"   # as job_checks holds them
    # min() of a value its whole group shares is that value: named bare, SQLite opens each job's row for it. The CAST
    # around it says the id is an integer, without which a join on it scans every check for each posting
    return f"""SELECT CAST(min({about}) AS INTEGER) AS posting_id, min({triage}) AS triage_at,
                     MAX(state = 'dismissed') AS dismissed, SUM(state = 'failed') AS failed,
                     MAX(CASE WHEN state = 'done' THEN result ->> '$.skipped' = '{CHECK_OFF}' END) AS off
              FROM job INDEXED BY {"job_posting" if among else "job_checks"} WHERE kind = 'check_evidence'{_of(among)} GROUP BY {about}, {triage}"""


_CHECKS = _checks()
_GIVEN_UP_JOINED = _given_up("ck.dismissed", "IFNULL(ck.failed, 0)", "ck.off")


def _asked_sql(scoring: str) -> str:
    """Does the stored triage_scoring hold a part the evidence check would rule (triage._asked, §2.4): a counted met or
    partial part of a scored row whose credit, before the never-claimed rule, is still above 0? has_asked reads the same."""
    return (f"""EXISTS (SELECT 1 FROM json_each({scoring}, '$.rows') r, json_each(r.value, '$.parts') pt
                WHERE json_extract(r.value, '$.scored') AND json_extract(pt.value, '$.counted')
                  AND json_extract(pt.value, '$.status') IN ('met', 'partial')
                  AND COALESCE(json_extract(pt.value, '$.read_credit'), json_extract(pt.value, '$.credit')) > 0)""")


def has_asked(p: dict) -> bool:
    """The posting's triage_scoring holds a part the check would rule, as _asked_sql reads it (Robin, Nov 12, §2.4):
    without one no check is enqueued, since it would rule nothing."""
    return any(r.get("scored") and x.get("counted") and x.get("status") in ("met", "partial")
               and (x["read_credit"] if x.get("read_credit") is not None else x.get("credit") or 0) > 0
               for r in (p["triage_scoring"] or {}).get("rows") or [] for x in r.get("parts") or [])


def unchecked(conn: sqlite3.Connection, *, posting_id: int | None = None) -> list[dict]:
    """A check_evidence payload {posting_id, triage_at} for every posting whose
    check is still to come (§2.1, §2.4): a model apply or consider with at
    least one part to rule (has_asked; a consider with nothing scored has none, Robin, Nov 12),
    in triaged, queued or tailored, no evidence_at, and among
    the checks of its current triage none pending, fewer than two failed and
    none dismissed. Optionally only one posting."""
    where, args = "", []
    if posting_id is not None:
        where, args = " AND p.id = ?", [posting_id]
    rows = conn.execute(
        f"""SELECT p.id, p.triage_at FROM posting p
            WHERE p.triage_model IS NOT NULL
              AND p.triage_verdict IN ({', '.join('?' * len(CHECKED_VERDICTS))})
              AND json_type(p.triage_fields, '$.requirements') = 'array'
              AND json_array_length(p.triage_fields, '$.requirements') > 0
              AND {_asked_sql('p.triage_scoring')}
              AND p.state IN ({', '.join('?' * len(QUEUE_STATES))})
              AND p.evidence_at IS NULL AND {LIVE}{where}
              AND NOT EXISTS (SELECT 1 {_CHECKS_FOR} AND j.state IN ({', '.join('?' * len(PENDING))}))
              AND ({_GIVEN_UP}) IS NULL
            ORDER BY p.id""", [*CHECKED_VERDICTS, *QUEUE_STATES, *args, *PENDING])
    return [{"posting_id": r["id"], "triage_at": r["triage_at"]} for r in rows]


def undiscovered(conn: sqlite3.Connection) -> list[dict]:
    """Active companies with no ats_slug that never had a discover_company job
    with their name (case-insensitive) and url, the careers_url (§2.2)."""
    rows = conn.execute(
        """SELECT c.id FROM company c
           WHERE c.status = 'active' AND c.ats_slug IS NULL
             AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'discover_company'
                               AND json_extract(j.payload, '$.name') = c.name COLLATE NOCASE
                               AND IFNULL(json_extract(j.payload, '$.url'), '') = IFNULL(c.careers_url, ''))
           ORDER BY c.id""")
    return [get(conn, "company", r["id"]) for r in rows]



def unresolved(conn: sqlite3.Connection) -> list[dict]:
    """What the weekly discovery re-runs (§2.2): every company with no ats_slug
    whose status is active or needs_review (dormant is yours to stop) and that
    has no pending discover_company job with its name (case-insensitive)."""
    rows = conn.execute(
        f"""SELECT c.id FROM company c
            WHERE c.ats_slug IS NULL AND c.status IN ('active', 'needs_review')
              AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'discover_company'
                                AND json_extract(j.payload, '$.name') = c.name COLLATE NOCASE
                                AND j.state IN ({', '.join('?' * len(PENDING))}))
            ORDER BY c.id""", PENDING)
    return [get(conn, "company", r["id"]) for r in rows]


def seed_companies(conn: sqlite3.Connection, path: str | Path = DEFAULT_SEED_PATH, *,
                   errors: list | None = None) -> list[int]:
    """Insert each name in the seed list not already in `company`, compared
    case-insensitively, and return the ids inserted (§1). A line may end with a
    URL, its careers_url, which also fills in an existing company that has none.
    A `[wave N]` line starts a group, and every company a line names, inserted or
    existing, gets its line's wave (NULL before any marker); a company named twice
    takes its first line's, and one no line names keeps its own. A line that
    can't be read (a URL with no name before it, a URL with no host, or a line
    starting `[` that is no marker) is skipped and appended to `errors` as {line,
    text, error}; the company lines after a malformed marker, up to the next good
    one, keep their wave. A line naming a company that is dormant with no
    ats_slug (one a pasted posting created, §5) sets it active: the seed list
    follows it; one with a slug, which you stopped by hand, stays dormant.
    poll_all calls this first, then enqueues discover_company from state (§2.2)."""
    entries, wave, keep = [], None, False           # keep: after a malformed marker, the wave is left as it is
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            m = WAVE_MARKER.fullmatch(line)
            if m and 1 <= int(m[1]) <= MAX_WAVE:
                wave, keep = int(m[1]), False
            else:
                keep = True
                if errors is not None:
                    errors.append({"line": number, "text": line,
                                   "error": f"not a wave marker ([wave N], N from 1 to {MAX_WAVE})"})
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
        entries.append((*entry, wave, keep))
    inserted, named = [], set()
    with transaction(conn):
        for name, url, wave, keep in entries:
            cur = conn.execute("INSERT INTO company (name, careers_url) VALUES (?, ?) ON CONFLICT DO NOTHING",
                               (name, url))
            if cur.rowcount:
                inserted.append(cur.lastrowid)
            else:
                if url is not None:
                    conn.execute("UPDATE company SET careers_url = ? WHERE user_id = 1 AND name = ? COLLATE NOCASE"
                                 " AND careers_url IS NULL", (url, name))
                follow(conn, name)
            if name.casefold() not in named:         # the first line naming a company sets its wave
                named.add(name.casefold())
                if not keep:
                    conn.execute("UPDATE company SET wave = ? WHERE user_id = 1 AND name = ? COLLATE NOCASE",
                                 (wave, name))
    return inserted


def follow(conn: sqlite3.Connection, name: str, *, by_him: bool = False) -> None:
    """Set a company that is dormant with no ats_slug, as a pasted posting
    creates one, to active, so polling and discovery take it up; a dormant
    company with a slug was stopped by hand and stays dormant (§1, §5). One he let go on Notifications (drop_company),
    which `review_at` marks, comes back only `by_him`, his adding it again, and with its board when it has one: the
    seed list, which still names it, never brings it back (issue 2073). Its silent nights go back to one, so its alarm
    waits, and a link given with it is still read as a silent board's."""
    conn.execute("UPDATE company SET status = 'active' WHERE user_id = 1 AND name = ? COLLATE NOCASE"
                 " AND status = 'dormant' AND ats_slug IS NULL AND review_at IS NULL", (name,))
    if by_him:
        conn.execute("UPDATE company SET status = 'active', review_reason = NULL, review_at = NULL,"
                     " empty_streak = min(empty_streak, 1) WHERE user_id = 1 AND name = ? COLLATE NOCASE"
                     " AND status = 'dormant' AND review_at IS NOT NULL", (name,))


NOT_IN_REVIEW = {"review_reason": None, "review_at": None}   # a company discovery found, or no longer asks about (issue 2073)


def note_review(conn: sqlite3.Connection, company_id: int, reason: str, **fields) -> None:
    """Why a company's last search found no board, in words the Notifications page shows, and when (issue 2073, §1)."""
    update(conn, "company", company_id, {"review_reason": reason, "review_at": now(conn), **fields})


def set_review(conn: sqlite3.Connection, company_id: int, reason: str) -> None:
    """Discovery gives up on a company: `needs_review`, with why (§2.2)."""
    note_review(conn, company_id, reason, status="needs_review")


def drop_company(conn: sqlite3.Connection, company_id: int) -> list[int]:
    """POST /api/companies/:id/drop (issue 2073, §5), inside the caller's transaction: the company `dormant`, so neither
    polled nor searched, `review_at` marking that he let it go (follow), and its searches that haven't started
    dismissed; one that runs changes nothing once it ends (discover.discover_company). The job ids dismissed."""
    company = get(conn, "company", company_id)
    note_review(conn, company_id, plain.DROPPED_REASON, status="dormant")
    ids = [r[0] for r in conn.execute(
        """SELECT id FROM job INDEXED BY job_claim WHERE state IN ('queued', 'held') AND kind = 'discover_company'
             AND json_extract(payload, '$.name') = ? COLLATE NOCASE ORDER BY id""", (company["name"],))]
    for job_id in ids:
        conn.execute(f"UPDATE job SET state = 'dismissed', finished_at = {NOW}, run_after = NULL WHERE id = ?", (job_id,))
    return ids


def companies_searched_now(conn: sqlite3.Connection) -> set[str]:
    """The names, case folded, of the companies a search waits or runs for (issue 2073): read from the pending jobs alone."""
    return {r[0].casefold() for r in conn.execute(
        """SELECT json_extract(payload, '$.name') FROM job INDEXED BY job_claim
           WHERE state IN ('queued', 'running') AND kind = 'discover_company'""") if isinstance(r[0], str)}


def companies_noticed(conn: sqlite3.Connection, ids) -> dict[int, dict]:
    """company id -> what an opened notification shows of it (issue 2073): its row's short columns, for `ids`."""
    among, given = _ids_sql(ids)
    return {r["id"]: {**dict(r), "searches": json.loads(r["searches"])} for r in conn.execute(
        f"""SELECT id, name, domain, ats, ats_slug, careers_url, status, empty_streak, archived_at, searches,
                   review_reason, review_at FROM company WHERE id IN {among}""", (given,))}


def company_listed(conn: sqlite3.Connection, company_id: int) -> int:
    """How many postings are stored for a company, archived ones and copies aside: read from two indexes (issue 2073)."""
    return conn.execute("""SELECT count(*) FROM posting c INDEXED BY posting_company CROSS JOIN posting p INDEXED BY posting_by_id
                           ON p.id = +c.id WHERE c.company_id = ? AND p.archived_at IS NULL AND p.copy_of IS NULL""",
                        (company_id,)).fetchone()[0]


def postings_noticed(conn: sqlite3.Connection, ids) -> dict[int, dict]:
    """posting id -> what became of a posting an opened notification named (issue 2073), for `ids`."""
    among, given = _ids_sql(ids)
    return {r["id"]: dict(r) for r in conn.execute(
        f"""SELECT p.id, p.title, p.url, p.state, p.archived_at, p.open_result, p.closed_at, c.name AS company
            FROM posting p LEFT JOIN company c ON c.id = p.company_id WHERE p.id IN {among}""", (given,))}


def failed_order(conn: sqlite3.Connection, ids) -> list[int]:
    """The failed jobs among `ids`, the newest failure first (issue 2074)."""
    among, given = _ids_sql(ids)
    return [r[0] for r in conn.execute(f"""SELECT id FROM job WHERE id IN {among} AND state = 'failed'
                                           ORDER BY finished_at DESC, id DESC""", (given,))]


def failed_noticed(conn: sqlite3.Connection, ids) -> list[dict]:
    """What an opened notification shows of the failed jobs `ids`, newest first (issue 2074): each job's row, its
    company, its posting's short columns, its application's, what its model calls spent, and `later`, the state of its
    newest later run that he didn't cancel, None with none. A job that isn't failed is left out."""
    among, given = _ids_sql(ids)
    rows = conn.execute(
        f"""SELECT job.id, job.kind, job.payload, job.error, job.attempts, job.finished_at AS at,
                   COALESCE((SELECT l.state {_LATER_WITH} AND l.state != 'dismissed' ORDER BY l.id DESC LIMIT 1),
                            (SELECT l.state {_LATER_WITHOUT} AND l.state != 'dismissed' ORDER BY l.id DESC LIMIT 1),
                            (SELECT l.state {_LATER_DRAFT} AND l.state != 'dismissed' ORDER BY l.id DESC LIMIT 1)) AS later,
                   (SELECT SUM(COALESCE(cost, timeout_cost, 0)) FROM llm_call WHERE job_id = job.id AND job_id > 0) AS spent,
                   p.id AS posting_id, p.title, p.state AS posting_state, p.archived_at, p.source, p.jd_fetched_at,
                   p.triage_verdict, COALESCE(c.id, n.id) AS company_id,
                   COALESCE(c.name, n.name, json_extract(job.payload, '$.name')) AS company,
                   COALESCE(c.status, n.status) AS company_status, COALESCE(c.ats_slug, n.ats_slug) AS ats_slug
            FROM job LEFT JOIN posting p ON p.id = json_extract(job.payload, '$.posting_id')
            LEFT JOIN company c ON c.id = COALESCE(p.company_id, json_extract(job.payload, '$.company_id'))
            LEFT JOIN company n ON c.id IS NULL AND n.name = json_extract(job.payload, '$.name') COLLATE NOCASE
            WHERE job.id IN {among} AND job.state = 'failed' ORDER BY job.finished_at DESC, job.id DESC""", (given,))
    out = [{**dict(r), "payload": json.loads(r["payload"] or "{}")} for r in rows]
    newest = newest_applications(conn, {j["posting_id"] for j in out} - {None})
    for j in out:
        then = (j["payload"].get("then") or {}).get("payload") or {}
        asked = j["payload"].get("application_id") or then.get("application_id")
        j["application"] = _application_noticed(conn, asked or (newest.get(j["posting_id"]) or {}).get("id"))
    return out


def _application_noticed(conn: sqlite3.Connection, application_id) -> dict | None:
    """{id, sent, gone, page, edited} of an application a failed job worked on: whether it was sent, its posting's form
    closed, it has a page, and the questions whose answers he edited."""
    row = conn.execute("""SELECT id, submitted_at IS NOT NULL AS sent, resume_path IS NOT NULL AS page,
                                 IFNULL(json_extract(form, '$.gone'), 0) AS gone, json_extract(answers, '$.edits') AS edits
                          FROM application WHERE id = ?""", (application_id,)).fetchone()
    return None if row is None else {"id": row["id"], "sent": bool(row["sent"]), "gone": bool(row["gone"]),
                                     "page": bool(row["page"]), "edited": set(json.loads(row["edits"] or "{}"))}


def triage_again(conn: sqlite3.Connection, pol: dict, posting_id: int) -> str | None:
    """What triages an untriaged posting again with no click, after its triage failed (issue 2074): `poll`, the next
    check for new jobs (untriaged: fewer than TRIAGE_FAILURES failed; never while the poller is paused or
    policy.poll_triage is off), else `night`, the next night run while it is on (its rows, _night_sql, which count no
    failures; the poller's marked postings only under policy.night_poller), else None. Either holds it to its company's
    room for the night (§2.4, Spend per company), which this doesn't count."""
    from jobagent import jobs, llm                    # both import this module: on use
    if llm.poll_triage(pol) and not llm.poller_paused(pol) and untriaged(conn, posting_id=posting_id):
        return "poll"
    n = llm.tonight(conn, pol)
    if n["on"] and n["budget"] is not None:
        night = jobs.next_night(n["start"])          # none has tried it since a start still to come
        which = f"p.id = {int(posting_id)}" + ("" if llm.night_poller(pol) else " AND p.poll_gate IS NULL")
        if conn.execute(_night_sql(conn, which, "p.id", pol), (*PENDING, night, night)).fetchone():
            return "night"
    return None


WAITS_ON_CONNECTION = "state IN ('queued', 'running') AND connection_deferred_at IS NOT NULL"   # the connection_errors alarm's jobs


def outage_since(conn: sqlite3.Connection) -> str | None:
    """When the outage the waiting jobs met began, None when none waits (§2.1, Connection errors): a job deferred while
    others wait takes it, so the alarm and its notification stay one until the last of them gets through (issue 2156)."""
    return conn.execute(f"SELECT min(connection_deferred_at) FROM job WHERE {WAITS_ON_CONNECTION}").fetchone()[0]


# a job the day's ceiling held only while the day's batch requests are out, which may go on the same day
# (llm.lift_held_day), while one still is: once the last is answered and the job still waits, it waits for the day's reset
# (issue 2173). A request not yet answered has no llm_call_id, so batch_request_call finds those alone.
HELD_FOR_BATCH = """(json_extract(result, '$.day') IS NOT NULL AND EXISTS (
    SELECT 1 FROM batch_request
    WHERE llm_call_id IS NULL AND state IN ('pending', 'sent') AND night_of IS NULL))"""


def waiting_noticed(conn: sqlite3.Connection, kind: str, limit: int) -> list[dict]:
    """The first `limit` jobs an opened `daily_ceiling` or `connection_errors` names (issue 2074), the same jobs the alarm
    counts, by company, then by what they do: {id, kind, state, run_after, sooner, company, title, posting_id}, `sooner`
    1 for one held only while batch requests are out and one still is, which may run before the day resets (issues 2156, 2173)."""
    waits = ("state = 'queued' AND json_extract(result, '$.reason') = 'daily_cost_ceiling'" if kind == "daily_ceiling" else
             WAITS_ON_CONNECTION)
    return [dict(r) for r in conn.execute(
        f"""SELECT j.id, j.kind, j.state, COALESCE(j.run_after, j.told) AS run_after, j.sooner, p.title, p.id AS posting_id,
                   COALESCE(c.name, j.name) AS company
            FROM (SELECT id, kind, state, run_after, json_extract(result, '$.run_after') AS told, {HELD_FOR_BATCH} AS sooner,
                         json_extract(payload, '$.posting_id') AS posting_id, json_extract(payload, '$.company_id') AS company_id,
                         json_extract(payload, '$.name') AS name FROM job WHERE {waits}) j
            LEFT JOIN posting p INDEXED BY posting_search ON p.id = j.posting_id
            LEFT JOIN company c ON c.id = COALESCE(p.company_id, j.company_id)
            ORDER BY company IS NULL, company COLLATE NOCASE, j.kind, j.id LIMIT ?""", (limit,))]


def oldest_unsure(conn: sqlite3.Connection) -> dict | None:
    """The unsure posting that has waited longest (unsure_waiting), by title and company; None with none (issue 2073)."""
    row = conn.execute(
        f"""SELECT p.title, (SELECT name FROM company WHERE id = p.company_id) AS company
            FROM posting p INDEXED BY posting_unsure WHERE {UNTRIAGED_SQL} AND {_UNSURE} IS NOT NULL
              AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL ORDER BY p.title_read ->> '$.at' LIMIT 1""").fetchone()
    return None if row is None else dict(row)


def comparable(text: str | None) -> str:
    """A company name or title as the near-duplicate check compares it (§5):
    case-folded, each run of non-alphanumerics one space."""
    return " ".join(re.sub(r"[\W_]+", " ", (text or "").casefold()).split())


def postings_like(conn: sqlite3.Connection, company: str, title: str) -> list[dict]:
    """Every posting, in any state, whose company name and title compare equal
    to these (comparable), newest id first: a pasted posting's near duplicates,
    each with the state of its pending triage job or None, whether it is archived, and the posting it copies, `copy_of`,
    since bring_back never triages a copy (§5; issue 1129)."""
    want = (comparable(company), comparable(title))
    rows = conn.execute("SELECT p.id, c.name AS company, p.title, p.state, p.triage_verdict, p.url, p.copy_of,"
                        f" CASE WHEN p.source IN {_in(POLLER_SOURCES)} THEN 'poller' ELSE 'you' END AS added_by,"
                        " p.archived_at IS NOT NULL AS archived FROM posting p"
                        " JOIN company c ON c.id = p.company_id WHERE p.user_id = 1 ORDER BY p.id DESC").fetchall()
    like = [dict(r) for r in rows if (comparable(r["company"]), comparable(r["title"])) == want]
    for row in like:
        row["archived"] = bool(row["archived"])
        pending = pending_triage(conn, row["id"])
        row["pending"] = pending["state"] if pending else None
    return like


def pending_triage(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest pending triage_posting job, {id, state}, or None (§2.1, §5)."""
    found = conn.execute(
        f"""SELECT id, state FROM job WHERE kind = 'triage_posting' AND json_extract(payload, '$.posting_id') = ?
            AND state IN ({', '.join('?' * len(PENDING))}) ORDER BY id DESC LIMIT 1""",
        (posting_id, *PENDING)).fetchone()
    return dict(found) if found else None


def pending_form_job(conn: sqlite3.Connection, application_id: int) -> dict | None:
    """The application's newest tailor_answer job still to finish, or None: the form questions' job (§2.1, §5)."""
    found = conn.execute(f"""SELECT id FROM job WHERE kind = 'tailor_answer' AND state IN ({', '.join('?' * len(PENDING))})
                             AND json_extract(payload, '$.application_id') = ? ORDER BY id DESC LIMIT 1""",
                         (*PENDING, application_id)).fetchone()
    return get(conn, "job", found["id"]) if found else None


def pending_form_research(conn: sqlite3.Connection, application_id: int, draft: str) -> dict | None:
    """The newest research_company still to finish whose `then` is this application's tailor_answer with this `draft`,
    or None: a Draft again waiting on the company's research (research.ahead; issue 1125)."""
    found = conn.execute(f"""SELECT id FROM job WHERE kind = 'research_company' AND state IN ({', '.join('?' * len(PENDING))})
                             AND json_extract(payload, '$.then.kind') = 'tailor_answer'
                             AND json_extract(payload, '$.then.payload.application_id') = ?
                             AND json_extract(payload, '$.then.payload.draft') = ? ORDER BY id DESC LIMIT 1""",
                         (*PENDING, application_id, draft)).fetchone()
    return get(conn, "job", found["id"]) if found else None


def pending_form_jobs(conn: sqlite3.Connection) -> dict[int, dict]:
    """Every application's tailor_answer still to finish, {application_id: {standing, parked}}, in one query for a list.
    `standing`, the newest but for a parked text of the form (`of_form`; tailor.standing_form_job's rule), {id, state,
    night, asked} or None: `night`, the job's overnight flag, says a held one waits for the night's batch (issue 893), and
    `asked` that a batch request of it was already sent or answered (batch_asked; issue 936). `parked`, the ID of the
    parked text when it is the newest of all, what a Redraft is refused for (pending_form_job), else None."""
    out: dict[int, dict] = {}
    for r in conn.execute(f"""SELECT id, state, overnight, json_extract(payload, '$.application_id') AS application_id,
                              state = 'needs_input' AND json_extract(payload, '$.of_form') IS NOT NULL AS text,
                              EXISTS (SELECT 1 FROM batch_request r WHERE r.job_id = job.id AND r.state IN ('sent', 'done'))
                                AS asked
                              FROM job
                              WHERE kind = 'tailor_answer' AND state IN ({', '.join('?' * len(PENDING))}) ORDER BY id""", PENDING):
        found = out.setdefault(r["application_id"], {"standing": None, "parked": None})
        if r["text"]:
            found["parked"] = r["id"]
        else:
            found.update(parked=None, standing={"id": r["id"], "state": r["state"], "night": bool(r["overnight"]),
                                                "asked": bool(r["asked"])})
    return out


def latest_job(conn: sqlite3.Connection, kind: str, posting_id: int) -> dict | None:
    """The posting's newest job of this kind, {id, state}, or None (§2.6, §5)."""
    found = conn.execute("""SELECT id, state FROM job WHERE kind = ?
                            AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC LIMIT 1""",
                         (kind, posting_id)).fetchone()
    return dict(found) if found else None


def latest_tailor(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    return latest_job(conn, "tailor_resume", posting_id)


def pending_tailor(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest tailor_resume job, when it is still to finish (§5)."""
    found = latest_tailor(conn, posting_id)
    return found if found and found["state"] in PENDING else None


OUTSIDE_SAID = "Sent outside Jobigent"                 # where a resume is shown, for a send with none (issue 2516, §5)
# The applications neither sent nor with a page: what "It wasn't sent" leaves of a send recorded with no resume, kept for
# its notes and its undone outcomes and used again by the next send or page; no list shows one (issue 2516, §5)
HOLLOW = """(SELECT h.id FROM application h INDEXED BY application_pages
             WHERE (h.resume_path IS NOT NULL) = 0 AND h.submitted_at IS NULL)"""


def outside_said(app: dict) -> str | None:
    """OUTSIDE_SAID for an application sent with no page of Jobigent's, else None (issue 2516, §5)."""
    return OUTSIDE_SAID if app["submitted_at"] is not None and not app["resume_path"] else None


def unsent_application(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest application not yet sent, or None (§2.6)."""
    found = conn.execute("SELECT id FROM application WHERE posting_id = ? AND submitted_at IS NULL ORDER BY id DESC LIMIT 1",
                         (posting_id,)).fetchone()
    return get(conn, "application", found["id"]) if found else None


def pending_review(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest review_resume job, when it is still to finish (§5)."""
    found = latest_job(conn, "review_resume", posting_id)
    return found if found and found["state"] in PENDING else None


def reviews_older_page(conn: sqlite3.Connection, posting_id: int, job_id: int) -> bool:
    """Did this review start on a page the posting's current one has since replaced (§5; issue 2323)? A review reads its
    page as it starts and writes nothing once another landed (`resume_changed`, §2.6). True only for a running job, when
    the job that landed the current page finished after it started; one not running reads the page it finds."""
    return conn.execute("""SELECT 1 FROM job r JOIN job l ON l.kind IN ('tailor_resume', 'revise_resume') AND l.state = 'done'
                             AND json_extract(l.payload, '$.posting_id') = ? AND l.finished_at > r.started_at
                           WHERE r.id = ? AND r.state = 'running' AND json_extract(l.result, '$.resume_path') =
                             (SELECT resume_path FROM application WHERE posting_id = ? AND submitted_at IS NULL
                              ORDER BY id DESC LIMIT 1) LIMIT 1""", (posting_id, job_id, posting_id)).fetchone() is not None


def parked_reviews(conn: sqlite3.Connection, ids) -> set[int]:
    """The postings among `ids` whose newest review_resume job is parked, which POST /api/review refuses (pending_review's
    rule, in one query; issue 2146, §5)."""
    ids = sorted(set(ids))
    if not ids:
        return set()
    return {r[0] for r in conn.execute(
        """SELECT json_extract(payload, '$.posting_id') AS about, state, MAX(id) FROM job INDEXED BY job_posting
           WHERE json_extract(payload, '$.posting_id') IN (SELECT value FROM json_each(?)) AND kind = 'review_resume'
           GROUP BY about""", (json.dumps(ids),)) if r[1] == "needs_input"}


CHAIN = "chain"                                       # the payload key a chain job carries (§2.1, The chain)
# A tailor_resume's payload key: the posting's state before the pick queued it, and the archive mark the pick cleared,
# {state, archived_at?}, so Cancel puts back exactly what the pick changed (§2.1, Cancelling; fix round 4 of #23).
PICKED_FROM = "picked_from"


def chain_tailor(conn: sqlite3.Connection, posting_id: int, *, me: int | None = None) -> dict | None:
    """The tailor_resume payload a chain triage or check enqueues for its posting, or None
    (§2.1, The chain): the posting live, triaged or selected (queued) with no tailor pending,
    its verdict apply or consider, its location_fit not non_us, no résumé sent, and its
    evidence check landed or none to come, none pending but `me`, the check asking."""
    p = get(conn, "posting", posting_id)
    if p["archived_at"] is not None or p["state"] not in ("triaged", "queued"):
        return None
    if p["triage_verdict"] not in CHECKED_VERDICTS or (p["triage_fields"] or {}).get("location_fit") == "non_us":
        return None
    if unchecked(conn, posting_id=posting_id) or pending_tailor(conn, posting_id) or sent_application(conn, posting_id):
        return None
    checking = conn.execute(
        f"""SELECT 1 FROM job WHERE kind = 'check_evidence' AND json_extract(payload, '$.posting_id') = ?
            AND json_extract(payload, '$.triage_at') IS ? AND state IN ({', '.join('?' * len(PENDING))})
            AND id IS NOT ?""", (posting_id, p["triage_at"], *PENDING, me)).fetchone()
    return None if checking else {"posting_id": posting_id, CHAIN: True}


def chain_review(conn: sqlite3.Connection, posting_id: int | None) -> dict | None:
    """The review_resume payload a chain tailor enqueues, or None (§2.1, The chain): the
    posting live and tailored, its newest unsent application with a page and no review,
    and no review pending."""
    if type(posting_id) is not int:
        return None
    p = get(conn, "posting", posting_id)
    if p["archived_at"] is not None or p["state"] != "tailored" or pending_review(conn, posting_id):
        return None
    application = unsent_application(conn, posting_id)
    if application is None or not application["resume_path"] or application["review_score"] is not None:
        return None
    return {"posting_id": posting_id, CHAIN: True}


REVISE_WAITING = "revise_waiting"                    # a revised page waiting for Use revised or Keep current: the job's reason (§2.6)


def projected_page(conn: sqlite3.Connection, posting_id: int, resume_path: str | None) -> float | None:
    """The projected score of the page at `resume_path` when a structural Revise landed it (issue #96): the score the
    review the Revise started from projects for the bullets it prints, which the console shows marked as projected until
    the page has a review of its own. None for any other page."""
    if not resume_path:
        return None
    found = conn.execute("""SELECT json_extract(result, '$.projected') FROM job WHERE kind = 'revise_resume' AND state = 'done'
                            AND json_extract(payload, '$.posting_id') = ? AND json_extract(result, '$.resume_path') = ?
                            AND json_extract(result, '$.structural') ORDER BY id DESC LIMIT 1""", (posting_id, resume_path)).fetchone()
    return found[0] if found else None


def revise_is_waiting(job: dict | None) -> bool:
    """Is this a revise job whose page waits beside the current one? (§2.6, §5)"""
    return bool(job) and job["kind"] == "revise_resume" and job["state"] == "needs_input" and (job["result"] or {}).get("reason") == REVISE_WAITING


def pending_revise(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """The posting's newest revise_resume job, when it is still to finish (§5)."""
    found = latest_job(conn, "revise_resume", posting_id)
    return found if found and found["state"] in PENDING else None


def waiting_page_rescored(conn: sqlite3.Connection, posting_id: int, score: float, review: dict | None = None) -> None:
    """A Review of the current page while a revised page waits: the job's `earlier_score`, and its

left out of the public code: the working candidate's own material
"""
    pending = pending_revise(conn, posting_id)
    job = get(conn, "job", pending["id"]) if pending else None
    if revise_is_waiting(job):
        job["result"]["detail"]["earlier_score"] = score
        if review is not None:
            job["result"]["detail"]["earlier_review"] = review
        update(conn, "job", job["id"], {"result": job["result"]})


def review_refusal(conn: sqlite3.Connection, posting: dict) -> str | None:
    """Why review_resume can't run on this posting, or None: it reviews a tailored
    posting's unsent application, and never a résumé already sent (§2.1, §5)."""
    if sent_application(conn, posting["id"]):
        return "sent_application"
    if posting["state"] != "tailored":
        return posting["state"]
    if not (posting["jd_text"] or "").strip():
        return "no_posting_text"
    application = unsent_application(conn, posting["id"])
    return None if application and application["resume_path"] else "no_application"


def sent_application(conn: sqlite3.Connection, posting_id: int) -> bool:
    return conn.execute("SELECT 1 FROM application WHERE posting_id = ? AND submitted_at IS NOT NULL LIMIT 1",
                        (posting_id,)).fetchone() is not None


# The jobs Archive dismisses (#167, §2.1): pending, never running. A running one finishes and the claim dismisses its
# successors, as it dismisses any job naming an archived posting.
ARCHIVE_DISMISSES = ("queued", "held", "waiting", "needs_input")


def dismiss_archived_jobs(conn: sqlite3.Connection, posting_id: int) -> list[int]:
    """Archive's dismissal (#167, §2.1), inside the caller's transaction: every job whose payload.posting_id names the
    posting and that is queued, held, waiting on a batch or parked goes to dismissed, finished now, its result kept
    with archived: true as migration 17 marked its own (a missing result reads as {}, one that isn't an object is kept
    under result); a waiting job's batch request is ended, so one not yet sent never is. A revise job whose revised page
    waits (revise_is_waiting) is left as it is, since dismissing it would strand its work folder: Use revised or Keep
    current still settles it, archived or not (issue 211). The ids dismissed."""
    states = ", ".join(f"'{s}'" for s in ARCHIVE_DISMISSES)
    ids = [r[0] for r in conn.execute(
        f"SELECT id FROM job WHERE state IN ({states}) AND json_extract(payload, '$.posting_id') = ? ORDER BY id",
        (posting_id,)) if not revise_is_waiting(get(conn, "job", r[0]))]
    for job_id in ids:
        conn.execute(f"""UPDATE job SET state = 'dismissed', finished_at = {NOW}, run_after = NULL,
               result = json_set(CASE WHEN json_type(COALESCE(result, '{{}}')) = 'object' THEN COALESCE(result, '{{}}')
                                      ELSE json_object('result', json(result)) END, '$.archived', json('true'))
               WHERE id = ?""", (job_id,))
        end_requests(conn, job_id)
    return ids


def archive_posting(conn: sqlite3.Connection, posting_id: int) -> list[int]:
    """The archive (§1, §5), inside the caller's transaction: archived_at set, nothing else on the posting changed, and
    its pending jobs dismissed (dismiss_archived_jobs). The ids dismissed. POST /api/postings/:id/archive and a company's
    pick (pick_places, issue 230) both archive through it."""
    update(conn, "posting", posting_id, {"archived_at": STAMP})
    return dismiss_archived_jobs(conn, posting_id)


# ------------------------------------------------------------- a company's places (§2.5, issue 230)

# The job states that make a company's pick wait (issue 230, fix round 1): a triage or check that will run. A parked
# one doesn't, nor a held one, which runs only when you release the backlog, and its own end picks again.
PICK_WAITS = ("queued", "running", "waiting")
PICK_KINDS = ("triage_posting", "check_evidence")


PICK_WAITED = "pick_waited"                         # the mark on a running triage or check whose pick waited (§2.5)


def pick_waits(conn: sqlite3.Connection, posting_id: int, company_id: int) -> bool:
    """Does another live posting of this company (LIVE: not archived, no copy) still have a triage or check that will
    run (§2.5, issue 230, fix round 1): a triage_posting or check_evidence job naming one of its live postings but
    `posting_id`, queued, running or waiting on a batch? A job naming an archived posting or a copy never runs (the claim
    dismisses it), so it never holds the pick. A running one already past its own pick, which waited (PICK_WAITED in its
    result, mark_pick_waited), doesn't hold it either: it will never pick, so with triage slots running at once the
    last of a company's triages to reach its pick picks, and only it (§2.5, issue 376). Read under the write lock."""
    return conn.execute(
        f"""SELECT 1 FROM job WHERE kind IN ({', '.join('?' * len(PICK_KINDS))})
              AND state IN ({', '.join('?' * len(PICK_WAITS))})
              AND NOT (state = 'running' AND json_extract(result, '$.{PICK_WAITED}') IS 1)
              AND CAST(json_extract(payload, '$.posting_id') AS INTEGER) IN (
                SELECT p.id FROM posting p WHERE p.company_id = ? AND p.id != ? AND {LIVE})
            LIMIT 1""", (*PICK_KINDS, *PICK_WAITS, company_id, posting_id)).fetchone() is not None


def mark_pick_waited(conn: sqlite3.Connection, job_id: int | None) -> None:
    """Mark a running triage or check as past its pick, which waited (§2.5, issue 376), inside the caller's
    transaction, the one that found pick_waits true. A claim, a retry or a deferral clears `result`, so the mark lasts
    only for the run that made it."""
    if job_id is not None:
        conn.execute(f"UPDATE job SET result = json_set(result, '$.{PICK_WAITED}', json('true'))"
                     " WHERE id = ? AND state = 'running'", (job_id,))


def pick_waited(conn: sqlite3.Connection, job_id: int) -> bool:
    """Did this job's run already reach its pick and wait (mark_pick_waited)? Then its end never picks (§2.5)."""
    row = conn.execute(f"SELECT json_extract(result, '$.{PICK_WAITED}') IS 1 FROM job WHERE id = ?", (job_id,)).fetchone()
    return bool(row and row[0])


def pick_places(conn: sqlite3.Connection, company_id: int, pol: dict) -> dict:
    """A company's places picked (§2.5, issue 230), inside the caller's transaction: at most
    policy.max_applications_per_company, the variant rule over every place. The company's open applications take theirs
    first, as the queue counts them; then its live postings selected (queued, tailored); then the ones you added
    (source manual) or brought back from the archive by hand (kept_at set, issue 237); then its other live
    apply and consider postings, location_fit not non_us; each in the queue's order
    (wave, titles without Senior, Sr or Lead first, apply before consider, fit descending, newest first). Every other
    live apply or consider posting it read, not selected, not yours, not brought back and with no sent application, is archived
    (archive_posting), its pending jobs dismissed. {picked, archived}: posting ids, picked in the order they took a place."""
    limit, differ = pol["max_applications_per_company"], pol["second_must_differ_by_variant"]
    cutoff = _ago(conn, 24 * pol["reapply_cooldown_days"])
    held, placed = [], set()
    for r in conn.execute(                           # open: as the queue reads them (§2.5), one per posting
            """SELECT DISTINCT p.id, p.variant FROM application a JOIN posting p ON p.id = a.posting_id
               WHERE p.company_id = ? AND a.submitted_at > ? AND a.outcome != 'turned_down' ORDER BY p.id""",
            (company_id, cutoff)):
        held.append(r["variant"])
        placed.add(r["id"])
    rows = [dict(r) for r in conn.execute(
        f"""SELECT p.id, p.state, p.source, p.variant, p.title, p.kept_at IS NOT NULL AS kept FROM posting p
            WHERE p.company_id = ? AND {LIVE} AND (p.state IN ({', '.join('?' * len(SELECTED_STATES))})
              OR (p.state = 'triaged' AND p.triage_verdict IN ({', '.join('?' * len(CHECKED_VERDICTS))})
                  AND json_extract(p.triage_fields, '$.location_fit') IS NOT 'non_us'))
            ORDER BY {verdict_rank('p.triage_verdict')}, ({fit_sql('p')}) IS NULL, ({fit_sql('p')}) DESC,
                     p.first_seen DESC, p.id DESC""", (company_id, *SELECTED_STATES, *CHECKED_VERDICTS))]
    # Selected first, then yours, then the rest; within each, titles without Senior, Sr or Lead first (the queue's own
    # order, §2.5; a company's postings share its wave), the stable sort keeping the verdict, fit and date order.
    for r in rows:
        r["yours"] = r["source"] == roles.MANUAL or bool(r["kept"])
    rows.sort(key=lambda r: (0 if r["state"] in SELECTED_STATES else 1 if r["yours"] else 2,
                             senior_title(r["title"])))
    picked, archived = [], []
    for r in rows:
        if r["id"] in placed:                        # its place is held through an open application already
            continue
        refused = len(held) >= limit or (differ and r["variant"] is not None and r["variant"] in held)
        if not refused:
            held.append(r["variant"])
            picked.append(r["id"])
        elif r["state"] == "triaged" and not r["yours"] and not sent_application(conn, r["id"]):
            archive_posting(conn, r["id"])
            archived.append(r["id"])
    return {"picked": picked, "archived": archived}


# ------------------------------------------------------------- a full company (§2.5, issue 983)

COMPANY_FULL = "company full"                       # a triage or check's `skipped` when its company has no place left
UNSURE_CAP = "unsure_cap"                           # a triage's `held` when the night's unsure places are gone (issue 1698)
UNSURE_CAP_SAID = "not triaged: unsure title, the night's places are taken"   # its words in Activity (issue 1787)
# A triaged apply or consider posting still waiting for its evidence check, as the queue reads it (evidence_read
# pending, §2.5): it holds no place yet, since the check may make it a skip (issue 1127, from #1009's review).
_CHECK_PENDING = f"""(p.triage_model IS NOT NULL AND p.evidence_at IS NULL
                     AND json_type(p.triage_fields, '$.requirements') = 'array'
                     AND json_array_length(p.triage_fields, '$.requirements') > 0
                     AND {_asked_sql('p.triage_scoring')}
                     AND (SELECT {_GIVEN_UP_JOINED} FROM ck WHERE ck.posting_id = p.id AND ck.triage_at IS p.triage_at) IS NULL)"""


# The sent applications, then each one's posting, neither's row opened (issue 1822): a WHERE on submitted_at goes with it.
_SENT_POSTINGS = ("application a INDEXED BY application_sent CROSS JOIN posting p INDEXED BY posting_by_id"
                  " ON p.id = a.posting_id")


def _places_sql(pol: dict) -> str:
    """Every (company_id, id, variant, opened) holding or waiting for one of its company's places, as pick_places and
    the queue read them (§2.5, issues 983 and 1127): its open applications (sent under the cooldown ago, not turned down),
    opened 1; then its live postings selected, and its live triaged apply and consider postings, location_fit not non_us,
    past their evidence check (none still to come, _CHECK_PENDING; with policy.evidence_check false none ever is, since
    the check rules nothing), opened 0. A posting with an open application may appear twice, once each way;
    places_by_company counts it once. The checks are read from ck, every posting's checks grouped once (_CHECKS), which
    places_by_company builds once for the statement, never scanned per posting (issue 1187: GET /api/tonight's budget).
    CROSS JOIN reads the applications first, and each half reads its own index alone, posting_by_id and posting_places,
    but for a posting whose check may be to come, whose row holds the parts it would rule (issues 1491 and 1822)."""
    hours = 24 * int(pol["reapply_cooldown_days"])
    waits = f" AND NOT {_CHECK_PENDING}" if pol.get("evidence_check") is not False else ""
    return f"""SELECT p.company_id, p.id, p.variant, 1 AS opened FROM {_SENT_POSTINGS}
              WHERE a.submitted_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-{hours} hours') AND a.outcome != 'turned_down'
            UNION SELECT p.company_id, p.id, p.variant, 0 AS opened FROM posting p INDEXED BY posting_places
              WHERE {LIVE} AND p.state IN ({', '.join(repr(s) for s in QUEUE_STATES)})
                AND (p.state IN ({', '.join(repr(s) for s in SELECTED_STATES)})
                OR (p.state = 'triaged' AND p.triage_verdict IN ({', '.join(repr(v) for v in CHECKED_VERDICTS)})
                    AND CAST(json_extract(p.triage_fields, '$.location_fit') AS TEXT) IS NOT 'non_us'{waits}))"""


def places_by_company(conn: sqlite3.Connection, pol: dict, *, company_id: int | None = None,
                      besides: int | None = None) -> dict[int, int]:
    """How many places each company holds (§2.5, issues 983 and 1127), the variant rule applied as the queue applies
    it (queue_and): its open applications each take one, every variant they used held; then each other posting
    _places_sql reads takes one unless policy.second_must_differ_by_variant is on and its variant is already held, a
    posting with no variant always taking one. Each posting counted once, `besides` left out; only `company_id`'s when
    given, with only its own triaged postings' checks read, through job_posting (issue 1491). A company holding none is absent."""
    where, args, checks = "company_id IS NOT NULL AND id IS NOT ?", [besides], _CHECKS
    if company_id is not None:
        where += " AND company_id = ?"
        args.append(company_id)
        checks = _checks(f"(SELECT +id FROM posting WHERE company_id = {int(company_id)} AND state = 'triaged')")
    rows = conn.execute(f"WITH ck AS MATERIALIZED ({checks}) SELECT company_id, id, variant, opened FROM ({_places_sql(pol)}) WHERE {where}"
                        " ORDER BY company_id, opened DESC, id", args).fetchall()
    differ = pol["second_must_differ_by_variant"]
    seen: dict[int, set] = {}
    held: dict[int, set] = {}
    count: dict[int, int] = {}
    for r in rows:                                   # each company's open applications come first (opened DESC)
        c, ids, variants = r["company_id"], seen.setdefault(r["company_id"], set()), held.setdefault(r["company_id"], set())
        if r["id"] in ids:                           # its place is held through an open application already
            continue
        ids.add(r["id"])
        if not r["opened"] and differ and r["variant"] is not None and r["variant"] in variants:
            continue                                 # refused under the variant rule: it takes no place
        variants.add(r["variant"])
        count[c] = count.get(c, 0) + 1
    return count


def company_places(conn: sqlite3.Connection, company_id: int, pol: dict, *, besides: int | None = None) -> int:
    """How many of its places a company holds (places_by_company, §2.5, issues 983 and 1127): its open applications,
    its live postings selected and its live triaged apply and consider postings past their check, location_fit not
    non_us, each posting once, `besides` left out, the variant rule applied as the queue applies it."""
    return places_by_company(conn, pol, company_id=company_id, besides=besides).get(company_id, 0)


def company_full(conn: sqlite3.Connection, posting: dict, pol: dict) -> bool:
    """Does the posting's company already hold policy.max_applications_per_company places without it (company_places),
    so a triage or check of it would only pay for a posting its pick archives (§2.5, issue 983)? A posting still waiting
    for its evidence check fills no place (issue 1127). Never for a posting with no company, one you added (source
    manual) or one you brought back (kept_at set)."""
    if posting["company_id"] is None or posting["source"] == roles.MANUAL or posting["kept_at"] is not None:
        return False
    return company_places(conn, posting["company_id"], pol, besides=posting["id"]) >= pol["max_applications_per_company"]


def full_companies(conn: sqlite3.Connection, pol: dict) -> list[int]:
    """Every company that holds policy.max_applications_per_company places (places_by_company), read once, in id
    order (§2.1, Overnight; issues 983 and 1127)."""
    limit = int(pol["max_applications_per_company"])
    return sorted(c for c, n in places_by_company(conn, pol).items() if n >= limit)


def not_full_sql(conn: sqlite3.Connection, pol: dict) -> str:
    """A WHERE term over posting p: its company is not full (company_full), or the posting is yours, brought back or has
    no company. Every company's places read once (full_companies), for the night's run (§2.1, Overnight; issue 983)."""
    held = getattr(_ONCE, "nights", None) is not None   # inside read_once: read once a request (issue 1389)
    if held and getattr(_ONCE, "full", None) is not None:
        full = _ONCE.full
    else:
        full = full_companies(conn, pol)
        if held:
            _ONCE.full = full
    if not full:
        return "1"
    return (f"(p.source = '{roles.MANUAL}' OR p.kept_at IS NOT NULL OR p.company_id IS NULL"
            f" OR p.company_id NOT IN ({', '.join(str(int(c)) for c in full)}))")


# ------------------------------------------------------------- spend per company (§2.4, issue 1028)

TRIAGE_COUNTS = ("queued", "running", "waiting")    # a triage still to run, which counts toward its company's night
_TO_RUN = ", ".join(f"'{s}'" for s in TRIAGE_COUNTS)
# A triage job `j` that takes one of its company's places (issue 1698): one that ended (done, failed, parked) only when it
# made the Claude triage call, so a skip before the call, or a posting held at the unsure cap, gives the place back.
_TOOK_PLACE = ("(j.state NOT IN ('done', 'failed', 'needs_input')"
               " OR EXISTS (SELECT 1 FROM llm_call tc WHERE tc.prompt = 'triage' AND tc.job_id = j.id))")
_ABOUT = "CAST(j.payload ->> '$.posting_id' AS INTEGER)"   # the posting a triage job names, as job_triages holds it
_UNSURE = "json_extract(p.title_read, '$.unsure')"  # the block a posting's title is unsure of, NULL when sure (§2.4)


def triage_day(conn: sqlite3.Connection, at: str | None = None) -> str:
    """When the night's day holding `at` (§1's timestamp; now when None) began, from the Nightly switch's window
    (jobs.night_day, issue 1028): the evening's poll and the night after it count as one."""
    from jobagent import jobs, llm                   # both import this module: on use
    n = llm.nightly(conn)
    when = None if at is None else dt.datetime.strptime(at, jobs.TIME_FORMAT).replace(tzinfo=dt.timezone.utc)
    return jobs.night_day(n["start"], n["end"], when)


def counts_per_company(p: dict) -> bool:
    """Does a posting count toward its company's triages a night (§2.4, Spend per company; issue 1028): it has a company,
    and it is neither one you added (source manual) nor one you brought back (kept_at set), which are triaged as asked."""
    return p.get("company_id") is not None and p.get("source") != roles.MANUAL and p.get("kept_at") is None


def company_triages(conn: sqlite3.Connection, since: str) -> dict[int, int]:
    """Each company's postings a triage has taken in the night's day that began at `since` (issue 1028): one triage_posting
    job naming it, created since then or still to run (TRIAGE_COUNTS), never one dismissed, nor one that ended with no
    Claude triage call (_TOOK_PLACE, issue 1698), a posting counted once and only where counts_per_company. {company_id:
    postings}, from the jobs still to run and the ones created since, never every triage job (issue 1822)."""
    return {r[0]: r[1] for r in conn.execute(
        f"""SELECT p.company_id, count(DISTINCT p.id) FROM (
                SELECT {_ABOUT} AS about FROM job j INDEXED BY job_claim WHERE j.kind = 'triage_posting' AND j.state IN ({_TO_RUN})
                UNION ALL SELECT {_ABOUT} FROM job j INDEXED BY job_triages WHERE j.kind = 'triage_posting'
                  AND j.state != 'dismissed' AND j.created_at >= ? AND {_TOOK_PLACE}) t
              CROSS JOIN posting p INDEXED BY posting_by_id ON p.id = t.about
            WHERE p.company_id IS NOT NULL AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL
            GROUP BY p.company_id""", (since,))}


def unsure_triaged(conn: sqlite3.Connection, since: str) -> int:
    """How many postings whose title Jev's read left unsure have used the night's places for them (§2.4, Unsure titles;
    issue 1698), in the night's day that began at `since`: a triage_posting job of theirs made a Claude `triage` call
    since then, or holds a place it took and is still to finish (`title_read.run.placed`, triage.unsure_place), its call
    not yet in llm_call: running in another slot, or waiting for a batch. A posting counts once; his own never do."""
    return conn.execute(
        f"""SELECT count(DISTINCT p.id) FROM job j
              JOIN posting p ON p.id = CAST(json_extract(j.payload, '$.posting_id') AS INTEGER)
            WHERE j.kind = 'triage_posting' AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL
              AND (j.id IN (SELECT job_id FROM llm_call WHERE prompt = 'triage' AND created_at >= ?)
                   OR (j.state IN ({_TO_RUN}) AND json_extract(p.title_read, '$.run.job_id') = j.id
                       AND json_extract(p.title_read, '$.run.placed')))
              AND {_UNSURE} IS NOT NULL""", (since,)).fetchone()[0]


UNSURE_ALARM_DAYS = 5                                # the oldest unsure posting has waited more days than this: an alarm (§2.4, §5)


def unsure_waiting(conn: sqlite3.Connection) -> dict:
    """The unsure postings waiting for a triage (§2.4, Unsure titles; issue 1716): {count, oldest_at, oldest_days} over
    the untriaged postings (UNTRIAGED_SQL: still discovered, not archived, no copy) whose title Jev's read left unsure,
    `oldest_at` the earliest title read among them and `oldest_days` its age in whole days, both None with none. His own
    never count, as they never do toward the cap (unsure_triaged)."""
    count, oldest, days = conn.execute(
        f"""SELECT count(*), MIN(p.title_read ->> '$.at'),
                   (strftime('%s', 'now') - strftime('%s', MIN(p.title_read ->> '$.at'))) / 86400
            FROM posting p INDEXED BY posting_unsure WHERE {UNTRIAGED_SQL} AND {_UNSURE} IS NOT NULL
              AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL""").fetchone()
    return {"count": count, "oldest_at": oldest, "oldest_days": days}


def unsure_shown(conn: sqlite3.Connection) -> dict:
    """unsure_waiting with `said`, its words, None with none waiting: what Activity, which the morning report reads, and
    the Stats view carry (§5, issue 1716)."""
    waiting = unsure_waiting(conn)
    return {**waiting, "said": plain.unsure_said(waiting)}


def unsure_alarms(conn: sqlite3.Connection, pol: dict) -> list[dict]:
    """`unsure_waiting` (issue 1716, §2.4, Unsure titles; §5): one alarm while the oldest unsure posting has waited more
    than UNSURE_ALARM_DAYS days, its title the count and the age; none once none has."""
    from jobagent import llm                          # llm imports this module: on use
    waiting = unsure_waiting(conn)
    if (waiting["oldest_days"] or 0) <= UNSURE_ALARM_DAYS:
        return []
    return [_alarm("unsure_waiting", "warn", plain.unsure_words(waiting),
                   "Jev's read of their titles was unsure, and no triage has read them yet. While title_read is decide, "
                   f"at most {llm.unsure_per_night(pol)} of them are triaged a night.", waiting)]


def within_room(rows: list[dict], used: dict[int, int], cap: int, *, ordered: bool = True) -> list[dict]:
    """Rows (id, source, role_group, company_id, kept_at, unsure) held to their companies' room (§2.4, Spend per company; issue
    1028): a company's that count (counts_per_company) at most `cap` less what it has `used` this night's day, its best
    first in the triage order (roles.in_order, best: titles without Senior first, newest first, unsure ones last), nothing asked of a
    model; the others all kept. `used` is raised by what is taken, so a second call shares the room. With `ordered`
    false, a count's read, the company's rows are cut with no ordering pass."""
    out, groups = [], {}
    for r in rows:
        if counts_per_company(r):
            groups.setdefault(r["company_id"], []).append(r)
        else:
            out.append(r)
    for company_id, group in groups.items():
        room = max(0, cap - used.get(company_id, 0))
        if ordered and room < len(group):
            group = roles.in_order(group, best=True)
        taken = group[:room]
        used[company_id] = used.get(company_id, 0) + len(taken)
        out += taken
    return out


def held_per_company(conn: sqlite3.Connection, ids: list[int]) -> list[int]:
    """The postings a poll or a discovery queues a triage for, of the untriaged `ids` (§2.4, Spend per company; issue
    1028): each company's best policy.triage_per_company less its triages this night's day (company_triages), yours, the
    ones brought back and those with no company all kept; in the order given."""
    if not ids:
        return ids
    from jobagent import llm                          # llm imports this module: on use
    rows = [dict(r) for r in conn.execute(
        f"SELECT p.id, p.source, p.role_group, p.company_id, p.kept_at, {_UNSURE} AS unsure FROM posting p"
        " WHERE p.id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))]
    kept = {r["id"] for r in within_room(rows, company_triages(conn, triage_day(conn)), llm.triage_per_company())}
    return [i for i in ids if i in kept]


def full_untriaged(conn: sqlite3.Connection, company_id: int, besides: int | None) -> list[int]:
    """A full company's postings its sweep archives (§2.5, A full company; issue 1028): untriaged, live, counting toward
    its night (counts_per_company: never yours or brought back), `besides` left out, and none a triage or check is
    running for, whose own end settles it."""
    return [r[0] for r in conn.execute(
        f"""SELECT p.id FROM posting p WHERE p.company_id = ? AND {UNTRIAGED_SQL} AND p.id IS NOT ?
              AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL
              AND NOT EXISTS (SELECT 1 FROM job j WHERE j.state = 'running'
                              AND CAST(json_extract(j.payload, '$.posting_id') AS INTEGER) = p.id)
            ORDER BY p.id""", (company_id, besides))]


def night_companies(conn: sqlite3.Connection) -> list[dict]:
    """company_nights for the night's day holding the latest night start (jobs.current_night), up to that night's end:
    in the morning, the night just past and the evening before it (GET /api/activity's `night_companies`, issue 1028)."""
    from jobagent import jobs, llm                   # both import this module: on use
    n = llm.nightly(conn)
    night = jobs.current_night(n["start"])
    return company_nights(conn, triage_day(conn, night), jobs.night_end(night, n["start"], n["end"]))


def company_nights(conn: sqlite3.Connection, since: str, until: str | None) -> list[dict]:
    """Each company's night's day from `since` to `until` (None: now), for Activity and the morning report (§5; issue
    1028): `triaged`, its postings a triage took (company_triages' rule, created in the day); `waiting`, its untriaged
    postings now with no triage to come, which wait for a later night; `archived_full`, its untriaged postings archived
    in the day as the company was full (company_full_archived's line); and `said`, the three in words. Only a company
    with a triage or an archive in the day; most triages first, then by name."""
    from jobagent.agents import triage                # triage imports this module: on use
    until = until or "9999"
    counted = f"p.company_id IS NOT NULL AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL"
    triaged = dict(conn.execute(
        f"""SELECT p.company_id, count(DISTINCT p.id) FROM job j INDEXED BY job_triages
              CROSS JOIN posting p INDEXED BY posting_by_id ON p.id = {_ABOUT}
            WHERE j.kind = 'triage_posting' AND j.state != 'dismissed' AND j.created_at >= ? AND j.created_at < ?
              AND {_TOOK_PLACE} AND {counted} GROUP BY p.company_id""", (since, until)).fetchall())
    full = dict(conn.execute(
        f"""SELECT p.company_id, count(*) FROM posting p INDEXED BY posting_unread
            WHERE {counted} AND p.archived_at >= ? AND p.archived_at < ? AND p.triage_verdict IS NULL
              AND p.triage_rationale LIKE ? GROUP BY p.company_id""",
        (since, until, triage.COMPANY_FULL_LINE.split(":")[0] + ":%")).fetchall())
    ids = sorted(set(triaged) | set(full))
    if not ids:
        return []
    waiting = dict(conn.execute(
        f"""SELECT p.company_id, count(*) FROM posting p INDEXED BY posting_waiting
            WHERE p.company_id IN (SELECT value FROM json_each(?)) AND {UNTRIAGED_SQL} AND {counted}
              AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'triage_posting'
                              AND j.state IN ({', '.join('?' * len(TRIAGE_COUNTS))})
                              AND CAST(json_extract(j.payload, '$.posting_id') AS INTEGER) = p.id)
            GROUP BY p.company_id""", (json.dumps(ids), *TRIAGE_COUNTS)).fetchall())
    names = dict(conn.execute("SELECT id, name FROM company WHERE id IN (SELECT value FROM json_each(?))",
                              (json.dumps(ids),)).fetchall())
    out = [{"company_id": i, "company": names.get(i), "triaged": triaged.get(i, 0), "waiting": waiting.get(i, 0),
            "archived_full": full.get(i, 0)} for i in ids]
    for c in out:
        c["said"] = plain.company_night_said(c)
    return sorted(out, key=lambda c: (-c["triaged"], (c["company"] or "").lower(), c["company_id"]))


def chain_picked(conn: sqlite3.Connection, posting_id: int) -> bool:
    """Did the posting's newest triage or check run as a chain (§2.1, The chain)? A pick tailors such a posting when it
    takes a place, whichever job ran the pick (issue 230)."""
    found = conn.execute(
        f"""SELECT json_type(payload, '$.{CHAIN}') = 'true' FROM job WHERE kind IN ({', '.join('?' * len(PICK_KINDS))})
              AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC LIMIT 1""",
        (*PICK_KINDS, posting_id)).fetchone()
    return bool(found and found[0])


def posting_company(conn: sqlite3.Connection, posting_id: int) -> str | None:
    found = conn.execute("SELECT c.name FROM posting p JOIN company c ON c.id = p.company_id WHERE p.id = ?",
                         (posting_id,)).fetchone()
    return found["name"] if found else None


# ------------------------------------------------------------- the by-hand companies (issue 362, §2.1, §2.5, §6)

# The job a posting of a by-hand company never gets: the form's fill (§2.1, The chain; #370). Triage, the pick, the
# tailor, the review and the form's read and drafts run for it as for any company (issue 549; Robin, Nov 23, 6:00 PM:
# "bring back the form questions to the big tech(s) as well"). The claim dismisses a fill queued before its company
# joined the list (jobs.run_job).
BY_HAND_KINDS = ("fill_application",)
BY_HAND_REFUSAL = ("This posting's company is on your by-hand list (by_hand_companies): you apply to it yourself, so "
                   "the pipeline doesn't fill its form.")


def by_hand_posting(conn: sqlite3.Connection, posting_id, pol: dict | None = None) -> bool:
    """Is the posting's company on policy.by_hand_companies, case and accents aside (issue 362)? False for no posting
    or one with no company."""
    from jobagent import llm                          # llm imports this module: on use
    if type(posting_id) is not int:
        return False
    return llm.by_hand(posting_company(conn, posting_id), pol)


def missing_requirements(p: dict) -> list[str]:
    """A shown posting's missing requirements, as GET /api/by-hand lists them (issue 362, §5): each required row whose
    status is missing, heaviest first (triage.score_account's losses); for a reply from before step 5d, its
    required_missing; none for a posting no model read."""
    fields = p.get("triage_fields") or {}
    if "requirements" not in fields:
        return [str(x) for x in fields.get("required_missing") or []]
    losses = (p.get("score_account") or {}).get("losses") or []
    return [x["text"] for x in losses if x["section"] == "required" and x["status"] == "missing"]


def with_priority(rows: list[dict], pol: dict, company=lambda r: r.get("company")) -> list[dict]:
    """Each row whose company is on policy.by_hand_companies gets `by_hand_priority`, its place on that list from 1,
    exactly as db.queue gives a queue row: only when llm.by_hand_place finds the company, so no other row changes
    (issue 309). `company` reads a row's company; a job's is its posting's, job_company (issue 375, §5). The rows,
    changed in place."""
    from jobagent import llm                          # llm imports this module: on use
    if not (listed := llm.by_hand_places(pol)):
        return rows
    for r in rows:
        if (place := llm.by_hand_place(company(r), pol, listed)) is not None:   # his list read once (issue 1389)
            r["by_hand_priority"] = place
    return rows


def job_company(job: dict) -> str | None:
    """A job's posting's company, or None: Needs you and Activity color only a job whose posting is a listed company's,
    never a discover_company by its payload name (issue 375, §5)."""
    return (job.get("posting") or {}).get("company")


def by_hand(conn: sqlite3.Connection, pol: dict) -> list[dict]:
    """GET /api/by-hand (issue 362, §5, §6): one group per name on policy.by_hand_companies, in the order he lists them,
    {name, postings}: every triaged posting of the companies the name matches, case and accents aside, live (not
    archived, no copy) and not expired, ranked by fit, no fit last, then the verdict, apply first, then newest first.
    Each posting is a list row with `missing` (missing_requirements), and its newest application's id and page, so a
    page from before its company joined the list still shows, and `by_hand_priority`, as a queue row (issue 375).
    [] with the list empty."""
    from jobagent import llm                          # llm imports this module: on use
    names = llm.by_hand_names(pol)
    if not names:
        return []
    groups: dict[str, dict] = {}
    for name in names:
        groups.setdefault(llm.company_key(name), {"name": name.strip(), "postings": []})
    ids = {r["id"]: llm.company_key(r["name"]) for r in conn.execute("SELECT id, name FROM company WHERE user_id = 1")
           if llm.company_key(r["name"]) in groups}
    if ids:
        rows = conn.execute(
            _SHOWN_LISTED + f""" WHERE {LIVE} AND p.triage_verdict IS NOT NULL AND p.state != 'expired'
                                 AND p.company_id IN (SELECT value FROM json_each(?))
                               ORDER BY ({fit_sql('p')}) IS NULL, ({fit_sql('p')}) DESC, {verdict_rank('p.triage_verdict')},
                                        p.first_seen DESC, p.id DESC""", (json.dumps(sorted(ids)),)).fetchall()
        for r in rows:
            item = _listed(r)
            item["missing"] = missing_requirements(item)
            latest = conn.execute("SELECT id, resume_path, submitted_at FROM application WHERE posting_id = ?"
                                  " ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
            shown = latest and (latest["resume_path"] or latest["submitted_at"])   # never a HOLLOW one (issue 2516)
            item["application_id"] = latest["id"] if shown else None
            item["resume_path"] = latest["resume_path"] if latest else None
            if (place := llm.by_hand_place(r["company"], pol)) is not None:   # its row's color, as the queue's (issue 375)
                item["by_hand_priority"] = place
            groups[ids[r["company_id"]]]["postings"].append(item)
    return list(groups.values())


# ------------------------------------------------------------- the API's read queries (§2.5, §5)

POSTING_STATES = ("discovered", "triaged", "queued", "tailored", "applied", "rejected", "expired")   # §1
QUEUE_STATES = ("triaged", "queued", "tailored")      # the states a queued posting can be in (§2.5)
SELECTED_STATES = ("queued", "tailored")              # you selected it: the queue always shows it (§2.5)
VERDICTS = ("apply", "consider", "skip", "blocked")   # §1
JOB_STATES = ("queued", "running", "done", "failed", "needs_input", "dismissed", "held", "waiting")   # §1
SHOWN = "json_extract(p.triage_fields, '$.location_fit') IN ('us', 'unclear')"   # what the queue can show (§5)
TRACKED = SHOWN + f" AND p.state != 'expired' AND {LIVE}"   # what the postings tile counts (§5)
NEW_HOURS = 24                                       # "new in 24 h" (§5)
STALE_POLL_HOURS = 36                                # no successful poll_all in this long alarms (§8)
FAILED_JOBS_HOURS = 24                               # failed jobs counted this far back (§5)
# Each job kind in plain words, as §6 quotes them: what the alarms and the console print, never the kind
# itself. plain.JOB_NAMES, the console's JOB_NAMES word for word; data fields keep the kind beside kind_said (§5, §6).
JOB_NAMES = plain.JOB_NAMES
STALL_SECONDS = 30                                   # claimable this long with nothing started looks stopped (§5)
RECENT_JOBS = 5                                      # the finished jobs Activity lists (§5)

# A verdict's rank, apply first (§2.4, Robin, Nov 12): the queue and the Postings view's Fit sort order by it,
# then by the fit, triage_score. Untriaged ranks after every verdict.
def verdict_rank(column: str) -> str:
    return (f"CASE {column} " + " ".join(f"WHEN '{v}' THEN {i}" for i, v in enumerate(VERDICTS))
            + f" ELSE {len(VERDICTS)} END")


def fit_sql(alias: str) -> str:
    """The fit, defined once (§2.4, issue 49 fix round 1): triage_score, NULL for a reply with no `requirements`
    (triaged before step 5d), which shows no fit and sorts as no fit."""
    return f"CASE WHEN json_type({alias}.triage_fields, '$.requirements') IS NULL THEN NULL ELSE {alias}.triage_score END"


# A posting's last activity (§5, UI 1): its newest started job that isn't queued or held, by its
# finished_at, else its started_at, the newer id on a tie, and its applications' latest submitted_at.
# Joined once for the whole list, never looked up per posting.
def _last_job(among: str | None = None) -> str:
    # Every job's, a plain pass of the table: `+payload` keeps the planner off job_posting, whose order it would read
    # the table in, a row at a time, slower (issue 1389); `among`'s seeks it
    payload = "payload" if among else "+payload"
    return f"""SELECT CAST(pid AS INTEGER) AS posting_id, at AS job_at, kind AS job_kind, state AS job_state FROM (
      SELECT pid, kind, state, at, ROW_NUMBER() OVER (PARTITION BY pid ORDER BY at DESC, id DESC) AS n FROM (
        SELECT json_extract({payload}, '$.posting_id') AS pid, kind, state, id, COALESCE(finished_at, started_at) AS at
        FROM job WHERE started_at IS NOT NULL AND state NOT IN ('queued', 'held'){_of(among)})   -- each payload read once (issue 409)
      WHERE pid IS NOT NULL) WHERE n = 1 LIMIT -1"""   # LIMIT -1: never flattened, so it is built once and joined by an
# index on posting_id; flattened, SQLite indexed it on n alone and read every job for each posting: 26 s over 30,000
# postings and 3,300 jobs for GET /api/postings, 0.08 s with it (issue 478)


def _last_applied(among: str | None = None) -> str:
    return ("SELECT posting_id, MAX(submitted_at) AS applied_at FROM application WHERE submitted_at IS NOT NULL"
            + (f" AND posting_id IN {among}" if among else "") + " GROUP BY posting_id")


_LAST_JOB, _LAST_APPLIED = _last_job(), _last_applied()
# An untriaged posting, whatever its source (#32, §5): discovered, no verdict, not archived and no copy (issue 194).
UNTRIAGED_SQL = f"p.state = 'discovered' AND p.triage_verdict IS NULL AND p.archived_at IS NULL AND {LEAD}"
# Each posting's pending triage job, its newest as pending_triage reads it: joined once for the whole list, never looked
# up per posting, so every source's untriaged postings can ask it (#32). Pending jobs are few, read by job_claim's state.
def _pending_triage(among: str | None = None) -> str:
    return f"""SELECT posting_id, state AS pending_triage_state FROM (
      SELECT CAST(json_extract(payload, '$.posting_id') AS INTEGER) AS posting_id, state,
             ROW_NUMBER() OVER (PARTITION BY json_extract(payload, '$.posting_id') ORDER BY id DESC) AS n
      FROM job WHERE kind = 'triage_posting' AND state IN ('queued', 'running', 'needs_input', 'held', 'waiting'){_of(among)}) WHERE n = 1"""


_PENDING_TRIAGE = _pending_triage()
# An untriaged posting's pending triage: its job's state, or NULL; NULL too for a posting that isn't untriaged (#32, §5).
_TRIAGE_PENDING = f"CASE WHEN {UNTRIAGED_SQL} THEN pt.pending_triage_state END"
# The columns only a posting's own detail reads (§5, build 7.5): the list, the queue and the tiles never read them, so a
# read of many postings never pages through their text (issue 309). _listed drops them from a row that has them.
POSTING_LARGE = ("jd_text", "jd_html", "requirement_extraction", "requirement_list_previous", "sections", "work",
                 "deadline_read",                   # the deadline read's lines (issue 1377)
                 "title_read")                      # Jev's answers on the title (issue 1691), which no reply carries (_shown)
# Every other posting column, in the table's order, so a listed row keeps the key order `p.*` gives (issue 309); a test
# holds it to the migrated table, so a new column joins it in the migration that adds it.
POSTING_LISTED = ("id", "user_id", "company_id", "url", "title", "location", "remote", "source", "jd_fetched_at",
                  "first_seen", "last_seen", "triage_verdict", "triage_score", "variant", "triage_flags",
                  "triage_rationale", "triage_fields", "triage_model", "triage_prompt_hash", "triage_at", "state",
                  "triage_scoring", "triage_block_hash", "evidence_fields", "evidence_scoring", "evidence_model",
                  "evidence_prompt_hash", "evidence_at", "requirement_list", "requirement_list_model",
                  "requirement_list_prompt_hash", "state_changed_at", "archived_at", "requirement_list_source",
                  "knockout", "apply_url", "apply_url_source", "poll_gate", "role_group", "role_kind", "copy_of", "kept_at",
                  "skipped_from", "open_checked_at", "open_result", "closed_at", "open_unknowns",   # issue 1278
                  "published",                                                                    # issue 1376
                  "deadline", "deadline_source")                                                  # issue 1377


def _posting_sql(columns: str, one: bool = False, among: str | None = None, index: str = "") -> str:
    """A posting row as the console reads it: `columns` of p, its company, and the helpers joined once for the set; for
    `one` posting, its check given up asked of the job table for it alone (_GIVEN_UP), never every check grouped (#618);
    `among`, the helpers built of those postings' jobs and applications alone (issue 1389), for a read of those rows;
    `index`, the INDEXED BY the postings are read through."""
    return (f"SELECT {columns}, c.name AS company, c.wave AS wave, ({_GIVEN_UP if one else _GIVEN_UP_JOINED}) AS check_given_up,"
            f" ({_TRIAGE_PENDING}) AS triage_pending, lj.job_at, lj.job_kind, lj.job_state, la.applied_at"
            f" FROM posting p{index} LEFT JOIN company c ON c.id = p.company_id"
            f" LEFT JOIN ({_last_job(among)}) lj ON lj.posting_id = p.id LEFT JOIN ({_last_applied(among)}) la ON la.posting_id = p.id"
            f" LEFT JOIN ({_pending_triage(among)}) pt ON pt.posting_id = p.id"
            + ("" if one else f" LEFT JOIN ({_checks(among)}) ck ON ck.posting_id = p.id AND ck.triage_at IS p.triage_at"))


_LISTED_POSTING = _posting_sql(", ".join(f"p.{c}" for c in POSTING_LISTED))   # the list, the queue, the tiles (issue 309)
ACTIVITY_HELPERS = ("job_at", "job_kind", "job_state", "applied_at")   # read by last_activity, never part of the shape
# Is the batch a job waits for the night's (§2.1, Batches, day and night)? 1 or 0, read from its open request, whose
# `night_of` is null for the day's: a lift takes the job off the night but not its request out of the night's batch
# (issues 2204, 2214). With no request open, the job's own `overnight`. `job` is the table or alias it is read beside.
def waits_for_night_sql(job: str) -> str:
    return f"""COALESCE((SELECT r.night_of IS NOT NULL FROM batch_request r WHERE r.id = (
                         SELECT max(o.id) FROM batch_request o WHERE o.job_id = {job}.id
                         AND o.state IN ('pending', 'sent'))), {job}.overnight)"""


# What a waiting job waits for, as batch_wait reads it, for a list's rows in their one statement (issue 2079): its open
# request, {since, sent, block}, and the lead batches in flight, {block: sent_at}, by which pending_job says whether it is
# held (llm.held). The state and the time come from its indexes, and the block, which stands past the request's whole text,
# is read only while a lead is in flight, so a list full of waiting jobs opens no text.
_LEADS = """(SELECT json_group_object(lead, at) FROM (SELECT lead, MAX(sent_at) AS at FROM batch
             WHERE state = 'sent' AND lead IS NOT NULL GROUP BY lead))"""


def waits_for_sql(job: str) -> str:
    return f"""(SELECT json_object('since', (SELECT s.stored_at FROM batch_request s INDEXED BY batch_request_stored
                                            WHERE s.job_id = {job}.id AND s.id = r.id),
                                  'sent', r.sent,
                                  'block', CASE WHEN NOT r.sent AND {_LEADS} != '{{}}'
                                                THEN (SELECT b.block FROM batch_request b WHERE b.id = r.id) END)
                FROM (SELECT COALESCE(MIN(CASE WHEN o.state = 'sent' THEN o.id END), MIN(o.id)) AS id, MAX(o.state = 'sent') AS sent
                      FROM batch_request o INDEXED BY batch_request_job
                      WHERE o.job_id = {job}.id AND o.state IN ('pending', 'sent') HAVING COUNT(*) > 0) r)"""


# The posting's job you could cancel now (#23, §5): its running job, else its newest queued or held one; a running form
# fill is never cancelled (jobs.NOT_STOPPED), so it is left out and never hides a queued job behind it. Only the shapes
# read it (posting, _SHOWN_LISTED), never the list's filters and counts (_LEAN), so the set's one pass stays as it was.
def _pending_job(among: str | None = None) -> str:
    return f"""SELECT posting_id, id AS pending_id, kind AS pending_kind, state AS pending_state,
                         cancel_requested_at AS pending_cancel, overnight AS pending_overnight,
                         CASE WHEN state = 'waiting' THEN {waits_for_night_sql('j')} END AS pending_night,
                         CASE WHEN state = 'waiting' THEN {waits_for_sql('j')} END AS pending_wait,
                         CASE WHEN state = 'waiting' THEN {_LEADS} END AS pending_leads, at_once AS pending_at_once,
                         asking AS pending_asking FROM (
      SELECT CAST(json_extract(payload, '$.posting_id') AS INTEGER) AS posting_id, id, kind, state, cancel_requested_at,
             overnight, at_once, IFNULL(json_extract(payload, '$.fixes_only'), 0) AS asking,
             ROW_NUMBER() OVER (PARTITION BY json_extract(payload, '$.posting_id')
                                ORDER BY state = 'running' DESC, id DESC) AS n
      FROM job WHERE state IN ('queued', 'held', 'waiting', 'running') AND json_extract(payload, '$.posting_id') IS NOT NULL
        AND NOT (state = 'running' AND kind = 'fill_application'){_of(among)}) j WHERE n = 1"""


_PENDING_JOB = _pending_job()
PENDING_HELPERS = ("pending_id", "pending_kind", "pending_state", "pending_cancel", "pending_overnight",
                   "pending_night", "pending_wait", "pending_leads", "pending_at_once", "pending_asking")   # read by pending_job and posting_said, never shown


def _with_pending(sql: str, among: str | None = None) -> str:
    return (sql.replace(" FROM posting p ", "".join(f", pj.{c}" for c in PENDING_HELPERS) + " FROM posting p ", 1)
            + f" LEFT JOIN ({_pending_job(among)}) pj ON pj.posting_id = p.id")


_SHOWN_LISTED = _with_pending(_LISTED_POSTING)        # a list or queue row: never the four large columns (issue 309)


def shown_listed(conn: sqlite3.Connection, ids) -> dict[int, sqlite3.Row]:
    """The postings `ids` as _SHOWN_LISTED reads them, by id: the same row each, with every helper built of those
    postings' own jobs and applications, found through job_posting, never every job grouped (issue 1389)."""
    ids = list(ids)
    if not ids:
        return {}
    among = _among(ids)
    sql = _with_pending(_posting_sql(", ".join(f"p.{c}" for c in POSTING_LISTED), among=among), among)
    return {r["id"]: r for r in conn.execute(sql + f" WHERE p.id IN {among}")}


# posting_lane's rows (§1, issue 1825), said as its WHERE says it: every posting a lane of Tonight can show, one in the
# queue's states or his own. It holds each column a lean row reads, so no such row pages through its posting's text.
_QUEUED = ", ".join(f"'{s}'" for s in QUEUE_STATES)   # on its own line: Python 3.11 refuses the quotes nested
_LANE = (f"{LIVE} AND (p.state IN ({_QUEUED}) OR p.source = '{roles.MANUAL}'"
         " OR p.kept_at IS NOT NULL)")


def shown_lean(conn: sqlite3.Connection, ids) -> dict[int, sqlite3.Row]:
    """shown_listed for lean rows, by id: each row without LEAN_UNREAD, read from posting_lane (issue 1825). A posting it
    no longer holds, archived since the caller read its id, comes from shown_listed."""
    ids = list(ids)
    if not ids:
        return {}
    among = _among(ids)
    # a model's rationale and JSON, which the line why is worked out from, are the row's own, opened for its triage alone
    own = {c: f"CASE WHEN p.triage_model IS NOT NULL THEN p.{c} END AS {c}" for c in ("triage_fields", "triage_scoring")}
    own["triage_rationale"] = ("CASE WHEN p.triage_model IS NOT NULL THEN p.triage_rationale"
                               " ELSE CAST(CASE WHEN p.triage_model IS NULL THEN p.triage_rationale END AS TEXT) END AS triage_rationale")
    columns = ", ".join(own.get(c, f"p.{c}") for c in POSTING_LISTED if c not in LEAN_UNREAD)
    sql = _with_pending(_posting_sql(columns, among=among, index=" INDEXED BY posting_lane"), among)
    found = {r["id"]: r for r in conn.execute(sql + f" WHERE p.id IN {among} AND {_LANE}")}
    return {**found, **shown_listed(conn, [i for i in ids if i not in found])}


def _ago(conn: sqlite3.Connection, hours: int) -> str:
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (f"-{hours} hours",)).fetchone()[0]


def _ago_seconds(conn: sqlite3.Connection, seconds: int) -> str:
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (f"-{seconds} seconds",)).fetchone()[0]


def untriaged_posting(p: dict) -> bool:
    """Untriaged, whatever its source (Robin, Nov 12, #32; §5): discovered, no verdict, not archived and no copy, which
    is never triaged (issue 194)."""
    return (p.get("state") == "discovered" and p.get("triage_verdict") is None and not p.get("archived_at")
            and p.get("copy_of") is None)


def awaits_triage(p: dict) -> bool:
    """An untriaged posting with no triage pending, whatever its source: it waits for you to click Triage or Tailor
    (Robin, Nov 8; every source since Nov 12, #32). `triage_pending` from the row (_posting_sql)."""
    return untriaged_posting(p) and not p.get("triage_pending")


# What a lean row leaves out (GET /api/tonight's lanes, issue 409): a triage's fields and scoring, where the fit lost
# points, the requirement list, the knockout and the evidence check's fields and scoring, which the posting's drawer
# reads from GET /api/postings/:id. Every field and sentence a row shows stays.
LEAN_LEFT_OUT = ("triage_fields", "triage_scoring", "score_account", "requirement_list", "evidence_fields",
                 "evidence_scoring")                # the knockout stays: Tonight's row marks it, Tailor anyway (issue 932)
LEAN_UNREAD = ("requirement_list", "evidence_fields", "evidence_scoring")   # left out before any rule reads them


def _listed(row: sqlite3.Row, lean: bool = False) -> dict:
    """A posting as the list and the queue show it: its row plus company, no jd_text, no HTML and no extraction view or
    replaced list, which only the posting's own detail needs (§5, build 7.5); `lean`, LEAN_LEFT_OUT left out too, and
    where the fit lost points never worked out (issue 409)."""
    out = _shown(row, lean)
    for key in POSTING_LARGE:
        out.pop(key, None)
    return out


def _shown(row: sqlite3.Row, lean: bool = False) -> dict:
    """A posting row decoded, plus decided_by, location_read, score_disagrees and
    evidence_read, the fields the console groups on (§5); `lean`, LEAN_LEFT_OUT left out (_listed)."""
    out = decode("posting", row, LEAN_UNREAD if lean else ())   # a lean row never decodes what nothing reads
    out.update(derived(out, account=not lean))
    out.update(last_activity(out))
    out["awaits_triage"] = awaits_triage(out)
    out["pending_job"] = pending_job(out)
    if lean:                                         # read above, never sent: every other key keeps its place
        for key in LEAN_LEFT_OUT:
            out.pop(key, None)
    out.update(posting_said(out))
    out["sent"] = out["applied_at"] is not None   # an application with submitted_at: Archive refuses it (issue 211, §5)
    for helper in ("check_given_up", *ACTIVITY_HELPERS):   # read above, never part of the shape
        del out[helper]
    out.pop("skipped_from", None)                 # read by Restore only, never part of the shape (issue 453)
    out.pop("title_read", None)                   # read by triage only, never part of the shape (issue 1691)
    for helper in PENDING_HELPERS:
        out.pop(helper, None)
    return out


def posting_said(p: dict) -> dict:
    """The words beside a posting's codes, from Python, so the new console holds no word table (issue 407, §5, §6):
    triage_pending_said, last_activity_said, unchecked_because_said, triage_flags_said and review_first_said; and
    score_account and triage_fields' requirement rows again, each reason with reason_said and each row's join with
    join_said beside it. Every code stays as it is."""
    by_day = p.get("pending_kind") == "triage_posting" and p.get("pending_night") == 0   # waits for the day's batch
    out = {"triage_pending_said": plain.pending_triage_said(p.get("triage_pending"), night=not by_day),
           "last_activity_said": (COMPANY_FULL_SAID if company_full_archived(p) else
                                  plain.activity_said(p.get("last_activity"), p.get("last_activity_job_state"), p.get("state"))),
           "unchecked_because_said": plain.unchecked_said(p.get("unchecked_because"), p.get("state")),
           "triage_flags_said": plain.flags_said(p.get("triage_flags")),
           "review_first_said": plain.flags_said(p.get("review_first"))}
    if p.get("score_account") is not None:
        out["score_account"] = plain.account_said(p["score_account"])
    found = p.get("triage_fields")
    if isinstance(found, dict) and isinstance(found.get("requirements"), list):
        out["triage_fields"] = {**found, "requirements": [{**r, "join_said": plain.join_said(r.get("join"))}
                                                          if isinstance(r, dict) else r for r in found["requirements"]]}
    return out


COMPANY_FULL_SAID = "archived: company full"       # the row's last activity for one a full company's skip archived


def company_full_archived(p: dict) -> bool:
    """An untriaged posting archived as its company was full (issue 983): its triage_rationale is the skip's line."""
    from jobagent.agents import triage               # triage imports db, so here, on use
    return (p.get("archived_at") is not None and p.get("triage_verdict") is None
            and (p.get("triage_rationale") or "").startswith(triage.COMPANY_FULL_LINE.split(":")[0] + ":"))


def pending_job(p: dict) -> dict | None:
    """The posting's job you could cancel now (#23, §5): {id, kind, state, stopping, night, night_said, batch}, its running
    job, else its newest queued or held one, `stopping` true once you asked a running one to stop; `night` true for a
    job queued for the night run, which no worker has claimed, and `night_said` its words, "Waiting for the night run"
    (issue 945, §2.1, Overnight); `batch` what a waiting one waits for, as batch_wait gives it, else None (issue 2079);
    and `asking` true on a review that is Revise's Ask for fixes, a key no other job has (issue 2491). None when it has
    none."""
    if p.get("pending_id") is None:
        return None
    batch = None
    if p.get("pending_wait"):
        from jobagent import llm                      # llm imports this module: on use
        wait = json.loads(p["pending_wait"])
        lead_sent = json.loads(p["pending_leads"]).get(wait["block"])
        batch = _batch_state(p["pending_kind"], wait["since"], sent=bool(wait["sent"]), asked=bool(p["pending_at_once"]),
                             night=bool(p["pending_night"]),
                             held=lead_sent is not None and lead_sent > llm.held_since())
    night = p["pending_state"] == "queued" and bool(p.get("pending_overnight"))
    return {"id": p["pending_id"], "kind": p["pending_kind"], **plain.kind_said(p["pending_kind"]),
            "state": p["pending_state"], "stopping": p["pending_cancel"] is not None,
            "night": night, "night_said": plain.NIGHT_WAITS if night else None, "batch": batch,
            **({"asking": True} if p["pending_kind"] == "review_resume" and p.get("pending_asking") else {})}


# What a posting's last activity was (§5, UI 1), in the order that wins a tie: the later one.
ACTIVITY_ORDER = ("job", "added", "triaged", "checked", "state", "applied")
POLLER_SOURCES = ("poll", "discovery")              # added_by poller; manual is you (§5)


def last_activity(p: dict) -> dict:
    """last_activity_at, the latest of first_seen, triage_at, evidence_at,
    state_changed_at, the newest started job naming it (not queued or held) and
    its latest submitted application; last_activity, the word for it (the job's
    kind for a job), and last_activity_job_state, that job's state, else None.
    On a tie the later in ACTIVITY_ORDER wins (§5)."""
    times = {"job": p["job_at"], "added": p["first_seen"], "triaged": p["triage_at"], "checked": p["evidence_at"],
             "state": p["state_changed_at"], "applied": p["applied_at"]}
    at, word = max((times[w], i, w) for i, w in enumerate(ACTIVITY_ORDER) if times[w] is not None)[::2]
    is_job = word == "job"
    return {"last_activity_at": at, "last_activity": p["job_kind"] if is_job else word,
            "last_activity_job_state": p["job_state"] if is_job else None}


MISMATCH_FLAG = "verdict_score_mismatch"            # triage's flag for a verdict and a score that disagree (§2.4)
CHECK_LOWERED_FLAG = "check_lowered_verdict"        # the check lowered a queued or tailored posting's verdict (§2.4)
ELIGIBILITY_FLAG = "eligibility_to_check"           # a required eligibility row not met (§2.4)
# How gate 1's rationales start, one per rule, so gate_1_reason can tell its decisions apart (§2.4, §5).
GATE_1_RATIONALES = {"hard_stop": "hard stop: ", "citizenship": "requires US citizenship",
                     "outside_us": "outside the US: ", "short_term": "short-term role: ",
                     "off_target": "off-target title: ",
                     "not_engineering": "Skip: the title names no engineering or research work.",
                     "off_field": "outside your field: "}
JEV_ONLY_RULES = ("citizenship",)                    # gate 1's rules only Jev decides, never Python's (§2.4, issue 551)
REVIEW_FIRST = (MISMATCH_FLAG, CHECK_LOWERED_FLAG, ELIGIBILITY_FLAG)   # the flags a row's detail leads with (§6, issue 501)
SCORE_CHECK = (MISMATCH_FLAG, CHECK_LOWERED_FLAG)     # the Score check group's values, one per flag (§5, §6)
JUST_UNDER_FROM = 45                                 # "Just under the line": a skip by score from here (§5, §6)


def derived(p: dict, account: bool = True) -> dict:
    """decided_by: the model, gate 1, or None while untriaged. gate_1_reason:
    which of gate 1's rules decided it (hard_stop, citizenship, outside_us, short_term,
    off_target, not_engineering, off_field), by its rationale's start, else None. location_read: the model's location_fit,
    outside_us for gate 1's location skip, None when no model read it for its
    location. location stays the place as written.
    score_disagrees: the flags hold triage's mismatch flag. evidence_read: the
    evidence check's state (evidence_read(), below), and unchecked_because its
    one reason when unchecked. score_account: where the score lost points
    (triage.score_account), for a model's v2 reply. score_check: which of the
    Score check group's two flags the posting's flags hold; it counts and
    filters by flag, so a posting holding both is under both.
    review_first: which of the flags a row's detail leads with (§6, issue 501)
    the posting has, in REVIEW_FIRST's order. verdict_line: the one line why (triage.verdict_line).
    just_under: a gate-2 skip whose only reason is a fit under the line, the fit
    JUST_UNDER_FROM or more (§5)."""
    from jobagent.agents import triage               # the score's own rules; triage imports db, so here, on use
    flags = p.get("triage_flags") or []
    shared = {"added_by": "poller" if p["source"] in POLLER_SOURCES else "you",
              "score_disagrees": MISMATCH_FLAG in flags,
              "score_check": [f for f in SCORE_CHECK if f in flags],
              "review_first": [f for f in REVIEW_FIRST if f in flags],
              "evidence_read": evidence_read(p),
              "unchecked_because": unchecked_because(p),
              "score_account": triage.score_account(p["triage_fields"] or {}, p["triage_scoring"] or {})
              if p["triage_model"] is not None and account else None,
              "verdict_line": triage.verdict_line(p),
              "just_under": just_under(p)}
    if not account:                                  # a lean row's (issue 409): never worked out, never sent
        del shared["score_account"]
    if p["triage_model"] is not None:
        return {"decided_by": "model", "gate_1_reason": None,
                "location_read": (p["triage_fields"] or {}).get("location_fit"), **shared}
    if gate_1_decided(p):
        reason = next((r for r, start in GATE_1_RATIONALES.items()
                       if (p["triage_rationale"] or "").startswith(start)), None)
        return {"decided_by": "gate_1", "gate_1_reason": reason,
                "location_read": "outside_us" if reason == "outside_us" else None, **shared}
    return {"decided_by": None, "gate_1_reason": None, "location_read": None, **shared}


def just_under(p: dict) -> bool:
    """A gate-2 skip by score, from triage_scoring's verdict, which a triage since
    v3.1 stores, with its fit JUST_UNDER_FROM or more (§5)."""
    decided = (p["triage_scoring"] or {}).get("verdict") if p["triage_model"] is not None else None
    return bool(decided and p["triage_verdict"] == "skip" and decided["reason"] == "score"
                and p["triage_score"] is not None and p["triage_score"] >= JUST_UNDER_FROM)


def evidence_read(p: dict) -> str | None:
    """None when no check reads the posting (no model apply or consider);
    checked once a check has landed; pending while one can still come (in the
    queue's states, with at least one part to rule, not failed for good);
    otherwise unchecked: failed twice, dismissed, out of the queue's states, a
    reply listing no requirements, or a reply from before step 5d, which has
    no rows to check (§2.4, §5)."""
    if p["triage_model"] is None or p["triage_verdict"] not in CHECKED_VERDICTS:
        return None
    if p["evidence_at"] is not None:
        return "checked"
    if p["state"] in QUEUE_STATES and has_rows(p) and has_asked(p) and not p["check_given_up"]:
        return "pending"
    return "unchecked"


def has_rows(p: dict) -> bool:
    """The reply lists requirement rows: a non-empty array, the one shape db.unchecked enqueues a check for,
    and _REQUIREMENTS_SQL reads the same (§2.4, §5)."""
    rows = (p["triage_fields"] or {}).get("requirements")
    return isinstance(rows, list) and len(rows) > 0


def unchecked_because(p: dict) -> str | None:
    """For an unchecked posting, the one reason that applies, first of:
    old_reply (a reply from before step 5d: no rows to check), no_rows (the
    reply lists no requirements), nothing_to_check (no part to rule: the console says "Nothing to check",
    Robin, Nov 12), dismissed (you dismissed its check), failed
    (its check failed twice), off (its check ended with policy.evidence_check false: "Check off", issue 150), moved_on (it was in another state, the console
    names it, before a check landed: a consider is never in the queue). None
    for any other (§5)."""
    if evidence_read(p) != "unchecked":
        return None
    if "requirements" not in (p["triage_fields"] or {}):
        return "old_reply"
    if not has_rows(p):
        return "no_rows"
    if not has_asked(p):
        return "nothing_to_check"
    return p["check_given_up"] or "moved_on"


# The grouped fields in SQL (§5): what the Postings table filters, counts and sorts on, read over the
# whole set in one pass, never per posting. Each is over x, a row of _LISTED_POSTING, and gives the value
# derived(), just_under(), evidence_read() and last_activity() give the same row in Python; a test
# holds them together on every branch.
def _starts(column: str, prefix: str) -> str:
    return f"substr({column}, 1, {len(prefix)}) = '" + prefix.replace("'", "''") + "'"


def _in(values: tuple) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


_GATE_1_SQL = ("CASE WHEN x.triage_verdict IS NOT NULL AND x.triage_model IS NULL THEN CASE "
               + " ".join(f"WHEN {_starts('x.triage_rationale', start)} THEN '{reason}'"
                          for reason, start in GATE_1_RATIONALES.items()) + " END END")
_REQUIREMENTS_SQL = ("(json_type(x.triage_fields, '$.requirements') = 'array'"
                     " AND json_array_length(x.triage_fields, '$.requirements') > 0)")
FACET_SQL = {
    "decided_by": "CASE WHEN x.triage_model IS NOT NULL THEN 'model' WHEN x.triage_verdict IS NOT NULL THEN 'gate_1' END",
    "gate_1_reason": _GATE_1_SQL,
    "location_read": f"""CASE WHEN x.triage_model IS NOT NULL THEN json_extract(x.triage_fields, '$.location_fit')
                              WHEN x.triage_verdict IS NOT NULL
                                   AND {_starts('x.triage_rationale', GATE_1_RATIONALES['outside_us'])}
                              THEN 'outside_us' END""",   # gate_1_reason's outside_us: no other reason's words start it
    "evidence_read": f"""CASE WHEN x.triage_model IS NULL OR x.triage_verdict IS NULL
                                   OR x.triage_verdict NOT IN {_in(CHECKED_VERDICTS)} THEN NULL
                              WHEN x.evidence_at IS NOT NULL THEN 'checked'
                              WHEN x.state IN {_in(QUEUE_STATES)} AND {_REQUIREMENTS_SQL}
                                   AND {_asked_sql('x.triage_scoring')}
                                   AND x.check_given_up IS NULL THEN 'pending'
                              ELSE 'unchecked' END""",
    "added_by": f"CASE WHEN x.source IN {_in(POLLER_SOURCES)} THEN 'poller' ELSE 'you' END",
    "just_under": f"""CASE WHEN x.triage_model IS NOT NULL AND x.triage_verdict = 'skip'
                           THEN IFNULL(json_extract(x.triage_scoring, '$.verdict.reason') = 'score'
                                       AND x.triage_score >= {JUST_UNDER_FROM}, 0) ELSE 0 END""",   # its JSON read only
                                                                                          # for a model's skip (issue 659)
    "last_activity_at": "max(x.first_seen, IFNULL(x.job_at, ''), IFNULL(x.triage_at, ''), IFNULL(x.evidence_at, ''),"
                        " IFNULL(x.state_changed_at, ''), IFNULL(x.applied_at, ''))",
}
# One row per posting, only what the filters, the counts and the sorts read: the set is read once (§5).
# `ready`: untriaged with no triage pending, what Triage all queues (#32, §5). _lean_over reads it over `rows`, a
# posting's row with its company and its helpers; _LEAN over _LISTED_POSTING's, the one every other read shares.
def _lean_over(rows: str) -> str:
    return ("SELECT x.id, x.archived_at, x.state, x.triage_verdict, x.triage_score, x.triage_flags, x.title, x.company,"
            f" x.first_seen, ({fit_sql('x')}) AS fit, " + ", ".join(f"({sql}) AS {name}" for name, sql in FACET_SQL.items())
            + f", (CASE WHEN {_REQUIREMENTS_SQL} THEN NOT {_asked_sql('x.triage_scoring')} ELSE 0 END) AS nothing_to_check"
            + ", x.check_given_up"
            + ", (CASE WHEN x.state = 'discovered' AND x.triage_verdict IS NULL AND x.archived_at IS NULL"
              " THEN x.triage_pending IS NULL"                        # its pending triage read for an untriaged one only
              f" AND NOT (x.source = '{roles.MANUAL}' AND EXISTS (SELECT 1 FROM posting p WHERE p.id = x.id AND {UNFILLED_SQL}))"
              " ELSE 0 END) AS ready"                                 # nor a link whose page isn't read (issue 1705)
            + f" FROM ({rows}) x WHERE x.copy_of IS NULL")   # a group is one row, its lead's (issue 194)


_LEAN = _lean_over(_LISTED_POSTING)
# The Postings list's own rows (issues 659 and 1826, §5): _LEAN's columns and values, from posting_listed alone for the live
# postings and posting_listed_archived for the archived ones, about 200 bytes a posting: a triage's JSON is held there as
# the values the list takes from it, each written here as the index writes it, or SQLite would open the posting's row.
# What no index can hold is read by id, only for the postings that need it: an apply or consider no check has landed on
# (whether one is still to come), an untriaged posting of his own (a link whose page isn't read) and gate 1's reason,
# which the list never asks. The last job and the last sent application are grouped once, for the Updated sort alone.
_LIST_FIT = "CASE WHEN json_type(p.triage_fields, '$.requirements') IS NULL THEN NULL ELSE p.triage_score END"
_LIST_LOCATION = (f"CASE WHEN p.triage_model IS NOT NULL THEN p.triage_fields ->> '$.location_fit' WHEN p.triage_verdict IS NOT NULL"
                  f" AND {_starts('p.triage_rationale', GATE_1_RATIONALES['outside_us'])} THEN 'outside_us' END")
_LIST_UNDER = ("CASE WHEN p.triage_model IS NOT NULL AND p.triage_verdict = 'skip' THEN"
               f" IFNULL(p.triage_scoring ->> '$.verdict.reason' = 'score' AND p.triage_score >= {JUST_UNDER_FROM}, 0) ELSE 0 END")
_LIST_PASSED = " AND IFNULL(p.triage_verdict IN ('skip', 'blocked'), 0) = 0"   # SKIP_OR_BLOCKED's rows left out
_LIST_SEEN = "max(p.first_seen, IFNULL(p.triage_at, ''), IFNULL(p.evidence_at, ''), IFNULL(p.state_changed_at, ''))"


def _by_id(value: str) -> str:
    """`value`, over a posting named p, read from that posting's own row, found by its id (issue 1826)."""
    return f"(SELECT {value} FROM posting p WHERE p.id = l.id)"


# A link whose page isn't read yet (UNFILLED_SQL), its fetch found through job_posting: asked for an untriaged one of his
_LIST_UNFILLED = _by_id("typeof(p.jd_fetched_at) = 'null' AND EXISTS (SELECT 1 FROM job uj INDEXED BY job_posting"
                        " WHERE uj.kind = 'ingest_url' AND json_extract(uj.payload, '$.posting_id') = +p.id)")


def _list_lean(archived: bool, passed: bool) -> str:
    """The live postings as the list reads them, or with `archived` the archived ones: _LEAN's columns, in its order.
    `passed`, only those SKIP_OR_BLOCKED leaves, which the index holds together, before the rest. LIMIT -1 as _last_job's:
    never flattened, so each value is taken from the index, where a GROUP BY over the flattened row opens the posting's."""
    index, kept = ("posting_listed_archived", "NOT NULL") if archived else ("posting_listed", "NULL")
    asked = _asked_sql("p.triage_scoring")
    waits = f"l.modeled AND l.triage_verdict IN {_in(CHECKED_VERDICTS)} AND NOT l.checked"
    given_up = f"CASE WHEN {waits} THEN {_by_id(f'({_GIVEN_UP})')} END"
    rows = _REQUIREMENTS_SQL.replace("x.", "p.")
    return f"""WITH pt AS MATERIALIZED ({_PENDING_TRIAGE}), lj AS MATERIALIZED ({_LAST_JOB}), la AS MATERIALIZED ({_LAST_APPLIED})
        SELECT l.id, l.archived_at, l.state, l.triage_verdict, l.triage_score, l.triage_flags, l.title, c.name AS company,
               l.first_seen, l.fit,
               CASE WHEN l.modeled THEN 'model' WHEN l.triage_verdict IS NOT NULL THEN 'gate_1' END AS decided_by,
               {_by_id(_GATE_1_SQL.replace("x.", "p."))} AS gate_1_reason, l.location_read,
               CASE WHEN {waits} THEN CASE WHEN l.state IN {_in(QUEUE_STATES)} AND {_by_id(f"{rows} AND {asked}")}
                                                AND ({given_up}) IS NULL THEN 'pending' ELSE 'unchecked' END
                    WHEN l.modeled AND l.triage_verdict IN {_in(CHECKED_VERDICTS)} THEN 'checked' END AS evidence_read,
               CASE WHEN l.source IN {_in(POLLER_SOURCES)} THEN 'poller' ELSE 'you' END AS added_by, l.just_under,
               max(l.seen, IFNULL((SELECT job_at FROM lj WHERE lj.posting_id = l.id), ''),
                   IFNULL((SELECT applied_at FROM la WHERE la.posting_id = l.id), '')) AS last_activity_at,
               {_by_id(f"CASE WHEN {rows} THEN NOT {asked} ELSE 0 END")} AS nothing_to_check,
               {given_up} AS check_given_up,
               CASE WHEN l.state = 'discovered' AND l.triage_verdict IS NULL AND l.archived_at IS NULL
                    THEN NOT EXISTS (SELECT 1 FROM pt WHERE pt.posting_id = l.id)
                         AND NOT (l.source = '{roles.MANUAL}' AND {_LIST_UNFILLED}) ELSE 0 END AS ready
        FROM (SELECT p.id, p.archived_at, p.state, p.triage_verdict, p.triage_score, p.triage_flags, p.title, p.company_id,
                     p.first_seen, p.source, {_LIST_FIT} AS fit, p.triage_model IS NOT NULL AS modeled,
                     p.evidence_at IS NOT NULL AS checked, {_LIST_LOCATION} AS location_read, {_LIST_UNDER} AS just_under,
                     {_LIST_SEEN} AS seen
              FROM posting p INDEXED BY {index} WHERE p.copy_of IS NULL AND p.archived_at IS {kept}{_LIST_PASSED if passed else ""}
              LIMIT -1) l
        LEFT JOIN company c ON c.id = l.company_id"""


_LIST_LEAN = {(archived, passed): _list_lean(archived, passed) for archived in (False, True) for passed in (False, True)}

PAGE_SIZES = (25, 50, 100)                           # the rows a page holds, 50 by default (§6)
NONE = "none"                                        # a group's value for a posting with none (§5): untriaged for a verdict
NOTHING_TO_CHECK = "nothing_to_check"                # the Check group's value for an unchecked posting with no part to rule (§5)
# The summary's groups (§5, §6): each one's value for a posting, over f, a row of _LEAN.
GROUPS = {
    "verdict": "IFNULL(f.triage_verdict, 'untriaged')",
    "state": "f.state",                              # where each posting is: Proof's chips, Where it is (issue 1930)
    "decided_by": f"IFNULL(f.decided_by, '{NONE}')",
    "location_read": f"IFNULL(f.location_read, '{NONE}')",
    # f.evidence_read worked out once a row, nothing_to_check only for an unchecked one (issue 1389): its four values
    "evidence_read": f"""CASE f.evidence_read WHEN 'unchecked' THEN CASE WHEN f.nothing_to_check THEN '{NOTHING_TO_CHECK}'
                                                                   WHEN f.check_given_up = '{CHECK_OFF}' THEN '{CHECK_OFF}'
                                                                   ELSE 'unchecked' END
                              WHEN 'checked' THEN 'checked' WHEN 'pending' THEN 'pending' ELSE '{NONE}' END""",
    "added_by": "f.added_by",
    "company": "f.company",
}
VERDICT_VALUES = (*VERDICTS, "untriaged")
GROUP_VALUES = {"decided_by": ("model", "gate_1", NONE), "location_read": ("us", "unclear", "non_us", "outside_us", NONE),
                "evidence_read": ("checked", "pending", "unchecked", NOTHING_TO_CHECK, CHECK_OFF, NONE), "added_by": ("you", "poller")}
# Each header's sort, ascending (§6): text A to Z folding ASCII case as SQLite does, the verdict and
# the state in their orders, untriaged last; ties go to the newest id. A posting MISSING the sorted
# value (no company or title, no verdict for the fit) sorts last in both directions. Fit is the verdict first, apply
# first highest first (§5, Robin, Nov 12): _order builds it, the verdict's rank against the direction and the fit with it.
SORTS = {
    "company": "NULLIF(f.company, '') COLLATE NOCASE",   # empty and NULL alike: missing, tied, newest id first
    "title": "NULLIF(f.title, '') COLLATE NOCASE",
    "fit": "f.fit",
    "verdict": verdict_rank("f.triage_verdict"),
    "state": "CASE f.state " + " ".join(f"WHEN '{v}' THEN {i}" for i, v in enumerate(POSTING_STATES)) + " END",
    "added": "f.first_seen",
    "updated": "f.last_activity_at",
}
DIRECTIONS = ("asc", "desc")
MISSING = {"company": "NULLIF(f.company, '') IS NULL", "title": "NULLIF(f.title, '') IS NULL", "fit": "f.triage_verdict IS NULL"}


def _order(sort: str | None, direction: str, just_under: bool) -> str:
    """The list's order (§5, §6): a header's, a missing company or title, or an untriaged posting for the fit, last
    either way; Fit by the verdict, apply first when descending, then the fit, no fit last within its verdict either
    way; with none, just under the line by fit, highest first; otherwise newest id first. Ties: the newest id."""
    if sort == "fit":
        rank = "asc" if direction == "desc" else "desc"
        return (f"{MISSING[sort]}, {SORTS['verdict']} {rank}, f.fit IS NULL, {SORTS[sort]} {direction},"
                " f.id DESC")
    if sort in MISSING:
        return f"{MISSING[sort]}, {SORTS[sort]} {direction}, f.id DESC"
    if sort:
        return f"{SORTS[sort]} {direction}, f.id DESC"
    if just_under:
        return "f.triage_score DESC, f.id DESC"
    return "f.id DESC"


def _filter_terms(given: dict) -> list[tuple[str, str, list]]:
    """Each active filter's name, its WHERE term over f, and the term's arguments (§6)."""
    terms = []
    for name, value in given.items():
        if value in (None, "", False):
            continue
        if name == "company":
            terms.append((name, "f.company = ? COLLATE NOCASE", [value]))
        elif name == "q":
            terms.append((name, "instr(lower(IFNULL(f.company, '') || ' ' || IFNULL(f.title, '')), lower(?)) > 0", [value]))
        elif name == "score_check":
            terms.append((name, "EXISTS (SELECT 1 FROM json_each(f.triage_flags) WHERE value = ?)", [value]))
        elif name == "just_under":
            terms.append((name, "f.just_under = 1", []))
        elif name == "hide_skipped":                 # Show skipped off: gate 1's skips left out (issue 171, §6)
            terms.append((name, f"NOT {GATE_1_SKIP}", []))
        elif name == "hide_skip_blocked":            # the console's lists: no skip or blocked, whoever decided (issue 396, §6)
            terms.append((name, f"NOT {SKIP_OR_BLOCKED}", []))
        elif name == "dropped":                      # Dropped by you: what a Skip of his rejected (issue 1686, §6)
            terms.append((name, DROPPED, []))
        elif name == "has_note":                     # Has a note: a live note on the posting (issue 835, §6)
            terms.append((name, HAS_NOTE, []))
        else:
            terms.append((name, f"{GROUPS[name]} = ?", [value]))
    return terms


def _filters(given: dict, *, leave_out: str | None = None) -> tuple[list[str], list]:
    """The WHERE terms over f for every active filter but `leave_out`, a group's own (§6)."""
    where, args = [], []
    for name, term, more in _filter_terms(given):
        if name != leave_out:
            where.append(term)
            args += more
    return where, args


GATE_1_SKIP = "IFNULL(f.decided_by = 'gate_1' AND f.triage_verdict = 'skip', 0)"   # a skip no model made (issue 171, §5)
SKIP_OR_BLOCKED = "IFNULL(f.triage_verdict IN ('skip', 'blocked'), 0)"   # a verdict the console lists nowhere (issue 396, §5)
# A posting he dropped, which Restore brings back whatever its verdict (issue 1686, §5): rejected with the state its Skip
# found kept (`skipped_from`), or a hand skip from before it was kept (hand_skip). skipped_from is in no index, so it is
# read by id, and only for a rejected posting while the filter is on.
DROPPED = f"""(f.state = 'rejected' AND (IFNULL(f.triage_verdict IN ({', '.join(f"'{v}'" for v in HAND_SKIP_VERDICTS)}), 0)
              OR EXISTS (SELECT 1 FROM posting s WHERE s.id = f.id AND s.skipped_from IS NOT NULL)))"""
# A posting with at least one live note, a deleted one not counted (issue 835, §5): one EXISTS in the list's own query
HAS_NOTE = "EXISTS (SELECT 1 FROM posting_note n WHERE n.posting_id = f.id AND n.deleted_at IS NULL)"
# The filters Skipped by rules sets for itself or leaves off, so `counts.skipped` is what that view would list with
# every other filter as it is (issue 931, §5): its verdict and decided_by are its own, it hides no skip, and Dropped by
# you is another view, one at a time with it.
SKIPPED_VIEW_LEAVES = frozenset({"verdict", "decided_by", "hide_skipped", "hide_skip_blocked", "dropped"})


def _where(terms: list[str]) -> str:
    return " WHERE " + " AND ".join(terms) if terms else ""


def _nocase(text: str) -> str:
    """SQLite's NOCASE: ASCII folded to lower case, every other character as it is."""
    return text.translate(_ASCII_LOWER)


# Reads kept while the database is unchanged (§5, The time budget; issue 1389). An API read names its database and the
# version SQLite gives it (`PRAGMA data_version` on a connection the API keeps for nothing else, which moves at every
# commit any other connection makes, any process's), and a statement read through read_kept with the same words and
# arguments under that same version is answered from memory. Any write clears it: the next read sees a new version.
# Outside an API read (a worker, the CLI, a test's own call), nothing is kept and every read goes to the database.
_VERSION: contextvars.ContextVar = contextvars.ContextVar("version", default=None)
_KEPT: dict = {}                                     # the database's key -> (its version, {(sql, args): rows})
_KEPT_LOCK = threading.Lock()
KEPT_READS = 16                                      # the reads kept for one version at most, the oldest dropped first


@contextmanager
def versioned(key, version):
    """Inside, read_kept keeps its reads for `key`'s database at `version` (issue 1389); None keeps none."""
    token = _VERSION.set(None if version is None else (key, version))
    try:
        yield
    finally:
        _VERSION.reset(token)


class Watch:
    """The API's own connection to its database, read-only and kept open, asked only `PRAGMA data_version`: the version
    read_kept keys its reads by (issue 1389). A moved database (a test's) opens a new one, under a new key."""

    def __init__(self):
        self.lock, self.path, self.conn, self.opened = threading.Lock(), None, None, 0

    def version(self, path) -> tuple | None:
        """(key, version) for the database at `path`, or None when it can't be read, which keeps nothing."""
        with self.lock:
            if self.conn is None or self.path != str(path):
                self.close()
                try:
                    where = "file:" + quote(str(Path(path).resolve())) + "?mode=ro"
                    self.conn = sqlite3.connect(where, uri=True, check_same_thread=False, isolation_level=None)
                except sqlite3.Error:
                    return None
                self.path, self.opened = str(path), self.opened + 1
            try:
                return (self.path, id(self), self.opened), self.conn.execute("PRAGMA data_version").fetchone()[0]
            except sqlite3.Error:
                self.close()
                return None

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = None


def read_kept(conn: sqlite3.Connection, sql: str, args=()) -> list[tuple]:
    """The rows of `sql` with `args`, as tuples: from memory when the same read was made at this database's version,
    else from the database, then kept for the version (issue 1389). Only for a read whose answer is the data alone,
    never the clock: a statement asking SQLite for 'now' must not come through here."""
    seen = _VERSION.get()
    if seen is None:
        return [tuple(r) for r in conn.execute(sql, args)]
    key, version = seen
    asked = (sql, tuple(args))
    with _KEPT_LOCK:
        held = _KEPT.get(key)
        if held is not None and held[0] == version and asked in held[1]:
            return held[1][asked]
    rows = [tuple(r) for r in conn.execute(sql, args)]
    with _KEPT_LOCK:
        held = _KEPT.get(key)
        if held is None or held[0] != version:
            for old in [k for k in _KEPT if k[:2] == key[:2] and k != key]:   # this Watch's earlier openings (issue 1491)
                del _KEPT[old]
            held = _KEPT[key] = (version, {})
        held[1][asked] = rows
        while len(held[1]) > KEPT_READS:
            del held[1][next(iter(held[1]))]
    return rows


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_LIST_SET = {which: f"WITH f AS (SELECT * FROM ({lean})) " for which, lean in _LIST_LEAN.items()}   # (archived, passed)


def postings(conn: sqlite3.Connection, *, state: str | None = None, verdict: str | None = None,
             company: str | None = None, q: str | None = None, just_under: bool = False,
             decided_by: str | None = None, location_read: str | None = None, score_check: str | None = None,
             evidence_read: str | None = None, added_by: str | None = None, hide_skipped: bool = False,
             hide_skip_blocked: bool = False, has_note: bool = False, dropped: bool = False, archived: bool = False,
             sort: str | None = None,
             direction: str = "desc", page: int = 1, size: int = 50, open_id: int | None = None) -> dict:
    """The browse table, one page at a time (§5): every filter, the search and the sort applied in
    SQL, and the summary's counts over the whole filtered set, each group's over the postings
    passing every other filter (§6). archived reads the archived postings, and only them. open_id
    returns the page holding that posting, `opened` false when the filters hide it. A page past
    the last is the last. has_note keeps only the postings with a live note, and `counts.has_note` counts them over
    every other filter (issue 835). dropped keeps only the postings he dropped, whatever their verdict (DROPPED, issue 1686).

    The set is read once for the counts (issue 659): one grouped pass gives each combination of the groups' values,
    the flags, the three counted marks and every filter's match, with how many postings hold it, and the counts are
    summed from those few rows here, each group's over the combinations passing every other filter. Then the page's
    ids, in the list's order (and, with open_id, that posting's place first)."""
    given = {"state": state, "verdict": verdict, "company": company, "q": q, "decided_by": decided_by,
             "location_read": location_read, "score_check": score_check, "evidence_read": evidence_read,
             "added_by": added_by, "just_under": just_under, "hide_skipped": hide_skipped,
             "hide_skip_blocked": hide_skip_blocked, "has_note": has_note, "dropped": dropped}
    base = _LIST_SET[bool(archived), False]          # every posting, for the counts
    listed = _LIST_SET[bool(archived), bool(hide_skip_blocked)]   # what the page can list: no skip read to leave it out
    terms = _filter_terms(given)
    plain = [name for name in GROUPS if name != "company"]
    columns = [GROUPS[name] for name in plain] + ["f.company"]
    columns += ["CASE WHEN f.triage_flags = '[]' THEN 0 ELSE EXISTS (SELECT 1 FROM json_each(f.triage_flags) WHERE value = ?) END"
                for _ in SCORE_CHECK]                # most postings hold no flag: no JSON read for them
    columns += ["f.just_under = 1", GATE_1_SKIP, "f.ready = 1", HAS_NOTE]
    columns += [f"IFNULL({term}, 0)" for _, term, _ in terms]
    args = [*SCORE_CHECK] + [a for _, _, more in terms for a in more]
    grouped = (base + f"SELECT {', '.join(columns)}, count(*) FROM f"
               f" GROUP BY {', '.join(str(i) for i in range(1, len(columns) + 1))}")
    counts = {name: {} for name in (*GROUPS, "score_check")}
    folded: dict[str, list] = {}                     # a company's name folded as NOCASE -> [its least name, count]
    total = everything = ready = skips = under = skipped = noted = 0
    names = [name for name, _, _ in terms]
    for row in read_kept(conn, grouped, args):      # the counts' one pass, kept while nothing is written (issue 1389)
        values, n = row[:len(plain)], row[-1]
        name, flags = row[len(plain)], row[len(plain) + 1:len(plain) + 1 + len(SCORE_CHECK)]
        is_under, is_skip, is_ready, is_noted = row[len(plain) + 1 + len(SCORE_CHECK):len(plain) + 5 + len(SCORE_CHECK)]
        missed = [k for k, m in zip(names, row[len(plain) + 5 + len(SCORE_CHECK):-1]) if not m]
        everything += n
        skipped += n if is_skip and set(missed) <= SKIPPED_VIEW_LEAVES else 0
        if len(missed) > 1:                          # fails two filters: no count leaves out both
            continue
        passes = lambda leave_out: not missed or missed == [leave_out]   # every filter but `leave_out`
        for group, value in zip(plain, values):
            if passes(group):
                counts[group][value] = counts[group].get(value, 0) + n
        if name is not None and passes("company"):
            entry = folded.setdefault(_nocase(name), [name, 0])
            entry[0], entry[1] = min(entry[0], name), entry[1] + n
        if passes("score_check"):
            for flag, held in zip(SCORE_CHECK, flags):
                if held:
                    counts["score_check"][flag] = counts["score_check"].get(flag, 0) + n
        under += n if is_under and passes("just_under") else 0
        skips += n if is_skip and passes("hide_skipped") else 0
        noted += n if is_noted and passes("has_note") else 0
        if not missed:
            total += n
            ready += n if is_ready else 0
    for group in (*plain, "score_check"):            # each in the order SQL's GROUP BY gave it: by its value
        counts[group] = dict(sorted(counts[group].items()))
    counts["company"] = {name: n for _, (name, n) in sorted(folded.items())}
    counts["just_under"] = under
    counts["skipped"] = skipped
    counts["has_note"] = noted
    where, more = _filters(given)
    order = _order(sort, direction, just_under)
    opened_at = None
    if open_id is not None:                          # its place in the list's order, None when the filters hide it
        found = read_kept(conn, listed + f"SELECT rn FROM (SELECT f.id, ROW_NUMBER() OVER (ORDER BY {order}) AS rn"
                          f" FROM f{_where(where)}) WHERE id = ?", [*more, open_id])
        opened_at = found[0][0] if found else None
    pages = max(1, -(-total // size))
    if opened_at is not None:
        page = (opened_at - 1) // size + 1
    page = min(max(1, page), pages)
    ids = [r[0] for r in read_kept(conn, listed + f"SELECT f.id FROM f{_where(where)} ORDER BY {order} LIMIT ? OFFSET ?",
                                   [*more, size, (page - 1) * size])] if total else []
    found = shown_listed(conn, ids)                  # the page's rows and their own jobs alone (issue 1389)
    return {"rows": [_listed(found[i]) for i in ids], "total": total, "all": everything, "page": page, "size": size,
            "opened": None if open_id is None else opened_at is not None, "counts": counts, "triage_all": ready,
            "gate_1_skips": skips}


def last_poll(conn: sqlite3.Connection) -> dict | None:
    """The line over the poller's table (issue 171, §5, §6): the latest poll_all that ran (done, not skipped as paused),
    {finished_at, polled, new, gate_1}, gate_1 its {blocked, skipped, passed} when gate 1 ran at that poll
    (policy.poll_triage false), else None; None when no poll has run."""
    row = conn.execute(f"""SELECT id, finished_at, result FROM job WHERE kind = 'poll_all' AND state = 'done'
                            AND json_extract(result, '$.skipped') IS NULL AND {TOP_POLL}
                          ORDER BY finished_at DESC, id DESC LIMIT 1""").fetchone()
    if row is None:
        return None
    result = json.loads(row["result"] or "{}")
    polled, new = result.get("polled", 0), result.get("new", 0)
    for batch in conn.execute("""SELECT result FROM job WHERE kind = 'poll_all' AND state = 'done'
                                   AND json_extract(payload, '$.poll_job_id') = ?""", (row["id"],)):
        found = json.loads(batch["result"] or "{}")     # its YC batches' boards and postings count with it (issue 180)
        polled, new = polled + found.get("polled", 0), new + found.get("new", 0)
    return {"finished_at": row["finished_at"], "polled": polled, "new": new, "gate_1": result.get("gate_1")}


def ready_to_triage(conn: sqlite3.Connection, **filters) -> list[dict]:
    """Triage all's postings (#32, §5): every posting the Postings filters show (`postings`' own filters, archived ones
    never) that is untriaged with no triage pending, newest id first, each {id, title, location, jd_text, company}, the fields
    gate 1 reads, with source and kept_at, which say whether it is his own (issue 1696), and role_group and role_kind,
    which the triage order and a Stats pile read (issue 193). The count is the list's `triage_all`."""
    given = {k: filters.get(k) for k in ("state", "verdict", "company", "q", "decided_by", "location_read",
                                         "score_check", "evidence_read", "added_by")}
    given["just_under"] = filters.get("just_under", False)
    given["hide_skipped"] = filters.get("hide_skipped", False)
    given["hide_skip_blocked"] = filters.get("hide_skip_blocked", False)
    given["has_note"] = filters.get("has_note", False)
    given["dropped"] = filters.get("dropped", False)
    where, args = _filters(given)
    ids = [r["id"] for r in conn.execute(
        _LIST_SET[False, True] + f"SELECT f.id FROM f{_where(['f.ready = 1', *where])} ORDER BY f.id DESC",
        args)]
    return [dict(r) for r in conn.execute(
        f"SELECT p.id, p.title, p.location, p.jd_text, p.source, p.kept_at, p.role_group, p.role_kind, c.name AS company"
        f" FROM posting p"
        f" LEFT JOIN company c ON c.id = p.company_id WHERE p.id IN (SELECT value FROM json_each(?)) ORDER BY p.id DESC",
        (json.dumps(ids),))]


def night_ready(conn: sqlite3.Connection, night: str) -> list[int]:
    """The postings the night that began at `night` still takes (#129, §2.1, Overnight): every one Triage all would queue
    with no filters (untriaged, no triage pending, `waiting` on a batch included, not archived, as ready_to_triage) whose triage no job has tried since
    that start, none created or started at or after it, so a posting joins a night's run once and a triage that failed
    or parked that night is never queued again in it. In the order triage runs (§2.4, issues 193, 230 and 239,
    roles.in_order): yours first, then each company's postings together, the companies with one posting first, a
    company's postings other, research, testing and QA, senior, oldest id first within each. One pass over the triage jobs, never one per posting, since the worker asks on every
    loop while the window is open. A posting the poller marked (poll_gate set, issue 171) is left out: it is triaged
    only when you ask (Robin, Nov 18: "Skip them"), or by the night once yours are done under policy.night_poller
    (night_poller_ready, issue 290). A posting of a full company is left out unless it is yours or brought back
    (not_full_sql, issue 983). Each company's postings are held to its room for the night's day (_night_split, issue
    1028), its best first."""
    return [p["id"] for p in roles.in_order(_night_split(conn, night)[0], best=True)]


def night_poller_ready(conn: sqlite3.Connection, night: str) -> list[int]:
    """The poller's postings the night that began at `night` may take under policy.night_poller (issue 290, §2.1,
    Overnight; §2.3, Only new postings): the ones it marked (poll_gate set) that are untriaged, with no triage pending,
    not archived, no copy, not of a full company (issue 983), and not tried since that start, as night_ready reads the others; in the triage order, newest
    first where that order reads oldest first (roles.in_order, newest), since a fresh posting is the likelier interview.
    Each company's are held to the room night_ready leaves it (_night_split, issue 1028)."""
    return [p["id"] for p in roles.in_order(_night_split(conn, night)[1], newest=True)]


def night_poller_any(conn: sqlite3.Connection, night: str) -> bool:
    """Whether night_poller_ready would hold at least one posting (issue 317, §2.1, Overnight): one EXISTS query over the
    same rows, so a night with none of the poller's ready never loads and orders them; when some are, whether any is
    left inside its company's room (_night_split, issue 1028), with no ordering pass."""
    if conn.execute(f"SELECT EXISTS ({_night_sql(conn, 'p.poll_gate IS NOT NULL')})", (*PENDING, night, night)).fetchone()[0] != 1:
        return False
    return bool(_night_split(conn, night, ordered=False)[1])


def night_poller_count(conn: sqlite3.Connection, night: str) -> int:
    """How many postings night_poller_ready holds for the night that began at `night` (issue 323, §2.1, Overnight; §5):
    one COUNT over the same rows, with no ordering pass, for GET /api/nightly's `poller` and Activity's night. Inside
    read_once, each night's counts are read once (issue 409)."""
    counts = _night_counted(conn, night)
    return (_night_count(conn, night) if counts is None else counts)[1]


def night_ready_count(conn: sqlite3.Connection, night: str) -> int:
    """len(night_ready(conn, night)), over the same rows with no ordering pass (issue 409)."""
    counts = _night_counted(conn, night)
    return (_night_count(conn, night) if counts is None else counts)[0]


# Every claimer with a job, each found from the one before it, ending with the NULL of a job no worker claimed.
_CLAIMERS = """WITH RECURSIVE claimer (name) AS (SELECT min(claimed_by) FROM job UNION
                SELECT (SELECT min(j.claimed_by) FROM job j WHERE j.claimed_by > claimer.name) FROM claimer WHERE name IS NOT NULL)"""
# (kind, claimer, latest start, latest move) of each kind and claimer with a job, the kinds given as a JSON list.
_MOVED = _CLAIMERS + """
            SELECT kind, name, started, moved FROM (
              SELECT k.value AS kind, claimer.name AS name,
                     (SELECT max(j.started_at) FROM job j INDEXED BY job_moved
                      WHERE j.claimed_by IS claimer.name AND j.kind = k.value) AS started,
                     (SELECT max(max(IFNULL(j.started_at, ''), IFNULL(j.finished_at, ''))) FROM job j INDEXED BY job_last
                      WHERE j.claimed_by IS claimer.name AND j.kind = k.value) AS moved
              FROM claimer CROSS JOIN json_each(?) k) WHERE moved IS NOT NULL"""


def _moved_once(conn: sqlite3.Connection) -> str | None:
    """Inside read_once, each kind's and claimer's latest start and latest move, one read as JSON for worker_status,
    which takes its lane's from them as its own read would; None outside it (issue 409). The claimers first, each found
    from the one before it, then each one's last entry a kind in job_moved and job_last, never every job (issue 1822)."""
    if getattr(_ONCE, "nights", None) is None:
        return None
    if _ONCE.moved is None:
        from jobagent import jobs                    # jobs imports this module: on use
        _ONCE.moved = json.dumps([list(r) for r in conn.execute(_MOVED, (json.dumps(jobs.KINDS),))])
    return _ONCE.moved


def _night_counted(conn: sqlite3.Connection, night: str) -> tuple[int, int] | None:
    """Inside read_once, (night_ready_count, night_poller_count) for `night`, both from one pass over the untriaged
    postings no triage has tried since it, read once a night; None outside it (issue 409)."""
    counts = getattr(_ONCE, "nights", None)
    if counts is None:
        return None
    if night not in counts:
        counts[night] = _night_count(conn, night)
    return counts[night]


_ONCE = threading.local()                            # read_once's reads, this thread's request only


@contextmanager
def read_once():
    """Within it, on this thread, the night's two counts (night_ready_count, night_poller_count) are read in one pass
    once a night, and latest_fill_jobs once: GET /api/tonight asks the counts for the night and the switch, which share
    a start inside the window, and the fills for Needs you and for the lanes' rows; and every worker's latest start
    and move, one grouped pass, for worker_status (issue 409); and the full companies once, for both night counts'
    not_full_sql (issue 1389). Nothing is written inside it."""
    _ONCE.nights, _ONCE.fills, _ONCE.moved, _ONCE.full = {}, None, None, None
    try:
        yield
    finally:
        _ONCE.nights = _ONCE.fills = _ONCE.moved = _ONCE.full = None


# The untriaged postings matching `which` that no triage has tried since the night's start (_night_split's rows), read
# as `columns`.
_NIGHT_ROWS = f"p.id, p.source, p.role_group, p.company_id, p.kept_at, p.poll_gate, {_UNSURE} AS unsure"
_NIGHT_UNTRIED = f"""SELECT {{columns}} FROM posting p{{index}}
            WHERE {UNTRIAGED_SQL} AND NOT {UNFILLED_SQL} AND {{which}} AND {{full}} AND p.id NOT IN (
              SELECT {_ABOUT} FROM job j INDEXED BY job_claim WHERE j.kind = 'triage_posting'
                AND j.state IN ({', '.join('?' * len(PENDING))}) AND {_ABOUT} IS NOT NULL
              UNION ALL SELECT {_ABOUT} FROM job j INDEXED BY job_triages WHERE j.kind = 'triage_posting'
                AND j.created_at >= ? AND {_ABOUT} IS NOT NULL
              UNION ALL SELECT {_ABOUT} FROM job j INDEXED BY job_triage_starts WHERE j.kind = 'triage_posting'
                AND j.started_at >= ? AND {_ABOUT} IS NOT NULL)"""


def _night_sql(conn: sqlite3.Connection, which: str, columns: str = _NIGHT_ROWS, pol: dict | None = None,
               index: str = "") -> str:
    """_NIGHT_UNTRIED for `which`, a posting of a full company left out unless it is yours or brought back
    (not_full_sql, §2.1, Overnight; issue 983), read with today's policy, or `pol` when the caller has read it."""
    from jobagent import llm                          # llm imports this module: on use
    return _NIGHT_UNTRIED.format(columns=columns, index=index, which=which, full=not_full_sql(conn, llm.policy() if pol is None else pol))


# A posting's company where it counts toward the company's night (counts_per_company, the same rule), else null, and
# whether the poller marked it. typeof answers from the head of the row, where IS NULL reads on past the posting's text.
_NIGHT_COUNTED = (f"CASE WHEN p.source IS NOT '{roles.MANUAL}' AND typeof(p.kept_at) = 'null' THEN p.company_id END,"
                  " typeof(p.poll_gate) != 'null'")


def _night_count(conn: sqlite3.Connection, night: str) -> tuple[int, int]:
    """How many rows _night_split holds, (ready, poller), with no posting's row built or grouped in Python (issue 1491:
    2,700 of them were a quarter of GET /api/tonight's CPU): a company's that count, at most its room, the ones the
    poller didn't mark first; every other posting counted as it is."""
    from jobagent import llm                          # llm imports this module: on use
    pol = llm.policy()                               # read once for the full companies and the room
    pairs = conn.cursor()
    pairs.row_factory = None                         # plain (company, marked) pairs, counted as they come
    groups = Counter(pairs.execute(_night_sql(conn, "1", _NIGHT_COUNTED, pol, " INDEXED BY posting_waiting"), (*PENDING, night, night)))
    used, cap = company_triages(conn, triage_day(conn, night)), llm.triage_per_company(pol)
    out = [groups.pop((None, 0), 0), groups.pop((None, 1), 0)]
    for company_id in {c for c, _ in groups}:
        room = max(0, cap - used.get(company_id, 0))
        ready = min(room, groups.get((company_id, 0), 0))
        out[0] += ready
        out[1] += min(room - ready, groups.get((company_id, 1), 0))
    return out[0], out[1]


def _night_split(conn: sqlite3.Connection, night: str, *, ordered: bool = True) -> tuple[list[dict], list[dict]]:
    """night_ready's and night_poller_ready's rows, the untriaged postings no triage has tried since `night` (one pass
    over the triage jobs, never one per posting), each company's held to its room (within_room, §2.4, Spend per company;
    issue 1028): policy.triage_per_company less its triages in the night's day holding `night` (company_triages), the
    ones the poller didn't mark taking it first, so the poller's get what is left. (ready, poller), unordered."""
    from jobagent import llm                          # llm imports this module: on use
    rows = [dict(r) for r in conn.execute(_night_sql(conn, "1"), (*PENDING, night, night))]
    used, cap = company_triages(conn, triage_day(conn, night)), llm.triage_per_company()
    ready = within_room([r for r in rows if r["poll_gate"] is None], used, cap, ordered=ordered)
    return ready, within_room([r for r in rows if r["poll_gate"] is not None], used, cap, ordered=ordered)


def overridden_ids(conn: sqlite3.Connection, ids=None) -> set[int]:
    """Every posting whose latest triage_posting job carries skip_gate_1: true (`overridden`, for all at once; §2.4);
    with `ids`, only those postings', their jobs found through job_posting (issue 1826)."""
    by = "" if ids is None else " INDEXED BY job_posting"
    return {r[0] for r in conn.execute(
        f"""SELECT posting_id FROM (
             SELECT CAST(json_extract(payload, '$.posting_id') AS INTEGER) AS posting_id,
                    json_type(payload, '$.skip_gate_1') = 'true' AS skip,
                    ROW_NUMBER() OVER (PARTITION BY json_extract(payload, '$.posting_id') ORDER BY id DESC) AS n
             FROM job{by} WHERE kind = 'triage_posting'{_of(None if ids is None else _among(ids))}) WHERE n = 1 AND skip""")}


# What a click costs (#32, §5): per job kind, the median spend and run time of its last ESTIMATE_JOBS done jobs that made
# a model call. A triage counts the evidence checks it led to (their parent_job_id) with it; a tailor's review in its loop
# is already on its own job. Spend is what the budget counts, a timed-out call at its timeout_cost (jobs.spend).
ESTIMATE_JOBS = 20
PAID_KINDS = ("triage_posting", "check_evidence", "tailor_resume", "review_resume", "revise_resume", "tailor_answer",
              "tailor_cover_letter", "fill_application")   # the kinds whose handlers call a model (§2.1)
_RUN_SECONDS = "(julianday({j}.finished_at) - julianday({j}.started_at)) * 86400"
# The same calls at one price, whichever each was made at (issue 2077): in full, a batch's call at twice what its row holds;
# and at a batch's half, a decision call's, over the gateway, as it is, since no batch takes one (§2.1, §3).
_FULL_COST = ("(SELECT SUM(CASE WHEN l.batch_id IS NOT NULL AND l.cost IS NOT NULL THEN 2 * l.cost"
              " ELSE COALESCE(l.cost, l.timeout_cost, 0) END) FROM llm_call l WHERE l.job_id = {j}.id AND l.job_id > 0)")
_HALF_COST = ("(SELECT SUM(CASE WHEN l.batch_id IS NOT NULL AND l.cost IS NOT NULL OR l.gateway_cost IS NOT NULL"
              " OR substr(l.prompt, 1, 4) = 'jev_' THEN COALESCE(l.cost, 0)"
              " ELSE COALESCE(l.cost, l.timeout_cost, 0) / 2 END) FROM llm_call l WHERE l.job_id = {j}.id AND l.job_id > 0)")
# When a job's first request was stored for a batch, NULL for one that never waited; and the seconds from it to its end.
_STORED = "(SELECT MIN(b.stored_at) FROM batch_request b INDEXED BY batch_request_stored WHERE b.job_id = {j}.id)"
_WAITED = "(julianday({j}.finished_at) - julianday(" + _STORED + ")) * 86400"
# estimates' rows for a triage alone (issue 1826): its last jobs walked newest first in job_triaged until ESTIMATE_JOBS
# of them made a Claude triage call, each with its own calls and the checks it led to, never every job's calls summed.
_TRIAGE_MEDIANS = f"""
    SELECT 'triage_posting' AS kind, r.seconds + IFNULL(SUM({_RUN_SECONDS.format(j='c')}), 0) AS seconds,
           r.cost + IFNULL(SUM({_FULL_COST.format(j='c')}), 0) AS cost,
           r.half + IFNULL(SUM({_HALF_COST.format(j='c')}), 0) AS half,
           CASE WHEN r.stored IS NOT NULL OR COUNT({_STORED.format(j='c')}) > 0 THEN
                (julianday(MAX(r.finished_at, IFNULL(MAX(c.finished_at), r.finished_at)))
                 - julianday(MIN(IFNULL(r.stored, r.started_at), r.started_at))) * 86400 END AS waited
    FROM (SELECT j.id, j.started_at, j.finished_at, {_RUN_SECONDS.format(j='j')} AS seconds, {_FULL_COST.format(j='j')} AS cost,
                 {_HALF_COST.format(j='j')} AS half, {_STORED.format(j='j')} AS stored
          FROM job j INDEXED BY job_triaged
          WHERE j.kind = 'triage_posting' AND j.state = 'done' AND j.started_at IS NOT NULL AND j.finished_at IS NOT NULL
            AND EXISTS (SELECT 1 FROM llm_call l WHERE l.job_id = j.id AND l.job_id > 0 AND l.prompt = 'triage')
            AND NOT IFNULL(json_extract(j.payload, '$.fixes_only'), 0)
          ORDER BY j.finished_at DESC, j.id DESC LIMIT ?) r
    LEFT JOIN job c INDEXED BY job_check_of ON c.kind = 'check_evidence' AND c.parent_job_id = r.id
    GROUP BY r.id"""
# estimates' rows for another paid kind (issue 1824): its last jobs walked newest first in job_paid until ESTIMATE_JOBS of
# them made a model call, each with its own calls. Ask for fixes is no review (#153).
_KIND_MEDIANS = f"""
    SELECT j.id AS id, {_RUN_SECONDS.format(j='j')} AS seconds, {_FULL_COST.format(j='j')} AS cost, {_HALF_COST.format(j='j')} AS half,
           {_WAITED.format(j='j')} AS waited FROM job j INDEXED BY job_paid
    WHERE j.kind = ? AND j.state = 'done' AND j.kind IN ({', '.join(f"'{k}'" for k in PAID_KINDS if k != 'triage_posting')})
      AND j.started_at IS NOT NULL AND j.finished_at IS NOT NULL AND NOT IFNULL(j.payload ->> '$.fixes_only', 0)
      AND EXISTS (SELECT 1 FROM llm_call l WHERE l.job_id = j.id AND l.job_id > 0)
    ORDER BY j.finished_at DESC, j.id DESC LIMIT ?"""


def estimates(conn: sqlite3.Connection, kinds: tuple[str, ...] = PAID_KINDS) -> dict:
    """GET /api/estimates (#32, §5): {kind: {jobs, cost, seconds}} for each of PAID_KINDS, `jobs` how many the medians
    read (at most ESTIMATE_JOBS), `cost` in dollars, at the full price whichever each call was made at, and `seconds` the
    medians, both null with no history, and the two prices side by side (both_prices, issue 2077); a review_resume
    with `fixes_only` (Revise's Ask for fixes, issue #153) is no review and never read. Beside them, `review_fixes`, Ask
    for fixes' own estimate (ask_fixes_estimate). Read-only. `kinds`, some of PAID_KINDS, reads only those, by the same
    rule, and no `review_fixes` (GET /api/tonight's triage median, issue 409)."""
    out = {}
    for kind in kinds:
        mine = (conn.execute(_TRIAGE_MEDIANS, (ESTIMATE_JOBS,)) if kind == "triage_posting"
                else conn.execute(_KIND_MEDIANS, (kind, ESTIMATE_JOBS))).fetchall()
        out[kind] = {"jobs": len(mine),
                     "cost": statistics.median(r["cost"] for r in mine) if mine else None,
                     "seconds": statistics.median(r["seconds"] for r in mine) if mine else None,
                     **quartiles([r["cost"] for r in mine]),
                     **both_prices([(r["seconds"], r["half"], r["waited"]) for r in mine], batched=kind in BATCHED_KINDS)}
    if kinds == PAID_KINDS:
        out[ASK_FIXES] = ask_fixes_estimate(conn)
    return {kind: {**e, **dict(zip(("noun_said", "nouns_said"), plain.estimate_nouns(kind)))} for kind, e in out.items()}


# The kinds whose calls a day's batch takes (§2.1, Batches, day and night; issue 2077): each safe to run again from its
# start with its replies replayed. tailor_answer is not: each run asks the outside reader again, paid and never replayed,
# and stores drafts between its calls, which the next run reads as earlier ones.
BATCHED_KINDS = ("triage_posting", "check_evidence", "tailor_resume", "revise_resume", "review_resume")


def both_prices(rows: list[tuple], *, batched: bool) -> dict:
    """The rest of an estimate (issue 2077, §5): `minutes`, the median minutes of the jobs made at once, and `half`, null
    for a kind no batch takes, else {cost, low, high, minutes}: the same jobs' cost with every Claude call at a batch's
    price, its median and quartiles, and the median minutes from the first request stored to the end of the jobs that
    waited for one. Minutes are null with no such job. `rows`, each job's (seconds, half cost, seconds waited or None)."""
    def middle(seconds: list[float]) -> float | None:
        return round(statistics.median(seconds) / 60, 1) if seconds else None
    out = {"minutes": middle([s for s, _, waited in rows if waited is None]), "half": None}
    if batched:
        costs = [half for _, half, _ in rows]
        kept = quartiles(costs)
        out["half"] = {"cost": statistics.median(costs) if costs else None, "low": kept["low"], "high": kept["high"],
                       "minutes": middle([waited for _, _, waited in rows if waited is not None])}
    return out


def draft_with_notes_estimate(conn: sqlite3.Connection) -> dict:
    """What a draft that makes the company's notes costs, as GET /api/estimates words a kind's (§5, A quote kept with its
    job; issue 2187): the last ESTIMATE_JOBS tailor_answer jobs, each less the notes call it made itself, plus the median
    and the quartiles of those notes calls, so a job that made one never counts it twice. tailor_answer's own estimate
    when none of them made one. Read-only."""
    plain_one = estimates(conn, ("tailor_answer",))["tailor_answer"]
    mine = {r["id"]: r["cost"] for r in conn.execute(_KIND_MEDIANS, ("tailor_answer", ESTIMATE_JOBS))}
    notes = {r["job_id"]: r["cost"] for r in conn.execute(
        f"""SELECT job_id, SUM({_STANDARD_COST}) AS cost FROM llm_call
            WHERE job_id IN (SELECT value FROM json_each(?)) AND job_id > 0 AND prompt = 'company_notes'
            GROUP BY job_id""", (json.dumps(list(mine)),))}
    if not notes:
        return plain_one
    drafts = [cost - notes.get(job_id, 0) for job_id, cost in mine.items()]
    of_drafts, of_notes = quartiles(drafts), quartiles(list(notes.values()))
    return {**plain_one, "cost": statistics.median(drafts) + statistics.median(notes.values()),
            "low": of_drafts["low"] + of_notes["low"], "high": of_drafts["high"] + of_notes["high"]}


ASK_FIXES = "review_fixes"                           # GET /api/estimates' entry for Revise's Ask for fixes (issue #153)
# A review_fixes call at the price an Ask pays, the standard one: a batch call stored its half price, so twice that; a
# timed-out call what jobs.spend counts for it.
_STANDARD_COST = "CASE WHEN cost IS NOT NULL AND batch_id IS NOT NULL THEN 2 * cost ELSE COALESCE(cost, timeout_cost, 0) END"


def ask_fixes_estimate(conn: sqlite3.Connection) -> dict:
    """GET /api/estimates' `review_fixes` (issue #153, §5): `cost` the median of the last ESTIMATE_JOBS review_fixes
    calls, newest first, whichever job made them, each at the standard price; `jobs` how many calls it read; `seconds`
    the median run time of the last ESTIMATE_JOBS done Ask jobs (review_resume with `fixes_only`). Each null with none.
    Its half price is half of each call's, one Claude call an Ask (both_prices, issue 2077)."""
    costs = [r[0] for r in conn.execute(
        f"""SELECT {_STANDARD_COST} FROM llm_call INDEXED BY llm_call_asks WHERE prompt = 'review_fixes'
            ORDER BY created_at DESC, id DESC LIMIT ?""", (ESTIMATE_JOBS,))]
    ran = [tuple(r) for r in conn.execute(
        f"""SELECT {_RUN_SECONDS.format(j='j')}, {_WAITED.format(j='j')} FROM job j INDEXED BY job_asks
            WHERE j.kind = 'review_resume' AND j.state = 'done' AND j.started_at IS NOT NULL AND j.finished_at IS NOT NULL
              AND IFNULL(j.payload ->> '$.fixes_only', 0)
            ORDER BY j.finished_at DESC, j.id DESC LIMIT ?""", (ESTIMATE_JOBS,))]
    seconds, half = [r[0] for r in ran], quartiles([c / 2 for c in costs])
    times = both_prices([(s, 0, waited) for s, waited in ran], batched=True)
    return {"jobs": len(costs), "cost": statistics.median(costs) if costs else None,
            "seconds": statistics.median(seconds) if seconds else None, **quartiles(costs), "minutes": times["minutes"],
            "half": {"cost": statistics.median(costs) / 2 if costs else None, "low": half["low"], "high": half["high"],
                     "minutes": times["half"]["minutes"]}}


def quartiles(costs: list[float]) -> dict:
    """A quote as a range (issue 410, §5, GET /api/estimates): `low` and `high`, the first and third quartiles of a whole
    job's cost over the jobs the medians read, inside what they cost (statistics.quantiles, inclusive), and `n`, how
    many; one job is its own range, and none is null."""
    if len(costs) < 2:
        one = costs[0] if costs else None
        return {"low": one, "high": one, "n": len(costs)}
    low, _, high = statistics.quantiles(costs, n=4, method="inclusive")
    return {"low": low, "high": high, "n": len(costs)}


# What a posting and an application cost (issue 94, §5): summed from llm_call when asked, nothing stored. A job belongs to
# the posting in its payload's posting_id, and to an application through its payload's application_id, else its result's;
# a call with no job counts nowhere. A call costs what jobs.spend counts, a timed-out one its timeout_cost.
COST_STEPS = (("triage_posting", "Triage"), ("check_evidence", "Evidence check"), ("tailor_resume", "Tailor"),
              ("review_resume", "Review"), ("revise_resume", "Revise"), ("tailor_answer", "Form questions"),
              ("fill_application", "Form fill"))                       # one step per job kind, in pipeline order
STEP_LABELS = dict(COST_STEPS)
PROMPT_LABELS = {                                                      # every §3 prompt, in plain words
    "triage": "Triage", "posting_read": "Description read", "evidence_check": "Evidence check", "discover_agent": "Discovery's next step",
    "discover_extract": "Postings read from a page", "tailor_resume": "Tailor", "tailor_facts": "Tailor, from facts",
    "tailor_plan": "Tailor's plan", "tailor_answer": "Form answers", "name_reader": "Name reader",
    "tailor_cover": "Cover letter", "entailment_judge": "Truth check", "rewrite_judge": "Rewrite judge",
    "outsider_read": "Outsider read", "recruiter_review": "Recruiter review",
    "posting_requirements": "Posting's requirements", "page_read": "Page reader", "page_read_judge": "Page reader's judge",
    "review_requirements": "Requirements on the page", "review_soft": "Soft requirements on the page",
    "review_traits": "Traits", "review_consistency": "Consistency", "item_outcome": "Bullet results",
    "item_clear": "Bullet clarity", "item_ownership": "Bullet ownership", "item_doubt": "Bullet doubts",
    "review_fixes": "Fixes", "requirement_lines": "Requirement lines", "requirement_lines_check": "Requirement lines' check",
    "requirement_items": "Requirement items", "requirement_core_check": "Core requirements' check",
    "requirement_split": "Requirement split", "jev_requirements": "Requirements on the page, Jev",
    "jev_voice": "Second reader, Jev", "voice_edit": "Voice edit",
    "jev_select": "Bullets for a requirement, Jev",
    "jev_gate": "Jev gate", "jev_research": "Research read, Jev", "jev_degree": "Degree read, Jev",
    "jev_fields": "Form read, Jev", "jev_sections": "Posting's sections, Jev", "jev_rules": "Voice rules, Jev",
    "jev_question": "Form question read, Jev", "jev_answerable": "Can you answer it, Jev",
    "jev_topic": "Topic for an answer, Jev", "jev_interest": "Interest for an answer, Jev",
    "jev_level": "Early career read, Jev", "jev_work": "Role's work, Jev", "jev_evidence": "Evidence for a line, Jev",
    "jev_domain": "Company's field, Jev", "answer_lacks": "What a question asks beyond your material",
    "company_notes": "Company notes", "jev_supported": "Company note checked, Jev", "jev_plan_check": "Mindset plan checked, Jev", "jev_draft": "Draft reader, Jev",
    "letter_mindset": "Letter's mindset", "letter_judgment": "Letter's judgment and plan",
    "letter_mindset_judgment": "Letter's mindset and judgment, one call", "form_read": "Form read, every question planned", "letter_write": "Cover letter from its plan",
    "read_text": "Draft reviewed",
    "write_text": "Draft written whole",
    "mend_text": "Draft mended",
    "select_text": "Letter's work chosen (test)",
    "write_text_split": "Letter written from the choice (test)",
    "write_text_onecall": "Letter written in one call (test)",
    "read_letter": "Letter read (test)",
    "read_facts": "Letter's facts checked (test)",
    "read_style": "Letter's reading note (test)",
    "revise_letter": "Letter revised (test)",
    "jev_text": "Draft checked, Jev", "jev_deadline": "Deadline read, Jev",
    "jev_options": "Form options read, Jev",
    "apply_field": "Form field match", "apply_agent": "Form browser step"}
COST_WINDOWS = (7, 30)                                                 # GET /api/costs' days
APPLICATION_STEPS = ("triage_posting", "check_evidence", "tailor_resume", "review_resume")   # an application's median
_CALL_COST = "COALESCE(l.cost, l.timeout_cost, 0)"
_POSTING_OF = "(CASE WHEN json_valid(j.payload) THEN json_extract(j.payload, '$.posting_id') END)"
_APPLICATION_OF = ("COALESCE(CASE WHEN json_valid(j.payload) THEN json_extract(j.payload, '$.application_id') END, "
                   "CASE WHEN json_valid(j.result) THEN json_extract(j.result, '$.application_id') END)")
_STEP_KINDS = ", ".join(f"'{kind}'" for kind, _ in COST_STEPS)


# A paid job's quote (issue 410, §5): the range he was shown when he asked for it, {low, high}, kept in its payload as
# `quoted` by the route that enqueued it (api.keep_quote); a job with none, or a payload that isn't JSON, reads null.
_QUOTED = "(CASE WHEN json_valid(j.payload) THEN json_extract(j.payload, '$.quoted') END)"


def quoted_step(rows) -> dict:
    """`quoted` beside a cost reply's step that had one (issue 410, §5): over the step's jobs that kept a quote, how many,
    their quotes' `low` and `high` summed, and `cost`, what those same jobs cost, so the quote reads against the bill;
    nothing when none of its jobs kept one. `rows` carry job_id, cost and quoted (the JSON text of _QUOTED), several rows
    to a job."""
    each: dict[int, dict] = {}
    for r in rows:
        quote = json.loads(r["quoted"]) if isinstance(r["quoted"], str) else None
        if not isinstance(quote, dict):
            continue
        got = each.setdefault(r["job_id"], {"low": quote.get("low") or 0, "high": quote.get("high") or 0, "cost": 0.0})
        got["cost"] += r["cost"] or 0
    if not each:
        return {}
    return {"quoted": {"jobs": len(each), **{k: round(sum(e[k] for e in each.values()), 6) for k in ("low", "high", "cost")}}}


def prompt_label(prompt: str) -> str:
    """A prompt in plain words: PROMPT_LABELS', else its name with underscores read as spaces (issue 94, §5)."""
    return PROMPT_LABELS.get(prompt) or prompt.replace("_", " ")


# Said by a read of the calls of a few jobs, so it may take llm_call_job, which holds the rows it is true of, every call a
# job made; a read of every call never says it, and keeps its one pass of the table (issue 1827).
_BY_JOB = "l.job_id > 0"


def _cost_breakdown(conn: sqlite3.Connection, owner: str, owner_id: int) -> dict:
    """{total, calls, steps}: the calls of every job `owner` names owner_id, every run of each, by step, then by prompt."""
    rows = conn.execute(
        f"""SELECT j.kind, j.id AS job_id, l.prompt, COUNT(*) AS calls, SUM({_CALL_COST}) AS cost, MIN(l.id) AS first,
                   {_QUOTED} AS quoted, SUM(l.thinking_tokens) AS thinking,
                   SUM(CASE WHEN l.thinking_tokens IS NOT NULL THEN l.tokens_out END) AS thought_out
            FROM llm_call l JOIN job j ON j.id = l.job_id
            WHERE {owner} = ? AND j.kind IN ({_STEP_KINDS}) AND {_BY_JOB}
            GROUP BY j.kind, j.id, l.prompt""", (owner_id,)).fetchall()
    steps = []
    for kind, label in COST_STEPS:
        mine = [r for r in rows if r["kind"] == kind]
        if not mine:
            continue                                                   # a step with no call is left out
        prompts: dict[str, dict] = {}
        for r in sorted(mine, key=lambda r: r["first"]):
            p = prompts.setdefault(r["prompt"], {"prompt": r["prompt"], "label": prompt_label(r["prompt"]),
                                                 "calls": 0, "cost": 0.0, "thinking_share": None, "_t": 0, "_out": 0})
            p["calls"] += r["calls"]
            p["cost"] += r["cost"]
            p["_t"] += r["thinking"] or 0
            p["_out"] += r["thought_out"] or 0
        for p in prompts.values():
            p["cost"] = round(p["cost"], 6)
            thinking, out = p.pop("_t"), p.pop("_out")
            p["thinking_share"] = round(thinking / out, 6) if out else None   # over the calls with a count (#132)
        steps.append(dict(step=kind, label=label, jobs=len({r["job_id"] for r in mine}),   # keywords: only llm.py quotes
                          calls=sum(r["calls"] for r in mine), cost=round(sum(r["cost"] for r in mine), 6),   # the folder's
                          prompts=list(prompts.values()), **quoted_step(mine)))                               # name (§3)
    return {"total": round(sum(r["cost"] for r in rows), 6), "calls": sum(r["calls"] for r in rows), "steps": steps}


def posting_cost(conn: sqlite3.Connection, posting_id: int) -> dict:
    """GET /api/postings/:id/cost (issue 94, §5): what every job of the posting cost. MissingRow for no posting."""
    get(conn, "posting", posting_id)                  # its jobs through job_posting, then as every cost read names them
    return _cost_breakdown(conn, f"json_extract(j.payload, '$.posting_id') = {int(posting_id)} AND {_POSTING_OF}", posting_id)


def application_cost(conn: sqlite3.Connection, application_id: int) -> dict:
    """GET /api/applications/:id/cost (issue 94, §5): what the jobs that name the application cost, in their payload
    or, for a tailor, Revise or review that landed or reviewed its page, their result. MissingRow for no application."""
    get(conn, "application", application_id)
    return _cost_breakdown(conn, _APPLICATION_OF, application_id)


def costs(conn: sqlite3.Connection, days: int) -> dict:
    """GET /api/costs (issue 94, §5): over the calls made in the last `days` days, each step's postings, total and median
    per posting; and `application`, over the postings with a tailor call in the window, the median per posting of their
    APPLICATION_STEPS calls together, whenever those were made, with how many. ValueError for a window outside
    COST_WINDOWS."""
    if days not in COST_WINDOWS:
        raise ValueError(f"days must be one of {', '.join(map(str, COST_WINDOWS))}")
    since = _ago(conn, days * 24)                  # read once: SQLite reads 'now' anew for each statement (issue 2331)
    rows = conn.execute(                           # and its calls in one query, a row a job, so a step's cost and its
        f"""SELECT j.kind, j.id AS job_id, {_POSTING_OF} AS posting_id, {_QUOTED} AS quoted, SUM({_CALL_COST}) AS cost
            FROM llm_call l INDEXED BY llm_call_spent JOIN job j ON j.id = l.job_id   -- quoted (issue 410) agree (issue 2425)
            WHERE l.created_at >= ? AND j.kind IN ({_STEP_KINDS})
              AND {_POSTING_OF} IS NOT NULL
            GROUP BY j.kind, j.id""", (since,)).fetchall()
    steps = []
    for kind, label in COST_STEPS:
        mine = [r for r in rows if r["kind"] == kind]
        if mine:
            spent: dict = {}                                           # a posting's cost: its jobs' together
            for r in mine:
                spent[r["posting_id"]] = spent.get(r["posting_id"], 0) + r["cost"]
            steps.append({"step": kind, "label": label, "postings": len(spent), "cost": round(sum(spent.values()), 6),
                          "median": round(statistics.median(spent.values()), 6), **quoted_step(mine)})
    tailored = sorted({r["posting_id"] for r in rows if r["kind"] == "tailor_resume"})   # a review runs only when asked (issue 2066)
    each = {r["posting_id"]: r["cost"] for r in conn.execute(      # a tailored posting's whole cost, whenever it was spent
        f"""SELECT {_POSTING_OF} AS posting_id, SUM({_CALL_COST}) AS cost   -- its jobs, then their calls (issue 1828)
            FROM job j INDEXED BY job_posting CROSS JOIN llm_call l INDEXED BY llm_call_job ON l.job_id = j.id AND {_BY_JOB}
            WHERE j.kind IN ({', '.join('?' * len(APPLICATION_STEPS))})
              AND json_extract(j.payload, '$.posting_id') IN ({', '.join('?' * len(tailored))})
            GROUP BY posting_id""", (*APPLICATION_STEPS, *tailored))} if tailored else {}
    return {"days": days, "steps": steps,
            "application": {"postings": len(each), "median": round(statistics.median(each.values()), 6) if each else None}}


DAILY_WINDOWS = (14, 30)                                               # GET /api/stats/daily's days (issue 455)
NO_JOB_LABEL = "Outside a job"                                         # a day's step for the calls no job made (issue 455)


def _day_step(kind: str | None) -> tuple[int, str]:
    """A step's place in a day's list: COST_STEPS' order, then any other kind by name, then the calls of no job."""
    order = [k for k, _ in COST_STEPS]
    return (order.index(kind), "") if kind in order else (len(order), kind) if kind else (len(order) + 1, "")


def daily(conn: sqlite3.Connection, days: int, ceiling: float) -> dict:
    """GET /api/stats/daily (issue 455, §5): each UTC day of the last `days`, today the last, oldest first, the budget's
    day (llm.budget_day). Each day: `spent`, the dollars of its llm_call rows, a timed-out call at its timeout_cost, and
    `night`, the part of them charged to a night (night_of set), which the daily ceiling doesn't count; `steps`, those
    dollars by the kind of the job that made the call, a call of no job as `step` null; `read`, the postings the model
    triaged that day (triage_model set, by triage_at's day); `tailored`, the tailor_resume jobs that finished that day
    having landed a page (an application_id, no `skipped`); `sent`, the applications whose submitted_at is that day;
    `over`, false for today alone. A day with nothing is zeros. `ceiling` is policy.daily_cost_ceiling now. One grouped
    query over each of llm_call, posting and application, each from an index of the window's rows alone (issue 1828); the
    posting query counts only the postings a triage call named since the day before the first day. ValueError for a
    window outside DAILY_WINDOWS."""
    if days not in DAILY_WINDOWS:
        raise ValueError(f"days must be one of {', '.join(map(str, DAILY_WINDOWS))}")
    today, first, before = conn.execute(
        "SELECT date('now'), date('now', ?), date('now', ?)", (f"-{days - 1} days", f"-{days} days")).fetchone()
    names = [(dt.date.fromisoformat(first) + dt.timedelta(days=i)).isoformat() for i in range(days)]
    out = {d: {"day": d, "over": d != today, "spent": 0.0, "night": 0.0, "steps": [], "read": 0, "tailored": 0, "sent": 0}
           for d in names}
    for r in conn.execute(
            f"""SELECT substr(l.created_at, 1, 10) AS day, j.kind, SUM({_CALL_COST}) AS cost,
                       SUM(CASE WHEN l.night_of IS NOT NULL THEN {_CALL_COST} ELSE 0 END) AS night
                FROM llm_call l INDEXED BY llm_call_spent LEFT JOIN job j ON j.id = l.job_id
                WHERE l.created_at >= ? GROUP BY day, j.kind""", (first,)):
        if (d := out.get(r["day"])) is None:
            continue                                                   # a row stamped after today's end
        d["spent"] += r["cost"]
        d["night"] += r["night"]
        d["steps"].append({"step": r["kind"], "label": STEP_LABELS.get(r["kind"]) or
                           (r["kind"].replace("_", " ").capitalize() if r["kind"] else NO_JOB_LABEL),
                           "cost": round(r["cost"], 6)})
    for d in out.values():
        d["spent"], d["night"] = round(d["spent"], 6), round(d["night"], 6)
        d["steps"].sort(key=lambda s: _day_step(s["step"]))
    for r in conn.execute(
            f"""SELECT substr(p.triage_at, 1, 10) AS day, COUNT(*) AS n FROM posting p INDEXED BY posting_read
                WHERE p.id IN (SELECT {_POSTING_OF} FROM llm_call l INDEXED BY llm_call_spent JOIN job j ON j.id = l.job_id
                               WHERE l.prompt = 'triage' AND l.created_at >= ?)
                  AND p.triage_model IS NOT NULL AND p.triage_at >= ? GROUP BY day""", (before, first)):
        if r["day"] in out:
            out[r["day"]]["read"] = r["n"]
    for r in conn.execute(
            """SELECT 'tailored' AS what, substr(j.finished_at, 1, 10) AS day, COUNT(*) AS n
                 FROM job j INDEXED BY job_tailored
                WHERE (CASE WHEN json_valid(j.result) AND j.result ->> '$.skipped' IS NULL
                            THEN j.result ->> '$.application_id' END) IN (SELECT id FROM application INDEXED BY application_pages)
                  AND j.kind = 'tailor_resume' AND j.state = 'done' AND j.finished_at >= ? GROUP BY day
               UNION ALL
               SELECT 'sent', substr(a.submitted_at, 1, 10) AS day, COUNT(*) FROM application a
                WHERE a.submitted_at >= ? GROUP BY day""", (first, first)):
        if r["day"] in out:
            out[r["day"]][r["what"]] = r["n"]
    return {"days": days, "today": today, "ceiling": ceiling, "daily": list(out.values())}


NOTIFICATION_DAYS = 30                                                 # how long a notification is kept (issue 456)


def notification_since(conn: sqlite3.Connection) -> str:
    """The oldest time a notification may carry: NOTIFICATION_DAYS ago (issue 456, §5; decision 24)."""
    return _ago(conn, NOTIFICATION_DAYS * 24)


# What a notification reads of a job's payload and result (issue 456): these values only, never the JSON whole: a
# review's result holds its whole reading, and a month of them is megabytes to parse.
NOTIFICATION_PAYLOAD = ("posting_id", "application_id", "stops", "quoted", "name", "submit", "yc_boards")
RESULT_KEYS = ("posting_id", "application_id", "reason", "field", "detail.fields", "submitted")
# The jobs whose result a notification reads: a parked job's reason and a form fill's send (issue 1084).
_RESULT_READ = "j.state = 'needs_input' OR j.kind = 'fill_application'"
# A result's size in bytes, read without decoding it (octet_length, SQLite 3.43); length() counts its characters.
_SIZE = "octet_length" if sqlite3.sqlite_version_info >= (3, 43) else "length"
# (database, reader) -> {job id: ((state, finished_at, size), RESULT_KEYS' values)}: a result parsed once while it is
# unchanged, each reader's only for the jobs its last read listed, so a job past the window leaves it (issue 634). The
# API's process keeps it; nothing is stored (issue 456).
_PICKED: dict[tuple[str, str], dict[int, tuple[tuple, dict]]] = {}


def _paths(column: str, keys) -> str:
    """One json_extract of several keys of a job's JSON column, a JSON array of their values, NULL where the column
    isn't JSON."""
    paths = ", ".join(f"'$.{k}'" for k in keys)
    return f"(CASE WHEN json_valid(j.{column}) THEN json_extract(j.{column}, {paths}) END)"


def _database(conn: sqlite3.Connection) -> str:
    return next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")


def results_picked(conn: sqlite3.Connection, rows, reader: str) -> dict[int, dict]:
    """job id -> RESULT_KEYS' values in its result, for `rows` ({id, state, finished_at, size}, size its result's
    bytes): parsed in one statement for the jobs not read before or changed since (another state, end or size), from
    _PICKED for the rest (issue 456). `reader` names the caller, whose entries are then only this read's (issue 634)."""
    where, out, missing = _database(conn), {}, []
    before = _PICKED.get((where, reader), {})
    kept = _PICKED[(where, reader)] = {}
    for r in rows:
        hit = before.get(r["id"])
        if hit is not None and hit[0] == (r["state"], r["finished_at"], r["size"]):
            kept[r["id"]], out[r["id"]] = hit, hit[1]
        else:
            missing.append(r)
    if missing:
        among, given = _ids_sql([r["id"] for r in missing])
        texts = dict(conn.execute(f"SELECT j.id, {_paths('result', RESULT_KEYS)} FROM job j WHERE j.id IN {among}",
                                  (given,)).fetchall())
        for r in missing:
            text = texts.get(r["id"])
            values = dict(zip(RESULT_KEYS, json.loads(text) if text else [None] * len(RESULT_KEYS)))
            kept[r["id"]] = ((r["state"], r["finished_at"], r["size"]), values)
            out[r["id"]] = values
    return out


def notification_jobs(conn: sqlite3.Connection, since: str) -> list[dict]:
    """The job rows notifications are made from (issue 456, §5), since `since`: each parked job, by when its run started,
    and each form fill done (issue 1084: nothing else a job does needs him). Each row's own columns with `payload`,
    NOTIFICATION_PAYLOAD's keys, and `result`, RESULT_KEYS' (results_picked); its posting's `posting_id`, `title`
    and `company` (the posting its payload names, else the one its result names, as a link fetch's); and its
    application's `application_id` (its payload's, else its result's) and `submitted_at`. The rows are found through
    `job_claim` and `job_filled`, one for each kind of row, so no other finished job is read (issue 1823)."""
    rows = [dict(r) for r in conn.execute(
        f"""SELECT j.id, j.kind, j.state, j.priority, j.parent_job_id, j.created_at, j.started_at, j.finished_at,
                   j.overnight, j.attempts, {_paths("payload", NOTIFICATION_PAYLOAD)} AS payload,
                   CASE WHEN {_RESULT_READ} THEN {_SIZE}(j.result) END AS size
            FROM job j
            WHERE j.id IN (SELECT id FROM job INDEXED BY job_claim
                           WHERE state = 'needs_input' AND COALESCE(started_at, created_at) >= :since
                           UNION ALL
                           SELECT id FROM job INDEXED BY job_filled
                           WHERE state = 'done' AND kind = 'fill_application' AND finished_at >= :since)""",
        {"since": since})]
    picked = results_picked(conn, [r for r in rows if r["size"] is not None], "notifications")
    none = dict.fromkeys(RESULT_KEYS)
    for j in rows:
        j["payload"] = dict(zip(NOTIFICATION_PAYLOAD, json.loads(j["payload"]) if j["payload"] else
                                                         [None] * len(NOTIFICATION_PAYLOAD)))
        j["result"] = picked.get(j["id"], none)
        posting = j["payload"]["posting_id"] if type(j["payload"]["posting_id"]) is int else j["result"]["posting_id"]
        application = j["payload"]["application_id"]
        j["posting_id"] = posting if type(posting) is int else None
        j["application_id"] = application if type(application) is int else (
            a if type(a := j["result"]["application_id"]) is int else None)
    postings = {p for j in rows if (p := j["posting_id"]) is not None}
    among, given = _ids_sql(postings)
    found = {r[0]: r for r in conn.execute(
        f"""SELECT p.id, p.title, c.name FROM posting p INDEXED BY posting_search LEFT JOIN company c ON c.id = p.company_id
            WHERE p.id IN {among}""", (given,))} if postings else {}   # names alone, so no posting's row is read (issue 1911)
    applications = {a for j in rows if (a := j["application_id"]) is not None}
    among, given = _ids_sql(applications)
    sent = dict(conn.execute(f"SELECT id, submitted_at FROM application WHERE id IN {among}",
                             (given,)).fetchall()) if applications else {}
    for j in rows:
        p = found.get(j["posting_id"])
        j["posting_id"], j["title"], j["company"] = p if p is not None else (None, None, None)
        j["submitted_at"] = sent.get(j["application_id"])
        if j["application_id"] not in sent:
            j["application_id"] = None
    return rows


def polled_at(conn: sqlite3.Connection) -> str | None:
    """When the latest top poll finished, the poll whose result the board and seed alarms read (alarms)."""
    return conn.execute("SELECT max(finished_at) FROM job INDEXED BY job_poll"
                        f" WHERE kind = 'poll_all' AND state = 'done' AND {TOP_POLL}").fetchone()[0]


def notifications_read(conn: sqlite3.Connection) -> set[str]:
    """The ids of every notification he has read (issue 456, §1)."""
    return {r[0] for r in conn.execute("SELECT notification FROM notification_read WHERE user_id = 1")}


def mark_read(conn: sqlite3.Connection, ids, current) -> None:
    """Mark `ids` read, one row each, a second mark changing nothing; and forget the reads of notifications no longer
    listed (`current`, every id listed now) once they are NOTIFICATION_DAYS old, so the table never outgrows the list
    (issue 456, §1, §5)."""
    with transaction(conn):
        conn.executemany("INSERT OR IGNORE INTO notification_read (notification) VALUES (?)", [(i,) for i in ids])
        among, given = _ids_sql(current)
        conn.execute(f"DELETE FROM notification_read WHERE read_at < ? AND notification NOT IN {among}",
                     (notification_since(conn), given))


GATE_1_GROUPS = {"citizenship": ("citizenship",), "outside_us": ("outside_us",), "short_term": ("short_term",),
                 "title": ("off_target", "not_engineering"), "off_field": ("off_field",)}   # citizenship Jev's (issue 598)


GATE_1_PAGE = 50                                     # the decisions the gate 1 panel shows per rule at a time (issue 171, §5)
_GATE_1_ROW = ("SELECT p.id, c.name AS company, p.title, p.location, p.url, p.last_seen, p.triage_rationale,"
               " p.triage_verdict, p.state,"
               f" p.triage_at, ({_GATE_1_SQL.replace('x.', 'p.')}) AS gate_1_reason"
               " FROM posting p LEFT JOIN company c ON c.id = p.company_id"
               f" WHERE p.triage_verdict IS NOT NULL AND p.triage_model IS NULL AND p.state != 'expired' AND {LIVE}")


# Each gate-1-decided posting's group key, its reason worked out once (issue 309): the panel's one pass reads only these
_GATE_1_LEAN = ("SELECT p.id, p.triage_verdict, p.triage_at, "
                f"({_GATE_1_SQL.replace('x.', 'p.')}) AS gate_1_reason FROM posting p"
                f" WHERE p.triage_verdict IS NOT NULL AND p.triage_model IS NULL AND p.state != 'expired' AND {LIVE}")


def _gate_1_member(group: str, verdict: str | None, reason: str | None) -> bool:
    if group == "blocks":
        return verdict == "blocked"
    return verdict == "skip" and reason in GATE_1_GROUPS[group]


def _gate_1_groups(conn: sqlite3.Connection, cursors: dict) -> dict:
    """Groups of the panel (issue 171, §5), each {rows, total, next}: its latest GATE_1_PAGE after its cursor (None for
    the first page), `next` the cursor for the page after them or None. blocks go newest id first, a skip group newest
    triage_at first, ties newest id; a cursor is "<triage_at>|<id>" of the last row shown, so a decision written
    meanwhile never shifts a page. One pass works out every gate-1-decided posting's reason (issue 309); the totals and
    the pages come from it, and the shown rows are read by id."""
    lean = conn.execute(_GATE_1_LEAN).fetchall()
    picked = {}
    for group, after in cursors.items():
        members = [r for r in lean if _gate_1_member(group, r["triage_verdict"], r["gate_1_reason"])]
        if group == "blocks":
            key = lambda r: (r["id"],)
        else:
            key = lambda r: (r["triage_at"] or "", r["id"])
        members.sort(key=key, reverse=True)
        shown = members
        if after is not None:
            at, last = after.rsplit("|", 1)
            bound = (int(last),) if group == "blocks" else (at, int(last))
            shown = [r for r in members if key(r) < bound]
        picked[group] = (len(members), [r["id"] for r in shown[:GATE_1_PAGE + 1]])
    ids = [i for _, page in picked.values() for i in page]
    full = {r["id"]: dict(r) for r in conn.execute(
        f"SELECT * FROM ({_GATE_1_ROW}) WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))} if ids else {}
    out = {}
    for group, (total, page) in picked.items():
        more = len(page) > GATE_1_PAGE
        rows = with_copies(conn, [full[i] for i in page[:GATE_1_PAGE]])   # each row's group's locations and links (issue 194)
        out[group] = {"rows": rows, "total": total,
                      "next": f"{rows[-1]['triage_at'] or ''}|{rows[-1]['id']}" if more else None}
    return out


def gate_1(conn: sqlite3.Connection) -> dict:
    """The Decided by gate 1 panel (§5, §6): the hard-stop blocks, then gate 1's skips by rule, never an expired or
    archived posting, in a lean shape; each group its latest GATE_1_PAGE (issue 171), `totals` each group's count and
    `next` each group's cursor for its next page (gate_1_page), None when there is none."""
    groups = _gate_1_groups(conn, {g: None for g in ("blocks", *GATE_1_GROUPS)})
    return {**{g: v["rows"] for g, v in groups.items()}, "totals": {g: v["total"] for g, v in groups.items()},
            "next": {g: v["next"] for g, v in groups.items()}}


def gate_1_page(conn: sqlite3.Connection, group: str, after: str) -> dict:
    """The next GATE_1_PAGE of one group after its cursor (issue 171, §5): {rows, total, next}."""
    return _gate_1_groups(conn, {group: after})[group]


def posting(conn: sqlite3.Connection, posting_id: int) -> dict:
    """One posting with its company and JD text (§5). LookupError when there is none."""
    among = _among([posting_id])                     # its helpers built of its own jobs and applications (issue 1827)
    sql = _with_pending(_posting_sql("p.*", one=True, among=among), among)
    found = conn.execute(sql + " WHERE p.id = ?", (posting_id,)).fetchone()
    if found is None:
        raise MissingRow(f"posting has no row {posting_id}")
    return _shown(found)


def gate_1_decided(row: dict) -> bool:
    """A verdict with no model behind it: a hard-stop block or a gate-1 skip (§5)."""
    return row["triage_verdict"] is not None and row["triage_model"] is None


SENIOR_TITLE = re.compile(r"(?<!\w)(?:senior|sr|lead)(?!\w)", re.I)   # §2.5: the queue's senior group (Robin, Nov 8)


def senior_title(title: str | None) -> bool:
    """Does a title name Senior, Sr or Lead as a whole word ("Sr." too; "Senior Member of Technical Staff" counts)?"""
    return bool(SENIOR_TITLE.search(title or ""))


def queue(conn: sqlite3.Connection, pol: dict, *, detail: bool = True, own: bool = True) -> list[dict]:
    """The §2.5 queue: apply postings the queue can show and every posting you
    selected, by wave (none last), then titles without Senior, Sr or Lead before titles
    with one (senior_title, Robin, Nov 8), then the verdict, apply first, then the fit, no fit
    last (Robin, Nov 12), ties newest first, at
    most max_applications_per_company places per company, which open applications
    take first, and the variant rule over every place. A selected posting a rule
    refuses a place still shows, takes none and names the rule (place_refused). A posting of a company on
    policy.by_hand_companies carries `by_hand_priority`, its company's place on that list from 1; no other row has the
    key, so every other reply is as it was (issue 362). detail=False builds the same places
    with none of each row's application and job lookups, for a count (stats, issue 309). After them come his own
    postings the places left out (OWN_QUEUED, issue 1678); own=False leaves those out, for a command that pays for or
    archives what the queue holds."""
    return queue_and(conn, pol, (), detail=detail, own=own)[0]


def queue_and(conn: sqlite3.Connection, pol: dict, also, *, detail: bool = True, lean: bool = False,
              own: bool = True) -> tuple[list[dict], dict[int, dict]]:
    """The queue (queue()), and beside it the postings `also`, none of which the queue holds (GET /api/tonight's close
    calls and his own adds, issue 409): read in the queue's one statement, each shaped as a queue row with no place
    refused and by_hand_priority for a listed company's, and given the queue's lookups in the same pass; by id. `lean`,
    every row a lean row (_listed), as GET /api/tonight's lanes carry them."""
    kept, extra = queue_places(conn, pol, also, own=own)
    kept, extra = queue_rows(conn, kept, lean), queue_rows(conn, extra, lean)
    if not detail:                                   # the tiles count the places; the rows' lookups are the queue's own
        return kept, {r["id"]: r for r in extra}
    shown = queue_details(conn, kept + extra)        # one pass of lookups for both
    return shown[:len(kept)], {r["id"]: r for r in shown[len(kept):]}


# His own postings the queue holds whatever their verdict or fit (issue 1678, §2.5; Robin, Dec 24: "A job I add or tailor
# by hand is never hidden."): one he added or brought back, live and not expired, never applied to, and not one he
# dropped, whose Skip wrote `skipped_from` (one from before it left an apply or consider, hand_skip).
_OWN = f"{LIVE} AND (p.source = '{roles.MANUAL}' OR p.kept_at IS NOT NULL)"   # posting_own's rows (§1)
OWN_QUEUED = f"""{_OWN}
                 AND (p.state IN ('discovered', 'triaged') OR (p.state = 'rejected'
                      AND p.triage_verdict IN ('skip', 'blocked') AND p.skipped_from IS NULL))
                 AND NOT EXISTS (SELECT 1 FROM application a WHERE a.posting_id = p.id AND a.submitted_at IS NOT NULL)"""


def own_queued(conn: sqlite3.Connection) -> list[int]:
    """The ids of OWN_QUEUED's postings, kept while the database is unchanged (read_kept): posting_own holds his alone."""
    return [r[0] for r in read_kept(conn, f"SELECT p.id FROM posting p INDEXED BY posting_own WHERE {OWN_QUEUED} ORDER BY p.id")]


def in_queue_by_hand(conn: sqlite3.Connection, posting_id: int) -> bool:
    """Is this posting one the queue holds because it is his own (OWN_QUEUED)?"""
    return conn.execute(f"SELECT 1 FROM posting p WHERE p.id = ? AND {OWN_QUEUED}", (posting_id,)).fetchone() is not None


# What the queue places by its own rules (§2.5): an apply it can show (SHOWN, cast as posting_places holds it: SQLite 3.45
# never takes a bare json_extract from an index, issue 1827), and every posting he selected.
_FIT_PLACE = "json_extract(p.triage_fields, '$.location_fit')"
_PLACEABLE = f"""({LIVE} AND p.state IN ({', '.join(f"'{s}'" for s in QUEUE_STATES)})
                  AND ((p.triage_verdict = 'apply' AND {SHOWN.replace(_FIT_PLACE, f'CAST({_FIT_PLACE} AS TEXT)')})
                       OR p.state IN ('queued', 'tailored')))"""

# What placing the queue reads of each posting (issue 1389): the columns its order, its places, its filters and its sorts
# need, a triaged posting's check given up, and its rows' JSON only where _waits_for_check reads it; never the helpers a
# shown row joins, which queue_rows reads for the rows a reply holds alone. The placeable ones come from posting_places,
# which holds them alone, and the postings `among` beside them from posting_lane, so no posting's text is paged through
# (issues 1827 and 1825).
def _place_columns(where: str) -> str:
    return f"""SELECT p.id, p.company_id, p.variant, p.state, p.title, p.location, p.first_seen, p.triage_verdict,
                      p.triage_score, p.triage_model, p.evidence_at,
                      CASE WHEN {_GIVEN_UP_WHEN} THEN p.triage_fields END AS triage_fields,
                      CASE WHEN {_GIVEN_UP_WHEN} THEN p.triage_scoring END AS triage_scoring,
                      ({fit_sql('p')}) AS fit, {_PLACEABLE} AS placeable,
                      CASE WHEN p.state = 'triaged' THEN {_GIVEN_UP} END AS check_given_up
               FROM posting p {where}"""


def _queue_places_sql(among: str | None = None) -> str:
    """The queue's placeable postings and, with `among` (_ids_sql), the ones beside them: those posting_lane holds from
    it, and any it doesn't, an archived one, from its own row (issue 1825)."""
    beside = "p.id IN (SELECT id FROM beside)"
    held = f"SELECT p.id FROM posting p INDEXED BY posting_lane WHERE {beside} AND {_LANE}"
    arms = [_place_columns(f"INDEXED BY posting_places WHERE {_PLACEABLE}")]
    if among:
        arms += [_place_columns(f"INDEXED BY posting_lane WHERE {beside} AND {_LANE} AND {_PLACEABLE} IS NOT TRUE"),
                 _place_columns(f"WHERE p.id IN (SELECT id FROM beside EXCEPT {held})")]
    return f"""{f"WITH beside (id) AS {among} " if among else ""}SELECT p.*, c.name AS company, c.wave AS wave
               FROM ({" UNION ALL ".join(arms)}) p
               LEFT JOIN company c ON c.id = p.company_id
               ORDER BY c.wave IS NULL, c.wave, {verdict_rank('p.triage_verdict')}, p.fit IS NULL, p.fit DESC,
                        p.first_seen DESC, p.id DESC"""


# A placed row's keys, as a shown row holds them, which queue_page's filters and sorts read, and its fit as fit_sql
# reads it, _queue_fit's value (issue 1389).
PLACE_KEYS = ("id", "company", "title", "variant", "triage_verdict", "location", "first_seen", "triage_score", "state",
              "fit")


def queue_places(conn: sqlite3.Connection, pol: dict, also=(), *, own: bool = True) -> tuple[list[dict], list[dict]]:
    """The queue's places (queue_and, §2.5) and the postings `also` beside it, each a placed row: PLACE_KEYS,
    by_hand_priority for a listed company's and place_refused. No row is shaped and no helper
    joined, so the tiles' count and a page's filters, sorts and page read no more than the places (issue 1389). With
    `own`, his own postings the places left out follow them, newest added first, none taking a place, each `own` true and
    naming the rule that refused it one, if any (OWN_QUEUED, issue 1678)."""
    also = set(also)
    limit, differ = pol["max_applications_per_company"], pol["second_must_differ_by_variant"]
    cutoff = _ago(conn, 24 * pol["reapply_cooldown_days"])
    places: dict[int | None, list] = {}
    placed = set()                                   # postings holding a place through an open application
    for r in conn.execute(                           # open: sent under the cooldown ago, not turned down; one per posting
            """SELECT DISTINCT p.id, p.company_id, p.variant FROM application a INDEXED BY application_sent
               JOIN posting p INDEXED BY posting_brief ON p.id = a.posting_id WHERE a.submitted_at > ? AND a.outcome != 'turned_down' ORDER BY p.id""", (cutoff,)):
        places.setdefault(r["company_id"], []).append(r["variant"])
        placed.add(r["id"])
    kept, extra = [], []
    his = set(own_queued(conn)) if own else set()
    tail = []                                        # his own the places left out: (first_seen, id, row)
    beyond = also | his
    among, given = _ids_sql(sorted(beyond))
    rows = list(conn.execute(_queue_places_sql(among if beyond else None), (given,) if beyond else ()))
    # Within a wave, titles without Senior, Sr or Lead first (Robin, Nov 8); a stable sort keeps the verdict, fit and date order
    rows.sort(key=lambda r: (r["wave"] is None, r["wave"] if r["wave"] is not None else 0, senior_title(r["title"])))
    from jobagent import llm                          # llm imports this module: on use
    listed = llm.by_hand_places(pol)                 # his list's places by name, worked out once (issue 1389)
    places_by = {}                                   # a company's place on his list, worked out once a company
    for r in rows:
        beside = r["id"] in also                     # never placed in the queue
        if r["id"] in placed and not beside:         # its place is already held: no posting takes two (§2.5)
            continue
        item = {key: r[key] for key in PLACE_KEYS}
        if r["company"] not in places_by:
            places_by[r["company"]] = llm.by_hand_place(r["company"], pol, listed)
        if (place := places_by[r["company"]]) is not None:   # his priority order: the row's color (issue 362)
            item["by_hand_priority"] = place
        if beside:                                   # beside the queue, never placed in it
            extra.append({**item, "place_refused": None})
            continue
        if not r["placeable"] or (r["state"] == "triaged" and _waits_for_check(r)):   # waits for its check (§2.5)
            if r["id"] in his:
                tail.append({**item, "own": True, "place_refused": None})
            continue
        held = places.setdefault(r["company_id"], [])
        refused = ("max_applications_per_company" if len(held) >= limit
                   else "second_must_differ_by_variant" if differ and r["variant"] is not None and r["variant"] in held else None)
        if refused and r["state"] not in SELECTED_STATES:
            if r["id"] in his:
                tail.append({**item, "own": True, "place_refused": refused})
            continue
        if not refused:
            held.append(r["variant"])
        item["place_refused"] = refused
        kept.append(item)
    tail.sort(key=lambda p: (p["first_seen"], p["id"]), reverse=True)   # newest added first (issue 1678)
    return kept + tail, extra


def _waits_for_check(r: sqlite3.Row) -> bool:
    """Is a placed row's evidence_read pending? Its JSON decoded only where the answer turns on it: a model's apply or
    consider with no check landed (issue 1389)."""
    if r["triage_model"] is None or r["triage_verdict"] not in CHECKED_VERDICTS or r["evidence_at"] is not None:
        return False
    load = lambda column: json.loads(r[column]) if r[column] is not None else None
    return evidence_read({"triage_model": r["triage_model"], "triage_verdict": r["triage_verdict"],
                          "evidence_at": r["evidence_at"], "state": r["state"], "check_given_up": r["check_given_up"],
                          "triage_fields": load("triage_fields"), "triage_scoring": load("triage_scoring")}) == "pending"


def queue_rows(conn: sqlite3.Connection, placed: list[dict], lean: bool = False) -> list[dict]:
    """Placed rows (queue_places) shaped as the queue shows them, in their order: the posting as _listed gives it,
    `lean` as there, then by_hand_priority where it has one and place_refused, the keys in the order they have always
    had; the posting and its helpers read for these rows alone (shown_listed, issue 1389; shown_lean)."""
    found = (shown_lean if lean else shown_listed)(conn, [p["id"] for p in placed])
    out = []
    for p in placed:
        item = _listed(found[p["id"]], lean)
        if "by_hand_priority" in p:
            item["by_hand_priority"] = p["by_hand_priority"]
        item["place_refused"] = p["place_refused"]
        out.append(item)
    return out


DETAIL_KINDS = ("review_resume", "revise_resume", "tailor_resume")   # the newest job of each a queue row reads (§5)
# What the scorecard's lines on a queue row read of a review's `computed` (borderline, must_have_lines, unscored), as
# application_latest holds it, so a row never opens the review's whole reply (issue 1824)
_REVIEW_PARTS = ("engine", "borderline", "pessimistic", "optimistic", "reading", "core_mode", "verdict", "park_rule",
                 "uncovered_core", "unscored")
_REVIEW_SHOWN = ("CAST(json_object(" + ", ".join(f"'{k}', review -> '$.computed.{k}'" for k in _REVIEW_PARTS)
                 + ", 'deductions', review -> '$.computed.readings.score.deductions') AS TEXT)")


def _computed(shown: str) -> dict:
    """A review's `computed` as the scorecard's lines read it, from _REVIEW_SHOWN: a part it doesn't hold is None."""
    parts = json.loads(shown)
    return {**parts, "readings": {"score": {"deductions": parts.pop("deductions")}}}


def _ids_sql(ids) -> tuple[str, str]:
    """`ids` as one parameter, read with json_each, so a set of any size is one statement (issue 309)."""
    return "(SELECT value FROM json_each(?))", json.dumps(list(ids))


def _projected_pages(conn: sqlite3.Connection, latest: dict) -> dict[tuple, object]:
    """(posting id, page) -> its structural Revise's projection (projected_page), for the unreviewed pages of `latest`,
    each posting's newest application: read from those postings' own Revises (job_revises, issue 1827)."""
    unreviewed = [pid for pid, a in latest.items() if a["review_score"] is None and a["resume_path"]]
    projected: dict[tuple, object] = {}
    if unreviewed:
        found, wanted = _ids_sql(unreviewed)
        for r in conn.execute(
                f"""SELECT json_extract(payload, '$.posting_id') AS pid, json_extract(result, '$.resume_path') AS page,
                           json_extract(result, '$.projected') AS projected FROM job INDEXED BY job_revises
                    WHERE kind = 'revise_resume' AND state = 'done' AND json_extract(payload, '$.posting_id') IN {found}
                      AND json_extract(result, '$.structural') ORDER BY id DESC""", (wanted,)):
            projected.setdefault((r["pid"], r["page"]), r["projected"])
    return projected


def queue_order(conn: sqlite3.Connection, pol: dict, also) -> tuple[list[dict], dict[int, dict]]:
    """queue_and's rows in the same places, each with what the lanes' rule reads and no more (issue 1827, §5): its placed
    row and, of queue_details' keys, `application_id`, `resume_path`, `review_score`, `review_verdict`,
    `review_projected` and `revise_waiting`. The workspace shows of Tonight's order the page before and the one after,
    so it opens no other page's review, tailor result or posting."""
    kept, extra = queue_places(conn, pol, also)
    rows = kept + extra
    if not rows:
        return [], {}
    among, given = _ids_sql([r["id"] for r in rows])
    latest = {r["posting_id"]: r for r in conn.execute(
        f"""SELECT posting_id, id, resume_path, review_score, review_verdict FROM application
            WHERE id IN (SELECT MAX(id) FROM application WHERE posting_id IN {among} GROUP BY posting_id)""", (given,))}
    projected = _projected_pages(conn, latest)
    waiting = {r["pid"] for r in conn.execute(       # the postings whose newest Revise waits (revise_is_waiting)
        f"""SELECT json_extract(payload, '$.posting_id') AS pid, kind, state, json_extract(result, '$.reason') AS reason
            FROM job WHERE id IN (SELECT MAX(id) FROM job INDEXED BY job_revises WHERE kind = 'revise_resume'
                                  AND json_extract(payload, '$.posting_id') IN {among}
                                  GROUP BY json_extract(payload, '$.posting_id'))""", (given,))
        if revise_is_waiting({"kind": r["kind"], "state": r["state"], "result": {"reason": r["reason"]}})}
    for r in rows:
        app = latest.get(r["id"]) or {"id": None, "resume_path": None, "review_score": None, "review_verdict": None}
        r.update(application_id=app["id"] if app["resume_path"] else None, resume_path=app["resume_path"], review_score=app["review_score"],
                 review_verdict=app["review_verdict"], revise_waiting=r["id"] in waiting,
                 review_projected=projected.get((r["id"], app["resume_path"])))
    return kept, {r["id"]: r for r in extra}


def queue_details(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """Queue rows with each one's application, review, projected page and job lookups (§2.5, §5): run for the rows
    given and no others, so a page of the queue costs its own rows' lookups (issue 521), each lookup one statement for
    every row given, never one per row (issue 409): the newest application, the newest job of each of DETAIL_KINDS,
    those jobs' own fields, and the pages a structural Revise landed."""
    ids = [item["id"] for item in rows]
    if not ids:
        return rows
    among, given = _ids_sql(ids)
    latest = {r["posting_id"]: r for r in conn.execute(   # oldest first, so a posting's newest is the one kept
        f"""SELECT posting_id, id, resume_path, review_score, review_verdict, {_REVIEW_SHOWN} AS shown
            FROM application INDEXED BY application_latest WHERE posting_id IN {among} AND id > 0
            ORDER BY posting_id, id""", (given,))}
    newest: dict[tuple, dict] = {}                   # (kind, posting id) -> that posting's newest job of the kind (latest_job)
    for r in conn.execute(                           # the fields the rows read of those jobs, and nothing of any other
            f"""SELECT payload ->> '$.posting_id' AS pid, id, kind, state, overnight,
                       IFNULL(payload ->> '$.fixes_only', 0) AS asking,
                       CASE WHEN kind = 'revise_resume' THEN result ->> '$.reason' END AS reason,
                       CASE WHEN kind = 'tailor_resume' THEN result ->> '$.unexpected_stop' END AS warning
                FROM job INDEXED BY job_newest
                WHERE kind IN ({', '.join(f"'{k}'" for k in DETAIL_KINDS)}) AND payload ->> '$.posting_id' IN {among}
                ORDER BY id""", (given,)):
        newest[(r["kind"], r["pid"])] = dict(r)
    projected = _projected_pages(conn, latest)
    for item in rows:
        pid, refused = item["id"], item.pop("place_refused")
        app = latest.get(pid)
        item["resume_path"] = app["resume_path"] if app else None
        item["application_id"] = app["id"] if app and app["resume_path"] else None   # never a HOLLOW one (issue 2516)
        item["review_score"] = app["review_score"] if app else None
        item["review_verdict"] = app["review_verdict"] if app else None
        computed = _computed(app["shown"]) if app else {}
        item["review_borderline"] = scorecard.borderline(item["review_score"], computed)   # §2.6, UI 2; a v2 page's own tag
        item["review_must_haves"] = scorecard.must_have_lines(computed)   # why the core rule parked it (0157)
        item["review_unscored"] = scorecard.unscored(computed)   # a question that answered none of its items
        item["review_projected"] = (projected.get((pid, app["resume_path"]))   # a structural Revise's page, unreviewed (#96)
                                    if app and item["review_score"] is None and app["resume_path"] else None)
        review = newest.get(("review_resume", pid))
        item["review_job_state"] = review["state"] if review else None
        item["review_job_overnight"] = bool(review) and review["state"] == "queued" and bool(review["overnight"])   # waits for the night: Review stays live (#96)
        item["review_job_asking"] = bool(review) and bool(review["asking"])   # Revise's Ask for fixes, no review: "Asking for fixes" (issue 284)
        revise = newest.get(("revise_resume", pid))
        item["revise_job_id"] = revise["id"] if revise else None
        item["revise_job_state"] = revise["state"] if revise else None
        item["revise_waiting"] = bool(revise) and revise["state"] == "needs_input" and revise_is_waiting(
            {**revise, "result": {"reason": revise["reason"]}})
        tailor = newest.get(("tailor_resume", pid))
        item["tailor_job_id"] = tailor["id"] if tailor else None
        item["tailor_job_state"] = tailor["state"] if tailor else None
        item["tailor_warning"] = tailor["warning"] if tailor else None
        item["place_refused"] = refused              # last, where the row has always carried it
    return rows


# Tonight's read (issue 409, §5 GET /api/tonight): the lanes the evening's page is painted from, each one statement or
# one pass, never a read per row.
PAGE_JOB_KINDS = ("tailor_resume", "review_resume", "revise_resume", "tailor_answer", "tailor_cover_letter",
                  "fill_application")             # the jobs that build, review, revise or send a page (§5, GET /api/tonight)
MOVING_STATES = ("queued", "running", "held", "waiting")   # a job in motion; needs_input is parked
TO_LOOK = 20                                      # the close calls GET /api/tonight lists, beside their full count


def page_jobs(conn: sqlite3.Connection) -> dict[int, list[dict]]:
    """posting id -> its jobs of PAGE_JOB_KINDS still to finish (db.PENDING), each {id, kind, state}, oldest first: one
    statement over the pending states, which job_claim indexes."""
    out: dict[int, list[dict]] = {}
    for r in conn.execute(
            f"""SELECT id, kind, state, json_extract(payload, '$.posting_id') AS pid FROM job
                WHERE state IN ({', '.join('?' * len(PENDING))}) AND kind IN ({', '.join('?' * len(PAGE_JOB_KINDS))})
                ORDER BY id""", (*PENDING, *PAGE_JOB_KINDS)):
        out.setdefault(r["pid"], []).append({"id": r["id"], "kind": r["kind"], "state": r["state"]})
    return out


_CLOSE_CALL = (f"FROM posting p INDEXED BY posting_close WHERE {LIVE} AND p.state = 'triaged' AND p.triage_verdict = 'consider'"
               f" AND p.source IS NOT '{roles.MANUAL}' AND p.kept_at IS NULL"   # his own are the queue's (issue 1678)
               f" AND NOT EXISTS (SELECT 1 FROM application a WHERE a.posting_id = p.id AND a.id NOT IN {HOLLOW})")


def close_calls(conn: sqlite3.Connection, limit: int = TO_LOOK, words: str | None = None) -> tuple[list[int], int]:
    """Worth a look (§5, GET /api/tonight's `to_look`): the ids of the triaged postings whose verdict is consider, live
    (not archived, no copy), still triaged (so not expired, skipped or selected, which the queue lists), not one he added
    or brought back, which the queue lists too (issue 1678), with no application, by fit, no fit last, then newest; at most `limit`, and how many there are in all. `words`, GET
    /api/tonight's `q` (issue 1081): only the close calls whose company or title holds them, before the limit and in
    the count, as GET /api/queue's `q` reads them: lowered in Python, since SQLite's lower() leaves a capital outside
    ASCII as it is and "öl" would miss "Öl" here alone (issue 1491). posting_close holds these postings alone,
    with what this reads of each (issue 1825)."""
    q = (words or "").strip().lower()
    order = f"ORDER BY ({fit_sql('p')}) IS NULL, ({fit_sql('p')}) DESC, p.first_seen DESC, p.id DESC"
    if q:
        ids = [r["id"] for r in conn.execute(f"""SELECT p.id, p.title, (SELECT c.name FROM company c WHERE c.id = p.company_id)
                                                 AS company {_CLOSE_CALL} {order}""")
               if q in f"{r['company'] or ''} {r['title'] or ''}".lower()]
        return ids[:limit], len(ids)
    ids = [r[0] for r in conn.execute(f"SELECT p.id {_CLOSE_CALL} {order} LIMIT ?", (limit,))]
    return ids, conn.execute(f"SELECT count(*) {_CLOSE_CALL}").fetchone()[0]


def hand_added_untriaged(conn: sqlite3.Connection) -> list[int]:
    """The postings he added himself that wait for their first triage, oldest first (§5, GET /api/tonight's `moving`):
    untriaged (UNTRIAGED_SQL), source manual, whatever their triage's state (issue 409). posting_own finds his alone and
    posting_lane holds the rest it reads, so it opens no posting's row (issues 1491 and 1825)."""
    his = f"SELECT p.id FROM posting p INDEXED BY posting_own WHERE {_OWN} AND {UNTRIAGED_SQL}"
    return [r[0] for r in conn.execute(f"SELECT p.id FROM posting p INDEXED BY posting_lane WHERE p.id IN ({his}) AND {_LANE}"
                                       f" AND {UNTRIAGED_SQL} AND p.source = '{roles.MANUAL}' ORDER BY p.first_seen, p.id")]


def job_costs(conn: sqlite3.Connection, ids) -> dict[int, float]:
    """job id -> the dollars its calls cost so far, a timed-out call at its timeout_cost, as every cost read counts it."""
    if not ids:
        return {}
    among, given = _ids_sql(ids)
    return {r[0]: r[1] for r in conn.execute(f"SELECT job_id, SUM({_CALL_COST.replace('l.', '')}) FROM llm_call"
                                             f" WHERE job_id IN {among} AND {_BY_JOB.replace('l.', '')} GROUP BY job_id", (given,))}


def unsent_asked(conn: sqlite3.Connection) -> list[dict]:
    """The unsent applications that might ask "Did it go through?": a submit's unconfirmed end not yet answered, or a
    browser session not ended (apply.submit_view decides which ask), each with its posting and company; one statement."""
    return [dict(r) for r in conn.execute(
        """SELECT a.id, a.posting_id, p.title, c.name AS company FROM application a INDEXED BY application_asking
           JOIN posting p INDEXED BY posting_brief ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
           WHERE a.submitted_at IS NULL
             AND ((json_type(a.answers, '$.unconfirmed') = 'object'
                   AND json_extract(a.answers, '$.unconfirmed.answered') IS NULL)
               OR (json_extract(a.answers, '$.browser.token') IS NOT NULL
                   AND json_extract(a.answers, '$.browser.ended') IS NULL))
           ORDER BY a.id""")]


def newest_applications(conn: sqlite3.Connection, posting_ids) -> dict[int, dict]:
    """posting id -> its newest application, {id, submitted_at}, for `posting_ids`, in one statement."""
    if not posting_ids:
        return {}
    among, given = _ids_sql(posting_ids)
    return {r["posting_id"]: {"id": r["id"], "submitted_at": r["submitted_at"]} for r in conn.execute(
        f"""SELECT posting_id, MAX(id) AS id, submitted_at FROM application INDEXED BY application_search
            WHERE posting_id IN {among} GROUP BY posting_id""", (given,))}   # the other columns are MAX(id)'s own row's


def last_finished(conn: sqlite3.Connection) -> list[dict]:
    """Each kind's and claimer's latest finish, {kind, claimed_by, at}, when each worker went idle: the claimers first,
    then each one's last entry a kind in job_ended, never every job (issue 1825)."""
    from jobagent import jobs                        # jobs imports this module: on use
    return [dict(r) for r in conn.execute(
        f"""{_CLAIMERS} SELECT kind, claimed_by, at FROM (
              SELECT k.value AS kind, claimer.name AS claimed_by, (SELECT max(j.finished_at) FROM job j INDEXED BY job_ended
                     WHERE j.claimed_by IS claimer.name AND j.kind = k.value) AS at
              FROM claimer CROSS JOIN json_each(?) k) WHERE at IS NOT NULL""", (json.dumps(jobs.KINDS),))]


# The queue table's filters, sort and page (issue 521, §5, §6): applied to the placed rows after queue() places them,
# so a filter never gives a posting a place or takes one away. A value outside these is a 422.
QUEUE_VARIANTS = ("A", "B", "C", "D", "E")
QUEUE_REVIEWS = ("send", "revise", "park", NONE)     # a review verdict the queue shows, or none: no review
YES_NO = ("yes", "no")
QUEUE_SORTS = ("place", "company", "title", "location", "variant", "fit", "review", "newest")


def _text_key(value) -> str | None:
    """A text column's sort value: case folded, a blank one missing."""
    return value.strip().casefold() if isinstance(value, str) and value.strip() else None


def _queue_fit(p: dict):
    """The fit as fit_sql reads it: triage_score, None for a reply with no `requirements` (§2.4)."""
    return p["triage_score"] if "requirements" in (p.get("triage_fields") or {}) else None


# Each sort's value for a placed row p and its latest application a; None is missing (issue 521).
QUEUE_SORT_KEYS = {
    "company": lambda p, a: _text_key(p.get("company")),
    "title": lambda p, a: _text_key(p.get("title")),
    "location": lambda p, a: _text_key(p.get("location")),
    "variant": lambda p, a: p.get("variant") or None,
    "fit": lambda p, a: p["fit"],                    # fit_sql's value, _queue_fit's (issue 1389)
    "review": lambda p, a: a.get("review_score"),
    "newest": lambda p, a: p.get("first_seen") or None,
}


def queue_page(conn: sqlite3.Connection, pol: dict, *, q: str | None = None, variant: str | None = None,
               review: str | None = None, tailored: str | None = None, by_hand: str | None = None,
               hide_skip_blocked: bool = False, sort: str = "place", direction: str = "asc", page: int = 1,
               size: int = 50) -> dict:
    """GET /api/queue with a page (issue 521, §5): the whole queue placed first, as queue() places it, then the
    filters, the sort and the page over the placed rows, and the lookups for the page's rows alone. q: words in the
    company or the title, as the Postings search reads them. review: the latest application's review verdict, or
    none. tailored: its latest application has a page. by_hand: its company is on policy.by_hand_companies.
    hide_skip_blocked: no skip or blocked verdict (issue 396), but a posting he selected, in SELECTED_STATES, always
    stays: choosing it overrides the verdict (issue 1657), and so does one he added or brought back (issue 1678). The sort: place, the queue's own order, or a column, a missing value last either way and ties in the queue's own order. A page past the last is
    the last. {rows, total, all, page, size}: total the rows passing the filters, all the whole queue."""
    placed = queue_places(conn, pol)[0]              # placed, never shaped: only the page's rows are (issue 1389)
    ids = [r["id"] for r in placed]
    latest = {r["posting_id"]: dict(r) for r in conn.execute(   # one read for the whole queue: what a filter or sort needs
        """SELECT posting_id, resume_path, review_score, review_verdict FROM application INDEXED BY application_latest
           WHERE posting_id IN (SELECT value FROM json_each(?)) AND id > 0
           ORDER BY posting_id, id""", (json.dumps(ids),))} if ids else {}   # oldest first: the newest is the one kept
    words = (q or "").lower()

    def passes(p: dict) -> bool:
        a = latest.get(p["id"], {})
        return ((not words or words in f"{p.get('company') or ''} {p.get('title') or ''}".lower())
                and (not variant or p.get("variant") == variant)
                and (not review or (a.get("review_verdict") or NONE) == review)
                and (not tailored or bool(a.get("resume_path")) == (tailored == "yes"))
                and (not by_hand or ("by_hand_priority" in p) == (by_hand == "yes"))
                and (not hide_skip_blocked or p["state"] in SELECTED_STATES or p.get("own", False)
                     or p.get("triage_verdict") not in ("skip", "blocked")))

    rows = [p for p in placed if passes(p)]
    if sort == "place":
        if direction == "desc":
            rows.reverse()
    else:
        key = QUEUE_SORT_KEYS[sort]
        valued = [(key(p, latest.get(p["id"], {})), p) for p in rows]
        present = [x for x in valued if x[0] is not None]
        present.sort(key=lambda x: x[0], reverse=direction == "desc")   # stable either way: ties keep the queue's order
        rows = [p for _, p in present] + [p for v, p in valued if v is None]   # a missing value last either way
    total = len(rows)
    pages = max(1, -(-total // size))
    page = min(max(1, page), pages)
    shown = rows[(page - 1) * size:page * size]
    return {"rows": queue_details(conn, queue_rows(conn, shown)), "total": total, "all": len(placed), "page": page,
            "size": size}


def stats(conn: sqlite3.Connection, pol: dict) -> dict:
    """The counter tiles (§5). Postings count only us and unclear ones that haven't expired, and
    neither they nor the unsent applications count an archived posting."""
    one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]
    return {
        "companies": one("SELECT count(*) FROM company WHERE archived_at IS NULL"),    # an archived one is never shown (issue 180)
        "companies_resolved": one("SELECT count(*) FROM company WHERE ats_slug IS NOT NULL AND archived_at IS NULL"),
        "companies_review": one("SELECT count(*) FROM company WHERE status = 'needs_review'"),
        **dict(zip(("postings", "postings_new_today"), conn.execute(   # one pass over the postings, both counts (issue 309)
            f"SELECT count(*), IFNULL(SUM(p.first_seen > ?), 0) FROM posting p INDEXED BY posting_us WHERE {TRACKED}", (_ago(conn, NEW_HOURS),)).fetchone())),
        "queue": len(queue_places(conn, pol)[0]),   # the places alone: no row shaped, none of its lookups (issues 309, 1389)
        "applications": one("SELECT count(*) FROM application WHERE submitted_at IS NOT NULL"),
        "applications_parked": one(f"SELECT count(*) FROM application a INDEXED BY application_unsent"
                                   " CROSS JOIN posting p INDEXED BY posting_by_id ON p.id = a.posting_id"
                                   f" WHERE a.submitted_at IS NULL AND {LIVE} AND a.id NOT IN {HOLLOW}"),
    }


def _jobs(n: int) -> str:
    return f"{n} job" + "s" * (n != 1)


def _alarm(kind: str, sev: str, title: str, detail: str, data) -> dict:
    """One alarm of §5, with `next`, what to do and its button where a route has one (plain.alarm_next, issue 410)."""
    return {"kind": kind, "sev": sev, "title": title, "detail": detail, "data": data, "next": plain.alarm_next(kind, data)}


CLOSED_HOURS = 24                                    # Activity's closed_overnight looks this far back (§2.3, §5)


def closed_overnight(conn: sqlite3.Connection) -> dict:
    """Activity's `closed_overnight` (issue 1278, §2.3, Is it still open; §5): the postings an open check first found
    closed in the last CLOSED_HOURS, `closed`, and of those the applied ones, `applied`, which stay applied."""
    row = conn.execute("""SELECT count(*), COALESCE(SUM(state = 'applied'), 0) FROM posting INDEXED BY posting_closings
                          WHERE closed_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)""",
                       (f"-{CLOSED_HOURS} hours",)).fetchone()
    return {"closed": row[0], "applied": row[1]}


OPEN_UNKNOWN_ALARM = 3                               # open checks in a row that found unknown: an alarm (§2.3, §5)
OPEN_STATES = tuple(s for s in POSTING_STATES if s not in ("rejected", "expired"))   # a live posting's states


def open_unknown_alarms(conn: sqlite3.Connection) -> list[dict]:
    """`open_unknown` (issue 1278, §2.3, Is it still open; §5): one alarm naming every live posting, not archived and
    not applied (issue 1347: an applied one is checked, never acted on), whose last OPEN_UNKNOWN_ALARM open checks or
    more in a row found unknown, oldest first; none when there is none. The live states are named, not the states
    excluded. The read is answered by `posting_unknown`, which holds only the postings an open check couldn't read
    (issue 1824), never the live ones' rows, whose texts are stored before `open_unknowns` (issue 1346)."""
    states = tuple(s for s in OPEN_STATES if s != "applied")   # applied: checked, never in the alarm (issue 1347)
    rows = [{"id": r["id"], "title": r["title"], "company": r["company"], "url": r["url"], "unknowns": r["open_unknowns"],
             "checked_at": r["open_checked_at"]}
            for r in conn.execute(f"""SELECT p.id, p.title, p.url, p.open_unknowns, p.open_checked_at, c.name AS company
                                     FROM posting p INDEXED BY posting_unknown LEFT JOIN company c ON c.id = p.company_id
                                     WHERE p.open_unknowns > 0 AND p.open_unknowns >= ? AND p.state IN ({", ".join("?" * len(states))})
                                       AND p.archived_at IS NULL ORDER BY p.id""", (OPEN_UNKNOWN_ALARM, *states))]
    if not rows:
        return []
    named = ", ".join(f"{r['company'] or '?'}: {r['title'] or r['url']}" for r in rows[:5])
    more = f", and {len(rows) - 5} more" if len(rows) > 5 else ""
    title = f"{len(rows)} posting{'' if len(rows) == 1 else 's'} the open check can't read"
    return [_alarm("open_unknown", "warn", title,
                   f"{named}{more}. {OPEN_UNKNOWN_ALARM} nights or more in a row, the check couldn't tell whether "
                   "it is still open, so nothing changed.", {"postings": rows})]


def alarms(conn: sqlite3.Connection, pol: dict) -> list[dict]:
    """Every alarm of §5, in its order: empty boards, a stale poll, seed errors,
    companies in needs_review, companies whose careers site refuses to be read, jobs failed in the last day, jobs deferred at
    the day's token ceiling, jobs deferred on a connection error, his "This is wrong" notes."""
    out = []
    latest = conn.execute("SELECT * FROM job INDEXED BY job_poll"
                          f" WHERE kind = 'poll_all' AND state = 'done' AND {TOP_POLL}"
                          " ORDER BY finished_at DESC, id DESC LIMIT 1").fetchone()
    result = decode("job", latest)["result"] if latest else {}
    empty = {e.get("company_id"): e for e in result.get("empty", [])}
    if latest is not None:                           # its YC batches' failures, a 404 included, with their errors (issue 280)
        for batch in conn.execute("""SELECT result FROM job INDEXED BY job_poll_batch WHERE kind = 'poll_all' AND state = 'done'
                                       AND json_extract(payload, '$.poll_job_id') = ? ORDER BY id""", (latest["id"],)):
            empty |= {e.get("company_id"): e for e in json.loads(batch["result"] or "{}").get("empty", [])}
    for c in conn.execute("""SELECT * FROM company INDEXED BY company_streak WHERE status = 'active' AND ats_slug IS NOT NULL
                               AND archived_at IS NULL AND empty_streak >= ? ORDER BY id""", (pol["empty_streak_alarm"],)):
        entry = empty.get(c["id"]) or {"company_id": c["id"], "name": c["name"], "ats": c["ats"],
                                      "slug": c["ats_slug"], "empty_streak": c["empty_streak"], "error": None}
        error = entry.get("error")
        detail = (f"Slug '{c['ats_slug']}' on {c['ats']}: last error {error}." if error else
                  f"Slug '{c['ats_slug']}' on {c['ats']} returns no postings. A wrong slug looks exactly like an empty board.")
        out.append(_alarm("empty_board", "bad", f"{c['name']}: {c['empty_streak']} nights with no postings",
                          detail, entry))
    last = latest["finished_at"] if latest is not None else None   # the newest finish, read above
    if pol.get("poller_paused") is True:              # no poll is explained, never a stale one (§2.3, §5)
        out.append(_alarm("poller_paused", "warn", "The poller is paused.",
                          "policy.poller_paused is true, so no poll runs and no new posting is found. Set it to false to poll again.",
                          {"last_finished_at": last}))
    elif last is None or last < _ago(conn, STALE_POLL_HOURS):
        out.append(_alarm("stale_poll", "bad", f"No successful poll in {STALE_POLL_HOURS} hours",
                          f"The last poll finished over {STALE_POLL_HOURS} hours ago." if last
                          else "No poll has ever finished.",
                          {"last_finished_at": last}))
    for e in result.get("seed_errors", []):
        out.append(_alarm("seed_error", "warn", f"Seed line {e.get('line')} skipped",
                          f"{e.get('text')}: {e.get('error')}", e))
    if (stop := yc_stopped(conn)) is not None:       # issue 180, §2.3: until the next poll
        out.append(_alarm("yc_stopped", "bad", "YC fetches stopped until the next poll",
                          f"{stop['why']}, so every read of a YC jobs page or job page stopped. Nothing works around it;"
                          " the next poll tries again.", stop))
    out += open_unknown_alarms(conn)                 # issue 1278, §2.3, Is it still open
    out += unsure_alarms(conn, pol)                  # issue 1716, §2.4, Unsure titles
    review = [{"id": r["id"], "name": r["name"]}
              for r in conn.execute("SELECT id, name FROM company INDEXED BY company_review WHERE status = 'needs_review'"
                                    " ORDER BY name COLLATE NOCASE")]
    if review:
        out.append(_alarm("needs_review", "warn", f"{len(review)} compan{'y' if len(review) == 1 else 'ies'} in needs_review",
                          ", ".join(r["name"] for r in review) + ". Discovery could not resolve them, so they are never polled.",
                          {"companies": review}))
    # active still, so searched every week: its careers page refused on discover.REFUSED_DAYS days (issue 2335, §2.2)
    refusing = [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        """SELECT id, name FROM company INDEXED BY company_streak WHERE empty_streak >= 0 AND status = 'active'
             AND ats_slug IS NULL AND archived_at IS NULL AND review_reason = ? ORDER BY name COLLATE NOCASE""",
        (plain.SITE_REFUSES,))]
    if refusing:
        one = len(refusing) == 1
        out.append(_alarm("site_refused", "warn", f"{len(refusing)} careers site{' refuses' if one else 's refuse'} to be read",
                          ", ".join(r["name"] for r in refusing) + ". Each answered with an error on 3 days or more, so"
                          " no new posting of theirs is found.", {"companies": refusing}))
    since = _ago(conn, FAILED_JOBS_HOURS)
    # an archived posting's never alarms, nor one a later run of the same work replaced (§5; issue 2074)
    failed = f"state = 'failed' AND finished_at > ? AND NOT ({ARCHIVED_JOB}) AND NOT {REPLACED_JOB}"
    # by kind and company, each with its newest job's posting and time: what its notification names (issue 2073)
    groups = [dict(r) for r in conn.execute(
        f"""SELECT j.kind, COALESCE(c.name, CASE WHEN j.kind = 'discover_company' THEN json_extract(j.payload, '$.name') END)
                     AS company, p.title, max(j.finished_at) AS at, count(*) AS n, group_concat(j.id, '-') AS ids,
                   json_extract(j.payload, '$.draft') AS draft
            FROM (SELECT id, kind, payload, finished_at FROM job INDEXED BY job_failed WHERE {failed}) j
            LEFT JOIN posting p INDEXED BY posting_search ON p.id = json_extract(j.payload, '$.posting_id')
            LEFT JOIN company c ON c.id = COALESCE(p.company_id, json_extract(j.payload, '$.company_id'))
            GROUP BY 1, 2 ORDER BY at DESC, 1, 2""", (since,))]
    by_kind = {}
    for g in sorted(groups, key=lambda g: g["kind"]):
        by_kind[g["kind"]] = by_kind.get(g["kind"], 0) + g["n"]
    if by_kind:
        newest = conn.execute(f"SELECT id, error FROM job INDEXED BY job_failed WHERE {failed}"
                              " ORDER BY finished_at DESC, id DESC LIMIT 1", (since,)).fetchone()
        lines = (newest["error"] or "").strip().splitlines()
        last_line = lines[-1] if lines else None
        if len(groups) == 1 and groups[0]["n"] == 1:   # one job alone is named by what failed of it (plain.failed_what)
            groups[0]["cause"] = plain.failed_cause(newest["error"])
        out.append(_alarm("failed_jobs", "warn", f"{_jobs(sum(by_kind.values()))} failed in {FAILED_JOBS_HOURS} hours",
                          ", ".join(f"{JOB_NAMES.get(k, k)} {n}" for k, n in by_kind.items()) + f". Newest: {last_line}",
                          {"by_kind": by_kind, "job_id": newest["id"], "last_error": last_line, "failed": groups}))
    waiting, run_after, sooner = conn.execute(
        f"""SELECT count(*), min(json_extract(result, '$.run_after')), COALESCE(sum({HELD_FOR_BATCH}), 0) FROM job
            WHERE state = 'queued' AND json_extract(result, '$.reason') = 'daily_cost_ceiling'""").fetchone()
    if waiting:
        out.append(_alarm("daily_ceiling", "warn", f"Daily cost ceiling reached: {_jobs(waiting)} waiting",
                          f"They run again when the day's budget resets{plain.sooner_said(waiting, sooner)}.",
                          {"jobs": waiting, "run_after": run_after, **({"sooner": sooner} if sooner else {})}))
    waiting, run_after, since = conn.execute(
        """SELECT count(*), min(run_after), min(connection_deferred_at) FROM job
           WHERE """ + WAITS_ON_CONNECTION).fetchone()
    if waiting:
        out.append(_alarm("connection_errors", "warn", f"Connection errors: {_jobs(waiting)} waiting",
                          "The API can't be reached. They spent no attempt and try again on their own.",
                          {"jobs": waiting, "run_after": run_after, "since": since}))
    out += wrong_note_alarms(conn)
    return out


# The You page's "This is wrong" notes (issue 454, §5): an item is `profile:<key>`, `answer:<id>`, `project:<id>` or
# `fact:<id>`, each named in words, with the file or table where it is fixed.
PROFILE_LABELS = {"identity.legal_name": "Legal name", "identity.linkedin": "LinkedIn", "identity.github": "GitHub",
                  "identity.phone_country": "Phone country code", "demographics.hispanic_latino": "Hispanic or Latino",
                  "authorization.legally_authorized_to_work_us": "Legally authorized to work in the US",
                  "authorization.requires_sponsorship_now_or_future": "Requires sponsorship now or in the future"}
NOTE_PLACES = {"profile": "config/profile.yaml", "answer": "the answer bank, in the database",
               "project": "config/claims.yaml", "fact": "config/claims.yaml"}
NOTE_CLEAR = "Clear the note"


def profile_label(key: str) -> str:
    """A profile key in words: its own label, else its last part with spaces for underscores (§5, issue 454)."""
    return PROFILE_LABELS.get(key) or key.rsplit(".", 1)[-1].replace("_", " ").capitalize()


def note_item_said(conn: sqlite3.Connection, item: str) -> str:
    """What a note's item names, in words (§5, issue 454)."""
    kind, _, ref = item.partition(":")
    if kind == "profile":
        return f"the profile's {profile_label(ref)}"
    if kind == "answer":
        row = conn.execute("SELECT question_normalized FROM answer_bank WHERE id = ?",
                           (int(ref) if ref.isdigit() else -1,)).fetchone()
        return f'the saved answer to "{row[0]}"' if row and row[0] else f"saved answer {ref}"
    return f"{'project' if kind == 'project' else 'fact'} {ref} in the ledger"


def note_place(item: str) -> str:
    """Where a note's item is fixed: the file or the table that holds it (§5, issue 454)."""
    return NOTE_PLACES.get(item.partition(":")[0], "config/")


def wrong_note_alarms(conn: sqlite3.Connection) -> list[dict]:
    """`wrong_note` (`warn`): one per note he hasn't cleared, oldest first, with its `next` (§5, issue 454)."""
    out = []
    for n in conn.execute("SELECT id, item, note, created_at FROM wrong_note WHERE cleared_at IS NULL AND user_id = 1"
                          " ORDER BY created_at, id"):
        place = note_place(n["item"])
        out.append(_alarm("wrong_note", "warn", f"You marked {note_item_said(conn, n['item'])} as wrong",   # its next:
                          f'Your note: "{n["note"]}". Fix it in {place}, then clear the note.',            # plain.alarm_next
                          {"note_id": n["id"], "item": n["item"], "note": n["note"], "created_at": n["created_at"]}))
    return out


STOPS = "stops"                                      # a parked job's earlier stops, each {reason, at}, kept by Run again (issue 410)
_RAN = ("done", "failed", "needs_input", "dismissed")  # a run that ended: done passed, the rest didn't
RETRIED_STOPS = ESTIMATE_JOBS                          # the newest stops of a kind and reason `retried` reads


def retried(conn: sqlite3.Connection, wanted: set[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """How often a stop ran again and passed, from the job log (issue 410, §5, `next.retried`): for each (kind, reason)
    in `wanted`, over its newest RETRIED_STOPS stops whose next run has ended, `of`, how many, and `passed`, how many of
    those next runs ended done. A stop is a parked run: the reasons a job's payload keeps under STOPS each time Run
    again requeues it (api.answer), and the reason its result holds while it waits or was dismissed. Its next run is the
    same job's next stop or its end, and for its last stop, the job's first run after it of the same kind for the same
    posting (Tailor again's new job). A pair with no stop that ran again is left out."""
    if not wanted:
        return {}
    kinds, reasons = sorted({k for k, _ in wanted}), sorted({r for _, r in wanted})
    rows = [decode("job", r) for r in conn.execute(
        f"""SELECT id, kind, state, payload, result FROM job WHERE id IN (
              SELECT id FROM job INDEXED BY job_claim          -- the only states whose result's reason is read below: no
              WHERE state IN ('needs_input', 'dismissed') AND kind IN ({', '.join('?' * len(kinds))})   -- finished result
                AND json_valid(result) AND json_extract(result, '$.reason') IN ({', '.join('?' * len(reasons))})   -- parsed (issue 1491)
              UNION ALL SELECT id FROM job INDEXED BY job_stopped WHERE kind IN ({', '.join('?' * len(kinds))})
                AND json_valid(payload) AND json_type(payload, '$.{STOPS}') = 'array')
            ORDER BY id""", (*kinds, *reasons, *kinds))]

    def first_run(job: dict) -> bool | None:
        """Whether a job's first run passed, None while it hasn't ended."""
        if any(isinstance(s, dict) for s in job["payload"].get(STOPS) or []):
            return False
        return job["state"] == "done" if job["state"] in _RAN else None

    def posting_of(job: dict):
        pid = job["payload"].get("posting_id") if isinstance(job["payload"], dict) else None
        return pid if type(pid) is int else None

    later: dict[tuple[str, int], list[dict]] = {}
    pids = sorted({p for j in rows if j["state"] in ("needs_input", "dismissed") if (p := posting_of(j)) is not None})
    if pids:
        for r in conn.execute(f"""SELECT id, kind, state, payload, result FROM job
                                  WHERE kind IN ({', '.join('?' * len(kinds))})
                                    AND json_extract(payload, '$.posting_id') IN ({', '.join('?' * len(pids))})
                                  ORDER BY id""", (*kinds, *pids)):
            j = decode("job", r)
            later.setdefault((j["kind"], posting_of(j)), []).append(j)
    found: dict[tuple[str, str], list[tuple[int, bool]]] = {}
    for job in rows:
        payload = job["payload"] if isinstance(job["payload"], dict) else {}
        stops = [s.get("reason") for s in payload.get(STOPS) or [] if isinstance(s, dict)]
        ended = job["state"] in _RAN
        for i, reason in enumerate(stops):            # each stop Run again requeued: its next stop, or the job's end
            nxt = False if i + 1 < len(stops) else (job["state"] == "done" if ended else None)
            if nxt is not None:
                found.setdefault((job["kind"], reason), []).append((job["id"], nxt))
        reason = (job["result"] or {}).get("reason") if isinstance(job["result"], dict) else None
        if job["state"] in ("needs_input", "dismissed") and (pid := posting_of(job)) is not None:
            after = next((j for j in later.get((job["kind"], pid), []) if j["id"] > job["id"]), None)
            if after is not None and (passed := first_run(after)) is not None:
                found.setdefault((job["kind"], reason), []).append((job["id"], passed))
    out = {}
    for key in wanted:
        runs = sorted(found.get(key, []), reverse=True)[:RETRIED_STOPS]
        if runs:
            out[key] = {"of": len(runs), "passed": sum(passed for _, passed in runs)}
    return out


def job_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    """A job as the API shows it: its row plus the posting it names, or None (§5)."""
    out = decode("job", row)
    pid = out["payload"].get("posting_id") if isinstance(out["payload"], dict) else None
    found = None
    if type(pid) is int:
        found = conn.execute("SELECT p.id, p.title, c.name AS company FROM posting p"
                             " LEFT JOIN company c ON c.id = p.company_id WHERE p.id = ?", (pid,)).fetchone()
    out["posting"] = dict(found) if found else None
    out.update(plain.kind_said(out["kind"]))          # its words beside the kind (issue 407)
    if out["state"] == "waiting":
        out["batch"] = batch_wait(conn, out)
    return out


def batch_wait(conn: sqlite3.Connection, job: dict) -> dict | None:
    """What a waiting job waits for (§2.1, Batches, day and night; §5; issue 2077): {since, sent, night, can_go, said, line,
    short}, `night` whether the batch is the night's, `line` and `short` the work in words (batch_lines), `since`
    when its request was stored, `sent` whether a batch already holds it, `can_go` whether Now (POST /api/jobs/:id/now)
    would change anything, false once he pressed it; None with no request out. `said` says when the request is held for
    the first page's batch (llm.held; issue 2175)."""
    from jobagent import llm                         # llm imports this module: on use
    found = conn.execute(f"""SELECT stored_at, state = 'sent' AS sent, night_of IS NOT NULL AS night, {llm.held()} AS held FROM batch_request r
                             WHERE job_id = ? AND state IN ('pending', 'sent')
                             ORDER BY state = 'sent' DESC, id LIMIT 1""", (job["id"],)).fetchone()
    if found is None:
        return None
    batch = _batch_state(job["kind"], found["stored_at"], sent=bool(found["sent"]), asked=bool(job.get("at_once")),
                         night=bool(found["night"]), held=bool(found["held"]))
    batch_lines(conn, [(job["kind"], batch)])
    return batch


def _batch_state(kind: str, since: str, *, sent: bool, asked: bool, night: bool, held: bool) -> dict:
    """batch_wait's reply but its two lines (batch_lines), for a job by itself and for a posting's pending one (pending_job)."""
    from jobagent import jobs                        # jobs imports this module: on use
    first = None if not held else "page" if kind in jobs.PAGE_KINDS else "posting"
    return {"since": since, "sent": sent, "night": night, "can_go": not asked,
            "said": plain.batch_wait_said(sent=sent, asked=asked, held_for=first)}


USUAL_OF, USUAL_LEAST = 20, 3                        # the past batches the usual minutes are read from, and the fewest that say any


def usual_minutes(conn: sqlite3.Connection, night: bool) -> tuple[int, int] | None:
    """How many whole minutes a batch usually takes from its send to its end (issue 2456): the middle eight tenths of the
    last USUAL_OF that ended, the night's or the day's; None with fewer than USUAL_LEAST."""
    spans = sorted((clock_of(r["ended_at"]) - clock_of(r["sent_at"])).total_seconds() / 60 for r in conn.execute(
        f"""SELECT sent_at, ended_at FROM batch WHERE state = 'ended' AND ended_at IS NOT NULL
            AND night_of IS {'NOT ' if night else ''}NULL ORDER BY id DESC LIMIT ?""", (USUAL_OF,)))
    if len(spans) < USUAL_LEAST:
        return None
    tenth = len(spans) // 10
    low = max(1, int(spans[tenth]))
    return low, max(low, math.ceil(spans[-1 - tenth]))


def clock_of(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def batch_times(conn: sqlite3.Connection, batches: list[dict]) -> list[dict]:
    """Each _batch_state's `minutes` since its batch was sent and the `usual` ones, as plain.batch_line takes them, from
    two reads of the batch table for them all. A request's own batch_id stands past its whole text, so its batch is told by
    time: the first in flight sent once the request was stored, which is the round that took it (llm.send_round)."""
    if not batches:
        return []
    from jobagent import jobs                        # jobs imports this module: on use
    now = jobs.clock()
    flying = [(bool(r["night"]), r["sent_at"]) for r in conn.execute(
        "SELECT night_of IS NOT NULL AS night, sent_at FROM batch WHERE ended_at IS NULL ORDER BY sent_at")]
    usual = {night: usual_minutes(conn, night) for night in {b["night"] for b in batches}}
    out = []
    for b in batches:
        sent = next((at for night, at in flying if night == b["night"] and at >= b["since"]), b["since"])
        out.append({"sent": b["sent"], "asked": not b["can_go"], "night": b["night"], "usual": usual[b["night"]],
                    "minutes": max(0, int((now - clock_of(sent)).total_seconds() // 60))})
    return out


def batch_lines(conn: sqlite3.Connection, waiting: list[tuple[str, dict]]) -> None:
    """`line` and `short` on each (kind, _batch_state), the work and its batch in words (plain.batch_line; issue 2456)."""
    for (kind, batch), times in zip(waiting, batch_times(conn, [b for _, b in waiting])):
        batch.update(plain.batch_line(plain.batch_work(kind), **times))


def with_batch_lines(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """batch_lines for the rows whose pending job waits for a batch; with none, nothing is read."""
    found = [(j["kind"], j["batch"]) for r in rows if (j := r.get("pending_job")) and j.get("batch")]
    batch_lines(conn, found)
    return rows


BATCH_JOBS = 25                                      # the most jobs in batches Activity lists: a night's can be a thousand


def batch_working(conn: sqlite3.Connection, total: int) -> dict:
    """Activity's jobs in a batch, which count as working (§5; issue 2456): `jobs`, the oldest BATCH_JOBS of the `total`
    waiting, each a posting's `pending_job` with its `posting`; and `said`, them all in one line for the frame, by the one
    sent longest ago, null with none; and `out` and `free`, the Worker panel's words (batches_out, issue 2459). No request's
    text is opened but as a list's rows open it (waits_for_sql)."""
    if not total:
        return {"jobs": [], "said": None, "out": None, "free": None}
    panel = batches_out(conn)
    out = []
    for r in conn.execute(f"""SELECT j.id AS pending_id, j.kind AS pending_kind, j.state AS pending_state,
                                     j.cancel_requested_at AS pending_cancel, j.overnight AS pending_overnight,
                                     j.at_once AS pending_at_once, {waits_for_night_sql('j')} AS pending_night,
                                     {waits_for_sql('j')} AS pending_wait, {_LEADS} AS pending_leads,
                                     IFNULL(json_extract(j.payload, '$.fixes_only'), 0) AS pending_asking,
                                     p.id AS posting_id, p.title, c.name AS company
                              FROM (SELECT * FROM job WHERE state = 'waiting' ORDER BY id LIMIT ?) j
                              LEFT JOIN posting p ON p.id = json_extract(j.payload, '$.posting_id')
                              LEFT JOIN company c ON c.id = p.company_id ORDER BY j.id""", (BATCH_JOBS,)):
        job = pending_job(dict(r))
        if job["batch"]:
            out.append({**job, "posting": None if r["posting_id"] is None else
                        {"id": r["posting_id"], "title": r["title"], "company": r["company"]}})
    if not out:
        return {"jobs": [], "said": None, **panel}
    times = batch_times(conn, [j["batch"] for j in out])
    for job, t in zip(out, times):
        job["batch"].update(plain.batch_line(plain.batch_work(job["kind"]), **t))
    first = max(times, key=lambda t: (t["sent"], t["minutes"]))
    fixes = len(out) == total and all(j.get("asking") for j in out)   # each Revise's Ask for fixes, as its row says (2507)
    if total == 1:
        company = (out[0]["posting"] or {}).get("company")
        what = plain.batch_work(out[0]["kind"], company)
        if fixes:
            what = "Fixes" + (f" for {company}" if company else "")
    else:
        what = f"Fixes {total}" if fixes else plain.batch_works([j["kind"] for j in out], total)   # issue 2511
    return {"jobs": out, "said": plain.batch_line(what, **first, many=total > 1)["line"], **panel}


def batches_out(conn: sqlite3.Connection) -> dict:
    """The Worker panel's `out` and `free` (plain.batches_out, issue 2459): the waiting jobs, those a batch holds, the
    night's among both, and the batches in flight of the kinds those are in. One canceled llm.CANCEL_GRACE minutes ago
    counts only while a waiting job's request is still in it: a worker's next look lets them go at the standard price
    (issues 2483 and 2486). Read from the requests' indexes and `night_of`, which stands before their texts; `batch_id`
    stands after them, so it is read only for such a batch, of the requests still out that were stored before its send."""
    from jobagent import jobs, llm                   # both import this module: on use
    now = jobs.clock()
    waiting, waiting_night, sent, night = conn.execute(f"""
        SELECT count(*), COALESCE(sum(night), 0), COALESCE(sum(sent), 0), COALESCE(sum(night AND sent), 0) FROM (
            SELECT {waits_for_night_sql('job')} AS night,
                   EXISTS (SELECT 1 FROM batch_request s WHERE s.job_id = job.id AND s.state = 'sent') AS sent
            FROM job WHERE state = 'waiting')""").fetchone()
    grace = (now - dt.timedelta(minutes=llm.CANCEL_GRACE)).strftime(jobs.TIME_FORMAT)
    batches, last = conn.execute("""
        SELECT count(*), max(sent_at) FROM batch b
        WHERE ended_at IS NULL AND ((night_of IS NULL AND ?) OR (night_of IS NOT NULL AND ?))
          AND CASE WHEN state != 'canceled' OR canceled_at > ? THEN 1 ELSE EXISTS (
              SELECT 1 FROM job j CROSS JOIN batch_request t INDEXED BY batch_request_stored
                                  CROSS JOIN batch_request s INDEXED BY batch_request_job
              WHERE j.state = 'waiting' AND t.job_id = j.id AND t.stored_at <= b.sent_at
                AND s.job_id = j.id AND s.state = 'sent' AND s.id = t.id AND s.batch_id = b.id) END""",
                                 (sent > night, night > 0, grace)).fetchone()
    return plain.batches_out(sent=sent, night=night, waiting=waiting, waiting_night=waiting_night, batches=batches,
                             last=last, now=now.strftime(jobs.TIME_FORMAT))


def jobs_list(conn: sqlite3.Connection, *, state: str | None = None) -> list[dict]:
    """Jobs, newest first, optionally in one state (§5)."""
    rows = conn.execute("SELECT * FROM job" + " WHERE state = ?" * bool(state) + " ORDER BY id DESC",
                        (state,) if state else ())
    return [job_item(conn, r) for r in rows.fetchall()]


_SECONDS = ("CAST(strftime('%s', IFNULL(finished_at, 'now')) AS INTEGER)"
            " - CAST(strftime('%s', started_at) AS INTEGER) AS seconds")


def _activity_job(conn: sqlite3.Connection, row: sqlite3.Row, keys: tuple[str, ...]) -> dict:
    """A job as Activity lists it: its posting, and its company, from the posting
    or else a discover_company's payload name (§5)."""
    item = job_item(conn, row)
    named = (item["payload"].get("name") if item["kind"] == "discover_company"
             and isinstance(item["payload"], dict) else None)
    company = item["posting"]["company"] if item["posting"] else named if isinstance(named, str) else None
    out = {**{k: item[k] for k in keys}, **plain.kind_said(item["kind"]), "company": company}
    if item["state"] == "dismissed" and "seconds" in out:
        out["seconds"] = None                        # finished_at is the dismiss, not the end of a run (§5)
    return out


def worker_status(conn: sqlite3.Connection, *, alive: bool, claimable: int, claimable_since: str | None,
                  paused_until: str | None = None, lane: tuple[str, list] = ("1", [])) -> dict:
    """Activity's worker (§5): running, idle, paused while a live worker waits out
    connection errors, or stopped when no worker is alive with work to do, or when
    work has waited STALL_SECONDS with nothing started. `lane` is one lane's jobs as SQL over `kind` with its
    parameters (jobs.lane_where, §2.1, Lanes): its running jobs and its starts are that lane's alone."""
    where, params = lane
    running = [_activity_job(conn, r, ("id", "kind", "posting", "started_at", "seconds", "cancel_requested_at")) for r in conn.execute(
        f"SELECT *, {_SECONDS} FROM job INDEXED BY job_running WHERE state = 'running' AND {where} ORDER BY started_at, id", params).fetchall()]
    if (moved := _moved_once(conn)) is not None:     # one grouped pass for every worker of the request (issue 409)
        last_started, last_moved = conn.execute(
            f"""WITH job AS (SELECT json_extract(value, '$[0]') AS kind, json_extract(value, '$[1]') AS claimed_by,
                                    json_extract(value, '$[2]') AS started, json_extract(value, '$[3]') AS moved
                             FROM json_each(?))
                SELECT max(started), max(moved) FROM job WHERE {where}""", (moved, *params)).fetchone()
    else:
        last_started, last_moved = conn.execute(
            f"SELECT max(started_at), max(max(IFNULL(started_at, ''), IFNULL(finished_at, ''))) FROM job WHERE {where}",
            params).fetchone()
    stall = _ago_seconds(conn, STALL_SECONDS)
    paused = paused_until if alive and not running else None
    if not alive and (running or claimable):
        state = "stopped"
    elif paused:
        state = "paused"
    elif claimable and not running and (last_moved or "") < stall and (claimable_since or "") < stall:
        state = "stopped"
    else:
        state = "running" if running else "idle"
    return {"state": state, "alive": alive, "claimable": claimable, "last_started_at": last_started,
            "running": running, "paused_until": paused}


def backlog(conn: sqlite3.Connection, *, fit: int | None, resets_at: str) -> dict:
    """Activity's triage backlog (§5): each discovered posting counted once, by
    its triage job, in one pass over the pending triage jobs, never a lookup per
    posting. run_now and next_budget follow from the budget's fit."""
    rank, tonight = {}, set()                        # posting id -> 0 scheduled, 1 deferred, 2 parked, 3 held
    for pid, state, reason, overnight in conn.execute(
            """SELECT json_extract(payload, '$.posting_id'), state, json_extract(result, '$.reason'), overnight FROM job
               WHERE kind = 'triage_posting' AND state IN ('queued', 'running', 'needs_input', 'held', 'waiting')"""):
        if overnight:                                # the night's work, which Activity's night counts (§5)
            tonight.add(pid)
        r = 3 if state == "held" else 2 if state == "needs_input" else 1 if state == "queued" and reason == "daily_cost_ceiling" else 0
        rank[pid] = min(r, rank.get(pid, r))
    counts = [0, 0, 0, 0, 0]                         # scheduled, deferred, parked, held, unscheduled
    for (pid,) in conn.execute(f"SELECT id FROM posting p WHERE state = 'discovered' AND {LIVE}"):   # never an archived one
        if pid not in tonight:
            counts[rank.get(pid, 4)] += 1
    scheduled, deferred, parked, held, unscheduled = counts
    run_now = None if fit is None else min(scheduled, fit)
    return {"waiting": sum(counts), "scheduled": scheduled, "deferred": deferred, "parked": parked, "held": held,
            "unscheduled": unscheduled, "run_now": run_now,
            "next_budget": None if run_now is None else deferred + scheduled - run_now, "resets_at": resets_at}


def recent_jobs(conn: sqlite3.Connection, n: int = RECENT_JOBS) -> list[dict]:
    """The last n finished jobs (done, failed, dismissed), newest finished_at first (§5)."""
    rows = conn.execute(f"SELECT *, {_SECONDS} FROM job WHERE finished_at IS NOT NULL"
                        " ORDER BY finished_at DESC, id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for r in rows:
        item = _activity_job(conn, r, ("id", "kind", "state", "posting", "started_at", "finished_at", "seconds"))
        result = decode("job", r)["result"]
        item["verdict"] = result.get("verdict") if isinstance(result, dict) else None
        if isinstance(result, dict) and result.get("skipped") == COMPANY_FULL:   # its words in Activity (issue 983)
            item["verdict"] = COMPANY_FULL
        elif isinstance(result, dict) and result.get("held") == UNSURE_CAP:   # else it reads as finished, with no word why
            item["verdict"] = UNSURE_CAP_SAID
        out.append(item)
    return out


def night_waiting(conn: sqlite3.Connection) -> int:
    """Activity's night's `waiting` (§5): the overnight jobs queued, due or not, or waiting for a batch, but none of
    jobs.FETCH_KINDS, which spends no budget and runs at any hour (§2.1, Lanes), so a fetch-lane job never holds a live
    update (issue 1130)."""
    from jobagent import jobs                        # jobs imports this module: on use
    return conn.execute(f"""SELECT count(*) FROM job WHERE overnight = 1 AND state IN ('queued', 'waiting')
                            AND kind NOT IN ({', '.join('?' * len(jobs.FETCH_KINDS))})""", jobs.FETCH_KINDS).fetchone()[0]


def night_counts(conn: sqlite3.Connection, start: str, ends: str) -> dict:
    """What Activity's night counts (§5): the overnight jobs started in [start, ends): triaged by
    the posting's verdict now, pages tailored, pages reviewed, form questions drafted, each parked job, the failed
    ones, the latest finish, when the first job the night's budget deferred last started, and every overnight job
    queued and not yet started, its run_after come or not (issue 154: the morning report reads them)."""
    rows = [decode("job", r) for r in conn.execute(
        "SELECT * FROM job WHERE overnight = 1 AND started_at >= ? AND started_at < ? ORDER BY id", (start, ends))]
    done = [r for r in rows if r["state"] == "done" and isinstance(r["result"], dict)
            and not {"skipped", "held"} & set(r["result"])]          # held at the unsure cap: not triaged (issue 1698)
    triaged = {v: 0 for v in VERDICTS}
    for r in done:
        if r["kind"] == "triage_posting" and type(pid := r["payload"].get("posting_id")) is int:
            verdict = conn.execute("SELECT triage_verdict FROM posting WHERE id = ?", (pid,)).fetchone()
            if verdict and verdict[0] in triaged:
                triaged[verdict[0]] += 1
    parked = []
    for r in rows:
        if r["state"] == "needs_input":
            item = _activity_job(conn, conn.execute("SELECT * FROM job WHERE id = ?", (r["id"],)).fetchone(), ("id", "kind", "posting"))
            parked.append({"job_id": item["id"], "kind": item["kind"], **plain.kind_said(item["kind"]),
                           "posting": item["posting"], "company": item["company"],
                           "reason": (reason := r["result"].get("reason") if isinstance(r["result"], dict) else None),
                           "reason_said": plain.reason_said(reason)})   # its sentence, never the code (Robin, Nov 12)
    waiting = night_waiting(conn)
    return {"triaged": triaged,
            "tailored": sum(r["kind"] == "tailor_resume" and r["result"].get("application_id") is not None for r in done),
            "reviewed": sum(r["kind"] == "review_resume" and r["result"].get("review_score") is not None for r in done),
            "drafted": sum(r["kind"] == "tailor_answer" for r in done),
            "parked": parked, "failed": sum(r["state"] == "failed" for r in rows), "waiting": waiting,
            "last_finished": max((r["finished_at"] for r in rows if r["finished_at"]), default=None),
            "budget_reached_at": min((r["started_at"] for r in rows if r["state"] == "queued"
                                      and isinstance(r["result"], dict) and r["result"].get("reason") == "nightly_budget"),
                                     default=None)}


UNTAKEN_HOURS = 24                                    # the night jobs Activity lists as untaken: the last day's (issue 945)


def night_untaken(conn: sqlite3.Connection) -> list[dict]:
    """The night jobs the worker dismissed in the last UNTAKEN_HOURS because the night run didn't take them (issue 945,
    jobs.dismiss_untaken), oldest first, each {job_id, kind, kind_said, kind_title_said, posting, company}: Activity's
    `night_untaken`, which the morning report lists."""
    return [{"job_id": item["id"], **{k: item[k] for k in ("kind", "kind_said", "kind_title_said", "posting", "company")}}
            for item in (_activity_job(conn, r, ("id", "kind", "posting")) for r in conn.execute(
                """SELECT * FROM job WHERE state = 'dismissed' AND json_extract(result, '$.reason') = 'night_untaken'
                     AND finished_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?) ORDER BY finished_at, id""",
                (f"-{UNTAKEN_HOURS} hours",)))]


def nightly_row(conn: sqlite3.Connection) -> dict | None:
    """The Nightly switch as last saved (#67, §2.1, Overnight), or None when it was never saved."""
    found = conn.execute("SELECT * FROM nightly WHERE user_id = 1").fetchone()
    return dict(found) if found else None


def save_nightly(conn: sqlite3.Connection, fields: dict) -> None:
    """Write the switch's fields (enabled, starts, ends, budget, queued_night), the row made on its first save (§2.1)."""
    with transaction(conn):
        row = conn.execute("SELECT id FROM nightly WHERE user_id = 1").fetchone()
        if row is None:
            insert(conn, "nightly", fields)
        else:
            update(conn, "nightly", row["id"], {**fields, "updated_at": STAMP})


SETTING_CHANGES_SHOWN = 20                           # the changes the Settings page lists, newest first (issue 178, §6)


def settings(conn: sqlite3.Connection) -> dict:
    """The knobs the console set (issue 178, §7): {knob: value}, each value decoded from its JSON, a keyed entry's
    knob written as `block.entry`."""
    return {r["knob"]: json.loads(r["value"]) for r in conn.execute("SELECT knob, value FROM setting WHERE user_id = 1")}


def save_setting(conn: sqlite3.Connection, knob: str, value, old) -> None:
    """Set one knob from the console, and log it with the value in force before it, in one transaction (§6, §7)."""
    with transaction(conn):
        conn.execute("""INSERT INTO setting (knob, value) VALUES (?, ?)
                        ON CONFLICT (user_id, knob) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
                     (knob, json.dumps(value)))
        insert(conn, "setting_change", {"knob": knob, "action": "set", "old": json.dumps(old), "new": json.dumps(value)})


def reset_setting(conn: sqlite3.Connection, knob: str, old, new) -> None:
    """Drop the console's value of one knob, so the profile's (or its default) is in force again, and log it (§6, §7)."""
    with transaction(conn):
        conn.execute("DELETE FROM setting WHERE user_id = 1 AND knob = ?", (knob,))
        insert(conn, "setting_change", {"knob": knob, "action": "reset", "old": json.dumps(old), "new": json.dumps(new)})


def setting_changes(conn: sqlite3.Connection, limit: int = SETTING_CHANGES_SHOWN) -> list[dict]:
    """The last `limit` changes and resets, newest first: {knob, action, old, new, changed_at}, values decoded (§6)."""
    rows = conn.execute("""SELECT knob, action, old, new, changed_at FROM setting_change WHERE user_id = 1
                           ORDER BY id DESC LIMIT ?""", (limit,)).fetchall()
    return [{**dict(r), "old": json.loads(r["old"]), "new": json.loads(r["new"])} for r in rows]


def unreached(conn: sqlite3.Connection, before: str | None = None) -> dict:
    """The postings the night didn't reach (#67, §5): each one with an overnight job still queued, created before
    `before` (the night's end) when given, counted once under the step it waits for: `triage` (its link, triage or
    check), `tailor`, or `review`."""
    step = {"triage_posting": "triage", "check_evidence": "triage", "ingest_url": "triage",
            "tailor_resume": "tailor", "review_resume": "review"}
    out = {"triage": 0, "tailor": 0, "review": 0}
    seen = set()
    for r in conn.execute("""SELECT kind, json_extract(payload, '$.posting_id') AS pid, json_extract(payload, '$.url') AS url
                             FROM job WHERE overnight = 1 AND state IN ('queued', 'waiting') AND created_at < ? ORDER BY id""",
                          (before or "9999",)):
        key = r["pid"] if r["pid"] is not None else r["url"]
        if r["kind"] in step and key not in seen:
            seen.add(key)
            out[step[r["kind"]]] += 1
    return out


def end_requests(conn: sqlite3.Connection, job_id: int) -> None:
    """A job's batch requests once a run of it ends any way but waiting (§2.1, Batches, day and night), inside the caller's
    transaction: a reply in hand, or one to go at the standard price, is used, never replayed by a later run, and a
    request not yet sent is dropped, never sent; either way its text, `params`, is emptied, since nothing reads a finished
    request's (issue 1777). One already in a batch is settled when its batch ends."""
    conn.execute("""UPDATE batch_request SET state = CASE WHEN state = 'pending' THEN 'dropped' ELSE 'used' END, params = '{}'
                    WHERE job_id = ? AND state IN ('pending', 'done', 'standard')""", (job_id,))


def request_out(conn: sqlite3.Connection, request_id: int | None = None, *, job_id: int | None = None) -> bool:
    """Is a batch request, or any of a job's, still out: stored or in a batch, and not yet answered or let go (§2.1,
    Batches, day and night; issue 2077)?"""
    where, arg = ("id", request_id) if job_id is None else ("job_id", job_id)
    return conn.execute(f"SELECT 1 FROM batch_request WHERE {where} = ? AND state IN ('pending', 'sent') LIMIT 1",
                        (arg,)).fetchone() is not None


def batch_held(conn: sqlite3.Connection, job_id: int) -> bool:
    """Does the job hold a batch request still to be used, pending, sent or done (§2.1, Batches, day and night)? A check
    switched off after its request went in a batch is finished with that reply, never thrown away (§2.4, issue 150)."""
    return conn.execute("SELECT 1 FROM batch_request WHERE job_id = ? AND state IN ('pending', 'sent', 'done') LIMIT 1",
                        (job_id,)).fetchone() is not None


def batch_asked(conn: sqlite3.Connection, job_id: int) -> bool:
    """Has the job a batch request already asked, `sent` in a batch or `done` with its reply in hand (§2.1, Overnight
    batches)? A change to what its run asks would throw that paid reply away, so his added questions wait for it and are
    drafted on their own after it (issue 936)."""
    return conn.execute("SELECT 1 FROM batch_request WHERE job_id = ? AND state IN ('sent', 'done') LIMIT 1",
                        (job_id,)).fetchone() is not None


def drop_pending(conn: sqlite3.Connection, job_id: int) -> int:
    """The job's batch requests stored and not yet sent, dropped, never sent, their text emptied (issue 1777), inside the
    caller's transaction (§2.1, Batches, day and night; issue 936): its next run asks again with what changed, so nothing is paid for a reply it would not
    use. How many."""
    return conn.execute("UPDATE batch_request SET state = 'dropped', params = '{}' WHERE job_id = ? AND state = 'pending'",
                        (job_id,)).rowcount


def parked_jobs(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM job WHERE state = 'needs_input'").fetchone()[0]


def job(conn: sqlite3.Connection, job_id: int) -> dict:
    found = conn.execute("SELECT * FROM job WHERE id = ?", (job_id,)).fetchone()
    if found is None:
        raise MissingRow(f"job has no row {job_id}")
    return job_item(conn, found)


def outcome_undated(outcome: str, changes: list[dict]) -> bool:
    """The one judge of whether an application's current status has no date on record (§5): past pending with no
    change recorded, or the latest recorded change (changes newest first) a different status. The list and every
    application route carry it as outcome_undated; the status route records a re-saved status's day only when it is."""
    return changes[0]["outcome"] != outcome if changes else outcome != "pending"


def latest_fill_jobs(conn: sqlite3.Connection) -> dict[int, int]:
    """posting id -> its newest fill_application job's id: where a row's "See the form" points (§5, §6; Robin, Nov 10).
    Inside read_once, read once (issue 409)."""
    if getattr(_ONCE, "nights", None) is not None and _ONCE.fills is not None:
        return _ONCE.fills
    fills = {r[0]: r[1] for r in conn.execute(       # in order, so a posting's newest is the one kept: job_fills alone
        """SELECT CAST(json_extract(payload, '$.posting_id') AS INTEGER), id FROM job INDEXED BY job_fills
           WHERE kind = 'fill_application' ORDER BY CAST(json_extract(payload, '$.posting_id') AS INTEGER), id""") if r[0] is not None}
    if getattr(_ONCE, "nights", None) is not None:
        _ONCE.fills = fills
    return fills


def fill_jobs_of(conn: sqlite3.Connection, ids) -> dict[int, int]:
    """latest_fill_jobs for the postings `ids` alone, their fills found through job_fills, never every fill grouped
    (issues 1826 and 1827)."""
    return {r[0]: r[1] for r in conn.execute(
        f"""SELECT CAST(json_extract(payload, '$.posting_id') AS INTEGER), MAX(id) FROM job INDEXED BY job_fills
            WHERE kind = 'fill_application' AND CAST(json_extract(payload, '$.posting_id') AS INTEGER) IN {_among(ids)}
            GROUP BY 1""")}


def posting_note_counts(conn: sqlite3.Connection, ids) -> dict[int, int]:
    """Each posting's live notes, by its id, for the ids given, in one query for the whole list, never one per row
    (issue 699, §5): a deleted note isn't counted, and a posting with none is left out."""
    return {i: count for i, (count, _) in posting_note_heads(conn, ids).items()}


def first_line(text: str | None) -> str | None:
    """A note's first line, trimmed, or None when it holds no text (issue 835)."""
    lines = (text or "").strip().splitlines()
    return lines[0].strip() or None if lines else None


def posting_note_heads(conn: sqlite3.Connection, ids) -> dict[int, tuple[int, str | None]]:
    """Each posting's live notes and the first line of its newest one (`created_at`, then the newer `id` on a tie, as
    posting_notes orders them), `(count, first line)` by its id, for the ids given, in one query for the whole list,
    never one per row (issues 699 and 835, §5): a deleted note is neither counted nor read, and a posting with none is
    left out."""
    ids = [i for i in ids if i is not None]
    if not ids:
        return {}
    return {r[0]: (r[1], first_line(r[2])) for r in conn.execute(
        """SELECT posting_id, n, text FROM (SELECT posting_id, text, count(*) OVER (PARTITION BY posting_id) AS n,
                  ROW_NUMBER() OVER (PARTITION BY posting_id ORDER BY created_at DESC, id DESC) AS rn
                  FROM posting_note WHERE deleted_at IS NULL AND posting_id IN (SELECT value FROM json_each(?)))
           WHERE rn = 1""", (json.dumps(sorted(set(ids))),))}


def posting_notes(conn: sqlite3.Connection, ids) -> dict[int, list[dict]]:
    """Each posting's live notes, `{id, text, created_at, edited_at}`, newest `created_at` first and the newer `id` on a
    tie, as an application's are, by its posting's id, in one query (issue 699, §5)."""
    ids = [i for i in ids if i is not None]
    out: dict[int, list[dict]] = {}
    if not ids:
        return out
    for n in conn.execute("""SELECT id, posting_id, text, created_at, edited_at FROM posting_note WHERE deleted_at IS NULL
                             AND posting_id IN (SELECT value FROM json_each(?))
                             ORDER BY created_at DESC, id DESC""", (json.dumps(sorted(set(ids))),)):
        out.setdefault(n["posting_id"], []).append(
            {"id": n["id"], "text": n["text"], "created_at": n["created_at"], "edited_at": n["edited_at"]})
    return out


def applications(conn: sqlite3.Connection, *, listed: bool = False, only=None) -> list[dict]:
    """Applications with their posting's company, title and variant, newest first (§5). listed, for
    GET /api/applications, leaves out an unsent application whose posting is archived, unless its form was filled in
    his browser (issue 1011: he may have sent it); a sent one always shows.
    Each carries its notes, newest first and deleted ones left out, its status changes, newest first and undone ones left
    out, outside_said, the words for its page when it was sent with none (issue 2516), and
    outcome_since, the latest change's day when it is the current outcome, and outcome_undated (§5, build 6c); and its
    posting's triage_flags with triage_flags_said, the flags in words beside the review's verdict (issue 410). `only`,
    the one application of that id, or those of a list of ids (issue 1817), as the list gives them, their notes and
    changes read for them alone (issue 450)."""
    where = [f"NOT (a.submitted_at IS NULL AND {ARCHIVED} AND {BROWSER_FILLED} IS NULL)",
             "(a.submitted_at IS NOT NULL OR a.resume_path IS NOT NULL)"] if listed else []   # no HOLLOW one (issue 2516)
    among, given = "", ()
    if only is not None:
        among, asked = _ids_sql([only] if isinstance(only, int) else only)
        given = (asked,)
        where += [f"a.id IN {among}"]
    rows = conn.execute(f"""SELECT a.*, c.name AS company, p.title, p.variant, p.triage_flags FROM application a
                            LEFT JOIN posting p INDEXED BY posting_brief ON p.id = a.posting_id
                            LEFT JOIN company c ON c.id = p.company_id
                            {"WHERE " + " AND ".join(where) if where else ""} ORDER BY a.id DESC""", given)
    apps = [decode("application", r) for r in rows]
    notes, history = {}, {}                      # two queries for the whole list, never one per application (§5)
    mine = f" AND application_id IN {among}" if only is not None else ""
    for n in conn.execute(f"""SELECT id, application_id, text, created_at, edited_at FROM application_note
                              WHERE deleted_at IS NULL{mine} ORDER BY created_at DESC, id DESC""", given):
        notes.setdefault(n["application_id"], []).append({"id": n["id"], "text": n["text"], "created_at": n["created_at"],
                                                          "edited_at": n["edited_at"], "written_on": "application"})
    for h in conn.execute(f"""SELECT application_id, outcome, changed_at, created_at, note, logged_by FROM application_outcome
                              WHERE undone_at IS NULL{mine} ORDER BY changed_at DESC, id DESC""", given):
        history.setdefault(h["application_id"], []).append({k: h[k] for k in h.keys() if k != "application_id"})
    on_posting = posting_notes(conn, [a["posting_id"] for a in apps])   # one query: beside its own, never copied (issue 699)
    for a in apps:
        a["notes"] = notes.get(a["id"], [])
        a["posting_notes"] = [{**n, "written_on": "posting"} for n in on_posting.get(a["posting_id"], [])]
        a["note_count"] = len(a["posting_notes"])  # its posting's live notes, as every posting row carries (issue 699)
        a["outcome_history"] = changes = history.get(a["id"], [])
        a["outcome_since"] = changes[0]["changed_at"] if changes and changes[0]["outcome"] == a["outcome"] else None
        a["outcome_undated"] = outcome_undated(a["outcome"], changes)
        a["outside_said"] = outside_said(a)
        del a["sent_record"]                     # read by POST /api/applications/:id/unsent only, never part of the shape (issue 453)
        a["morning_call_said"] = plain.call_said(a["morning_call"])     # beside each code (issue 407)
        a["drop_reason_said"] = plain.drop_said(a["drop_reason"])
        a["triage_flags"] = flags = json.loads(a["triage_flags"]) if isinstance(a["triage_flags"], str) else []
        a["triage_flags_said"] = plain.flags_said(flags)   # beside the review's verdict (issue 410)
    return apps


# ── The Applications page, a page at a time (issue 1817, §5, §6; docs/console/applications.md) ──
# What a sent list is ordered by: a missing company or role last either way, ties newest sent first.
SENT_SORTS = {"sent": "submitted_at {dir}, id {dir}",
              "company": "name_order(company) IS NULL, name_order(company) {dir}, submitted_at DESC, id DESC",
              "title": "name_order(title) IS NULL, name_order(title) {dir}, submitted_at DESC, id DESC",
              "outcome": "CASE outcome " + " ".join(f"WHEN '{o}' THEN {i}" for i, o in enumerate(OUTCOMES))
                         + " END {dir}, submitted_at DESC, id DESC"}
# An unsent application that may be filled, by its stored columns; its submit view (apply.submit_view) says whether it
# is. Its two JSON reads are application_short's keys, word for word, so SQLite takes them from the index.
FILLED_MAYBE = ("a.submitted_at IS NULL AND (a.submit_mode = 'parked' OR json_extract(a.answers, '$.browser.token') IS NOT NULL"
                " OR json_type(a.answers, '$.unconfirmed') = 'object')")
_NAMED = """SELECT a.id, a.submitted_at, a.outcome, c.name AS company, p.title FROM application a INDEXED BY application_short
            LEFT JOIN posting p INDEXED BY posting_search ON p.id = a.posting_id
            LEFT JOIN company c ON c.id = p.company_id WHERE {where}"""
# The browser's order of names (localeCompare "en", base letters: case and accents aside), as the page sorted them
# itself: blanks, then these marks in this order, then digits, then letters.
_MARKS = {mark: chr(rank) for rank, same in enumerate(
    ("\t", "\n", "\v", "\f", "\r", " \u00a0", "_", "-", "–", "—", ",", ";", ":", "!", "¡", "?", "¿", ".", "·", "'‘’",
     '"“”„', "«", "»", "(", ")", "[", "]", "{", "}", "§", "¶", "@", "*", "/", "\\", "&", "#", "%", "•", "`", "´", "^",
     "¯", "¨", "¸", "°", "©", "®", "→", "+", "±", "÷", "×", "<", "=", ">", "¬", "|", "¦", "~", "−", "¤", "¢", "$", "£",
     "¥", "€"), 1) for mark in same}
_LETTERS = str.maketrans({"đ": "d", "ð": "d", "ø": "o", "ł": "l", "ħ": "h", "æ": "ae", "œ": "oe"})


def name_order(name: str | None) -> str | None:
    """A company's or a role's place in the browser's order of names, as text SQLite compares: equal for names that
    differ only by case or accents; None for a missing or blank one."""
    if not name or not name.strip():
        return None
    out = []
    for c in name.strip():
        if c in _MARKS:
            out.append(_MARKS[c])
            continue
        for x in unicodedata.normalize("NFKD", c).casefold().translate(_LETTERS):
            kind = unicodedata.category(x)
            if x in _MARKS:
                out.append(_MARKS[x])
            elif kind[0] == "N":
                out.append(chr(0x100 + int(unicodedata.numeric(x, 9))) if kind == "Nd" else chr(0x110))
            elif kind[0] == "L":
                out.append(chr(0x200 + ord(x)))
            elif kind[0] in "PSZ":
                out.append("\x7f")                    # a mark not listed: after the ones that are
    return "".join(out)


def applications_page(conn: sqlite3.Connection, *, page: int = 1, size: int = PAGE_SIZES[0], sort: str = "sent",
                      direction: str = "desc", outcome: str | None = None, q: str = "") -> dict:
    """Which applications GET /api/applications/page shows (issue 1817, §5), read from the indexes' short columns alone,
    never an application's row or its posting's: `sent`, the ids of the page in its order, of the sent applications whose
    company or role holds every word of `q`, case folded, at `outcome` when one is given; `total`, how many those are;
    `page`, the last one when a later one is asked, `pages` and `size`; `sent_total`, every sent application; `counts`,
    each outcome's over the rows the words find; and `filled`, the ids of the unsent ones the words find that may be
    filled (FILLED_MAYBE)."""
    words = q.lower().split()
    conn.create_function("name_order", 1, name_order, deterministic=True)
    conn.create_function("found", 2, lambda company, title: all(
        w in f"{company or ''} {title or ''}".lower() for w in words), deterministic=True)
    among = " WHERE found(company, title)" if words else ""
    sent = f"(SELECT * FROM ({_NAMED.format(where='a.submitted_at IS NOT NULL')}){among})"
    counts = dict.fromkeys(OUTCOMES, 0) | dict(
        tuple(r) for r in conn.execute(f"SELECT outcome, count(*) FROM {sent} GROUP BY outcome"))
    total = sum(counts.values()) if outcome is None else counts[outcome]
    pages = max(1, -(-total // size))
    at = min(page, pages)
    ids = [r[0] for r in conn.execute(
        f"SELECT id FROM {sent}{' WHERE outcome = ?' if outcome is not None else ''}"
        f" ORDER BY {SENT_SORTS[sort].format(dir=direction)} LIMIT ? OFFSET ?",
        (*([outcome] if outcome is not None else []), size, (at - 1) * size))]
    sent_total = conn.execute(                     # the index already read above, not a second one
        "SELECT count(*) FROM application INDEXED BY application_short WHERE submitted_at IS NOT NULL").fetchone()[0]
    filled = [r[0] for r in conn.execute(
        f"SELECT id FROM ({_NAMED.format(where=FILLED_MAYBE)}){among}")]
    return {"sent": ids, "total": total, "page": at, "pages": pages, "size": size, "sent_total": sent_total,
            "counts": counts, "filled": filled}


# ── One search across the console (issue 999, §5, §6): companies, applications and postings ──
SEARCH_LIMITS = {"companies": 5, "applications": 8, "postings": 10}   # each group's rows at most


def _like(word: str) -> str:
    """A word as a LIKE pattern found anywhere, its own %, _ and \\ taken literally (ESCAPE '\\')."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def search(conn: sqlite3.Connection, q: str) -> dict:
    """GET /api/search (issues 999 and 1916, §5): `groups`, everything the database holds that has the words, from the
    search index (search_index.groups); `indexing`, the sentence while the index's first fill has more to do; and the
    fields it has had since issue 999, the companies, applications and postings. In those every word of `q`, case folded
    as LIKE folds ASCII, is found in a company's name, an application's company, title, posting's texts, own texts or
    notes (his on the application and on its posting), one word in one of these and the next in another, or a posting's
    company, title or texts, all in its names or all in its texts. A name holds a word
    anywhere in it, a text as the index finds it (search_index.words). Every posting is searched, archived, skipped and
    blocked ones too; an application as the Applications list holds them (an unsent page of an archived posting left
    out). Each row says where its words were found: `matched` "name" when the company and title hold every word, else
    "text". Rows found by name come first; then companies with the most applications and postings, applications sent
    most recently, and postings newest first. A posting shown as an application is not shown again under postings. Each
    group holds at most SEARCH_LIMITS of its rows, and `more` says whether it had more. The postings' names
    are read from the index's trigrams, or, for a word under three characters, walked in `posting_search`, every
    posting's company and title and nothing else; the applications in `application_search`, never past a page's stored
    review (issue 1823); the texts are asked only for the rows the names left room for, and no description is read."""
    held = search_index.words(q)
    out = {"q": q, "companies": [], "applications": [], "postings": [],
           "more": {"companies": False, "applications": False, "postings": False},
           "indexing": search_index.INDEXING if search_index.filling(conn) else None, "groups": search_index.groups(conn, q)}
    if not held:
        return out
    pats, asked = [_like(w.typed) for w in held], [w.text for w in held]
    hay = "(IFNULL(c.name, '') || ' ' || IFNULL(p.title, ''))"
    named = " AND ".join(f"{hay} LIKE ? ESCAPE '\\'" for _ in pats)
    n = SEARCH_LIMITS["companies"]
    by_name = " AND ".join("c.name LIKE ? ESCAPE '\\'" for _ in pats)
    found = conn.execute(
        f"""SELECT c.id, c.name,
                   (SELECT count(*) FROM posting p WHERE p.company_id = c.id) AS postings,
                   (SELECT count(*) FROM application a JOIN posting p ON p.id = a.posting_id
                     WHERE p.company_id = c.id AND NOT (a.submitted_at IS NULL AND {ARCHIVED})
                       AND a.id NOT IN {HOLLOW}) AS applications
            FROM company c WHERE {by_name}
            ORDER BY applications DESC, postings DESC, c.name COLLATE NOCASE, c.id LIMIT ?""", [*pats, n + 1]).fetchall()
    out["companies"] = [dict(r) for r in found[:n]]
    out["more"]["companies"] = len(found) > n

    def applications(where: str, args: list, matched: str, room: int) -> list[dict]:
        return [{**dict(r), "matched": matched} for r in conn.execute(
            f"""SELECT a.id, a.posting_id, c.name AS company, p.title, a.submitted_at, a.submit_mode, a.outcome, a.review_score
                FROM application a INDEXED BY application_search JOIN posting p ON p.id = a.posting_id
                LEFT JOIN company c ON c.id = p.company_id
                WHERE NOT (a.submitted_at IS NULL AND {ARCHIVED}) AND a.id NOT IN {HOLLOW} AND {where}
                ORDER BY a.submitted_at IS NULL, a.submitted_at DESC, a.id DESC LIMIT ?""", [*args, room])]
    n = SEARCH_LIMITS["applications"]
    rows = applications(named, pats, "name", n + 1)
    if len(rows) <= n:                               # the texts, only for the rows the names left room for
        texts, args = [], []                         # each word by itself: one in the posting's, another in a note
        by_text = "SELECT rowid - ? FROM search_text WHERE search_text MATCH ? AND rowid BETWEEN ? AND ?"
        for pat, word in zip(pats, asked):
            if not word:                             # a mark alone, which no text is asked for
                continue
            either = [f"{hay} LIKE ? ESCAPE '\\'"]
            args.append(pat)
            for kind, ids in (("posting", "p.id IN ({})"), ("application", "a.id IN ({})"),
                              ("application_note", "a.id IN (SELECT application_id FROM application_note WHERE id IN ({}))"),
                              ("posting_note", "p.id IN (SELECT posting_id FROM posting_note WHERE id IN ({}))")):
                first, last = search_index.among(kind)
                either.append(ids.format(by_text))
                args += [first, word, first, last]
            texts.append(f"({' OR '.join(either)})")
        if texts:
            rows += applications(f"NOT ({named}) AND {' AND '.join(texts)}", [*pats, *args], "text", n + 1 - len(rows))
    out["applications"] = rows[:n]
    out["more"]["applications"] = len(rows) > n
    shown = json.dumps([a["posting_id"] for a in out["applications"]])
    n = SEARCH_LIMITS["postings"]
    columns = ("p.id, c.name AS company, p.title, p.location, p.triage_verdict AS verdict, p.state,"
               " p.archived_at IS NOT NULL AS archived")
    first, last = search_index.among("posting")
    if all(w.name for w in held):                    # a word of three characters or more is in the names' trigrams
        ids = [r[0] for r in conn.execute(
            """SELECT rowid - ? FROM search_name WHERE search_name MATCH ? AND rowid BETWEEN ? AND ?
               AND rowid - ? NOT IN (SELECT value FROM json_each(?)) ORDER BY rowid DESC LIMIT ?""",
            (first, " AND ".join(w.name for w in held), first, last, first, shown, n + 1))]
    else:
        ids = [r[0] for r in conn.execute(
            "SELECT p.id FROM posting p INDEXED BY posting_search LEFT JOIN company c ON c.id = p.company_id"
            f" WHERE p.id NOT IN (SELECT value FROM json_each(?)) AND {named} ORDER BY p.id DESC LIMIT ?", [shown, *pats, n + 1])]
    rows = [{**dict(r), "matched": "name"} for r in conn.execute(
        f"""SELECT {columns} FROM posting p LEFT JOIN company c ON c.id = p.company_id
            WHERE p.id IN (SELECT value FROM json_each(?)) ORDER BY p.id DESC""", (json.dumps(ids),))]
    if len(rows) <= n and any(asked):
        rows += [{**dict(r), "matched": "text"} for r in conn.execute(
            f"""SELECT {columns} FROM search_text s CROSS JOIN posting p ON p.id = s.rowid - ? LEFT JOIN company c ON c.id = p.company_id
                WHERE s.search_text MATCH ? AND s.rowid BETWEEN ? AND ? AND p.id NOT IN (SELECT value FROM json_each(?))
                AND p.id NOT IN (SELECT value FROM json_each(?)) ORDER BY s.rowid DESC LIMIT ?""",
            [first, " AND ".join(w for w in asked if w), first, last, shown, json.dumps(ids), n + 1 - len(rows)])]
    for r in rows:
        r["archived"] = bool(r["archived"])
    out["postings"] = rows[:n]
    out["more"]["postings"] = len(rows) > n
    return out


# ── The funnel (#155, §5, §6): postings added, triaged, tailored, sent and answered, by week and split ──
FUNNEL_STAGES = ("added", "triaged", "tailored", "sent", "answered")
FUNNEL_SPLITS = ("verdict", "variant", "source", "site")
ANSWERS_PER = 50                                     # answers per 50 applications (#155's pass rule)


def _local(stamp: str | None) -> dt.date | None:
    """A §1 UTC timestamp's local day, or None: a hand-sent day's noon reads as that day. The funnel
    reads it; the API's date rules read pacific_day (§5)."""
    if not stamp:
        return None
    return dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).astimezone().date()


def pacific_day(stamp: str | None) -> dt.date | None:
    """A §1 UTC timestamp's day on his clock, Pacific, as the consoles show it, or None: what the sent and outcome date
    rules compare (issue 2516, §5)."""
    if not stamp:
        return None
    return dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).astimezone(plain.PACIFIC).date()


def _site(url: str | None, apply_url: str | None, company_ats: str | None) -> str:
    """Where a posting is applied to: the ATS its form link, else its own link, names (ats.recognize), else its company's
    board's ATS, else other (#155)."""
    from jobagent import ats                         # httpx and the adapters stay out of every other read
    for link in (apply_url, url):
        if link and (found := ats.recognize(link)):
            return found[0]
    return company_ats or "other"


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _stage_row(items: list[dict], added: int, triaged: int) -> dict:
    """One funnel row over `added` postings, `triaged` of them, `items` those with a page: each stage's count, the
    answers per 50 sent, the median days from first seen to sent, each outcome of the sent pages and each morning call."""
    sent = [i for i in items if i["sent"]]
    days = [i["days_to_send"] for i in sent if i["days_to_send"] is not None]
    answered = sum(1 for i in items if i["answered"])
    calls = {c: 0 for c in (*MORNING_CALLS, "none")}
    outcomes = {o: 0 for o in OUTCOMES}
    for i in items:
        for page in i["pages"]:
            calls[page["call"]] += 1
            if page["sent"]:
                outcomes[page["outcome"]] += 1
    return {"added": added, "triaged": triaged, "tailored": len(items), "sent": len(sent), "answered": answered,
            "answers_per_50": round(answered * ANSWERS_PER / len(sent), 1) if sent else None,
            "days_to_send": round(statistics.median(days), 1) if days else None,
            "outcomes": outcomes, "calls": calls}


def page_call(app: dict) -> str:
    """A page's call as the funnel counts it (#155): a sent call only on a sent page and dropped only on an unsent one;
    anything else, no call yet included, is none."""
    call = app["morning_call"]
    if app["submitted_at"]:
        return call if call in SENT_CALLS else "none"
    return call if call == "dropped" else "none"


STATS_SOURCES = ("all", "poller", "you")              # GET /api/stats/kinds' source filter (issue 193, §5)
STATS_VERDICTS = ("apply", "consider", "skip")       # a model's verdicts, as Stats counts them
# Gate 1's skips, by rule, in plain words (issue 193, §6), in gate.RULE_ORDER, citizenship Jev's alone (issue 598); the
# hard stop is a block, counted on its own.
GATE_1_SKIP_LABELS = {"citizenship": "citizenship or permanent residency", "outside_us": "outside the US",
                      "short_term": "short-term or contract", "off_target": "off-target title", "not_engineering": "no engineering work",
                      "off_field": "outside your field"}


def role_stats(conn: sqlite3.Connection, source: str = "all") -> dict:
    """GET /api/stats/kinds (issue 193, §5), the Stats view's counts: every posting not archived and no copy (db.LIVE, so a
    group counts once, issue 232), counted by kind, all computed now and nothing stored.
    `source` all, poller (a poll or a discovery) or you. Each kind's row: `untriaged` by triage group, the postings
    Triage all would take (untriaged with no triage pending); `triaged`, the model's verdicts; `gate_1`, gate 1's skips
    by rule, and `fields`, its field skips by family, in the field table's order, only those with any; `blocked`;
    `tailored`, with a page; `sent`, with a page sent; `postings`, all of the kind's. `total` sums every kind."""
    from jobagent.agents import triage               # the field table's labels; triage imports db, so here, on use
    families = {spec["label"]: family for family, spec in triage.OFF_FIELD.items()}
    where = {"all": "", "poller": f" AND p.source IN {_in(POLLER_SOURCES)}", "you": f" AND p.source NOT IN {_in(POLLER_SOURCES)}"}[source]
    rows = conn.execute(
        f"""SELECT *, COUNT(*) AS n FROM (SELECT p.role_kind, p.role_group, p.triage_verdict, (p.triage_model IS NOT NULL) AS read, {_GATE_1_RULE} AS rule,
                   ({UNTRIAGED_SQL}) AND pt.posting_id IS NULL AND NOT {UNFILLED_SQL} AS ready,
                   IFNULL(pa.tailored, 0) AS tailored, IFNULL(pa.sent, 0) AS sent
            FROM posting p INDEXED BY posting_kinds LEFT JOIN ({_PENDING_TRIAGE}) pt ON pt.posting_id = p.id
            LEFT JOIN (SELECT posting_id, MAX(resume_path IS NOT NULL) AS tailored, MAX(submitted_at IS NOT NULL) AS sent
                       FROM application INDEXED BY application_pages GROUP BY posting_id) pa
                   ON pa.posting_id = p.id                             -- read once, not per posting (issue 309)
            WHERE {LIVE}{where} {_APART})
            GROUP BY 1, 2, 3, 4, 5, 6, 7, 8""").fetchall()             # counted in SQL, over posting_kinds alone (issue 1828)

    def blank(key, label):
        return {"key": key, "label": label, "postings": 0, "untriaged": dict.fromkeys(roles.TRIAGE_ORDER[1:], 0),
                "triaged": dict.fromkeys(STATS_VERDICTS, 0), "gate_1": dict.fromkeys(GATE_1_SKIP_LABELS, 0),
                "fields": {}, "blocked": 0, "tailored": 0, "sent": 0}

    kinds = {k: blank(k, spec["label"]) for k, spec in roles.ROLE_KINDS.items()}
    total = blank("all", "All kinds")
    for r in rows:
        n = r["n"]
        for row in (kinds[r["role_kind"] or "other"], total):
            row["postings"] += n
            row["tailored"] += n * r["tailored"]
            row["sent"] += n * r["sent"]
            if r["ready"]:
                row["untriaged"][r["role_group"] or "other"] += n
            elif r["triage_verdict"] == "blocked":
                row["blocked"] += n
            elif r["read"] and r["triage_verdict"] in STATS_VERDICTS:
                row["triaged"][r["triage_verdict"]] += n
            elif r["rule"] is not None:                      # a gate 1 skip (_GATE_1_RULE)
                rule, _, label = r["rule"].partition(":")
                row["gate_1"][rule] += n
                if (family := families.get(label)) is not None:
                    row["fields"][family] = row["fields"].get(family, 0) + n
    order = list(triage.OFF_FIELD)
    for row in (*kinds.values(), total):
        row["fields"] = [{"key": f, "label": triage.OFF_FIELD[f]["label"], "postings": row["fields"][f]}
                         for f in sorted(row["fields"], key=order.index)]
    return {"source": source,
            "groups": [{"key": g, "label": roles.ORDER_LABELS[g]} for g in roles.TRIAGE_ORDER[1:]],
            "verdicts": list(STATS_VERDICTS),
            "rules": [{"key": k, "label": label} for k, label in GATE_1_SKIP_LABELS.items()],
            "kinds": list(kinds.values()), "total": total}


def funnel(conn: sqlite3.Connection) -> dict:
    """GET /api/funnel (#155, §5): every posting not archived, and every one with a sent page, through the five stages.
    added at first_seen; triaged at triage_at; tailored once a page (an application with a résumé) exists, on the day its
    first tailor job finished, else the day it was sent, else undated; sent at its first submitted_at; answered once a
    sent page's outcome is past pending, on the first such change's day, undated when none is recorded. `weeks` counts
    each stage in the local week (Monday first) it happened, newest first; `splits` counts the postings by verdict,
    variant, source and site; `headline` holds the three numbers the pass rule asks for; `calls` each page's call and
    the reasons of the dropped; `outcomes` each sent page's outcome. No model call. SQL counts the postings, over
    posting_funnel alone, by what they split on and the weeks they were added and triaged; only one with a page is read
    itself (issue 1828)."""
    counts = (f"(({LIVE}) OR p.id IN (SELECT posting_id FROM application INDEXED BY application_sent"
              " WHERE submitted_at IS NOT NULL))")
    shown = ("IFNULL(NULLIF(p.triage_verdict, ''), 'untriaged') AS verdict, IFNULL(NULLIF(p.variant, ''), 'none') AS variant,"
             f" p.source, {_PLACE} AS place")
    groups = [dict(r) for r in conn.execute(         # a group counts once, its lead (issue 194); a week by its Monday
        f"""SELECT *, COUNT(*) AS n FROM (SELECT {shown}, (p.triage_at IS NOT NULL) AS read, date(p.first_seen, 'localtime', '-6 days', 'weekday 1') AS added_week,
                   date(p.triage_at, 'localtime', '-6 days', 'weekday 1') AS triaged_week
            FROM posting p INDEXED BY posting_funnel WHERE {counts} {_APART}) GROUP BY 1, 2, 3, 4, 5, 6, 7""")]
    apps: dict[int, list[dict]] = {}
    for r in conn.execute(
            """SELECT a.id, a.posting_id, a.submitted_at, a.outcome, a.morning_call, a.drop_reason,
                      (SELECT MIN(o.changed_at) FROM application_outcome o
                       WHERE o.application_id = a.id AND o.outcome != 'pending' AND o.undone_at IS NULL) AS answered_at
               FROM application a INDEXED BY application_pages WHERE (a.resume_path IS NOT NULL) = 1"""):
        apps.setdefault(r["posting_id"], []).append(dict(r))
    tailored_at = {r[0]: r[1] for r in conn.execute(
        f"""SELECT posting_id, MIN(finished_at) FROM (SELECT payload ->> '$.posting_id' AS posting_id, finished_at
              FROM job INDEXED BY job_tailored WHERE kind = 'tailor_resume' AND state = 'done' {_APART}) GROUP BY 1""")}
    with_pages, given = _ids_sql([pid for pid in apps if pid is not None])
    postings = [dict(r) for r in conn.execute(
        f"""SELECT p.id, p.first_seen, {shown} FROM posting p INDEXED BY posting_funnel
            WHERE p.id IN {with_pages} AND {counts}""", (given,))]
    links = {place: json.loads(place) for g in groups if (place := g["place"]).startswith("[")}   # SQL couldn't tell (_place_sql)
    among, given = _ids_sql({company for *_, company in links.values() if company is not None})
    boards = dict(conn.execute(f"SELECT id, ats FROM company WHERE id IN {among}", (given,)).fetchall())
    sites = {place: _site(url, apply_url, boards.get(company)) for place, (apply_url, url, company) in links.items()}
    weeks: dict[dt.date, dict] = {}

    def happened(stage: str, day: dt.date | None, n: int = 1) -> dict | None:
        if day is None:
            return None
        week = weeks.setdefault(day - dt.timedelta(days=day.weekday()), {s: 0 for s in FUNNEL_STAGES} | {"_days": []})
        week[stage] += n
        return week

    for g in groups:
        g["site"] = sites.get(g["place"], g["place"])
        for stage in ("added", "triaged"):
            happened(stage, dt.date.fromisoformat(monday) if (monday := g[f"{stage}_week"]) else None, g["n"])
    items = []                                       # the postings with a page: every other counts only as added and triaged
    for p in postings:
        pages = apps[p["id"]]
        sent = sorted(a["submitted_at"] for a in pages if a["submitted_at"])
        answered = [a for a in pages if a["submitted_at"] and a["outcome"] != "pending"]
        answer_days = sorted(a["answered_at"] for a in answered if a["answered_at"])
        first, sent_on = _local(p["first_seen"]), _local(sent[0]) if sent else None
        days = (sent_on - first).days if sent_on and first else None
        items.append({**{s: p[s] for s in ("verdict", "variant", "source")}, "site": sites.get(p["place"], p["place"]),
                      "tailored": True, "sent": bool(sent), "answered": bool(answered), "days_to_send": days,
                      "pages": [{"call": page_call(a), "sent": bool(a["submitted_at"]), "outcome": a["outcome"],
                                 "reason": a["drop_reason"]} for a in pages]})
        happened("tailored", _local(tailored_at.get(p["id"]) or (sent[0] if sent else None)))
        week = happened("sent", sent_on)
        if week is not None and days is not None:
            week["_days"].append(days)
        happened("answered", _local(answer_days[0] if answer_days else None))
    week_rows = [{"week": monday.isoformat(), **{s: w[s] for s in FUNNEL_STAGES},
                  "days_to_send": round(statistics.median(w["_days"]), 1) if w["_days"] else None}
                 for monday, w in sorted(weeks.items(), reverse=True)]

    def counted(mine: list[dict], paged: list[dict]) -> dict:
        return _stage_row(paged, sum(g["n"] for g in mine), sum(g["n"] for g in mine if g["read"]))

    splits = {}
    for split in FUNNEL_SPLITS:
        keys = sorted({g[split] for g in groups})
        splits[split] = sorted(({"key": k, **counted([g for g in groups if g[split] == k], [i for i in items if i[split] == k])}
                                for k in keys), key=lambda r: (-r["added"], r["key"]))
    total = counted(groups, items)
    pages = [page for i in items for page in i["pages"]]
    called = [page for page in pages if page["sent"] and page["call"] != "none"]
    changed = sum(1 for page in called if page["call"] in ("review_fix", "own_change"))
    review_fixed = sum(1 for page in called if page["call"] == "review_fix")
    consider = [i for i in items if i["verdict"] == "consider" and i["tailored"]]
    consider_sent = sum(1 for i in consider if i["sent"])
    reasons = {r: sum(1 for page in pages if page["call"] == "dropped" and page["reason"] == r) for r in DROP_REASONS}
    return {
        "total": total,
        "headline": {
            "consider": {"tailored": len(consider), "sent": consider_sent, "share": _share(consider_sent, len(consider))},
            "changed": {"called": len(called), "changed": changed, "review_fix": review_fixed,
                        "share": _share(changed, len(called)), "review_share": _share(review_fixed, len(called)),
                        "uncalled": sum(1 for page in pages if page["sent"] and page["call"] == "none")},
            "answers": {"sent": total["sent"], "answered": total["answered"], "per_50": total["answers_per_50"]}},
        "weeks": week_rows, "splits": splits,
        "calls": {**total["calls"], "reasons": reasons,
                  "reasons_said": {r: plain.drop_said(r) for r in DROP_REASONS}},       # every reason's words (issue 407)
        "calls_said": {c: plain.call_said(c) for c in MORNING_CALLS}, "outcomes": total["outcomes"]}
