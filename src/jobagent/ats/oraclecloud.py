"""
Oracle Recruiting Cloud career sites (Oracle's Candidate Experience): the user's searches on a company's career site read
through the requisitions API its search page calls, `recruitingCEJobRequisitions` with the `findReqs` finder, page by
page to its total, and a job's description from the job's own details call, `recruitingCEJobRequisitionDetails`.
Implements docs/architecture.md §2.3 (Search boards, The Oracle Recruiting Cloud reader), with the search links of §2.2
and the link shapes of §5 (issue 415).

A site is a host and the site's name in its path: on a company's own host (careers.oracle.com, a vanity host),
`/{lang}/sites/{site}/jobs`; on Oracle's own, `{pod}.fa.{region}.oraclecloud.com`,
`/hcmUI/CandidateExperience/{lang}/sites/{site}/jobs`. Its `ats_slug` is `{host}/{site}` (`careers.oracle.com/jobsearch`).
Recorded in Playwright from the user's link on Nov 23, the page names its API's host and its site number in its `<base>`
element (`data-apibaseurl` `https://eeho.fa.us2.oraclecloud.com:443`, `data-sitenumber` `CX_45001`) and asks
`GET {api}/hcmRestApi/resources/latest/recruitingCEJobRequisitions` with `finder=findReqs;siteNumber=..,` the user's link's
facets, a limit and an offset. The reader reads the page once a site for those two, then the same call with the user's
facets, 25 a page, sorted newest. The JSON never leaves this module; the pace is ats/sites.py's.
"""

import re
import sys
import time
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "oraclecloud"
PAGE = 25                                            # results a page (§2.3)
SORT = "POSTING_DATES_DESC"                          # newest first, the sort the user's search page asked on Nov 23 (§2.3)
# The user's link's parameters the finder takes, by name (§2.3); a name the finder doesn't know answers 400, so the rest
# (mode, locationLevel, utm_*) only shape the page and are left out, and the paging and sort are the reader's own.
FINDER = ("keyword", "location", "locationId", "radius", "radiusUnit", "latitude", "longitude", "lastSelectedFacet",
          "selectedTitlesFacet", "selectedCategoriesFacet", "selectedPostingDatesFacet", "selectedLocationsFacet",
          "selectedWorkLocationsFacet", "selectedOrganizationsFacet", "selectedWorkplaceTypesFacet",
          "selectedFlexFieldsFacets", "hotJobFlag", "workLocationZipCode", "workLocationCountryCode")
ECHOED = ("keyword", "locationId", "selectedTitlesFacet", "selectedCategoriesFacet", "selectedPostingDatesFacet",
          "selectedLocationsFacet", "selectedWorkLocationsFacet", "selectedOrganizationsFacet",
          "selectedWorkplaceTypesFacet", "selectedFlexFieldsFacets")   # the reply names each as it was kept (§2.3)
EXPAND = "requisitionList.workLocation,requisitionList.otherWorkLocations,requisitionList.secondaryLocations"
API = "/hcmRestApi/resources/latest"
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
CLOUD = ".oraclecloud.com"                           # Oracle's own hosts, whose pages sit under /hcmUI (§5)
PREFIX = r"(?:/hcmUI/CandidateExperience)?/[A-Za-z]{2}(?:[-_][A-Za-z]{2})?/sites/([A-Za-z0-9_-]+)"
SEARCH_PATH = re.compile(rf"{PREFIX}/(?:jobs|requisitions)/?", re.I)
JOB_PATH = re.compile(rf"{PREFIX}/(?:job|jobs/preview|requisitions/preview)/(\d+)(?:/.*)?", re.I)
SITE_NUMBER = re.compile(r"[A-Za-z0-9_]+")
# The description's parts, in the order the job's page shows them (§2.3).
PARTS = ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr",
         "OrganizationDescriptionStr", "CorporateDescriptionStr")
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


def _slug(parts, name: str) -> str:
    """The site, `{host}/{site}`, the host lower case and the site's name as written (§2.3): on Oracle's own hosts a
    site number's case matters (`cx_45001` is answered with the host's default site)."""
    return f"{parts.hostname.lower()}/{name}"


