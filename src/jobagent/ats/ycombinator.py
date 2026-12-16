"""
The ycombinator board: a YC company's own jobs page on ycombinator.com, read as its board, and each job's own page for
its description. Implements docs/architecture.md §2.3 (The ycombinator board), with its links in §2.2 and §5.

YC's pages carry their data as JSON in the page's `data-page` attribute; that JSON never leaves this module. Every
request to ycombinator.com, from the whole process, waits for the pace (one every GAP seconds), and only the two
page kinds are ever asked for: a company's jobs page and one job's page.
"""

import email.utils
import json
import re
import threading
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from jobagent import ats

HOSTS = ("www.ycombinator.com", "ycombinator.com")
BOARD = "https://www.ycombinator.com/companies/{slug}/jobs"
GAP = 4.0                                            # seconds between two requests to ycombinator.com, at least (§2.3)
RETRY_AFTER = 600                                    # seconds a 429 waits when it says nothing (§2.3)
SLUG = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
JOB = r"[A-Za-z0-9][A-Za-z0-9_.-]*"                  # a job's segment: its id, a hyphen, its title's words
PAGES = re.compile(rf"/companies/{SLUG}/jobs(?:/{JOB})?/?")   # the only two page kinds ever read (§2.3)
clock = time.monotonic                               # tests replace both
sleep = time.sleep

_lock = threading.Lock()
_last: float | None = None                           # when the last request to ycombinator.com left
_limited = False                                     # the last answer from ycombinator.com was a 429
_until: float | None = None                          # no YC request is sent before this (ycombinator.clock): a 429's wait


class Limited(Exception):
    """A 429: every YC fetch waits `retry_after` seconds, then goes on (§2.3)."""

    def __init__(self, retry_after: float):
        super().__init__(f"HTTP 429: retry after {retry_after:g}s")
        self.retry_after = retry_after


class Blocked(Exception):
    """A second 429 in a row, or a 403: every YC fetch stops until the next poll (§2.3)."""

    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status, self.why = status, why

    def stop(self) -> dict:
        """The stop a job's result keeps, which db.yc_stopped reads."""
        return {"status": self.status, "why": self.why}


class Refused(Exception):
    """A request to ycombinator.com for a page that is neither kind (§2.3): never sent."""


def is_yc(url: str) -> bool:
    try:
        return (urlsplit(url.strip()).hostname or "").lower() in HOSTS
    except ValueError:
        return False


def allowed(url: httpx.URL | str) -> bool:
    """A company's jobs page or one job's page, with no query (robots.txt disallows company URLs with one)."""
    url = httpx.URL(str(url))
    return url.host.lower() in HOSTS and not url.query and PAGES.fullmatch(url.path) is not None


def pace(request: httpx.Request) -> None:
    """Every request ats.client sends: one to ycombinator.com waits until GAP seconds after the last one, from the
    whole process, redirects included; a page of neither kind is refused (§2.3)."""
    global _last
    if request.url.host.lower() not in HOSTS:
        return
    if not allowed(request.url):
        raise Refused(f"not a YC jobs page or job page: {request.url}")
    with _lock:
        if _last is not None and (wait := _last + GAP - clock()) > 0:
            sleep(wait)
        _last = clock()


def reset() -> None:
    """Forget the pace and the last 429 (tests)."""
    global _last, _limited, _until
    _last, _limited, _until = None, False, None


def posting_url(slug: str, job_id) -> str:
    return f"{BOARD.format(slug=slug)}/{job_id}"


def _retry_after(response: httpx.Response) -> float:
    """Retry-After in seconds or as an HTTP date; RETRY_AFTER when absent or unreadable (§2.3)."""
    said = (response.headers.get("retry-after") or "").strip()
    if said.isdigit():
        return float(said)
    try:
        when = email.utils.parsedate_to_datetime(said)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError, IndexError):
        return float(RETRY_AFTER)


def fetch(client: httpx.Client, url: str) -> bytes:
    """One YC page's body. A 429 raises Limited, a second in a row or a 403 Blocked; any other failure BoardError, as a
    board's would (§2.3), a redirect to a page of neither kind (Refused) included, so one page never fails a batch. While a 429's Retry-After runs, nothing is sent: every fetch in the process raises Limited with
    the time left, whichever job asks (db.yc_limited carries the wait across a restart)."""
    global _limited, _until
    if _until is not None and (left := _until - clock()) > 0:
        raise Limited(left)
    try:
        response, body = ats.get(client, url, limit=ats.PAGE_LIMIT)
    except ats.Overrun as e:
        raise ats.BoardError(str(e), answered=True) from e
    except Refused as e:                             # a redirect to a page of neither kind: this page fails, no other (issue 280)
        raise ats.BoardError(str(e), answered=True) from e
    except httpx.TooManyRedirects as e:
        raise ats.BoardError(f"{type(e).__name__}: {e}", answered=True) from e
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise ats.BoardError(f"{type(e).__name__}: {e}", answered=False) from e
    status = response.status_code
    if status == 429:
        if _limited:
            _limited = False
            raise Blocked(429, "YC answered 429 (too many requests) twice in a row")
        _limited = True
        wait = _retry_after(response)
        _until = clock() + wait
        raise Limited(wait)
    _limited = False
    if status == 403:
        raise Blocked(403, "YC answered 403 (forbidden)")
    if status != 200:
        raise ats.BoardError(f"HTTP {status}", answered=True, status=status)
    return body


