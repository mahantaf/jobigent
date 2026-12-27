"""
Every GET a console page asks when it opens, in one list (docs/architecture.md §5, The time budget; issue 1818).

`PAGES` names each page of both consoles, Proof's first, with its reads and the query each one sends, as
static/console.html's render functions and tick and ui/src's pages send them with nothing filtered or remembered.
`NOT_ON_OPEN` names every other GET route of the API, each with why no page opens with it. The keeper asks the first list
once as the API starts (keeper.warm), and tests/test_page_reads.py fails on a GET route, a query of Proof's or a read of
the classic console that is in neither. A route with an id is listed by its template: `Read.url` fills the id with
SAMPLE_ID, and the keeper leaves it out.
"""

import re
from typing import NamedTuple

SAMPLE_ID = 1
_ID = re.compile(r"\{\w+\}")


class Read(NamedTuple):
    route: str                                       # the route's template, as create_app names it
    query: str = ""

    @property
    def has_id(self) -> bool:
        return _ID.search(self.route) is not None

    @property
    def url(self) -> str:
        """The path and query a page asks, an id in it SAMPLE_ID."""
        return _ID.sub(str(SAMPLE_ID), self.route) + (f"?{self.query}" if self.query else "")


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
    "Proof Tonight": (*FRAME, TONIGHT, DAILY),
    "Proof Postings": (*FRAME, Read("/api/postings", f"added_by=poller&{_LISTED}&sort=fit&dir=desc&page=1&size=100"), TONIGHT),
    "Proof Postings, Added by you": (*FRAME, Read("/api/postings", f"added_by=you&{_LISTED}&sort=fit&dir=desc&page=1&size=50"),
                                     TONIGHT),
    "Proof Postings, Stopped by rules": (*FRAME, Read("/api/gate-1"), TONIGHT),
    "Proof Applications": (*FRAME, Read("/api/applications/page", "page=1&size=25&sort=sent&dir=desc")),   # issue 1817
    "Proof Insights, Funnel": (*FRAME, FUNNEL),
    "Proof Insights, By kind of role": (*FRAME, KINDS),
    "Proof Activity": (*FRAME, NIGHTLY, COSTS, DAILY),
    "Proof Notifications": FRAME,
    "Proof You": (*FRAME, Read("/api/you/profile"), Read("/api/answers"), Read("/api/you/facts")),
    "Proof Settings": (*FRAME, SETTINGS),
    "Proof Search": (TONIGHT, Read("/api/search", "q=engineer")),
    "Proof Ask and Add": (ESTIMATES, ACTIVITY),
    "Proof Triage all": (Read("/api/triage-all", f"added_by=poller&{_LISTED}"),),   # the click's question, 1 s after a restart
    "Proof posting drawer": (POSTING, Read("/api/postings/{posting_id}/cost"), APPLICATION),
    "Proof workspace": (*FRAME, APPLICATION, Read("/api/applications/{application_id}/cost"), FIXES, JOB,
                        Read("/api/applications/{application_id}/live"), Read("/api/applications/{application_id}/compare")),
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
