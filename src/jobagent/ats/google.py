"""
Google's career site: the user's search on it read from the data its results page carries, page by page to its end.
Implements docs/architecture.md §2.3 (Search boards, The Google reader), with the search links of §2.2 and the link
shapes of §5 (issue 391).

A search link is the results page the user filtered, `https://www.google.com/about/careers/applications/jobs/results/?{query}`
(or on `google.com`), kept as the user gave it (company.searches, §1). Recorded in Playwright on Nov 22, the page calls no
JSON of its own: the server renders it with its results in the page, in `AF_initDataCallback` blocks, `ds:1`
`[jobs, null, total, page size]`, 20 a page, and the next page is the same link with `page=N`. So the reader fetches
the results page itself, the user's query kept whole but `page`, which it sets, and reads `ds:1`. Each result carries its
description, its qualifications and its responsibilities, so no job page is fetched for a listed job; a job's own
page, `.../jobs/results/{id}`, carries the job alone in `ds:0`, `[job]` (`[]` for an id the site doesn't have), which is how a
job link added is read. The page's data never leaves this module; the pace is ats/sites.py's.
"""

import json
import re
import sys
import time
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "google"
HOST = "www.google.com"                              # the site's host, its ats_slug (§2.3)
HOSTS = {"www.google.com", "google.com"}             # the hosts its search links come on (§2.2)
OLD_HOSTS = {"careers.google.com"}                   # its old job links, which redirect to the new ones (§5)
RESULTS = "/about/careers/applications/jobs/results/"
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
DROPPED = {"page"}                                   # the link's parameter the reader sets (§2.3)
LANGUAGE = {"hl"}                                    # the page's language: sent as given, but no other search (issue 640)
SEARCH_PATH = re.compile(r"/about/careers/applications/jobs/results/?", re.I)
JOB_PATH = re.compile(r"/about/careers/applications/jobs/results/(\d+)(?:-[^/]*)?/?", re.I)
OLD_JOB_PATH = re.compile(r"/jobs/results/(\d+)(?:-[^/]*)?/?", re.I)
CALLBACK = re.compile(r"AF_initDataCallback\(\{\s*key:\s*'(ds:\d+)'.*?\bdata:", re.S)
DECODER = json.JSONDecoder()
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped

# A result is a list; these are the places in it the reader reads, as recorded (§2.3, The Google reader).
ID, TITLE, RESPONSIBILITIES, QUALIFICATIONS, LOCATIONS, ABOUT, CREATED, PUBLISHED, REMOTE = 0, 1, 3, 4, 9, 10, 12, 13, 16
NOTES = (15, 18)                                     # the notes the job's page shows above its qualifications


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


def _parts(url: str, hosts=HOSTS):
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host not in hosts:
        return None
    return parts


def recognized(url: str) -> bool:
    """A search link (§2.2): `/about/careers/applications/jobs/results/` on www.google.com or google.com."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(host, job id) for a job link (§5): `/about/careers/applications/jobs/results/{id}`, with or without the title
    after the id, on www.google.com or google.com, or an old `careers.google.com/jobs/results/{id}`; the host always
    www.google.com; None for anything else."""
    parts = _parts(url)
    found = JOB_PATH.fullmatch(parts.path) if parts is not None else None
    if found is None and (old := _parts(url, OLD_HOSTS)) is not None:
        found = OLD_JOB_PATH.fullmatch(old.path)
    return (HOST, found[1]) if found is not None else None


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{host}{RESULTS}"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://www.google.com/about/careers/applications/jobs/results/{id}`."""
    return f"https://{host}{RESULTS}{job_id}"


def filters(link: str) -> list[tuple[str, str]]:
    """The search's parameters from the user's link, every one kept but `page` (§2.3)."""
    parts = _parts(link)
    return [(k, v) for k, v in parse_qsl(parts.query if parts else "", keep_blank_values=True) if k not in DROPPED]


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the filters, in any order, `page` and `hl` aside (`hl`, the page's
    language, is still sent: filters keeps it)."""
    return HOST, tuple(sorted(f for f in filters(link) if f[0] not in LANGUAGE))


class Site:
    """The site as one read finds it (§2.3): its host. Reading it needs nothing from its page."""

    def __init__(self, host: str = HOST):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__])


def blocks(page: str) -> dict:
    """The page's data, each `AF_initDataCallback` block's `data` by its key (`ds:0`, `ds:1`); a block that won't
    parse is left out (§2.3)."""
    out = {}
    for found in CALLBACK.finditer(page):
        try:
            out[found[1]], _ = DECODER.raw_decode(page, found.end())
        except ValueError:
            continue
    return out


def _page(status: int, body: bytes, what: str, key: str):
    """A 200's `key` block; any other status, or a page without it, raises BoardError (§2.3)."""
    if status != 200:
        raise ats.BoardError(f"{what}: HTTP {status}", answered=True, status=status)
    found = blocks(body.decode("utf-8", errors="replace"))
    if key not in found:
        raise ats.BoardError(f"{what}: unexpected response: no {key} data on the page", answered=True)
    return found[key]


def _job_id(job: list) -> str:
    found = job[ID]
    if not isinstance(found, str) or not found.isascii() or not found.isdigit():
        raise ValueError(f"job id {found!r}")
    return found


def _html(job: list, at: int) -> str:
    """A text field, `[null, "<html>"]`; "" when it holds none."""
    value = job[at] if len(job) > at else None
    text = value[1] if isinstance(value, list) and len(value) > 1 else None
    return text if isinstance(text, str) and text.strip() else ""


