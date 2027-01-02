"""
The Eightfold career sites: a company's own search on its career site, read through the JSON API the search page
itself calls, and each job's details call for its description. Implements docs/architecture.md §2.3 (Search boards
and the Eightfold reader), with the search links of §2.2 and the link shapes of §5 (issue 373).

A search link is the page the user filtered, `https://{host}/careers?{query}`, kept as the user gave it (company.searches, §1).
Its filters become the API's query: every parameter but `pid` (the job the page had open), `start`, `num` and
`domain`, each `filter_*` value split at its commas into one parameter per value, as the page sends them. Two APIs
answer on these sites: PCSX (`/api/pcsx/search`, `/api/pcsx/position_details`) on most, and the older apply API
(`/api/apply/v2/jobs`) on a site where PCSX answers 403. The site's `domain`, which both require, is the link's own
`domain` parameter, else the one the site's page names. The JSON never leaves this module.

One search platform of `ats.PLATFORMS` (issue 390): its pace, its 429 handling and its nightly cap are the shared ones
of ats/sites.py, each request waiting until GAP seconds after the last one to the same site left.
"""

import html
import re
import sys
import time
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "eightfold"
HOST_SUFFIX = ".eightfold.ai"                        # a site on Eightfold's own host (§2.2, §5)
GAP = sites.GAP                                      # seconds between two requests to one site, at least (§2.3)
RETRY_AFTER = sites.RETRY_AFTER                      # seconds a 429 waits when it says nothing, as YC's (§2.3)
MAX_WAIT = sites.MAX_WAIT                            # a 429 asking a longer wait stops the read (§2.3)
MAX_PAGES = sites.MAX_PAGES                          # pages of one search read at most, a guard: 5,000 results (§2.3)
DESCRIPTIONS = sites.DESCRIPTIONS                    # descriptions fetched per company per night, at most (§2.3)
DROPPED = {"pid", "start", "num", "domain"}          # the link's parameters the search request leaves out or sets (§2.3)
JOB_PATH = re.compile(r"/careers/job/(\d+)/?", re.I)
SEARCH_PATH = re.compile(r"/careers/?", re.I)
SITE_DOMAIN = re.compile(r'"domain":\s*"([A-Za-z0-9.-]+)",\s*"configPath"')   # the site's own config on its page
MARK = re.compile(r"eightfold", re.I)
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped                              # a second 429 in a row, or a wait over MAX_WAIT (§2.3)
NotASite = sites.NotASite                            # a career page naming no Eightfold site (§2.2, §5)


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


