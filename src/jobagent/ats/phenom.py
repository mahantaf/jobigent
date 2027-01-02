"""
Phenom career sites (Phenom People): the user's searches on a company's own career site read through the JSON its search
page calls, `POST /widgets` with `ddoKey` `refineSearch`, page by page to its total, and a job's description from the
job's own page. Implements docs/architecture.md §2.3 (Search boards, The Phenom reader), with the search links of §2.2
and the link shapes of §5 (issue 395).

A Phenom site is a company's own host (careers.adobe.com, careers.snowflake.com, jobs.ebayinc.com, careers.wbd.com,
careers.mastercard.com) under a locale prefix, `/{country}/{language}/` (`/us/en/`, `/global/en/` on careers.wbd.com):
the site answers a job page under any other prefix with a redirect to its home, so the prefix is part of the site, and
its `ats_slug` is `{host}/{country}/{language}`. A search link is the page the user filtered, kept as the user gave it
(company.searches, §1): `/search-results` with the user's query, a category page `/c/{name}` or a landing page `/{name}-jobs`.
Recorded in Playwright from the user's five links on Nov 23, the page renders its first ten results on the server, with the
search it made of the user's link in its `phApp.ddo.eagerLoadRefineSearch` (its keywords, its `ui_selections`, its total), and
asks `/widgets` for every page after. The reader reads the page once for that search, then asks `/widgets` from offset
0 with the same keywords and selections, sorted newest, the site's ten a page. The JSON never leaves this module; the
pace is ats/sites.py's.
"""

import json
import re
import sys
import time
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "phenom"
PAGE = 10                                            # results a page, as the site's own page asks (§2.3)
SORT = {"sortBy": "Most recent", "sort": {"order": "desc", "field": "postedDate"}}   # the site's "Most recent" (§2.3)
SET = {"from", "s"}                                  # the user's link's parameters that only page it (§2.2, §2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
PREFIX = r"/(?:[a-z]{2}|global)/[a-z]{2}"            # the site's locale prefix, /us/en or /global/en (§2.2, §5)
SEARCH_PATH = re.compile(rf"{PREFIX}/(?:search-results|c/[^/]+|[^/]+-jobs)/?", re.I)
JOB_PATH = re.compile(rf"{PREFIX}/job/([0-9A-Za-z][0-9A-Za-z_-]*)(?:/[^/]*)?/?", re.I)
DDO = "phApp.ddo = "                                 # the page's data, one JSON object (§2.3)
PAGE_ID = re.compile(r'phApp\.pageId\s*=\s*"([^"]+)"')
JOB_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]*")   # a job's id as its link carries it (§5)
MISSING = {404, 410}                                 # a job the site doesn't have: careers.adobe.com answered 410 (§5)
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
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    return parts


def _slug(parts) -> str:
    """The site, `{host}/{country}/{language}`, lower case (§2.3)."""
    segs = [s for s in parts.path.split("/") if s]
    return f"{parts.hostname.lower()}/{segs[0].lower()}/{segs[1].lower()}"


def recognized(url: str) -> bool:
    """A search link (§2.2): `/{country}/{language}/search-results`, `/c/{name}` or `/{name}-jobs` on any host."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, id) for a job link (§5): `/{country}/{language}/job/{id}`, with or without the title after the id; None
    for anything else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return _slug(parts), found[1]


def host_of(link: str) -> str:
    """The site a search link is on, its `ats_slug`: `{host}/{country}/{language}` (§2.3)."""
    return _slug(_parts(link))


def home(site: str) -> str:
    return f"https://{site}/search-results"


def posting_url(site: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/{country}/{language}/job/{id}`."""
    return f"https://{site}/job/{job_id}"


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site, the page, and its parameters in any order, `from` and `s`
    aside."""
    parts = _parts(link)
    return (host_of(link), parts.path.lower().rstrip("/"),
            tuple(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in SET)))


class Site:
    """The site as one read finds it (§2.3): its slug, the host its requests go to, its language and country."""

    def __init__(self, site: str):
        self.site = site
        self.host, country, language = site.split("/")
        self.lang, self.country = f"{language}_{country}", country


def site(client: httpx.Client, link: str) -> Site:
    return Site(host_of(link))


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def ddo(page: str, what: str) -> dict:
    """The page's `phApp.ddo`, the data it renders from (§2.3); a page without it raises BoardError."""
    at = page.find(DDO)
    try:
        if at < 0:
            raise ValueError("no phApp.ddo")
        found, _ = json.JSONDecoder().raw_decode(page, at + len(DDO))
        return ats.required(found, dict, "phApp.ddo")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"{what}: not a Phenom page: {type(e).__name__}: {e}", answered=True) from e