class _Data(HTMLParser):
    """The first data-page attribute's value, its entities undone."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = None

    def handle_starttag(self, tag, attrs):
        if self.found is None:
            for name, value in attrs:
                if name == "data-page" and value:
                    self.found = value
                    return


def _props(body: bytes) -> dict:
    parser = _Data()
    parser.feed(body.decode("utf-8", errors="replace"))
    if parser.found is None:
        raise ValueError("no data-page on the page")
    props = json.loads(parser.found)["props"]
    if not isinstance(props, dict):
        raise TypeError("props: expected dict")
    return props


MARKS = re.compile(r"\*\*|__|^#{1,6}[ \t]+", re.M)   # Markdown's bold and headings, which a page shows as type


def text(description: str) -> str:
    """A YC description, Markdown with HTML entities and now and then a tag, as plain text: the HTML read as §2.3
    reads any, then the bold and heading marks dropped, so `**U.S.** Person` reads whole."""
    return ats.clean(MARKS.sub("", ats.html_to_text(description)))


def _job_id(job: dict, slug: str) -> str:
    """The job's segment of its page's path, `{id}-{title words}`, as the board lists it (§2.3)."""
    path = ats.required(job["url"], str, "url").split("?")[0].rstrip("/")
    head, _, segment = path.rpartition("/")
    if not re.fullmatch(rf"/companies/{SLUG}/jobs", head) or not re.fullmatch(JOB, segment):
        raise ValueError(f"url: not a YC job page: {path!r}")
    return segment


def _one(job: dict, slug: str, notes: list) -> dict:
    """A listed job in the canonical shape. Its jd is the listing's own description when it carries one, else None
    until its page is read (describe). YC gives no remote field, so remote is None (§2.3)."""
    ats.required(job, dict, "job")
    description = job.get("description")
    has = isinstance(description, str) and description.strip()
    return {"title": ats.required(job["title"], str, "title"),
            "location": ats.optional(job.get("location"), str, "location", notes),
            "url": posting_url(slug, _job_id(job, slug)),
            "jd": text(description) if has else None,
            "remote": None, "jd_html": description if has else None}


def parse(body: bytes, slug: str) -> tuple[list[dict], list[dict]]:
    """A company's jobs page: every job it lists, and the ones that won't parse as {url, error} (§2.3)."""
    jobs = _props(body)["jobPostings"]
    if not isinstance(jobs, list):
        raise TypeError(f"jobPostings: expected list, got {type(jobs).__name__}")
    postings, errors = [], []
    for job in jobs:
        notes = []
        try:
            posting = _one(job, slug, notes)
            if not posting["title"].strip():
                raise ValueError("title: empty")
            postings.append(posting)
            errors += [{"url": posting["url"], "error": note} for note in notes]
        except ats.PARSE_ERRORS as e:
            try:
                url = posting_url(slug, _job_id(job, slug))
            except ats.PARSE_ERRORS:
                url = None
            errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
    return postings, errors


def listings(slug: str, *, client: httpx.Client) -> tuple[list[dict], list[dict]]:
    """A company's jobs page, its jobs in the canonical shape (jd None where the page carries none) and the ones that
    won't parse. Raises BoardError for a failed page, a 404 (a wrong slug) included, Limited and Blocked (§2.3)."""
    postings, errors, _ = board(slug, client=client)
    return postings, errors


def board(slug: str, *, client: httpx.Client) -> tuple[list[dict], list[dict], dict]:
    """listings, and the company block the same page carries (about), with no other request (§2.3; §2.6, The form
    questions: company research, issue 710)."""
    body = fetch(client, BOARD.format(slug=slug))
    try:
        postings, errors = parse(body, slug)
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"unexpected response: {type(e).__name__}: {e}", answered=True) from e
    try:
        block = about(_props(body))
    except ats.PARSE_ERRORS:
        block = {}
    return postings, errors, block


ABOUT = {"site": "website", "one_liner": "one_liner", "description": "long_description"}   # canonical key -> YC's


def about(props: dict) -> dict:
    """The company block of a jobs page's data in canonical keys, {site, one_liner, description}, each a non-blank
    string or left out; {} for a page with none. YC's hiring text and team size are never kept: they describe the
    workplace, which this block never speaks for (§2.6, issue 710)."""
    company = props.get("company")
    if not isinstance(company, dict):
        return {}
    out = {}
    for key, theirs in ABOUT.items():
        value = company.get(theirs)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()
    if "site" in out and urlsplit(out["site"]).scheme not in ("http", "https"):
        del out["site"]
    return out


def describe(url: str, *, client: httpx.Client) -> tuple[str, str]:
    """One job's page: (jd, jd_html), its description as text and as the page gives it. A page with no description
    raises BoardError, as does any failure; Limited and Blocked as in fetch (§2.3)."""
    body = fetch(client, url)
    try:
        description = ats.required(_props(body)["job"]["description"], str, "description")
        if not description.strip():
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return text(description), description
