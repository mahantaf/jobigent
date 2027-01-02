"""
Radancy's TalentBrew career sites: the user's searches on a company's TalentBrew site read from the results its search
page loads, `GET {lang}/search-jobs/results` with the search the site made of the user's link, a hundred a page under
`CurrentPage`, and a job's description from the job's own page. Implements docs/architecture.md §2.3 (Search boards,
The TalentBrew reader), with the search links of §2.2 and the link shapes of §5 (issue 421).

A TalentBrew site is a company's own host (Disney's `www.disneycareers.com`). Its search page renders on the server,
and its script asks the results call for every page after the first, sending what the page's `#search-results` and
`#search-filters` sections carry in their data attributes: the keywords, the place and its radius, the organization,
the facets (recorded in Playwright from the user's link on Nov 23). The reader does as the page does: it reads the search page
of the user's link once, so the site itself reads the link (its keywords, a place typed into it and its radius), then asks the
results call from page 1 with that search, newest first. The user's link's `glat` and `glon` are the visitor's place, which
the site uses only to order the first page it renders: the results call never carries them, and they change no
result. The page's markup never leaves this module; the pace is ats/sites.py's.
"""

import html
import re
import sys
import time
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "talentbrew"
PAGE = 100                                           # results a page (§2.3): the site's page asks 10, and answers 100
SORT = (("SortCriteria", "5"), ("SortDirection", "1"))   # the site's own "Date Posted (Descending)", newest first
RESULTS_TYPE = "1"                                   # jobs only, as the page's own call for a later page asks (§2.3)
AMBIENT = {"glat", "glon"}                           # the visitor's place: orders the first page, filters nothing
PAGING = {"p"}                                       # a page of the same search (§2.2)
ALIASES = {"disneycareers.com": "www.disneycareers.com"}   # a host the site redirects to its own (§2.3)
HOSTS = {"www.disneycareers.com", *ALIASES}          # where any search-jobs path is a search link (§2.2)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LANG = r"(?:/[a-z]{2}(?:-[a-z]{2,4})?)?"             # the site's language, /en or /pt-br, or none (§2.2, §5)
SEARCH_PATH = re.compile(rf"{LANG}/search-jobs(?:/.*)?", re.I)
SEARCH_ORG = re.compile(r"/search-jobs(?:/[^/]+)*?/\d+/\d+(?:/.*)?/?$", re.I)   # .../{org}/{search type}[/...]
JOB_PATH = re.compile(rf"{LANG}/job/[^/]+/[^/]+/(\d+)/(\d+)/?", re.I)          # /job/{place}/{title}/{org}/{id}
JOB_ID = re.compile(r"(\d+)/(\d+)")                  # what the reader calls a job's id: {org}/{id} (§2.3, §5)
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
POSTED = re.compile(r"([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2}),\s*(\d{4})")      # "Nov. 13, 2026", "May 5, 2026"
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
    """A search link (§2.2): `[/{lang}]/search-jobs..` on a host of HOSTS; on any other host, one naming the site's
    organization as the site's own links do, `/search-jobs/../{org}/{search type}..` or an `orgIds` parameter."""
    parts = _parts(url)
    if parts is None or SEARCH_PATH.fullmatch(parts.path) is None:
        return False
    if parts.hostname.lower() in HOSTS:
        return True
    names = {k.lower() for k, _ in parse_qsl(parts.query, keep_blank_values=True)}
    return SEARCH_ORG.search(parts.path) is not None or "orgids" in names


def host_of(link: str) -> str:
    """The site a link is on, its `ats_slug`: its host, lower case, a host the site redirects read as its own (§2.3)."""
    host = _parts(link).hostname.lower()
    return ALIASES.get(host, host)


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, id) for a job link (§5): `[/{lang}]/job/{place}/{title}/{org}/{id}` on any host, any slugs, any query;
    the id is `{org}/{id}`, the two numbers that name the job on the site. None for anything else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return host_of(url), f"{found[1]}/{found[2]}"


