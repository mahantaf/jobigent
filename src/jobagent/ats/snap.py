"""
Snap's career site, careers.snap.com: the user's search read from the JSON its search page calls, `GET
https://careers.snap.com/api/jobs` with the user's filters, and a new job's description from its details call, `GET
/api/job_details?id={id}`. Implements docs/architecture.md §2.3 (Search boards, The Snap reader), with the search links
of §2.2 and the link shapes of §5 (issue 416).

A search link is the jobs page the user filtered, `https://careers.snap.com/jobs?role=Engineering&role=Research&type=Regular`,
kept as the user gave it (company.searches, §1). Recorded on Nov 23 from the user's link and the page's script, the page asks
`/api/jobs` with the link's `location`, `role`, `team` and `type`, each value its own parameter, and `q`, its search
words (its server renders the first answer into the page, and the browser asks again on each change); the reply is
every job the filters keep, all at once, in an Elasticsearch reply's shape, `{"body": [{"_source": {..}}], "aggs"}`:
one page, the last. A job carries its id, title, offices, role and type, never its description: a job new to the
pipeline whose title and location pass gate 1 gets it from its details call, `jobDescription`. A job's page is
`https://careers.snap.com/job?id={id}`, the link the page lists it under. The jobs are Snap's Workday requisitions
(`absolute_url` on wd1.myworkdaysite.com), but the page never asks Workday's search. The JSON never leaves this module;
the pace is ats/sites.py's.
"""

import re
import sys
import time
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "snap"
HOST = "careers.snap.com"                            # the site's host, its ats_slug (§2.3)
SEARCH = f"https://{HOST}/api/jobs"                  # the search its page calls (§2.3)
DETAILS = f"https://{HOST}/api/job_details"          # one job's details, `id` naming it (§2.3)
FILTERS = ("location", "role", "team", "type")       # the filters its page sends, in its order (§2.3)
TEXT = "q"                                           # the link's search words (§2.3)
JOB_KEY = "id"                                       # the query naming a job on /job (§5)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LOCALE = r"(?:/[a-z]{2}-[a-z]{2})?"                  # a locale before the path, `/en-US` (§2.2)
SEARCH_PATH = re.compile(LOCALE + r"/jobs/?", re.I)
JOB_PATH = re.compile(LOCALE + r"/job/?", re.I)
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


# ------------------------------------------------------------- links (§2.2, §5)

def _parts(url: str):
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host != HOST:
        return None
    return parts


def _query(link: str) -> list[tuple[str, str]]:
    try:
        return parse_qsl(urlsplit(link.strip()).query, keep_blank_values=True)
    except ValueError:
        return []


def recognized(url: str) -> bool:
    """A search link (§2.2): `/jobs` on careers.snap.com, under a locale or not, with any query."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, job id) for a job's page (§5): `/job?id={id}`, under a locale or not, with any other query, the id as
    written (`R0047179`); None for anything else."""
    parts = _parts(url)
    if parts is None or JOB_PATH.fullmatch(parts.path) is None:
        return None
    found = dict(_query(url)).get(JOB_KEY, "").strip()
    return (HOST, found) if JOB_ID.fullmatch(found) else None


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{HOST}/jobs"


def posting_url(host: str, job_id) -> str:
    """A job's canonical URL (§2.3, §5): `https://careers.snap.com/job?id={id}`, the link its page lists it under."""
    return f"https://{HOST}/job?{JOB_KEY}={job_id}"