def asked(client: httpx.Client, link: str) -> dict:
    """The search the site made of the user's link (§2.3), from its own page: {keywords, selected_fields, locationData,
    pageId, total}. A page that isn't a 200 or carries no search raises BoardError."""
    status, body = fetch(client, link.strip())
    if status != 200:
        raise ats.BoardError(f"search page: HTTP {status}", answered=True, status=status)
    page = body.decode("utf-8", errors="replace")
    found = ddo(page, "search page").get("eagerLoadRefineSearch")
    try:
        data = ats.required(ats.required(found, dict, "eagerLoadRefineSearch")["data"], dict, "data")
        keywords = data.get("keywords") or ""
        selected = data.get("ui_selections") or {}
        where = data.get("locationData") or {}
        total = found.get("totalHits")
        for value, kind, field in ((keywords, str, "keywords"), (selected, dict, "ui_selections"),
                                   (where, dict, "locationData")):
            ats.required(value, kind, field)
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search page: unexpected search: {type(e).__name__}: {e}", answered=True) from e
    ids = PAGE_ID.findall(page)
    return {"keywords": keywords, "selected_fields": selected, "locationData": where, "pageId": ids[-1] if ids else "",
            "total": total if isinstance(total, int) and not isinstance(total, bool) else None}


def body(where: Site, search: dict, start: int) -> dict:
    """The `refineSearch` request as the site's page sends it (§2.3), from `start`, sorted newest."""
    return {"lang": where.lang, "deviceType": "desktop", "country": where.country, "pageName": "search-results",
            "ddoKey": "refineSearch", **SORT, "subsearch": "", "from": start, "irs": False, "jobs": True,
            "counts": True, "all_fields": [], "size": PAGE, "clearAll": False, "jdsource": "facets",
            "isSliderEnable": False, "pageId": search["pageId"], "siteType": "external",
            "keywords": search["keywords"], "global": True, "selected_fields": search["selected_fields"],
            "locationData": search["locationData"]}


def _page(client: httpx.Client, where: Site, search: dict, start: int) -> tuple[list, int | None]:
    status, reply = fetch(client, f"https://{where.host}/widgets", post=body(where, search, start))
    data = sites.as_json(status, reply, "search")
    try:
        found = ats.required(ats.required(data, dict, "reply")["refineSearch"], dict, "refineSearch")
        jobs = ats.required(ats.required(found["data"], dict, "data")["jobs"], list, "jobs")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    total = found.get("totalHits")
    return jobs, total if isinstance(total, int) and not isinstance(total, bool) else None


def link_id(job: dict) -> str:
    """The id the site's own job links carry (§2.3, §5): the job's `jobId` when its `jobSeqNo` is only the site's code,
    that id and `EXTERNAL` with its locale (`ADOBUSR169307EXTERNALENUS` for R169307), else its `jobSeqNo` (Snowflake's,
    whose requisition can hold two postings under one `jobId`)."""
    seq = ats.required(job.get("jobSeqNo"), str, "jobSeqNo").strip()
    found, locale = job.get("jobId"), job.get("locale")
    if not re.fullmatch(r"[0-9A-Za-z]+", seq):
        raise ValueError(f"jobSeqNo {seq!r}")
    if isinstance(found, str) and found.strip() and isinstance(locale, str):
        tail = re.sub(r"[^0-9A-Za-z]", "", found).upper() + "EXTERNAL" + re.sub(r"[^0-9A-Za-z]", "", locale).upper()
        if seq.upper().endswith(tail) and len(seq) > len(tail) and JOB_ID.fullmatch(found.strip()):
            return found.strip()
    return seq


def _place(place) -> str | None:
    if isinstance(place, str):
        return place.strip() or None
    if isinstance(place, dict):
        for key in ("location", "cityStateCountry"):
            if isinstance(place.get(key), str) and place[key].strip():
                return place[key].strip()
    return None


def _location(job: dict) -> str | None:
    """Every location it lists (`multi_location`, strings in a result, objects on a job's page) joined with `; `, a
    repeat dropped; else its one `location` (§2.3)."""
    found = job.get("multi_location")
    names = [n for n in (_place(p) for p in (found if isinstance(found, list) else [])) if n]
    if not names and isinstance(job.get("location"), str) and job["location"].strip():
        names = [job["location"].strip()]
    return "; ".join(dict.fromkeys(names)) or None