def home(host: str) -> str:
    return f"https://{host}/search-jobs"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/job/-/-/{org}/{id}`. The site answers any place
    and title before the numbers, and its language's page, so neither is stored."""
    return f"https://{host}/job/-/-/{job_id}"


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site, the path as the site reads it (its case, its language prefix,
    a trailing / and percent-encoding aside), and the query in any order, the visitor's place (`glat`, `glon`) and the
    page (`p`) aside."""
    parts = _parts(link)
    path = re.sub(rf"^{LANG}(?=/search-jobs)", "", unquote(parts.path), flags=re.I).rstrip("/").lower()
    said = sorted((k.lower(), v.strip()) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                  if k.lower() not in AMBIENT | PAGING and v.strip())
    return (host_of(link), path, tuple(said))


class Site:
    """The site as one read finds it (§2.3): its host. Nothing is fetched to find it; each search reads its own page."""

    def __init__(self, host: str):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    found = job_ref(link)
    return Site(found[0] if found is not None else host_of(link))


def fetch(client: httpx.Client, url: str, params: list | None = None, *, headers: dict | None = None):
    """One request at this platform's pace (sites.request, §2.3): the whole response and its body."""
    return sites.request(client, url, params, platform=sys.modules[__name__], headers=headers)


# ------------------------------------------------------------- the search the site made of a link

class _Search(HTMLParser):
    """A search page's sections (§2.3): the data attributes of `section#search-results` and of
    `section#search-filters`, and each checked, enabled `input.filter-checkbox`, as the page's script reads them."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = self.filters = None
        self.checked = []

    def handle_starttag(self, tag, attrs):
        found = dict(attrs)
        data = {k[5:]: v or "" for k, v in attrs if k.startswith("data-")}
        if tag == "section" and found.get("id") == "search-results" and self.results is None:
            self.results = data
        elif tag == "section" and found.get("id") == "search-filters" and self.filters is None:
            self.filters = data
        elif (tag == "input" and "filter-checkbox" in (found.get("class") or "").split() and "checked" in found
              and "disabled" not in found):
            self.checked.append(data)

    handle_startendtag = handle_starttag


def _number(value: str | None) -> str | None:
    """A data attribute as the page's script reads a number: its leading integer, else nothing (§2.3)."""
    found = re.match(r"\s*(-?\d+)", value or "")
    return found[1] if found else None


def _decimal(value: str | None) -> str | None:
    """A coordinate as the page's script sends one, to five places, else nothing (§2.3)."""
    try:
        return f"{float(value):.5f}" if value not in (None, "") else None
    except ValueError:
        return None


def query(page: _Search) -> list[tuple[str, str]]:
    """The results call's search, as the page's script builds it from its sections (§2.3), each blank value left
    out, without the page, its size and the sort, which the reader sets."""
    r, f = page.results, page.filters or {}
    said = [
        ("ActiveFacetID", _number(r.get("active-facet-id"))),
        ("Distance", _number(r.get("distance"))),
        ("RadiusUnitType", _number(f.get("radius-unit-type"))),
        ("Keywords", r.get("keywords")),
        ("Location", r.get("location")),
        ("Latitude", _decimal(r.get("latitude"))),
        ("Longitude", _decimal(r.get("longitude"))),
        ("ShowRadius", r.get("show-radius")),
        ("IsPagination", "False"),
        ("CustomFacetName", r.get("custom-facet-name")),
        ("FacetTerm", r.get("facet-term")),
        ("FacetType", _number(r.get("facet-type"))),
    ]
    for i, box in enumerate(page.checked):
        said += [(f"FacetFilters[{i}].ID", box.get("id")), (f"FacetFilters[{i}].FacetType", box.get("facet-type")),
                 (f"FacetFilters[{i}].Count", box.get("count")), (f"FacetFilters[{i}].Display", box.get("display")),
                 (f"FacetFilters[{i}].IsApplied", "true"), (f"FacetFilters[{i}].FieldName", box.get("field-name"))]
    said += [
        ("SearchResultsModuleName", r.get("search-results-module-name")),
        ("SearchFiltersModuleName", f.get("search-filters-module-name")),
        ("SearchType", _number(r.get("search-type"))),
        ("CategoryFacetTerm", r.get("category-facet-term")),
        ("CategoryFacetType", _number(r.get("category-facet-type"))),
        ("LocationFacetTerm", r.get("location-facet-term")),
        ("LocationFacetType", _number(r.get("location-facet-type"))),
        ("KeywordType", r.get("keyword-type")),
        ("LocationType", r.get("location-type")),
        ("LocationPath", r.get("location-path")),
        ("OrganizationIds", r.get("organization-ids")),
        ("PostalCode", r.get("postal-code")),
        ("ResultsType", RESULTS_TYPE),
        ("fc", f.get("filtered-categories")), ("fl", f.get("filtered-locations")),
        ("fcf", f.get("filtered-custom-facet")), ("afc", f.get("filtered-advanced-categories")),
        ("afl", f.get("filtered-advanced-locations")), ("afcf", f.get("filtered-advanced-custom-facet")),
    ]
    return [(k, v) for k, v in said if v not in (None, "")]