def _location(job: list, notes: list) -> str | None:
    """Every location the job lists, its name as the page shows it ("Mountain View, CA, USA"), in its order, joined by
    "; ", so gate 1 reads them all; None when it lists none."""
    found = job[LOCATIONS]
    if found is not None and not isinstance(found, list):
        notes.append(f"locations: expected list, got {type(found).__name__}; set to None")
        return None
    names = [p[0].strip() for p in found or [] if isinstance(p, list) and p and isinstance(p[0], str) and p[0].strip()]
    return "; ".join(dict.fromkeys(names)) or None


def _remote(job: list) -> bool | None:
    """True when the job is marked remote eligible, the page's "Remote eligible" (§2.3); else None, since a job not so
    marked says nothing about where it is done."""
    return True if len(job) > REMOTE and job[REMOTE] == 1 else None


def _posted(job: list) -> float:
    for at in (PUBLISHED, CREATED):
        value = job[at] if len(job) > at else None
        if isinstance(value, list) and value and isinstance(value[0], int) and not isinstance(value[0], bool):
            return float(value[0])
    return 0


def _described(job: list) -> str | None:
    """The job's description as one HTML text, in the order its page shows it: its notes, its qualifications (which
    carry their own headings), About the job, then Responsibilities; None when it carries no description (§2.3)."""
    about, qualifications, responsibilities = _html(job, ABOUT), _html(job, QUALIFICATIONS), _html(job, RESPONSIBILITIES)
    if not (about or qualifications or responsibilities):
        return None
    out = [_html(job, at) for at in NOTES if _html(job, at)] + ([qualifications] if qualifications else [])
    out += [f"<h3>About the job</h3>{about}"] if about else []
    out += [f"<h3>Responsibilities</h3>{responsibilities}"] if responsibilities else []
    return "".join(f"<div>{part}</div>" for part in out)


def _one(job: list, host: str, notes: list) -> dict:
    """A listed job in the canonical shape, its description its jd when it carries one, and `posted`, when it was
    published, for the order descriptions are fetched in (§2.3)."""
    ats.required(job, list, "job")
    title = ats.required(job[TITLE], str, "title").strip()
    described = _described(job)
    return {"title": title, "location": _location(job, notes), "url": posting_url(host, _job_id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job),
            "jd_html": described, "posted": _posted(job)}


def _jobs(client: httpx.Client, where: Site, query: list, number: int) -> tuple[list, int | None]:
    """One page of results, `page` sent from the second on, as the page's own links do: (jobs, total)."""
    status, body = fetch(client, home(where.host), [*query, *([("page", str(number))] if number > 1 else [])])
    data = _page(status, body, "search", "ds:1")
    try:
        ats.required(data, list, "reply")
        if len(data) < 4:
            raise ValueError(f"expected 4 parts, got {len(data)}")
        found = [] if data[0] is None else ats.required(data[0], list, "jobs")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    total = data[2]
    return found, total if isinstance(total, int) and not isinstance(total, bool) else None


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from the first (§2.3): {postings, errors, complete, pages}. The
    reading ends at a page with no result, one shorter than the first, one adding no job not already read, or once
    the total is read; `complete` is False only when MAX_PAGES ended it. A page that fails raises BoardError, Stopped
    on a second 429; a result that won't parse is listed in errors, still on the site."""
    where = where or site(client, link)
    query = filters(link)
    postings, errors, seen, read, size, pages = [], [], set(), 0, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": postings, "errors": errors, "complete": False, "pages": pages}
        found, total = _jobs(client, where, query, pages + 1)
        pages += 1
        fresh = 0
        for job in found:
            notes = []
            try:
                p = _one(job, where.host, notes)
            except (*ats.PARSE_ERRORS, IndexError) as e:
                try:
                    url = posting_url(where.host, _job_id(job))
                except (*ats.PARSE_ERRORS, IndexError):
                    url = None
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                fresh += url is not None and url not in seen
                if url:
                    seen.add(url)
                continue
            if not p["title"]:
                errors.append({"url": p["url"], "error": "ValueError: title: empty"})
            elif p["url"] not in seen:
                postings.append(p)
            fresh += p["url"] not in seen
            seen.add(p["url"])
            errors += [{"url": p["url"], "error": note} for note in notes]
        size = size or len(found)
        read += len(found)
        if not found or not fresh or len(found) < size or (total is not None and read >= total):
            return {"postings": postings, "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> list:
    """One job as its own page carries it (`ds:0`, `[job]`); a job the site doesn't have raises BoardError with status 404
    (§2.3, §5)."""
    status, body = fetch(client, posting_url(where.host, job_id), [("hl", "en")])
    data = _page(status, body, "job details", "ds:0")
    if data == []:
        raise ats.BoardError(f"job details: no job {job_id} on {where.host}", answered=True, status=404)
    try:
        found = ats.required(ats.required(data, list, "reply")[0], list, "job")
        if _job_id(found) != job_id:
            raise ValueError(f"job id {found[ID]!r}, not {job_id}")
    except (*ats.PARSE_ERRORS, IndexError) as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return found


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, for a result that carried none: (jd, jd_html), from its own page (§2.3)."""
    described = _described(_details(client, where, job_id))
    if described is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone, in the canonical shape with its description: a link added (§5)."""
    try:
        posting = _one(_details(client, where, job_id), where.host, [])
        if not posting["title"]:
            raise ValueError("title: empty")
        if posting["jd"] is None:
            raise ValueError("description: empty")
    except (*ats.PARSE_ERRORS, IndexError) as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