def recognized(url: str) -> bool:
    """A search link (§2.2): `/{lang}/sites/{site}/jobs` (or `/requisitions`, which the site redirects there) on any
    host, with `/hcmUI/CandidateExperience` before it on Oracle's own."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, id) for a job link (§5): `/{lang}/sites/{site}/job/{id}`, or the `/jobs/preview/{id}` and
    `/requisitions/preview/{id}` the site redirects there, anything after the id and any query; None for anything
    else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return _slug(parts, found[1]), found[2]


def host_of(link: str) -> str:
    """The site a search link is on, its `ats_slug`: `{host}/{site}` (§2.3)."""
    parts = _parts(link)
    return _slug(parts, SEARCH_PATH.fullmatch(parts.path)[1])


def _base(site: str) -> str:
    """The site's pages: `https://{host}/en/sites/{site}`, under `/hcmUI/CandidateExperience` on Oracle's own hosts
    (§2.3, §5)."""
    host, name = site.split("/", 1)
    cloud = host.endswith(CLOUD)
    return f"https://{host}{'/hcmUI/CandidateExperience' if cloud else ''}/en/sites/{name}"


def home(site: str) -> str:
    return f"{_base(site)}/jobs"


def posting_url(site: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/en/sites/{site}/job/{id}`."""
    return f"{_base(site)}/job/{job_id}"


def facets(link: str) -> list[tuple[str, str]]:
    """The user's link's parameters the finder takes (FINDER), in the user's link's order, each once, a blank one dropped (§2.3)."""
    found = {}
    for key, value in parse_qsl(_parts(link).query, keep_blank_values=True):
        if key in FINDER and value.strip() and key not in found:
            found[key] = value.strip()
    return list(found.items())


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site and the facets the finder takes, in any order."""
    return (host_of(link).lower(), tuple(sorted(facets(link))))


class _Base(HTMLParser):
    """The page's `<base>` element's attributes (§2.3)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = None

    def handle_starttag(self, tag, attrs):
        if tag == "base" and self.found is None:
            self.found = dict(attrs)

    handle_startendtag = handle_starttag


class Site:
    """The site as one read finds it (§2.3): its slug, its API's origin and its site number."""

    def __init__(self, site: str, api: str, number: str):
        self.site, self.api, self.number = site, api, number


def _named(page: str) -> tuple[str, str] | None:
    """(API origin, site number) from a page's `<base>` element: `data-apibaseurl` and `data-sitenumber`; else None."""
    parser = _Base()
    parser.feed(page)
    found = parser.found or {}
    api, number = (found.get("data-apibaseurl") or "").strip(), (found.get("data-sitenumber") or "").strip()
    parts = _parts(api) if api else None
    if parts is None or not (parts.hostname or "").endswith(CLOUD) or not SITE_NUMBER.fullmatch(number):
        return None
    return f"https://{parts.hostname.lower()}", number


def site(client: httpx.Client, link: str) -> Site:
    """The site the user's link is on, from its page, read once (§2.3): a page that isn't a 200 raises BoardError, one that
    names no Oracle Recruiting Cloud site sites.NotASite."""
    found = job_ref(link)
    slug = found[0] if found is not None else host_of(link)
    parts = _parts(link)
    status, body = fetch(client, f"https://{parts.netloc}{parts.path}", parse_qsl(parts.query, keep_blank_values=True))
    if status != 200:
        raise ats.BoardError(f"site page: HTTP {status}", answered=True, status=status)
    named = _named(body.decode("utf-8", errors="replace"))
    if named is None:
        raise sites.NotASite("Oracle Recruiting Cloud")
    return Site(slug, *named)


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def finder(where: Site, kept: list[tuple[str, str]], start: int) -> str:
    """The `findReqs` finder as the site's page sends it (§2.3): the site number, the limit, the user's facets as the user's link
    gives them, the sort and the offset. It is sent as one query parameter, encoded once, as the page's is."""
    said = [f"siteNumber={where.number}", f"limit={PAGE}", *(f"{k}={v}" for k, v in kept), f"sortBy={SORT}",
            f"offset={start}"]
    return "findReqs;" + ",".join(said)


def _page(client: httpx.Client, where: Site, kept: list, start: int) -> dict:
    status, reply = fetch(client, f"{where.api}{API}/recruitingCEJobRequisitions",
                          [("onlyData", "true"), ("expand", EXPAND), ("finder", finder(where, kept, start))])
    data = sites.as_json(status, reply, "search")
    try:
        items = ats.required(ats.required(data, dict, "reply")["items"], list, "items")
        found = ats.required(items[0], dict, "search")
        ats.required(found["requisitionList"], list, "requisitionList")
    except (*ats.PARSE_ERRORS, IndexError) as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return found


def _kept(found: dict, kept: list[tuple[str, str]]) -> None:
    """Each facet the reply names as it was sent, else BoardError: the user's filters weren't kept (§2.3)."""
    for key, value in kept:
        if key not in ECHOED:
            continue
        said = found.get(key[0].upper() + key[1:])
        if not isinstance(said, str) or said.strip().strip('"') != value.strip('"'):
            raise ats.BoardError(f"search: the site kept {key} as {said!r}, not {value!r}: the filters weren't kept",
                                 answered=True)