def _link(link: str) -> tuple[str, list[tuple[str, str]]]:
    """The user's link as it is asked of the site: (its page, its query), its fragment and the page number aside, a host the
    site redirects read as its own (§2.3)."""
    parts = _parts(link)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in PAGING]
    return urlunsplit(("https", host_of(link), parts.path or "/", "", "")), kept


def made(client: httpx.Client, link: str) -> tuple[str, list[tuple[str, str]]]:
    """The search the site made of a link (§2.3): (the results call's path, its search), read from the link's own
    page. A page that isn't a 200, or holds no `#search-results` section, fails the search."""
    response, body = fetch(client, *_link(link))
    if response.status_code != 200:
        raise ats.BoardError(f"search page: HTTP {response.status_code}", answered=True, status=response.status_code)
    page = _Search()
    page.feed(body.decode("utf-8", errors="replace"))
    page.close()
    if page.results is None:
        raise ats.BoardError("search page: unexpected response: no #search-results section", answered=True)
    path = page.results.get("ajax-url") or ""
    if not path.startswith("/") or path.startswith("//"):
        raise ats.BoardError(f"search page: unexpected response: results call {path!r}", answered=True)
    return path, query(page)


# ------------------------------------------------------------- a results page

class _Results(HTMLParser):
    """A results call's `results` (§2.3): `section#search-results`'s total pages, current page and total jobs; each
    `li` of `ul#search-results-jobs` with its first `a[data-job-id]`'s href, its `h2`'s text, its `span.job-location`'s
    and its `span.job-date-posted`'s; and whether it says it found nothing (`#no-results`)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.section, self.rows, self.empty, self.listing = None, [], False, False
        self._row = self._into = None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        found = dict(attrs)
        if tag == "section" and found.get("id") == "search-results" and self.section is None:
            self.section = {k[5:]: v or "" for k, v in attrs if k.startswith("data-")}
        if found.get("id") == "no-results":
            self.empty = True
        if tag == "ul" and found.get("id") == "search-results-jobs":
            self.listing, self._depth = True, 0
        if not self.listing:
            return
        if tag == "ul":
            self._depth += 1
        if tag == "li" and self._depth == 1 and self._row is None:
            self._row = {"href": None, "title": None, "location": None, "posted": None}
        if self._row is None:
            return
        classes = (found.get("class") or "").split()
        if tag == "a" and "data-job-id" in found and self._row["href"] is None:
            self._row["href"] = found.get("href") or ""
        elif tag == "h2" and self._row["title"] is None:
            self._into = ("title", [])
        elif tag == "span" and "job-location" in classes and self._row["location"] is None:
            self._into = ("location", [])
        elif tag == "span" and "job-date-posted" in classes and self._row["posted"] is None:
            self._into = ("posted", [])

    def handle_endtag(self, tag):
        if not self.listing:
            return
        if self._into is not None and tag in ("h2", "span"):
            self._row[self._into[0]], self._into = "".join(self._into[1]), None
        if tag == "li" and self._depth == 1 and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        if tag == "ul":
            self._depth -= 1
            if not self._depth:
                self.listing = False

    def handle_data(self, data):
        if self._into is not None:
            self._into[1].append(data)


def _location(text: str | None) -> str | None:
    """Every location a job lists, the site's ` / ` between them, joined with `; `, each run of spaces one, a repeat
    dropped (§2.3)."""
    names = (" ".join(n.split()) for n in (text or "").split(" / "))
    return "; ".join(dict.fromkeys(n for n in names if n)) or None


def _posted(text: str | None) -> int:
    """The day the site says a job was posted, "Nov. 13, 2026", as a day number, newest the largest; 0 when it says
    none it can read (§2.3)."""
    found = POSTED.search(text or "")
    try:
        return date(int(found[3]), MONTHS[found[1].lower()], int(found[2])).toordinal() if found else 0
    except (KeyError, ValueError):
        return 0


def _id(href: str) -> str:
    found = JOB_PATH.fullmatch(urlsplit(href).path)
    if found is None:
        raise ValueError(f"job link {href!r}")
    return f"{found[1]}/{found[2]}"


def _one(row: dict, host: str) -> dict:
    """A listed row in the canonical shape and `posted` (§2.3). A row carries no description, so `jd` is None until
    its page is read."""
    title = " ".join(ats.required(row["title"], str, "title").split())
    if not title:
        raise ValueError("title: empty")
    return {"title": title, "location": _location(row["location"]), "url": posting_url(host, _id(row["href"])),
            "jd": None, "remote": None, "jd_html": None, "posted": _posted(row["posted"])}


def params(search: list, number: int) -> list[tuple[str, str]]:
    """A results call's query (§2.3): the page, its size, the search, the sort."""
    return [("CurrentPage", str(number)), ("RecordsPerPage", str(PAGE)), *search, *SORT]


