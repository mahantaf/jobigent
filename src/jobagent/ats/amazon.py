"""
Amazon's career site, amazon.jobs: the user's search on it read through the JSON its search page calls, `search.json`,
page by page to its total. Implements docs/architecture.md §2.3 (Search boards, The Amazon reader), with the search
links of §2.2 and the link shapes of §5 (issue 390).

A search link is the page the user filtered, `https://amazon.jobs/{lang}/search?{query}` (or on `www.amazon.jobs`), kept
as the user gave it (company.searches, §1). Its query becomes the API's as the page makes it, recorded in Playwright on
Nov 22: `job_type[]` is sent as `schedule_type_id[]`, `country[]` as `normalized_country_code[]`, `state[]` as
`normalized_state_name[]`, `city[]` as `normalized_city_name[]` and `industry_experience` as `industry_experience[]`;
every other parameter as given but `offset` and `result_limit`, which the reader sets. Each result carries its
description and its qualifications, so no details call is made for a listed job; a job link added is read from a
search for its id (`base_query`). The JSON never leaves this module; the pace is ats/sites.py's.
"""

import json
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "amazon"
HOST = "amazon.jobs"                                 # the site's host, its ats_slug (§2.3)
HOSTS = {"amazon.jobs", "www.amazon.jobs"}           # the hosts its links come on (§2.2, §5)
PAGE = 100                                           # results asked per page: the most search.json gives (§2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
RENAMED = {"job_type[]": "schedule_type_id[]", "country[]": "normalized_country_code[]",   # as the page sends them
           "state[]": "normalized_state_name[]", "city[]": "normalized_city_name[]",
           "industry_experience": "industry_experience[]"}
DROPPED = {"offset", "result_limit"}                 # the link's parameters the reader sets (§2.3)
LANG = r"(?:[a-z]{2}(?:-[a-z]{2})?/)?"
SEARCH_PATH = re.compile(rf"/{LANG}search/?", re.I)
JOB_PATH = re.compile(rf"/{LANG}jobs/(\d+)(?:/[^/]*)?/?", re.I)
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


def _parts(url: str):
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None, ""
    if parts.scheme.lower() not in ("http", "https") or host not in HOSTS:
        return None, ""
    return parts, host


def recognized(url: str) -> bool:
    """A search link (§2.2): `/{lang}/search` on amazon.jobs or www.amazon.jobs."""
    parts, _ = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(host, job id) for a job link (§5): `/{lang}/jobs/{id}`, with or without the title after it, the host always
    amazon.jobs; None for anything else."""
    parts, _ = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return HOST, found[1]


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{host}/en/search"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://amazon.jobs/en/jobs/{id}`."""
    return f"https://{host}/en/jobs/{job_id}"


