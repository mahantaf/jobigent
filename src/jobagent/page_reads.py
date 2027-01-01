"""
Every GET a console page asks when it opens, in one list (docs/architecture.md §5, The time budget; issue 1818).

`PAGES` names each page of both consoles, Proof's first, with its reads and the query each one sends, as
static/console.html's render functions and tick and ui/src's pages send them with nothing filtered or remembered.
`NOT_ON_OPEN` names every other GET route of the API, each with why no page opens with it. The keeper asks the first list
once as the API starts (keeper.warm), and tests/test_page_reads.py fails on a GET route, a query of Proof's or a read of
the classic console that is in neither. A read with an id, in its path or its query, is listed by its template:
`Read.url` fills the id with SAMPLE_ID, and the keeper leaves it out.

Run as a program it asks every one of them of an API that runs, the routes of WITH_WORDS twice more each, and prints what
answered 500 or nothing as one line of JSON: the runner's check after each live update and before each release
(docs/server.md, Releases; issue 1914). Only reads, and only the standard library, so the runner can run a copy of this
file by itself, beside a checkout put back on an older commit:

    python3 page_reads.py --at http://127.0.0.1:8000         the API there
    .venv/bin/python -m jobagent.page_reads --copy DB        this checkout's create_app over a .backup copy of DB
"""

import argparse
import http.client
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode

SAMPLE_ID = 1
_ID = re.compile(r"\{\w+\}")


class Read(NamedTuple):
    route: str                                       # the route's template, as create_app names it
    query: str = ""

    @property
    def has_id(self) -> bool:
        return _ID.search(self.route + self.query) is not None

    @property
    def url(self) -> str:
        """The path and query a page asks, an id in it SAMPLE_ID."""
        return self.url_with({})

    def url_with(self, ids: dict[str, int | str]) -> str:
        """The same with the ids given by their names in the template, any other SAMPLE_ID."""
        template = self.route + (f"?{self.query}" if self.query else "")
        return _ID.sub(lambda m: str(ids.get(m[0][1:-1]) or SAMPLE_ID), template)

    def searching(self, words: str) -> "Read":
        """The same read with `words` as its search."""
        kept = [(k, v) for k, v in parse_qsl(self.query) if k != "q"]
        return self._replace(query=urlencode([*kept, ("q", words)]))


ACTIVITY, NIGHTLY, TONIGHT = Read("/api/activity"), Read("/api/nightly"), Read("/api/tonight")
STATS, SETTINGS = Read("/api/stats"), Read("/api/settings")
APPLICATIONS, ESTIMATES = Read("/api/applications"), Read("/api/estimates")
FUNNEL, KINDS = Read("/api/funnel"), Read("/api/stats/kinds", "source=all")
COSTS, DAILY = Read("/api/costs", "days=7"), Read("/api/stats/daily", "days=14")
POSTING, APPLICATION = Read("/api/postings/{posting_id}"), Read("/api/applications/{application_id}")
JOB, FIXES = Read("/api/jobs/{job_id}"), Read("/api/applications/{application_id}/fixes")
_LISTED = "hide_skip_blocked=true"                   # a list never shows a skip or a block unasked (issue 396)

# Proof's frame, around every page of it. It asks /api/meta each minute and on focus, never as it opens: it is here as
# the classic tick is, a read an open page makes by itself.
FRAME = (ACTIVITY, Read("/api/notifications", "limit=20"), Read("/api/meta"))

