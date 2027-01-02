"""
SAP SuccessFactors career sites (its Recruiting Marketing sites): the user's searches on a company's SuccessFactors site
read from the results page the site's server renders, `GET /search/`, 25 a page under `startrow`, and a job's
description from the job's own page. Implements docs/architecture.md §2.3 (Search boards, The SuccessFactors reader),
with the search links of §2.2 and the link shapes of §5 (issue 418).

SAP's own site, `jobs.sap.com`, refuses the server (Cloudflare's challenge, §2.3), and the same site, the same jobs
under the same ids, answers on `careers.sap.com`, so a link on `jobs.sap.com` is read there (ALIASES): its search link,
`/{lang}/jobs/?team=..&country=..`, becomes careers.sap.com's search with the filters that site supports, the user's country
and the teams it lists as departments, and the rest dropped. The page's
markup never leaves this module; the pace is ats/sites.py's.
"""

import html
import re
import sys
import time
from html.parser import HTMLParser
from itertools import product
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "successfactors"
PAGE = 25                                            # results a page, the site's own (§2.3)
SORT = [("sortColumn", "referencedate"), ("sortDirection", "desc")]   # newest first, as the page's own links ask
ALIASES = {"jobs.sap.com": "careers.sap.com"}        # a host that refuses the server, read on the one that answers
HOSTS = {"careers.sap.com", *ALIASES}                # the hosts whose job links are known (§5)
FACET = "optionsFacetsDD_"                           # a facet's parameter on the site: optionsFacetsDD_{field}
KEPT = ("q", "locationsearch")                       # a search link's other filters the site applies (§2.3)
# careers.sap.com's facets as its page asked them, POST /services/jobs/options/facetValues/, on Nov 23 (§2.3): the
# country facet takes a code, and jobs.sap.com's `country` names it; its departments are what `team` maps onto.
COUNTRIES = {
    "United Arab Emirates": "AE", "Argentina": "AR", "Austria": "AT", "Australia": "AU", "Belgium": "BE",
    "Bulgaria": "BG", "Brazil": "BR", "Canada": "CA", "Switzerland": "CH", "Chile": "CL", "China": "CN",
    "Colombia": "CO", "Czech Republic": "CZ", "Germany": "DE", "Egypt": "EG", "Spain": "ES", "Finland": "FI",
    "France": "FR", "United Kingdom": "GB", "Hong Kong": "HK", "Croatia": "HR", "Hungary": "HU", "Indonesia": "ID",
    "Ireland": "IE", "India": "IN", "Italy": "IT", "Japan": "JP", "South Korea": "KR", "Luxembourg": "LU",
    "Malaysia": "MY", "Netherlands": "NL", "Norway": "NO", "Philippines": "PH", "Poland": "PL", "Portugal": "PT",
    "Romania": "RO", "Saudi Arabia": "SA", "Sweden": "SE", "Singapore": "SG", "Slovakia": "SK", "Thailand": "TH",
    "Taiwan": "TW", "United States": "US", "Vietnam": "VN"}
DEPARTMENTS = (
    "Administration", "Communication", "Consulting  and Professional Services", "Corporate Operations",
    "Customer Service and Support", "Education and Training", "Finance", "Human Resources", "Information Technology",
    "Legal", "Marketing", "Presales", "Sales", "Sales Operations", "Sales Support", "Software-Design and Development",
    "Software-Development Operations", "Software-Quality Assurance", "Software-Research", "Software-User Experience",
    "Solution and Product Management")
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
SEARCH_PATH = re.compile(r"/search/?", re.I)
SAP_SEARCH_PATH = re.compile(r"/[a-z]{2}(?:[-_][a-z]{2})?/jobs/?", re.I)   # jobs.sap.com's own search page
JOB_PATH = re.compile(r"/job/[^/]+/(\d+)/?", re.I)
TOTAL = re.compile(r"\bof\s+([\d,.]+)\s*$")
ERROR_PAGE = "/errorpage"                            # where the site sends a job it doesn't have (§5)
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


def recognized(url: str) -> bool:
    """A search link (§2.2): `/search/` on careers.sap.com or jobs.sap.com, or on any host when its query names a
    facet (`optionsFacetsDD_..`) or `locationsearch`, the site's own parameters; and jobs.sap.com's `/{lang}/jobs/`."""
    parts = _parts(url)
    if parts is None:
        return False
    host = parts.hostname.lower()
    if host in ALIASES and SAP_SEARCH_PATH.fullmatch(parts.path):
        return True
    if not SEARCH_PATH.fullmatch(parts.path):
        return False
    names = [k for k, _ in parse_qsl(parts.query, keep_blank_values=True)]
    return host in HOSTS or any(k.startswith(FACET) or k == "locationsearch" for k in names)