def home(host: str) -> str:
    """The site's career page, which names its domain (§2.3)."""
    return f"https://{host}/careers"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/careers/job/{id}`."""
    return f"https://{host}/careers/job/{job_id}"


def _parts(url: str):
    try:
        parts = urlsplit(url.strip())
        return parts, (parts.hostname or "").lower()
    except ValueError:
        return None, ""


def recognized(url: str) -> bool:
    """A search link known from its host and query, with no fetch (§2.2): `/careers` on an `*.eightfold.ai` host, or
    on any host with a numeric `pid`, a `domain` or a `filter_*` parameter."""
    parts, host = _parts(url)
    if parts is None or not host or parts.scheme.lower() not in ("http", "https") or not SEARCH_PATH.fullmatch(parts.path):
        return False
    if host.endswith(HOST_SUFFIX):
        return True
    query = parse_qsl(parts.query, keep_blank_values=True)
    return any((k == "pid" and v.isascii() and v.isdigit()) or k == "domain" or k.startswith("filter_") for k, v in query)


def searchable(url: str) -> bool:
    """A link whose page discovery may read to recognize it (§2.2): `/careers` on any http(s) host."""
    parts, host = _parts(url)
    return parts is not None and bool(host) and parts.scheme.lower() in ("http", "https") \
        and SEARCH_PATH.fullmatch(parts.path) is not None


def site_domain(page: str) -> str | None:
    """The domain an Eightfold career site's page names for itself, or None when the page is no Eightfold site's (§2.2)."""
    text = html.unescape(page)
    found = SITE_DOMAIN.search(text)
    return found[1].lower() if found and MARK.search(text) else None


def host_of(link: str) -> str:
    return _parts(link)[1]


def job_ref(url: str) -> tuple[str, str] | None:
    """(host, job id) for a job link (§5): `/careers/job/{id}` on any host, or `/careers?pid={id}` with or without the
    rest of its query; None for anything else."""
    parts, host = _parts(url)
    if parts is None or not host:
        return None
    if found := JOB_PATH.fullmatch(parts.path):
        return host, found[1]
    if SEARCH_PATH.fullmatch(parts.path):
        pid = dict(parse_qsl(parts.query, keep_blank_values=True)).get("pid", "")
        if pid.isascii() and pid.isdigit():
            return host, pid
    return None


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the host and the filters, in any order, `pid` and `start` aside."""
    parts, host = _parts(link)
    return host, tuple(sorted(filters(link))), (parts.path.rstrip("/").lower() if parts else "")


def filters(link: str) -> list[tuple[str, str]]:
    """The search request's parameters from the user's link (§2.3): each as given but `pid`, `start`, `num` and `domain`, and
    each `filter_*` value split at its commas, one parameter per value, as the search page sends them."""
    out = []
    for key, value in parse_qsl(_parts(link)[0].query, keep_blank_values=True):
        if key in DROPPED:
            continue
        if key.startswith("filter_"):
            out += [(key, v) for v in value.split(",") if v != ""]
        else:
            out.append((key, value))
    return out


def fetch(client: httpx.Client, url: str, params: list | None = None, *, limit: int = ats.BOARD_LIMIT) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], limit=limit)


_json = sites.as_json


class Site:
    """One career site as one read finds it: its host, its domain and which API answers there (§2.3)."""

    def __init__(self, host: str, domain: str, api: str = "pcsx"):
        self.host, self.domain, self.api = host, domain, api


def site(client: httpx.Client, link: str) -> Site:
    """The site a link is on: its domain from the link's `domain`, else from the site's page (one request). A page that
    names no Eightfold domain raises BoardError (§2.3)."""
    host = host_of(link)
    given = dict(parse_qsl(_parts(link)[0].query, keep_blank_values=True)).get("domain", "").strip().lower()
    if given:
        return Site(host, given)
    status, body = fetch(client, home(host), limit=ats.PAGE_LIMIT)
    if status != 200:
        raise ats.BoardError(f"career page: HTTP {status}", answered=True, status=status)
    domain = site_domain(body.decode("utf-8", errors="replace"))
    if domain is None:
        raise NotASite()
    return Site(host, domain)


def _remote(value) -> bool | None:
    """The explicit work-location field (§2.3): `remote…` true, `onsite`, `office` or `hybrid` false, else None."""
    if not isinstance(value, str):
        return None
    value = value.lower()
    return True if value.startswith("remote") else False if value in ("onsite", "office", "hybrid") else None


def _job_id(job: dict) -> str:
    found = job["id"]
    if isinstance(found, bool) or not isinstance(found, (int, str)) or not str(found).isdigit():
        raise ValueError(f"position id {found!r}")
    return str(found)


def _location(job: dict, notes: list) -> str | None:
    """Every location the job lists, in its order, joined by "; ", so gate 1 reads them all; else its one location."""
    found = job.get("locations")
    if isinstance(found, list) and found and all(isinstance(x, str) for x in found):
        return "; ".join(x.strip() for x in found if x.strip()) or None
    return ats.optional(job.get("location"), str, "location", notes)


def _one(job: dict, host: str, notes: list) -> dict:
    """A listed job in the canonical shape, jd None until its details are read, and `posted`, when it was posted, for
    the order descriptions are fetched in (§2.3)."""
    ats.required(job, dict, "position")
    posted = next((v for v in (job.get("postedTs"), job.get("t_create"), job.get("creationTs"))
                   if isinstance(v, (int, float)) and not isinstance(v, bool)), 0)
    return {"title": ats.required(job["name"], str, "name"), "location": _location(job, notes),
            "url": posting_url(host, _job_id(job)), "jd": None,
            "remote": _remote(job.get("workLocationOption", job.get("work_location_option"))),
            "jd_html": None, "posted": posted}


def _positions(data, api: str) -> tuple[list, int | None]:
    if api == "pcsx":
        data = ats.required(data, dict, "reply")["data"]
    found = ats.required(ats.required(data, dict, "data")["positions"], list, "positions")
    count = data.get("count")
    return found, count if isinstance(count, int) and not isinstance(count, bool) else None


def _page(client: httpx.Client, where: Site, query: list, start: int) -> tuple[list, int | None]:
    """One page of a search, from `start`. On a site whose PCSX answers 403, the apply API, and the site remembers it."""
    if where.api == "pcsx":
        status, body = fetch(client, f"https://{where.host}/api/pcsx/search",
                             [("domain", where.domain), *query, ("start", str(start))])
        if status == 403 and start == 0:
            where.api = "apply"
        else:
            try:
                return _positions(_json(status, body, "search"), "pcsx")
            except ats.PARSE_ERRORS as e:
                raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    status, body = fetch(client, f"https://{where.host}/api/apply/v2/jobs",
                         [("domain", where.domain), *query, ("start", str(start)), ("num", "10")])
    try:
        return _positions(_json(status, body, "search"), "apply")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from start 0 (§2.3): {postings, errors, complete, pages}. The
    reading ends at a page with no result, one shorter than the first, one adding no job not already read, or, where
    the API gives a count, once the count is read; `complete` is False only when MAX_PAGES ended it. A page that fails
    raises BoardError, Stopped on a second 429; a result that won't parse is listed in errors, still on the site."""
    where = where or site(client, link)
    query = filters(link)
    postings, errors, seen, start, size, pages = [], [], set(), 0, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": postings, "errors": errors, "complete": False, "pages": pages}
        found, count = _page(client, where, query, start)
        pages += 1
        fresh = 0
        for job in found:
            notes = []
            try:
                p = _one(job, where.host, notes)
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.host, _job_id(job))
                except ats.PARSE_ERRORS:
                    url = None
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                fresh += url is not None and url not in seen
                if url:
                    seen.add(url)
                continue
            if not p["title"].strip():
                errors.append({"url": p["url"], "error": "ValueError: name: empty"})
            elif p["url"] not in seen:
                postings.append(p)
            fresh += p["url"] not in seen
            seen.add(p["url"])
            errors += [{"url": p["url"], "error": note} for note in notes]
        size = size or len(found)
        start += len(found)
        if (not found or not fresh or len(found) < size
                or (where.api == "pcsx" and count is not None and start >= count)):
            return {"postings": postings, "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> tuple[dict, str]:
    """One job's details call: (the job as the site gives it, its description). A 404 raises BoardError with status
    404; a reply with no description, or any failure, BoardError (§2.3)."""
    if where.api == "pcsx":
        status, body = fetch(client, f"https://{where.host}/api/pcsx/position_details",
                             [("position_id", job_id), ("domain", where.domain), ("hl", "en")])
        if status == 403:
            where.api = "apply"
    if where.api == "apply":
        status, body = fetch(client, f"https://{where.host}/api/apply/v2/jobs/{job_id}", [("domain", where.domain)])
    data = _json(status, body, "job details")
    try:
        found = ats.required(data["data"] if where.api == "pcsx" else data, dict, "job")
        description = ats.required(found.get("jobDescription", found.get("job_description")), str, "description")
        if not description.strip():
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return found, description


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description from its details call: (jd, jd_html), as text and as the site gives it (§2.3)."""
    _, description = _details(client, where, job_id)
    return ats.html_to_text(description), description


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read from its details call alone, in the canonical shape with its description: a link added (§5)."""
    found, description = _details(client, where, job_id)
    try:
        posting = _one(found, where.host, [])
        if not posting["title"].strip():
            raise ValueError("name: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    if posting["url"] != posting_url(where.host, job_id):
        raise ats.BoardError(f"job details: answered for another job, {posting['url']}", answered=True)
    posting.pop("posted")
    return {**posting, "jd": ats.html_to_text(description), "jd_html": description}