def _page(client: httpx.Client, where: Site, path: str, search: list, number: int) -> tuple[_Results, bool]:
    """One results page: (its parsed results, the call's own word whether it holds jobs)."""
    response, body = fetch(client, f"https://{where.host}{path}", params(search, number),
                           headers={"X-Requested-With": "XMLHttpRequest"})
    data = sites.as_json(response.status_code, body, "search")
    if not isinstance(data, dict) or not isinstance(data.get("results"), str):
        raise ats.BoardError("search: unexpected response: no results", answered=True)
    found = _Results()
    found.feed(data["results"])
    found.close()
    if found.section is None:
        raise ats.BoardError("search: unexpected response: no #search-results section", answered=True)
    return found, data.get("hasJobs") is not False


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search (§2.3): {postings, errors, complete, pages}. The link's own page first, for the search
    the site made of it, then the results call page after page from 1; the reading ends at a page saying it found
    nothing or listing no job, one adding no job not already read, or once the site's total pages are read, and at
    MAX_PAGES at most, which leaves it unfinished. A page that fails raises BoardError, Stopped on a second 429; a row
    that won't parse is listed in errors, still on the site; a job two pages list is one posting."""
    where = where or site(client, link)
    path, said = made(client, link)
    jobs, errors, seen, number = {}, [], set(), 0
    while True:
        if number >= MAX_PAGES:
            return {"postings": list(jobs.values()), "errors": errors, "complete": False, "pages": number}
        number += 1
        found, listed = _page(client, where, path, said, number)
        rows = found.rows if listed and not found.empty else []
        fresh = 0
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
        total = _number(found.section.get("total-pages"))
        if not rows or not fresh or (total is not None and number >= int(total)):
            return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": number}


# ------------------------------------------------------------- a job's page