def host_of(link: str) -> str:
    """The site a link is on, its `ats_slug`: its host, lower case, jobs.sap.com read as careers.sap.com (§2.3)."""
    host = _parts(link).hostname.lower()
    return ALIASES.get(host, host)


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, id) for a job link on careers.sap.com or jobs.sap.com (§5): `/job/{slug}/{id}/`, any slug, any query;
    None for anything else."""
    parts = _parts(url)
    if parts is None or parts.hostname.lower() not in HOSTS or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return host_of(url), found[1]


def home(host: str) -> str:
    return f"https://{host}/search/"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/job/-/{id}`. The site answers any slug before
    the id, so the slug is left out of what is stored."""
    return f"https://{host}/job/-/{job_id}"


def facets(link: str) -> list[tuple[str, str]]:
    """The filters of a link the site applies, in the user's link's order, each pair once, a blank one dropped (§2.3). On the
    site itself: `q`, `locationsearch` and every `optionsFacetsDD_..`. On jobs.sap.com: `country` as the site's country
    code (COUNTRIES; a name it doesn't list kept as given, so a search the site can't answer lists nothing) and each
    `team` the site lists as a department (DEPARTMENTS); its other filters (company, work pattern, employment type,
    experience) are dropped, since the site can't apply them."""
    parts = _parts(link)
    said = [(k, v.strip()) for k, v in parse_qsl(parts.query, keep_blank_values=True) if v.strip()]
    if parts.hostname.lower() in ALIASES and SAP_SEARCH_PATH.fullmatch(parts.path):
        mapped = []
        for k, v in said:
            if k == "country":
                mapped.append((f"{FACET}country", COUNTRIES.get(v, v)))
            elif k == "team" and v in DEPARTMENTS:
                mapped.append((f"{FACET}department", v))
        said = mapped
    else:
        said = [(k, v) for k, v in said if k in KEPT or k.startswith(FACET)]
    return list(dict.fromkeys(said))


def lost_teams(link: str) -> list[str]:
    """The teams a jobs.sap.com link names when none of them is a careers.sap.com department, else []: read without
    them, the search would be wider than the user asked (every job in the user's country), so it isn't read (issue 640, §2.3)."""
    parts = _parts(link)
    if parts.hostname.lower() not in ALIASES or not SAP_SEARCH_PATH.fullmatch(parts.path):
        return []
    teams = [v.strip() for k, v in parse_qsl(parts.query, keep_blank_values=True) if k == "team" and v.strip()]
    return [] if any(t in DEPARTMENTS for t in teams) else teams