def _location(job: dict) -> str | None:
    """Its `PrimaryLocation`, then each of its `secondaryLocations`, joined with `; `, a repeat dropped (§2.3)."""
    names = [job.get("PrimaryLocation")]
    found = job.get("secondaryLocations")
    names += [p.get("Name") for p in (found if isinstance(found, list) else []) if isinstance(p, dict)]
    return "; ".join(dict.fromkeys(n.strip() for n in names if isinstance(n, str) and n.strip())) or None


REMOTE = {"ORA_REMOTE": True, "ORA_ON_SITE": False, "ORA_HYBRID": False}   # `WorkplaceTypeCode` (§2.3)


def _remote(job: dict) -> bool | None:
    """Only from the explicit `WorkplaceTypeCode` (§2.3): remote true, on-site or hybrid false; else None. Every result
    on Nov 23 had none."""
    found = job.get("WorkplaceTypeCode")
    return REMOTE.get(found.strip().upper()) if isinstance(found, str) else None


def _posted(job: dict) -> float:
    try:
        return datetime.fromisoformat(job["PostedDate"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0


def _id(job: dict) -> str:
    found = ats.required(job.get("Id"), str, "Id").strip()
    if not found.isdigit():
        raise ValueError(f"Id {found!r}")
    return found


def _described(job: dict) -> str | None:
    """The description's parts as the job's page shows them, joined (§2.3); None when none holds text."""
    found = [job[k] for k in PARTS if isinstance(job.get(k), str) and ats.html_to_text(job[k])]
    return "\n".join(found) or None


def _one(job: dict, site: str) -> dict:
    """A listed result in the canonical shape and `posted`, for the order descriptions are fetched in (§2.3). A result
    carries only `ShortDescriptionStr`, a summary, never the description, so `jd` is None until its details are read."""
    ats.required(job, dict, "job")
    title = ats.required(job.get("Title"), str, "Title").strip()
    described = _described(job)
    return {"title": title, "location": _location(job), "url": posting_url(site, _id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job),
            "jd_html": described, "posted": _posted(job)}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search (§2.3): {postings, errors, complete, pages}. Read from offset 0, PAGE at a time,
    with the user's facets; the reading ends at a page with no result, one adding no result not already read, or once as many
    distinct jobs as the total the page names (`TotalJobsCount`) are read, the offset still moving by what each page
    lists; `complete` is False only when MAX_PAGES ended it. A first reply that doesn't name the user's facets as sent fails
    the search. A page that fails raises BoardError, Stopped on a second
    429; a result that won't parse is listed in errors, still on the site; a job two pages list is one posting."""
    where = where or site(client, link)
    kept = facets(link)
    jobs, errors, seen, read, pages = {}, [], set(), 0, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": list(jobs.values()), "errors": errors, "complete": False, "pages": pages}
        found = _page(client, where, kept, read)
        if not pages:
            _kept(found, kept)
        pages += 1
        listed = found["requisitionList"]
        total = found.get("TotalJobsCount")
        fresh = 0
        for job in listed:
            key = job.get("Id") if isinstance(job, dict) else None
            key = key if isinstance(key, str) else repr(job)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(job, where.site)
                if not p["title"]:
                    raise ValueError("Title: empty")
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.site, _id(job))
                except ats.PARSE_ERRORS:
                    url = None
                if url not in jobs:
                    errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                continue
            jobs.setdefault(p["url"], p)
        read += len(listed)
        counted = isinstance(total, int) and not isinstance(total, bool)
        if not listed or not fresh or (counted and len(seen) >= total):   # distinct jobs: a repeat isn't one more (issue 640)
            return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> dict:
    """A job's details call (§2.3, §5): its one item; a job the site doesn't have (no item) raises BoardError with
    status 404."""
    if not str(job_id).isdigit():
        raise ats.BoardError(f"job details: id {job_id!r}", answered=True, status=404)
    by_id = f'ById;Id="{job_id}",siteNumber={where.number}'
    status, reply = fetch(client, f"{where.api}{API}/recruitingCEJobRequisitionDetails",
                          [("expand", "all"), ("onlyData", "true"), ("finder", by_id)])
    data = sites.as_json(status, reply, "job details")
    try:
        items = ats.required(ats.required(data, dict, "reply")["items"], list, "items")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    if not items:
        raise ats.BoardError("job details: no such job", answered=True, status=404)
    try:
        return ats.required(items[0], dict, "job")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its details call: (jd, jd_html) (§2.3)."""
    described = _described(_details(client, where, job_id))
    if described is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its details call, in the canonical shape with its description and every location it
    lists: a link added (§5). Its URL is built from the site and the details' id, as the reader builds it."""
    try:
        posting = _one(_details(client, where, job_id), where.site)
        if not posting["title"]:
            raise ValueError("Title: empty")
        if posting["jd"] is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