REMOTE = {"yes": True, "remote": True, "fully remote": True, "no": False, "onsite": False, "on-site": False,
          "hybrid": False}                           # the job page's `remote` (§2.3)


def _remote(job: dict) -> bool | None:
    """Only from an explicit field (§2.3): `isRemote` true or false, else `remote` `Yes` or `Remote` true, `No`,
    `Onsite` or `Hybrid` false; else None. No search result carried either on Nov 23."""
    if isinstance(job.get("isRemote"), bool):
        return job["isRemote"]
    found = job.get("remote")
    return REMOTE.get(found.strip().lower()) if isinstance(found, str) else None


def _posted(job: dict) -> float:
    try:
        return datetime.fromisoformat(job["postedDate"].replace("Z", "+00:00")).timestamp()
    except (KeyError, TypeError, ValueError, AttributeError):
        return 0


def _described(job: dict) -> str | None:
    found = job.get("description")
    return found if isinstance(found, str) and ats.html_to_text(found) else None


def _one(job: dict, site: str) -> dict:
    """A listed result in the canonical shape, its description its jd when it carries one (no result did on Nov 23),
    and `posted`, for the order descriptions are fetched in (§2.3)."""
    ats.required(job, dict, "job")
    title = ats.required(job["title"], str, "title").strip()
    described = _described(job)
    return {"title": title, "location": _location(job), "url": posting_url(site, link_id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job),
            "jd_html": described, "posted": _posted(job)}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search (§2.3): {postings, errors, complete, pages}. The page is read once for the search
    the site made of the user's link, then `/widgets` from 0, ten at a time; the reading ends at a page with no result, one
    shorter than the first, one adding no result not already read, or once the total is read; `complete` is False
    only when MAX_PAGES ended it. A first reply whose total isn't the page's own fails the search: the user's filters weren't
    kept. A page that fails raises BoardError, Stopped on a second 429; a result that won't parse is listed in errors,
    still on the site; a job two results list is one posting."""
    where = where or site(client, link)
    search = asked(client, link)
    jobs, errors, seen, read, size, total, pages = {}, [], set(), 0, None, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": list(jobs.values()), "errors": errors, "complete": False, "pages": pages}
        found, said = _page(client, where, search, read)
        pages += 1
        if total is None:
            total = said
            if search["total"] is not None and said is not None and said != search["total"]:
                raise ats.BoardError(f"search: the site's page lists {search['total']}, its search {said}: "
                                     "the filters weren't kept", answered=True)
        fresh = 0
        for job in found:
            key = job.get("jobSeqNo") if isinstance(job, dict) else None
            key = key if isinstance(key, str) else repr(job)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(job, where.site)
                if not p["title"]:
                    raise ValueError("title: empty")
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.site, link_id(job))
                except ats.PARSE_ERRORS:
                    url = None
                if url not in jobs:
                    errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                continue
            jobs.setdefault(p["url"], p)
        size = size or len(found)
        read += len(found)
        if not found or not fresh or len(found) < size or (total is not None and read >= total):
            return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> dict:
    """A job's own page, its `phApp.ddo.jobDetail.data.job` (§2.3, §5); a job the site doesn't have (410, or 404)
    raises BoardError with status 404."""
    status, reply = fetch(client, posting_url(where.site, job_id))
    if status in MISSING:
        raise ats.BoardError(f"job page: HTTP {status}", answered=True, status=404)
    if status != 200:
        raise ats.BoardError(f"job page: HTTP {status}", answered=True, status=status)
    found = ddo(reply.decode("utf-8", errors="replace"), "job page").get("jobDetail")
    try:
        data = ats.required(ats.required(found, dict, "jobDetail")["data"], dict, "data")
        return ats.required(data["job"], dict, "job")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job page: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its own page: (jd, jd_html) (§2.3)."""
    described = _described(_details(client, where, job_id))
    if described is None:
        raise ats.BoardError("job page: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its own page, in the canonical shape with its description and every location it lists:
    a link added (§5). Its URL is built from the page's job, as the reader builds it."""
    try:
        posting = _one(_details(client, where, job_id), where.site)
        if not posting["title"]:
            raise ValueError("title: empty")
        if posting["jd"] is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job page: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