def queries(link: str) -> list[list[tuple[str, str]]]:
    """The searches the site is asked for one link (§2.3): the site applies one value of a facet at a time (on Nov 23,
    two departments in one query gave the first's results alone), so a facet given several values is one query per
    value, every combination, each with the link's other filters."""
    kept = facets(link)
    names = list(dict.fromkeys(k for k, _ in kept))
    values = [[v for k, v in kept if k == name] for name in names]
    return [list(zip(names, chosen)) for chosen in product(*values)]


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site and the filters it applies, in any order, so the user's jobs.sap.com
    link and the careers.sap.com link holding the same filters are one."""
    return (host_of(link), tuple(sorted(facets(link))))


class Site:
    """The site as one read finds it (§2.3): its host. Nothing is fetched to find it."""

    def __init__(self, host: str):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    found = job_ref(link)
    return Site(found[0] if found is not None else host_of(link))


def fetch(client: httpx.Client, url: str, params: list | None = None) -> tuple[httpx.Response, bytes]:
    """One request at this platform's pace (sites.request, §2.3): the whole response, whose URL tells a job the site
    sent to its error page, and its body."""
    return sites.request(client, url, params, platform=sys.modules[__name__])


def _classes(attrs) -> set[str]:
    return set((dict(attrs).get("class") or "").split())


class _Results(HTMLParser):
    """A results page (§2.3): its `tr.data-row` rows, each its first `a.jobTitle-link` (href and text) and the text of
    each `span.jobLocation` in its `td.colLocation`; the first `span.paginationLabel`'s text; and whether the page
    says it found nothing (`#noresults`)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.label, self.empty, self.table = [], None, False, False
        self._row = self._td = self._into = None
        self._label = None

    def handle_starttag(self, tag, attrs):
        found, classes = dict(attrs), _classes(attrs)
        if found.get("id") == "noresults":
            self.empty = True
        if found.get("id") == "searchresults":
            self.table = True
        if tag == "span" and "paginationLabel" in classes and self.label is None and self._label is None:
            self._label = []
        if tag == "tr" and "data-row" in classes:
            self._row = {"href": None, "title": None, "locations": []}
        if self._row is None:
            return
        if tag == "td":
            self._td = classes
        if tag == "a" and "jobTitle-link" in classes and self._row["href"] is None:
            self._row["href"], self._into = found.get("href") or "", []
        if tag == "span" and "jobLocation" in classes and self._td and "colLocation" in self._td:
            self._row["locations"].append([])

    def handle_endtag(self, tag):
        if tag == "span" and self._label is not None:
            self.label, self._label = " ".join("".join(self._label).split()), None
        if self._row is None:
            return
        if tag == "a" and self._into is not None:
            self._row["title"], self._into = " ".join("".join(self._into).split()), None
        if tag == "td":
            self._td = None
        if tag == "tr":
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._label is not None:
            self._label.append(data)
        if self._into is not None:
            self._into.append(data)
        elif self._row is not None and self._td and "colLocation" in self._td and self._row["locations"]:
            self._row["locations"][-1].append(data)


def _total(label: str | None) -> int | None:
    """The search's total from its label, "Results 1 – 25 of 101"; None when there is no label."""
    found = TOTAL.search(label or "")
    return int(re.sub(r"\D", "", found[1])) if found else None


def _location(names) -> str | None:
    """Every location a job lists, joined with `; `, a repeat dropped (§2.3)."""
    names = (" ".join("".join(n).split()) if isinstance(n, list) else " ".join(n.split()) for n in names)
    return "; ".join(dict.fromkeys(n for n in names if n)) or None


def _id(href: str) -> str:
    found = JOB_PATH.fullmatch(urlsplit(href).path)
    if found is None:
        raise ValueError(f"job link {href!r}")
    return found[1]


def params(query: list, start: int) -> list[tuple[str, str]]:
    """A results page's query as the page's own links send it (§2.3): `q`, the sort, the filters, `startrow`."""
    said = dict(query).get("q", "")
    return [("q", said), *SORT, *(p for p in query if p[0] != "q"), ("startrow", str(start))]


def _page(client: httpx.Client, where: Site, query: list, start: int) -> _Results:
    response, body = fetch(client, home(where.host), params(query, start))
    if response.status_code != 200:
        raise ats.BoardError(f"search: HTTP {response.status_code}", answered=True, status=response.status_code)
    if response.url.path.lower().startswith(ERROR_PAGE):
        raise ats.BoardError("search: the site answered with its error page", answered=True)
    found = _Results()
    found.feed(body.decode("utf-8", errors="replace"))
    found.close()
    if not found.empty and not found.table:
        raise ats.BoardError("search: unexpected response: no results table and no word of none", answered=True)
    return found


def _one(row: dict, host: str) -> dict:
    """A listed row in the canonical shape and `posted` (§2.3). A row carries no description and no date, so `jd` is
    None until its page is read, and `posted` 0 keeps the site's order, newest first."""
    title = ats.required(row["title"], str, "title").strip()
    if not title:
        raise ValueError("title: empty")
    return {"title": title, "location": _location(row["locations"]), "url": posting_url(host, _id(row["href"])),
            "jd": None, "remote": None, "jd_html": None, "posted": 0}