def filters(link: str) -> list[tuple[str, str]]:
    """The search request's parameters from the user's link, as the search page sends them (§2.3)."""
    parts, _ = _parts(link)
    return [(RENAMED.get(k, k), v) for k, v in parse_qsl(parts.query if parts else "", keep_blank_values=True)
            if k not in DROPPED]


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the filters, in any order, `offset` and `result_limit` aside."""
    return HOST, tuple(sorted(filters(link)))


class Site:
    """The site as one read finds it (§2.3): its host. Reading it needs nothing from its page."""

    def __init__(self, host: str = HOST):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__])


def _job_id(job: dict) -> str:
    found = job["id_icims"]
    if not isinstance(found, str) or not found.isascii() or not found.isdigit():
        raise ValueError(f"id_icims {found!r}")
    return found


def _places(job: dict) -> list[dict]:
    """Each location the job lists, as the site gives it (each a JSON string); [] when it lists none that parses."""
    found = job.get("locations")
    out = []
    for item in found if isinstance(found, list) else []:
        try:
            place = json.loads(item) if isinstance(item, str) else item
        except ValueError:
            continue
        if isinstance(place, dict):
            out.append(place)
    return out


def _place(place: dict) -> str:
    """One location as city, state and country names, a repeat dropped ("Tel Aviv, Israel"); else its `location`."""
    names = []
    for key in ("normalizedCityName", "normalizedStateName", "normalizedCountryName"):
        value = place.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in names:
            names.append(value.strip())
    if names:
        return ", ".join(names)
    value = place.get("location")
    return value.strip() if isinstance(value, str) else ""


def _location(job: dict, notes: list) -> str | None:
    """Every location the job lists, in its order, joined by "; ", so gate 1 reads them all; else its one location."""
    named = [n for n in map(_place, _places(job)) if n]
    if named:
        return "; ".join(dict.fromkeys(named))
    one = ats.optional(job.get("normalized_location", job.get("location")), str, "location", notes)
    return one.strip() or None if one else None


def _remote(job: dict) -> bool | None:
    """The explicit `type` of each location (§2.3): every one REMOTE true, every one ONSITE or HYBRID false, else None."""
    kinds = {p.get("type") for p in _places(job)}
    if kinds == {"REMOTE"}:
        return True
    return False if kinds and kinds <= {"ONSITE", "HYBRID"} else None


def _posted(job: dict) -> float:
    try:
        return datetime.strptime(job["posted_date"], "%B %d, %Y").replace(tzinfo=timezone.utc).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0


SECTIONS = (("description", None), ("basic_qualifications", "Basic Qualifications"),
            ("preferred_qualifications", "Preferred Qualifications"))


def _described(job: dict) -> str | None:
    """The job's description and qualifications as one HTML text, each qualification list under its heading as the
    job's page shows it; None when the result carries no description (§2.3)."""
    if not isinstance(job.get("description"), str) or not job["description"].strip():
        return None
    out = []
    for field, heading in SECTIONS:
        value = job.get(field)
        if isinstance(value, str) and value.strip():
            out.append(value if heading is None else f"<h2>{heading}</h2>{value}")
    return "".join(f"<div>{part}</div>" for part in out)


def _one(job: dict, host: str, notes: list) -> dict:
    """A listed job in the canonical shape, its description and qualifications its jd when it carries them, and
    `posted`, when it was posted, for the order descriptions are fetched in (§2.3)."""
    ats.required(job, dict, "job")
    title = ats.required(job["title"], str, "title").strip()
    described = _described(job)
    return {"title": title, "location": _location(job, notes), "url": posting_url(host, _job_id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job),
            "jd_html": described, "posted": _posted(job)}


def _jobs(client: httpx.Client, where: Site, query: list, offset: int, size: int) -> tuple[list, int | None]:
    status, body = fetch(client, f"https://{where.host}/en/search.json",
                         [*query, ("offset", str(offset)), ("result_limit", str(size))])
    data = sites.as_json(status, body, "search")
    try:
        ats.required(data, dict, "reply")
        if data.get("error"):
            raise ValueError(f"error: {data['error']}")
        found = ats.required(data["jobs"], list, "jobs")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    hits = data.get("hits")
    return found, hits if isinstance(hits, int) and not isinstance(hits, bool) else None


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from offset 0, PAGE at a time (§2.3): {postings, errors, complete,
    pages}. The reading ends at a page with no result, one shorter than the first, one adding no job not already
    read, or once `hits` results are read; `complete` is False only when MAX_PAGES ended it. A page that fails raises
    BoardError, Stopped on a second 429; a result that won't parse is listed in errors, still on the site."""
    where = where or site(client, link)
    query = filters(link)
    postings, errors, seen, offset, size, pages = [], [], set(), 0, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": postings, "errors": errors, "complete": False, "pages": pages}
        found, hits = _jobs(client, where, query, offset, PAGE)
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
            if not p["title"]:
                errors.append({"url": p["url"], "error": "ValueError: title: empty"})
            elif p["url"] not in seen:
                postings.append(p)
            fresh += p["url"] not in seen
            seen.add(p["url"])
            errors += [{"url": p["url"], "error": note} for note in notes]
        size = size or len(found)
        offset += len(found)
        if not found or not fresh or len(found) < size or (hits is not None and offset >= hits):
            return {"postings": postings, "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job as a search for its id finds it (`base_query`); a job the site doesn't list raises BoardError with
    status 404 (§2.3, §5)."""
    found, _ = _jobs(client, where, [("base_query", job_id)], 0, 10)
    for job in found:
        try:
            if _job_id(job) == job_id:
                return job
        except ats.PARSE_ERRORS:
            continue
    raise ats.BoardError(f"job details: no job {job_id} on {where.host}", answered=True, status=404)


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, for a result that carried none: (jd, jd_html) (§2.3)."""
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
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