class _Job(HTMLParser):
    """A job's page (§2.3, §5): the first `h1` inside the `div.job-description` naming the job (`data-job-id`), the
    text of its first `span.job-location` after its label (`<b>Location</b>`), and the markup inside its first
    `div.ats-description__content` and its first `div.ats-description`."""

    WANTED = ("ats-description__content", "ats-description")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = self.location = None
        self.job_ids = set()                         # each `data-job-id` its `div.job-description`s name (issue 640)
        self.description = {}                        # its class -> the markup inside it
        self._in_job = False
        self._title = self._location = None
        self._open = []                              # [class, markup, depth] for each div being read

    def handle_starttag(self, tag, attrs):
        for held in self._open:
            held[1].append(self.get_starttag_text())
            held[2] += tag == "div"
        found = dict(attrs)
        classes = (found.get("class") or "").split()
        if tag == "div" and "job-description" in classes and "data-job-id" in found:
            self._in_job = True
            self.job_ids.add((found["data-job-id"] or "").strip())
        if tag == "h1" and self._in_job and self.title is None and self._title is None:
            self._title = []
        if tag == "span" and "job-location" in classes and self.location is None and self._location is None:
            self._location = []
        for name in self.WANTED:
            if tag == "div" and name in classes and name not in self.description and name not in [h[0] for h in self._open]:
                self._open.append([name, [], 1])

    def handle_startendtag(self, tag, attrs):
        for held in self._open:
            held[1].append(self.get_starttag_text())

    def handle_endtag(self, tag):
        for held in list(self._open):
            held[2] -= tag == "div"
            if not held[2]:
                self.description[held[0]] = "".join(held[1]).strip()
                self._open.remove(held)
            else:
                held[1].append(f"</{tag}>")
        if tag == "h1" and self._title is not None:
            self.title, self._title = " ".join("".join(self._title).split()), None
        if tag == "b" and self._location is not None:
            self._location = []                      # the label ends here: what follows is the place
        if tag == "span" and self._location is not None:
            self.location, self._location = "".join(self._location), None

    def handle_data(self, data):
        for held in self._open:
            held[1].append(html.escape(data, quote=False))
        if self._title is not None:
            self._title.append(data)
        if self._location is not None:
            self._location.append(data)

    def markup(self) -> str | None:
        return self.description.get("ats-description__content") or self.description.get("ats-description")


def _job_page(client: httpx.Client, where: Site, job_id: str) -> _Job:
    """A job's own page (§2.3, §5); a job the site doesn't have (404 or 410) raises BoardError with status 404."""
    if JOB_ID.fullmatch(str(job_id)) is None:
        raise ats.BoardError(f"job details: id {job_id!r}", answered=True, status=404)
    response, body = fetch(client, posting_url(where.host, job_id))
    if response.status_code in (404, 410):
        raise ats.BoardError("job details: no such job", answered=True, status=404)
    if response.status_code != 200:
        raise ats.BoardError(f"job details: HTTP {response.status_code}", answered=True, status=response.status_code)
    found = _Job()
    found.feed(body.decode("utf-8", errors="replace"))
    found.close()
    return found


def _described(found: _Job) -> tuple[str, str]:
    markup = found.markup()
    if not markup or not ats.html_to_text(markup):
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(markup), markup


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its own page: (jd, jd_html) (§2.3)."""
    return _described(_job_page(client, where, job_id))


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its own page, in the canonical shape with its description and every location it lists:
    a link added (§5). Its URL is built from the site and the id, as the reader builds it. Off HOSTS, where a link's
    shape alone doesn't say the site is TalentBrew's, a page whose `div.job-description` doesn't name the job
    (`data-job-id`, the id's last number) is no TalentBrew site's, sites.NotASite (issue 640)."""
    found = _job_page(client, where, job_id)
    if where.host not in HOSTS and str(job_id).rsplit("/", 1)[-1] not in found.job_ids:
        raise sites.NotASite("TalentBrew")
    if not found.title:
        raise ats.BoardError("job details: unexpected response: ValueError: title: empty", answered=True)
    jd, jd_html = _described(found)
    return {"title": found.title, "location": _location(found.location), "url": posting_url(where.host, job_id),
            "jd": jd, "remote": None, "jd_html": jd_html}