def _read(client: httpx.Client, where: Site, query: list, jobs: dict, errors: list) -> tuple[bool, int]:
    """One query, page after page from startrow 0 (§2.3): (complete, pages). The reading ends at a page with no row or
    one saying it found nothing, one adding no row not already read, or once the label's total is read."""
    seen, read, pages = set(), 0, 0
    while True:
        if pages >= MAX_PAGES:
            return False, pages
        found = _page(client, where, query, read)
        pages += 1
        rows = [] if found.empty else found.rows       # a page that found nothing lists other jobs "for your convenience"
        total, fresh = _total(found.label), 0
        for row in rows:
            key = row["href"] or repr(row)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(row, where.host)
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.host, _id(row["href"] or ""))
                except ats.PARSE_ERRORS:
                    url = None
                if url not in jobs:
                    errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                continue
            jobs.setdefault(p["url"], p)
        read += len(rows)
        if not rows or not fresh or (total is not None and read >= total):
            return True, pages


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search (§2.3): {postings, errors, complete, pages}, each of the link's queries read to its
    end; `complete` is False only when MAX_PAGES ended one. A page that fails raises BoardError, Stopped on a second
    429; a row that won't parse is listed in errors, still on the site; a job two pages or two queries list is one
    posting. A jobs.sap.com link whose teams are none of the site's departments (lost_teams) reads nothing and lists
    why in errors, so it counts toward empty_streak rather than reading every job in the user's country (issue 640)."""
    if lost := lost_teams(link):
        return {"postings": [], "complete": True, "pages": 0, "errors": [
            {"url": None, "error": f"team: {', '.join(lost)} is no careers.sap.com department, so the search isn't read "
                                   "without it"}]}
    where = where or site(client, link)
    jobs, errors, complete, pages = {}, [], True, 0
    for query in queries(link):
        done, read = _read(client, where, query, jobs, errors)
        complete &= done
        pages += read
    return {"postings": list(jobs.values()), "errors": errors, "complete": complete, "pages": pages}


class _Job(HTMLParser):
    """A job's page (§2.3, §5): the text of its first `itemprop="title"`, of each `span.jobGeoLocation`, and the markup
    inside its `span.jobdescription`."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.locations, self.description = None, [], None
        self._title = self._geo = None
        self._markup, self._depth = None, 0

    def handle_starttag(self, tag, attrs):
        if self._markup is not None:
            self._markup.append(self.get_starttag_text())
            self._depth += tag == "span"
            return
        found, classes = dict(attrs), _classes(attrs)
        if found.get("itemprop") == "title" and self.title is None and self._title is None:
            self._title = []
        if tag == "span" and "jobGeoLocation" in classes:
            self._geo = []
        if tag == "span" and "jobdescription" in classes and self.description is None:
            self._markup, self._depth = [], 1

    def handle_startendtag(self, tag, attrs):
        if self._markup is not None:
            self._markup.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if self._markup is not None:
            if tag == "span":
                self._depth -= 1
                if not self._depth:
                    self.description, self._markup = "".join(self._markup).strip(), None
                    return
            self._markup.append(f"</{tag}>")
            return
        if self._title is not None:
            self.title, self._title = " ".join("".join(self._title).split()), None
        if tag == "span" and self._geo is not None:
            self.locations.append("".join(self._geo))
            self._geo = None

    def handle_data(self, data):
        if self._markup is not None:
            self._markup.append(html.escape(data, quote=False))
        if self._title is not None:
            self._title.append(data)
        if self._geo is not None:
            self._geo.append(data)


def _job_page(client: httpx.Client, where: Site, job_id: str) -> _Job:
    """A job's own page (§2.3, §5); a job the site doesn't have, which it sends to its error page, raises BoardError
    with status 404."""
    if not str(job_id).isdigit():
        raise ats.BoardError(f"job details: id {job_id!r}", answered=True, status=404)
    response, body = fetch(client, posting_url(where.host, job_id))
    if response.status_code in (404, 410) or response.url.path.lower().startswith(ERROR_PAGE):
        raise ats.BoardError("job details: no such job", answered=True, status=404)
    if response.status_code != 200:
        raise ats.BoardError(f"job details: HTTP {response.status_code}", answered=True, status=response.status_code)
    found = _Job()
    found.feed(body.decode("utf-8", errors="replace"))
    found.close()
    return found


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its own page: (jd, jd_html) (§2.3)."""
    found = _job_page(client, where, job_id)
    if not found.description or not ats.html_to_text(found.description):
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(found.description), found.description


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its own page, in the canonical shape with its description and every location it lists:
    a link added (§5). Its URL is built from the site and the id, as the reader builds it."""
    found = _job_page(client, where, job_id)
    if not found.title:
        raise ats.BoardError("job details: unexpected response: ValueError: title: empty", answered=True)
    if not found.description or not ats.html_to_text(found.description):
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return {"title": found.title, "location": _location(found.locations), "url": posting_url(where.host, job_id),
            "jd": ats.html_to_text(found.description), "remote": None, "jd_html": found.description}
