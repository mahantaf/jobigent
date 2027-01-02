"""
The HTTP API over the job table, the classic console it serves at /, and Proof, the new interface, at /next/.
Implements docs/architecture.md §5 (the routes steps 6 and 6b build, step 9 part three's browser routes (§2.7), and the
Host and Content-Type checks of step 7), §6 (Proof's files and GET /api/meta, issue 330; the contract's models on the
routes Proof reads, from contract.py, issue 406), the Priority paragraph of §2.1, and §8's keeper, which it starts and
stops (issue 1815).

Every route opens its own connection and closes it before returning, inside
the route: FastAPI may run a sync dependency's setup, the route and its
teardown on different threadpool threads, and sqlite3 refuses a connection
used on a thread other than the one that opened it. Everything that does work
is POST -> {job_id}; the worker runs it, but for finding a posting's Greenhouse form, which the
Apply modal waits on (#70). A pasted job description is written
here, as an override is, since there is nothing to fetch, and its triage is
enqueued for the worker (§5).

The API is always running under launchd or systemd (§8), so before routing it answers
only a Host of 127.0.0.1 or localhost, or on the server the one tailnet name its
unit sets in JOBAGENT_CONSOLE_HOST, which closes DNS rebinding, and takes a
POST or PATCH only with a JSON Content-Type, which no other website can send
without a CORS preflight that fails (§5).
"""

import asyncio
import datetime as dt
import difflib
import functools
import hashlib
import inspect
import json
import os
import re
import secrets
import signal
import sys
import threading
import time
import traceback
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

from fastapi import Body as FastBody
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Match
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, model_validator

from jobagent import ats, contract, db, gate, jobs, keeper, llm, roles, search_index, settings, worker
from jobagent.ats import greenhouse_form as gh_form
from jobagent.agents import discover, triage
from jobagent.verify import plain

CONSOLE_PATH = db.ROOT / "static" / "console.html"
UI_DIST = db.ROOT / "ui" / "dist"                   # Proof's build, served at /next/ (§6, issue 330)
UI_TYPES = {".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml",
            ".png": "image/png", ".woff2": "font/woff2", ".webmanifest": "application/manifest+json"}   # any other: 404
NO_CACHE = {"Cache-Control": "no-cache"}            # index.html and everything outside assets/: asked again each load
# What is sent as it is: pictures and fonts, compressed already, and a PDF, which its viewer reads in ranges (§5).
AS_IS = (*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/pdf", "application/octet-stream")
IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}   # assets/: named by their content
# The routes that may call a model in the API's own process, "METHOD /path" as declared (§6, Proof, The routes that
# call a model; issue 405). One does: Fill this form's answers ask Jev for its read of the form and what its
# self-identification and legal options mean (issue 1801), under report and decide, and go on as with no read when the
# call fails (issue 554). Each route that tailors, reviews, drafts or triages queues a job.
# llm.call and llm.decide refuse inside a request whose route isn't here (llm.refuse_in_request).
MODEL_ROUTES: frozenset[str] = frozenset({"POST /api/applications/{application_id}/answers"})
UI_BUILD_MISSING = "The new interface isn't built here, so /next/ shows the classic console"
UI_BUILD_MISSING_ALONE = "The new interface isn't built here, so /next/ shows how to build it"   # no classic console
UI_NOT_BUILT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>The interface isn't built</title></head>
<body><h1>The interface isn't built</h1>
<p>In this checkout, run these two commands, then reload this page:</p>
<pre>npm --prefix ui ci
npm --prefix ui run build</pre></body></html>
"""                                                  # /next/ with no build and no classic console (§6; issue 2573)
UI_BUILD_HOW = ("The runner builds it on the next update. To build it by hand, in this checkout: "
                "`npm --prefix ui ci`, then `npm --prefix ui run build`.")
# The backup's copy off the server (issue 942; docs/server.md, Backup and restore): scripts/backup-db.sh writes one line
# to drive-status in the backups folder beside the checkouts, "<UTC time> ok", "paused" or "failed: <reason>".
BACKUP_STATUS = "drive-status"
BACKUP_STATUS_LINE = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) failed: (.+)")
BACKUP_FAILED = "The backup's copy off the server failed: {reason}"
BACKUP_FAILED_HOW = ("The copies on the server are kept, but none reached Google Drive, so a lost server disk would lose "
                     "everything since the last copy there. Its journal says more: `journalctl --user -u jobagent-backup`. "
                     "It clears once a copy lands.")
TAILORABLE = ("triaged", "queued", "tailored")       # POST /api/tailor's states (§5); a re-tailor comes from tailored
RESUME_ROOT: Path | None = None                      # tests point this elsewhere; the PDF route serves only under it
FORM_SHOTS = db.ROOT / "out" / "forms"               # apply.SHOTS: the fills' screenshots, the one folder the job route serves
SHOT_NAME = r"{job}-(filled|parked|failed|confirmation|closed|timed_out)\.png"   # apply.SHOT_STATES
CONSOLE_PRIORITY = jobs.CONSOLE_PRIORITY             # work started here runs before the background backlog (§2.1)
# POST /api/ingest's refusals (§5), each saying what to do instead.
NOTHING = "Paste a link, a job description, or both."
# Every board a posting's link is read from (ats.BOARDS), by the name its message gives it (issues 430, 432, 434).
BOARD_NAMES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "ycombinator": "YC",
               "eightfold": "Eightfold", "amazon": "Amazon", "google": "Google", "apple": "Apple", "meta": "Meta",
               "workday": "Workday", "ibm": "IBM", "shopify": "Shopify", "salesforce": "Salesforce", "snap": "Snap",
               "successfactors": "SuccessFactors", "talentbrew": "TalentBrew", "oraclecloud": "Oracle",
               "phenom": "Phenom"}
LINK_ALONE = (f"A {', '.join(list(BOARD_NAMES.values())[:-1])} or {list(BOARD_NAMES.values())[-1]} posting is read "
              "from its board: send the link alone.")
BOARD = "That link is a company's job board, not one posting: use Add company to follow it."
LINKEDIN = "LinkedIn can't be read: paste the job description too, or use the company's link behind Apply."
OTHER_SITE = "This site can't be read: paste the job description too."
TOO_SHORT = "Paste the whole posting, qualifications included."
TOO_LONG = "Paste the posting without the page around it."
DUPLICATE = "A posting with this company and title is already in your postings."
NO_NIGHT = "No nightly budget is set, so nothing runs overnight. Choose Now."   # POST /api/ingest with when: tonight (§5)
NIGHTLY_OFF = "Nightly is off. Turn it on, or choose Now."   # POST /api/ingest's Tonight while the switch is off (#67, §5)
NO_NIGHT_BUDGET = "Set a budget for the night first."  # PUT /api/nightly turning the switch on with no budget (#67, §5)
SAME_HOURS = "The night must end at another time than it starts."   # PUT /api/nightly with start equal to end (#67, §5)
CLOCK = r"([01][0-9]|2[0-3]):[0-5][0-9]"             # a night's local time, HH:MM on a 24-hour clock (#67, §5)
JD_LENGTH = (200, 30_000)                            # characters of a pasted jd_text, after ats.clean (§5)
HOSTS = ("127.0.0.1", "localhost")                  # any port, any case; anything else is a 400 (§5)
CONSOLE_HOST_ENV = "JOBAGENT_CONSOLE_HOST"           # the server's tailnet name, set by its API unit (§5, §8)


def hosts() -> tuple[str, ...]:
    """HOSTS, and on the server the one tailnet name its API unit sets, so tailscale serve's console answers (§5, §8)."""
    extra = os.environ.get(CONSOLE_HOST_ENV, "").strip().lower()
    return HOSTS + ((extra,) if extra else ())
JSON_METHODS = ("POST", "PATCH", "PUT")              # these need Content-Type application/json, or 415 (§5)
NOT_A_URL = "url must start with http:// or https://; a company name goes to POST /api/companies (§5)"


def http_url(text: str) -> bool:
    """An http:// or https:// URL, the scheme in any case (§5)."""
    return text.strip().lower().startswith(("http://", "https://"))


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")        # an unknown key is a 422, never ignored (§5)


WAITED = "/api/waited"                               # Proof's slow waits, a line each (§5, The waits log; issue 1923)
WAITED_PAGES = ("tonight", "postings", "posting", "applications", "workspace", "insights", "activity", "notifications",
                "you", "settings", "search")         # `posting`, its drawer; `search`, Search and jump
WAITED_MOST = 600_000                                # milliseconds: Proof sends none longer


class WaitedIn(Body):
    """One wait of the user's over a second, as Proof timed it (issue 1923): names from two lists and numbers alone, so it can
    hold no word the user typed, no address and no id."""
    page: Literal[WAITED_PAGES]
    kind: Literal["open", "search"]
    ms: int = Field(gt=1000, le=WAITED_MOST, strict=True)
    server_ms: int = Field(ge=0, le=WAITED_MOST, strict=True)
    download_ms: int = Field(ge=0, le=WAITED_MOST, strict=True)
    rest_ms: int = Field(ge=0, le=WAITED_MOST, strict=True)
    bytes: int = Field(ge=0, le=10**10, strict=True)


class QuoteIn(Body):
    """{low, high}: the range a paid button showed, in dollars, which the job it enqueues keeps (issue 410, §5)."""
    low: float = Field(ge=0, strict=True, allow_inf_nan=False)
    high: float = Field(ge=0, strict=True, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered(self):
        if self.low > self.high:
            raise ValueError("a quote's low is at most its high")
        return self


class Quoted(Body):
    """A paid route's body, or its only part: `quoted`, optional, the range the user was shown (issue 410, §5)."""
    quoted: QuoteIn | None = None


class Paid(Quoted):
    """The body of a route whose job's calls may wait for a batch (§2.1, Batches, day and night; §5; issue 2077): `now`,
    optional, true for at once at the full price, that job and what it leads to; else policy.day_batch decides."""
    now: StrictBool | None = None


class ResearchIn(Body):
    """POST /api/companies/:id/research (issue 710, §5): `site`, optional, the company's site when none is known, an
    http:// or https:// link whose host becomes company.domain."""
    site: str | None = None

    @model_validator(mode="after")
    def linked(self):
        if self.site is not None and self.site.strip() and not (http_url(self.site) and urlsplit(self.site.strip()).hostname):
            raise ValueError("site must be a link starting with http:// or https://")
        return self


class PasteIn(Body):
    """POST /api/companies/:id/research/paste (issue 710, §5): the site's text as the user copied it, and its address."""
    text: str
    url: str | None = None

    @model_validator(mode="after")
    def given(self):
        if not self.text.strip():
            raise ValueError("text is required")
        if self.url is not None and self.url.strip() and not http_url(self.url):
            raise ValueError("url must start with http:// or https://")
        return self


class CompanyIn(Body):
    name: str
    url: str | None = None

    @model_validator(mode="after")
    def named(self):
        if not self.name.strip():
            raise ValueError("name is required")
        if self.url is not None and self.url.strip() and not http_url(self.url):
            raise ValueError("url must start with http:// or https://")
        return self


class IngestIn(Paid):
    url: str | None = None
    jd_text: str | None = None
    company_name: str | None = None
    title: str | None = None
    location: str | None = None
    allow_duplicate: StrictBool | None = None
    # absent is now; auto, the extension's (§2.1, Overnight; §5, #169); untriaged, the ops runner's: no triage at all (issue 1708)
    when: Literal["now", "tonight", "auto", "untriaged"] | None = None
    confirm: Literal["triage_posting"] | None = None  # you said yes to the paid triage the add starts (#32, fix round 1)


class DescriptionIn(Body):
    """{jd_text, title?, company_name?, location?}: a saved link's description, pasted by the user (issue 1705, §5)."""
    jd_text: str
    title: str | None = None
    company_name: str | None = None
    location: str | None = None


class PostingLinkIn(Body):
    """{url}: a pasted posting's own link (issue 1705, §5)."""
    url: str


class PostingIn(Body):
    """{posting_id}: the posting a route acts on."""
    posting_id: StrictInt


class ReviewIn(PostingIn, Paid):
    """{posting_id, fixes_only?}: POST /api/review reviews that posting's unsent application (§5); `fixes_only` asks only
    the fixes of a review that skipped them, Revise's Ask for fixes (issue #153)."""
    fixes_only: StrictBool = False


class ReviseIn(PostingIn, Paid):
    """{posting_id, fixes?, change?, replace_waiting?}: the fixes you ticked, as GET /api/applications/:id/fixes gave
    them, your own change in words (issue #37), and the id of the waiting revise job whose page you confirmed
    replacing (§2.6, §5)."""
    fixes: list[dict] | None = None
    change: StrictStr | None = None
    replace_waiting: StrictInt | None = None


def pacific_today() -> dt.date:
    """Today on the user's clock, Pacific, which the sent and outcome days are read on (issue 2516, §5)."""
    return dt.datetime.now(plain.PACIFIC).date()


def check_day(value: str) -> None:
    """The one day rule (§5): YYYY-MM-DD, a real day, not after today, Pacific (issue 2516). Record as sent, a status change and a
    corrected sent date all take it."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        raise ValueError("date must be a real day, YYYY-MM-DD") from None
    if day > pacific_today():
        raise ValueError("date can't be after today")


class SentIn(Body):
    """{date}: the day you sent an application by hand, or its correction, YYYY-MM-DD, not after today (§5)."""
    date: StrictStr

    @model_validator(mode="after")
    def a_day(self):
        check_day(self.date)
        return self


OUTCOME_NOTE_LIMIT = 300                             # characters in an outcome's note (issue 2516, §5)


def outcome_note(text: str | None) -> str | None:
    """An outcome's note, trimmed, None as it is; past OUTCOME_NOTE_LIMIT characters a ValueError (§5)."""
    text = None if text is None else text.strip()
    if text is not None and len(text) > OUTCOME_NOTE_LIMIT:
        raise ValueError(f"a note on an outcome is at most {OUTCOME_NOTE_LIMIT} characters")
    return text


class OutcomeIn(Body):
    """{outcome, date?, note?, logged_by?}: one of §1's five; the day it changed, today when absent; a short note, trimmed,
    at most OUTCOME_NOTE_LIMIT characters, an empty one none; and who records it, the console unless it says (§5)."""
    outcome: Literal[db.OUTCOMES]
    date: StrictStr | None = None
    note: StrictStr | None = None
    logged_by: Literal[db.LOGGED_BY] = "console"

    @model_validator(mode="after")
    def a_day(self):
        if self.date is not None:
            check_day(self.date)
        self.note = outcome_note(self.note)
        return self


class AppliedIn(SentIn):
    """{date, via?}: a send recorded on a posting, the day as Record as sent takes it, and how it went, direct or by a
    referral, when the user says (issue 2516, §5)."""
    via: Literal[db.SENT_VIA] | None = None


JobId = Annotated[StrictInt, Field(ge=1, le=2**63 - 1)]   # a posting's id, as SQLite holds one


class RejectionIn(SentIn):
    """{job_id, date, note?}: the connector's log_rejection (issue 2517, §5), the day and the note as an outcome takes them."""
    job_id: JobId
    note: StrictStr | None = None

    @model_validator(mode="after")
    def a_note(self):
        self.note = outcome_note(self.note)
        return self


class ConnectorAppliedIn(Body):
    """{job_id, date?, via?}: the connector's log_applied (issue 2517, §5), the day and how it went as a send takes them."""
    job_id: JobId
    date: StrictStr | None = None
    via: Literal[db.SENT_VIA] | None = None

    @model_validator(mode="after")
    def a_day(self):
        if self.date is not None:
            check_day(self.date)
        return self


NOTE_LIMIT = 4000                                    # characters in one note (§5)


class NoteIn(Body):
    """{text}: a note in your own words, trimmed, not empty, at most NOTE_LIMIT characters (§5)."""
    text: StrictStr

    @model_validator(mode="after")
    def some_text(self):
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("a note needs some text")
        if len(self.text) > NOTE_LIMIT:
            raise ValueError(f"a note is at most {NOTE_LIMIT} characters")
        return self


class CallIn(Body):
    """{call, reason?, note?}: the morning call on a page (#155, §5): one of db.MORNING_CALLS, or null to clear it; a
    dropped page's reason, one of db.DROP_REASONS, and its optional note, trimmed, at most NOTE_LIMIT characters, an
    empty one read as none. A reason or a note with any other call is a 422."""
    call: Literal[db.MORNING_CALLS] | None
    reason: Literal[db.DROP_REASONS] | None = None
    note: StrictStr | None = None

    @model_validator(mode="after")
    def drop_fields(self):
        self.note = (self.note or "").strip() or None
        if self.call == "dropped" and self.reason is None:
            raise ValueError("a dropped page needs a reason")
        if self.call != "dropped" and (self.reason is not None or self.note is not None):
            raise ValueError("only a dropped page takes a reason or a note")
        if self.note is not None and len(self.note) > NOTE_LIMIT:
            raise ValueError(f"a note is at most {NOTE_LIMIT} characters")
        return self


class TailorIn(Paid):
    """{posting_id, variant?} or a paste, {jd_text, company_name, title, location?, variant?} (§5)."""
    posting_id: StrictInt | None = None
    variant: Literal["A", "B", "C", "D", "E"] | None = None
    jd_text: str | None = None
    company_name: str | None = None
    title: str | None = None
    location: str | None = None

    @model_validator(mode="after")
    def one_form(self):
        pasted = [self.jd_text, self.company_name, self.title, self.location]
        if self.posting_id is None and self.jd_text is None:
            raise ValueError("give a posting_id or a jd_text")
        if self.posting_id is not None and any(v is not None for v in pasted):
            raise ValueError("a posting_id takes only a variant beside it")
        return self


class ViewportIn(Body):
    """The live panel's size in CSS pixels, which the server's page opens at (§2.7, §5)."""
    width: StrictInt
    height: StrictInt

    @model_validator(mode="after")
    def in_bounds(self):
        from jobagent.agents import apply as apply_agent
        if not (1 <= self.width <= apply_agent.LIVE_MAX_WIDTH and 1 <= self.height <= apply_agent.LIVE_MAX_HEIGHT):
            raise ValueError(f"a viewport is 1 to {apply_agent.LIVE_MAX_WIDTH} pixels wide and 1 to "
                             f"{apply_agent.LIVE_MAX_HEIGHT} high")
        return self


class SubmitIn(Body):
    """POST /api/applications/:id/submit: on the server, the live panel's viewport (§2.7, §5)."""
    viewport: ViewportIn | None = None


class WentThroughIn(Body):
    """POST /api/applications/:id/submitted: whether the user's submit went through (§5)."""
    sent: StrictBool


CONFIRMATION_CHARS = 20_000                          # the confirmation page's visible text a `submitted` report carries


class BrowserField(Body):
    """One field of the extension's `filled` report: its name, whether it landed, and what it shows (§5, fix round 1)."""
    name: StrictStr
    landed: StrictBool | None = None                 # None for a field that is the user's (yours)
    yours: StrictBool = False
    shown: StrictStr | list[StrictStr] | None = None   # kept in browser-<n>-filled.json, never in the row


class BrowserIn(Body):
    """POST /api/applications/:id/browser: the extension's report, {token, event, ...} (§2.7 part three, §5), or the
    console's `ended`, "I didn't submit" (issue 452)."""
    token: StrictStr | None = None                   # missing or wrong: 403
    event: Literal["filled", "submitted", "closed", "aborted", "ended"]
    fields: list[BrowserField] | None = None         # filled: each field's name, whether it landed, what it shows
    url: StrictStr | None = None                     # submitted: the URL the tab showed
    seen: Literal["url", "thanks"] | None = None     # submitted: the confirmation path, or a thank-you in place
    text: StrictStr | None = Field(None, max_length=CONFIRMATION_CHARS)   # submitted: the page's visible text
    reason: Literal["not_greenhouse", "resume", "tab", "no_answer"] | None = None   # aborted: why the start didn't finish


class PageFieldIn(Body):
    """One field of a form read in the user's browser, in the form reader's shape; `key` is the page's own handle for it, used
    only to match its answer back (§2.7, Fill this form; §5)."""
    key: StrictStr = Field(min_length=1)
    label: StrictStr
    kind: Literal["text", "textarea", "choice", "multi", "checkbox", "file", "consent", "location", "suggest"]   # apply.PAGE_KINDS
    required: StrictBool = False
    options: list[StrictStr] = []
    description: StrictStr | None = None
    limit: StrictInt | dict[StrictStr, Any] | None = None


class PageAnswersIn(Body):
    """POST /api/applications/:id/answers: the form's URL and its fields, as the extension read them (§5, #162)."""
    url: StrictStr
    fields: list[PageFieldIn]

    @model_validator(mode="after")
    def checked(self):
        if not http_url(self.url):
            raise ValueError("url must be an http:// or https:// link")
        keys = [f.key for f in self.fields]
        if len(set(keys)) != len(keys):
            raise ValueError("each field's key must be unique")
        return self


class FormMatchIn(Body):
    """POST /api/applications/match: the addresses of the tab the user is on and of its frames (§5, Fill this form, #163)."""
    urls: list[StrictStr] = Field(min_length=1, max_length=50)   # apply.MATCH_IDS


class FormPasteIn(Body):
    """POST /api/applications/:id/form/paste: the questions of a form that wasn't read, one per line, and whether it has
    a cover letter field (§5)."""
    questions: StrictStr
    cover_letter: StrictBool = False
    now: StrictBool | None = None                    # as Paid's (issue 2077)


class FormAddIn(Body):
    """POST /api/applications/:id/form/add: the user's own questions, one per line, added to the form whatever its source, and
    whether they are required (§5; issue 741)."""
    questions: StrictStr
    required: StrictBool = False
    now: StrictBool | None = None                    # as Paid's (issue 2077)


REDRAFT_NOTE = 500                                   # tailor.NOTE_CHARS: its import stays out of every other route (#142)


class FormRedraftIn(Paid):
    """POST /api/applications/:id/form/redraft: the question's key, and the user's note for its answer, optional, trimmed, at most
    REDRAFT_NOTE characters (§5, #142); `replace_edit` true when the user was asked and said the redraft replaces the user's edit of
    that answer (issue 452)."""
    key: StrictStr
    note: StrictStr = ""
    replace_edit: StrictBool = False

    @model_validator(mode="after")
    def short_note(self):
        self.note = self.note.strip()
        if len(self.note) > REDRAFT_NOTE:
            raise ValueError(f"a note is at most {REDRAFT_NOTE} characters")
        return self


class FormKeyIn(Body):
    """POST /api/applications/:id/form/earlier: the question's key (§5, #142)."""
    key: StrictStr


class FormLinkIn(Body):
    """PUT /api/applications/:id/form-link: the link the user chose as the application's form (issue 452). Any string: what
    isn't a web link is refused in the route, in a sentence."""
    url: StrictStr


class WordingIn(Body):
    """POST /api/answers/:id/wordings: the wording a form asked, which the user confirms that saved answer answers (issue
    454). Any string: a blank or overlong one is refused in the route, in a sentence."""
    wording: StrictStr


class WrongNoteIn(Body):
    """POST /api/you/notes: the You page's item and the user's "This is wrong" note on it (issue 454). Any strings: an item
    the page doesn't show, or a blank or overlong note, is refused in the route, in a sentence."""
    item: StrictStr
    note: StrictStr


class FormAnswerIn(Body):
    """POST /api/applications/:id/form/answer: a drafted question's key and the user's edit of its answer (issue 452). Any
    string: a blank or overlong one is refused in the route, in a sentence."""
    question: StrictStr
    answer: StrictStr


class AnswerIn(Quoted):
    """One answer, {field, value}; several at once, {answers: {field: value, …}} (§5); or none,
    which only requeues. `untriaged`, the ops runner's: a link parked on its company's name, its page read and no triage
    started, whatever its add asked (issue 1708)."""
    field: StrictStr | None = None
    value: StrictStr | None = None
    answers: dict[StrictStr, StrictStr] | None = None
    untriaged: StrictBool = False

    @model_validator(mode="after")
    def answered(self):
        if self.field == "" or self.value == "":     # given means a non-empty string (§5)
            raise ValueError("field and value must be non-empty strings")
        if self.field is not None and self.value is None:   # a field with no value is no answer (§5)
            raise ValueError("a field needs a value")
        if self.field is None and self.value is not None:   # nor is a value with no field (§5)
            raise ValueError("a value needs a field")
        if self.answers is not None and (not self.answers or any(not k or not v.strip() for k, v in self.answers.items())):
            raise ValueError("answers must name each field with a non-empty value")
        return self


class SettingIn(Body):
    """PUT /api/settings/{knob} (issue 178, §5): the knob's new value, any JSON, null removing an optional one."""
    value: Any


class NightlyIn(Body):
    """PUT /api/nightly (#67, §5): the switch, its window's local start and end, HH:MM, and its budget in dollars."""
    on: StrictBool
    start: str = Field(pattern=f"^{CLOCK}$")
    end: str = Field(pattern=f"^{CLOCK}$")
    budget: float | None = Field(default=None, ge=0, strict=True, allow_inf_nan=False)   # a number, never true or "10"



def nightly_view(conn, pol: dict | None = None) -> dict:
    """GET /api/nightly (#67, #129, §5): the switch, {on, start, end, budget, saved}, and `tonight`, what tonight's run
    still takes: the window now open, else the next one, {start, end} as §1's timestamps, `waiting`, the postings with
    an overnight job queued in it (db.unreached's postings, every step), `postings`, the ready ones it will pick up
    (db.night_ready from that start, the worker's own rule), `budget`, `poller`, the poller's postings the night could
    take once yours are done (db.night_poller_count, the rows db.night_poller_ready reads, counted with no ordering
    pass), and `night_poller`, policy.night_poller's value, false when the policy can't be read (issue 323). While
    tonight's run is on, `tonight` also carries `round`, `rounds`, `read`, `to_read`, `spent`, `reserved`, `requests`
    and `deferred` (llm.night_progress, issues 457 and 1503). A read."""
    n = llm.tonight(conn, pol)
    start = llm.tonight_start(n)                     # the add's own rule, so the two never drift (#67)
    return {"on": n["on"], "start": n["start"], "end": n["end"], "budget": n["budget"], "saved": n["saved"],
            "tonight": {"start": start, "end": jobs.night_end(start, n["start"], n["end"]),
                        "waiting": sum(db.unreached(conn).values()),
                        "postings": db.night_ready_count(conn, start), "budget": n["budget"],
                        "poller": db.night_poller_count(conn, start), "night_poller": llm.night_poller_said(pol),
                        **(llm.night_progress(conn, pol) or {})}}


# GET /api/tonight (issue 409, §5): the evening's page in one read, built from the functions the classic console's
# reads use: the queue (db.queue), the parked jobs (db.jobs_list, with_reason), each lane's worker (lane_status), the
# night (llm.night), the backlog (db.backlog), the switch (nightly_view) and the alarms (db.alarms).

def went_asks(conn) -> list[dict]:
    """The unsent applications asking "Did it go through?" (§2.7): the candidates db.unsent_asked finds, each kept
    when apply.submit_view asks, with when its question arose: the unconfirmed end's time, else the browser session's
    deadline."""
    from jobagent.agents import apply as apply_agent   # its imports stay out of every other route
    out = []
    for a in db.unsent_asked(conn):
        row = db.get(conn, "application", a["id"])
        if not apply_agent.submit_view(conn, row)["ask"]:
            continue
        answers = row["answers"] or {}
        unconfirmed = answers.get("unconfirmed") or {}
        browser = answers.get("browser") or {}
        since = unconfirmed.get("at") or (apply_agent.browser_deadline(browser) if browser.get("started_at") else row["created_at"])
        out.append({**a, "since": since})
    return out


def parked_application(job: dict, newest: dict) -> int | None:
    """The application a parked job names in its payload, else its posting's newest (db.newest_applications)."""
    payload = job["payload"] if isinstance(job["payload"], dict) else {}
    application = payload.get("application_id")
    return application if type(application) is int else (newest.get((job["posting"] or {}).get("id")) or {}).get("id")


def parked_retried(conn, parked: list[dict]) -> dict:
    """db.retried for the stops among `parked` (with_reason's jobs) that stopped short of a page or an answer."""
    wanted = set()
    for j in parked:
        result = j["result"] if isinstance(j["result"], dict) else {}
        if plain.need_stop(j["kind"], result) == "stopped" and isinstance(result.get("reason"), str):
            wanted.add((j["kind"], result["reason"]))
    return db.retried(conn, wanted)


def parked_next(job: dict, stop: str, application: int | None, retried: dict) -> dict:
    """`next` for a parked job (issue 410, §5): plain.need_next over its kind, result, posting, application, the link it
    fetched, whether this machine has a window, and how often its kind of stop ran again and passed."""
    result = job["result"] if isinstance(job["result"], dict) else {}
    payload = job["payload"] if isinstance(job["payload"], dict) else {}
    return plain.need_next(stop, kind=job["kind"], result=result, job_id=job["id"], application_id=application,
                           posting_id=(job["posting"] or {}).get("id"), url=payload.get("url"), screen=job.get("screen"),
                           retried=retried.get((job["kind"], result.get("reason"))))


def with_next(conn, listed: list[dict]) -> list[dict]:
    """GET /api/jobs' jobs, each parked one with `next` (issue 410, §5), every other with `next` null."""
    parked = [j for j in listed if j["state"] == "needs_input"]
    if not parked:
        return [{**j, "next": None} for j in listed]
    newest = db.newest_applications(conn, {(j["posting"] or {}).get("id") for j in parked} - {None})
    retried = parked_retried(conn, parked)
    return [{**j, "next": parked_next(j, plain.need_stop(j["kind"], j["result"] if isinstance(j["result"], dict) else {}),
                                      parked_application(j, newest), retried) if j["state"] == "needs_input" else None}
            for j in listed]


def tonight_needs(conn, pol: dict, fills: dict) -> list[dict]:
    """Every thing that stopped and waits for the user (§5, GET /api/tonight's `needs`), oldest first: each parked job, and
    each application asking whether it went through. `fills` is db.latest_fill_jobs, the newest fill of each posting."""
    parked = [with_reason(j) for j in db.jobs_list(conn, state="needs_input")]   # Needs you's own read (§5)
    asks = went_asks(conn)
    pids = {(j["posting"] or {}).get("id") for j in parked} - {None}
    newest = db.newest_applications(conn, pids)
    costs = db.job_costs(conn, [j["id"] for j in parked] + [fills[a["posting_id"]] for a in asks if a["posting_id"] in fills])
    retried = parked_retried(conn, parked)
    out = []
    for j in parked:
        result = j["result"] if isinstance(j["result"], dict) else {}
        payload = j["payload"] if isinstance(j["payload"], dict) else {}
        posting = j["posting"] or {}
        named = payload.get("name") if j["kind"] == "discover_company" else None   # a company search names its company
        company = posting.get("company") or (named if isinstance(named, str) else None)
        stop = plain.need_stop(j["kind"], result)
        application = parked_application(j, newest)
        out.append({"stop": stop, "title_said": plain.need_title_said(stop, company, j["kind"], plain.answers_wanted(result)),
                    "said": j["reason_said"] or plain.UNKNOWN_REASON, "reason": result.get("reason"),
                    "company": company, "title": posting.get("title"), "cost": costs.get(j["id"], 0),
                    "job_id": j["id"], "kind": j["kind"], **plain.kind_said(j["kind"]), "application_id": application,
                    "posting_id": posting.get("id"), "since": j["started_at"] or j["created_at"],
                    "next": parked_next(j, stop, application, retried)})
    for a in asks:
        fill = fills.get(a["posting_id"])
        out.append({"stop": "went_through", "title_said": plain.need_title_said("went_through", a["company"], None),
                    "said": plain.WENT_SAID, "reason": None, "company": a["company"], "title": a["title"],
                    "cost": costs.get(fill, 0) if fill else 0, "job_id": fill,
                    "kind": "fill_application" if fill else None,
                    **(plain.kind_said("fill_application") if fill else {"kind_said": None, "kind_title_said": None}),
                    "application_id": a["id"], "posting_id": a["posting_id"], "since": a["since"],
                    "next": plain.need_next("went_through", application_id=a["id"], posting_id=a["posting_id"])})
    out.sort(key=lambda n: (n["since"] or "", n["job_id"] or 0))
    counts = db.posting_note_counts(conn, [n["posting_id"] for n in out])   # one query for the list (issue 699)
    for n in out:
        n["note_count"] = counts.get(n["posting_id"], 0)
    return db.with_priority(out, pol)               # a listed company's card, colored as every row is (issue 375)


def tonight_split(conn, pol: dict, asked: set[int], on: dict | None = None, q: str | None = None, *,
                  order: bool = False) -> tuple[dict, int]:
    """The page's lanes as the queue's lean rows, undecorated, and the close calls' count (tonight_lanes): Tonight's one
    rule for which page sits in which lane, which Tonight's order reads too (issue 450). `on` is db.page_jobs when the
    caller has read it. `q` narrows the close calls in SQL, before their cap and in their count (issue 1081). `order`, for
    Tonight's order alone: the same rule over rows holding what it reads (db.queue_order), and no close call, which has
    no application and so no place in the order (issue 1827)."""
    look, looks = ([], 0) if order else db.close_calls(conn, words=q)
    added = db.hand_added_untriaged(conn)
    queue, extra = (db.queue_order(conn, pol, added) if order
                    else db.queue_and(conn, pol, [*added, *look], lean=True))   # the §2.5 queue, its rows lean (issue 409)
    on = db.page_jobs(conn) if on is None else on
    newest = db.newest_applications(conn, [r["id"] for r in queue if r["resume_path"]])
    ready, almost, moving, to_tailor = [], [], [], []
    for r in queue:
        states = {j["state"] for j in on.get(r["id"], [])}
        parked, busy = "needs_input" in states, bool(states & set(db.MOVING_STATES))
        if r["state"] == "discovered":               # brought back and not read yet, as the user's untriaged adds (issue 1678)
            moving.append(r)
            continue
        if not r["resume_path"]:                     # no page yet
            if not parked:                            # a parked tailor waits in Needs you
                (moving if busy else to_tailor).append(r)
            continue
        if (newest.get(r["id"]) or {}).get("submitted_at") or parked or r["application_id"] in asked:
            continue                                  # sent, or waiting in Needs you
        if busy:
            moving.append(r)
        elif r["revise_waiting"] or r["review_projected"] is not None:   # two pages to compare, or a projection to review
            almost.append(r)
        elif (r["review_verdict"] == "send" and r["review_score"] is not None
              or r["review_verdict"] is None and r["review_score"] is None):   # not reviewed: it passed every check (issue 2019)
            ready.append(r)
        else:
            almost.append(r)
    moving += [extra[i] for i in added if i in extra]
    return {"ready": ready, "almost": almost, "moving": moving, "to_tailor": to_tailor,
            "to_look": [extra[i] for i in look if i in extra]}, looks


# GET /api/tonight's sort and filter of the lanes' rows (issue 1081): the queue's own order, the fit best first, or the review best first, a projected score standing
# in for a page with none; a missing value last and ties in the queue's order. A value outside these is a 422.
TONIGHT_SORTS = ("place", "fit", "review")
TONIGHT_SORT_KEYS = {"fit": lambda r: r.get("triage_score"),
                     "review": lambda r: r["review_score"] if r.get("review_score") is not None else r.get("review_projected")}


def tonight_arranged(lanes: dict, sort: str = "place", q: str | None = None) -> dict:
    """Each lane's rows filtered by `q`, words in the company or the title as GET /api/queue's `q` reads them, then
    sorted inside the lane (TONIGHT_SORTS). A row never changes lane, and Needs you is never sorted or filtered."""
    words = (q or "").strip().lower()
    out = {}
    for lane, rows in lanes.items():
        if words:
            rows = [r for r in rows if words in f"{r.get('company') or ''} {r.get('title') or ''}".lower()]
        if sort != "place":
            key = TONIGHT_SORT_KEYS[sort]
            rows = ([r for r in sorted((r for r in rows if key(r) is not None), key=key, reverse=True)]
                    + [r for r in rows if key(r) is None])   # stable: ties keep the queue's order; missing last
        out[lane] = list(rows)
    return out


def tonight_lanes(conn, pol: dict, asked: set[int], sort: str = "place", q: str | None = None) -> tuple[dict, int]:
    """The page's lanes (§5, GET /api/tonight), each page in exactly one: the queue's rows split by their newest page
    and the jobs on it, then the postings the user added that wait for their first triage, and the close calls. `asked` holds
    the applications asking whether they went through, which Needs you holds instead. `sort` and `q` order and filter
    each lane's rows (tonight_arranged, issue 1081); with words, the close calls are those they match among them all,
    read in SQL before their cap, and `to_look_count` counts every one. Returned with the count of every page ready to
    send, whatever the words match, which the headline says."""
    words = (q or "").strip()
    lanes, looks = tonight_split(conn, pol, asked, q=words or None)
    ready = len(lanes["ready"])
    lanes = tonight_arranged(lanes, sort, words)
    rows = with_submit_said(conn, placed(with_form_pages(conn, with_row_items(conn, [r for rows in lanes.values() for r in rows]))))
    out, at = {}, 0                                   # GET /api/queue's own additions, made once for every lane's rows
    for lane, mine in lanes.items():
        out[lane], at = rows[at:at + len(mine)], at + len(mine)
    return {**out, "to_look_count": looks}, ready


def with_submit_said(conn, rows: list[dict]) -> list[dict]:
    """Queue rows with `submit_said`, the line of their page's submit still to finish as the workspace's fill bar says
    it, and `submit_live`, whether there is a live view to see (apply.row_submit): None and false with no submit, on a
    sent application and while an ended window asks whether it went through (§17.4, issues 932 and 1442). The submits
    are read once for every row (apply.submit_jobs, issue 880)."""
    from jobagent.agents import apply as apply_agent
    submits = apply_agent.submit_jobs(conn) if any(r.get("application_id") for r in rows) else {}
    for r in rows:
        r.update(apply_agent.row_submit(conn, r.get("application_id") if r.get("resume_path") else None, submits))
    return rows


def placed(rows: list[dict]) -> list[dict]:
    """Queue rows with `place_refused_said` beside `place_refused` (issue 407)."""
    return [{**r, "place_refused_said": plain.place_said(r.get("place_refused"))} for r in rows]


def tonight_working(conn, workers: list[tuple[str, dict]]) -> list[dict]:
    """Each lane's worker and triage slot in one line (§5, GET /api/tonight's `working`), from Activity's lane_status:
    its running job and for how long, or idle since its lane's last finish, and how many jobs it could run now."""
    finished = db.last_finished(conn)
    now = dt.datetime.fromisoformat(db.now(conn).replace("Z", "+00:00"))
    out = []
    for name, lane in workers:
        mine = [f["at"] for f in finished if jobs.is_workers(name, f["kind"], f["claimed_by"])]
        since = max(mine, default=None)
        idle = (now - dt.datetime.fromisoformat(since.replace("Z", "+00:00"))).total_seconds() if since else None
        running = lane["running"][0] if lane["running"] else None
        out.append({"worker": name, "lane": lane["lane"], "state": lane["state"], "claimable": lane["claimable"],
                    "said": plain.working_said(name, lane, idle), "job_id": running["id"] if running else None,
                    "seconds": running["seconds"] if running else None,
                    "idle_since": since if not lane["running"] else None})
    return out


def tonight_backlog(conn, pol: dict) -> dict:
    """The postings waiting for the model (§5, GET /api/tonight's `backlog`): Activity's backlog's `waiting`, what
    reading them all costs at GET /api/estimates' triage median, and the nights that takes at tonight's budget, rounded
    up; `cost` and `nights` null with no median, `nights` null with no budget."""
    budget = llm.budget(conn, pol)
    waiting = db.backlog(conn, fit=budget["fit"], resets_at=budget["resets_at"])["waiting"]
    median = db.estimates(conn, ("triage_posting",))["triage_posting"]["cost"]
    tonight = llm.nightly(conn, pol)["budget"]
    cost = None if median is None else waiting * median
    nights = None if cost is None or not tonight else -(-cost // tonight) if cost else 0
    return {"waiting": waiting, "median": median, "cost": cost, "budget": tonight,
            "nights": None if nights is None else int(nights)}


def tonight_read(conn, pol: dict, workers: list[tuple[str, dict]], sort: str = "place", q: str | None = None) -> dict:
    """GET /api/tonight's reply but `watch`, which the route adds (§5). `sort` and `q` arrange the lanes' rows
    (tonight_lanes, issue 1081); the headline counts every page ready to send, whatever they match."""
    fills = db.latest_fill_jobs(conn)
    needs = tonight_needs(conn, pol, fills)
    lanes, ready = tonight_lanes(conn, pol, {n["application_id"] for n in needs if n["stop"] == "went_through"}, sort, q)
    night = llm.night(conn, pol)
    return {"headline": {"needs": len(needs), "ready": ready,
                         "night_said": plain.night_said(night, jobs.clock().strftime(jobs.TIME_FORMAT))},
            "needs": needs, **lanes, "working": tonight_working(conn, workers),
            "backlog": tonight_backlog(conn, pol), "tonight": nightly_view(conn, pol)}


# ---------------------------------------------------------------- notifications (issue 456)
# GET /api/notifications and POST /api/notifications/read (§5; §6, Proof: notifications; the plan's §4.14, B20 and B21):
# derived on read from the job log and the alarms, never stored; only what the user read is. Since issue 1084 only what needs
# the user: a parked job, a filled form waiting for Submit or asking whether it went through, and a standing alarm. What
# finished, what failed (its alarm stays) and what the night did are on Activity. GET /api/notifications/:id is one of
# them opened (issue 2073): what happened, what happens if the user does nothing, its items and their buttons.

# The alarm data key that tells one alarm of a kind from another, in its id; a kind with none is one alarm at a time.
ALARM_KEYS = {"empty_board": "company_id", "seed_error": "line", "failed_jobs": "job_id", "wrong_note": "note_id",
              "stale_poll": "last_finished_at", "yc_stopped": "at", "daily_ceiling": "run_after",
              "connection_errors": "since",   # never its next try, which moves every few minutes (issue 2143)
              "poller_paused": "last_finished_at",   # a pause after a poll is new (#634)
              "backup_failed": "at",   # each failed run of the backup's copy off the server is new (issue 942)
              "unsure_waiting": "oldest_at"}   # another posting the oldest is new (issue 1787)
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")   # §1's timestamps, which `before` compares with
NOTIFICATION_PAGE = 20                               # GET /api/notifications' `limit` when none is sent (issue 1084)
NOTIFICATION_LIMIT = 200                             # the most one read lists


NOTICE_ITEMS = 20                                    # the most items an opened notification lists (issue 2073)


def notice(id_: str, kind: str, title: str, body: str, at: str, link: str, *, count: int | None = None,
           acts: bool = True) -> dict:
    return {"id": id_, "kind": kind, "title_said": title, "body_said": body, "at": at, "link": link, "count": count,
            "acts": acts}


def job_notice(j: dict, application) -> dict | None:
    """A job row's one notification, or None (§5, GET /api/notifications): parked, it needs you; a form fill done
    without its submit waits for Submit, and one whose submit ended unconfirmed asks whether it went through. Nothing
    else a job does needs the user (issue 1084). Its id is the job's and how many times it was run again from Needs you, so
    a stop after Run again is new. `j` is a row of db.notification_jobs, its payload and result only the keys it
    reads."""
    kind, posting, payload, result = j["kind"], j["posting_id"], j["payload"], j["result"]
    named = payload["name"] if kind == "discover_company" else None
    company = j["company"] or (named if isinstance(named, str) else None)
    stops = payload["stops"]
    nid = f"job:{j['id']}:{len(stops) if isinstance(stops, list) else 0}"
    if j["state"] == "needs_input":
        stop = plain.need_stop(kind, result)
        return notice(nid, "needs_you", plain.need_title_said(stop, company, kind, plain.answers_wanted(
                          {"detail": {"fields": result["detail.fields"]}})),
                      plain.reason_said(result["reason"]) or plain.UNKNOWN_REASON, j["started_at"] or j["created_at"],
                      plain.workspace(application, plain.STOP_TABS.get(stop, "history"), posting))
    if kind != "fill_application" or j["state"] != "done":
        return None
    form, at = plain.workspace(application, "form", posting), j["finished_at"]
    if payload["submit"] is not True:
        return notice(nid, "needs_you", plain.headed(company, plain.FILLED_WHAT), plain.FILLED_SAID, at, form)
    if result["submitted"] or j["submitted_at"]:
        return None                                  # sent: Activity says so
    return notice(nid, "needs_you", plain.need_title_said("went_through", company, kind), plain.WENT_SAID, at, form)


def alarm_notice(conn, alarm: dict, now: str, polled: str | None, a_night: int = llm.UNSURE_PER_NIGHT) -> dict:
    """A standing alarm as a notification that needs the user (§5, GET /api/notifications): its words, count and whether
    there is anything to do (plain.alarm_words, issue 2073), never the alarm's own title and detail; its id, its
    kind and what tells it from another of its kind (ALARM_KEYS); dated when it rose where the rows say so: a board's or
    a seed line's by the poll that found it, a stale poll's by when the last poll went stale, YC's by its stop, failed
    jobs' by the newest, a note's by when the user wrote it; any other, which no row dates, by now, since it stands now."""
    kind = alarm["kind"]
    data = alarm["data"] if isinstance(alarm["data"], dict) else {}
    key = data.get(ALARM_KEYS.get(kind, ""))
    if kind in ("needs_review", "site_refused"):     # by its companies, so a second one landing is new (issue 634)
        key = "-".join(sorted((str(c["id"]) for c in data.get("companies") or [] if isinstance(c, dict)), key=int)) or None
    if kind == "open_unknown":                       # by its postings, so a posting joining is new (issue 1278)
        key = "-".join(str(p["id"]) for p in data.get("postings") or [] if isinstance(p, dict)) or None
    groups = plain.failed_groups(data) if kind == "failed_jobs" else []
    if groups:                                       # by its jobs, so one leaving is never new again (issue 2073)
        key = "-".join(sorted("-".join(g["ids"] for g in groups).split("-"), key=int))
    at = None
    if kind in ("empty_board", "seed_error"):
        at = polled
    elif kind == "stale_poll" and data.get("last_finished_at"):
        at = (dt.datetime.strptime(data["last_finished_at"], jobs.TIME_FORMAT)
              + dt.timedelta(hours=db.STALE_POLL_HOURS)).strftime(jobs.TIME_FORMAT)
    elif kind in ("yc_stopped", "backup_failed"):
        at = data.get("at")
    elif groups:
        at = max(g["at"] for g in groups)
    elif kind == "wrong_note":
        at = data.get("created_at")
    said = plain.alarm_words(alarm, now=now, a_night=a_night)
    return notice(f"alarm:{kind}" + (f":{key}" if key is not None else ""), "needs_you", said["title"], said["body"],
                  at or now, plain.ALARM_PAGES.get(kind, plain.TONIGHT_PAGE), count=said["count"], acts=said["acts"])


def watched(conn, pol: dict, standing: list[dict]) -> list[dict]:
    """GET /api/tonight's `watch` (issue 2076, §5): each alarm as GET /api/alarms gives it, with its notification's id,
    words and `acts`, so Tonight draws and opens it as Notifications does, however many notifications there are."""
    now, polled, a_night = jobs.clock().strftime(jobs.TIME_FORMAT), db.polled_at(conn), llm.unsure_per_night(pol)
    return [{**a, **{k: n[k] for k in ("id", "title_said", "body_said", "acts")}}
            for a in standing for n in (alarm_notice(conn, a, now, polled, a_night),)]


def group_of(id_: str) -> tuple[str, frozenset[int]] | None:
    """(kind, its items' ids) of a group's notification id, "alarm:needs_review:3-12"; None for any other id."""
    kind, _, key = id_.removeprefix("alarm:").partition(":")
    items = key.split("-")
    if not id_.startswith("alarm:") or kind not in plain.GROUPS or not all(re.fullmatch(r"[0-9]{1,18}", i) for i in items):
        return None
    return kind, frozenset(map(int, items))


def covering(ids, listed) -> set[str]:
    """The ids of `ids` that name a group holding every item of a group in `listed` (issue 2073, §5): what the user read of
    five companies covers the four that are left, so fixing one never makes the notification new."""
    now = [g for i in listed if (g := group_of(i))]
    return {i for i in ids if (g := group_of(i)) and any(kind == g[0] and items <= g[1] for kind, items in now)}


def is_read(id_: str, read: set[str]) -> bool:
    """The user read this notification, or a group that held all of it (covering)."""
    return id_ in read or bool(group_of(id_) and covering(read, [id_]))


def notifications(conn, pol: dict, ui_dist: Path, backups: Path | None = None) -> list[dict]:
    """Every notification of the last db.NOTIFICATION_DAYS, newest first, each with `read` (§5, GET
    /api/notifications): from the parked jobs, the form fills and the alarms standing now (issue 1084)."""
    since, clock = db.notification_since(conn), jobs.clock()
    now = clock.strftime(jobs.TIME_FORMAT)
    rows = db.notification_jobs(conn, since)
    newest = db.newest_applications(conn, {j["posting_id"] for j in rows
                                           if j["application_id"] is None and j["posting_id"] is not None})
    out = [n for j in rows if (n := job_notice(j, j["application_id"] or (newest.get(j["posting_id"]) or {}).get("id")))
           is not None]
    standing = db.alarms(conn, pol) + checkout_alarms(ui_dist, backups)
    polled = db.polled_at(conn)
    a_night = llm.unsure_per_night(pol)
    out += [alarm_notice(conn, a, now, polled, a_night) for a in standing]
    read = db.notifications_read(conn)
    out = [{**n, "read": is_read(n["id"], read)} for n in out if n["at"] >= since]
    out.sort(key=lambda n: (n["at"], n["id"]), reverse=True)
    return out


def unread_count(listed: list[dict]) -> int:
    """The bell's count: the unread ones with something for the user to do (issue 2073)."""
    return sum(n["acts"] and not n["read"] for n in listed)


# One notification opened (issue 2073, §5, GET /api/notifications/:id): asked only when the user opens it. Its items come from
# the ids a group's id names, so one the user has fixed since is still there, done, on the page the user left open.

def notification_opened(conn, pol: dict, id_: str, ui_dist: Path, backups: Path | None = None) -> dict:
    """The reply of GET /api/notifications/:id. One that no longer stands says what became of it, `if_nothing_said` null."""
    if m := re.fullmatch(r"job:([0-9]{1,18}):([0-9]{1,9})", id_):
        return job_opened(conn, id_, int(m[1]), int(m[2]))
    kind = id_.removeprefix("alarm:").partition(":")[0] if id_.startswith("alarm:") else ""
    if kind not in plain.ALARM_GONE:
        return opened_reply(id_, plain.opened(plain.GONE_SAID, None))
    now, a_night, polled = jobs.clock().strftime(jobs.TIME_FORMAT), llm.unsure_per_night(pol), db.polled_at(conn)
    standing = [a for a in db.alarms(conn, pol) + checkout_alarms(ui_dist, backups) if a["kind"] == kind]
    group = group_of(id_)
    if group is None and kind in ("empty_board", "seed_error", "wrong_note"):   # one notification a thing: its own alone
        standing = [a for a in standing if alarm_notice(conn, a, now, polled, a_night)["id"] == id_]
    alarm = standing[0] if standing else None
    items, more, waits, *nothing = NOTICE_ITEM_READS.get(kind, no_items)(conn, id_, group[1] if group else frozenset(), alarm, now)
    if alarm is None or waits == 0:
        return opened_reply(id_, plain.opened(plain.ALARM_GONE[kind], None), items, more)
    oldest = db.oldest_unsure(conn) if kind == "unsure_waiting" else None
    return opened_reply(id_, plain.alarm_opened(alarm, now=now, a_night=a_night, n=waits, oldest=oldest,
                                                nothing=nothing[0] if nothing else None), items, more)


def opened_reply(id_: str, said: dict, items=(), more: int = 0) -> dict:
    return {"id": id_, "what_said": said["what_said"], "if_nothing_said": said["if_nothing_said"], "items": list(items),
            "actions": said["actions"], "more": more}


# Each reads (the items, how many more there are, how many still wait: None for a kind that counts none) of one kind, and
# the failed jobs' a fourth, what happens if the user does nothing, which differs by job.

def no_items(conn, id_, asked, alarm, now):
    return [], 0, None


def failed_items(conn, id_, asked, alarm, now):
    """Each failed job (issue 2074): what failed and why, when, its tries and its cost; the button of the route that runs
    it again; and the error whole, in `raw` alone. What happens if the user does nothing is the notification's own sentence
    while it is the same for every one, else each item ends with its own."""
    held = {int(i) for g in plain.failed_groups(alarm["data"]) for i in g["ids"].split("-")} if alarm else set()
    found = sorted(db.failed_order(conn, asked), key=lambda i: i not in held)   # the ones that wait first, newest first
    pol, waits, out = llm.policy(), asked & held, []
    rows = {j["id"]: j for j in db.failed_noticed(conn, found[:NOTICE_ITEMS])}
    for j in (rows[i] for i in found[:NOTICE_ITEMS] if i in rows):
        clause, actions = failed_next(conn, pol, j)
        later = j["later"]
        if later is None and j["kind"] == "tailor_answer" and j["application"] and j["payload"].get("draft") in ("due", "again") \
                and db.pending_form_research(conn, j["application"]["id"], "again"):
            later = "queued"                         # Draft again reads the company's site first (form_job)
        working = j["id"] in held and later in ("queued", "held", "running", "waiting")
        name = plain.failed_name(j)
        done = plain.FAILED_DONE.get(later) or ("its posting was archived" if j["archived_at"] else plain.FAILED_OLD)
        out.append((None if working or j["id"] not in held else clause, plain.notice_item(
            f"job:{j['id']}", name, sub=plain.LOOKING if working else j["title"] if j["title"] != name else None,
            why=plain.failed_why(j, now), state="working" if working else "open" if j["id"] in held else "done",
            done=None if j["id"] in held else f"{name}: {done}", link=failed_link(j), raw=j["error"],
            actions=() if working else actions)))
    clauses = {clause for clause, _ in out if clause}
    more = max(0, len(found) - NOTICE_ITEMS)
    if len(clauses) == 1 and not more:
        nothing = f"If you do nothing, {clauses.pop()}."
    else:
        nothing = plain.FAILED_EACH if clauses else "If you do nothing, what runs now goes on."
        for clause, item in out:
            if clause:
                item["why_said"] += f" If you do nothing, {clause}."
    return [item for _, item in out], more, len(waits), nothing


def failed_next(conn, pol: dict, j: dict) -> tuple[str, list[dict]]:
    """plain.failed_next of one failed job, with what the code would do read from the rows it reads itself."""
    kind, pid, paused, again, unread = j["kind"], j["posting_id"], llm.poller_paused(pol), None, False
    if kind in ("triage_posting", "ingest_url") and pid is not None:
        unread = db.unfilled(conn, {"id": pid, "source": j["source"], "jd_fetched_at": j["jd_fetched_at"]})
    if kind == "triage_posting" and pid is not None:
        again = db.triage_again(conn, pol, pid)
    elif kind == "check_evidence" and pid is not None and llm.poll_triage(pol) and not paused and db.unchecked(conn, posting_id=pid):
        again = "poll"
    return plain.failed_next(j, again=again, paused=paused, unread=unread,
                             asks_triage=kind == "ingest_url" and discover.wants_triage(j["payload"]))


def failed_link(j: dict) -> str:
    """The page a failed job belongs to: its application's tab, else its posting, else Activity."""
    tab = {"tailor_answer": "form", "research_company": "form", "fill_application": "form", "review_resume": "review"}.get(j["kind"], "history")
    app = j["application"] if j["kind"] not in ("triage_posting", "check_evidence", "ingest_url") else None
    return plain.workspace(app["id"] if app else None, tab, j["posting_id"])


def waiting_items(conn, id_, asked, alarm, now):
    """The jobs that wait for the day's budget or for the model, by company, with when each runs (issue 2074)."""
    if alarm is None:
        return [], 0, None
    rows = db.waiting_noticed(conn, alarm["kind"], NOTICE_ITEMS)
    out = []
    for j in rows:
        name = plain.failed_name(j)
        out.append(plain.notice_item(
            f"job:{j['id']}", name, sub=j["title"] if j["title"] != name else None, why=plain.waiting_why(alarm["kind"], j, now),
            state="working" if j["state"] == "running" else "open", link=plain.workspace(None, "history", j["posting_id"])))
    return out, max(0, alarm["data"]["jobs"] - len(rows)), None


def review_items(conn, id_, asked, alarm, now):
    """Each company discovery gave up on, or whose careers site refuses to be read (issue 2335): why, its site, a box for
    its careers link, and letting it go."""
    held = [c["id"] for c in alarm["data"]["companies"]] if alarm else []   # by name
    refused = id_.startswith("alarm:site_refused:")
    waits = [i for i in held if i in asked]
    listed = [*waits, *sorted(asked - set(held))]
    rows, searched, out = db.companies_noticed(conn, listed[:NOTICE_ITEMS]), db.companies_searched_now(conn), []
    for c in (rows[i] for i in listed[:NOTICE_ITEMS] if i in rows):
        looking = c["name"].casefold() in searched
        waiting = c["id"] in held
        last = plain.when_said(c["review_at"], now)
        out.append(plain.notice_item(
            f"company:{c['id']}", c["name"], state="working" if looking and c["status"] != "dormant" else "open" if waiting else "done",
            why=c["review_reason"] or plain.NO_REVIEW_REASON, done=None if waiting else company_done(conn, c, refused=refused),
            sub=plain.LOOKING if looking else f"Last searched {last}" if last else None,
            url=c["careers_url"] or (f"https://{c['domain']}" if c["domain"] else None),
            input=plain.link_box(plain.LINK_LABEL, plain.FIND_IT, c["name"]),
            actions=[plain.drop_action("Never mind this company", c["id"])]))
    return out, max(0, len(listed) - NOTICE_ITEMS), len(waits)


def company_done(conn, c: dict, *, refused: bool = False) -> str | None:
    """What became of a company a notification asked about, in one line; None while it still waits. `refused`, one whose
    careers site refused to be read (issue 2335): with no board found since, its site was read, or, in `needs_review`, its
    searches gave it up, which can be with no answer from the site at all (issue 2470), or found a board another company
    holds, whose line it then shows (issue 2474)."""
    if c["status"] == "dormant":
        return f"{c['name']}: you stopped following it"
    if c["status"] == "needs_review":
        if refused and discover.says_held(c["review_reason"]):
            said = c["review_reason"]
            return f"{c['name']}: {said[:1].lower()}{said[1:].removesuffix('.')}"
        return f"{c['name']}: couldn't be found" if refused else None
    if refused and not c["ats_slug"]:
        return f"{c['name']}: its careers site no longer refuses, and no jobs board was found"
    return f"{c['name']}: found, {plain.count(db.company_listed(conn, c['id']), 'job')}" if c["ats_slug"] else f"{c['name']}: followed again"


def board_url(c: dict) -> str | None:
    """A company's board as the user can open it: its own search link, else its job pages' address with no job in it."""
    if c["searches"]:
        return c["searches"][0]
    if not c["ats_slug"] or c["ats"] not in ats.ADAPTERS and c["ats"] != "ycombinator":
        return c["careers_url"]
    page = ats.posting_url(c["ats"], c["ats_slug"], "")
    return page.removesuffix("/jobs/") if c["ats"] == "greenhouse" else page.rstrip("/")


def board_items(conn, id_, asked, alarm, now):
    """The one company whose board lists nothing: its board, a box for a new link, and no longer following it."""
    key = id_.rpartition(":")[2]
    c = db.companies_noticed(conn, [int(key)]).get(int(key)) if re.fullmatch(r"[0-9]{1,18}", key) else None
    if c is None:
        return [], 0, None
    error = alarm["data"].get("error") if alarm else None
    why = "Its jobs page gave an error." if error else "Its jobs page opens and lists no jobs."
    # a link the user gave since the board went quiet, and what came of it; an older one's words belong to another time
    quiet = (dt.datetime.strptime(now, jobs.TIME_FORMAT) - dt.timedelta(days=c["empty_streak"] + 1)).strftime(jobs.TIME_FORMAT)
    if c["review_reason"] and (c["review_at"] or "") >= quiet:
        why = f"{why} {c['review_reason']}"
    looking = alarm is not None and c["name"].casefold() in db.companies_searched_now(conn)
    done = (f"{c['name']}: you stopped following it" if c["status"] == "dormant" else
            f"{c['name']}: its jobs page is no longer empty" if c["empty_streak"] == 0 else f"{c['name']}: no longer asked about")
    return [plain.notice_item(
        f"company:{c['id']}", c["name"], state="done" if alarm is None else "working" if looking else "open", why=why,
        sub=plain.LOOKING if looking else None, done=done if alarm is None else None, url=board_url(c), raw=error,
        input=plain.link_box(plain.NEW_LINK_LABEL, plain.USE_LINK, c["name"]),
        actions=[plain.drop_action("Stop following", c["id"])])], 0, None


def unknown_items(conn, id_, asked, alarm, now):
    """Each posting the open check couldn't read: how many nights, its page, Archive and Open posting."""
    held = {p["id"]: p for p in alarm["data"]["postings"]} if alarm else {}
    waits = [i for i in held if i in asked]
    listed = [*waits, *sorted(asked - set(held))]
    shown = listed[:NOTICE_ITEMS]
    gone, out = db.postings_noticed(conn, [i for i in shown if i not in held]), []
    for i in shown:
        p = held.get(i) or gone.get(i)
        if p is None:
            continue
        name = p["company"] or p["title"] or "A posting"
        out.append(plain.notice_item(
            f"posting:{i}", name, sub=p["title"], state="open" if i in held else "done", link=f"#/postings/{i}", url=p["url"],
            why=f"Its page couldn't be read for {plain.count(p['unknowns'], 'night')}." if i in held else None,
            done=None if i in held else f"{name}: {posting_done(p)}",
            actions=[plain.route_action("Archive", "POST", f"/api/postings/{i}/archive"),
                     plain.page_action("Open posting", f"#/postings/{i}")]))
    return out, max(0, len(listed) - NOTICE_ITEMS), len(waits)


def posting_done(p: dict) -> str:
    if p["archived_at"] is not None:
        return "archived"
    if p["state"] == "applied":
        return "applied"
    if p["closed_at"] is not None or p["open_result"] == "closed" or p["state"] == "expired":
        return "closed"
    return "still open" if p["open_result"] == "open" else "no longer asked about"


def note_items(conn, id_, asked, alarm, now):
    """The user's own note, with Clear the note; one the user cleared is done."""
    key = id_.rpartition(":")[2]
    row = (conn.execute("SELECT id, item, note FROM wrong_note WHERE id = ?", (int(key),)).fetchone()
           if re.fullmatch(r"[0-9]{1,18}", key) else None)
    if row is None:
        return [], 0, None
    named = plain.capital(plain.note_item(db.note_item_said(conn, row["item"]), row["item"]))
    return [plain.notice_item(
        f"note:{row['id']}", named, why=plain.note_quoted(row["note"]), state="open" if alarm else "done",
        done=None if alarm else f"{named}: note cleared", link=f"{plain.YOU_PAGE}?at={quote(row['item'], safe=':')}",
        actions=[plain.route_action(db.NOTE_CLEAR, "POST", f"/api/you/notes/{row['id']}/clear", {})])], 0, None


def seed_items(conn, id_, asked, alarm, now):
    """The skipped line of the user's company list, as the user wrote it, and how to write it."""
    if alarm is None:
        return [], 0, None
    line = alarm["data"]
    return [plain.notice_item(f"line:{line.get('line')}", f"Line {line.get('line')}", sub=str(line.get("text") or ""),
                              why=f"{plain.capital(plain.seed_why(line.get('error')))}. {plain.SEED_HOW} "
                                  f"The list is {plain.SEED_FILE}, on the server.")], 0, None


def backup_items(conn, id_, asked, alarm, now):
    """Why the copy failed and what to run, with the tool's own words in the fold."""
    if alarm is None:
        return [], 0, None
    reason = alarm["data"]["reason"]
    why = f"{plain.BACKUP_WHY.get(reason, plain.BACKUP_WHY_ELSE)} {plain.BACKUP_SAID.get(reason) or plain.ALARM_SAID['backup_failed']}"
    return [plain.notice_item("backup:drive", "Google Drive", why=why, raw=reason)], 0, None


NOTICE_ITEM_READS = {"needs_review": review_items, "site_refused": review_items, "empty_board": board_items, "open_unknown": unknown_items,
                     "wrong_note": note_items, "seed_error": seed_items, "backup_failed": backup_items,
                     "failed_jobs": failed_items, "daily_ceiling": waiting_items, "connection_errors": waiting_items}


def job_opened(conn, id_: str, job_id: int, stops: int) -> dict:
    """A parked job or a filled form, opened: its reason in plain words and the buttons Tonight's card has (parked_next),
    with Open the form for one that has a form."""
    row = conn.execute("SELECT * FROM job WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        return opened_reply(id_, plain.opened(plain.GONE_SAID, None))
    job = with_reason(db.job_item(conn, row))
    payload = job["payload"] if isinstance(job["payload"], dict) else {}
    result = job["result"] if isinstance(job["result"], dict) else {}
    ran = len(payload["stops"]) if isinstance(payload.get("stops"), list) else 0
    pid = (job["posting"] or {}).get("id")
    application = parked_application(job, db.newest_applications(conn, {pid} - {None}))
    form = plain.workspace(application, "form", pid)
    open_form = [plain.page_action("Open the form", form)] if application is not None else []
    if job["state"] == "needs_input" and ran == stops:
        stop = plain.need_stop(job["kind"], result)
        nxt = parked_next(job, stop, application, parked_retried(conn, [job]))
        actions = nxt["actions"]
        if job["kind"] in ("fill_application", "tailor_answer") and not any(a.get("page") == form for a in actions):
            actions = [*actions, *open_form]
        return opened_reply(id_, plain.opened(f"{job['reason_said'] or plain.UNKNOWN_REASON} {nxt['said']}", plain.IF_PARKED,
                                              *actions))
    if job["state"] == "done" and job["kind"] == "fill_application":
        sent = conn.execute("SELECT submitted_at FROM application WHERE id = ?", (application,)).fetchone()
        if result.get("submitted") or sent is not None and sent["submitted_at"]:
            return opened_reply(id_, plain.opened(plain.SENT_GONE, None))
        if payload.get("submit") is not True:
            return opened_reply(id_, plain.opened(f"The form is filled and waits for Submit. {plain.FILLED_SAID}", plain.IF_FILLED,
                                                  *open_form))
        nxt = plain.need_next("went_through", application_id=application, posting_id=pid)
        return opened_reply(id_, plain.opened(f"{plain.WENT_SAID} {nxt['said']}", plain.IF_WENT,
                                              *(nxt["actions"] if application is not None else []), *open_form))
    return opened_reply(id_, plain.opened(plain.JOB_GONE.get(job["state"], plain.GONE_SAID), None))


class ReadIn(Body):
    """POST /api/notifications/read: the ids to mark read, or `all`, true, for every one listed (issue 456, §5)."""
    ids: list[StrictStr] | None = None
    all: StrictBool | None = None

    @model_validator(mode="after")
    def one(self):
        if (self.ids is None) == (self.all is None):
            raise ValueError("send ids or all, one of them")
        if self.all is False:
            raise ValueError("all, when sent, is true")
        if self.ids is not None and not self.ids:
            raise ValueError("ids names no notification")
        return self


# GET /api/applications/:id (issue 450, §5): the workspace in one read, built from the functions the classic console's
# reads of an application use: its list row (db.applications), the fixes (fixes_reply), the form (form_reply), the cost
# (db.application_cost), the submit and live views (apply.submit_view, apply.live_view), the revised page waiting
# (tailor.waiting_page), and Tonight's order (tonight_needs, tonight_split).

CORPUS_FILES = ("claims.yaml", "candidate.md", "resume-checks.yaml", "stories.yaml")   # with latex/*.tex: what Corpus reads
_CORPUS: dict = {"key": None, "corpus": None}
_CORPUS_LOCK = threading.Lock()


def corpus_key(config: Path) -> str:
    """The hash of every file tailor.Corpus reads from `config`, and the folder's own path: a new key when any changes."""
    h = hashlib.sha256(str(Path(config).resolve()).encode())
    for path in [*(Path(config) / name for name in CORPUS_FILES), *sorted((Path(config) / "latex").glob("*.tex"))]:
        if path.is_file():
            h.update(b"\0" + path.name.encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def shared_corpus():
    """The claims corpus (tailor.Corpus) for GET /api/applications/:id, read once a process and again only when a file
    it reads changes, keyed by their hashes (issue 450; the plan's B4: it must not load the corpus on each call)."""
    from jobagent.agents import tailor as tailor_agent
    config = Path(tailor_agent.CONFIG)
    key = corpus_key(config)
    with _CORPUS_LOCK:
        if _CORPUS["key"] != key:
            _CORPUS.update(key=key, corpus=tailor_agent.Corpus(config))
        return _CORPUS["corpus"]


@functools.cache
def printed_blocks() -> re.Pattern:
    """A page's sections and its roles' bullet blocks, in print order: review_inputs.HEADERS' roles, compiled once."""
    from jobagent.verify import review_inputs     # its PDF imports stay out of every other route
    return re.compile(rf"\\section\{{([^}}]*)\}}|\\({review_inputs.HEADERS})\s*\n\s*\\begin\{{cvbullets\}}(.*?)\\end\{{cvbullets\}}",
                      re.S)


def page_view(tex: Path | None, corpus) -> dict | None:
    """A page's printed bullets from the .tex its tailor compiled, in print order, by section and role (issue 450):
    `{sections: [{section, roles: [{role, bullets: [{key, text}]}]}]}`, `key` the bullet's bank ID, `text` as printed,
    a rewrite's own, else the bank's, null for an ID the bank no longer holds; a section that prints no bullet is left
    out. None with no .tex."""
    from jobagent.verify import review_inputs
    if tex is None or not tex.is_file():
        return None
    body = tex.read_text(encoding="utf-8").split("\\begin{document}", 1)[-1]
    sections: list[dict] = []
    for m in printed_blocks().finditer(body):
        if m[1] is not None:
            sections.append({"section": review_inputs.printed_text(m[1]).strip(), "roles": []})
            continue
        if not sections:
            sections.append({"section": "", "roles": []})
        bullets = [{"key": bid, "text": rewrite if changed else (corpus.bank[bid][1] if bid in corpus.bank else None)}
                   for bid, changed, rewrite in review_inputs.page_items(m[3])]
        sections[-1]["roles"].append({"role": corpus.roles.get(m[2], m[2]).splitlines()[0], "bullets": bullets})
    return {"sections": [s for s in sections if s["roles"]]}


def page_tex(stored: str | None) -> Path | None:
    """The .tex beside a stored page's PDF, only under out/ (resume_file's containment), else None."""
    pdf = db.file_under(stored, RESUME_ROOT or db.ROOT / "out") if stored else None
    return pdf.with_suffix(".tex") if pdf is not None else None


def bullets_changed(changes: dict | None) -> int | None:
    """How many bullets a revised page changes (tailor.page_changes): each added, dropped, moved or reworded, a swap's
    two counted, as Compare marks them; None for a page that kept no changes."""
    if not isinstance(changes, dict):
        return None
    return sum(len(changes.get(k) or []) for k in ("added", "dropped", "moved", "rewritten")) + 2 * len(changes.get("swapped") or [])


def workspace_revised(conn, posting_id: int, corpus) -> dict | None:
    """The revised page waiting beside the current one (§2.6): its job, its score (a page code built: its projection,
    `projected` true), how many bullets it changes, and its page view; None with none waiting."""
    from jobagent.agents import tailor as tailor_agent
    waiting = tailor_agent.waiting_page(conn, posting_id)
    if waiting is None:
        return None
    detail = db.get(conn, "job", waiting["job_id"])["result"]["detail"]
    return {"job_id": waiting["job_id"], "score": waiting["score"], "projected": bool(waiting.get("projected")),
            "changed": bullets_changed(detail.get("changes")), "page": page_view(page_tex(detail.get("pdf")), corpus)}


def workspace_posting(conn, posting_id: int) -> dict:
    """The posting as the workspace's Posting tab shows it: its company, title, location and every location of its
    group, its link and form link, state, verdict, fit, the verdict's one line why and the model's reason, the role,
    flags with their words, and the stored text."""
    row = db.with_copies(conn, [db.posting(conn, posting_id)])[0]
    places = list(dict.fromkeys(link["location"] for link in row["links"] if link["location"]))
    return {"id": row["id"], "company": row["company"], "title": row["title"], "location": row["location"],
            "locations": places, "url": row["url"], "apply_url": row["apply_url"], "state": row["state"],
            "archived_at": row["archived_at"], "verdict": row["triage_verdict"], "fit": db._queue_fit(row),
            "reason": row["verdict_line"], "rationale": row["triage_rationale"],
            "role": (row["triage_fields"] or {}).get("actually_about"), "role_kind": row["role_kind"],
            "flags": row["triage_flags"], "flags_said": row["triage_flags_said"], "jd_text": row["jd_text"]}


def workspace_review(row: dict, corpus) -> dict | None:
    """The page's review as its engine recorded it (v1, v2 or typed), open, with its score, verdict, model, the
    posting's flags in words beside the verdict (issue 410) and the Scorecard built from it; None with no review."""
    from jobagent.agents import tailor as tailor_agent
    stored = row["review"] or {}
    if not stored and row["review_score"] is None:
        return None
    return {"engine": stored.get("engine") or "v1", "score": row["review_score"], "verdict": row["review_verdict"],
            "model": row["review_model"], "flags_said": row["triage_flags_said"],
            "scorecard": tailor_agent.application_card(row, corpus) if stored else None, "stored": stored}


def fixes_reply(conn, application: dict, corpus=None) -> dict:
    """GET /api/applications/:id/fixes' reply (§5) for an application row; `corpus`, one already read."""
    from jobagent.agents import tailor as tailor_agent   # its PDF and yaml imports stay out of every other route
    choices = tailor_agent.fix_choices(conn, db.get(conn, "posting", application["posting_id"]), corpus)
    return {**choices, "refused_said": plain.revise_refused_said(choices["refused"])}   # in place of Revise (issue 407)


def tonight_order(conn, pol: dict, on: dict) -> list[dict]:
    """The applications in Tonight's order (§5, GET /api/tonight): those that wait in Needs you, oldest first, then
    the pages ready to send, almost ready and in motion, each once, as {application_id, company, title}."""
    needs = tonight_needs(conn, pol, db.latest_fill_jobs(conn))
    lanes, _ = tonight_split(conn, pol, {n["application_id"] for n in needs if n["stop"] == "went_through"}, on, order=True)
    out, seen = [], set()
    for item in [*needs, *(r for lane in ("ready", "almost", "moving") for r in lanes[lane])]:
        application = item["application_id"]
        if application is not None and application not in seen:
            seen.add(application)
            out.append({"application_id": application, "company": item["company"], "title": item["title"]})
    return out


def neighbours(order: list[dict], application_id: int) -> tuple[dict | None, dict | None]:
    """The previous and the next application in Tonight's order; one not in it (sent, say) has no previous, and the
    first of Tonight's order as its next."""
    ids = [o["application_id"] for o in order]
    if application_id not in ids:
        return None, order[0] if order else None
    at = ids.index(application_id)
    return (order[at - 1] if at else None), (order[at + 1] if at + 1 < len(order) else None)


BUILT_KINDS = ("tailor_resume", "revise_resume")   # the jobs whose passes History shows (issue 654)


def workspace_built(conn, posting: dict) -> dict | None:
    """The job the classic console's Layers opens for a posting (`layersJob`, issue 654, §5): the newer of its newest
    tailor_resume and, on a tailored posting, its newest revise_resume, as {job_id, kind}, else None. One statement."""
    kinds = BUILT_KINDS if posting["state"] == "tailored" else BUILT_KINDS[:1]
    found = conn.execute(f"""SELECT id, kind FROM job WHERE kind IN ({', '.join('?' * len(kinds))})
                             AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC LIMIT 1""",
                         (*kinds, posting["id"])).fetchone()
    return {"job_id": found["id"], "kind": found["kind"]} if found else None


def workspace(conn, application_id: int, pol: dict) -> dict:
    """GET /api/applications/:id (issue 450, §5): the workspace in one read."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    found = db.applications(conn, only=application_id)
    if not found or found[0]["posting_id"] is None:
        raise HTTPException(404, NO_APPLICATION)
    row, corpus = found[0], shared_corpus()
    posting = workspace_posting(conn, row["posting_id"])
    with db.read_once():                             # the fills read once for the order and the row
        on = db.page_jobs(conn)
        order = tonight_order(conn, pol, on)
        fill_job = db.latest_fill_jobs(conn).get(row["posting_id"])
    mine = jobs.with_pass(conn, [{**j, **plain.kind_said(j["kind"])} for j in on.get(row["posting_id"], [])])
    submit = apply_agent.submit_view(conn, row)
    revised = workspace_revised(conn, row["posting_id"], corpus)
    previous, following = neighbours(order, application_id)
    working = next((j["kind"] for j in mine if j["state"] in db.MOVING_STATES), None)
    step = plain.workspace_step(
        sent=row["submitted_at"] is not None, triaged=posting["verdict"] is not None, page=bool(row["resume_path"]),
        reviewed=row["review_score"] is not None, projected=db.projected_page(conn, row["posting_id"], row["resume_path"]) is not None,
        filled=apply_agent.trace_view(row["answers"]) is not None, verdict=row["review_verdict"], working=working,
        tailor_parked=any(j["kind"] == "tailor_resume" and j["state"] == "needs_input" for j in mine),
        revised=revised is not None, ask=submit["ask"], browser=submit["browser"], screen=submit["screen"],
        next_company=(following or {}).get("company"), has_next=following is not None)
    return {"id": row["id"], "posting_id": row["posting_id"], "company": row["company"], "title": row["title"],
            "variant": row["variant"], "submitted_at": row["submitted_at"], "outcome": row["outcome"],
            "has_page": bool(row["resume_path"]), "outside_said": row["outside_said"], "posting": posting,
            "review": workspace_review(row, corpus), "fixes": fixes_reply(conn, row, corpus),
            "form": form_reply(conn, application_id), "form_page": form_pages(conn, [row])[row["id"]],
            "fill": apply_agent.trace_view(row["answers"]), "fill_job_id": fill_job,
            "cost": db.application_cost(conn, application_id), "submit": submit,
            "live": live_said(apply_agent.live_view(conn, application_id)), "revised": revised,
            "page": page_view(page_tex(row["resume_path"]), corpus), "jobs": mine, **step,
            "previous": previous, "next": following, "built": workspace_built(conn, posting),
            **by_hand_mark(row, pol), **draft_price(conn, row)}


def draft_price(conn, row: dict) -> dict:
    """The workspace's `draft_estimate` (§5, A quote kept with its job; issue 2187): what Draft again costs with the
    company's notes call in it, only while its job would make one, under a writer that reads the notes; else {}, and the
    Ask quotes tailor_answer's own estimate."""
    from jobagent import research
    from jobagent.agents import tailor as tailor_agent
    if row["submitted_at"] is not None or tailor_agent.answer_writer() not in ("topics", tailor_agent.WHOLE):
        return {}
    company_id = db.get(conn, "posting", row["posting_id"]).get("company_id")
    if company_id is None or not research.notes_due(db.get(conn, "company", company_id)):
        return {}
    return {"draft_estimate": db.draft_with_notes_estimate(conn)}


def by_hand_mark(row: dict, pol: dict) -> dict:
    """A listed company's page's `by_hand_priority`, its place on policy.by_hand_companies, so the workspace offers no
    server fill on it (issue 932; refuse_by_hand); {} for any other page."""
    return {k: v for k, v in db.with_priority([{"company": row["company"]}], pol)[0].items() if k == "by_hand_priority"}


# GET /api/applications/:id/compare (issue 451, §5): the current page and the revised one compared bullet by bullet in
# Python, from their page views; each bullet that differs gets one mark. What was asked for is read apart, from the
# revise job's record and the two pages: no mark comes from a fix.

def printed_entries(view: dict) -> dict[tuple, dict]:
    """A page view's bullets, each by its identity (its bank ID, and which time it prints, so an ID printed twice stays
    two bullets), with its section, role, place under that role from 1, its text and its order on the page."""
    out, seen, order = {}, {}, 0
    for s in view["sections"]:
        for r in s["roles"]:
            for place, b in enumerate(r["bullets"], 1):
                n = seen[b["key"]] = seen.get(b["key"], 0) + 1
                out[(b["key"], n)] = {"key": b["key"], "text": b["text"], "section": s["section"], "role": r["role"],
                                      "place": place, "order": order}
                order += 1
    return out


def word_runs(before: str | None, after: str | None) -> list[dict]:
    """A reworded bullet's words as runs, in order: `same`, `removed` (only on the current page) and `added` (only on the
    revised one), each run its words joined by a space."""
    a, b = (before or "").split(), (after or "").split()
    runs: list[dict] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        parts = [("same", a[i1:i2])] if op == "equal" else [("removed", a[i1:i2]), ("added", b[j1:j2])]
        runs += [{"kind": kind, "text": " ".join(words)} for kind, words in parts if words]
    return runs


def compare_pages(current: dict, revised: dict) -> list[dict]:
    """Every bullet that differs between two page views, each with exactly one mark (issue 451): `added`, only on the
    revised page; `removed`, only on the current one; `moved`, under another section or role, or out of its order among
    the bullets its role keeps on both pages (those outside the longest run kept in order), with `from` and `to`, each
    {section, role, place}, and its word runs too when its words changed as well; `reworded`, in its place with other
    words, with its `runs`. An unchanged bullet has none. In the revised page's order, a removed bullet after the
    revised page's, in the current page's order."""
    before, after = printed_entries(current), printed_entries(revised)
    both = [k for k in after if k in before]
    where = lambda e: (e["section"], e["role"])
    out_of_order: set = set()
    for spot in dict.fromkeys(where(after[k]) for k in both):
        mine = [k for k in both if where(after[k]) == spot and where(before[k]) == spot]
        was = sorted(mine, key=lambda k: before[k]["order"])
        kept = set()
        for block in difflib.SequenceMatcher(None, was, mine, autojunk=False).get_matching_blocks():
            kept.update(was[block.a:block.a + block.size])
        out_of_order |= set(mine) - kept
    place = lambda e: {"section": e["section"], "role": e["role"], "place": e["place"]}
    marks = []
    for k, e in after.items():
        shown = {"key": e["key"], "text": e["text"], "section": e["section"], "role": e["role"], "place": e["place"]}
        if k not in before:
            marks.append((e["order"], 0, {"mark": "added", **shown}))
            continue
        b = before[k]
        reworded = (b["text"] or "") != (e["text"] or "")
        if where(b) != where(e) or k in out_of_order:
            marks.append((e["order"], 0, {"mark": "moved", **shown, "from": place(b), "to": place(e),
                                          **({"runs": word_runs(b["text"], e["text"])} if reworded else {})}))
        elif reworded:
            marks.append((e["order"], 0, {"mark": "reworded", **shown, "runs": word_runs(b["text"], e["text"])}))
    marks += [(len(after), b["order"], {"mark": "removed", "key": b["key"], "text": b["text"], "section": b["section"],
                                        "role": b["role"], "place": b["place"]}) for k, b in before.items() if k not in after]
    return [m for _, _, m in sorted(marks, key=lambda x: x[:2])]


CODE_DID = {"drop": "dropped {target}", "swap": "swapped in {with} for {target}",
            "move": "moved {target} to the top of its heading", "add": "added {with}"}   # tailor.fixes_applied's `what`


def asked_fixes(fixes: list[dict]) -> list[dict]:
    """The fixes the user ticked as Revise lists them: a swap across roles, its drop and its add paired by `split`
    (scorecard.split_pairs), one swap (scorecard.whole_swap) that keeps its `split` (issue 635)."""
    from jobagent.verify import scorecard
    pairs, out, seen = scorecard.split_pairs(fixes), [], set()
    for f in fixes:
        key = f.get("split")
        if key in pairs:
            if key not in seen:
                seen.add(key)
                out.append({**scorecard.whole_swap(*pairs[key]), "split": key})
            continue
        out.append(dict(f))
    return out


def asked_for(detail: dict, current: dict, revised: dict, names) -> list[dict]:
    """What was asked for (issue 451): each fix the user ticked, then the user's own words, each `done` or `not_done` with why. A fix
    is done when the revised page shows it, read from the two pages by its bullets' IDs: a drop's bullet gone, an add's
    there, a swap's both, a move's bullet higher under its heading, a rewrite's other words, a trim's fewer; its why
    then says who made it, from the revise job's record (`passes[].applied`: code), else the tailor. The user's words are done
    unless a pass recorded the tailor refusing them (`passes[].change_refused`)."""
    before, after = printed_entries(current), printed_entries(revised)
    on = lambda entries, bid: next((e for (k, n), e in entries.items() if k == bid and n == 1), None)
    text = lambda bid: next((e["text"] for e in (on(before, bid), on(after, bid)) if e and e["text"]), None) \
        or (names.text(bid) if bid else None)
    passes = [p for p in detail.get("passes") or [] if isinstance(p, dict)]
    by_code = {a.get("what") for p in passes for a in p.get("applied") or [] if isinstance(a, dict)}
    out = []
    for f in asked_fixes(detail.get("fixes") or []):
        action, target, into = f.get("action"), f.get("target_id"), f.get("with")
        was, now = on(before, target), on(after, target)
        why = plain.not_done_said(
            action, text(target), text(into), target_after=now is not None, into_after=on(after, into) is not None,
            higher=bool(was and now and (was["section"], was["role"]) == (now["section"], now["role"]) and now["place"] < was["place"]),
            reworded=bool(was and now and (was["text"] or "") != (now["text"] or "")),
            shorter=bool(was and now and len((now["text"] or "").split()) < len((was["text"] or "").split())))
        halves = {CODE_DID["drop"].format(target=target), CODE_DID["add"].format(**{"with": into})}   # a split swap's
        coded = ((CODE_DID[action].format(target=target, **{"with": into}) in by_code if action != "swap" or not f.get("split")
                  else halves <= by_code) if action in CODE_DID else False)
        out.append({"kind": "fix", "action": action, "said": plain.fix_asked_said(action, text(target), text(into)),
                    "serves": names.replace(f.get("serves") or ""), "status": "not_done" if why else "done",
                    "status_said": plain.STATUS_SAID["not_done" if why else "done"],
                    "why": why or (plain.DONE_BY_CODE if coded else plain.DONE_BY_TAILOR)})
    if detail.get("change"):
        refused = next((p["change_refused"] for p in passes if p.get("change_refused")), None)
        out.append({"kind": "words", "action": None, "said": detail["change"], "serves": "",
                    "status": "not_done" if refused else "done", "status_said": plain.STATUS_SAID["not_done" if refused else "done"],
                    "why": refused or plain.WORDS_FOLLOWED})
    return out


def compare_scores(conn, row: dict, detail: dict, waiting: dict) -> dict:
    """Both pages' scores: the current page's review, or its projection while a structural Revise's page has no review of
    its own, or the score the revise started from; the revised page's review, or its projection, marked `projected`, with
    `projection`, what the fixes projected before its review read it."""
    from_code = db.projected_page(conn, row["posting_id"], row["resume_path"]) if row["review_score"] is None else None
    current = {"score": row["review_score"] if row["review_score"] is not None else from_code if from_code is not None
               else detail.get("earlier_score"), "verdict": row["review_verdict"], "projected": from_code is not None}
    computed = (detail.get("revised_review") or {}).get("computed") or {}
    projected = bool(waiting.get("projected"))
    revised = {"score": waiting["score"], "verdict": None if projected else computed.get("verdict"), "projected": projected,
               "projection": None if projected else detail.get("projected")}
    return {"current": current, "revised": revised}


def compare_measured(detail: dict) -> str | None:
    """The line the classic console shows above What changed (§6): the two reviews' measured effect, with "Factors not
    compared" when either scored no factors; "not measured" for a revise that kept no earlier review (before UI 2) or
    whose two reviews weren't scored alike or read different requirement lists, as the classic console's scorecard says
    (issue 635); None for a page no review has read yet, which is projected."""
    from jobagent.verify import scorecard
    if "earlier_review" not in detail or detail.get("earlier_review") is None:
        return scorecard.NO_EARLIER
    revised = detail.get("revised_review") or (detail.get("columns") or {}).get("review")
    if not revised:
        return None
    found = scorecard.measured(detail["earlier_review"], revised)
    return found["line"] if found else scorecard.NO_EARLIER


def compare(conn, application_id: int) -> dict:
    """GET /api/applications/:id/compare (issue 451, §5): the current page and the revised one waiting, compared."""
    from jobagent.agents import tailor as tailor_agent
    found = conn.execute("SELECT * FROM application WHERE id = ?", (application_id,)).fetchone()
    row = db.decode("application", found) if found else None
    if row is None or row["posting_id"] is None:
        raise HTTPException(404, NO_APPLICATION)
    waiting = tailor_agent.waiting_page(conn, row["posting_id"])
    if waiting is None:
        raise HTTPException(409, plain.NO_REVISED)
    detail = db.get(conn, "job", waiting["job_id"])["result"]["detail"]
    corpus = shared_corpus()
    current, revised = page_view(page_tex(row["resume_path"]), corpus), page_view(page_tex(detail.get("pdf")), corpus)
    for which, view in (("current", current), ("revised", revised)):
        if view is None:
            raise HTTPException(409, plain.PAGE_UNREAD.format(which=which))
    names = tailor_agent.view_names(corpus, detail.get("last_reply"))
    marks = compare_pages(current, revised)
    for m in marks:
        m["said"] = plain.mark_said(m, names.role)
    counts = {k: sum(m["mark"] == k for m in marks) for k in plain.MARKS}
    scores = compare_scores(conn, row, detail, waiting)
    notes = ([plain.PROJECTED_SAID] if scores["revised"]["projected"] else []) + ([detail["fallback"]] if detail.get("fallback") else [])
    return {"application_id": application_id, "job_id": waiting["job_id"], "counts": {"total": len(marks), **counts},
            "count_said": plain.compare_count_said(counts), "scores": scores,
            "scores_said": plain.compare_scores_said(scores["current"], scores["revised"]), "measured": compare_measured(detail),
            "notes": notes, "changes": marks, "asked": asked_for(detail, current, revised, names),
            "current": current, "revised": revised}


def save_nightly(conn, body: NightlyIn) -> dict:
    """PUT /api/nightly (#67, §5): a start equal to its end is a 422, and so is on with no budget, saying to set one; else the switch is saved, the night
    whose run it already queued kept, and GET's reply returned."""
    if body.start == body.end:
        raise HTTPException(422, SAME_HOURS)
    if body.on and body.budget is None:
        raise HTTPException(422, NO_NIGHT_BUDGET)
    db.save_nightly(conn, {"enabled": int(body.on), "starts": body.start, "ends": body.end, "budget": body.budget})
    return nightly_view(conn)


class LinkIn(Body):
    url: str | None = None                           # a pasted application link; none to find the form (#70, §5)


class StateIn(Body):
    state: Literal[db.POSTING_STATES]                # a state outside §1 is a 422; one the rules refuse, 409


ARCHIVE_MANY = 500                                   # the most ids one POST /api/postings/archive takes (issue 458, §5)


class ArchiveManyIn(Body):
    ids: list[StrictInt]                             # the ticked postings (issue 458, §5)

    @model_validator(mode="after")
    def some(self):
        if not self.ids:
            raise ValueError("ids names no posting to archive")
        if len(self.ids) > ARCHIVE_MANY:
            raise ValueError(f"ids names more than {ARCHIVE_MANY} postings; archive at most {ARCHIVE_MANY} at once")
        return self


class TriageAllIn(Body):
    posting_ids: list[StrictInt]                     # the ones GET /api/triage-all listed (#32, §5)
    now: StrictBool | None = None                    # as Paid's, for every triage it queues (issue 2077)

    @model_validator(mode="after")
    def some(self):
        if not self.posting_ids:
            raise ValueError("posting_ids names no posting to triage")
        return self


TAILOR_MANY = 50                                     # the most postings one /api/tailor-all takes (issue 2078, §5)
TOO_MANY = f"posting_ids names more than {TAILOR_MANY} postings; tailor at most {TAILOR_MANY} at once"


class TailorAllIn(Body):
    # the ticked postings (issue 2078, §5), each an integer SQLite holds, so none fails with some queued (issue 2420)
    posting_ids: list[Annotated[StrictInt, Field(ge=-2**63, lt=2**63)]]
    now: StrictBool | None = None                    # as Paid's, for every tailor it queues (issue 2077)

    @model_validator(mode="after")
    def some(self):
        if not self.posting_ids:
            raise ValueError("posting_ids names no posting to tailor")
        if len(self.posting_ids) > TAILOR_MANY:
            raise ValueError(TOO_MANY)
        return self


def posting_filters(state: Literal[db.POSTING_STATES] | None = None, verdict: Literal[db.VERDICT_VALUES] | None = None,
                    company: str | None = None, q: str | None = None, just_under: bool = False,
                    decided_by: Literal[db.GROUP_VALUES["decided_by"]] | None = None,
                    location_read: Literal[db.GROUP_VALUES["location_read"]] | None = None,
                    score_check: Literal[db.SCORE_CHECK] | None = None,
                    evidence_read: Literal[db.GROUP_VALUES["evidence_read"]] | None = None,
                    added_by: Literal[db.GROUP_VALUES["added_by"]] | None = None, hide_skipped: bool = False,
                    hide_skip_blocked: bool = False, has_note: bool = False, dropped: bool = False) -> dict:
    """The Postings filters, one list for GET /api/postings and GET /api/triage-all (§5); a value outside these is a 422.
    hide_skipped leaves gate 1's skips out (issue 171); hide_skip_blocked leaves out every posting whose verdict is skip
    or blocked, whoever decided it, as the console's tables always do (issue 396, §6); has_note keeps only the postings
    with a live note (issue 835); dropped keeps only the postings the user dropped, whatever their verdict (issue 1686). A
    request that sends none of them gets them all, as before."""
    return {"state": state, "verdict": verdict, "company": company, "q": q, "just_under": just_under,
            "decided_by": decided_by, "location_read": location_read, "score_check": score_check,
            "evidence_read": evidence_read, "added_by": added_by, "hide_skipped": hide_skipped,
            "hide_skip_blocked": hide_skip_blocked, "has_note": has_note, "dropped": dropped}


def given(text: str | None) -> str | None:
    """A string field as POST /api/ingest reads it: stripped, a blank one absent (§5)."""
    return (text or "").strip() or None


def classify(url: str | None) -> tuple[str, str | None]:
    """(kind, ats) for a link, as POST /api/ingest routes it and GET
    /api/ingest/check answers (§5): posting or board, with its ATS, for the three
    ATS shapes; linkedin for linkedin.com or any subdomain; other for any other
    http(s) URL; invalid for a missing, blank or non-http(s) one, or one that
    won't parse as a URL."""
    text = given(url)
    if text is None or not http_url(text):
        return "invalid", None
    try:
        found = ats.recognize(text)
        host = (urlsplit(text).hostname or "").lower()
    except ValueError:                               # "http://[x" and the like: no URL at all
        return "invalid", None
    if found is not None:
        return ("posting" if found[2] is not None else "board"), found[0]
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "linkedin", None
    return "other", None


# /jobs/view/<id>/... or /jobs/view/<slug>-<id>/...: the digits after the segment's last hyphen (§5)
LINKEDIN_VIEW = re.compile(r"^/jobs/view/(?:[^/]*-)?(\d+)(?:/|$)", re.I)


def canonical_link(url: str) -> str:
    """A pasted posting's link as its url (§5): the scheme and host lowercased,
    the fragment and utm_* parameters dropped, the path and the rest of the
    query as written; a LinkedIn job link, /jobs/view/<id> or
    /jobs/view/<slug>-<id>, becomes https://www.linkedin.com/jobs/view/<id>,
    and a view segment that doesn't end in digits stays as written."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        job = LINKEDIN_VIEW.match(parts.path)
        current = parse_qs(parts.query).get("currentJobId", [""])[0]
        if job is None and parts.path.lower().startswith("/jobs/") and current.isascii() and current.isdigit():
            job = re.match(r"(\d+)", current)
        if job is not None:
            return f"https://www.linkedin.com/jobs/view/{job[1]}"
    kept = [kv for kv in parts.query.split("&") if kv and not kv.partition("=")[0].lower().startswith("utm_")]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, "&".join(kept), ""))


def pasted_url(text: str) -> str:
    """The url of a pasted posting with no link: its cleaned text, whitespace
    collapsed and case folded, hashed (§5)."""
    return "pasted:" + hashlib.sha256(" ".join(text.split()).casefold().encode()).hexdigest()


def description(jd: str) -> str:
    """A pasted description, cleaned (ats.clean) and within JD_LENGTH; else ValueError, in words (§5)."""
    text = ats.clean(jd)
    if len(text) < JD_LENGTH[0]:
        raise ValueError(TOO_SHORT)
    if len(text) > JD_LENGTH[1]:
        raise ValueError(TOO_LONG)
    return text


def route_ingest(body: IngestIn) -> tuple[str, dict]:
    """What POST /api/ingest does with a body (§5): ("ingest_url", its payload)
    for one of the three ATS posting shapes, or ("paste", the posting) for a
    pasted job description, alone or with a LinkedIn or other link. Anything
    else is refused: ValueError says what to do instead."""
    url, jd, name = given(body.url), given(body.jd_text), given(body.company_name)
    title, location, allow = given(body.title), given(body.location), body.allow_duplicate is True
    if url is None and jd is None:
        raise ValueError(NOTHING)
    kind = classify(url)[0] if url is not None else None
    if kind == "invalid":
        raise ValueError(NOT_A_URL)
    if kind == "posting":
        if jd is not None or location is not None or allow:
            raise ValueError(LINK_ALONE)
        return "ingest_url", {"url": url, **({"company_name": name} if name else {}), **({"title": title} if title else {})}
    if kind == "board":
        raise ValueError(BOARD)
    if jd is None:
        raise ValueError(LINKEDIN if kind == "linkedin" else OTHER_SITE)
    if name is None:
        raise ValueError("company_name is required for a pasted job description")
    if title is None:
        raise ValueError("title is required for a pasted job description")
    text = description(jd)
    return "paste", {"url": canonical_link(url) if url is not None else pasted_url(text), "company": name,
                     "title": title, "location": location, "jd": text, "allow_duplicate": allow}


def chain_triage(conn, payload: dict, night: str | None) -> int:
    """A chain triage at console priority (§2.1, The chain): with night, overnight and claimable
    from that start (Overnight); without, now."""
    return jobs.enqueue(conn, "triage_posting", {**payload, db.CHAIN: True}, priority=CONSOLE_PRIORITY,
                        overnight=night is not None, run_after=night)


ASK_TRIAGE = "Adding it starts a triage, a model call, of a posting the poller found."   # §5 (#32, fix round 1)


def paid_add(conn, known: dict | None) -> bool:
    """Would adding this known posting again start a paid chain triage (#32, fix round 1; §5)? Only for a posting the
    poller found (one you added comes back untriaged and starts nothing): it is archived and not expired, so it comes back
    with a chain triage; its triage is pending and not running, so the add lifts it into a chain; or it is untriaged with
    none pending, so the add (or, for a link, its ingest_url) queues a chain triage."""
    if known is None or known["source"] == "manual":
        return False
    if known["archived_at"] is not None:
        return known["state"] != "expired"
    if pending := db.pending_triage(conn, known["id"]):
        return pending["state"] != "running"           # a running one is left as it runs (lifted)
    return bool(db.triage_payloads(conn, posting_id=known["id"], started=True))


def ask_before_triage(conn, known: dict | None, confirmed: bool) -> None:
    """The add's 409 that asks first (#32, fix round 1; §5): {message, confirm: "triage_posting", posting}, raised before
    anything is written or queued, unless the request carries confirm."""
    if not confirmed and paid_add(conn, known):
        raise HTTPException(409, ask_body(conn, known))


def ask_body(conn, known: dict) -> dict:
    """The 409's body that asks before a paid triage of the poller's posting (#32, fix round 1; issue 1017; §5)."""
    return {"message": ASK_TRIAGE, "confirm": "triage_posting",
            "posting": {"id": known["id"], "title": known["title"], "company": db.posting_company(conn, known["id"])}}


def paste(conn, posting: dict, night: str | None = None, *, confirmed: bool = False, hold: bool = False) -> dict:
    """Write a pasted posting, in one transaction (§5). A url already in
    posting writes nothing: a pending triage job is lifted and returned, and one
    still discovered with none pending starts its triage; a near duplicate by company and title is a 409 unless
    allow_duplicate; otherwise the company is found by name, keeping its status,
    or inserted dormant, so a paste never adds a company to polling or
    discovery, and the posting is written with source manual, checked for the two hard stops and otherwise left
    untriaged: triage runs only when you ask. {job_id, posting_id, created, blocked}, and pending for a
    known url; a known url you added yourself starts no triage either. A known
    url that is archived is brought back (bring_back), unarchived: true. Every triage it enqueues or
    lifts is a chain job, overnight from `night` when given, else now (§2.1, The chain, Overnight). With `hold`, an auto
    add while nothing runs tonight, it enqueues and lifts nothing and asks nothing (held_add; §5, #169)."""
    with db.transaction(conn):
        known = db.posting_by_url(conn, posting["url"])
        if not hold:
            ask_before_triage(conn, known, confirmed)    # a paid triage of the poller's posting: asked first (#32)
        if known is not None and known["archived_at"] is not None:   # you added it again: it comes back (§5)
            return unarchived(conn, known, chain=True, night=night, hold=hold)
        if known is not None and hold:
            return held_add(conn, known)
        if known is not None:
            if pending := lifted(conn, known["id"], chain=True, night=night):
                return {"job_id": pending["id"], "posting_id": known["id"], "created": False,
                        "pending": pending["state"]}
            found = [] if known["source"] == "manual" else db.triage_payloads(conn, posting_id=known["id"], started=True)
            job_id = chain_triage(conn, found[0], night) if found else None   # you started it (§2.1); yours waits for you
            return {"job_id": job_id, "posting_id": known["id"], "created": False, "pending": None}
        if not posting["allow_duplicate"] and (like := db.postings_like(conn, posting["company"], posting["title"])):
            raise HTTPException(409, {"message": DUPLICATE, "postings": like})
        company = db.company_by_name(conn, posting["company"])
        company_id = company["id"] if company else db.insert(conn, "company", {"name": posting["company"],
                                                                               "status": "dormant"})
        (posting_id,) = db.add_postings(conn, company_id, [{
            "url": posting["url"], "title": posting["title"], "location": posting["location"],
            "jd": posting["jd"], "remote": None}], source="manual")["new"]
        blocked = triage.block_on_add(conn, posting_id)   # the two hard stops, now; nothing else runs
    return {"job_id": None, "posting_id": posting_id, "created": True, "blocked": blocked}


def select(conn, posting: dict, variant: str | None, *, states: tuple = TAILORABLE, anyway: bool = False,
           cleared_archive: str | None = None) -> int:
    """POST /api/tailor on a posting, inside the caller's transaction (§1, §5): a
    variant given overwrites what triage wrote, while no application has been
    sent; a pending tailor job is lifted and returned; otherwise the posting goes
    to queued and a job is enqueued at console priority, its payload recording the state
    the pick found and the archive mark it cleared (`cleared_archive`, a paste's), so
    Cancel puts both back (db.PICKED_FROM; §2.1, Cancelling)."""
    # Recorded only when this pick moves the posting or clears its archive mark: one already queued and live (a tailor
    # that failed or was dismissed, or a pick by an earlier run) records nothing, so Cancel falls back to the verdict,
    # never queued with no tailor (fix round 5); a paste of an archived queued posting records both, so Cancel puts it
    # back queued and archived, as it was (fix round 6).
    picked = None if posting["state"] == "queued" and not cleared_archive else \
        {"state": posting["state"], **({"archived_at": cleared_archive} if cleared_archive else {})}
    posting_id = posting["id"]
    pending = refuse_untailorable(conn, posting, variant, states)
    if variant:
        db.update(conn, "posting", posting_id, {"variant": variant})
    db.update(conn, "posting", posting_id, {"state": "queued"})
    if pending:
        raise_priority(conn, pending["id"])
        mark_chain(conn, pending["id"])              # a waiting tailor ends with its review too (§2.1, The chain)
        return pending["id"]
    refuse_past_tailor_limit(conn)                   # a lifted one above counts as none (issue 538)
    return jobs.enqueue(conn, "tailor_resume", {"posting_id": posting_id, db.CHAIN: True, **({"skip_knockout": True} if anyway else {}),
                                                **({db.PICKED_FROM: picked} if picked else {})},
                        priority=CONSOLE_PRIORITY)


def refuse_untailorable(conn, posting: dict, variant: str | None, states: tuple) -> dict | None:
    """select's refusals but the minute's limit, writing nothing, so GET /api/tailor-all says them ahead (§5, issue
    2078). The posting's pending tailor, which select lifts, or None."""
    posting_id = posting["id"]
    refuse_archived(posting)
    refuse_unfilled(conn, posting)
    if posting["state"] not in states:
        raise HTTPException(409, f"This posting is {state_said(posting)}; it can't be tailored.")
    if db.sent_application(conn, posting_id):
        raise HTTPException(409, "This posting has a sent application; its resume can't change.")
    if revising := db.pending_revise(conn, posting_id):  # its landing would cancel this one (§2.6, §5)
        refuse_while_waiting(conn, revising, posting_id)
        raise HTTPException(409, f"This posting's revise job is {job_state_said(conn, revising)}; let it finish or dismiss it.")
    pending = db.pending_tailor(conn, posting_id)
    if pending and pending["state"] == "needs_input":
        raise HTTPException(409, "This posting's tailor job is parked; run it again.")
    if pending and pending["state"] == "running" and variant and variant != posting["variant"]:
        raise HTTPException(409, f"This posting is being tailored now, as variant {posting['variant']}.")
    return pending


TAILOR_LIMIT = ("{queued} tailors were queued in the last minute, and policy.tailors_per_minute allows {limit}. "
                "Nothing was queued; wait a minute, then tailor again.")   # §5, issue 538
TAILOR_LIMIT_LISTED = "Over the limit of {limit} tailors a minute; tailor it in a minute."   # one of a list (issue 2420)


def tailors_last_minute(conn) -> int:
    """The tailor jobs POST /api/tailor, tailor-all, tailor-anyway and a pasted posting queued in the last 60 seconds (§5, issue
    538): `select`'s, tailor_resume at CONSOLE_PRIORITY with no parent; triage's own successors have one."""
    return conn.execute(f"""SELECT COUNT(*) FROM job WHERE kind = 'tailor_resume' AND parent_job_id IS NULL
                            AND priority = ? AND created_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-60 seconds')""",
                        (CONSOLE_PRIORITY,)).fetchone()[0]


def refuse_past_tailor_limit(conn) -> None:
    """The 429 once policy.tailors_per_minute tailors were queued in the last 60 seconds, raised inside the caller's
    transaction, so a refused tailor writes nothing (§5, §7; issue 538)."""
    limit = llm.tailors_per_minute()
    if (queued := tailors_last_minute(conn)) >= limit:
        raise HTTPException(429, TAILOR_LIMIT.format(queued=queued, limit=limit))


TRIAGE_PENDING = "A triage of this posting is still pending. Wait for it to finish, then tailor."   # §5


def tailorable(conn, posting: dict) -> tuple:
    """POST /api/tailor's states for this posting (§5): TAILORABLE, and discovered too for an untriaged one, whatever
    its source (every source since Nov 12, #32), unless its triage is still pending, a 409 naming the job
    (the check of 22e8b23)."""
    if posting["state"] != "discovered" or posting["triage_verdict"] is not None:
        return TAILORABLE
    if pending := db.pending_triage(conn, posting["id"]):
        raise HTTPException(409, TRIAGE_PENDING.format(job=pending["id"]))
    return (*TAILORABLE, "discovered")


def listed_states(conn, posting: dict) -> tuple:
    """A posting's states for the list's tailor (§5, issue 2078), as the single route's, once nothing refuses it: the
    single route's refusals, and a tailor still to finish, which that route lifts and a list never touches."""
    states = tailorable(conn, posting)
    if refuse_untailorable(conn, posting, None, states):
        refuse_while_tailoring(conn, posting["id"])
    return states


def left_out(conn, posting_id: int, said: str) -> dict:
    """A posting the list's tailor refused, by name: {id, company, title, said}, the names null for an unknown id."""
    row = conn.execute("SELECT c.name, p.title FROM posting p LEFT JOIN company c ON c.id = p.company_id WHERE p.id = ?",
                       (posting_id,)).fetchone()
    return {"id": posting_id, "company": row and row[0], "title": row and row[1], "said": said}


def tailor_all(conn, posting_ids: list[int], now: bool | None = None) -> dict:
    """POST /api/tailor-all (issue 2078, §5): each posting through POST /api/tailor's own rule (select), with its own
    version, in one transaction a posting, so one refused changes nothing of the others. An id named twice is tried
    once, and a posting whose tailor is pending is refused, never lifted. policy.tailors_per_minute holds as it does for
    single tailors. With `now` each goes at once (at_once). {queued, job_ids, refused}."""
    job_ids, refused = [], []
    for posting_id in dict.fromkeys(posting_ids):
        try:
            with db.transaction(conn):
                posting = db.get(conn, "posting", posting_id)
                job_id = select(conn, posting, None, states=listed_states(conn, posting))
                at_once(conn, job_id, now)
        except HTTPException as e:
            said = TAILOR_LIMIT_LISTED.format(limit=llm.tailors_per_minute()) if e.status_code == 429 else e.detail
            refused.append(left_out(conn, posting_id, said))   # the limit's own sentence says nothing was queued
        except db.MissingRow:
            refused.append(left_out(conn, posting_id, GONE_ROW))
        else:
            job_ids.append(job_id)
    return {"queued": len(job_ids), "job_ids": job_ids, "refused": refused}


def tailor_all_forecast(conn, posting_ids: list[int]) -> dict:
    """GET /api/tailor-all (issue 2078, §5): what POST /api/tailor-all would do with these postings, writing and
    spending nothing: the ones it would tailor, the ones left out and why, the range for all of them at each price, and
    what is left of today's budget."""
    go, out = [], []
    limit, recent = llm.tailors_per_minute(), tailors_last_minute(conn)
    for posting_id in dict.fromkeys(posting_ids):
        try:
            listed_states(conn, db.get(conn, "posting", posting_id))
        except HTTPException as e:
            out.append(left_out(conn, posting_id, e.detail))
        except db.MissingRow:
            out.append(left_out(conn, posting_id, GONE_ROW))
        else:
            if recent + len(go) >= limit:   # the ones before it in the list fill the minute (issue 538)
                out.append(left_out(conn, posting_id, TAILOR_LIMIT_LISTED.format(limit=limit)))
            else:
                go.append(posting_id)
    pol = llm.policy()
    budget = llm.budget(conn, pol)                   # a console job's room: the ceiling and its overdraft (§2.1, Budget)
    left = max(0.0, budget["ceiling"] + budget["overdraft"] - budget["spent"] - llm.outstanding(conn, None))
    full = db.estimates(conn, ("tailor_resume",))["tailor_resume"]
    return {"postings": len(go), "posting_ids": go, "left_out": out, "left": round(left, 6),
            "half": tailor_price(len(go), full["half"], left), "full": tailor_price(len(go), full, left)}


def tailor_price(postings: int, estimate: dict, left: float) -> dict:
    """The list's price from one tailor's estimate (issue 2078, §5): {low, high, wait, said}, the range times the
    postings, how many would wait for tomorrow, those past what is `left` at the usual cost, and the budget's sentence.
    The first three are null while no tailor has run."""
    cost = estimate["cost"]
    wait = None if cost is None else 0 if cost <= 0 else max(0, postings - int(left / cost + 1e-9))
    low, high = (None if estimate[k] is None else round(estimate[k] * postings, 6) for k in ("low", "high"))
    return {"low": low, "high": high, "wait": wait, "said": budget_left_said(postings, wait, left)}


def budget_left_said(postings: int, wait: int | None, left: float) -> str:
    """What today's budget holds for a list of tailors, as one sentence (issue 2078, §5)."""
    holds = f"{plain.money(left)} is left of today's budget" if left >= 0.005 else "Nothing is left of today's budget"
    if not postings:
        return f"{holds}."
    if wait is None:
        return f"{holds}. No tailor has run yet, so how many it covers isn't known."
    if not wait:
        return f"{holds}, enough for {'it' if postings == 1 else f'all {postings}'}."
    if wait == postings:
        return f"{holds}, so {'it' if postings == 1 else f'all {postings}'} would wait for tomorrow."
    return f"{holds}, so about {wait} of the {postings} would wait for tomorrow."


def state_said(posting: dict) -> str:
    """A posting's state as a refusal says it: one set aside is "skipped", since a no the user reads as a company's is "turned
    down" and never this (issue 2515)."""
    return "skipped" if posting["state"] == "rejected" else posting["state"]


def tailor_anyway(conn, posting: dict) -> int:
    """POST /api/postings/{id}/tailor-anyway (§2.6, §5; build 7.6): a posting the knockout check sent back to triaged is
    tailored with the check skipped, its knockout kept and marked skipped; refused for a posting with no knockout. A
    rejected posting goes to tailor_rejected (issue 1398)."""
    if posting["state"] == "rejected":
        return tailor_rejected(conn, posting)
    if not (posting.get("knockout") or {}).get("items"):
        raise HTTPException(409, "This posting has no knockout; tailor it as usual.")
    job_id = select(conn, posting, None, states=tailorable(conn, posting), anyway=True)
    db.update(conn, "posting", posting["id"], {"knockout": {**posting["knockout"], "skipped": db.now(conn)}})
    return job_id


NOT_A_SKIP = "This posting was skipped by hand, not by triage; it can't be tailored."   # §5, issue 1398


def tailor_rejected(conn, posting: dict) -> int:
    """Tailor anyway on a rejected posting (§5, issue 1398), inside the caller's transaction: a skip goes
    back to triaged, kept_at now so no pick archives it again (§2.5), its verdict and rationale kept, and is tailored as
    POST /api/tailor would, past a knockout too, in one click. A blocked one, rule 1's hard stops, is refused with its
    reason; Override re-triages a false block. An archived one is refused as every tailor refuses it."""
    refuse_archived(posting)
    if posting["triage_verdict"] == "blocked":
        raise HTTPException(409, f"Blocked, {posting['triage_rationale'] or 'by a hard stop'}")
    if posting["triage_verdict"] != "skip":
        raise HTTPException(409, NOT_A_SKIP)
    db.update(conn, "posting", posting["id"], {"state": "triaged", "kept_at": db.now(conn)})
    knocked = (posting.get("knockout") or {}).get("items")
    job_id = select(conn, db.get(conn, "posting", posting["id"]), None, states=TAILORABLE, anyway=bool(knocked))
    if knocked:
        db.update(conn, "posting", posting["id"], {"knockout": {**posting["knockout"], "skipped": db.now(conn)}})
    return job_id


def add_outcome(conn, job_id: int | None) -> dict:
    """What an add's reply says will happen (§5): `when` is tonight for a triage waiting for a night
    start, or a link whose triage will (payload.night), with `tonight` the start; now for one queued to
    run now or running; null for a parked one, which runs once answered, or no job, when nothing runs."""
    job = db.get(conn, "job", job_id) if job_id is not None else None
    if job is None or job["state"] not in ("queued", "held", "running", "waiting"):
        return {"when": None}
    if job["kind"] == "ingest_url" and job["payload"].get(jobs.NIGHT):
        return {"when": "tonight", "tonight": job["payload"][jobs.NIGHT]}
    if job["overnight"] and job["state"] not in ("running", "waiting"):   # a waiting job is mid-run, its batch out (§2.1)
        return {"when": "tonight", "tonight": job["run_after"]}
    return {"when": "now"}


def mark_chain(conn, job_id: int) -> None:
    """chain: true on a job still waiting, queued, held or parked, so answering a parked one goes
    on with the chain; a running one keeps the payload it read (§2.1, The chain)."""
    conn.execute(f"""UPDATE job SET payload = json_set(payload, '$.{db.CHAIN}', json('true'))
                     WHERE id = ? AND state IN ('queued', 'held', 'needs_input', 'waiting')""", (job_id,))


def refuse_while_waiting(conn, revising: dict | None, posting_id: int) -> None:
    """The 409 for Re-tailor or a second Revise while a revised page waits, saying what to do (§2.6, §5)."""
    if revising and db.revise_is_waiting(db.get(conn, "job", revising["id"])):
        raise HTTPException(409, "This posting's revise job has a revised page waiting: use it or keep the current page.")


def refuse_settling_a_waiting_page(conn, job_id: int) -> None:
    """Run again or Dismiss would strand a waiting page's folder: only Use revised and Keep current settle it (§5)."""
    if db.revise_is_waiting(db.get(conn, "job", job_id)):
        raise HTTPException(409, "This job has a revised page waiting: use it or keep the current page.")


def job_state_said(conn, job: dict) -> str:
    """A pending job's state as a refusal says it, a waiting one's batch the night's or the day's (plain.job_state)."""
    return plain.job_state(job["state"], night=waits_for_night(conn, job["id"]))


def refuse_while_tailoring(conn, posting_id: int) -> None:
    """POST /api/revise's 409 while a tailor job of the posting is still to finish, naming it (§2.6, §5)."""
    if tailoring := db.pending_tailor(conn, posting_id):
        raise HTTPException(409, f"This posting's tailor job is {job_state_said(conn, tailoring)}; let it finish or dismiss it.")


def tailor_paste(conn, pasted: dict, variant: str | None) -> dict:
    """A pasted description sent straight to the tailor (§5), in one
    transaction: the posting ingest's match finds, by url, then by company and
    title, newest first, its stored description kept; otherwise a new one, source
    manual, with no triage job. A rejected, expired or applied match is a 409 and
    keeps everything. A hard stop in the pasted text, or in a discovered posting's
    stored text, blocks any other, no job and a 409, because rule 1 has no
    exception: stored as gate 1 stores one, and Override still reaches it. A
    posting you overrode is not blocked again. An archived match is unarchived and
    then taken as a discovered one is, whatever its kept state, its stored text
    checked for a hard stop too; an expired one stays expired and is the 409 an expired match gives,
    with the matching postings (§5)."""
    blocked = gone = None
    with db.transaction(conn):
        known = db.posting_by_url(conn, pasted["url"])
        like = db.postings_like(conn, pasted["company"], pasted["title"]) if known is None else []
        posting = known or (db.get(conn, "posting", like[0]["id"]) if like else None)
        was_archived = posting is not None and posting["archived_at"] is not None
        cleared = posting["archived_at"] if was_archived else None   # what Cancel puts back (§2.1, Cancelling)
        if was_archived:                             # you sent it to the tailor: it comes back (§5)
            db.update(conn, "posting", posting["id"], {"archived_at": None})   # no kept_at (docs/decisions/issue-237.md)
            posting = db.get(conn, "posting", posting["id"])
            gone = posting["state"] == "expired"
        if posting is not None and not was_archived and posting["state"] in ("rejected", "expired", "applied"):
            raise HTTPException(409, {"message": f"This posting is already {state_said(posting)}.",
                                      "postings": like or db.postings_like(conn, pasted["company"], pasted["title"])})
        if posting is None:
            company = db.company_by_name(conn, pasted["company"])
            company_id = company["id"] if company else db.insert(conn, "company", {"name": pasted["company"],
                                                                                   "status": "dormant"})
            (posting_id,) = db.add_postings(conn, company_id, [{
                "url": pasted["url"], "title": pasted["title"], "location": pasted["location"],
                "jd": pasted["jd"], "remote": None}], source="manual")["new"]
            posting = db.get(conn, "posting", posting_id)
        elif db.unfilled(conn, posting):                   # a saved link its page never filled: this is its description (issue 1705)
            db.fill_posting(conn, posting["id"], {**pasted, "url": posting["url"], "remote": None}, posting["company_id"])
            db.settle_link_jobs(conn, posting["id"])
            posting = db.get(conn, "posting", posting["id"])
        decided = None if db.overridden(conn, posting["id"]) else (
            triage.hard_stop_decision(pasted["title"], pasted["jd"])
            or ((posting["state"] == "discovered" or was_archived)
                and triage.hard_stop_decision(posting["title"] or "", posting["jd_text"] or "")))
        if gone:                                     # off its board: back from the archive, nothing to tailor
            job_id = None
        elif decided:
            db.update(conn, "posting", posting["id"], {**triage.CLEARED, **triage.list_columns(conn, posting["id"], []),
                                                       "triage_verdict": decided["verdict"], "state": "rejected",
                                                       "triage_rationale": decided["rationale"],
                                                       "triage_at": db.now(conn)})
            blocked = decided["rationale"]
        else:
            job_id = select(conn, posting, variant, states=(*TAILORABLE, "discovered", *("rejected",) * was_archived),
                            cleared_archive=cleared)
    if gone:
        raise HTTPException(409, {"message": "This posting is already expired.",   # as an expired match is (§5),
                                  "postings": db.postings_like(conn, pasted["company"], pasted["title"])})   # read after the mark cleared
    if blocked:
        raise HTTPException(409, {"message": f"Blocked, {blocked}", "postings": []})
    return {"job_id": job_id, "posting_id": posting["id"], **({"unarchived": True} if was_archived else {})}


def ingest_link(conn, payload: dict, night: str | None = None, *, confirmed: bool = False, hold: bool = False,
                now: bool = False, asked: bool = False, untriaged: bool = False) -> dict:
    """A posting link, in one transaction (§5). A new one is saved here, before anything reads its page, and its
    ingest_url reads it for that posting (discover.save_link, issue 1705), so every reply names a posting; one saved
    before and still unread is read again, never twice at once (read_again). A known posting that is archived
    comes back (bring_back); one whose triage is pending has that job lifted and
    returned; anything else enqueues ingest_url, a chain job that runs now, since it makes
    no model call and a link it can't read should park while you are here; with `night`, the
    triage it enqueues is overnight from that start (payload.night; §2.1, Overnight). With `hold`, an auto add while
    nothing runs tonight, a known posting is answered in the route with nothing enqueued or lifted and nothing asked,
    and a new one's ingest_url, `hold` in its payload, fetches it untriaged and enqueues nothing, even for a posting the
    poller stored between the add and the fetch (held_add; §5, #169, issue 214). `untriaged`, with `hold`, also takes
    away a triage an earlier add of an unread link asked for, so this add never starts one (issue 1708)."""
    with db.transaction(conn):
        known = discover.known_posting(conn, payload["url"])
        title, name = payload.get("title"), payload.get("company_name")
        flags = {**({jobs.NIGHT: night} if night else {}), **({jobs.TRIAGE_NOW: True} if now else {}),
                 **({jobs.HOLD: True} if hold else {}),   # held: a posting the poller stores meanwhile isn't triaged (issue 214)
                 **({jobs.TONIGHT_ASKED: True} if asked else {})}   # Tonight: triaged once read, whoever added it (issue 1017)
        if known is not None and db.unfilled(conn, known):
            job_id = read_again(conn, known, title=title, name=name, flags=flags, untriaged=untriaged)
            return {"job_id": job_id, "posting_id": known["id"], "created": False,
                    **({"unarchived": True, "untriaged": True} if known["archived_at"] is not None else {})}
        if not hold:
            ask_before_triage(conn, known, confirmed)    # a paid triage of the poller's posting: asked first (#32)
        if known is not None and known["archived_at"] is not None:   # you added it again: it comes back (§5)
            return unarchived(conn, known, chain=True, night=night, hold=hold)
        if known is not None and hold:
            return held_add(conn, known)
        if known is not None and (pending := lifted(conn, known["id"], chain=True, night=night)):
            return {"job_id": pending["id"], "posting_id": known["id"], "created": False,
                    "pending": pending["state"]}
        posting_id, made = ((known["id"], False) if known is not None
                            else discover.save_link(conn, payload["url"], title=title, name=name))
        payload = {**{k: v for k, v in payload.items() if k != "title"}, "posting_id": posting_id, db.CHAIN: True, **flags,
                   **({discover.COMPANY_MADE: True} if made else {})}
        return {"job_id": jobs.enqueue(conn, "ingest_url", payload, priority=CONSOLE_PRIORITY), "posting_id": posting_id,
                "created": known is None}


def without_triage(payload: dict) -> dict:
    """An ingest_url payload that starts no triage once its page is read, whatever its add asked (issue 1708, §5)."""
    return {**{k: v for k, v in payload.items() if k not in (jobs.TRIAGE_NOW, jobs.TONIGHT_ASKED, jobs.NIGHT)},
            jobs.HOLD: True}


def answer_untriaged(conn, job_id: int, body: AnswerIn) -> None:
    """POST /api/jobs/:id/answer with `untriaged` (issue 1708, §5), inside the caller's transaction: only for a link
    parked on its company's name, whose payload loses the triage its add asked for before it can run again."""
    job = db.get(conn, "job", job_id)
    reason = job["result"].get("reason") if isinstance(job["result"], dict) else None
    if job["kind"] != "ingest_url" or job["state"] != "needs_input" or reason != "company_unnamed":
        raise HTTPException(409, NOT_UNNAMED)
    if body.field != discover.COMPANY_FIELD or body.answers is not None or not body.value.strip():
        raise HTTPException(422, f"Answer {discover.COMPANY_FIELD} alone, with the company's name.")
    db.update(conn, "job", job_id, {"payload": without_triage(job["payload"])})


NOT_UNNAMED = "This job isn't a link waiting for its company's name."   # issue 1708, §5


def read_again(conn, posting: dict, *, title: str | None = None, name: str | None = None, flags: dict | None = None,
               untriaged: bool = False) -> int:
    """A saved link's page read again, inside the caller's transaction (issue 1705, §5): the same link added again, with
    what that add gave and asked (`flags`), or Read again, with none. An archived one comes back first. Its ingest_url
    still to finish is the one that runs: a parked one is answered with nothing, a queued one moves up, a running one
    keeps going and takes the new ask as it writes (discover._todays). With none, a new one carries what the last held,
    the user's answers and what the user asked, less its night, as an answered job does. A held add never takes an earlier ask away;
    an `untriaged` one does (issue 1708). The job's id."""
    posting_id = posting["id"]
    if posting["archived_at"] is not None:
        bring_back(conn, posting)                    # the user's own: untriaged, nothing enqueued
    if title and not posting["title"]:
        db.update(conn, "posting", posting_id, {"title": title})
    made = False
    if name and posting["company_id"] is None:
        company_id, made = discover.given_company(conn, name)
        db.update(conn, "posting", posting_id, {"company_id": company_id})
    job = db.link_job(conn, posting_id)
    live = job is not None and job["state"] in db.PENDING
    if live and job["state"] == "needs_input":
        jobs.answer(conn, job["id"], priority=CONSOLE_PRIORITY)
        keep_stop(conn, job["id"], (job["result"] or {}).get("reason"))
    elif live and job["state"] in ("queued", "held") and not (job["result"] or {}).get("reason"):   # a deferral keeps its wait
        raise_priority(conn, job["id"])
    held = db.get(conn, "job", job["id"])["payload"] if job else {}
    if not live:
        held = {k: v for k, v in held.items() if k not in (jobs.NIGHT, db.STOPS)}
    asked = dict(flags or {})
    if asked.pop(jobs.HOLD, None):
        if not (held.get(jobs.TRIAGE_NOW) or held.get(jobs.TONIGHT_ASKED)):
            held[jobs.HOLD] = True
    elif flags is not None:
        held.pop(jobs.HOLD, None)
    if asked.get(jobs.TRIAGE_NOW):                   # now wins over an earlier Tonight
        held.pop(jobs.NIGHT, None)
    payload = {**held, "url": held.get("url") or posting["url"], "posting_id": posting_id, db.CHAIN: True, **asked,
               **({"company_name": name} if name else {}), **({discover.COMPANY_MADE: True} if made else {})}
    if untriaged:
        payload = without_triage(payload)
    if live:
        db.update(conn, "job", job["id"], {"payload": payload})
        return job["id"]
    return jobs.enqueue(conn, "ingest_url", payload, priority=CONSOLE_PRIORITY)


UNFILLED = "This posting's page isn't read yet. Read it again or paste its description first."   # issue 1705, §5
HAS_TEXT = "This posting already has its description."
LINK_STAYS = "Only a posting you added takes a link; this one's is its board's."
LINK_TAKEN = "That link is already another posting's: {named}."


def refuse_unfilled(conn, posting: dict) -> None:
    """The 409 for a triage or a tailor of a saved link whose page isn't read yet: it has no description (issue 1705)."""
    if db.unfilled(conn, posting):
        raise HTTPException(409, UNFILLED)


def read_link(conn, posting_id: int) -> int:
    """POST /api/postings/:id/read (issue 1705, §5), in one transaction: a saved link's page read again. The job's id;
    409 for a posting with its description, or an archived one."""
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        refuse_archived(posting)
        if not db.unfilled(conn, posting):
            raise HTTPException(409, HAS_TEXT)
        return read_again(conn, posting)


def describe(conn, posting_id: int, body: DescriptionIn) -> dict:
    """POST /api/postings/:id/description (issue 1705, §5), in one transaction: the user's pasted description completes a saved
    link, with the title and the company where the posting has none, each required then; what it has stays. Its parked
    read ends as done, a queued or running one finds the text and changes nothing. Checked for the two hard stops, it
    waits for the user's click as any add of the user's does, unless its add asked for a triage, which a read that failed never
    started: that starts now, or at the night the add named. {job_id, blocked}."""
    try:
        text = description(body.jd_text)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        refuse_archived(posting)
        if not db.unfilled(conn, posting):
            raise HTTPException(409, HAS_TEXT)
        name = given(body.company_name)
        if posting["company_id"] is None and name is None:
            raise HTTPException(422, "company_name is required for a pasted job description")
        title = posting["title"] or given(body.title)
        if title is None:
            raise HTTPException(422, "title is required for a pasted job description")
        company_id = posting["company_id"] if posting["company_id"] is not None else discover.given_company(conn, name)[0]
        read = db.link_job(conn, posting_id)
        db.fill_posting(conn, posting_id, {"url": posting["url"], "title": title, "jd": text, "remote": None,
                                           "location": given(body.location) or posting["location"]}, company_id)
        blocked = triage.block_on_add(conn, posting_id)
        db.settle_link_jobs(conn, posting_id)
        job_id = None
        if read is not None and read["state"] in ("needs_input", "failed") and discover.wants_triage(read["payload"]):
            if found := db.asked_triage(conn, posting_id):
                job_id = chain_triage(conn, found[0], read["payload"].get(jobs.NIGHT))
        return {"job_id": job_id, "blocked": blocked}


def set_link(conn, posting_id: int, url: str) -> list[int]:
    """PUT /api/postings/:id/link (issue 1705, §5), in
    one transaction: the link of a posting the user added, pasted or read from its own link (issue 1706), any http or https one, canonical where it is a known board's
    posting and as a paste's link is otherwise. The posting, its page and its applications stay. A form found at the old
    link (`apply_url`), what the open check read there, and an unsent application's form address go, so Fill the form
    opens the new one, and one `expired` by the old link goes back to the state its verdict gives (issue 1747). A link another posting has is a 409 naming it, but a saved link whose read failed holds nothing
    else, and gives way (db.absorb_link). Every parked add of the link ends as this posting's (discover.settle_adds).
    The ids of the adds settled."""
    from jobagent.agents import apply as apply_agent
    link = apply_agent.web_link(url)
    if link is None:
        raise HTTPException(422, apply_agent.NOT_A_LINK)
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        refuse_archived(posting)
        refuse_unfilled(conn, posting)
        if posting["source"] != roles.MANUAL:            # the poller's: its board's link
            raise HTTPException(409, LINK_STAYS)
        board = discover.link_url(conn, link)
        stored = board or canonical_link(link)
        settled = discover.settle_adds(conn, stored, posting_id)
        holder = db.posting_by_url(conn, stored, nocase=board is not None)
        if holder is not None and holder["id"] != posting_id:
            if not db.unfilled(conn, holder) or db.link_reads(conn, [holder["id"]])[holder["id"]]["state"] == "reading":
                company = db.posting_company(conn, holder["id"])
                named = " at ".join(w for w in (holder["title"], company) if w) or holder["url"]
                raise HTTPException(409, {"message": LINK_TAKEN.format(named=f"{named} (posting {holder['id']})"),
                                          "posting": {"id": holder["id"], "title": holder["title"], "company": company}})
            db.absorb_link(conn, holder["id"], posting_id)
        if stored == posting["url"]:                 # its own link again: nothing it opens changes
            return settled
        db.update(conn, "posting", posting_id, {"url": stored, "apply_url": None, "apply_url_source": None,
                                                "open_checked_at": None, "open_result": None, "closed_at": None,
                                                "open_unknowns": 0,   # and `expired`, read at the old link too (issue 1747)
                                                **({"state": db.UNEXPIRED[posting["triage_verdict"]]}
                                                   if posting["state"] == "expired" else {})})
        for row in conn.execute("SELECT id FROM application WHERE posting_id = ? AND submitted_at IS NULL",
                                (posting_id,)).fetchall():
            answers = db.get(conn, "application", row["id"])["answers"] or {}
            db.update(conn, "application", row["id"], {"answers": {k: v for k, v in answers.items()
                                                                   if k not in ("url", "form_link")}})
        return settled


# What a Tonight add that starts no triage says, by db.tonight_triage's reason (issue 1017, §5).
NOT_STARTED = {"copy": "A copy of posting {copy_of}, never triaged. Nothing was queued.",
               "archived": "Archived and expired: it is off its board, so it is never triaged. Nothing was queued.",
               "pending": "A triage of it is already pending. Nothing new was queued.",
               "hand_skip": "You skipped it by hand; Undo skip restores it. Nothing was queued.",
               "past_triage": "It is {state}, past triage. Nothing was queued.",
               "blocked": "A hard stop blocks it. Nothing was queued."}


def waits_for_night(conn, job_id: int) -> bool:
    """Is the batch a job waits for the night's (§2.1, Batches, day and night)? db.waits_for_night_sql, which the
    posting's own line reads too, so a lift's reply, a refusal and that line agree (issues 2204, 2214)."""
    return bool(conn.execute(f"SELECT {db.waits_for_night_sql('job')} FROM job WHERE id = ?", (job_id,)).fetchone()[0])


def pending_said(conn, reply: dict) -> str | None:
    """An add's line for a triage already pending (plain.waiting_said), a day job's batch never called the night's."""
    job_id = reply.get("job_id") if reply["pending"] else None
    return plain.waiting_said(reply["pending"], night=job_id is None or waits_for_night(conn, job_id))


def not_started(conn, posting_id: int, reason: str) -> dict:
    """A Tonight add's count and line when it starts no triage (issue 1017, §5): `queued` 0 and `not_started`
    {reason, said}, the sentence naming why."""
    row = db.get(conn, "posting", posting_id)
    said = NOT_STARTED[reason].format(copy_of=row["copy_of"], state=row["state"])
    return {"queued": 0, "not_started": {"reason": reason, "said": said}}


def tonight_started(conn, reply: dict, night: str) -> dict:
    """A Tonight add's triage of the known posting the reply names (issue 1017, §5): db.tonight_triage's payload as a
    chain triage overnight from `night`, `queued` 1, the reply's job that triage; or the reason it starts none."""
    payload, reason = db.tonight_triage(conn, reply["posting_id"])
    if payload is None:
        return {**reply, **not_started(conn, reply["posting_id"], reason)}
    job_id = chain_triage(conn, payload, night)
    return {**reply, "job_id": job_id, **({"pending": "queued"} if reply.get("pending") else {}),
            **({"untriaged": False} if "untriaged" in reply else {}), "queued": 1, "not_started": None}


def tonight_add(conn, kind: str, payload: dict, night: str, *, confirmed: bool) -> dict:
    """POST /api/ingest with when: tonight, in one transaction (issue 1017;
    §2.1, Overnight; §5). The add is the user's asking, so it always does what it says: a posting the user added themselves is
    triaged tonight as any other, one already triaged is triaged again (db.tonight_triage), and a new one is triaged
    tonight once written, a link's once its fetch reads it. The reply carries `queued`, the triages the add started (a
    new link's counts the one its fetch starts), and `not_started`, null or {reason, said} naming why it started none:
    a copy, an archived posting that stays expired, a triage already pending (lifted to tonight, as any re-add lifts
    it), a hand skip, a posting past triage, or a hard stop."""
    with db.transaction(conn):
        known = (db.posting_by_url(conn, payload["url"]) if kind == "paste"
                 else discover.known_posting(conn, payload["url"]))
        if known is None or (kind != "paste" and db.unfilled(conn, known)):   # a new link, or one still unread (issue 1705)
            if kind != "paste":
                return {**ingest_link(conn, payload, night, confirmed=confirmed, asked=True), "queued": 1,
                        "not_started": None}
            reply = paste(conn, payload, night, confirmed=confirmed)
            if reply.get("created") and reply.get("blocked"):
                return {**reply, **not_started(conn, reply["posting_id"], "blocked")}
            return tonight_started(conn, reply, night)
        ask_before_triage(conn, known, confirmed)    # a paid triage of the poller's posting: asked first (#32)
        base = {"job_id": None, "posting_id": known["id"], "created": False, "pending": None}
        if known["archived_at"] is not None:         # it comes back, as any add brings it back (§5)
            was_pending = db.pending_triage(conn, known["id"]) is not None
            reply = unarchived(conn, known, chain=True, night=night)
            if reply["job_id"] is not None:          # the poller's: brought back with a chain triage, or its pending one lifted
                return {**reply, **(not_started(conn, known["id"], "pending") if was_pending
                                    else {"queued": 1, "not_started": None})}
            if known["copy_of"] is not None or known["state"] == "expired":
                return {**reply, **not_started(conn, known["id"], "copy" if known["copy_of"] is not None else "archived")}
            if reply.get("blocked"):                 # the user's own, blocked again by a hard stop as it came back
                return {**reply, **not_started(conn, known["id"], "blocked")}
            return tonight_started(conn, reply, night)
        if known["copy_of"] is not None:             # nothing acts on a copy until it is split (issue 194)
            return {**base, **not_started(conn, known["id"], "copy")}
        if pending := lifted(conn, known["id"], chain=True, night=night):
            return {**base, "job_id": pending["id"], "pending": pending["state"],
                    **not_started(conn, known["id"], "pending")}
        if (not confirmed and known["source"] != "manual" and not db.untriaged_posting(known)
                and known["state"] in db.TONIGHT_RETRIAGE and not db.hand_skip(known)):
            raise HTTPException(409, ask_body(conn, known))   # triaging the poller's again is a paid triage: asked (#32)
        return tonight_started(conn, base, night)


ARCHIVED_REFUSAL = "This posting is archived. Unarchive it first."   # §5
def keep_quote(conn, job_id, quoted: "QuoteIn | None", *, replace: bool = False) -> None:
    """The quote a paid button showed, kept on the job its route enqueued as payload `quoted`, {low, high} (issue 410,
    §5), for a job of a paid kind only. A pending job the route returned keeps the quote it was asked for first; a job
    Run again requeues takes the new one (`replace`). One UPDATE, so nothing else in the payload is read or written."""
    if quoted is None or type(job_id) is not int:
        return
    keep = "" if replace else " AND json_extract(payload, '$.quoted') IS NULL"
    with db.transaction(conn):
        conn.execute(f"""UPDATE job SET payload = json_set(payload, '$.quoted', json(?))
                         WHERE id = ? AND kind IN ({', '.join('?' * len(db.PAID_KINDS))}){keep}""",
                     (json.dumps({"low": quoted.low, "high": quoted.high}), job_id, *db.PAID_KINDS))


NOW_OR_LATER = "Now sends it at once, so it can't be added for tonight or left untriaged."


def at_once(conn, job_id, now: bool | None) -> None:
    """A route's `now` (issue 2077, §2.1, Batches, day and night; §5): the job it queued, or found pending, goes at once
    (jobs.go_now), and so does all it leads to. Nothing without it, or for a job already over or parked."""
    if now and type(job_id) is int:
        jobs.go_now(conn, job_id)


def keep_stop(conn, job_id: int, reason) -> None:
    """A parked job Run again or an answer requeued keeps the stop it was parked on in its payload, `stops`, each
    {reason, at}, the job log db.retried reads (issue 410, §5). One UPDATE, appended to what the payload holds."""
    with db.transaction(conn):
        conn.execute(f"""UPDATE job SET payload = json_set(payload, '$.{db.STOPS}',
                             json_insert(COALESCE(json_extract(payload, '$.{db.STOPS}'), json('[]')), '$[#]',
                                         json_object('reason', ?, 'at', {db.NOW})))
                         WHERE id = ?""", (reason if isinstance(reason, str) else None, job_id))


def with_reason(job: dict) -> dict:
    """A job with `reason_said`, its reason code's sentence, which Needs you shows in place of the code,
    and for a form fill `screen`, whether this machine can show the user's window: with none (the server) a readback card says
    to run it again or send it themselves (#72)."""
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    screen = None                                     # a form fill's alone; null for every other kind
    if job.get("kind") == "fill_application":
        from jobagent.agents import apply as apply_agent   # its imports stay out of every other route
        screen = apply_agent.SCREEN_CHECK()
    return {**job, "reason_said": plain.reason_said(result.get("reason")), "screen": screen}


GONE_ROW = "This item is gone. Reload the page."   # a missing row's 404, as the console prints it


def refuse_by_hand(conn, posting: dict) -> None:
    """The 409 for Fill and Submit (#370) on a posting of a company on policy.by_hand_companies: the pipeline tailors,
    reviews and drafts its form's answers like any posting's, and never fills its form (issue 362; issue 549;
    §2.1, The chain; §5)."""
    if db.by_hand_posting(conn, posting["id"]):
        raise HTTPException(409, db.BY_HAND_REFUSAL)


def refuse_archived(posting: dict) -> None:
    """The 409 for any route acting on an archived posting but the ones that bring it back (§5), and on a copy, which
    nothing acts on until it is split (issue 194)."""
    if posting.get("archived_at") is not None:
        raise HTTPException(409, ARCHIVED_REFUSAL)
    if posting.get("copy_of") is not None:
        raise HTTPException(409, COPY_REFUSAL)


COPY_REFUSAL = "This posting is a copy of another at a different location. Split it first."   # issue 194, §5
NOT_A_COPY = "This posting is no copy."                                                        # issue 194, §5


def split(conn, posting_id: int) -> dict:
    """POST /api/postings/:id/split (issue 194, §5), in one transaction: a copy's copy_of cleared, and nothing else, so
    it waits untriaged like any other posting; 409 when it is no copy. Its lead, revived by a copy, may now read expired
    again only at the next poll that finds it off its board. {posting_id, lead}."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        if row["copy_of"] is None:
            raise HTTPException(409, NOT_A_COPY)
        db.update(conn, "posting", posting_id, {"copy_of": None})
    return {"posting_id": posting_id, "lead": row["copy_of"]}


def bring_back(conn, posting: dict, *, chain: bool = False, night: str | None = None, hold: bool = False) -> dict | None:
    """Unarchive a posting, inside the caller's transaction (§5): the mark cleared; an
    expired one stays expired, with no triage, since it is off its board; any other
    goes to discovered first, whatever is pending, so it is always triaged against today's
    bank and prompt, then has its pending triage lifted or one enqueued at console priority,
    its override kept (skip_gate_1). Every branch sets posting.kept_at to now (issue 237, §2.5: its company's pick
    never archives it again), whatever runs or doesn't.
    Brought back by its description or link (chain), the triage is a
    chain job at `night` (§2.1, The chain). A posting you added (source manual) comes back untriaged instead: its old
    triage cleared, checked again for the two hard stops, and nothing enqueued, so it waits for your click
    (the check of 22e8b23). With `hold`, an auto add while nothing runs tonight, a posting the poller found comes back
    as one you added does, untriaged, nothing lifted or enqueued (#169). The triage job {id, state} as it stands now,
    or None. A copy (copy_of set, issue 194) comes back with nothing else changed and no triage, as an expired one does:
    the claim would dismiss its triage, so none is enqueued or promised (issue 232)."""
    # brought back by hand: the mark is on the posting, so no pick archives it again on any path (§2.5, issue 237)
    db.update(conn, "posting", posting["id"], {"archived_at": None, "kept_at": db.now(conn)})
    if posting["state"] == "expired" or posting.get("copy_of") is not None:   # a copy is never triaged (issue 232)
        return None
    if posting["source"] == "manual" or hold:        # yours comes back untriaged, waiting for your click
        db.update(conn, "posting", posting["id"], {**triage.CLEARED, "state": "discovered", "triage_verdict": None,
                                                   "triage_rationale": None, "triage_at": None})
        # it became discovered now, even from discovered: a triage job from before never counts as your asking (156343a)
        db.update(conn, "posting", posting["id"], {"state_changed_at": db.now(conn)})
        if not db.overridden(conn, posting["id"]):   # the two hard stops again, as on add (rule 1)
            triage.block_on_add(conn, posting["id"])
        pending = db.pending_triage(conn, posting["id"]) if hold else None   # held: left as it stands, named (#169)
        return pending and {"id": pending["id"], "state": pending["state"]}
    db.update(conn, "posting", posting["id"], {"state": "discovered"})
    if pending := lifted(conn, posting["id"], chain=chain, night=night):
        return {"id": pending["id"], "state": pending["state"]}
    payload = {"posting_id": posting["id"],
               **({"skip_gate_1": True} if db.overridden(conn, posting["id"]) else {})}
    job_id = chain_triage(conn, payload, night) if chain else jobs.enqueue(conn, "triage_posting", payload,
                                                                             priority=CONSOLE_PRIORITY)
    return {"id": job_id, "state": db.get(conn, "job", job_id)["state"]}


def unarchived(conn, posting: dict, *, chain: bool = False, night: str | None = None, hold: bool = False) -> dict:
    """A link or a pasted description naming an archived posting (§5): it comes back, and the
    reply is ingest's for a known posting, pending the triage job's real state, with unarchived: true. Held (#169), a
    posting the poller found says `untriaged` too, as one you added does."""
    job = bring_back(conn, posting, chain=chain, night=night, hold=hold)
    return {"job_id": job and job["id"], "posting_id": posting["id"], "created": False,
            "pending": job and job["state"], "unarchived": True, **back_untriaged(conn, posting["id"], any_source=hold)}


def add_triaged_now(conn, reply: dict) -> dict:
    """An auto add under policy.add_triage now (issue 178): the posting the add wrote or named,
    untriaged with no triage pending, gets its chain triage now at console priority, with no question asked, a posting
    you added as one the poller found; every budget check a triage has still applies when it runs. A reply that already
    names a job (a lift, a link's ingest_url, which triages once it reads the page) is returned as it is."""
    posting_id = reply.get("posting_id")
    if reply.get("job_id") is not None or posting_id is None or not (found := db.asked_triage(conn, posting_id)):
        return reply
    job_id = chain_triage(conn, found[0], None)
    return {**reply, "job_id": job_id, **({"pending": "queued"} if "pending" in reply else {}),
            **({"untriaged": False} if "untriaged" in reply else {})}


def held_add(conn, known: dict) -> dict:
    """An auto add of a known posting while nothing runs tonight (§5, #169): nothing enqueued, lifted or asked, so no
    triage starts at the standard price. A pending triage is left as it stands and named, as a re-add names it."""
    pending = db.pending_triage(conn, known["id"])
    return {"job_id": pending and pending["id"], "posting_id": known["id"], "created": False,
            "pending": pending and pending["state"]}


def auto_said(conn, reply: dict, nightly: str) -> dict:
    """What an auto add's reply adds (§5, #169): `nightly`, on, off or no_budget, whether tonight's run takes it, and,
    for a posting already written, `untriaged`, whether it waits untriaged with no triage pending (`awaits_triage`)."""
    said = {"nightly": nightly}
    if reply.get("posting_id") is not None and "untriaged" not in reply:
        said["untriaged"] = bool(db.posting(conn, reply["posting_id"])["awaits_triage"])
    return said


def unread_said(conn, reply: dict) -> dict:
    """What any add's reply says of a posting whose page isn't read yet (issue 1747, §5): `link_read`, as its row has it
    (db.link_reads), the one field that tells a link being read from every other reply, and `untriaged` false where the
    reply has one, since nothing can triage it yet; {} for a posting with its description."""
    posting_id = reply.get("posting_id")
    read = db.link_reads(conn, [posting_id]).get(posting_id) if posting_id is not None else None
    return {} if read is None else {"link_read": read, **({"untriaged": False} if "untriaged" in reply else {})}


def back_untriaged(conn, posting_id: int, *, any_source: bool = False) -> dict:
    """What a reply says of a posting you added that came back from the archive (§5): untriaged, waiting for your
    click, or blocked again by a hard stop, its rationale; of any posting with `any_source`, a held auto add's (#169)."""
    row = db.posting(conn, posting_id)
    if row["source"] != "manual" and not any_source:
        return {}
    blocked = row["triage_rationale"] if row["state"] == "rejected" and row["triage_verdict"] == "blocked" else None
    return {"untriaged": bool(row["awaits_triage"]), "blocked": blocked}


ALREADY_ARCHIVED = "This posting is already archived."   # §5
SENT_STAYS = "This posting has a sent application, so it stays where its outcome is recorded."   # #167, §5


def archive(conn, posting_id: int) -> list[int]:
    """POST /api/postings/:id/archive (#167, §5), in one transaction: archived_at set, nothing else on the posting
    changed, and its queued, held, waiting and parked jobs dismissed (db.dismiss_archived_jobs); a running one finishes
    and the claim dismisses its successors (§2.1). 409 for one already archived and for one with a sent application,
    which stays where its outcome is recorded; 404 for an unknown id. The job ids dismissed."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        if row["archived_at"] is not None:
            raise HTTPException(409, ALREADY_ARCHIVED)
        if row["state"] == "applied" or db.sent_application(conn, posting_id):
            raise HTTPException(409, SENT_STAYS)
        return db.archive_posting(conn, posting_id)


def archive_many(conn, ids: list[int]) -> dict:
    """POST /api/postings/archive (issue 458, §5): each posting through the single route's rule (archive), in one
    transaction a posting, so one refused changes nothing of the others. An id named twice is tried once. Each refusal
    carries the single route's own words, an unknown id its 404's (GONE_ROW). {archived, refused: [{id, said}]}."""
    archived, refused = [], []
    for posting_id in dict.fromkeys(ids):
        try:
            archive(conn, posting_id)
        except HTTPException as e:
            refused.append({"id": posting_id, "said": e.detail})
        except db.MissingRow:
            refused.append({"id": posting_id, "said": GONE_ROW})
        else:
            archived.append(posting_id)
    return {"archived": archived, "refused": refused}


def unarchive(conn, posting_id: int) -> dict | None:
    """POST /api/postings/:id/unarchive (§5), in one transaction: 409 unless it is archived."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        if row["archived_at"] is None:
            raise HTTPException(409, "This posting is not archived.")
        return bring_back(conn, row)


NOT_SKIPPED = "This posting is {state}, not skipped, so there is nothing to bring back."      # issue 1708, §5
NOT_HIS = "Only a posting you added comes back untriaged; the poller found this one."
HAS_PAGE = "This posting has an application or a tailor, so Undo skip is what returns it."
SKIP_PENDING = "A triage of this posting is still pending, so bringing it back would run it."


def bring_back_skipped(conn, posting_id: int) -> dict:
    """POST /api/postings/:id/bring-back (issue 1708, §5), in one transaction: a skipped (`rejected`) posting the user added,
    archived or not, back to untriaged as bring_back does with `hold`, no job enqueued or lifted; the two hard stops
    are checked again. 409, changing nothing, for any other state, the poller's posting, a copy, one with an application
    or that the user skipped after sending it to the tailor, and one whose triage is pending. {untriaged, blocked}."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        if row["copy_of"] is not None:
            raise HTTPException(409, COPY_REFUSAL)
        if row["state"] != "rejected":
            raise HTTPException(409, NOT_SKIPPED.format(state=row["state"]))
        if row["source"] != roles.MANUAL:
            raise HTTPException(409, NOT_HIS)
        if (row["skipped_from"] in ("queued", "tailored") or db.pending_tailor(conn, posting_id)
                or conn.execute(f"SELECT 1 FROM application WHERE posting_id = ? AND id NOT IN {db.HOLLOW} LIMIT 1",
                                (posting_id,)).fetchone()):
            raise HTTPException(409, HAS_PAGE)
        if db.pending_triage(conn, posting_id):
            raise HTTPException(409, SKIP_PENDING)
        bring_back(conn, row, hold=True)
        db.update(conn, "posting", posting_id, {"skipped_from": None})
        return back_untriaged(conn, posting_id)


def triage_now(conn, posting_id: int) -> dict:
    """POST /api/postings/:id/triage (§5): an untriaged posting triaged because you asked, gate 1 and the
    model triage, now, at console priority, an override kept. Triage alone: a plain triage_posting, as the poller's
    postings get, never a chain, so a verdict never goes on to a tailor and a review by itself; tailoring stays your
    click (the check of 22e8b23). A triage already pending is lifted and returned; a posting no longer discovered, or
    archived, is a 409. {job_id, pending}."""
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        refuse_archived(posting)
        refuse_unfilled(conn, posting)
        if posting["state"] != "discovered":
            raise HTTPException(409, f"This posting is {state_said(posting)}; it has been triaged.")
        if pending := lifted(conn, posting_id):
            return {"job_id": pending["id"], "pending": pending["state"]}
        payload = {"posting_id": posting_id, **({"skip_gate_1": True} if db.overridden(conn, posting_id) else {})}
        return {"job_id": jobs.enqueue(conn, "triage_posting", payload, priority=CONSOLE_PRIORITY), "pending": None}


# Gate 1's answer for each posting Triage all's forecast has read, by the four texts gate 1 reads, the description by
# its SHA-256, whether it is the user's own (triage.own, issues 1682 and 1696), policy.title_read, which says whether six of
# the field rule's families match (issue 1696), and the rules' own function (issue 659): gate 1 reads nothing else, so
# an answer kept is the one it would give again, and the forecast runs its rules only on a posting new to this process
# or changed since. Its two phrases' patterns read each description through, about 0.2 ms a posting, 0.7 s over the
# 3,000 untriaged on live.
GATE_1_KEPT = 100_000                                # the most kept, emptied when full
_gate_1_kept: dict[tuple, bool] = {}


def gate_1_stops(p: dict, switch: str) -> bool:
    """Whether gate 1 would stop the posting `p` ({title, jd_text, location, company, source, kept_at}) with no model
    call (§2.4), `switch` being policy.title_read as the forecast read it (gate.title_read)."""
    title, jd, location, company = p["title"] or "", p["jd_text"] or "", p["location"] or "", p["company"] or ""
    own = triage.own(p)
    key = (triage.gate_1, switch, own, title, location, company, hashlib.sha256(jd.encode()).digest())
    if (stops := _gate_1_kept.get(key)) is None:
        if len(_gate_1_kept) >= GATE_1_KEPT:
            _gate_1_kept.clear()
        stops = _gate_1_kept[key] = triage.gate_1(title, jd, location, company, own=own) is not None
    return stops


def triage_all_forecast(conn, filters: dict, *, kind: str | None = None, group: str | None = None) -> dict:
    """GET /api/triage-all (#32, §5): what Triage all would queue under these Postings filters, before anything is
    spent. `posting_ids` the untriaged postings with no triage pending (db.ready_to_triage), `gate_1` how many of them
    gate 1 would stop with no model call, from the same rules the job runs (triage.gate_1; a posting whose override
    stands skips them, as its job will), `model` the rest, and `estimate` the triage's (db.estimates). Each posting is
    counted once. `kind` and `group`, a Stats pile (issue 193), keep only the postings of that kind and triage group;
    `groups` counts them in the order triage runs (roles.TRIAGE_ORDER), yours first."""
    ready = [p for p in db.ready_to_triage(conn, **filters)
             if (kind is None or p["role_kind"] == kind) and (group is None or p["role_group"] == group)]
    overridden = db.overridden_ids(conn, [p["id"] for p in ready])
    switch = gate.title_read()                       # read once: the policy's file and settings, not once a posting
    stopped = sum(1 for p in ready if p["id"] not in overridden and gate_1_stops(p, switch))
    tiers = [roles.tier(p["source"], p["role_group"]) for p in ready]
    return {"postings": len(ready), "gate_1": stopped, "model": len(ready) - stopped,
            "posting_ids": [p["id"] for p in ready], "estimate": db.estimates(conn, ("triage_posting",))["triage_posting"],
            "groups": [{"key": t, "label": roles.ORDER_LABELS[t], "postings": tiers.count(t)} for t in roles.TRIAGE_ORDER]}


def triage_all(conn, posting_ids: list[int], now: bool | None = None) -> dict:
    """POST /api/triage-all (#32, §5): one triage_posting per posting, at console priority, as the row's Triage queues
    it (an override kept), in one transaction. A posting no longer untriaged, archived, unknown or with a triage
    already pending is passed over and counted in `skipped`, never lifted. The jobs are enqueued in the order triage
    runs (issue 193, §2.4: roles.in_order, yours first, then other, research, testing and QA, senior, oldest first
    within each), whatever order the ids came in, so the claim takes them in it. With `now` each goes at once
    (at_once, issue 2077). {queued, job_ids, skipped}."""
    job_ids, skipped = [], 0
    overridden = db.overridden_ids(conn)
    with db.transaction(conn):
        found = []
        for posting_id in dict.fromkeys(posting_ids):
            row = conn.execute("SELECT * FROM posting WHERE id = ?", (posting_id,)).fetchone()
            if row is None or not db.untriaged_posting(dict(row)) or db.pending_triage(conn, posting_id) \
                    or db.unfilled(conn, row):       # a link whose page isn't read has nothing to triage (issue 1705)
                skipped += 1
                continue
            found.append(dict(row))
        for posting in roles.in_order(found):
            payload = {"posting_id": posting["id"], **({"skip_gate_1": True} if posting["id"] in overridden else {})}
            job_ids.append(jobs.enqueue(conn, "triage_posting", payload, priority=CONSOLE_PRIORITY))
            at_once(conn, job_ids[-1], now)
    return {"queued": len(job_ids), "job_ids": job_ids, "skipped": skipped}


def lift(conn, posting_id: int) -> dict:
    """Move to front (§5): {job_id, pending, pending_said} for the posting's pending triage job,
    lifted, or 409 when it has none. The batch a waiting one is said to wait for is the one that holds its request
    (waits_for_night), whatever an earlier lift did (issues 2185, 2204)."""
    with db.transaction(conn):
        refuse_archived(db.get(conn, "posting", posting_id))
        found = db.pending_triage(conn, posting_id)
        if found is None:
            raise HTTPException(409, "This posting has no triage waiting.")
        night = waits_for_night(conn, found["id"])
        pending = lifted(conn, posting_id)
        return {"job_id": pending["id"], "pending": pending["state"],
                "pending_said": plain.waiting_said(pending["state"], night=night)}


def override(conn, posting_id: int) -> int:
    """Send a posting gate 1 decided back to gate 2, in one transaction: state
    discovered and a triage_posting with skip_gate_1. A pending triage job for
    it is returned instead of a second one (§5)."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        refuse_archived(row)
        if not db.gate_1_decided(row):
            raise HTTPException(409, "This posting was not decided by gate 1.")
        if row["state"] == "expired":                # off its board: the poller's, not the queue's (§5)
            raise HTTPException(409, "This posting is expired.")
        if pending := lifted(conn, posting_id):
            return pending["id"]
        db.update(conn, "posting", posting_id, {"state": "discovered"})
        return jobs.enqueue(conn, "triage_posting", {"posting_id": posting_id, "skip_gate_1": True},
                            priority=CONSOLE_PRIORITY)


def refusal(method: str, headers) -> tuple[int, str] | None:
    """(status, detail) for a request the API answers before routing, or None
    (§5): a Host other than hosts(), with its port dropped, gets 400; a POST,
    PATCH or PUT whose media type is not application/json, 415."""
    host = headers.get("host", "")
    name = host.rpartition(":")[0] if host.rpartition(":")[2].isdigit() else host
    if name.lower() not in hosts():
        return 400, f"Host must be one of {', '.join(hosts())}"
    if method in JSON_METHODS:
        media = headers.get("content-type", "").partition(";")[0].strip().lower()
        if media != "application/json":
            return 415, f"{method} needs Content-Type: application/json"
    return None


def raise_priority(conn, job_id: int) -> None:
    """A pending job the console asked for again runs at CONSOLE_PRIORITY, never
    lower than it was, claimable from now as an answered job is; a queued job
    no longer waits, so it drops the result a deferral kept, and a held one is
    freed, since you asked for this one (§2.1). It is console work now, so an overnight
    job stops being one (§2.1, Overnight)."""
    conn.execute(f"""UPDATE job SET priority = max(priority, ?), run_after = {db.NOW}, overnight = 0,
                     state = CASE WHEN state = 'held' THEN 'queued' ELSE state END,
                     result = CASE WHEN state = 'queued' THEN '{{}}' ELSE result END WHERE id = ?""",
                 (CONSOLE_PRIORITY, job_id))


def lifted(conn, posting_id: int, *, chain: bool = False, night: str | None = None) -> dict | None:
    """The posting's pending triage job, raised, as it stands after that, or None when it has
    none (§2.1, §5). A held job reads queued, freed by the lift. For an add (chain) a waiting or
    parked job carries the chain on, and a waiting one with `night` waits overnight for that start
    instead of running now; a parked one stays parked, answered as console work, whatever `night`;
    a running one is returned as it is, Now or Tonight (§2.1, The chain, Overnight; §5)."""
    pending = db.pending_triage(conn, posting_id)
    if not pending:
        return None
    if chain and pending["state"] == "running":
        return pending
    raise_priority(conn, pending["id"])
    if chain:
        mark_chain(conn, pending["id"])
    if chain and night:
        conn.execute("UPDATE job SET overnight = 1, run_after = ? WHERE id = ? AND state = 'queued'",
                     (night, pending["id"]))
    return db.pending_triage(conn, posting_id)


def set_state(conn, posting_id: int, state: str) -> None:
    """PATCH's guard on both ends (§5): rejected only from the queue's states, recording the state it found in
    skipped_from; and Restore, `triaged` or the state db.restore_to names, only on a posting a Skip rejected, which goes
    back where it was (issue 453, decision 14): db.restore_to. One of the user's own that a rule or triage skipped is already
    rejected: the user's Skip records `triaged`, the mark that keeps it out of the queue, and Restore clears it (§2.5, issue
    1678)."""
    with db.transaction(conn):
        row = db.get(conn, "posting", posting_id)
        refuse_archived(row)
        back = db.restore_to(conn, row)
        if state == "rejected" and row["state"] in db.QUEUE_STATES:
            fields = {"state": state, "skipped_from": row["state"]}
        elif state == "rejected" and db.his_own(row) and db.ruled_out(row):   # dropped from the queue (issue 1678)
            fields = {"skipped_from": "triaged"}
        elif back is not None and state != "rejected" and state in ("triaged", back):
            fields = {"state": back, "skipped_from": None}
        else:
            raise HTTPException(409, f"This posting can't go from {row['state']} to {state}.")
        db.update(conn, "posting", posting_id, fields)
        if state != "rejected":                      # Restore: a page dropped with it waits for a new call (#155)
            conn.execute("""UPDATE application SET morning_call = NULL, drop_reason = NULL, drop_note = NULL,
                            morning_call_at = NULL WHERE posting_id = ? AND submitted_at IS NULL
                            AND morning_call = 'dropped'""", (posting_id,))


NOT_SENT_CALL = "This page hasn't been sent yet. Record it as sent first, or drop it."
SENT_NOT_DROPPED = "This page was sent, so it can't be dropped."


def set_call(conn, application_id: int, body: CallIn) -> None:
    """The morning call (#155, §5). One of the three sent calls only on a sent page; dropped only on an unsent one, its
    posting tailored, which it skips in the same transaction (rejected, as Skip does), or already skipped; null clears
    the call and changes nothing else. Each sets morning_call_at to now."""
    with db.transaction(conn):
        row = conn.execute("SELECT * FROM application WHERE id = ?", (application_id,)).fetchone()
        if row is None:
            raise HTTPException(404, NO_APPLICATION)
        posting = db.get(conn, "posting", row["posting_id"]) if row["posting_id"] is not None else None
        if row["submitted_at"] is None and posting is not None:
            refuse_archived(posting)
        if body.call in db.SENT_CALLS and row["submitted_at"] is None:
            raise HTTPException(409, NOT_SENT_CALL)
        if body.call == "dropped":
            if row["submitted_at"] is not None:
                raise HTTPException(409, SENT_NOT_DROPPED)
            if posting is None or posting["state"] not in ("tailored", "rejected"):
                state = posting["state"] if posting else "missing"
                raise HTTPException(409, f"This posting is {state}; only a tailored page can be dropped.")
            if posting["state"] == "tailored":       # the Skip a tailored row's Skip is, recorded as one (issue 453)
                db.update(conn, "posting", posting["id"], {"state": "rejected", "skipped_from": "tailored"})
        db.update(conn, "application", application_id,
                  {"morning_call": body.call, "drop_reason": body.reason, "drop_note": body.note,
                   "morning_call_at": db.STAMP if body.call else None})


def local_noon(day: str) -> str:
    """A day as §1's UTC timestamp of its noon, Pacific: a hand-sent application's submitted_at (§5)."""
    noon = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(12), plain.PACIFIC)
    return noon.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def with_row_items(conn, rows: list[dict]) -> list[dict]:
    """Queue and Postings rows (and the posting detail) with what their ⋯ menu reads: `fill_job_id`, and `has_text`, whether
    the posting has stored text for The posting to show (§5, §6); and its group, `copies` and `links`
    (db.with_copies, issue 194); and `note_count`, the posting's live notes, with `note_first`, the first line of its newest
    live note or None, read in one query for the rows (issues 699 and 835). A link the user added whose page isn't read yet
    carries `link_read` too, how its read stands (db.link_reads, issue 1705), and doesn't await a triage; no other row has
    the key."""
    ids = [r.get("id") for r in rows if r.get("id") is not None]   # only the rows returned, never every posting's text (issue 309)
    # posting_text holds the ids of the postings with text, so none is opened to ask (issue 1825)
    db.with_batch_lines(conn, rows)                  # a waiting job's words, with its batch's minutes (issue 2456)
    texts = {r[0] for r in conn.execute("SELECT id FROM posting INDEXED BY posting_text WHERE id IN (SELECT value FROM json_each(?))"
                                        " AND TRIM(COALESCE(jd_text, '')) <> ''", (json.dumps(ids),))} if ids else set()
    heads = db.posting_note_heads(conn, ids)
    unread = [r["id"] for r in rows if r.get("source") == roles.MANUAL and r.get("id") not in (None, *texts)]
    reads = db.link_reads(conn, unread) if unread else {}
    unread = lambda r: {"link_read": reads[r["id"]], "awaits_triage": False} if r.get("id") in reads else {}   # issue 1705
    return [{**r, "has_text": r.get("id") in texts, **unread(r), **dict(zip(("note_count", "note_first"), heads.get(r.get("id"), (0, None))))}
            for r in db.with_copies(conn, with_fill_jobs(conn, rows))]


def page_application(conn, posting_id: int) -> int | None:
    """The posting's newest application when it has a page, the workspace the drawer's Open full page goes to; None
    with no application or one with no page yet (§5, Response shapes: posting; §6, issue 892). The same newest
    application Tonight's row reads."""
    latest = conn.execute("SELECT id, resume_path FROM application WHERE posting_id = ? ORDER BY id DESC LIMIT 1",
                          (posting_id,)).fetchone()
    return latest["id"] if latest is not None and latest["resume_path"] else None


def sent_outside(conn, posting_id: int) -> str | None:
    """db.OUTSIDE_SAID when the posting's newest application was sent with no page of Jobigent's, else None (issue 2516)."""
    latest = conn.execute("SELECT submitted_at, resume_path FROM application WHERE posting_id = ? ORDER BY id DESC LIMIT 1",
                          (posting_id,)).fetchone()
    return db.outside_said(latest) if latest is not None else None


def with_pages(conn, rows: list[dict]) -> list[dict]:
    """Postings rows with their newest page (§5, Response shapes: posting; §6, issue 1092): `page_application_id`, the
    posting's newest application when it has a page (page_application's rule), else null, what the row's CV, Download
    the CV and Questions open; and that page's `review_score` and `review_verdict`, null with no page or no review. One
    query for the rows given, never one per row."""
    ids = [r.get("id") for r in rows if r.get("id") is not None]
    latest = {r["posting_id"]: r for r in conn.execute(
        """SELECT posting_id, id, resume_path, review_score, review_verdict FROM application
           WHERE id IN (SELECT MAX(id) FROM application WHERE posting_id IN (SELECT value FROM json_each(?))
                        GROUP BY posting_id)""", (json.dumps(ids),))} if ids else {}

    def page(r: dict) -> dict:
        a = latest.get(r.get("id"))
        paged = a is not None and bool(a["resume_path"])
        return {"page_application_id": a["id"] if paged else None,
                "review_score": a["review_score"] if paged else None,
                "review_verdict": a["review_verdict"] if paged else None}
    return [{**r, **page(r)} for r in rows]


def with_parked_reviews(conn, rows: list[dict]) -> list[dict]:
    """with_pages' rows of the Postings list, each whose page waits unreviewed behind a parked review marked
    `review_parked` (§5; issue 2146), since Review is refused while it is; no other row has the key."""
    parked = db.parked_reviews(conn, [r["id"] for r in rows if r["state"] == "tailored" and r["page_application_id"] is not None
                                      and r["review_score"] is None])
    return [{**r, "review_parked": True} if r["id"] in parked else r for r in rows]


def with_fill_jobs(conn, rows: list[dict], key: str = "id") -> list[dict]:
    """Each row with `fill_job_id`, its posting's newest fill job, or None: what "See the form" opens (§5, §6)."""
    fills = db.fill_jobs_of(conn, {r[key] for r in rows if r.get(key) is not None})
    return [{**r, "fill_job_id": fills.get(r.get(key))} for r in rows]


def fill_screenshot(job: dict, root: Path) -> Path | None:
    """A fill job's last screenshot, out/forms/<application>/<job>-<state>.png, the newest by time: only a file under
    its application's folder by that exact name, never another path (§5)."""
    application = (job.get("payload") or {}).get("application_id")
    if type(application) is not int:
        return None
    folder = (root / str(application)).resolve()
    if not folder.is_dir() or folder.parent != root.resolve():
        return None
    found = [p for p in folder.iterdir() if re.fullmatch(SHOT_NAME.format(job=job["id"]), p.name)
             and p.is_file() and not p.is_symlink() and p.resolve().parent == folder]
    return max(found, key=lambda p: p.stat().st_mtime_ns) if found else None


def application_row(conn, application_id: int) -> dict:
    """One application in GET /api/applications's shape (§5)."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent   # their imports stay out of every other route
    row = next(r for r in db.applications(conn) if r["id"] == application_id)
    return {**row, "scorecard": tailor_agent.application_card(row, tailor_agent.Corpus()) if row["review"] else None,
            "fill": apply_agent.trace_view(row["answers"]), "submit": apply_agent.submit_view(conn, row),
            "form": form_said(tailor_agent.form_view(conn, row), row, apply_agent.saved_answers(conn)),
            "form_page": form_pages(conn, [row])[row["id"]],
            "fill_job_id": db.latest_fill_jobs(conn).get(row["posting_id"])}


def with_form_pages(conn, rows: list[dict]) -> list[dict]:
    """Queue rows with their application's `form_page` (§5; #307), null with no application, read in one query for the
    whole queue: the Apply modal opens from a queue row and shows the page to open at once, with no request."""
    ids = sorted({r["application_id"] for r in rows if r.get("application_id") is not None})
    apps = [{"id": a["id"], "posting_id": a["posting_id"], "answers": json.loads(a["answers"]) if a["answers"] else None}
            for a in conn.execute(f"SELECT id, posting_id, answers FROM application WHERE id IN ({','.join('?' * len(ids))})",
                                  ids)] if ids else []
    pages = form_pages(conn, apps)
    return [{**r, "form_page": pages.get(r.get("application_id"))} for r in rows]


def application_rows(conn, ids: list[int] | None = None) -> list[dict]:
    """GET /api/applications' rows (§5), newest first: every application, or only those of `ids` (issue 1817), each row
    the same either way."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent   # the Scorecard and the fill trace (§5)
    rows = db.applications(conn, listed=True, only=ids)  # an archived posting's unsent page never lists (§5)
    if not rows:
        return []                                 # no application listed: nothing below to read
    corpus = tailor_agent.Corpus() if any(r["review"] for r in rows) else None
    forms = db.pending_form_jobs(conn)
    saved = apply_agent.saved_answers(conn)       # once for the list (issue 454)
    pages = form_pages(conn, rows)
    submits = apply_agent.submit_jobs(conn)       # once for the list, never a query a row (issue 880)
    out = [{**r, "scorecard": tailor_agent.application_card(r, corpus) if corpus else None,
            "fill": apply_agent.trace_view(r["answers"]), "submit": apply_agent.submit_view(conn, r, submits),
            "form": form_said(tailor_agent.form_view(conn, r, forms), r, saved), "form_page": pages[r["id"]]}
           for r in rows]
    out = with_fill_jobs(conn, out, "posting_id")
    return db.with_priority(out, llm.policy(conn=conn))   # a listed company's application (issue 375)


def is_filled(row: dict) -> bool:
    """A filled form not sent yet (§6): parked by the filler, or filled in the user's browser by the extension, its tab still
    open or "Did it go through?" asked (issue 1011: the user may have sent it)."""
    return row["submitted_at"] is None and (row["submit_mode"] == "parked" or row["submit"]["browser"] == "filled"
                                            or row["submit"]["ask"] is not None)


def applications_page(conn, *, open_id: int | None = None, **asked) -> dict:
    """GET /api/applications/page's reply (issue 1817, §5): db.applications_page's page, its ids read whole, each row as
    GET /api/applications gives it; `filled`, every row of Filled but not submitted the words find; `opened`, the row of
    `open_id`, None when the list doesn't hold it."""
    found = db.applications_page(conn, **asked)
    ids = {*found["sent"], *found["filled"], *([open_id] if open_id is not None else [])}
    rows = application_rows(conn, sorted(ids))
    by_id = {r["id"]: r for r in rows}
    may = set(found["filled"])
    return {**found, "sent": [by_id[i] for i in found["sent"] if i in by_id],
            "filled": [r for r in rows if r["id"] in may and is_filled(r)], "opened": by_id.get(open_id)}


def form_pages(conn, rows: list[dict]) -> dict[int, dict]:
    """Each application's `form_page` (apply.form_page, §5; #307), by its id: its posting's link and form link read in one
    query for the whole list, never one per application."""
    from jobagent.agents import apply as apply_agent
    ids = sorted({r["posting_id"] for r in rows if r["posting_id"] is not None})
    links = {p["id"]: dict(p) for p in conn.execute(
        f"SELECT id, url, apply_url FROM posting WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    return {r["id"]: apply_agent.form_page(r, links.get(r["posting_id"]) or {}) for r in rows}


FORM_SENT = "This application was already sent; its form questions are no longer drafted."
FORM_READ = "This form was read from Greenhouse, so its questions are already listed."
FORM_READ_FROM = {"greenhouse": FORM_READ,               # a form read from a site's data lists its questions (#51); a page
                  "ashby": "This form was read from Ashby, so its questions are already listed."}   # read is a guess: a paste replaces it
FORM_BUSY = "The form's questions are still being read or drafted; wait for that to finish."
NO_QUESTIONS = "Paste at least one question, one per line."
FORM_READING = "The form is still being read: try again in a moment."
FORM_PARKED = "A form job is waiting in Needs you: run it again or dismiss it first."


def form_reply(conn, application_id: int, job_id: int | None = None) -> dict:
    """The form section's view (§5, §6), with the job just enqueued or found when there is one."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    row = db.get(conn, "application", application_id)
    view = form_said(tailor_agent.form_view(conn, row), row, apply_agent.saved_answers(conn))
    return {"job_id": job_id, "form": view} if job_id is not None else view


REDRAFT_REPLACES = "Redrafting replaces your edit with a new draft, and your edit is not kept."


def form_said(view: dict | None, application: dict, saved: list[dict] | None = None) -> dict | None:
    """A form view with `source_said`, where it was read from in words, beside its `source` (issue 407, §5); `link`, the
    link the user chose with Use this link, {url, at}, null with none; and on each drafted question `edit`, the user's edit of its
    answer, {text, at, words, characters}, null with none, `edit_said`, "Your edit is saved" beside one, and
    `redraft_said`, what a Redraft's question adds about it (issue 452). With `saved`, apply.saved_answers read once for
    the request, `suggestions`: each question with no answer, one for the user and a drafted one with no draft and no edit,
    as `{label, group, saved_answer, suggestion}`, the saved answer its wording is answered from and one close to it,
    offered and never applied (issue 454); the questions themselves are as they were. A question the whole-text writer
    drafted carries `whole`, how it was built, read from what the writer stored (`whole_view`, issue 1169)."""
    from jobagent.agents import apply as apply_agent
    if not isinstance(view, dict):
        return view
    answers = application.get("answers") or {}
    mine = answers.get("edits") or {}
    stored = (application.get("form_drafts") or {}).get("fields") or {}

    def drafted(d: dict) -> dict:
        e = mine.get(d["name"]) if isinstance(mine.get(d["name"]), dict) else None
        built = whole_view(stored.get(d["name"]))
        return {**d, "edit": edit_view(e) if e else None, "edit_said": apply_agent.EDIT_SAVED if e else None,
                "redraft_said": REDRAFT_REPLACES if e else None, **({"whole": built} if built else {})}
    link = answers.get("form_link") or None
    out = {**view, "source_said": plain.form_from_said(view.get("source")),
           "link": {"url": link["url"], "at": link["at"]} if link else None,
           "drafted": [drafted(d) for d in view.get("drafted") or []]}
    if saved is not None:
        open_ = [("yours", y["label"]) for y in view.get("yours") or []] + \
                [("drafted", d["label"]) for d in view.get("drafted") or [] if d.get("text") is None and d["name"] not in mine]
        out["suggestions"] = [{"label": label, "group": group, "saved_answer": saved_answer(label, saved),
                               "suggestion": suggestion(label, saved)} for group, label in open_]
    return out


# ------------------------------------------------------------- how a text was built (issue 1169; docs/writer/DESIGN.md §18)

def _flat(x) -> str:
    return " ".join(str(x or "").split())


def _said_or_none(x) -> str | None:
    return _flat(x) or None


def whole_plan(plan: dict | None) -> dict | None:
    """Pass 1's plan as the fold "How it was built" shows it: the point, what the user wants, the lead {work, why}, the tie
    {need, quote, how}, what it shows beyond the fit, what the user brings, what the job asks that is not the user's, and what was
    left out (the plan's `choice.drops` and `not_leading`); None with none of them."""
    if not isinstance(plan, dict):
        return None
    part = lambda k: plan.get(k) if isinstance(plan.get(k), dict) else {}   # noqa: E731
    lead, tie = part("lead"), part("tie")
    out = {"point": _said_or_none(plan.get("point")), "wants": _said_or_none(part("wants").get("what")),
           "lead": {"work": [str(w) for w in lead.get("work") or []], "why": _said_or_none(lead.get("why"))}
           if lead.get("work") or _flat(lead.get("why")) else None,
           "tie": {"need": _said_or_none(tie.get("need")), "quote": _said_or_none(tie.get("quote")),
                   "how": _said_or_none(tie.get("how"))} if any(_flat(tie.get(k)) for k in ("need", "quote", "how")) else None,
           "shows": _said_or_none(part("shows").get("what")), "brings": _said_or_none(part("brings").get("what")),
           "not_his": [_flat(x) for x in plan.get("not_his") or [] if _flat(x)],
           "left_out": [x for x in (_flat(part("choice").get("drops")), _flat(plan.get("not_leading"))) if x]}
    return out if any(v for v in out.values()) else None


def whole_read(view: dict | None) -> dict | None:
    """The cold reader's record as the fold "What a cold reader got" shows it (DESIGN.md §5): what it got (`says` or
    `now_says`), whether the text answers the question, each part and what it does, each fault list that is not empty
    with its sentences, what it changed, its mark (not read a second time, a fault left) and whether it withdrew the
    draft."""
    from jobagent import writer
    if not isinstance(view, dict):
        return None
    record = view.get("record") or {}
    one = lambda s: " / ".join(_flat(x) for x in s) if isinstance(s, list) else _flat(s)   # noqa: E731  (`twice`: a pair)
    return {"model": view.get("model"), "said": _said_or_none(view.get("said")), "answers": _said_or_none(record.get("answers")),
            "parts": [{"starts": _flat(p.get("starts")), "does": _flat(p.get("does"))}
                      for p in record.get("parts") or [] if isinstance(p, dict)],
            "faults": [{"kind": k, "sentences": [one(s) for s in record[k] if one(s)]} for k in writer.FAULTS
                       if record.get(k)],
            "changed": bool(record.get("changed")), "what_changed": _said_or_none(record.get("what_changed")),
            "mark": view.get("mark"), "withdrawn": bool(view.get("withdrawn"))}


def whole_runs(entry: dict) -> list[dict]:
    """The text's runs as the writer stored them (`sources`), {text, cites, paragraph}, a flag's `n` counting from 1."""
    return [{"text": _flat(s.get("text")), "cites": [str(i) for i in s.get("ids") or []], "paragraph": s.get("paragraph") or 0}
            for s in entry.get("sources") or [] if isinstance(s, dict)]


def whole_report(entry: dict, runs: list[dict]) -> dict:
    """What Python reports on a letter's card and fails nothing on (LETTER-DESIGN-REVISED.md §4): whether a sentence
    after the lead cites an id of `shows` (`other_side`), whether the last sentence cites one of `brings` (else it ends
    on a wish), how many sentences cite both the user's material and the job (`ties`), the split of §3.7 as the bench counts it
    (bench.letter_share), and the figures and the tools it names, the user's years not counted (bench.letter_counts)."""
    from jobagent import bench, writer
    plan = entry.get("plan") or {}
    ids = lambda k: set((plan.get(k) or {}).get("ids" if k != "lead" else "work") or [])   # noqa: E731
    lead, shows, brings = ids("lead"), ids("shows"), ids("brings")
    said = [r for r in runs if r["text"]]
    at = max((r["paragraph"] for r in said if set(r["cites"]) & lead), default=-1)
    share = bench.letter_share(writer.render(said), plan)
    counts = bench.letter_counts(" ".join(r["text"] for r in said), shared_corpus())
    return {"other_side": any(set(r["cites"]) & shows for r in said if r["paragraph"] > at),
            "ends_on_wish": not (said and set(said[-1]["cites"]) & brings),
            "ties": sum(1 for r in said if writer.JOB in r["cites"] and set(r["cites"]) - {writer.JOB}),
            "share": [{"kind": k, "words": v["words"], "share": v["share"]} for k, v in share["kinds"].items() if v["words"]],
            "about_you": share["about_you"], "about_job": share["about_job"],
            "figures": list(dict.fromkeys(counts["figures"])), "tools": list(counts["tools"])}


def whole_flags(entry: dict, runs: list[dict]) -> list[dict]:
    """The flags still standing after the mend passes (DESIGN.md §7.1, §7.3), each on its sentence: its check, its kind
    (`fails`, `shown` or `reported`), its reason in the card's words where Jev gave some, and a long sentence's or a
    length's count of words. Nothing here fails a text: `passed` and `failures` say that."""
    out = []
    for f in entry.get("flags") or []:
        n = f.get("n")
        out.append({"n": n, "sentence": runs[n - 1]["text"] if isinstance(n, int) and 0 < n <= len(runs) else None,
                    "check": str(f.get("check") or ""), "kind": f.get("kind") or "reported",
                    "why": _flat(f.get("card") or f.get("why")), "words": f.get("words")})
    return out


def whole_outside(record: dict | None, text: str | None) -> dict | None:
    """The outside reader's record (issue 1197) as its fold shows it: the model, the point it got, its mark when its call
    failed, and each comment with its kind, its words and the numbered sentences it is on, numbered as the reader read
    them (writer.outside_draft, on the text as it was shown)."""
    from jobagent import writer
    if not isinstance(record, dict):
        return None
    _, numbered = writer.outside_draft(text or "")
    by_n = {s["n"]: s["text"] for s in numbered}
    return {"model": record.get("model"), "point": _said_or_none(record.get("point")), "mark": record.get("mark"),
            "comments": [{"n": [int(n) for n in c.get("n") or []], "kind": str(c.get("kind") or "other"),
                          "sentences": [{"n": int(n), "text": by_n.get(n, "")} for n in c.get("n") or []],
                          "quote": _flat(c.get("quote")), "comment": _flat(c.get("comment"))}
                         for c in record.get("comments") or [] if isinstance(c, dict)]}


def whole_review(review: dict | None) -> dict | None:
    """A onecall letter's two reads and its revise (issue 1349) as they are shown beside it, plainly, failing nothing:
    the fact check's findings and the reading note's notes, each with whether the revise took it and why, its model and
    `mark` NOT_READ when its call failed; whether the revise was called and whether its revision stands (`revised`); why
    a revision was dropped; the revise's failure; and how far over the form's limit the letter still is."""
    from jobagent import writer
    if not isinstance(review, dict):
        return None
    facts, style, rv = (review.get(k) if isinstance(review.get(k), dict) else {} for k in ("facts", "style", "revise"))
    took = [t for t in rv.get("took") or [] if isinstance(t, dict) and isinstance(t.get("comment"), dict)]
    used: set[int] = set()

    def at(about, comment) -> dict:
        """The revise's entry on this comment, matched on its own `comment` (about and comment), never by position
        (issue 1370); {} when none matches, so a finding the reply left out shows no Taken line."""
        key = (_flat(about), _flat(comment))
        for i, t in enumerate(took):
            if i not in used and (_flat(t["comment"].get("about")), _flat(t["comment"].get("comment"))) == key:
                used.add(i)
                return t
        return {}
    said = lambda t: {"took": t.get("took") if isinstance(t.get("took"), bool) else None,   # noqa: E731
                      "why": _said_or_none(t.get("why"))}
    findings = [f for f in facts.get("findings") or [] if isinstance(f, dict)]
    notes = [n for n in style.get("notes") or [] if isinstance(n, dict)]
    read = lambda r: {"model": r.get("model"), "mark": writer.NOT_READ if r.get("failure") else None}   # noqa: E731
    failure = rv.get("failure") if isinstance(rv.get("failure"), dict) else None
    return {"facts": {**read(facts), "findings": [{**{k: _flat(f.get(k)) for k in ("sentence", "claim", "against", "problem")},
                                                    **said(at(f.get("sentence"), f.get("problem")))} for f in findings]},
            "style": {**read(style), "notes": [{"about": _flat(n.get("about")), "note": _flat(n.get("note")),
                                                **said(at(n.get("about"), n.get("note")))} for n in notes]},
            "called": bool(rv.get("called")), "revised": rv.get("kept") is False,
            "dropped": [_flat(x) for x in rv.get("dropped") or [] if _flat(x)],
            "failure": _said_or_none((failure or {}).get("reason")),
            "over": [_flat(x) for x in rv.get("over") or [] if _flat(x)]}


def whole_view(entry: dict | None) -> dict | None:
    """How a text the whole-text writer drafted was built (issue 1169; docs/writer/DESIGN.md §18; contract.WholeText):
    None for a text another writer drafted. Read only from what the writer stored, `plan`, `read`, `first_text`,
    `sources`, `flags` and `outside`, with no call: the plan, pass 1's text when the reader or the mends changed it, the
    cold reader's record, a letter's report, the flags left, and the outside reader's comments where it stored some; a
    letter of the one-call writer (issue 1349) the same, with its two reads and its revise (`whole_review`)."""
    from jobagent import writer
    if not isinstance(entry, dict) or (entry.get("drafted_by") or {}).get("writer") not in (writer.WRITER, writer.ONECALL):
        return None
    by = entry["drafted_by"]
    runs = whole_runs(entry)
    first = writer.stripped(entry.get("first_text") or "") or None
    now = writer.stripped(entry.get("body") or "")
    letter = entry.get("group") == "cover_letter"
    drafted = entry.get("state") == "drafted"
    out = {"model": by.get("model"), "at": by.get("at"), "passes": entry.get("pass") or 0, "letter": letter,
           "plan": whole_plan(entry.get("plan")),
           "first_text": first if first and _flat(first) != _flat(now) else None,
           "read": whole_read(entry.get("read")),
           "report": whole_report(entry, runs) if letter and drafted and runs else None,
           "flags": whole_flags(entry, runs)}
    if "outside" in entry:
        out["outside"] = whole_outside(entry["outside"], entry.get("text"))
    if "review" in entry:                            # a onecall letter's reads and revise (issue 1349)
        out["review"] = whole_review(entry["review"])
    return out


def saved_answer(label: str, saved: list[dict]) -> dict | None:
    """The saved answer a question as worded is answered from, by its own question or a confirmed wording (issue 454)."""
    from jobagent.agents import apply as apply_agent
    got = apply_agent.answered_by(label, saved)
    return {"answer_id": got["id"], "answer": got["answer"], "said": apply_agent.SAVED_SAID} if got else None


def suggestion(label: str, saved: list[dict]) -> dict | None:
    """A saved answer whose question is close to this one, offered with its words; never applied (issue 454, §2.7)."""
    from jobagent.agents import apply as apply_agent
    got = apply_agent.close_answer(label, saved)
    return {"answer_id": got["id"], "question": got["question"], "answer": got["answer"], "wording": label,
            "said": apply_agent.SUGGEST_SAID.format(question=got["question"])} if got else None


# ------------------------------------------------------------- the You page (issue 454; the plan's §4.13, B10 and B11)

WORDING_LIMIT = 1000                                  # characters in a confirmed wording (the builder's pick)
NO_WORDING = "A wording needs some text."
LONG_WORDING = f"A wording is at most {WORDING_LIMIT} characters."
NO_ANSWER_TEXT = "This saved answer has no text, so no wording can be answered from it."
OTHER_QUESTION = "That wording is another saved answer's own question, which answers it first."
NO_ITEM = "That is not an item on the You page."
BLANK_NOTE = "A note needs some text."
LONG_NOTE = f"A note is at most {NOTE_LIMIT} characters."
NO_ANSWERS = "No saved answers yet. They appear here as you give them."
READ_ONLY = ("Read only: Proof shows what it works from and never writes to config/. Mark what is wrong, then fix it"
             " in the file.")
NOT_SET = "Not set"
NO_PROFILE = "config/profile.yaml can't be read, so the profile can't be shown."
TAILOR_SAID = "Written by the Tailor ({model})"
YOURS_SAID = "Your answer"
NEVER_USED = "Not used on a form yet."
USED_SAID = "Last used on the form for {where}"


def notes_by_item(conn) -> dict[str, list[dict]]:
    """Every note the user hasn't cleared, by its item, oldest first: what the You page shows beside each item."""
    out: dict[str, list[dict]] = {}
    for n in conn.execute("SELECT id, item, note, created_at FROM wrong_note WHERE user_id = 1 AND cleared_at IS NULL"
                          " ORDER BY created_at, id"):
        out.setdefault(n["item"], []).append({"id": n["id"], "note": n["note"], "created_at": n["created_at"]})
    return out


def last_uses(conn) -> dict[int, dict]:
    """Each saved answer's last use, by its id, from the form jobs' records (issue 454): an application whose fill
    trace (`answers.fields`, a server fill's or Fill this form's) names it as `bank:<id>`, at the later of its newest
    fill_application job's end, or start while it is parked, and its browser session's start; the latest use wins, and
    a trace with no time loses to one with a time. An answer no trace names falls back to the row's own `last_used`."""
    fills = {r[0]: r[1] for r in conn.execute("""SELECT json_extract(payload, '$.application_id'),
                                                        MAX(COALESCE(finished_at, started_at)) FROM job
                                                 WHERE kind = 'fill_application' GROUP BY 1""") if r[0] is not None}
    out: dict[int, dict] = {}
    for r in conn.execute("""SELECT a.id, a.posting_id, a.answers, c.name AS company, p.title FROM application a
                             LEFT JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                             WHERE a.answers LIKE '%"bank:%' ORDER BY a.id"""):
        answers = json.loads(r["answers"] or "{}")
        browser = (answers.get("browser") or {}).get("started_at")
        at = max((t for t in (fills.get(r["id"]), browser) if t), default=None)
        use = {"application_id": r["id"], "posting_id": r["posting_id"], "company": r["company"], "title": r["title"], "at": at}
        for f in answers.get("fields") or []:
            src = str(f.get("source") or "")
            if src.startswith("bank:") and src[5:].isdigit():
                n = int(src[5:])
                if n not in out or (at or "", r["id"]) >= (out[n]["at"] or "", out[n]["application_id"] or 0):
                    out[n] = use
    for r in conn.execute("SELECT id, last_used FROM answer_bank WHERE last_used IS NOT NULL"):
        out.setdefault(r["id"], {"application_id": None, "posting_id": None, "company": None, "title": None,
                                 "at": r["last_used"]})
    return out


def where_said(company: str | None, title: str | None) -> str:
    return f"{company}: {title}" if company and title else company or title or "a posting no longer stored"


def answer_item(row: dict, wordings: list[dict], used: dict | None, origin: dict | None, notes: list[dict]) -> dict:
    """One saved answer as GET /api/answers lists it (issue 454): its question and answer, where it came from (the
    Tailor, by the row's model, else the user's own) and the posting it was first given for, the other wordings the user confirmed,
    and where it was last used."""
    source = "tailor" if row["model"] else "you"
    said = TAILOR_SAID.format(model=row["model"]) if row["model"] else YOURS_SAID
    if origin:
        said += f", first given for {where_said(origin['company'], origin['title'])}"
    return {"id": row["id"], "question": row["question_normalized"], "answer": row["answer_text"],
            "char_limit": row["char_limit"], "source": source, "source_said": said + ".", "model": row["model"],
            "origin": origin, "wordings": wordings, "times_used": row["times_used"], "last_used": used,
            "last_used_said": USED_SAID.format(where=where_said(used["company"], used["title"])) + "."
                              if used and used["application_id"] is not None else
                              (f"Last used {used['at']}." if used else NEVER_USED),
            "notes": notes}


def answers_view(conn, only: int | None = None) -> dict:
    """GET /api/answers (issue 454, B10): every saved answer, newest first, and the line an empty list shows."""
    wordings: dict[int, list[dict]] = {}
    for w in conn.execute("SELECT id, answer_id, wording, created_at FROM answer_wording WHERE user_id = 1 ORDER BY id"):
        wordings.setdefault(w["answer_id"], []).append({"id": w["id"], "wording": w["wording"], "at": w["created_at"]})
    used, notes = last_uses(conn), notes_by_item(conn)
    where = " AND b.id = ?" if only is not None else ""
    rows = conn.execute(f"""SELECT b.*, c.name AS company, p.title FROM answer_bank b
                            LEFT JOIN posting p ON p.id = b.posting_id_origin LEFT JOIN company c ON c.id = p.company_id
                            WHERE b.user_id = 1{where} ORDER BY b.id DESC""", (only,) if only is not None else ())
    items = [answer_item(dict(r), wordings.get(r["id"], []), used.get(r["id"]),
                         {"posting_id": r["posting_id_origin"], "company": r["company"], "title": r["title"]}
                         if r["posting_id_origin"] is not None else None, notes.get(f"answer:{r['id']}", []))
             for r in rows]
    return {"answers": items, "empty_said": None if items else NO_ANSWERS}


def confirm_wording(conn, answer_id: int, wording: str) -> dict:
    """POST /api/answers/:id/wordings {wording} (issue 454, B10): the user's one click, confirming that this saved answer
    answers the wording a form asked, kept as asked and normalized as the bank matches it, so the next form that asks
    it is answered from the bank (apply.bank). A wording already confirmed for another answer moves to this one, the user's
    newest click; the answer's own question stores nothing. A blank or overlong wording is a 422, an answer with no text
    or a wording that is another answer's own question a 409, each in a sentence. The answer as GET /api/answers lists it."""
    text = wording.strip()
    if not gh_form.normal(text):
        raise HTTPException(422, NO_WORDING)
    if len(text) > WORDING_LIMIT:
        raise HTTPException(422, LONG_WORDING)
    with db.transaction(conn):
        row = db.get(conn, "answer_bank", answer_id)
        if row["answer_text"] is None:
            raise HTTPException(409, NO_ANSWER_TEXT)
        normal = gh_form.normal(text)
        if normal != row["question_normalized"]:
            if conn.execute("SELECT 1 FROM answer_bank WHERE user_id = 1 AND question_normalized = ? AND answer_text IS NOT NULL"
                            " AND id != ?", (normal, answer_id)).fetchone():
                raise HTTPException(409, OTHER_QUESTION)
            conn.execute(f"""INSERT INTO answer_wording (answer_id, wording, wording_normalized) VALUES (?, ?, ?)
                             ON CONFLICT (user_id, wording_normalized) DO UPDATE SET answer_id = excluded.answer_id,
                             wording = excluded.wording, created_at = {db.NOW}""", (answer_id, text, normal))
    return answers_view(conn, answer_id)["answers"][0]


def profile_keys() -> tuple[str, ...]:
    """The profile's keys the forms are answered from (§2.7, the fixed table, the links, the demographics, the legal
    rule and the education block), a legal name after the name's two parts: what the You page's Profile lists."""
    from jobagent.agents import apply as apply_agent
    keys = list(apply_agent.TABLE_KEYS)
    keys.insert(keys.index("identity.last_name") + 1, apply_agent.LEGAL_NAME)
    return tuple(keys)


def profile_value(prof: dict, key: str):
    """A profile key's value as a form gets it, shown as text (a list as a list of text), or None when it isn't set;
    an education end month or year from the graduation it is read from, as the fill reads it (apply.education_value)."""
    from jobagent.agents import apply as apply_agent
    if key.startswith("education."):
        got = apply_agent.education_value({"required": False}, prof, key)["answer"]
    else:
        got = apply_agent.value_of(prof, key)
    if got is None or got == [] or isinstance(got, dict):
        return None
    return [apply_agent.shown(v) for v in got] if isinstance(got, list) else apply_agent.shown(got)


def profile_view(conn) -> dict:
    """GET /api/you/profile (issue 454, B11): each profile field the forms use, read only, its value or "Not set" with
    where to set it, and the notes beside it. Nothing is written."""
    import yaml
    from jobagent.agents import apply as apply_agent
    try:
        prof = apply_agent.profile()
    except (OSError, yaml.YAMLError, apply_agent.NotAProfile) as e:
        raise HTTPException(503, NO_PROFILE) from e
    notes = notes_by_item(conn)
    fields = []
    for key in profile_keys():
        value = profile_value(prof, key)
        where = (f"Set {key}, or education.graduation, in config/profile.yaml." if key in ("education.end_month", "education.end_year")
                 else f"Set {key} in config/profile.yaml.")
        fields.append({"key": key, "label": db.profile_label(key), "value": value, "set": value is not None,
                       "said": NOT_SET if value is None else None, "where": where if value is None else None,
                       "notes": notes.get(f"profile:{key}", [])})
    return {"read_only_said": READ_ONLY, "fields": fields}


def ledger_now() -> tuple[dict, dict]:
    """The claims ledger and the bullet bank, read from the files the Tailor reads (tailor.CONFIG)."""
    from jobagent.agents import tailor as tailor_agent
    from jobagent.verify import ledger as ledger_check
    claims = llm.load_yaml((tailor_agent.CONFIG / "claims.yaml").read_text(encoding="utf-8")) or {}
    return claims, ledger_check.load_bank(str(tailor_agent.CONFIG / "latex" / "bullets.tex"))


# GET /api/search's groups of what no table holds (issue 1911, §5): the user's files in config/, read as the You page and the
# writers read them and held on the API's shelf (search_index.Shelf), never in the database; and what needs the user now.

def listed(value) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def profile_entries() -> list[search_index.Entry]:
    """The You page's Profile, field by field: its fixed list of keys and the words it shows for each, so nothing else
    of config/profile.yaml, a password or a token, is ever read into the search."""
    from jobagent.agents import apply as apply_agent
    prof = apply_agent.profile()
    return [search_index.Entry("profile", key, db.profile_label(key), NOT_SET if (value := profile_value(prof, key)) is None
                               else listed(value), search_index.you_at(f"profile:{key}")) for key in profile_keys()]


def ledger_entries() -> list[search_index.Entry]:
    """The ledger's projects and facts, as the You page shows them, and the bank's bullets, each opening the project it
    is on; a bullet no project names opens the page."""
    claims, bank = ledger_now()
    out, backs = [], {}
    for p in claims.get("projects") or []:
        name, at = str(p.get("name") or p["id"]), search_index.you_at(f"project:{p['id']}")
        said = [p.get("employer"), p.get("period"), p.get("role"), listed(p.get("tech") or []), listed(p.get("never_say") or [])]
        out.append(search_index.Entry("project", p["id"], name, ". ".join(str(t) for t in said if t), at))
        out += [search_index.Entry("fact", f["id"], name, " ".join(str(t) for t in (f.get("text"), f.get("value")) if t is not None),
                                   search_index.you_at(f"fact:{f['id']}")) for f in p.get("facts") or []]
        backs |= {b: (name, at) for b in p.get("exemplars") or []}
    return out + [search_index.Entry("bullet", b, backs.get(b, ("Resume bullet", ""))[0], text, backs.get(b, ("", "/you"))[1])
                  for b, (_, text) in bank.items()]


def told_at(entry: dict) -> str:
    """Where a story or a topic opens: neither console shows the user's texts, so the You page at the project it tells."""
    projects = entry.get("projects") or []
    return search_index.you_at(f"project:{projects[0]}") if projects else "/you"


def story_entries() -> list[search_index.Entry]:
    from jobagent import stories
    data = llm.load_yaml(Path(stories.STORIES).read_text(encoding="utf-8")) or {}
    return [search_index.Entry("story", e["id"], str(e.get("name") or e.get("question") or "A closing paragraph"), str(e["text"]), told_at(e))
            for name in stories.LISTS for e in data.get(name) or []]


def topic_entries() -> list[search_index.Entry]:
    """The user's topics file: each interest, topic and closing that is on, and the user's own texts under their ids. What the user turned
    off or withdrew, and the notes the writer alone reads, are left out."""
    from jobagent import topics
    data = llm.load_yaml(Path(topics.TOPICS).read_text(encoding="utf-8")) or {}
    out = [search_index.Entry("topic", f"{kind}:{e['id']}", str(e.get("name") or title),
                              " ".join(map(str, e["beats"].values())) if "beats" in e else str(e["text"]), told_at(e))
           for kind, name, title in (("interest", "interests", "An interest"), ("topic", "topics", "A topic"),
                                     ("end", "closings", "A closing"))
           for e in data.get(name) or [] if topics.on(e)]
    return out + [search_index.Entry("topic", key, OWN_TEXTS.get(e["kind"], "Your own text"), e["text"], told_at(e))
                  for key, e in topics.own_texts(data).items()]


OWN_TEXTS = {"opening": "An opening", "closing": "A closing", "form": "A form answer", "hard": "A hard problem", "jobigent": "Jobigent"}


def config_sources() -> dict:
    """source -> (the files it is read from, what reads them): looked up when asked, since tests move the files."""
    from jobagent import stories, topics
    from jobagent.agents import tailor as tailor_agent
    return {"the profile": ((llm.PROFILE_PATH,), profile_entries),
            "the ledger": ((tailor_agent.CONFIG / "claims.yaml", tailor_agent.CONFIG / "latex" / "bullets.tex"), ledger_entries),
            "the stories": ((stories.STORIES,), story_entries), "the topics": ((topics.TOPICS,), topic_entries)}


def file_stamp(path) -> tuple:
    try:
        stat = os.stat(path)
        return str(path), stat.st_mtime_ns, stat.st_size
    except OSError:
        return str(path), None, None


def fill_shelf(conn, shelf: search_index.Shelf) -> bool:
    """The user's files where one changed, and the resume pages that landed since. True while a thread still reads pages."""
    for source, (files, read) in config_sources().items():
        shelf.keep(source, tuple(map(file_stamp, files)), read)
    root = RESUME_ROOT or db.ROOT / "out"
    return shelf.pages(conn, lambda stored: db.file_under(stored, root))


def search_everything(conn, q: str, shelf: search_index.Shelf, notices: list[dict]) -> dict:
    """GET /api/search (§5): db.search's reply, and after its groups those of what no table holds (issue 1911): the
    resume pages, the user's stories and topics, the You page's facts and the bullets, the notifications in `notices`, the standing
    alarms among them, by the words they show, and the failed and waiting jobs."""
    out, asked, state = db.search(conn, q), search_index.words(q), search_index.state_of(q)
    if fill_shelf(conn, shelf) and out["indexing"] is None:
        out["indexing"] = search_index.INDEXING
    held = shelf.groups(("resume", "story", "fact"), asked)
    for row in held[0]["rows"]:                      # a page is named by its posting as it is now
        named = conn.execute("""SELECT c.name, p.title, a.submitted_at FROM application a JOIN posting p ON p.id = a.posting_id
            LEFT JOIN company c ON c.id = p.company_id WHERE a.id = ?""", (row["id"],)).fetchone()
        row["company"], row["title"], row["at"] = named or (None, None, None)
    now, wanted = search_index.Shelf(), search_index.words(state.kept) if state else asked
    if asked:
        now.put("notifications", [search_index.Entry("notification", n["id"], n["title_said"], n["body_said"],
                                                     f"/notifications?at={quote(n['id'], safe=':')}", at=n["at"]) for n in notices])
        now.put("jobs", search_index.job_entries(conn, state, wanted))
    out["groups"] += held + now.groups(("notification",), asked) + now.groups(("job",), wanted)
    now.conn.close()
    return out


def text_or_none(value) -> str | None:
    return None if value is None else str(value)


def facts_view(conn) -> dict:
    """GET /api/you/facts (issue 454, B11): each ledger project in its order, with the role the user may claim, the
    technologies a bullet may name, its facts, each with the audience in force (its own, else the project's), what it
    must never say, and the bank's bullets it backs, with the notes beside each project and fact. Nothing is written."""
    claims, bank = ledger_now()
    notes = notes_by_item(conn)
    projects = []
    for p in claims.get("projects") or []:
        backed = [b for b in p.get("exemplars") or [] if b in bank]
        projects.append({
            "id": p["id"], "name": text_or_none(p.get("name")), "employer": text_or_none(p.get("employer")),
            "period": text_or_none(p.get("period")), "role": text_or_none(p.get("role")),
            "audience": text_or_none(p.get("audience")), "tech": [str(t) for t in p.get("tech") or []],
            "never_say": [str(t) for t in p.get("never_say") or []], "bullets": len(backed), "bullet_ids": backed,
            "facts": [{"id": f["id"], "kind": text_or_none(f.get("kind")), "text": str(f.get("text") or ""),
                       "audience": text_or_none(f.get("audience") or p.get("audience")),
                       "value": text_or_none(f.get("value")), "confidence": text_or_none(f.get("confidence")),
                       "notes": notes.get(f"fact:{f['id']}", [])} for f in p.get("facts") or []],
            "notes": notes.get(f"project:{p['id']}", [])})
    return {"read_only_said": READ_ONLY, "projects": projects}


def you_item(conn, item: str) -> bool:
    """Whether the item names something the You page shows: a profile field, a saved answer, a ledger project or fact."""
    kind, _, ref = item.partition(":")
    if kind == "profile":
        return ref in profile_keys()
    if kind == "answer":
        return ref.isdigit() and conn.execute("SELECT 1 FROM answer_bank WHERE id = ?", (int(ref),)).fetchone() is not None
    if kind in ("project", "fact"):
        projects = ledger_now()[0].get("projects") or []
        ids = {p["id"] for p in projects} if kind == "project" else {f["id"] for p in projects for f in p.get("facts") or []}
        return ref in ids
    return False


def note_view(conn, row: dict) -> dict:
    """A "This is wrong" note as its routes reply: the note, its item in words and where it is fixed."""
    return {"id": row["id"], "item": row["item"], "item_said": db.note_item_said(conn, row["item"]),
            "place": db.note_place(row["item"]), "note": row["note"], "created_at": row["created_at"],
            "cleared_at": row["cleared_at"]}


def add_wrong_note(conn, item: str, note: str) -> dict:
    """POST /api/you/notes {item, note} (issue 454, B11): the user's "This is wrong" note, kept beside the item and shown in
    Watch (GET /api/alarms, `wrong_note`) until the user clears it. Nothing in config/ is written. An item the page doesn't
    show, or a blank or overlong note, is a 422 in a sentence."""
    text, item = note.strip(), item.strip()
    if not text:
        raise HTTPException(422, BLANK_NOTE)
    if len(text) > NOTE_LIMIT:
        raise HTTPException(422, LONG_NOTE)
    if not you_item(conn, item):
        raise HTTPException(422, NO_ITEM)
    with db.transaction(conn):
        note_id = db.insert(conn, "wrong_note", {"item": item, "note": text})
    return note_view(conn, db.get(conn, "wrong_note", note_id))


def clear_wrong_note(conn, note_id: int) -> dict:
    """POST /api/you/notes/:id/clear (issue 454): the note leaves Watch and the You page; clearing it again changes
    nothing. The note, with `cleared_at`."""
    with db.transaction(conn):
        row = db.get(conn, "wrong_note", note_id)
        if row["cleared_at"] is None:
            db.update(conn, "wrong_note", note_id, {"cleared_at": db.now(conn)})
    return note_view(conn, db.get(conn, "wrong_note", note_id))


def edit_view(e: dict) -> dict:
    """The user's edit as the form view shows it: its text, when the user saved it, and its words and characters (issue 452)."""
    return {"text": e["text"], "at": e["at"], "words": len(e["text"].split()), "characters": len(e["text"])}


def live_said(view: dict) -> dict:
    """The live view with `state_said` and `reason_said` beside its state and reason, each null where the console says
    nothing for that code (issue 407, §5)."""
    return {**view, "state_said": plain.live_state_said(view["state"]), "reason_said": plain.live_reason_said(view["reason"])}


def dismiss_parked_texts(conn, application_id: int) -> None:
    """The form's texts parked in Needs you, each by its own job, dismissed inside the caller's transaction as the whole
    form is queued to be drafted again, which writes each of them again (issue 2179; §2.1, Dismissing)."""
    from jobagent.agents import tailor as tailor_agent
    for job_id in tailor_agent.parked_texts(conn, application_id):
        jobs.dismiss(conn, job_id)


def form_job(conn, application_id: int, draft: str, quoted: "QuoteIn | None" = None) -> dict:
    """POST /api/applications/:id/form/read and /form/draft (§5): tailor_answer at console priority, which
    reads the form free and, for draft "again", drafts its written answers and cover letter in one call. 409 for a sent
    application or an archived posting. A form job still to finish is returned when it does what was asked (a read, or a
    draft again); Draft again never quietly returns one that won't draft: 409 while a read is still to run, or while a
    form job waits in Needs you (fix round 1), and for a form whose posting closed (fix round 3). A text of the form parked
    by its own job (tailor.parked_texts) refuses nothing: Draft again dismisses it, since it writes that text again
    (issue 2179). Under policy.answer_writer
    topics or whole (issue 1167), Draft again puts the company's research ahead of its job while it isn't fresh (research.ahead), as a landed
    page did before policy.draft_on_land (issue 1125); a second click while it waits returns that research job.
    `quoted`, the range Draft again showed, goes on the tailor_answer itself, so the research carries it in its `then`
    (issue 1496); a research already waiting whose draft has none takes it the same way (issue 1557). {job_id, form}."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if row["submitted_at"] is not None:
            raise HTTPException(409, FORM_SENT)
        if draft == "again" and (row["form"] or {}).get("gone"):   # a closed posting is never drafted (fix round 3)
            raise HTTPException(409, apply_agent.GONE)
        if pending := tailor_agent.standing_form_job(conn, application_id):
            if draft == "again" and pending["state"] == "needs_input":
                raise HTTPException(409, FORM_PARKED)
            if draft == "again" and (pending["payload"] or {}).get("draft") != "again":
                raise HTTPException(409, FORM_READING)
            job_id = pending["id"]
        elif draft == "again" and (waiting := db.pending_form_research(conn, application_id, "again")):
            job_id = waiting["id"]                    # a Draft again already waits on the company's research
            if quoted is not None:                    # its draft takes this quote when it has none yet (issue 1557)
                conn.execute("""UPDATE job SET payload = json_set(payload, '$.then.payload.quoted', json(?))
                                WHERE id = ? AND json_extract(payload, '$.then.payload.quoted') IS NULL""",
                             (json.dumps({"low": quoted.low, "high": quoted.high}), job_id))
        else:
            item = {"kind": "tailor_answer", "payload": {"posting_id": posting["id"], "application_id": application_id,
                                                         "draft": draft}, "priority": CONSOLE_PRIORITY}
            if draft == "again":
                dismiss_parked_texts(conn, application_id)
            if quoted is not None:                    # before the research goes ahead: keep_quote never writes on its job
                item["payload"]["quoted"] = {"low": quoted.low, "high": quoted.high}
            if draft == "again" and tailor_agent.answer_writer() in ("topics", tailor_agent.WHOLE):   # the research a
                from jobagent import research                 # landed page no longer fetches, first (issues 1125, 1167)
                item = research.ahead(conn, posting.get("company_id"), item, posting["id"])
            job_id = jobs.enqueue(conn, item["kind"], item["payload"], priority=CONSOLE_PRIORITY)
    return form_reply(conn, application_id, job_id)


NO_SUCH_QUESTION = "The form holds no such question to draft."
NO_EARLIER = "This question has no earlier draft."


EDIT_HELD = ("This answer holds your edit, and a Redraft replaces it: Redraft it again from the form, whose question "
             "says so.")


def redraft_form(conn, application_id: int, key: str, note: str, replace_edit: bool = False) -> dict:
    """POST /api/applications/:id/form/redraft {key, note, replace_edit?} (§5, #142): tailor_answer with draft "one", the
    key and the user's note, at console priority, which redrafts that one question. 409 as Draft again refuses (a sent
    application, an archived or closed posting) and for any form job still to finish, the parked one with its own line;
    422 for a key the form's drafted questions don't hold, before anything is enqueued. An answer the user edited is redrafted
    only with `replace_edit` true, the user's edit removed as the job is enqueued; without it, 409 EDIT_HELD (issue 452).
    {job_id, form}."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if row["submitted_at"] is not None:
            raise HTTPException(409, FORM_SENT)
        if (row["form"] or {}).get("gone"):
            raise HTTPException(409, apply_agent.GONE)
        if pending := db.pending_form_job(conn, application_id):
            raise HTTPException(409, FORM_PARKED if pending["state"] == "needs_input" else FORM_BUSY)
        if key not in {f["name"] for f in tailor_agent.drafted_fields(row["form"] or {})}:
            raise HTTPException(422, NO_SUCH_QUESTION)
        stored = row["answers"] or {}
        if key in (stored.get("edits") or {}):       # the user's edit goes only when the user was asked (issue 452)
            if not replace_edit:
                raise HTTPException(409, EDIT_HELD)
            db.update(conn, "application", application_id,
                      {"answers": {**stored, "edits": {k: v for k, v in stored["edits"].items() if k != key}}})
        job_id = jobs.enqueue(conn, "tailor_answer", {"posting_id": posting["id"], "application_id": application_id,
                                                      "draft": "one", "key": key, "note": note}, priority=CONSOLE_PRIORITY)
    return form_reply(conn, application_id, job_id)


def use_earlier_draft(conn, application_id: int, key: str) -> dict:
    """POST /api/applications/:id/form/earlier {key} (§5, #142): Use the earlier draft, free: the question's earlier
    draft becomes its draft again, the one it replaces its earlier. 409 as /form/redraft refuses, with its codes and words
    (an archived or closed posting, a sent application, fix round 1) and for a form job still to finish; 422 for a
    question with no earlier draft. The form's view."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        refuse_archived(db.get(conn, "posting", row["posting_id"]))
        if row["submitted_at"] is not None:
            raise HTTPException(409, FORM_SENT)
        if (row["form"] or {}).get("gone"):
            raise HTTPException(409, apply_agent.GONE)
        if pending := db.pending_form_job(conn, application_id):   # worded as /form/redraft words it (fix round 2)
            raise HTTPException(409, FORM_PARKED if pending["state"] == "needs_input" else FORM_BUSY)
        if not tailor_agent.use_earlier(conn, application_id, key):
            raise HTTPException(422, NO_EARLIER)
    return form_reply(conn, application_id)


NO_SUCH_ANSWER = "The form holds no such drafted question to answer."
BLANK_ANSWER = "Write the answer first: an empty one isn't saved."
ANSWER_CHARS = 20_000                                # an edit at most this long (issue 452)
LONG_ANSWER = f"An answer is at most {ANSWER_CHARS} characters."


def save_form_answer(conn, application_id: int, question: str, answer: str) -> dict:
    """POST /api/applications/:id/form/answer {question, answer} (issue 452; §2.7, §5): the user's edit of one drafted answer,
    stored as the user typed it in `answers.edits[question]` {text, at}, free and with no model call; what the server's fill
    and Fill this form fill in its place, and kept until the user redrafts that answer and says it replaces the user's edit. 422 for a
    question the form's drafted questions don't hold, a blank answer or one over ANSWER_CHARS; 409 as Use the earlier
    draft refuses, for an archived or closed posting and a sent application. {question, edit, edit_said}."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    if not answer.strip():
        raise HTTPException(422, BLANK_ANSWER)
    if len(answer) > ANSWER_CHARS:
        raise HTTPException(422, LONG_ANSWER)
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        refuse_archived(db.get(conn, "posting", row["posting_id"]))
        if row["submitted_at"] is not None:
            raise HTTPException(409, FORM_SENT)
        if (row["form"] or {}).get("gone"):
            raise HTTPException(409, apply_agent.GONE)
        if question not in {f["name"] for f in tailor_agent.drafted_fields(row["form"] or {})}:
            raise HTTPException(422, NO_SUCH_ANSWER)
        stored = row["answers"] or {}
        edit = {"text": answer, "at": db.now(conn)}
        db.update(conn, "application", application_id,
                  {"answers": {**stored, "edits": {**(stored.get("edits") or {}), question: edit}}})
    return {"question": question, "edit": edit_view(edit), "edit_said": apply_agent.EDIT_SAVED}


def set_form_link(conn, application_id: int, url: str) -> dict:
    """PUT /api/applications/:id/form-link {url} (issue 452; §2.7, §5): any http or https link stored as this application's
    form, `answers.form_link` {url, at}, so Use this link outlives a reload: the page Fill the form opens (apply.form_page)
    and the form view's `link`. No fetch and no check of the site: the server's fill still reads the posting's Greenhouse
    form. 422 apply.NOT_A_LINK for anything else; 409 for an archived posting and a sent application. {link, form_page}."""
    from jobagent.agents import apply as apply_agent
    link = apply_agent.web_link(url)
    if link is None:
        raise HTTPException(422, apply_agent.NOT_A_LINK)
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if row["submitted_at"] is not None:
            raise HTTPException(409, apply_agent.SENT)
        stored = {**(row["answers"] or {}), "form_link": {"url": link, "at": db.now(conn)}}
        db.update(conn, "application", application_id, {"answers": stored})
    return {"link": stored["form_link"], "form_page": apply_agent.form_page({**row, "answers": stored}, posting)}


def paste_form(conn, application_id: int, questions: str, cover_letter: bool) -> dict:
    """POST /api/applications/:id/form/paste (§5): a form that wasn't read gets the user's questions, one per line, as its
    fields (source pasted), and tailor_answer drafts them. 422 with no question; 409 for a form read from a site's data
    (Greenhouse or Ashby; a page read takes a paste, #51 fix round 1), a form whose posting closed (fix round 4), a form job still to finish, a sent application or an archived posting,
    before anything is written or enqueued. A parked text of the form is dismissed, as Draft again does it.
    {job_id, form}."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    lines = [line for line in questions.splitlines() if line.strip()]
    if not lines:
        raise HTTPException(422, NO_QUESTIONS)
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if row["submitted_at"] is not None:
            raise HTTPException(409, FORM_SENT)
        if (row["form"] or {}).get("gone"):           # a closed posting takes no paste (fix round 4)
            raise HTTPException(409, apply_agent.GONE)
        if (row["form"] or {}).get("source") in FORM_READ_FROM:
            raise HTTPException(409, FORM_READ_FROM[row["form"]["source"]])
        if tailor_agent.standing_form_job(conn, application_id):
            raise HTTPException(409, FORM_BUSY)
        dismiss_parked_texts(conn, application_id)
        form = apply_agent.pasted_form(lines, cover_letter)
        pasted = {apply_agent.same_label(f["label"]) for f in form["fields"]}   # the user's added questions stay (issue 741)
        form = apply_agent.with_added(form, [f for f in (row["form"] or {}).get("fields") or [] if apply_agent.is_added(f)
                                             and apply_agent.same_label(f["label"]) not in pasted])
        db.update(conn, "application", application_id, {"form": {**form, "read_at": db.now(conn),
                                                                  "counts": apply_agent.form_counts(form["fields"])}})
        job_id = jobs.enqueue(conn, "tailor_answer", {"posting_id": posting["id"], "application_id": application_id,
                                                      "draft": "again"}, priority=CONSOLE_PRIORITY)
    return form_reply(conn, application_id, job_id)


NO_ADDED = "Write at least one question, one per line."
NOT_ADDED = "Already on the form, so not added again: {labels}."
NO_SUCH_ADDED = "The form holds no such question."
NOT_HIS = "Only a question you added can be removed."


JOINED = "Added; it will be drafted with the rest when the waiting draft runs."
AFTER_BATCH = ("Added. The waiting draft's batch request was already sent without it, so it is drafted on its own once "
               "that batch's answer is in: one model call.")   # issue 936


def refuse_form_change(conn, row: dict, posting: dict) -> dict | None:
    """The 409s the paste gives, for adding or removing the user's own questions (issue 741): a sent application, an archived
    posting, a closed one and a form job running or parked, the parked one with its own line. A form job that hasn't
    started (queued, held, or waiting for its batch: tailor.FORM_JOINS) is returned, for the change to join (issue
    893)."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    refuse_archived(posting)
    if row["submitted_at"] is not None:
        raise HTTPException(409, FORM_SENT)
    if (row["form"] or {}).get("gone"):
        raise HTTPException(409, apply_agent.GONE)
    if pending := db.pending_form_job(conn, row["id"]):
        if pending["state"] in tailor_agent.FORM_JOINS:
            return pending
        raise HTTPException(409, FORM_PARKED if pending["state"] == "needs_input" else FORM_BUSY)
    return None


def add_form_questions(conn, application_id: int, questions: str, required: bool = False) -> dict:
    """POST /api/applications/:id/form/add {questions, required?} (§2.6, §5; issue 741): the user's own questions, one per line,
    blank lines dropped, appended to the form's fields whatever its source (apply.added_fields, source `his`, each
    `required` as the user said), kept through every later read; a question already on the form, by its label with spaces and
    case aside, is not added twice and `not_added` lists it. Then tailor_answer with draft "one" and `keys`, the added
    questions a draft is written for, at console priority, as Redraft is: every existing draft stays as it is. While the
    form's job hasn't started (issue 893), no second job: the added keys join its payload (tailor.joined_keys), its run
    drafts them with the rest, `job_id` is that job and `said` is JOINED; a batch request of it stored and not yet sent is
    dropped and the job, if waiting for it, queued again, so its next run asks with them (issue 936). Once a request of
    it was sent or answered (db.batch_asked), the keys go in its `then` instead: the request is used as asked, and a
    successor drafts them alone after it, one call, `said` AFTER_BATCH. 422 with no question; 409 as the paste refuses,
    before anything is written or enqueued. {job_id, form, not_added, said}, the job null when nothing added is drafted
    (every question already on the form, or each one the user's to answer)."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    lines = [line for line in questions.splitlines() if line.strip()]
    if not lines:
        raise HTTPException(422, NO_ADDED)
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        waiting = refuse_form_change(conn, row, posting)
        form = row["form"] or {"fields": []}           # a form never read: the user's questions, until a read finds its own
        added, skipped = apply_agent.added_fields(lines, form.get("fields") or [])
        added = [{**f, "required": required} for f in added]
        job_id, joined = None, None
        if added:
            fields_ = [*(form.get("fields") or []), *added]
            db.update(conn, "application", application_id, {"form": {**form, "fields": fields_,
                                                                      "counts": apply_agent.form_counts(fields_)}})
            keys = [f["name"] for f in tailor_agent.drafted_fields({"fields": added})]
            if keys and waiting:                         # the draft that hasn't started drafts them too (issue 893)
                after = db.batch_asked(conn, waiting["id"])   # its paid request is used as asked (issue 936)
                if not after and db.drop_pending(conn, waiting["id"]):
                    jobs.wake(conn, waiting["id"])       # not yet sent: its next run asks again, with them
                db.update(conn, "job", waiting["id"],
                          {"payload": tailor_agent.joined_keys(waiting["payload"], keys, after=after)})
                job_id, joined = waiting["id"], AFTER_BATCH if after else JOINED
            elif keys:
                job_id = jobs.enqueue(conn, "tailor_answer", {"posting_id": posting["id"], "application_id": application_id,
                                                              "draft": "one", "keys": keys}, priority=CONSOLE_PRIORITY)
    view = form_reply(conn, application_id)
    said = ([joined] if joined else []) + ([NOT_ADDED.format(labels="; ".join(skipped))] if skipped else [])
    return {"job_id": job_id, "form": view, "not_added": skipped, "said": " ".join(said) or None}


def remove_form_question(conn, application_id: int, key: str) -> dict:
    """DELETE /api/applications/:id/form/fields/:key (§5; issue 741): a question the user added leaves the form, with its draft
    and the user's edit of it; free, with no call. 404 for a key the form doesn't hold, 422 for a question the user didn't add, and
    the 409s of /form/add. A form job that hasn't started has the key dropped from its payload (issue 893), and a batch
    request of it not yet sent dropped, the job queued again to ask without it (issue 936). The form's view."""
    from jobagent.agents import apply as apply_agent, tailor as tailor_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        waiting = refuse_form_change(conn, row, db.get(conn, "posting", row["posting_id"]))
        form = row["form"] or {}
        field = next((f for f in form.get("fields") or [] if f["name"] == key), None)
        if field is None:
            raise HTTPException(404, NO_SUCH_ADDED)
        if not apply_agent.is_added(field):
            raise HTTPException(422, NOT_HIS)
        fields_ = [f for f in form["fields"] if f["name"] != key]
        change = {"form": {**form, "fields": fields_, "counts": apply_agent.form_counts(fields_)}}
        drafts = row["form_drafts"] or {}
        if key in (drafts.get("fields") or {}):
            change["form_drafts"] = {**drafts, "fields": {k: v for k, v in drafts["fields"].items() if k != key}}
        answers = row["answers"] or {}
        if key in (answers.get("edits") or {}):
            change["answers"] = {**answers, "edits": {k: v for k, v in answers["edits"].items() if k != key}}
        db.update(conn, "application", application_id, change)
        if waiting and (payload := tailor_agent.joined_keys(waiting["payload"], drop=key)) is not waiting["payload"]:
            db.update(conn, "job", waiting["id"], {"payload": payload})   # the waiting draft drops it (issue 893)
        if waiting and not db.batch_asked(conn, waiting["id"]) and db.drop_pending(conn, waiting["id"]):
            jobs.wake(conn, waiting["id"])               # its unsent request asked for it: asked again without (issue 936)
    return form_reply(conn, application_id)


def submit(conn, application_id: int, viewport: dict | None = None) -> dict:
    """POST /api/applications/:id/submit (§2.7, §5): fill_application with submit: true at console priority,
    which refills the form in a window on the user's Mac, or on the server in the live view at the viewport the console sent,
    and waits for the user to click Submit; max_attempts 1. 409 for a form not filled, a page fill's record (every row's `dom`
    null: its names are the page's handles, #206; a trace from before part three, with no `dom` at all, still submits),
    a sent application, or what a fill refuses; a submit still to finish is returned. {job_id}."""
    from jobagent.agents import apply as apply_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        refuse_by_hand(conn, posting)
        if pending := apply_agent.submit_job(conn, application_id):
            return {"job_id": pending["id"]}
        if why := apply_agent.refusal(conn, row) or (not (row["answers"] or {}).get("fields") and apply_agent.NOT_FILLED):
            raise HTTPException(409, why)
        if apply_agent.browser_state(conn, row["answers"]) in apply_agent.BROWSER_LINES:   # one submit at a time (part three)
            raise HTTPException(409, apply_agent.BROWSER_OPEN)
        if all("dom" in t and t["dom"] is None for t in row["answers"]["fields"]):   # a page fill's record (#206)
            raise HTTPException(409, apply_agent.REFILL)
        answers = {**(row["answers"] or {}), "unconfirmed": None}   # a new try clears the last one's question
        db.update(conn, "application", application_id, {"answers": answers})
        return {"job_id": jobs.enqueue(conn, "fill_application", {"posting_id": posting["id"], "application_id": application_id,
                                                                  "submit": True, **({"viewport": viewport} if viewport else {})},
                                       priority=CONSOLE_PRIORITY)}


def went_through(conn, application_id: int, sent: bool) -> None:
    """POST /api/applications/:id/submitted {sent} (§5): the user's answer to "Did it go through?" after a window closed or timed
    out, or a browser session closed or went the wait with no report. Yes records it as sent at that time, submit_mode
    parked, the posting applied, as Record as sent does; no keeps it filled and not submitted, and the question goes away;
    a submit parked after a crash is dismissed with the answer. 409 with no question asked, or once it was sent."""
    from jobagent.agents import apply as apply_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        answers = dict(row["answers"] or {})
        browser_was = answers.get("browser")             # what "It was sent" changes, kept so its undo is exact (#568)
        unconfirmed = answers.get("unconfirmed")
        if row["submitted_at"] is not None:
            raise HTTPException(409, "This application was already sent.")
        if apply_agent.browser_state(conn, answers) == "timed_out":   # a browser session with no report (part three)
            if not (unconfirmed and not unconfirmed.get("answered")):
                unconfirmed = {"reason": "timed_out", "at": apply_agent.browser_deadline(answers["browser"])}
            answers["browser"] = {**answers["browser"], "ended": "timed_out"}   # answered: the session is over
        if not unconfirmed or unconfirmed.get("answered"):
            raise HTTPException(409, "This application has no submit to confirm.")
        dismissed = None
        if (parked := apply_agent.submit_job(conn, application_id)) and parked["state"] == "needs_input":
            dismissed = {"id": parked["id"], "finished_at": db.get(conn, "job", parked["id"])["finished_at"]}
            db.update(conn, "job", parked["id"], {"state": "dismissed", "finished_at": db.now(conn)})   # answered: it's settled
        if sent:
            undone = {**({"parked_job": dismissed} if dismissed else {}),
                      **({"browser": browser_was} if browser_was != answers.get("browser") else {})}
            record = db.sent_record(row, db.get(conn, "posting", row["posting_id"]), unconfirmed=unconfirmed, **undone)
            db.update(conn, "application", application_id, {"submitted_at": unconfirmed["at"], "submit_mode": "parked",
                                                            "sent_record": record,
                                                            "answers": {**answers, "unconfirmed": {**unconfirmed, "answered": "yes"}}})
            db.update(conn, "posting", row["posting_id"], {"state": "applied"})
        else:
            db.update(conn, "application", application_id, {"answers": {**answers, "unconfirmed": {**unconfirmed, "answered": "no"}}})


WRONG_TOKEN = "This browser session isn't the application's current one."
SESSION_OVER = "This browser session already ended."
BROWSER_NOT_FILLED = "Only a form filled in your browser can be ended here, and this one isn't."


def name_going_out(conn, row: dict) -> str:
    """apply.upload_name, or a 409 whose line names the profile's missing name key (§5; issues 520 and 2573)."""
    from jobagent.agents import apply as apply_agent
    try:
        return apply_agent.upload_name(conn, row)
    except apply_agent.NoName as e:
        raise HTTPException(409, str(e)) from e


def browser_start(conn, application_id: int) -> dict:
    """POST /api/applications/:id/browser/start (§2.7 part three, §5): {token, plan}, recording answers.browser
    {token, started_at, n}; a new start replaces the token, and clears the last try's question. 409, saying why, for a
    form not filled, a sent application, a posting off Greenhouse, a trace with no `dom`, a submit still to finish on the
    server, a missing PDF, or an archived posting."""
    import secrets
    from jobagent.agents import apply as apply_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if why := apply_agent.browser_refusal(conn, row, posting):
            raise HTTPException(409, why)
        stored = row["answers"] or {}
        browser = {"token": secrets.token_urlsafe(32), "started_at": db.now(conn),
                   "n": int((stored.get("browser") or {}).get("n") or 0) + 1}
        db.update(conn, "application", application_id, {"answers": {**stored, "browser": browser, "unconfirmed": None}})
        return {"token": browser["token"],
                "plan": apply_agent.browser_plan({**row, "upload_name": name_going_out(conn, row)})}   # issue 520


def page_answers(conn, application_id: int, body: PageAnswersIn) -> dict:
    """POST /api/applications/:id/answers (§2.7, Fill this form; §5; #162): each field of a form read in the user's browser,
    answered within the request by apply.resolve's order, with no job and no model call; a browser session opened as
    /browser/start opens one, with no stored plan; and what each field got recorded on the application as the server
    fill's trace. {token, url, resume, confirm, fields, counts}. 409 for an application sent, a missing PDF, a submit
    still to finish on the server, or an archived posting; a 409 changes nothing.

    Before it, outside any transaction, Jev reads the form (fields.read, issue 554, §2.7): each trace row it read keeps
    `jev`, with the word patterns' `group` for the field, and the answers `jev_fields`, the calls' ids; a refused request
    asks nothing. Under policy.jev_fields report the reply is the same with the read or without it. Under decide the read
    and the posting's location_fit answer each field (form_decide.answer, issue 1802), and with no read, a failed or
    refused call, only the exact steps do."""
    import secrets
    from jobagent import fields as field_read
    from jobagent.agents import apply as apply_agent
    raw = [f.model_dump() for f in body.fields]
    found = None
    before = db.get(conn, "application", application_id)
    posting = db.get(conn, "posting", before["posting_id"])
    if posting.get("archived_at") is None and posting.get("copy_of") is None \
            and not (apply_agent.page_refusal(conn, before) or apply_agent.submit_job(conn, application_id)):
        name_going_out(conn, before)                 # no name in the profile: refused before Jev is paid (issue 2573)
        found = field_read.read(conn, None, raw, triage.company_name(conn, posting), console=True)
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        if why := apply_agent.page_refusal(conn, row) or (apply_agent.submit_job(conn, application_id) and apply_agent.SUBMIT_PENDING):
            raise HTTPException(409, why)
        entries, trace = apply_agent.page_answers(conn, row, raw, found and found["reads"], posting)
        if found is not None:                        # Jev's read beside the word patterns' group (issue 554)
            for t, f, read in zip(trace, raw, found["reads"]):
                if read is not None:
                    kind = "text" if f["kind"] == "suggest" else f["kind"]   # the word patterns' text box (issue 1805)
                    t["jev"] = {**read, "group": apply_agent.form_group(apply_agent.page_field({**f, "kind": kind}))}
        counts: dict[str, int] = {}
        for t in trace:
            counts[t["source"].split(":")[0]] = counts.get(t["source"].split(":")[0], 0) + 1
        stored = {k: v for k, v in (row["answers"] or {}).items() if k != "jev_fields"}   # a read of an earlier form
        browser = {"token": secrets.token_urlsafe(32), "started_at": db.now(conn),
                   "n": int((stored.get("browser") or {}).get("n") or 0) + 1}
        jev = {"jev_fields": field_read.record(found)} if found is not None else {}
        db.update(conn, "application", application_id, {"answers": {**stored, "fields": trace, "url": body.url, "counts": counts,
                                                                    "browser": browser, "unconfirmed": None, **jev}})
        return {"token": browser["token"], "url": body.url, "resume": name_going_out(conn, row),   # issue 520
                "confirm": {"url": apply_agent.CONFIRM_URL.pattern, "thanks": apply_agent.THANKS.pattern, "flags": "i"},
                "fields": entries, "counts": counts}


def browser_file(application_id: int, n: int, name: str, content: str) -> str:
    """What a report carries in place of a picture, kept as out/forms/<application>/browser-<n>-<name> (fix round 1): the
    filled fields as JSON, the confirmation page's text; the path as the row keeps it."""
    from jobagent.agents import apply as apply_agent
    path = apply_agent.SHOTS / str(application_id) / f"browser-{n}-{name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path.relative_to(db.ROOT)) if path.is_relative_to(db.ROOT) else str(path)


def browser_report(conn, application_id: int, body: BrowserIn) -> None:
    """POST /api/applications/:id/browser {token, event, ...} (§2.7 part three, §5): the extension's reports. A missing or
    wrong token is a 403, but for the console's own `aborted` `no_answer`, which has none, while the session has had no
    report. `filled` keeps each field's name
    and whether it landed in the row, and what each shows in browser-<n>-filled.json; `submitted` keeps the page's text in
    browser-<n>-confirmation.txt and goes through apply.submitted as the window's confirmation does, so submitted_at is set
    and the posting moves to applied; `closed` sets answers.unconfirmed, and the console asks "Did it go through?";
    `aborted`, a start the extension couldn't finish, ends the session with its reason and asks nothing; `ended`, the
    console's "I didn't submit", with or without the token, ends a session that reads filled at the user's word and asks
    nothing, and is refused in any other state, BROWSER_NOT_FILLED (issue 452). A `submitted` report keeps its
    sent_record, so "It wasn't sent after all" undoes it (issue 1011)."""
    import hmac
    import json
    from jobagent.agents import apply as apply_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        stored = dict(row["answers"] or {})
        browser = dict(stored.get("browser") or {})
        console = (body.event == "aborted" and body.reason == "no_answer" and body.token is None   # the console's own,
                   and not browser.get("filled_at")  # only before any report: a late timeout never ends a filling tab
                   or body.event == "ended" and body.token is None)   # the user's "I didn't submit" (issue 452)
        if body.event == "aborted" and body.reason is None:
            raise HTTPException(422, "an aborted report needs its reason")
        if body.event == "ended" and not browser.get("token"):   # no session to end (issue 452)
            raise HTTPException(409, BROWSER_NOT_FILLED)
        if not browser.get("token") or not (console or body.token and hmac.compare_digest(str(browser["token"]).encode(),
                                                                                         body.token.encode())):
            raise HTTPException(403, WRONG_TOKEN)
        if row["submitted_at"] is not None:
            raise HTTPException(409, apply_agent.SENT)
        if browser.get("ended") and not (body.event == "submitted" and browser["ended"] != "submitted"):
            raise HTTPException(409, SESSION_OVER)   # a real submit is always recorded, the session over or not (fix round 3)
        if body.event == "ended" and apply_agent.browser_state(conn, stored) != "filled":
            raise HTTPException(409, BROWSER_NOT_FILLED)
        now = db.now(conn)
        if body.event == "ended":                     # at the user's word: nothing asks "Did it go through?" (issue 452)
            browser.update({"ended": "ended", "ended_at": now})
            db.update(conn, "application", application_id, {"answers": {**stored, "browser": browser}})
        elif body.event == "filled":
            fields = [f.model_dump() for f in body.fields or []]
            kept = browser_file(application_id, browser["n"], "filled.json", json.dumps(fields, ensure_ascii=False, indent=1))
            browser.update({"filled_at": now, "fields": [{k: v for k, v in f.items() if k != "shown"} for f in fields],
                            "filled_file": kept})
            db.update(conn, "application", application_id, {"answers": {**stored, "browser": browser}})
        elif body.event == "submitted":
            text = browser_file(application_id, browser["n"], "confirmation.txt", body.text or "")
            # What the send changes, kept so "It wasn't sent after all" can put it back exactly (#1011): the session and
            # the question as they were before the report.
            record = db.sent_record(row, db.get(conn, "posting", row["posting_id"]), unconfirmed=stored.get("unconfirmed"),
                                    browser=stored.get("browser"))
            browser.update({"ended": "submitted", "seen": body.seen})   # replaces an aborted, timed-out or answered end
            apply_agent.submitted(conn, row, {**stored, "browser": browser}, "confirmed", None, body.url or stored.get("url"), text,
                                  apply_agent.first_lines(body.text or ""))
            db.update(conn, "application", application_id, {"sent_record": record})
        elif body.event == "aborted":
            browser.update({"ended": "aborted", "reason": body.reason})
            db.update(conn, "application", application_id, {"answers": {**stored, "browser": browser}})
        else:
            browser.update({"ended": "closed"})
            db.update(conn, "application", application_id,
                      {"answers": {**stored, "browser": browser, "unconfirmed": {"reason": "closed", "at": now}}})


def fill(conn, application_id: int) -> dict:
    """POST /api/applications/:id/fill (§2.7, §5; step 9 part one): fill_application at console priority, which fills
    the posting's Greenhouse form and stops before Submit. 409 off Greenhouse, for a sent application or a missing PDF,
    each saying why, for an archived or untailored posting; a fill already pending is returned. {job_id}."""
    from jobagent.agents import apply as apply_agent
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        refuse_archived(posting)
        refuse_by_hand(conn, posting)
        if why := apply_agent.refusal(conn, row):
            raise HTTPException(409, why)
        if posting["state"] != "tailored":
            raise HTTPException(409, f"This posting is {state_said(posting)}; only a tailored page's form is filled.")
        if apply_agent.browser_state(conn, row["answers"]) in apply_agent.BROWSER_LINES:   # never orphan an open tab
            raise HTTPException(409, apply_agent.BROWSER_OPEN)
        pending = conn.execute(f"""SELECT id FROM job WHERE kind = 'fill_application' AND state IN ({', '.join('?' * len(db.PENDING))})
                                   AND json_extract(payload, '$.application_id') = ? ORDER BY id DESC LIMIT 1""",
                               (*db.PENDING, application_id)).fetchone()
        if pending:
            return {"job_id": pending["id"]}
        return {"job_id": jobs.enqueue(conn, "fill_application", {"posting_id": posting["id"], "application_id": application_id,
                                                                  "submit": False}, priority=CONSOLE_PRIORITY)}


def link_view(conn, posting_id: int) -> dict:
    """POST /api/postings/:id/application-link's reply (§5): {found, url, source, form, line}. `url` is the form the
    filler reads (apply.form_link) when it is a Greenhouse posting; `source` the posting's own link (`posting`) or where
    `apply_url` came from; `form` "Greenhouse form: <title> at <company>" when found, `line` apply.NO_FORM_FOUND when not."""
    from jobagent.agents import apply as apply_agent
    posting = db.posting(conn, posting_id)
    url = apply_agent.form_link(posting)
    if gh_form.board_of(url) is None:
        return {"found": False, "url": None, "source": None, "form": None, "line": apply_agent.NO_FORM_FOUND}
    title = " ".join((posting["title"] or "").split())
    return {"found": True, "url": url, "source": posting["apply_url_source"] if posting["apply_url"] else "posting",
            "form": f"Greenhouse form: {title} at {posting['company']}", "line": None}


def application_link(conn, posting_id: int, url: str | None) -> dict:
    """POST /api/postings/:id/application-link (#70, §2.7, §5). With `url`, a pasted link: one that leads to a Greenhouse
    form by the search's own rule (apply.pasted_link) is stored as `apply_url` (source `pasted`), any other is a 422
    saying filling covers Greenhouse for now. Both searches take at most apply.FIND_SECONDS. Without one,
    for a posting whose link isn't a form the filler knows and that has no `apply_url`, apply.find_form looks for its
    Greenhouse form, with no model call, and stores what it finds with where it came from. Then link_view."""
    from jobagent.agents import apply as apply_agent
    posting = db.get(conn, "posting", posting_id)
    refuse_archived(posting)
    if url := given(url):
        form = apply_agent.pasted_link(url)           # the network, outside any transaction
        if form is None:
            raise HTTPException(422, apply_agent.NOT_GREENHOUSE_LINK)
        found = (form, "pasted")
    elif posting["apply_url"] or gh_form.board_of(posting["url"]) is not None:
        found = None
    else:
        company = db.get(conn, "company", posting["company_id"]) if posting["company_id"] is not None else None
        found = apply_agent.find_form(posting, company)   # the network, outside any transaction
    if found:
        with db.transaction(conn):
            db.update(conn, "posting", posting_id, {"apply_url": found[0], "apply_url_source": found[1]})
    return link_view(conn, posting_id)


def submit_window(conn) -> str | None:
    """Activity's line while a submit runs (§6): the user's window is open on the user's Mac, or on the server, with no screen, the form
    is filling, then open in the live view (§2.7); else None."""
    from jobagent.agents import apply as apply_agent
    running = conn.execute("""SELECT json_extract(payload, '$.application_id') AS application_id FROM job
                              WHERE kind = 'fill_application' AND state = 'running'
                              AND json_type(payload, '$.submit') = 'true' LIMIT 1""").fetchone()
    return apply_agent.running_line(running["application_id"], apply_agent.SCREEN_CHECK()) if running else None


def screenshot_file(row: dict) -> Path:
    """A filled form's screenshot, only under out/ and only if it is there (§5)."""
    path = db.file_under(row["screenshot_path"], RESUME_ROOT or db.ROOT / "out") if row["screenshot_path"] else None
    if path is None:
        raise HTTPException(404, "This application has no screenshot.")
    return path


def refuse_page_jobs(conn, posting_id: int) -> None:
    """A record of sending's 409 while a tailor or revise of the posting is still to finish, or a revised page waits (§5)."""
    for kind, job in (("tailor", db.pending_tailor(conn, posting_id)), ("revise", db.pending_revise(conn, posting_id))):
        if job and db.revise_is_waiting(db.get(conn, "job", job["id"])):
            raise HTTPException(409, "This posting's revise job has a revised page waiting: use it or keep the current page first.")
        if job:
            raise HTTPException(409, f"This posting's {kind} job is {job_state_said(conn, job)}; let it finish or dismiss it first.")


def record_sent(conn, application_id: int, day: str, *, via: str | None = None, any_state: bool = False) -> None:
    """An application you sent by hand: in one transaction, its submitted_at at the day's noon, submit_mode manual,
    sent_via when said, and the posting applied, its archive cleared, with nothing enqueued. 409 for one already sent, a
    posting not tailored or archived unless `any_state` (record_applied), a tailor or revise job still to finish, or a
    revised page waiting; a pending review skips when it runs (§1, §5)."""
    with db.transaction(conn):
        row = db.get(conn, "application", application_id)
        posting = db.get(conn, "posting", row["posting_id"])
        if not any_state:
            refuse_archived(posting)
        if row["submitted_at"] is not None:
            raise HTTPException(409, "This application was already sent.")
        if posting["state"] != "tailored" and not any_state:
            raise HTTPException(409, f"This posting is {state_said(posting)}; only a tailored page can be recorded as sent.")
        refuse_page_jobs(conn, posting["id"])
        db.update(conn, "application", application_id, {"submitted_at": local_noon(day), "submit_mode": "manual",
                                                        "sent_via": via, "sent_record": db.sent_record(row, posting)})
        db.update(conn, "posting", posting["id"], {"state": "applied", "archived_at": None})


def refuse_copy(conn, posting_id: int) -> dict:
    """The posting, or a copy's 409, naming its original, where what happened to the job is recorded (issue 2516, §5)."""
    posting = db.posting(conn, posting_id)
    if posting["copy_of"] is not None:
        lead = db.posting(conn, posting["copy_of"])
        raise HTTPException(409, f"This posting is a copy of #{lead['id']}, {lead['title'] or 'no title'} at "
                                 f"{lead['company'] or 'no company'}. Record it there.")
    return posting


FORM_JOBS = ("tailor_answer", "tailor_cover_letter", "fill_application")   # a form's jobs: its texts and its fill


def sent_said(day: dt.date, via: str | None) -> str:
    """A send in a reply's words: "sent on Dec 30, 2026, by referral"."""
    return f"sent on {long_day(day)}" + {None: "", "direct": ", direct", "referral": ", by referral"}[via]


def record_applied(conn, posting_id: int, day: str | None, via: str | None) -> dict:
    """POST /api/postings/:id/applied (issue 2516, §5), in one transaction: a send recorded on a posting in any state,
    archived too. Its landed page is the one sent, through record_sent; a posting with none gets an application with no
    resume (db.outside_said), which "It wasn't sent" puts back as any other. An applied one is corrected: the day by
    correct_sent's rules, `via` when given; the same again changes nothing. 409 for a copy, naming its original, and
    while a tailor, a revise or one of the form's jobs is still to finish. Nothing is enqueued. With no day, the
    connector's alone (issue 2517), a send on record keeps its own and a new one is today, Pacific.
    {application_id, changed, said}."""
    with db.transaction(conn):
        posting = refuse_copy(conn, posting_id)
        forms = [j for j in db.page_jobs(conn).get(posting_id, []) if j["kind"] in FORM_JOBS]
        if forms:
            raise HTTPException(409, f"This posting's {plain.job_title(forms[0]['kind']).lower()} job is "
                                     f"{job_state_said(conn, forms[0])}; let it finish or dismiss it first.")
        refuse_page_jobs(conn, posting_id)
        sent = conn.execute("""SELECT id, submitted_at, sent_via FROM application WHERE posting_id = ? AND submitted_at IS NOT NULL
                               ORDER BY submitted_at DESC, id DESC LIMIT 1""", (posting_id,)).fetchone()
        unsent = db.unsent_application(conn, posting_id)
        if sent is not None and not (posting["state"] != "applied" and unsent and unsent["resume_path"]):
            was = db.pacific_day(sent["submitted_at"])
            new = via or sent["sent_via"]
            day = day or was.isoformat()
            if was.isoformat() == day and new == sent["sent_via"]:
                return {"application_id": sent["id"], "changed": False, "said": f"No change: it's already {sent_said(was, new)}."}
            if was.isoformat() != day:
                correct_sent(conn, sent["id"], day)
            db.update(conn, "application", sent["id"], {"sent_via": new})
            return {"application_id": sent["id"], "changed": True,
                    "said": f"Corrected: now {sent_said(dt.date.fromisoformat(day), new)}. It was {sent_said(was, sent['sent_via'])}."}
        day = day or pacific_today().isoformat()
        application_id = unsent["id"] if unsent else db.insert(conn, "application", {"posting_id": posting_id})
        record_sent(conn, application_id, day, via=via, any_state=True)
        return {"application_id": application_id, "changed": True,
                "said": f"Recorded: {sent_said(dt.date.fromisoformat(day), via)}."}


def unsend(conn, application_id: int) -> dict:
    """POST /api/applications/:id/unsent (issue 453, decision 13; §5): "It wasn't sent after all". In one transaction
    every field the record of sending set goes back to what it was, from application.sent_record: submitted_at null,
    submit_mode, the call's four fields, "Did it go through?" asked again when that answer made the record, and the
    posting's state and state_changed_at, with its archive and its skip's mark where the send cleared them (issue 2516),
    unless another of its applications is sent or it left `applied`. 404 for no
    application; 409 with db.unsend_refusal's sentence for an unsent one, one with an outcome, or one with no record."""
    with db.transaction(conn):
        row = conn.execute("SELECT * FROM application WHERE id = ?", (application_id,)).fetchone()
        if row is None:
            raise HTTPException(404, NO_APPLICATION)
        row = db.decode("application", row)
        changed = conn.execute("SELECT 1 FROM application_outcome WHERE application_id = ? AND undone_at IS NULL LIMIT 1",
                               (application_id,)).fetchone() is not None
        if refusal := db.unsend_refusal(row, changed):
            raise HTTPException(409, refusal)
        record = row["sent_record"]
        fields = {"submitted_at": None, "sent_record": {}, **{k: record.get(k) for k in db.SENT_RECORD_FIELDS}}
        if "unconfirmed" in record:                  # the answer "It was sent" made it: the question comes back
            fields["answers"] = {**(row["answers"] or {}), "unconfirmed": record["unconfirmed"],
                                 **({"browser": record["browser"]} if "browser" in record else {})}   # its session's end
        db.update(conn, "application", application_id, fields)
        if (parked := record.get("parked_job")) is not None:   # the parked submit it dismissed waits again (#568)
            conn.execute("UPDATE job SET state = 'needs_input', finished_at = ? WHERE id = ? AND state = 'dismissed'",
                         (parked["finished_at"], parked["id"]))
        posting = db.get(conn, "posting", row["posting_id"])
        if posting["state"] == "applied" and not db.sent_application(conn, posting["id"]):
            db.update(conn, "posting", posting["id"], {"state": record["state"]})
            db.update(conn, "posting", posting["id"], {"state_changed_at": record["state_changed_at"],
                                                       **{k: record[k] for k in db.SENT_CLEARS if k in record}})
        return {"application_id": application_id, "posting_id": posting["id"],
                "state": db.get(conn, "posting", posting["id"])["state"]}


def long_day(day: dt.date) -> str:
    """A day as the user reads it in a refusal: "Nov 3, 2026"."""
    return f"{day:%b} {day.day}, {day.year}"


NO_APPLICATION = "This application doesn't exist."
NO_COMPANY = "This company doesn't exist."                # issue 710, the research routes (§5)
NO_NOTE = "This note doesn't exist or was deleted."


def application_for_notes(conn, application_id: int) -> dict:
    """The application a note goes on: any but an unsent one whose posting is archived (§5)."""
    row = conn.execute("SELECT * FROM application WHERE id = ?", (application_id,)).fetchone()
    if row is None:
        raise HTTPException(404, NO_APPLICATION)
    if row["submitted_at"] is None and row["posting_id"] is not None:
        refuse_archived(db.get(conn, "posting", row["posting_id"]))
    return dict(row)


def live_note(conn, note_id: int) -> dict:
    """A note not deleted, else 404; its application must still take notes (§5)."""
    row = conn.execute("SELECT * FROM application_note WHERE id = ? AND deleted_at IS NULL", (note_id,)).fetchone()
    if row is None:
        raise HTTPException(404, NO_NOTE)
    application_for_notes(conn, row["application_id"])
    return dict(row)


NO_POSTING = "This posting doesn't exist."


def posting_for_notes(conn, posting_id: int) -> dict:
    """The posting a note goes on (issue 699, §5): any but an archived one or a copy, as an application's notes refuse
    an unsent one whose posting is archived, in the same sentences."""
    row = conn.execute("SELECT archived_at, copy_of FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if row is None:
        raise HTTPException(404, NO_POSTING)
    refuse_archived(dict(row))
    return dict(row)


def live_posting_note(conn, posting_id: int, note_id: int) -> dict:
    """A note on this posting, not deleted, else 404 (issue 699, §5). An archived posting's notes stay the user's to edit and
    delete: archiving stops only new notes (issue 815); a copy's are refused, as before."""
    row = conn.execute("SELECT copy_of FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if row is None:
        raise HTTPException(404, NO_POSTING)
    refuse_archived(dict(row))   # no archived_at read, so only the copy's 409 can fire (issue 815)
    row = conn.execute("SELECT * FROM posting_note WHERE id = ? AND posting_id = ? AND deleted_at IS NULL",
                       (note_id, posting_id)).fetchone()
    if row is None:
        raise HTTPException(404, NO_NOTE)
    return dict(row)


def posting_notes_reply(conn, posting_id: int) -> dict:
    """What a posting's note routes answer (issue 699, §5): the posting's live notes, newest first, and their count."""
    notes = db.posting_notes(conn, [posting_id]).get(posting_id, [])
    return {"posting_id": posting_id, "notes": notes, "note_count": len(notes)}


def sent_application(conn, application_id: int, refusal: str) -> dict:
    """A sent application, 404 for none and 409 with `refusal` for one not sent (§5)."""
    row = conn.execute("SELECT * FROM application WHERE id = ?", (application_id,)).fetchone()
    if row is None:
        raise HTTPException(404, NO_APPLICATION)
    if row["submitted_at"] is None:
        raise HTTPException(409, refusal)
    return dict(row)


def standing_changes(conn, application_id: int) -> list[dict]:
    """An application's status changes not undone, newest first, as its history shows them (§5, issue 2516)."""
    return [dict(r) for r in conn.execute("""SELECT id, outcome, changed_at, note FROM application_outcome
                                             WHERE application_id = ? AND undone_at IS NULL
                                             ORDER BY changed_at DESC, id DESC""", (application_id,))]


def change_said(outcome: str, day: dt.date, note: str | None) -> str:
    """A status change in a reply's words: `turned down on Dec 30, 2026, with the note "By email."`."""
    return f"{outcome.replace('_', ' ')} on {long_day(day)}" + (f', with the note "{note}"' if note else "")


def change_outcome(conn, application_id: int, body: OutcomeIn) -> dict:
    """A status change (§5, issue 2516): on a sent application, its day today when absent, not before the day it was sent
    nor before the change before it, each a Pacific day. One transaction sets outcome and adds the history row. The
    outcome it already has corrects the latest change in place where the day or the note given differs, what isn't given
    kept, and changes nothing where neither does; with no date on record (db.outcome_undated) it records the day.
    A change over an outcome with no date on record keeps that one in a row of its own first, for undo (NO_DAY).
    {changed, said}."""
    with db.transaction(conn):
        row = sent_application(conn, application_id, "This application hasn't been sent yet, so its status can't change.")
        changes = standing_changes(conn, application_id)
        again = body.outcome == row["outcome"] and not db.outcome_undated(row["outcome"], changes)
        if again and not changes:                    # still pending, as it was sent: no change to correct
            return {"changed": False, "said": f"No change: it's already {body.outcome}."}
        was = changes.pop(0) if again else None
        before = db.pacific_day(was["changed_at"]) if was else None
        when = dt.date.fromisoformat(body.date) if body.date else before or pacific_today()
        note = (body.note or None) if body.note is not None else was and was["note"]
        if was and when == before and note == was["note"]:
            return {"changed": False, "said": f"No change: it's already {change_said(body.outcome, before, was['note'])}."}
        sent = db.pacific_day(row["submitted_at"])
        if when < sent:
            raise HTTPException(409, f"The date can't be before the day it was sent ({long_day(sent)}).")
        last = db.pacific_day(changes[0]["changed_at"]) if changes else None
        if last is not None and when < last:
            raise HTTPException(409, f"The change before it is dated {long_day(last)}; this one can't be earlier." if was else
                                f"The last change is dated {long_day(last)}; a new one can't be earlier.")
        now = change_said(body.outcome, when, note)
        if was:
            db.update(conn, "application_outcome", was["id"], {"note": note, **({} if when == before else
                                                               {"changed_at": local_noon(when.isoformat())})})
            return {"changed": True, "said": f"Corrected: now {now}. It was {change_said(body.outcome, before, was['note'])}."}
        if db.outcome_undated(row["outcome"], changes):
            kept = db.insert(conn, "application_outcome", {"application_id": application_id, "outcome": row["outcome"],
                                                           "changed_at": NO_DAY})
            db.update(conn, "application_outcome", kept, {"undone_at": db.STAMP})
        db.update(conn, "application", application_id, {"outcome": body.outcome})
        db.insert(conn, "application_outcome", {"application_id": application_id, "outcome": body.outcome, "note": note,
                                                "changed_at": local_noon(when.isoformat()), "logged_by": body.logged_by})
        return {"changed": True, "said": f"Recorded: {now}."}


NOTHING_TO_UNDO = "This application has no recorded outcome to undo."
# The changed_at of the row that keeps an outcome with no date on record when a change replaces it: undone from the start,
# so no read shows or counts it, and placed just before the change's own row, where undo finds it (issue 2554, §5)
NO_DAY = ""


def undo_outcome(conn, application_id: int) -> dict:
    """POST /api/applications/:id/outcome/undo (issue 2516, §5), in one transaction: the latest change not undone gets its
    undone_at, its row kept, and the outcome goes back to the one it replaced: the one kept with no date on record
    (NO_DAY), else the change before it, pending with none. 409 for an application not sent, for one with no change on
    record, and where the outcome it has is one with no date on record over an earlier change (issue 2567): that change is
    not the one that set it, and undoing it would lose the outcome. {changed, said}."""
    with db.transaction(conn):
        row = sent_application(conn, application_id, "This application hasn't been sent yet, so it has no outcome to undo.")
        changes = standing_changes(conn, application_id)
        if not changes:
            raise HTTPException(409, NOTHING_TO_UNDO)
        if db.outcome_undated(row["outcome"], changes):
            raise HTTPException(409, f"Its status, {row['outcome'].replace('_', ' ')}, has no date on record, so there's no "
                                     "change to undo.")
        was, back = changes[0], changes[1]["outcome"] if len(changes) > 1 else "pending"
        kept = conn.execute("""SELECT outcome, changed_at FROM application_outcome WHERE application_id = ? AND id < ?
                               ORDER BY id DESC LIMIT 1""", (application_id, was["id"])).fetchone()
        if kept is not None and kept["changed_at"] == NO_DAY:
            back = kept["outcome"]
        db.update(conn, "application_outcome", was["id"], {"undone_at": db.STAMP})
        db.update(conn, "application", application_id, {"outcome": back})
        return {"changed": True, "said": f"Undone: {change_said(was['outcome'], db.pacific_day(was['changed_at']), was['note'])}."
                                         f" It's {back.replace('_', ' ')} again."}


def correct_sent(conn, application_id: int, day: str) -> None:
    """A hand-sent date corrected (§5): only submitted_at changes, and not past the first status change."""
    with db.transaction(conn):
        row = sent_application(conn, application_id, "This application hasn't been sent yet, so it has no sent date to change.")
        if row["submit_mode"] != "manual":
            raise HTTPException(409, "Only a date you recorded by hand can be changed.")
        first = conn.execute("SELECT min(changed_at) FROM application_outcome WHERE application_id = ? AND undone_at IS NULL",
                             (application_id,)).fetchone()[0]
        if first is not None and dt.date.fromisoformat(day) > db.pacific_day(first):
            raise HTTPException(409, f"The status changed on {long_day(db.pacific_day(first))}, before that date.")
        db.update(conn, "application", application_id, {"submitted_at": local_noon(day)})


# The Claude connector's writes (issue 2517, §5): each through the console's own rule, kept in connector_write with what
# it found and what it left, so undo_last puts back exactly what the last one changed and nothing else.
NO_JOB = "There is no job {}."
NEVER_APPLIED = "This job was never applied to, so no company can have turned it down. Record the application first."
NOTHING_WRITTEN = "Nothing recorded through the connector is left to undo."
PUT_BACK = ("state_changed_at", "archived_at", "skipped_from")   # a posting's own columns beside its state, set after it


def job_record(conn, posting_id: int) -> dict:
    """What a connector's write can change of a job, as it stands: the posting's state with its marks, and each send of
    it, oldest first, with its latest standing outcome change. connector_write keeps it from before and after a write."""
    found = conn.execute("SELECT state, state_changed_at, archived_at, skipped_from FROM posting WHERE id = ?",
                         (posting_id,)).fetchone()
    if found is None:
        raise HTTPException(404, NO_JOB.format(posting_id))
    sends = [dict(r) for r in conn.execute("""SELECT id, submitted_at, sent_via, outcome, morning_call FROM application
                                              WHERE posting_id = ? AND submitted_at IS NOT NULL ORDER BY submitted_at, id""",
                                           (posting_id,))]
    for send in sends:
        send["change"] = next(iter(standing_changes(conn, send["id"])), None)
    return {**dict(found), "sends": sends}


def send_in(record: dict, application_id: int) -> dict | None:
    return next((s for s in record["sends"] if s["id"] == application_id), None)


def job_status(record: dict) -> dict:
    """{state, outcome}: what the connector names a job's status from, the outcome its last send's, null with none."""
    return {"state": record["state"], "outcome": record["sends"][-1]["outcome"] if record["sends"] else None}


def outcome_said(send: dict) -> str:
    """A send's outcome in words, with its day and note when the change on record is the outcome it has."""
    change = send["change"]
    if change is None or change["outcome"] != send["outcome"]:
        return send["outcome"].replace("_", " ")
    return change_said(change["outcome"], db.pacific_day(change["changed_at"]), change["note"])


def connector_reply(conn, posting_id: int, before: dict, after: dict, day: dt.date, day_was: dt.date | None, **done) -> dict:
    """What each connector route answers: the job, its status before and after, the day, an undo's being the one it took
    back, the day it was where a correction changed it, else null, whether anything changed and what, in words."""
    job = conn.execute("SELECT p.title, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
                       " WHERE p.id = ?", (posting_id,)).fetchone()
    return {"job_id": posting_id, "company": job["company"], "title": job["title"],
            "before": job_status(before), "after": job_status(after), "day": day.isoformat(),
            "day_was": day_was.isoformat() if day_was not in (None, day) else None, **done}


def keep_write(conn, tool: str, posting_id: int, application_id: int, body: Body, before: dict) -> dict:
    """The write's connector_write row, in its transaction; the job's record after it."""
    after = job_record(conn, posting_id)
    db.insert(conn, "connector_write", {"tool": tool, "posting_id": posting_id, "application_id": application_id,
                                        "arguments": body.model_dump(exclude_none=True), "before": before, "after": after})
    return after


def connector_rejection(conn, body: RejectionIn) -> dict:
    """POST /api/connector/rejection (issue 2517, §5): a company's no on the job's last send, by change_outcome's rules,
    recorded as the connector's. 409 for a job never applied to, a copy's naming its original."""
    with db.transaction(conn):
        before = job_record(conn, body.job_id)
        if not before["sends"]:
            refuse_copy(conn, body.job_id)
            raise HTTPException(409, NEVER_APPLIED)
        sent = before["sends"][-1]
        done = change_outcome(conn, sent["id"], OutcomeIn(outcome="turned_down", date=body.date, note=body.note,
                                                          logged_by="connector"))
        after = keep_write(conn, "log_rejection", body.job_id, sent["id"], body, before) if done["changed"] else before
        change, was = send_in(after, sent["id"])["change"], sent["change"]
        corrected = was is not None and was["id"] == change["id"]
        return connector_reply(conn, body.job_id, before, after, db.pacific_day(change["changed_at"]),
                               db.pacific_day(was["changed_at"]) if corrected else None, **done)


def connector_applied(conn, body: ConnectorAppliedIn) -> dict:
    """POST /api/connector/applied (issue 2517, §5): a send on a job in any state, by record_applied's rules."""
    with db.transaction(conn):
        before = job_record(conn, body.job_id)
        done = record_applied(conn, body.job_id, body.date, body.via)
        application_id = done.pop("application_id")
        after = keep_write(conn, "log_applied", body.job_id, application_id, body, before) if done["changed"] else before
        was = send_in(before, application_id)
        return connector_reply(conn, body.job_id, before, after, db.pacific_day(send_in(after, application_id)["submitted_at"]),
                               db.pacific_day(was["submitted_at"]) if was else None, **done)


def changed_since(then: dict, now: dict) -> list[str]:
    """What is no longer as a connector's write left it, in words; empty when nothing is."""
    said = []
    for send in then["sends"]:
        held = send_in(now, send["id"])
        if held is None:
            said.append("it's no longer recorded as sent")
            continue
        if (held["submitted_at"], held["sent_via"]) != (send["submitted_at"], send["sent_via"]):
            said.append(f"it's now {sent_said(db.pacific_day(held['submitted_at']), held['sent_via'])}")
        if (held["outcome"], held["change"]) != (send["outcome"], send["change"]):
            said.append(f"its outcome is now {outcome_said(held)}")
        if held["morning_call"] != send["morning_call"]:
            said.append("the call on its page changed")
    said += [f"it was {sent_said(db.pacific_day(s['submitted_at']), s['sent_via'])}, again"
             for s in now["sends"] if send_in(then, s["id"]) is None]
    if now["state"] != then["state"]:
        said.append(f"it's now {state_said(now)}")
    elif now["archived_at"] != then["archived_at"]:
        said.append("it was archived" if now["archived_at"] else "it was brought back from the archive")
    elif not said and now != then:                   # the same again by another hand: taken back and recorded anew
        said.append("it was changed and put back in Jobigent")
    return said


def connector_undo(conn) -> dict:
    """POST /api/connector/undo (issue 2517, §5), in one transaction: the connector's last write not yet undone, put back
    to exactly what it found: a send as "It wasn't sent" puts one back, an outcome's row kept with its undone_at, a
    correction to the day, the note and the way it was sent before it. 409, nothing changed, with none left to undo and for
    a job that is no longer as the write left it, saying what changed."""
    with db.transaction(conn):
        last = conn.execute("SELECT id FROM connector_write WHERE undone_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        if last is None:
            raise HTTPException(409, NOTHING_WRITTEN)
        write = db.get(conn, "connector_write", last["id"])
        posting_id, application_id, before, left = (write[k] for k in ("posting_id", "application_id", "before", "after"))
        now = job_record(conn, posting_id)
        if said := changed_since(left, now):
            job = db.posting(conn, posting_id)
            raise HTTPException(409, f"{job['title'] or 'A job with no title'} at {job['company'] or 'no company'} changed since the "
                                     f"connector recorded it: {'; '.join(said)}. Nothing was undone.")
        was, held = send_in(before, application_id), send_in(left, application_id)
        if write["tool"] == "log_applied":
            day = db.pacific_day(held["submitted_at"])
            said = f"Undone: {sent_said(day, held['sent_via'])}."
            if was is None:
                unsend(conn, application_id)
            else:
                db.update(conn, "application", application_id, {k: was[k] for k in ("submitted_at", "sent_via")})
                said += f" It's {sent_said(db.pacific_day(was['submitted_at']), was['sent_via'])} again."
            if db.get(conn, "posting", posting_id)["state"] != before["state"]:   # one tailored again after an older send
                db.update(conn, "posting", posting_id, {"state": before["state"]})
            db.update(conn, "posting", posting_id, {k: before[k] for k in PUT_BACK})
        else:
            change, old = held["change"], was["change"]
            corrected = old is not None and old["id"] == change["id"]
            day = db.pacific_day(change["changed_at"])
            db.update(conn, "application_outcome", change["id"],
                      {k: old[k] for k in ("changed_at", "note")} if corrected else {"undone_at": db.STAMP})
            db.update(conn, "application", application_id, {"outcome": was["outcome"]})
            said = f"Undone: {outcome_said(held)}. It's {outcome_said(was)} again."
        db.update(conn, "connector_write", write["id"], {"undone_at": db.STAMP})
        return connector_reply(conn, posting_id, left, job_record(conn, posting_id), day, None, changed=True, said=said)


def resume_file(row: dict) -> Path:
    """An application's PDF, only under out/ and only if it is there (§5)."""
    path = db.file_under(row["resume_path"], RESUME_ROOT or db.ROOT / "out")
    if path is None:
        raise HTTPException(404, db.outside_said(row) or "This application has no resume file.")
    return path


def pdf_reply(request: Request, path: Path, **options) -> Response:
    """A PDF route's reply (§5; the plan's B18): Starlette's FileResponse, which sends an ETag (the file's mtime and size,
    hashed) and Last-Modified but answers no conditional request, and 304 with no body when the request's If-None-Match
    names that ETag or is `*`; a weak tag compares as its strong one."""
    reply = FileResponse(path, media_type="application/pdf", content_disposition_type="inline", headers=NO_CACHE,
                         stat_result=path.stat(), **options)
    asked = request.headers.get("if-none-match")
    if asked and (asked.strip() == "*" or reply.headers["etag"] in {t.strip().removeprefix("W/") for t in asked.split(",")}):
        return Response(status_code=304, headers={k: reply.headers[k] for k in ("etag", "last-modified", "cache-control")})
    return reply


def ui_file(ui_dist: Path, path: str) -> Path | None:
    """The file `path` names inside the build, or None for a 404 (§6, issue 330): an extension outside UI_TYPES, a
    part starting with a dot, a path that leaves the build once resolved, a file that isn't there, or a NUL byte, or
    any path resolve() refuses with a ValueError (issue 358)."""
    parts = path.split("/")
    if not path or "\0" in path or any(not part or part.startswith(".") for part in parts):
        return None
    root = ui_dist.resolve()
    try:
        target = (root / path).resolve()
    except ValueError:
        return None
    if not target.is_relative_to(root) or target.suffix not in UI_TYPES or not target.is_file():
        return None
    return target


def ui_build(ui_dist: Path) -> str | None:
    """The served build's id, from build.json beside its index.html, or None with no build (§6, GET /api/meta)."""
    try:
        build = json.loads((ui_dist / "build.json").read_text(encoding="utf-8")).get("build")
    except (OSError, ValueError, AttributeError):
        return None
    return build if isinstance(build, str) else None


def backups_beside(db_path) -> Path:
    """The backups folder of the server a database is in: ~/backups beside its checkout, as ~/jobagent/data/pipeline.db
    gives /home/jobagent/backups (docs/server.md, Backup and restore; issue 942)."""
    return Path(db_path).absolute().parent.parent.parent / "backups"


def backup_alarm(backups: Path | None) -> dict | None:
    """`backup_failed` while the backup's last copy off the server failed, by drive-status, else None (§5, issue 942).
    No folder, no file, or a line that isn't a failure (ok, paused) raises nothing."""
    try:
        line = (backups / BACKUP_STATUS).read_text(encoding="utf-8").strip() if backups is not None else ""
    except (OSError, UnicodeDecodeError):
        return None
    if not (m := BACKUP_STATUS_LINE.fullmatch(line)):
        return None
    try:
        newest = (backups / "drive-newest").read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        newest = None
    reason = m[2].strip()
    return db._alarm("backup_failed", "bad", BACKUP_FAILED.format(reason=reason), BACKUP_FAILED_HOW,
                     {"at": m[1], "reason": reason, "newest": newest if newest and TIMESTAMP.fullmatch(newest) else None})


def checkout_alarms(ui_dist: Path, backups: Path | None, console: Path = CONSOLE_PATH) -> list[dict]:
    """The alarms the API adds after db.alarms, from files rather than rows (§5): the backup's copy off the server
    (issue 942), then `ui_build_missing`, the last (issue 405). `console` picks that one's title, which a
    notification doesn't use."""
    return [a for a in (backup_alarm(backups), ui_build_alarm(ui_dist, console)) if a is not None]


def ui_build_alarm(ui_dist: Path, console: Path) -> dict | None:
    """`ui_build_missing` while the served build has no index.html or no build.json, else None (§5, §6; issue 405).
    Its title says what /next/ shows instead, as proof_page does: `console`, or how to build it (issue 2602)."""
    missing = [name for name in ("index.html", "build.json") if not (ui_dist / name).is_file()]
    if not missing:
        return None
    return db._alarm("ui_build_missing", "warn", UI_BUILD_MISSING if console.is_file() else UI_BUILD_MISSING_ALONE,
                     UI_BUILD_HOW, {"missing": missing})


def route_of(app: FastAPI, scope: dict) -> str:
    """"METHOD /path" as the route serving `scope` declares it, or the path asked for when no route matches."""
    return matched(app, scope)[0]


def matched(app: FastAPI, scope: dict) -> tuple[str, dict]:
    """(route_of's "METHOD /path", the path's parameters) for `scope`; no parameters when no route matches."""
    for route in app.router.routes:
        match, child = route.matches(scope)
        if match is Match.FULL:
            return f"{scope.get('method')} {getattr(route, 'path', scope.get('path'))}", child.get("path_params", {})
    return f"{scope.get('method')} {scope.get('path')}", {}


CHANGING = ("POST", "PUT", "PATCH", "DELETE")        # the requests the change log records (§5, §8; issue 538)
NAMED = "names"                                      # request.state's key for the ids a route read from its body


def name_ids(request: Request, **ids) -> None:
    """Record for the change log the posting or job ids a route read from its body or wrote (§5, issue 538)."""
    names = getattr(request.state, NAMED, {})
    names.update({k: v for k, v in ids.items() if v is not None})
    setattr(request.state, NAMED, names)


def change_line(request: Request, params: dict, status: int, when: str | None = None) -> str:
    """One change log line (§5, §8; issue 538): UTC time, method and path, the ids the path names and those the route
    recorded with name_ids, the status and the client's address, with X-Forwarded-For when a proxy sent one (Tailscale
    serve does). Never a body, a query string or another header."""
    when = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = {k: v for k, v in params.items() if k.endswith("_id")}
    ids.update(getattr(request.state, NAMED, {}))
    client = request.client.host if request.client else "-"
    forwarded = request.headers.get("x-forwarded-for")
    return " ".join([when, "change", request.method, request.url.path,
                     *(f"{k}={v}" for k, v in ids.items()), f"status={status}", f"client={client}",
                     *([f"forwarded={forwarded.replace(' ', '')}"] if forwarded else [])])


def log_change(line: str) -> None:
    """The change log's one writer: stderr, which the API's unit sends to its log or the journal (§8, issue 538)."""
    print(line, file=sys.stderr, flush=True)


SLOW_MS = 1000                                       # a request slower than this logs its line (§5, issue 1250)


PROC_IO = "/proc/self/io"                            # this process's own counts of bytes read; Linux only


def io_read(path: str | None = None) -> tuple[int, int] | None:
    """(bytes this process read from the disk, bytes it asked its files for) so far, from /proc/self/io (§5, The slow
    log; issue 1819). None where there is no such file, as on the Mac, or it can't be read."""
    try:
        with open(path or PROC_IO, encoding="ascii") as f:
            counts = dict(line.split(": ", 1) for line in f.read().splitlines())
        return int(counts["read_bytes"]), int(counts["rchar"])
    except (OSError, ValueError, KeyError):
        return None


def slow_why(before: tuple[int, int] | None, after: tuple[int, int] | None, resident: int | None) -> str:
    """A slow line's last fields (§5, The slow log; issue 1819): the MB read from the disk and asked of the files between
    two io_reads, and the keeper's last percent of the database in memory; each left out when it isn't known."""
    fields = []
    if before and after:
        disk, asked = ((b - a) // keeper.MB for a, b in zip(before, after))
        fields += [f"disk_mb={disk}", f"asked_mb={asked}"]
    if resident is not None:
        fields.append(f"resident={resident}")
    return "".join(f" {field}" for field in fields)


def slow_line(route: str, status: int, ms: int, when: str | None = None, why: str = "") -> str:
    """One slow request's line (§5, The slow log; issue 1250): UTC time, `slow`, the method and the route's template, so
    every posting's drawer counts as one route, the status, the milliseconds and `why`, slow_why's fields. Never an id, a
    query or a body."""
    when = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{when} slow {route} status={status} ms={ms}{why}"


def waited_line(w: WaitedIn, when: str | None = None) -> str:
    """One wait's line (§5, The waits log; issue 1923): UTC time, `waited`, the page, how it began, its milliseconds,
    their three shares and the bytes that came over."""
    when = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (f"{when} waited {w.page} {w.kind} ms={w.ms} server={w.server_ms} download={w.download_ms} rest={w.rest_ms} "
            f"bytes={w.bytes}")


BROKE = "Something broke while loading this. Try again; it is noted."   # a read's 500, as ui/src/api/client.ts says it
# A change's 500 (issue 2378): it may have gone through before the error, so it never says to try again.
BROKE_WRITE = "Something broke, so this may not have been done. Look before you press it again; it is noted."
PACKAGE = Path(__file__).resolve().parent            # src/jobagent, whose frames an error's line names


def error_frame(e: BaseException) -> str:
    """Where an error came from in this package (§5, The error log; issue 1913): its last frame under src/jobagent as
    `<module>.<function>:<line>`, `agents.triage.run:210`, or "-" with none. Never a value a frame holds."""
    at = "-"
    for frame, line in traceback.walk_tb(e.__traceback__):
        path = Path(frame.f_code.co_filename)
        if path.is_relative_to(PACKAGE):
            at = f"{'.'.join(path.relative_to(PACKAGE).with_suffix('').parts)}.{frame.f_code.co_name}:{line}"
    return at


def error_line(route: str, e: BaseException, error_id: str, when: str | None = None) -> str:
    """One unhandled error's line (§5, The error log; issue 1913): UTC time, `error`, the method and the route's
    template, the error's type, its last frame in this package and the id its reply carries. Never the error's own
    words, an id, a query or a body: any of them can hold what the user typed."""
    when = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    kind = type(e)
    name = kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"
    return f"{when} error {route} type={name} at={error_frame(e)} id={error_id}"


# FastAPI's own OpenTelemetry, off: the pipeline exports nothing, and opentelemetry-api 1.46.0 moved its logs module,
# so FastAPI 0.162 to 0.165 read its default provider as configured and fail every request in get_logger (issue 914).
# A FastAPI from before the telemetry option takes nothing.
NO_TELEMETRY = ({"telemetry": {"tracing": False, "metrics": False, "logs": False}}
                if "telemetry" in inspect.signature(FastAPI.__init__).parameters else {})


SHELF_LOCK = threading.Lock()


def server_stopping() -> bool:
    """Has uvicorn been told to stop? Its SIGTERM handler only sets should_exit on its Server, which nothing reads until
    the startup ends, so a start that waits asks here (§1, issue 1614). False under any other server or handler."""
    server = getattr(signal.getsignal(signal.SIGTERM), "__self__", None)
    return getattr(server, "should_exit", False) is True


def migrate_at_start(path, stop) -> bool:
    """The API's migrate, its connection opened, used and closed in the calling thread (§1, issue 1614). True while the
    search index's first fill is owed (issue 1916)."""
    with closing(db.connect(path)) as conn:
        db.migrate(conn, stop=stop)
        return search_index.filling(conn)


def create_app(db_path=None, console: Path = CONSOLE_PATH, ui_dist: Path = UI_DIST,
               backups: Path | None = None) -> FastAPI:
    """The API. `backups`, the folder the backup writes drive-status in, is by default the one beside the database's
    checkout (backups_beside, issue 942), read on each request since a test moves the database."""
    db_path = db.DEFAULT_PATH if db_path is None else db_path   # read when called: a test's fence covers it (issue 358)
    @asynccontextmanager
    async def lifespan(app):
        owed, ended = False, threading.Event()         # `ended` is set when this start is over, so a canceled one leaves no thread waiting
        try:                                           # the API runs migrate on start, off the event loop (§1, issue 1614)
            owed = await asyncio.to_thread(migrate_at_start, app.state.db_path, lambda: ended.is_set() or server_stopping())
        except db.Stopped as e:
            print(e, flush=True)                       # nothing is served yet: end by the signal, as uvicorn's own stop does
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            signal.raise_signal(signal.SIGTERM)
        finally:
            ended.set()
        if keeper.wanted():
            app.state.keeper.start()                   # the database file, held in memory from here on (§8, issue 1815)
        stopping = threading.Event()                   # the search index's first fill, while it is owed (§1, issue 1916)
        fill = threading.Thread(target=search_index.fill_in_background, args=(app.state.db_path, stopping.is_set, stopping.wait),
                                name="search-fill", daemon=True)
        if owed:
            fill.start()
        yield
        stopping.set()
        if owed:
            await asyncio.to_thread(fill.join)         # its step ends first: a tenth of a second
        if app.state.shelf is not None:
            await asyncio.to_thread(app.state.shelf.close)   # the page it is reading ends first
        app.state.keeper.stop()
        app.state.watch.close()

    app = FastAPI(title="jobagent", lifespan=lifespan, **NO_TELEMETRY)
    app.state.db_path = db_path
    app.state.watch = db.Watch()                      # the database's version, for the reads kept (§5; issue 1389)
    app.state.keeper = keeper.Keeper(lambda: app.state.db_path, log_change, app)   # its `resident`: the last share in memory

    app.state.shelf, app.state.shelved = None, None   # what the search finds in memory (§5; issue 1911), and of which database

    def connect():
        return closing(db.connect(app.state.db_path))

    def shelf_now() -> search_index.Shelf:
        """The API's one shelf; a database moved to another place, as a test moves it, begins a new one."""
        with SHELF_LOCK:
            if app.state.shelf is None or app.state.shelved != app.state.db_path:
                app.state.shelf, app.state.shelved = search_index.Shelf(), app.state.db_path
            return app.state.shelf

    def backup_folder() -> Path:
        return backups if backups is not None else backups_beside(app.state.db_path)

    # Every reply from 1 kB is sent compressed to a browser that takes it (§5, Compressed replies): a page's read of about
    # 1 MB crosses the user's connection in a twentieth of the bytes. Inside the guard, which
    # hands a reply on in pieces with its size unknown.
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5, exclude_content_types=AS_IS)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        status = 500                                 # an exception that escapes is the server's error
        began, read = time.monotonic(), io_read()
        try:
            if refused := refusal(request.method, request.headers):
                status = refused[0]
                return JSONResponse({"detail": refused[1]}, status_code=refused[0])
            route, _ = matched(app, request.scope)   # marked, so a model call in it refuses unless listed (§6, #405)
            seen = app.state.watch.version(app.state.db_path) if request.method == "GET" else None   # reads only (#1389)
            with llm.settings_at(app.state.db_path), llm.in_request(route, route in MODEL_ROUTES), db.versioned(*(seen or (None, None))):
                response = await call_next(request)   # the console's settings are this checkout's own (§7, issue 178)
            status = response.status_code
            return response
        finally:
            # one line per change, reads unlogged (§5, §8; issue 538); a wait logged changes nothing and has its own (#1923)
            if request.method in CHANGING and not (request.url.path == WAITED and status == 200):
                log_change(change_line(request, matched(app, request.scope)[1], status))
            ms = int((time.monotonic() - began) * 1000)
            # one line per slow request, read or change (§5; issue 1250), but the keeper's warm pass's (issue 1818)
            if ms > SLOW_MS and keeper.WARM_HEADER not in request.headers:
                why = slow_why(read, io_read(), app.state.keeper.resident)   # what it read, as it ends (issue 1819)
                log_change(slow_line(matched(app, request.scope)[0], status, ms, why=why))

    @app.exception_handler(db.MissingRow)              # only a missing row: a KeyError stays a 500 (§5)
    async def not_found(request: Request, e: db.MissingRow):
        return JSONResponse({"detail": GONE_ROW}, status_code=404)   # never MissingRow's own text, which names the row

    @app.exception_handler(Exception)                  # one line and one reply for each unhandled error (§5; issue 1913)
    async def broke(request: Request, e: Exception):
        """The server still raises it once this has answered, so its traceback reaches the journal as before."""
        error_id = secrets.token_hex(4)
        log_change(error_line(matched(app, request.scope)[0], e, error_id))
        said = BROKE_WRITE if request.method in CHANGING else BROKE
        return JSONResponse({"detail": said, "error_id": error_id}, status_code=500)

    @app.get("/")
    def console_page():
        if not console.is_file():                    # the public repository has none: Proof is its interface (issue 2573)
            return RedirectResponse("/next/", status_code=307)
        return FileResponse(console, media_type="text/html")

    @app.get("/next")
    def proof_redirect():
        return RedirectResponse("/next/", status_code=307)

    @app.get("/next/")
    def proof_page():
        """Proof's index.html, or with no build the classic console, so the address always works (§6);
        with neither, how to build it (issue 2573)."""
        index = ui_dist / "index.html"
        if index.is_file():
            return FileResponse(index, media_type="text/html", headers=NO_CACHE)
        if not console.is_file():
            return HTMLResponse(UI_NOT_BUILT, headers=NO_CACHE)
        return FileResponse(console, media_type="text/html", headers=NO_CACHE)

    @app.get("/next/{path:path}")
    def proof_file(path: str):
        target = ui_file(ui_dist, path)
        if target is None:
            raise HTTPException(404, "Not Found")
        cache = IMMUTABLE if path.startswith("assets/") else NO_CACHE
        return FileResponse(target, media_type=UI_TYPES[target.suffix], headers=cache)

    @app.get("/api/meta", responses=contract.responses("/api/meta"))
    def meta():
        """{build, screen}: the served build's id, null with none, and whether this machine can open a window (§5)."""
        from jobagent.agents import apply as apply_agent   # its imports stay out of every other route
        return {"build": ui_build(ui_dist), "screen": bool(apply_agent.SCREEN_CHECK())}

    @app.get("/api/stats")
    def stats():
        with connect() as conn:
            return db.stats(conn, llm.policy())

    def lane_status(conn, name: str, open_: bool) -> dict:
        """One worker for Activity (§5), a lane's or a triage slot's (`name`: main, fetch, triage-<n>): what it runs,
        its heartbeat and its pause, the jobs it could claim, and where its log is (§2.1, Lanes; §8). A triage slot's
        running jobs are those it claimed; the claimable ones are the lane's, which every slot shares, and the pages too
        for a slot that takes them (jobs.takes_pages, issue 2084)."""
        lane = jobs.worker_lane(name)
        return {**db.worker_status(conn, alive=worker.alive(app.state.db_path, name),
                                   claimable=jobs.claimable(conn, overnight=open_, lane=lane, by=name),
                                   claimable_since=jobs.claimable_since(conn, overnight=open_, lane=lane, by=name),
                                   paused_until=worker.paused_until(app.state.db_path, name),
                                   lane=jobs.worker_where(name)),
                "lane": lane, **({"slot": name} if lane == jobs.TRIAGE else {}),
                "log": worker.log_where(lane=name)}  # where an exiting worker says why (§5, §8)

    @app.get("/api/activity", responses=contract.responses("/api/activity"))
    def activity():
        with connect() as conn, db.read_once():      # every worker's moves, the night's counts and the fills read once (#1389)
            pol = llm.policy()
            budget = llm.budget(conn, pol)
            open_ = llm.overnight_open(conn, pol)        # off, no budget or outside the window: none overnight (#67, §2.1)
            main, fetch = lane_status(conn, jobs.MAIN, open_), lane_status(conn, jobs.FETCH, open_)
            slots = [lane_status(conn, name, open_) for name in worker.slot_names()]   # the triage lane's (issue 376)
            for lane in (main, fetch, *slots):           # a running job of a listed company's posting, every lane (issue 375)
                db.with_priority(lane["running"], pol, db.job_company)
                jobs.with_pass(conn, lane["running"])    # a running tailor's pass and passes (issue 457)
            night = llm.night(conn, pol)
            db.with_priority(night.get("parked") or [], pol, db.job_company)
            batch = llm.batch_status(conn)
            return {
                "worker": main,                         # the main lane: every model and browser job (§2.1)
                "fetch_worker": fetch,                  # the fetch lane: boards and links (§2.1, Lanes)
                "triage_workers": slots,                # the triage lane's slots (§2.1, Lanes; issue 376)
                "backlog": db.backlog(conn, fit=budget["fit"], resets_at=budget["resets_at"]),
                "budget": budget,
                "recent": db.with_priority(db.recent_jobs(conn), pol, db.job_company),   # a listed company's job (issue 375)
                "parked_jobs": db.parked_jobs(conn),
                "poller": {"paused": llm.poller_paused(pol)},
                "night": night,
                "night_untaken": db.night_untaken(conn),   # night jobs dismissed as the night run didn't take them (#945)
                "night_companies": db.night_companies(conn),   # each company's triages, waiting and full archives (#1028)
                "closed_overnight": db.closed_overnight(conn),   # postings the open check found closed (issue 1278)
                "unsure_waiting": db.unsure_shown(conn),   # unsure titles no triage has read, the oldest's age (issue 1716)
                "batch": {**batch, **db.batch_working(conn, batch["waiting"])},   # jobs waiting for a batch, which count as
                                                        # working, and the batches in flight (§2.1, §5; issue 2456)
                "submit_window": submit_window(conn),   # the user's window is open (§2.7, §6)
            }

    @app.get("/api/queue")
    def queue(q: str | None = None, variant: Literal[db.QUEUE_VARIANTS] | None = None,
              review: Literal[db.QUEUE_REVIEWS] | None = None, tailored: Literal[db.YES_NO] | None = None,
              by_hand: Literal[db.YES_NO] | None = None, hide_skip_blocked: bool = False,
              sort: Literal[db.QUEUE_SORTS] = "place", dir: Literal[db.DIRECTIONS] = "asc",
              page: int | None = Query(None, ge=1), size: int = 50):   # a value outside these is a 422 (§5, issue 521)
        if size not in db.PAGE_SIZES:
            raise HTTPException(422, f"size must be one of {', '.join(map(str, db.PAGE_SIZES))}")
        with connect() as conn:
            # JSON's own types only: no pass of FastAPI's encoder over every row's fields, the same bytes (issue 1389)
            if page is None:                         # the whole queue as a list, as every caller before issue 521 reads it
                return JSONResponse(placed(with_form_pages(conn, with_row_items(conn, db.queue(conn, llm.policy())))))
            found = db.queue_page(conn, llm.policy(), q=q, variant=variant, review=review, tailored=tailored,
                                  by_hand=by_hand, hide_skip_blocked=hide_skip_blocked, sort=sort, direction=dir,
                                  page=page, size=size)
            return JSONResponse({**found, "rows": placed(with_form_pages(conn, with_row_items(conn, found["rows"])))})

    @app.get("/api/tonight", responses=contract.responses("/api/tonight"))
    def tonight(sort: Literal[TONIGHT_SORTS] = "place", q: str | None = None):
        """The evening's page in one read (issue 409, §5); `sort` and `q` arrange the lanes' rows (issue 1081)."""
        with connect() as conn:
            pol = llm.policy()
            open_ = llm.overnight_open(conn, pol)
            with db.read_once():                     # the night's counts, the fills and the workers' moves read once
                workers = [(name, lane_status(conn, name, open_)) for name in (jobs.MAIN, jobs.FETCH, *worker.slot_names())]
                for _, lane in workers:              # Activity's running jobs: a listed company's (issue 375)
                    db.with_priority(lane["running"], pol, db.job_company)
                out = tonight_read(conn, pol, workers, sort, q)
            out["watch"] = watched(conn, pol, db.alarms(conn, pol) + checkout_alarms(ui_dist, backup_folder(), console))
        return JSONResponse(out)                     # JSON's own types only: no pass of FastAPI's encoder over every row

    @app.get("/api/by-hand")
    def by_hand():
        with connect() as conn:
            return db.by_hand(conn, llm.policy())

    @app.get("/api/alarms", responses=contract.responses("/api/alarms"))
    def alarms():
        with connect() as conn:
            out = db.alarms(conn, llm.policy())
        return out + checkout_alarms(ui_dist, backup_folder(), console)   # §5: the backup's (issue 942), then the build's (405)

    @app.get("/api/postings", responses=contract.responses("/api/postings"))   # Postings reads it (issue 657)
    def postings(filters: dict = Depends(posting_filters), archived: bool = False,
                 sort: Literal[tuple(db.SORTS)] | None = None, dir: Literal[db.DIRECTIONS] = "desc",
                 page: int = Query(1, ge=1), size: int = 50,
                 open: int | None = None):          # a value outside these is a 422 (§5)
        if size not in db.PAGE_SIZES:
            raise HTTPException(422, f"size must be one of {', '.join(map(str, db.PAGE_SIZES))}")
        with connect() as conn:
            found = db.postings(conn, **filters, archived=archived, sort=sort,
                                direction=dir, page=page, size=size, open_id=open)
            rows = with_parked_reviews(conn, with_pages(conn, with_row_items(conn, found["rows"])))   # #1092, #2146
            rows = db.with_priority(rows, llm.policy())   # #375
            # JSON's own types only: no pass of FastAPI's encoder over every row's fields, the same bytes (issue 659)
            return JSONResponse({**found, "rows": rows, "last_poll": db.last_poll(conn)})

    @app.get("/api/nightly", responses=contract.responses("/api/nightly"))   # Activity reads it (issue 482)
    def nightly_get():
        with connect() as conn, db.read_once():      # the night's two counts in one pass, as Tonight reads them (#1389)
            return nightly_view(conn)

    @app.put("/api/nightly")
    def nightly_put(body: NightlyIn):
        with connect() as conn:
            return save_nightly(conn, body)

    @app.get("/api/settings", responses=contract.responses("/api/settings"))   # Settings reads it (issue 483)
    def settings_get():
        with connect() as conn:
            return settings.view(conn)

    @app.put("/api/settings/{knob}", responses=contract.responses("/api/settings/{knob}"))
    def settings_put(knob: str, body: SettingIn):
        with connect() as conn:
            try:
                settings.change(conn, knob, body.value)
            except settings.Refused as e:          # the start check's own words (§7)
                raise HTTPException(422, str(e)) from None
            return settings.view(conn)

    @app.post("/api/settings/{knob}/reset", responses=contract.responses("/api/settings/{knob}/reset"))
    def settings_reset(knob: str):
        with connect() as conn:
            try:
                settings.reset(conn, knob)
            except LookupError as e:
                raise HTTPException(404, str(e)) from None
            except settings.Refused as e:
                raise HTTPException(422, str(e)) from None
            return settings.view(conn)

    @app.get("/api/triage-all", responses=contract.responses("/api/triage-all"))   # Insights' piles (issue 484)
    def triage_all_question(filters: dict = Depends(posting_filters), kind: Literal[tuple(roles.ROLE_KINDS)] | None = None,
                            group: Literal[tuple(roles.ROLE_GROUPS)] | None = None):
        with connect() as conn:                   # kind and group: a Stats pile (issue 193, §5)
            return triage_all_forecast(conn, filters, kind=kind, group=group)

    @app.get("/api/stats/daily", responses=contract.responses("/api/stats/daily"))
    def daily_stats(days: int = 14):              # 14 or 30, else a 422 (issue 455, §5)
        if days not in db.DAILY_WINDOWS:
            raise HTTPException(422, f"days must be one of {', '.join(map(str, db.DAILY_WINDOWS))}")
        with connect() as conn:
            return db.daily(conn, days, llm.policy()["daily_cost_ceiling"])

    @app.post(WAITED)
    def waited_route(body: WaitedIn):             # logged, and nothing stored (issue 1923)
        log_change(waited_line(body))
        return {"logged": True}

    @app.get("/api/notifications", responses=contract.responses("/api/notifications"))
    def notifications_get(kind: Literal[plain.NOTIFICATION_KINDS] | None = None, before: str | None = None,
                          limit: int = NOTIFICATION_PAGE):
        if before is not None and not TIMESTAMP.fullmatch(before):   # issue 456, §5: a §1 timestamp, else a 422
            raise HTTPException(422, "before must be a time as 2026-11-24T08:00:00Z")
        if not 1 <= limit <= NOTIFICATION_LIMIT:                    # issue 1084: a page of them, newest first
            raise HTTPException(422, f"limit must be from 1 to {NOTIFICATION_LIMIT}")
        with connect() as conn:
            listed = notifications(conn, llm.policy(), ui_dist, backup_folder())
        kept = [n for n in listed if (kind is None or n["kind"] == kind) and (before is None or n["at"] < before)]
        return JSONResponse({"notifications": kept[:limit], "total": len(kept),
                             "unread": unread_count(listed)})   # JSON's own types: no encoder pass

    @app.get("/api/notifications/{notification_id}", responses=contract.responses("/api/notifications/{notification_id}"))
    def notification_get(notification_id: str):   # one of them, asked only as the user opens it (issue 2073, §5)
        with connect() as conn:
            return JSONResponse(notification_opened(conn, llm.policy(), notification_id, ui_dist, backup_folder()))

    @app.post("/api/notifications/read", responses=contract.responses("/api/notifications/read"))
    def notifications_read(body: ReadIn):
        with connect() as conn:                   # issue 456, §5: what was read, kept so every device agrees
            shown = notifications(conn, llm.policy(), ui_dist, backup_folder())
            current = [n["id"] for n in shown]
            listed = set(current) | covering(body.ids or (), current)   # a group the user opened before one of it was fixed
            marked = current if body.all else [i for i in dict.fromkeys(body.ids) if i in listed]
            db.mark_read(conn, marked, {*current, *covering(db.notifications_read(conn), current)})
            read = db.notifications_read(conn)
        return {"read": marked, "unread": unread_count([{**n, "read": is_read(n["id"], read)} for n in shown])}

    @app.get("/api/stats/kinds", responses=contract.responses("/api/stats/kinds"))   # Insights reads it (issue 484)
    def role_stats(source: Literal[db.STATS_SOURCES] = "all"):
        with connect() as conn:                   # the Stats view (issue 193, §5): counted now, nothing stored
            return {**db.role_stats(conn, source), "unsure_waiting": db.unsure_shown(conn)}   # whatever the source (issue 1716)

    @app.get("/api/form-fields/yesterday", include_in_schema=False)   # the runner's morning report alone (issue 1793)
    def form_fields_yesterday():
        from jobagent import field_measure
        with connect() as conn:                   # writes the day's file under out/gate; no call, nothing stored
            return {"said": plain.fields_day_said(field_measure.day(conn, field_measure.yesterday()))}

    @app.post("/api/triage-all")
    def triage_all_route(body: TriageAllIn):
        with connect() as conn:
            return triage_all(conn, body.posting_ids, body.now)

    @app.get("/api/estimates", responses=contract.responses("/api/estimates"))
    def estimates():
        with connect() as conn:
            return db.estimates(conn)

    @app.get("/api/costs", responses=contract.responses("/api/costs"))
    def costs(days: int = 7):                     # 7 or 30, else a 422 (issue 94, §5)
        if days not in db.COST_WINDOWS:
            raise HTTPException(422, f"days must be one of {', '.join(map(str, db.COST_WINDOWS))}")
        with connect() as conn:                   # credit: what remains of the credit the user entered (issue 459, §5)
            return {**db.costs(conn, days), "credit": llm.credit(conn, llm.policy())}

    @app.get("/api/postings/{posting_id}/cost", responses=contract.responses("/api/postings/{posting_id}/cost"))   # issue 831
    def posting_cost(posting_id: int):
        with connect() as conn:
            return db.posting_cost(conn, posting_id)

    @app.get("/api/applications/{application_id}/cost", responses=contract.responses("/api/applications/{application_id}/cost"))
    def application_cost(application_id: int):
        with connect() as conn:
            return db.application_cost(conn, application_id)

    @app.get("/api/gate-1", responses=contract.responses("/api/gate-1"))   # Stopped by rules reads it (issue 831)
    def gate_1(group: Literal[("blocks", *db.GATE_1_GROUPS)] | None = None,
               after: str | None = Query(None, pattern=r"^[^|]*\|\d+$")):
        """The panel, or with `group` and `after` that group's next page (issue 171, §5); one without the other is a 422."""
        if (group is None) != (after is None):
            raise HTTPException(422, "group and after go together")
        with connect() as conn:
            pol = llm.policy(conn=conn)
            if group is not None:
                page = db.gate_1_page(conn, group, after)
                db.with_priority(page["rows"], pol)   # a listed company's row (issue 375)
                return page
            panel = db.gate_1(conn)
            for g in ("blocks", *db.GATE_1_GROUPS):
                db.with_priority(panel[g], pol)
            return panel

    @app.post("/api/postings/archive", responses=contract.responses("/api/postings/archive"))
    def archive_postings(body: ArchiveManyIn):
        with connect() as conn:                   # many at once, one transaction a posting (issue 458, §5)
            return archive_many(conn, body.ids)

    @app.post("/api/postings/{posting_id}/archive")
    def archive_posting(posting_id: int):
        with connect() as conn:
            dismissed = archive(conn, posting_id)
            return {"dismissed": dismissed, "posting": db.posting(conn, posting_id)}

    @app.post("/api/postings/{posting_id}/unarchive",
              responses=contract.responses("/api/postings/{posting_id}/unarchive"))   # typed for Add (issue 672)
    def unarchive_posting(posting_id: int, body: Quoted | None = None):
        with connect() as conn:
            job = unarchive(conn, posting_id)
            keep_quote(conn, job and job["id"], body and body.quoted)   # its triage's quote (issue 410)
            return {"job_id": job and job["id"], "pending": job and job["state"], "posting": db.posting(conn, posting_id),
                    **back_untriaged(conn, posting_id)}

    @app.post("/api/postings/{posting_id}/bring-back")
    def bring_back_posting(posting_id: int):         # a skipped posting the user added, untriaged (issue 1708, §5)
        with connect() as conn:
            return {**bring_back_skipped(conn, posting_id), "posting": db.posting(conn, posting_id)}

    @app.get("/api/postings/{posting_id}", responses=contract.responses("/api/postings/{posting_id}"))   # the drawer (issue 831)
    def posting(posting_id: int):
        with connect() as conn:
            row = with_pages(conn, with_row_items(conn, [db.posting(conn, posting_id)]))[0]   # its page (issue 1092)
            return {**row, "notes": db.posting_notes(conn, [posting_id]).get(posting_id, []),   # newest first (issue 699)
                    "page_application_id": page_application(conn, posting_id),               # Open full page (issue 892)
                    "outside_said": sent_outside(conn, posting_id)}                          # no page to open (issue 2516)

    @app.post("/api/postings/{posting_id}/notes", responses=contract.responses("/api/postings/{posting_id}/notes"))
    def add_posting_note(posting_id: int, body: NoteIn):
        """A note on a posting (issue 699, §5): never activity, no state changed."""
        with connect() as conn:
            with db.transaction(conn):
                posting_for_notes(conn, posting_id)
                db.insert(conn, "posting_note", {"posting_id": posting_id, "text": body.text})
            return posting_notes_reply(conn, posting_id)

    @app.put("/api/postings/{posting_id}/notes/{note_id}",
             responses=contract.responses("/api/postings/{posting_id}/notes/{note_id}"))
    def edit_posting_note(posting_id: int, note_id: int, body: NoteIn):
        with connect() as conn:
            with db.transaction(conn):
                live_posting_note(conn, posting_id, note_id)
                db.update(conn, "posting_note", note_id, {"text": body.text, "edited_at": db.STAMP})
            return posting_notes_reply(conn, posting_id)

    @app.delete("/api/postings/{posting_id}/notes/{note_id}",
                responses=contract.responses("/api/postings/{posting_id}/notes/{note_id}"))
    def delete_posting_note(posting_id: int, note_id: int):
        with connect() as conn:
            with db.transaction(conn):
                live_posting_note(conn, posting_id, note_id)
                db.update(conn, "posting_note", note_id, {"deleted_at": db.STAMP})
            return posting_notes_reply(conn, posting_id)

    @app.patch("/api/postings/{posting_id}")
    def patch_posting(posting_id: int, body: StateIn):
        with connect() as conn:
            set_state(conn, posting_id, body.state)
            return with_row_items(conn, [db.posting(conn, posting_id)])[0]

    @app.post("/api/postings/{posting_id}/application-link")
    def application_link_route(posting_id: int, body: LinkIn):
        with connect() as conn:
            return application_link(conn, posting_id, body.url)

    @app.post("/api/postings/{posting_id}/read", responses=contract.responses("/api/postings/{posting_id}/read"))
    def read_link_route(posting_id: int):
        with connect() as conn:
            return {"job_id": read_link(conn, posting_id), "posting": with_row_items(conn, [db.posting(conn, posting_id)])[0]}

    @app.post("/api/postings/{posting_id}/description",
              responses=contract.responses("/api/postings/{posting_id}/description"))
    def describe_posting(posting_id: int, body: DescriptionIn):
        with connect() as conn:
            return {**describe(conn, posting_id, body), "posting": with_row_items(conn, [db.posting(conn, posting_id)])[0]}

    @app.put("/api/postings/{posting_id}/link", responses=contract.responses("/api/postings/{posting_id}/link"))
    def set_link_route(posting_id: int, body: PostingLinkIn):
        with connect() as conn:
            return {"settled": set_link(conn, posting_id, body.url),
                    "posting": with_row_items(conn, [db.posting(conn, posting_id)])[0]}

    @app.post("/api/postings/{posting_id}/override")
    def override_posting(posting_id: int):
        with connect() as conn:
            return {"job_id": override(conn, posting_id)}

    @app.post("/api/postings/{posting_id}/triage")
    def triage_posting_route(posting_id: int, body: Paid | None = None):
        with connect() as conn:
            with db.transaction(conn):
                reply = triage_now(conn, posting_id)
                at_once(conn, reply["job_id"], body and body.now)
            keep_quote(conn, reply["job_id"], body and body.quoted)   # the range the user was shown (issue 410)
            return reply

    @app.post("/api/postings/{posting_id}/split")
    def split_posting(posting_id: int):
        with connect() as conn:
            return {**split(conn, posting_id), "posting": with_row_items(conn, [db.posting(conn, posting_id)])[0]}

    @app.post("/api/postings/{posting_id}/lift",
              responses=contract.responses("/api/postings/{posting_id}/lift"))   # typed for Add (issue 672)
    def lift_posting(posting_id: int):
        with connect() as conn:
            return lift(conn, posting_id)

    @app.get("/api/jobs")
    def jobs_list(state: Literal[db.JOB_STATES] | None = None):
        with connect() as conn:
            listed = with_next(conn, [with_reason(j) for j in db.jobs_list(conn, state=state)])   # what to do (issue 410)
            return jobs.with_pass(conn, db.with_priority(listed, llm.policy(), db.job_company))   # Needs you: a job of a
                                                         # listed company's posting (issue 375); a tailor's pass (issue 457)

    @app.get("/api/jobs/{job_id}", responses=contract.responses("/api/jobs/{job_id}"))   # typed for Proof (issue 654)
    def job(job_id: int):
        from jobagent.agents import tailor as tailor_agent   # the words Layers shows, built on read (§5, UI 2)
        with connect() as conn:
            found = db.job(conn, job_id)
            posting_id = (found["payload"] or {}).get("posting_id")
            row = db.get(conn, "posting", posting_id) if posting_id else None
        listed = row["requirement_list"] if row else []
        paged = found["kind"] in ("tailor_resume", "revise_resume", "review_resume")   # the jobs with layers or a review
        flags = {"triage_flags_said": plain.flags_said(row["triage_flags"]) if row else []} if paged else {}
        return {**with_reason(found), "shown": tailor_agent.job_shown(found, tailor_agent.Corpus(), listed) if paged else None,
                **flags}                                 # its posting's flags beside the review's verdict (issue 410)

    @app.post("/api/jobs/{job_id}/answer")
    def answer(job_id: int, body: AnswerIn):
        with connect() as conn:
            refuse_settling_a_waiting_page(conn, job_id)
            parked = db.get(conn, "job", job_id)["result"]   # the stop it leaves, for the job log (issue 410)
            try:
                with db.transaction(conn):           # the triage taken away before a worker can claim it (issue 1708)
                    if body.untriaged:
                        answer_untriaged(conn, job_id, body)
                    jobs.answer(conn, job_id, body.field, body.value, priority=CONSOLE_PRIORITY, answers=body.answers)
            except jobs.UnlistedAnswer as e:         # a field it never asked for: named, never its value (§2.1)
                raise HTTPException(422, str(e)) from None
            except ValueError as e:                  # not needs_input (§2.1)
                raise HTTPException(409, str(e)) from None
            keep_stop(conn, job_id, (parked if isinstance(parked, dict) else {}).get("reason"))
            keep_quote(conn, job_id, body.quoted, replace=True)
            return db.job(conn, job_id)

    @app.post("/api/jobs/{job_id}/dismiss")
    def dismiss(job_id: int):
        with connect() as conn:
            refuse_settling_a_waiting_page(conn, job_id)
            try:
                jobs.dismiss(conn, job_id)
            except ValueError as e:                  # not needs_input (§2.1, Dismissing)
                raise HTTPException(409, str(e)) from None
            return db.job(conn, job_id)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: int):
        """A queued or held job dismissed at once; a running one marked to stop at its next stop point, its state still
        running; anything else a 409 saying why (§2.1, Cancelling)."""
        with connect() as conn:
            try:
                jobs.cancel(conn, job_id)
            except ValueError as e:
                raise HTTPException(409, str(e)) from None
            return db.job(conn, job_id)

    @app.post("/api/jobs/{job_id}/now", responses=contract.responses("/api/jobs/{job_id}/now"))
    def job_now(job_id: int):
        """A queued or waiting job goes on at the full price from here (issue 2077; §2.1, Batches, day and night; §5):
        {job_id, state, said}, `said` what it does, a request already in a batch waited for and never paid twice."""
        with connect() as conn, db.transaction(conn):
            if not jobs.go_now(conn, job_id):
                raise HTTPException(409, jobs.NOW_REFUSED)
            job = db.get(conn, "job", job_id)
            wait = db.batch_wait(conn, job) if job["state"] == "waiting" else None
            return {"job_id": job_id, "state": job["state"],
                    "said": wait["said"] if wait else plain.batch_wait_said(sent=False, asked=True)}

    @app.post("/api/tailor")
    def tailor(body: TailorIn, request: Request):
        name_ids(request, posting_id=body.posting_id)   # the change log's (issue 538)
        if body.posting_id is not None:
            with connect() as conn:
                with db.transaction(conn):
                    posting = db.get(conn, "posting", body.posting_id)
                    job_id = select(conn, posting, body.variant, states=tailorable(conn, posting))
                    at_once(conn, job_id, body.now)
                keep_quote(conn, job_id, body.quoted)
            name_ids(request, job_id=job_id)
            return {"job_id": job_id}
        try:
            kind, pasted = route_ingest(IngestIn(jd_text=body.jd_text, company_name=body.company_name,
                                                 title=body.title, location=body.location))
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        with connect() as conn:
            reply = tailor_paste(conn, pasted, body.variant)
            at_once(conn, reply.get("job_id"), body.now)
            keep_quote(conn, reply.get("job_id"), body.quoted)
        name_ids(request, posting_id=reply["posting_id"], job_id=reply["job_id"])
        return reply

    @app.get("/api/tailor-all", responses=contract.responses("/api/tailor-all"))
    def tailor_all_question(posting_ids: str = Query(pattern=r"^\d{1,18}(,\d{1,18})*$")):   # "12,15,31" (issue 2078, §5)
        ids = [int(n) for n in posting_ids.split(",")]
        if len(ids) > TAILOR_MANY:
            raise HTTPException(422, TOO_MANY)
        with connect() as conn:
            return tailor_all_forecast(conn, ids)

    @app.post("/api/tailor-all")
    def tailor_all_route(body: TailorAllIn, request: Request):
        name_ids(request, posting_ids=",".join(map(str, body.posting_ids)))   # the change log's (issue 538)
        with connect() as conn:                   # many at once, one transaction a posting (issue 2078, §5)
            reply = tailor_all(conn, body.posting_ids, body.now)
        name_ids(request, job_ids=",".join(map(str, reply["job_ids"])) or None)
        return reply

    @app.post("/api/postings/{posting_id}/tailor-anyway")
    def tailor_anyway_route(posting_id: int, request: Request, body: Paid | None = None):
        with connect() as conn:
            with db.transaction(conn):
                job_id = tailor_anyway(conn, db.get(conn, "posting", posting_id))
                at_once(conn, job_id, body and body.now)
            keep_quote(conn, job_id, body and body.quoted)
        name_ids(request, job_id=job_id)
        return {"job_id": job_id}

    @app.post("/api/review")
    def review(body: ReviewIn, request: Request):
        name_ids(request, posting_id=body.posting_id)   # the change log's (issue 538)
        with connect() as conn:
            with db.transaction(conn):
                reply = review_job(conn, body)
                at_once(conn, reply["job_id"], body.now)
            keep_quote(conn, reply["job_id"], body.quoted)   # the range the user was shown (issue 410)
            return reply

    def review_job(conn, body: ReviewIn) -> dict:
        """POST /api/review's work, inside its transaction: {job_id} (§5)."""
        posting = db.get(conn, "posting", body.posting_id)
        refuse_archived(posting)
        refused = db.review_refusal(conn, posting)
        if refused:
            raise HTTPException(409, plain.refusal("This page can't be reviewed", refused))
        from jobagent.agents import review as review_agent   # its prompt and yaml imports stay out of every other route
        if line := review_agent.deleted_refusal(conn, posting):   # a bullet the bank has since deleted (issue #65)
            raise HTTPException(409, {"message": line, "way_out": "tailor_again"})   # the console's Tailor again (Nov 14)
        pending = db.pending_review(conn, posting["id"])
        if pending and db.reviews_older_page(conn, posting["id"], pending["id"]):
            pending = None                       # it writes nothing on the page that landed since: this one gets its own (issue 2323)
        if pending and pending["state"] == "needs_input":
            raise HTTPException(409, "This posting's review job is parked; run it again.")
        asking = bool(pending) and bool((db.get(conn, "job", pending["id"])["payload"] or {}).get(review_agent.FIXES_ONLY))
        if body.fixes_only:                      # Revise's Ask for fixes: review_fixes alone (issue #153)
            if pending and not asking:
                raise HTTPException(409, "This page's review is queued; its fixes come with it.")
            page = db.unsent_application(conn, posting["id"])
            if not pending and page["review_score"] is None:   # a page lands unreviewed by default (issue 2019)
                raise HTTPException(409, "This page isn't reviewed, so no review has fixes to ask for.")
            if not pending and not review_agent.fixes_unasked(page["review"]):
                raise HTTPException(409, "This page's review already has its fixes.")
        if pending and asking == body.fixes_only:  # the same job asked again: lifted, never a second (a review asked
            raise_priority(conn, pending["id"])    # while fixes are being asked is a whole new review, queued)
            return {"job_id": pending["id"]}
        payload = {"posting_id": posting["id"], **({review_agent.FIXES_ONLY: True} if body.fixes_only else {})}
        return {"job_id": jobs.enqueue(conn, "review_resume", payload, priority=CONSOLE_PRIORITY)}

    @app.post("/api/revise")
    def revise(body: ReviseIn, request: Request):
        name_ids(request, posting_id=body.posting_id)   # the change log's (issue 538)
        reply = revise_job(body)
        with connect() as conn:
            at_once(conn, reply["job_id"], body.now)
            keep_quote(conn, reply["job_id"], body.quoted)   # the range the user was shown (issue 410)
        return reply

    def revise_job(body: ReviseIn) -> dict:
        """POST /api/revise's work: {job_id} (§5)."""
        from jobagent.agents import tailor as tailor_agent   # its PDF and yaml imports stay out of every other route
        with connect() as conn:
            posting = db.get(conn, "posting", body.posting_id)
            refuse_archived(posting)
            if body.replace_waiting is None:
                refuse_while_waiting(conn, db.pending_revise(conn, posting["id"]), posting["id"])
            refuse_while_tailoring(conn, posting["id"])
            change = " ".join((body.change or "").split()) or None   # the user's words, whitespace folded; empty is none
            refused, _ = tailor_agent.revise_plan(conn, posting, body.fixes, change,     # reads the page, so outside the transaction
                                                  reader=tailor_agent.ledger.Deferred())   # no model call: the job reads names (#72)
            if refused:
                line = plain.refusal("This page can't be revised", refused)
                way_out = tailor_agent.way_out(refused)  # tailoring again: the console's Tailor again (issue #65)
                raise HTTPException(409, {"message": line, "way_out": way_out} if way_out else line)
            with db.transaction(conn):
                refuse_while_tailoring(conn, posting["id"])
                pending = db.pending_revise(conn, posting["id"])
                waiting = pending if pending and db.revise_is_waiting(db.get(conn, "job", pending["id"])) else None
                if body.replace_waiting is None:
                    refuse_while_waiting(conn, pending, posting["id"])
                elif not waiting or waiting["id"] != body.replace_waiting:   # a confirm names the page it discards (§5)
                    now = "a newer revised page waits now" if waiting else "no revised page waits now"
                    raise HTTPException(409, f"The revised page you confirmed replacing isn't waiting; {now}.")
                if pending and pending["state"] == "needs_input" and not waiting:
                    raise HTTPException(409, "This posting's revise job is parked; run it again.")
                payload = {"posting_id": posting["id"], **({} if body.fixes is None else {"fixes": body.fixes}),
                           **({"change": change} if change else {})}
                if pending and not waiting:
                    if pending["state"] == "running":    # it read its ticks and words as it started: other ones are refused, never
                        read = db.get(conn, "job", pending["id"])["payload"]   # dropped in silence (issue 2323)
                        if any(read.get(k) != payload.get(k) for k in ("fixes", "change")):
                            raise HTTPException(409, plain.refusal("This page can't be revised", "revise_running"))
                    if pending["state"] == "waiting":    # mid-run, its call stored for a batch or in one (§2.1, issue 2077)
                        db.drop_pending(conn, pending["id"])
                        if db.request_out(conn, job_id=pending["id"]):   # in a batch, paid for: it can't take these words
                            raise HTTPException(409, plain.refusal("This page can't be revised", "revise_running"))
                        jobs.wake(conn, pending["id"])   # not sent yet: it runs again from these ticks and words
                    if pending["state"] in ("queued", "held", "waiting"):   # your latest ticks and words
                        db.update(conn, "job", pending["id"], {"payload": payload})
                    raise_priority(conn, pending["id"])
                    return {"job_id": pending["id"]}
                job_id = jobs.enqueue(conn, "revise_resume", payload, priority=CONSOLE_PRIORITY)
                if waiting:                              # you confirmed: the waiting page goes, as Keep current discards it (§2.6)
                    tailor_agent.replace_waiting(conn, waiting["id"], job_id)
            if waiting:
                tailor_agent.remove_work_dir(waiting["id"])
            return {"job_id": job_id}

    @app.post("/api/jobs/{job_id}/accept")
    def accept(job_id: int):
        from jobagent.agents import tailor as tailor_agent   # its PDF and yaml imports stay out of every other route
        with connect() as conn:
            try:
                tailor_agent.accept_review_park(conn, job_id)
            except ValueError as e:                  # not a parked review, or nothing left to land (§5)
                raise HTTPException(409, str(e)) from None
            return db.job(conn, job_id)

    @app.get("/api/jobs/{job_id}/screenshot")
    def job_screenshot(job_id: int):
        """A fill job's last screenshot (§5): 404 for a job that isn't a fill or a fill with none."""
        with connect() as conn:
            job = db.get(conn, "job", job_id)
        if job["kind"] != "fill_application":
            raise HTTPException(404, "This job is not a form fill.")
        path = fill_screenshot(job, FORM_SHOTS)
        if path is None:
            raise HTTPException(404, "This job kept no screenshot.")
        return FileResponse(path, media_type="image/png", content_disposition_type="inline", headers=NO_CACHE)

    @app.get("/api/jobs/{job_id}/revised/resume")
    def revised_resume(job_id: int, request: Request):
        with connect() as conn:
            job = db.get(conn, "job", job_id)
        path = db.file_under(job["result"]["detail"]["pdf"], RESUME_ROOT or db.ROOT / "out") if db.revise_is_waiting(job) else None
        if path is None:
            raise HTTPException(404, "This job has no revised page waiting.")
        return pdf_reply(request, path)

    @app.post("/api/jobs/{job_id}/use-revised")
    def use_revised(job_id: int):
        from jobagent.agents import tailor as tailor_agent   # its PDF and yaml imports stay out of every other route
        with connect() as conn:
            try:
                tailor_agent.use_revised(conn, job_id)
            except ValueError as e:                  # nothing waiting, or a landing check refused it (§5)
                raise HTTPException(409, str(e)) from None
            return db.job(conn, job_id)

    @app.post("/api/jobs/{job_id}/keep-current")
    def keep_current(job_id: int):
        from jobagent.agents import tailor as tailor_agent   # its PDF and yaml imports stay out of every other route
        with connect() as conn:
            try:
                tailor_agent.keep_current(conn, job_id)
            except ValueError as e:                  # nothing waiting (§5)
                raise HTTPException(409, str(e)) from None
            return db.job(conn, job_id)

    @app.get("/api/applications/{application_id}/fixes", responses=contract.responses("/api/applications/{application_id}/fixes"))
    def fixes(application_id: int):
        with connect() as conn:
            return fixes_reply(conn, db.get(conn, "application", application_id))

    @app.post("/api/applications/{application_id}/sent")
    def sent(application_id: int, body: SentIn):
        with connect() as conn:
            record_sent(conn, application_id, body.date)
            return application_row(conn, application_id)

    @app.post("/api/applications/{application_id}/unsent", responses=contract.responses("/api/applications/{application_id}/unsent"))
    def unsent(application_id: int):
        with connect() as conn:
            return unsend(conn, application_id)

    @app.patch("/api/applications/{application_id}")
    def outcome(application_id: int, body: OutcomeIn):
        with connect() as conn:
            done = change_outcome(conn, application_id, body)
            return {**application_row(conn, application_id), **done}

    @app.post("/api/applications/{application_id}/outcome/undo",
              responses=contract.responses("/api/applications/{application_id}/outcome/undo"))
    def outcome_undo(application_id: int):           # issue 2516, §5
        with connect() as conn:
            done = undo_outcome(conn, application_id)
            return {**application_row(conn, application_id), **done}

    @app.post("/api/postings/{posting_id}/applied", responses=contract.responses("/api/postings/{posting_id}/applied"))
    def applied(posting_id: int, body: AppliedIn):   # issue 2516, §5
        with connect() as conn:
            done = record_applied(conn, posting_id, body.date, body.via)
            return {**application_row(conn, done["application_id"]), "changed": done["changed"], "said": done["said"]}

    @app.post("/api/connector/rejection", responses=contract.responses("/api/connector/rejection"))
    def connector_rejection_route(body: RejectionIn, request: Request):   # the Claude connector's three, issue 2517, §5
        name_ids(request, posting_id=body.job_id)
        with connect() as conn:
            return connector_rejection(conn, body)

    @app.post("/api/connector/applied", responses=contract.responses("/api/connector/applied"))
    def connector_applied_route(body: ConnectorAppliedIn, request: Request):
        name_ids(request, posting_id=body.job_id)
        with connect() as conn:
            return connector_applied(conn, body)

    @app.post("/api/connector/undo", responses=contract.responses("/api/connector/undo"))
    def connector_undo_route(request: Request):
        with connect() as conn:
            done = connector_undo(conn)
        name_ids(request, posting_id=done["job_id"])
        return done

    @app.put("/api/applications/{application_id}/call")
    def call_route(application_id: int, body: CallIn):
        with connect() as conn:
            set_call(conn, application_id, body)
            return application_row(conn, application_id)

    @app.get("/api/funnel", responses=contract.responses("/api/funnel"))   # Insights reads it (issue 484)
    def funnel():
        with connect() as conn:
            return db.funnel(conn)

    @app.patch("/api/applications/{application_id}/sent")
    def sent_date(application_id: int, body: SentIn):
        with connect() as conn:
            correct_sent(conn, application_id, body.date)
            return application_row(conn, application_id)

    @app.post("/api/applications/{application_id}/notes")
    def add_note(application_id: int, body: NoteIn):
        with connect() as conn:
            with db.transaction(conn):
                application_for_notes(conn, application_id)
                db.insert(conn, "application_note", {"application_id": application_id, "text": body.text})
            return application_row(conn, application_id)

    @app.patch("/api/notes/{note_id}")
    def edit_note(note_id: int, body: NoteIn):
        with connect() as conn:
            with db.transaction(conn):
                note = live_note(conn, note_id)
                db.update(conn, "application_note", note_id, {"text": body.text, "edited_at": db.STAMP})
            return application_row(conn, note["application_id"])

    @app.post("/api/notes/{note_id}/delete")
    def delete_note(note_id: int):
        with connect() as conn:
            with db.transaction(conn):
                note = live_note(conn, note_id)
                db.update(conn, "application_note", note_id, {"deleted_at": db.STAMP})
            return application_row(conn, note["application_id"])

    @app.get("/api/applications/{application_id}/resume")
    def resume(application_id: int, request: Request):
        with connect() as conn:
            row = db.get(conn, "application", application_id)
            path = resume_file(row)
            name = name_going_out(conn, row)         # the name it goes out under (issue 520)
        return pdf_reply(request, path, filename=name)   # one address, every page (issue 381)

    # The new console's Applications (issue 1817); before /api/applications/{application_id}, which would read "page" as an id
    @app.get("/api/applications/page", responses=contract.responses("/api/applications/page"))
    def applications_page_route(page: int = Query(1, ge=1), size: int = db.PAGE_SIZES[0],
                                sort: Literal[tuple(db.SENT_SORTS)] = "sent", dir: Literal[db.DIRECTIONS] = "desc",
                                outcome: Literal[db.OUTCOMES] | None = None, q: str = "", open: int | None = None):
        if size not in db.PAGE_SIZES:
            raise HTTPException(422, f"size must be one of {', '.join(map(str, db.PAGE_SIZES))}")
        with connect() as conn:
            return JSONResponse(applications_page(conn, page=page, size=size, sort=sort, direction=dir, outcome=outcome,
                                                  q=q, open_id=open))

    @app.get("/api/applications/{application_id}", responses=contract.responses("/api/applications/{application_id}"))
    def application_route(application_id: int):
        """The workspace in one read (issue 450, §5)."""
        with connect() as conn:
            return JSONResponse(workspace(conn, application_id, llm.policy()))   # JSON's own types: no encoder pass

    @app.get("/api/applications/{application_id}/compare",
             responses=contract.responses("/api/applications/{application_id}/compare"))
    def compare_route(application_id: int):
        """Compare, built from the two pages (issue 451, §5)."""
        with connect() as conn:
            return JSONResponse(compare(conn, application_id))

    @app.get("/api/applications", responses=contract.responses("/api/applications"))
    def applications():
        with connect() as conn:
            out = application_rows(conn)
        return JSONResponse(out)                     # JSON's own types: no encoder pass, the same bytes (issue 880)

    @app.get("/api/search", responses=contract.responses("/api/search"))   # Search and jump reads it (issue 999)
    def search(q: str = Query(..., max_length=200)):
        with connect() as conn:
            return JSONResponse(search_everything(conn, q, shelf_now(), notifications(conn, llm.policy(), ui_dist, backup_folder())))

    @app.get("/api/answers", responses=contract.responses("/api/answers"))
    def answers_route():
        with connect() as conn:
            return answers_view(conn)

    @app.post("/api/answers/{answer_id}/wordings", responses=contract.responses("/api/answers/{answer_id}/wordings"))
    def wordings_route(answer_id: int, body: WordingIn):
        with connect() as conn:
            return confirm_wording(conn, answer_id, body.wording)

    @app.get("/api/you/profile", responses=contract.responses("/api/you/profile"))
    def you_profile():
        with connect() as conn:
            return profile_view(conn)

    @app.get("/api/you/facts", responses=contract.responses("/api/you/facts"))
    def you_facts():
        with connect() as conn:
            return facts_view(conn)

    @app.post("/api/you/notes", responses=contract.responses("/api/you/notes"))
    def you_note(body: WrongNoteIn):
        with connect() as conn:
            return add_wrong_note(conn, body.item, body.note)

    @app.post("/api/you/notes/{note_id}/clear", responses=contract.responses("/api/you/notes/{note_id}/clear"))
    def you_note_clear(note_id: int):
        with connect() as conn:
            return clear_wrong_note(conn, note_id)

    @app.get("/api/applications/{application_id}/form")
    def form_route(application_id: int):
        with connect() as conn:
            return form_reply(conn, application_id)

    @app.post("/api/applications/{application_id}/form/read")
    def form_read_route(application_id: int):
        with connect() as conn:
            return form_job(conn, application_id, "read")

    @app.post("/api/applications/{application_id}/form/draft")
    def form_draft_route(application_id: int, body: Paid | None = None):
        with connect() as conn:
            reply = form_job(conn, application_id, "again", body and body.quoted)
            at_once(conn, reply.get("job_id"), body and body.now)
            keep_quote(conn, reply.get("job_id"), body and body.quoted)   # a pending job's, when it has none (issue 410)
            return reply

    @app.post("/api/applications/{application_id}/form/redraft")
    def form_redraft_route(application_id: int, body: FormRedraftIn):
        with connect() as conn:
            reply = redraft_form(conn, application_id, body.key, body.note, body.replace_edit)
            at_once(conn, reply.get("job_id"), body.now)
            keep_quote(conn, reply.get("job_id"), body.quoted)   # the range the user was shown (issue 410)
            return reply

    @app.post("/api/applications/{application_id}/form/earlier")
    def form_earlier_route(application_id: int, body: FormKeyIn):
        with connect() as conn:
            return use_earlier_draft(conn, application_id, body.key)

    @app.post("/api/applications/{application_id}/form/answer",
              responses=contract.responses("/api/applications/{application_id}/form/answer"))
    def form_answer_route(application_id: int, body: FormAnswerIn):
        with connect() as conn:
            return save_form_answer(conn, application_id, body.question, body.answer)

    @app.put("/api/applications/{application_id}/form-link",
             responses=contract.responses("/api/applications/{application_id}/form-link"))
    def form_link_route(application_id: int, body: FormLinkIn):
        with connect() as conn:
            return set_form_link(conn, application_id, body.url)

    @app.post("/api/applications/{application_id}/form/paste")
    def form_paste_route(application_id: int, body: FormPasteIn):
        with connect() as conn:
            reply = paste_form(conn, application_id, body.questions, body.cover_letter)
            at_once(conn, reply.get("job_id"), body.now)
            return reply

    @app.post("/api/applications/{application_id}/form/add",
              responses=contract.responses("/api/applications/{application_id}/form/add"))
    def form_add_route(application_id: int, body: FormAddIn):
        with connect() as conn:
            reply = add_form_questions(conn, application_id, body.questions, body.required)
            at_once(conn, reply.get("job_id"), body.now)
            return reply

    @app.delete("/api/applications/{application_id}/form/fields/{key}",
                responses=contract.responses("/api/applications/{application_id}/form/fields/{key}"))
    def form_field_remove_route(application_id: int, key: str):
        with connect() as conn:
            return remove_form_question(conn, application_id, key)

    @app.post("/api/applications/{application_id}/fill")
    def fill_route(application_id: int, body: Quoted | None = None):
        with connect() as conn:
            reply = fill(conn, application_id)
            keep_quote(conn, reply["job_id"], body and body.quoted)   # the range the user was shown (issue 410)
            return reply

    @app.get("/api/applications/{application_id}/screenshot")
    def screenshot(application_id: int, kind: Literal["filled", "confirmation"] = "filled"):
        with connect() as conn:
            row = db.get(conn, "application", application_id)
        if kind == "confirmation":                    # the page Greenhouse showed once the user submitted (§2.7)
            row = {**row, "screenshot_path": ((row["answers"] or {}).get("confirmation") or {}).get("screenshot")}
        return FileResponse(screenshot_file(row), media_type="image/png", content_disposition_type="inline",
                            headers=NO_CACHE)

    @app.get("/api/applications/{application_id}/confirmation")
    def confirmation_text(application_id: int):
        from jobagent.agents import apply as apply_agent   # a browser submit's confirmation page, as text (fix round 2)
        with connect() as conn:
            row = db.get(conn, "application", application_id)
        path = apply_agent.confirmation_file(row["answers"])
        if path is None:
            raise HTTPException(404, "This application has no confirmation text.")
        return FileResponse(path, media_type="text/plain; charset=utf-8", content_disposition_type="inline")

    @app.post("/api/applications/{application_id}/submit")
    def submit_route(application_id: int, body: SubmitIn | None = None):
        with connect() as conn:
            return submit(conn, application_id, body.viewport.model_dump() if body and body.viewport else None)

    @app.get("/api/applications/{application_id}/live", responses=contract.responses("/api/applications/{application_id}/live"))
    def live_route(application_id: int):
        """The live view's state (§2.7, §5): {state, frame, ends_at, reason, viewport}."""
        from jobagent.agents import apply as apply_agent
        with connect() as conn:
            db.get(conn, "application", application_id)
            return live_said(apply_agent.live_view(conn, application_id))

    @app.get("/api/applications/{application_id}/live/frame")
    def live_frame(application_id: int):
        """The live view's latest frame, never cached (§5); 404 before the first or after the session ended."""
        from jobagent.agents import apply as apply_agent
        path = apply_agent.LIVE / str(application_id) / "frame.jpg"
        try:
            image = path.read_bytes()                 # read whole: the job renames the next one into place
        except OSError:
            raise HTTPException(404, "The live view has no frame to show.") from None
        return Response(image, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/applications/{application_id}/live/input")
    def live_input_route(application_id: int, body: Any = FastBody(None)):
        """One event of the user's for the live view (§5): 409 unless it is live, 422 for one outside its bounds. The body is
        checked by apply.live_refusal, never by a model whose 422 would echo the event, the user's text with it."""
        from jobagent.agents import apply as apply_agent
        if not isinstance(body, dict) or body.get("type") == "end":
            raise HTTPException(422, "An event is one JSON object: a tap, a scroll, text or a key.")
        return live_event(application_id, lambda conn: apply_agent.live_input(conn, application_id, body))

    @app.post("/api/applications/{application_id}/live/end")
    def live_end_route(application_id: int):
        """Done, in every state: queued, the submit is cancelled; filling or live, an end event, and the pass that reads it
        ends the wait `closed` unless the confirmation came first (§5)."""
        from jobagent.agents import apply as apply_agent
        return live_event(application_id, lambda conn: apply_agent.live_end(conn, application_id))

    def live_event(application_id: int, act) -> dict:
        from jobagent.agents import apply as apply_agent
        with connect() as conn:
            db.get(conn, "application", application_id)
            try:
                act(conn)
            except apply_agent.LiveRefused as e:
                raise HTTPException(409, str(e)) from None
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
            return live_said(apply_agent.live_view(conn, application_id))

    @app.post("/api/applications/{application_id}/browser/start")
    def browser_start_route(application_id: int):
        with connect() as conn:
            return browser_start(conn, application_id)

    @app.post("/api/applications/match")
    def form_match(body: FormMatchIn):
        """Which application a form open in the user's browser belongs to (§2.7, Fill this form; §5; #163)."""
        from jobagent.agents import apply as apply_agent
        with connect() as conn:
            return apply_agent.page_match(conn, body.urls)

    @app.post("/api/applications/{application_id}/answers")
    def page_answers_route(application_id: int, body: PageAnswersIn):
        with connect() as conn:
            return page_answers(conn, application_id, body)

    @app.post("/api/applications/{application_id}/browser",
              responses=contract.responses("/api/applications/{application_id}/browser"))
    def browser_route(application_id: int, body: BrowserIn):
        with connect() as conn:
            browser_report(conn, application_id, body)
            return {"ok": True}

    @app.post("/api/applications/{application_id}/submitted")
    def submitted_route(application_id: int, body: WentThroughIn):
        with connect() as conn:
            went_through(conn, application_id, body.sent)
            return application_row(conn, application_id)

    @app.post("/api/poll", responses=contract.responses("/api/poll"))
    def poll():
        if llm.poller_paused():                      # paused: no poll from the console either (§2.3, §5)
            raise HTTPException(409, llm.POLLER_PAUSED)
        with connect() as conn:                      # a pending poll_all is returned, not doubled (§5)
            return {"job_id": jobs.enqueue_poll(conn, priority=CONSOLE_PRIORITY)[0]}

    @app.post("/api/companies", responses=contract.responses("/api/companies"))
    def companies(body: CompanyIn):
        payload = {"name": body.name.strip(), **({"url": body.url.strip()} if body.url and body.url.strip() else {})}
        with connect() as conn, db.transaction(conn):
            db.follow(conn, payload["name"], by_him=True)   # Add company follows a company a paste left dormant (§5)
            return {"job_id": jobs.enqueue(conn, "discover_company", payload, priority=CONSOLE_PRIORITY)}

    @app.post("/api/companies/{company_id}/drop", responses=contract.responses("/api/companies/{company_id}/drop"))
    def company_drop(company_id: int):
        with connect() as conn, db.transaction(conn):   # neither polled nor searched until the user adds it again (issue 2073, §5)
            if db.companies_noticed(conn, [company_id]).get(company_id) is None:
                raise HTTPException(404, NO_COMPANY)
            dismissed = db.drop_company(conn, company_id)
            return {"company_id": company_id, "status": "dormant", "dismissed": dismissed}

    @app.get("/api/companies/{company_id}/research")
    def company_research(company_id: int):
        """The company's research (issue 710, §2.6, §5): its state, its pages without their text, its notes."""
        from jobagent import research
        with connect() as conn:
            company = db.get(conn, "company", company_id)
            if company is None:
                raise HTTPException(404, NO_COMPANY)
            return research.view(conn, company)

    @app.post("/api/companies/{company_id}/research")
    def company_research_again(company_id: int, body: ResearchIn | None = None):
        """Read the site again (issue 710, §2.6, §5): a research_company job, at console priority, with `site` kept as
        company.domain first; a research already pending for the company is returned, not doubled. No model call."""
        site = (body.site or "").strip() if body else ""
        with connect() as conn, db.transaction(conn):
            company = db.get(conn, "company", company_id)
            if company is None:
                raise HTTPException(404, NO_COMPANY)
            if site:
                db.update(conn, "company", company_id, {"domain": urlsplit(site).hostname.lower()})
            pending = conn.execute("""SELECT id FROM job WHERE kind = 'research_company' AND state IN ('queued', 'running')
                                      AND json_extract(payload, '$.company_id') = ? ORDER BY id LIMIT 1""",
                                   (company_id,)).fetchone()
            if pending is not None:
                return {"job_id": pending["id"], "pending": True}
            job_id = jobs.enqueue(conn, "research_company", {"company_id": company_id, "again": True},
                                  priority=CONSOLE_PRIORITY)
            return {"job_id": job_id, "pending": False}

    @app.post("/api/companies/{company_id}/research/paste")
    def company_research_paste(company_id: int, body: PasteIn):
        """The paste box (issue 710, §2.6, §5): the user's copy of a site that can't be read, kept as a page with source
        pasted in place of the research; its notes are made as any read's are. No model call."""
        from jobagent import research
        with connect() as conn:
            if db.get(conn, "company", company_id) is None:
                raise HTTPException(404, NO_COMPANY)
            research.paste(conn, company_id, body.text, body.url)
            return research.view(conn, db.get(conn, "company", company_id))

    @app.post("/api/ingest", responses=contract.responses("/api/ingest"))
    def ingest(body: IngestIn):
        try:
            kind, payload = route_ingest(body)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if body.now and body.when in ("tonight", "untriaged"):
            raise HTTPException(422, NOW_OR_LATER)
        night, nightly = None, None
        auto = llm.add_triage() if body.when == "auto" else None   # what a one-click Add does, policy.add_triage (issue 178)
        if body.when in ("tonight", "auto"):         # Tonight: the chain starts at the next night start (§2.1, Overnight)
            with connect() as conn:
                n = llm.tonight(conn)                # the Nightly switch: on, its budget, its window (#67)
            nightly = "off" if not n["on"] else "no_budget" if n["budget"] is None else "on"
            if body.when == "tonight" and nightly == "off":
                raise HTTPException(409, NIGHTLY_OFF)
            if body.when == "tonight" and nightly == "no_budget":
                raise HTTPException(409, NO_NIGHT)
            if nightly == "on" and auto in (None, "tonight"):
                night = llm.tonight_start(n)         # inside the window: its start, so it runs tonight (fix round 1)
        # auto never refuses, and never triages at the standard price unless add_triage says now (#169, issue 178)
        untriaged = body.when == "untriaged"         # never a triage, whatever the policy or an earlier add asked (issue 1708)
        hold = untriaged or auto == "never" or (auto == "tonight" and nightly != "on")
        now = auto == "now"                          # the add is your asking: no question, its triage at once (issue 178)
        with connect() as conn, db.transaction(conn):
            confirmed = body.confirm == "triage_posting" or now
            if body.when == "tonight":               # the user's asking: always does what it says (issue 1017)
                reply = tonight_add(conn, kind, payload, night, confirmed=confirmed)
            else:
                reply = (paste(conn, payload, night, confirmed=confirmed, hold=hold) if kind == "paste"
                         else ingest_link(conn, payload, night, confirmed=confirmed, hold=hold, now=now,
                                          untriaged=untriaged))
            if now:
                reply = add_triaged_now(conn, reply)
            at_once(conn, reply.get("job_id"), body.now)
            keep_quote(conn, reply.get("job_id"), body.quoted)   # a paste's triage: the range the user was shown (issue 410)
            said = {**reply, **discover.skip_said(conn, reply), **add_outcome(conn, reply.get("job_id")),
                    **({"pending_said": pending_said(conn, reply)} if "pending" in reply else {}),   # issue 407
                    **(auto_said(conn, reply, nightly) if body.when == "auto" else {})}
            return {**said, **unread_said(conn, said)}

    @app.get("/api/ingest/check", responses=contract.responses("/api/ingest/check"))
    def ingest_check(url: str | None = None):
        kind, found = classify(url)                  # the route's own reading of the link (§5)
        return {"kind": kind, "kind_said": plain.check_said(kind), "ats": found}   # null for a posting (issue 407)

    return app


app = create_app()