PAGES: dict[str, tuple[Read, ...]] = {
    "Proof Tonight": (*FRAME, TONIGHT, DAILY, ESTIMATES),   # the price beside Review on a page with none (issue 2019)
    "Proof Postings": (*FRAME, Read("/api/postings", f"{_LISTED}&sort=fit&dir=desc&page=1&size=100"), NIGHTLY, ESTIMATES),   # All; the price beside Review (issue 2066)
    "Proof Postings, Found for you": (*FRAME, Read("/api/postings", f"added_by=poller&{_LISTED}&sort=fit&dir=desc&page=1&size=100"),
                                      NIGHTLY, ESTIMATES),
    "Proof Postings, Added by you": (*FRAME, Read("/api/postings", f"added_by=you&{_LISTED}&sort=fit&dir=desc&page=1&size=50"),
                                     NIGHTLY, ESTIMATES),
    "Proof Postings, Stopped by rules": (*FRAME, Read("/api/gate-1"), NIGHTLY, ESTIMATES),
    "Proof Applications": (*FRAME, Read("/api/applications/page", "page=1&size=25&sort=sent&dir=desc")),   # issue 1817
    "Proof Insights, Funnel": (*FRAME, FUNNEL),
    "Proof Insights, By kind of role": (*FRAME, KINDS),
    "Proof Activity": (*FRAME, NIGHTLY, COSTS, DAILY),
    "Proof Notifications": FRAME,
    "Proof Notifications, one opened": (*FRAME, Read("/api/notifications/{notification_id}")),   # its row, or `?at=<id>` (issues 2073 and 2075)
    "Proof You": (*FRAME, Read("/api/you/profile"), Read("/api/answers"), Read("/api/you/facts")),
    "Proof Settings": (*FRAME, SETTINGS),
    "Proof Search": (TONIGHT, SETTINGS, Read("/api/search", "q=engineer")),
    "Proof Ask and Add": (ESTIMATES, ACTIVITY, SETTINGS),   # whether half price is on (issue 2079)
    "Proof Triage all": (Read("/api/triage-all", f"added_by=poller&{_LISTED}"),),   # the click's question, 1 s after a restart
    "Proof posting drawer": (POSTING, Read("/api/postings/{posting_id}/cost"), APPLICATION, ESTIMATES),
    "Proof workspace": (*FRAME, APPLICATION, Read("/api/applications/{application_id}/cost"), FIXES, JOB,
                        Read("/api/applications/{application_id}/live"), Read("/api/applications/{application_id}/compare"), ESTIMATES,
                        Read("/api/applications/page", "page=1&size=25&sort=sent&dir=desc&open={application_id}")),   # a turned down one's day and note
    "classic Pipeline": (ACTIVITY, STATS, Read("/api/alarms"), Read("/api/jobs", "state=needs_input"),
                         Read("/api/queue", f"{_LISTED}&sort=place&dir=asc&page=1&size=50"), COSTS, NIGHTLY, SETTINGS),
    "classic Pipeline, its tick": (ACTIVITY, STATS, NIGHTLY),
    "classic Postings": (Read("/api/postings", f"added_by=you&{_LISTED}&sort=added&dir=desc&page=1&size=50"),
                         Read("/api/postings", f"added_by=poller&{_LISTED}&sort=added&dir=desc&page=1&size=100")),
    "classic Triage all": (Read("/api/triage-all", f"added_by=poller&{_LISTED}"),),
    "classic Applications": (APPLICATIONS,),
    "classic Funnel": (FUNNEL,),
    "classic Stats": (KINDS,),
    "classic Settings": (SETTINGS,),
    "classic dialogs": (ESTIMATES, POSTING, JOB, FIXES, Read("/api/applications/{application_id}/form")),
}

_CONSOLE_FILES = "the console's own files, no read of the database"
_FASTAPI = "FastAPI's own page about the API, no read of the database"
_PDF = "a PDF file, asked for by itself"
_PICTURE = "a picture file, asked for by itself"

NOT_ON_OPEN: dict[str, str] = {
    "/": _CONSOLE_FILES,
    "/next": _CONSOLE_FILES,
    "/next/": _CONSOLE_FILES,
    "/next/{path:path}": _CONSOLE_FILES,
    "/openapi.json": _FASTAPI,
    "/docs": _FASTAPI,
    "/docs/oauth2-redirect": _FASTAPI,
    "/redoc": _FASTAPI,
    "/api/by-hand": "for scripts: no console page reads it since issue 496",
    "/api/companies/{company_id}/research": "one company's research, read by hand: neither console shows it",
    "/api/form-fields/yesterday": "the runner's morning report alone, and it writes the day's file (issue 1793)",
    "/api/ingest/check": "asked as he types a link into Add, never as Add opens",
    "/api/tailor-all": "asked as he presses Tailor selected for the rows he ticked, never as a page opens (issue 2078)",
    "/api/jobs/{job_id}/revised/resume": _PDF,
    "/api/applications/{application_id}/resume": _PDF,
    "/api/jobs/{job_id}/screenshot": _PICTURE,
    "/api/applications/{application_id}/screenshot": _PICTURE,
    "/api/applications/{application_id}/confirmation": "the saved confirmation page, a file opened in a tab of its own",
    "/api/applications/{application_id}/live/frame": "the live view's picture, asked again and again while a submit runs",
}


def at_start() -> list[Read]:
    """What the keeper asks as the API starts: each read of PAGES once, in the list's order, none with an id."""
    return [read for read in dict.fromkeys(r for reads in PAGES.values() for r in reads) if not read.has_id]


# Every route tried on an API that runs (issue 1914)

WITH_WORDS = ("/api/search", "/api/postings", "/api/tonight", "/api/applications/page", "/api/queue", "/api/triage-all")
NO_MATCH = "zqxjv wkqzy"                             # words no posting, company or note holds
ANSWER = 10                                          # seconds a read may take before it counts as no answer
LIMIT = 110                                          # seconds for all of them: under two minutes, with the last one's own
START = 300                                          # seconds an API may take to answer at all: a start runs its migrations
COPY_LIMIT = 600                                     # seconds the copy and its server's start may take
WARM = "x-jobagent-warm"                             # keeper.WARM_HEADER: nobody waits for these, so no slow line (§5)
SERVE_COPY = Path(__file__).resolve().parents[2] / "ui" / "scripts" / "serve_copy.py"
_ERROR = re.compile(r"^(?:\w+\.)*\w*(?:Error|Exception)\b.*", re.M)   # a traceback's last line


def fetch(url: str) -> tuple[int, bytes]:
    """One GET: (status, body). Raises OSError or HTTPException when nothing answers."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={WARM: "1"}), timeout=ANSWER) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:              # an answer too, whatever its status
        return e.code, e.read()


def first(value, key: str):
    """The first value under `key` that isn't empty, anywhere in a reply; None for none."""
    if isinstance(value, dict):
        if value.get(key):
            return value[key]
        value = list(value.values())
    if isinstance(value, list):
        return next((found for v in value if (found := first(v, key))), None)
    return None