def filters(link: str) -> tuple[str, dict[str, list[str]]]:
    """The user's link as the page asks it (§2.3): (its `q`, and each filter the page sends, its values in order, each once).
    Every other parameter is none of them."""
    text, asked = "", {}
    for key, value in _query(link):
        if key == TEXT:
            text = text or value.strip()
        elif key in FILTERS and (value := value.strip()) and value not in asked.setdefault(key, []):
            asked[key].append(value)
    return text, {k: asked[k] for k in FILTERS if asked.get(k)}


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site, the search words and the filters, in any order."""
    text, asked = filters(link)
    return HOST, text, tuple(sorted((k, tuple(sorted(v))) for k, v in asked.items()))


def params(link: str) -> list[tuple[str, str]]:
    """The search's query as the page sends it (§2.3): each filter's values, one parameter each, then `q`."""
    text, asked = filters(link)
    return [(k, v) for k, values in asked.items() for v in values] + ([(TEXT, text)] if text else [])


# ------------------------------------------------------------- the search (§2.3)

class Site:
    """The site as one read finds it (§2.3): its host."""

    def __init__(self, host: str = HOST):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def _hits(client: httpx.Client, link: str) -> list:
    data = sites.as_json(*fetch(client, SEARCH, params(link)), "search")
    try:
        return ats.required(ats.required(data, dict, "reply")["body"], list, "body")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def _source(hit) -> dict:
    return ats.required(ats.required(hit, dict, "hit").get("_source"), dict, "_source")


def job_id(job: dict) -> str:
    """A job's id (`R0047179`) (§2.3)."""
    found = ats.required(job.get("id"), str, "id").strip()
    if not JOB_ID.fullmatch(found):
        raise ValueError(f"id {found!r}")
    return found


def _location(job: dict) -> str | None:
    """Every location it lists (§2.3): each of its `offices`' `location` (`Los Angeles, California`), joined with `; `,
    each once; else its `primary_location`."""
    offices = job.get("offices") if isinstance(job.get("offices"), list) else []
    names = [o["location"].strip() for o in offices
             if isinstance(o, dict) and isinstance(o.get("location"), str) and o["location"].strip()]
    if not names and isinstance(job.get("primary_location"), str) and job["primary_location"].strip():
        names = [job["primary_location"].strip()]
    return "; ".join(dict.fromkeys(names)) or None


def _one(job: dict) -> dict:
    """A job in the canonical shape (§2.3): no description, which its details call carries; `remote` None, since no
    field says it; `posted` 0, since the list names no date: its jobs keep the site's order."""
    found = job_id(job)
    title = ats.required(job.get("title"), str, "title").strip()
    if not title:
        raise ValueError("title: empty")
    return {"title": title, "location": _location(job), "url": posting_url(HOST, found), "jd": None, "remote": None,
            "jd_html": None, "posted": 0}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every job of one search, from its one reply (§2.3): {postings, errors, complete, pages}; the one page is the
    last. A reply that fails raises BoardError, Stopped on a second 429; a job that won't parse is listed in errors,
    still on the site; a job listed twice is one posting."""
    jobs, errors = {}, []
    for hit in _hits(client, link):
        try:
            p = _one(_source(hit))
        except ats.PARSE_ERRORS as e:
            try:
                url = posting_url(HOST, job_id(_source(hit)))
            except ats.PARSE_ERRORS:
                url = None
            if url not in jobs:
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
            continue
        jobs.setdefault(p["url"], p)
    return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": 1}


def _details(client: httpx.Client, wanted: str) -> dict:
    """A job's details (§2.3, §5); one the site doesn't have answers 404, BoardError with status 404."""
    if not JOB_ID.fullmatch(str(wanted)):
        raise ats.BoardError(f"job details: no job {wanted!r}", answered=True, status=404)
    data = sites.as_json(*fetch(client, DETAILS, [(JOB_KEY, str(wanted))]), "job details")
    try:
        return ats.required(ats.required(data, dict, "reply")["body"], dict, "body")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def _described(details: dict) -> tuple[str, str]:
    markup = ats.html_or_none(details.get("jobDescription"))
    if markup is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(markup), markup


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its details call's `jobDescription`: (jd, jd_html) (§2.3)."""
    return _described(_details(client, job_id))


def job(client: httpx.Client, where: Site, wanted: str) -> dict:
    """One job read alone from its details call, a link added (§5): its title and offices as the search lists them,
    from the same record, with its description. A job the site doesn't have raises BoardError with status 404."""
    details = _details(client, wanted)
    try:
        posting = _one(details)
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting["jd"], posting["jd_html"] = _described(details)
    posting.pop("posted")
    return posting