def try_all(base: str, get=fetch, clock=time.monotonic) -> dict:
    """Every read of PAGES with no id asked once of the API at `base`, one after another; then each route of WITH_WORDS
    twice, with words that match nothing and with the name of a company listed; and last the reads with an id, about a
    posting, an application and a job the first ones listed. {"tried", "of", "failed": [{"url", "error"}]}: a status of
    500 or above, or no answer in ANSWER seconds, is a failure; `tried` is under `of` when LIMIT ran out first."""
    began, failed, replies, tried = clock(), [], {}, 0

    def ask(url: str) -> object:
        """The reply's JSON, or None: it failed, or holds none, or no time was left."""
        nonlocal tried
        asked = clock()
        if asked - began > LIMIT:
            return None
        tried += 1
        try:
            status, body = get(base + url)
            error = f"{status} {body[:200].decode(errors='replace')}".strip() if status >= 500 else None
        except (OSError, http.client.HTTPException) as e:
            status, body, error = 0, b"", f"no answer: {e or type(e).__name__}"
        if clock() - asked >= ANSWER:
            error = f"no answer in {ANSWER} s"
        if error:
            failed.append({"url": url, "error": error})
        try:
            return json.loads(body) if status == 200 else None
        except ValueError:
            return None
    reads = list(dict.fromkeys(read for page in PAGES.values() for read in page))
    plain = [read for read in reads if not read.has_id]
    for read in plain:
        reply = ask(read.url)
        if reply is not None:
            replies.setdefault(read.route, reply)
    postings = first(replies.get("/api/postings"), "rows")
    applications = replies.get("/api/applications/page") or {}
    ids = {"posting_id": first(postings, "id"), "job_id": first(list(replies.values()), "job_id"),
           "application_id": first([applications.get("sent"), applications.get("filled")], "id"),
           "notification_id": first(replies.get("/api/notifications"), "id")}
    company = first(postings, "company")             # none in an empty database: then the words that match nothing alone
    searches = [next((read for read in plain if read.route == route), Read(route)).searching(words)
                for route in WITH_WORDS for words in (NO_MATCH, company) if words]
    for read in searches:                            # before the ids: what LIMIT cuts off is never a search (issue 1932)
        ask(read.url)
    with_ids = [read for read in reads if read.has_id]
    for read in with_ids:
        ask(read.url_with(ids))
    return {"tried": tried, "of": len(plain) + len(with_ids) + len(searches), "failed": failed}


def try_at(base: str, get=fetch, clock=time.monotonic, sleep=time.sleep, ended=lambda: None) -> dict:
    """try_all once the API at `base` answers; one that never does in START seconds is the one failure, and so, at once,
    is one whose process `ended` gives the exit status of."""
    until = clock() + START
    while True:
        try:
            get(base + "/api/meta")
            return try_all(base, get, clock)
        except (OSError, http.client.HTTPException):
            status = ended()
            if status is not None or clock() >= until:
                error = f"the API didn't answer in {START} s" if status is None else \
                    f"the API ended before it answered, with exit {status}"
                return {"tried": 1, "of": 1, "failed": [{"url": "/api/meta", "error": error}]}
            sleep(2)


def errors_in(text: str, most: int = 3) -> list[str]:
    """The last lines of the tracebacks in a server's output, each once, the newest `most`."""
    return list(dict.fromkeys(line[:300] for line in _ERROR.findall(text)))[-most:]


def try_copy(source: Path) -> dict:
    """try_at on this checkout's create_app over a .backup copy of `source`, served by ui/scripts/serve_copy.py, which
    refuses to run with an API key in its environment and deletes the copy as it stops; with "errors", the last lines of
    the tracebacks it printed."""
    with tempfile.TemporaryFile("w+", errors="replace") as said:
        server = subprocess.Popen([sys.executable, str(SERVE_COPY), "--from", str(source)],
                                  stdout=subprocess.PIPE, stderr=said, text=True)
        late = threading.Timer(COPY_LIMIT, server.terminate)
        late.start()
        try:
            address = re.search(r"http://127\.0\.0\.1:\d+", server.stdout.readline())
            late.cancel()
            got = try_at(address[0], ended=server.poll) if address else None
        finally:
            late.cancel()
            server.terminate()                       # it deletes its copy
            try:
                server.wait(60)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
            server.stdout.close()
        said.seek(0)
        text = said.read()
    if got is None:
        raise SystemExit(f"the copy wasn't served: {text.strip()[-600:] or 'it said nothing'}")
    return {**got, "errors": errors_in(text)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ask every read of the consoles' pages, and say which failed.")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--at", help="the address of an API that runs")
    where.add_argument("--copy", type=Path, help="a database: this checkout's API over a .backup copy of it")
    args = parser.parse_args(argv)
    print(json.dumps(try_at(args.at.rstrip("/")) if args.at else try_copy(args.copy)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
