"""
Apple's career site, jobs.apple.com: the user's searches on it read through the JSON its search page calls, `POST
/api/v1/search`, page by page to its end, and a job's description from its details call, `/api/v1/jobDetails/{id}`.
Implements docs/architecture.md §2.3 (Search boards, The Apple reader), with the search links of §2.2 and the link
shapes of §5 (issue 392).

A search link is the page the user filtered, `https://jobs.apple.com/{locale}/search?{query}`, kept as the user gave it
(company.searches, §1). Recorded in Playwright from the user's links on Nov 22, the page asks `/api/v1/CSRFToken` for a token
(the `x-apple-csrf-token` header of an empty 200) and sends it with each search, a JSON body: `query` the user's `search`,
`filters.locations` each `location` of the user's link as `postLocation-{code}`, `page` from 1, `locale` the link's, and
`sort`. The reader sends `sort` `newest` whatever the user's link says: sorted by relevance, the pages repeat some results and
skip others (8 of 780 skipped on Nov 22), sorted newest every result came once. A link with any other filter fails its
search rather than being read wider than the user asked. A result is one location of a role: a role in three cities is three
results sharing a `positionId`, and the reader stores the role once, every location joined. The JSON never leaves
this module; the pace is ats/sites.py's.
"""

import html
import re
import sys
import time
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "apple"
HOST = "jobs.apple.com"                              # the site's host, its ats_slug (§2.3)
HOSTS = {"jobs.apple.com"}                           # the host its links come on (§2.2, §5)
PAGE = 20                                            # results a page: the site sets it (§2.3)
SORT = "newest"                                      # the one order its pages hold steady in (§2.3)
LOCALE = "en-us"                                     # a job's page and details, the canonical URL's (§5)
FORMAT = {"longDate": "MMMM D, YYYY", "mediumDate": "MMM D, YYYY"}   # as the page sends it
KEPT = {"search", "location"}                        # the filters the reader reads from the user's link (§2.3)
SET = {"page", "sort"}                               # the user's link's parameters the reader sets itself (§2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LOCALE_PART = r"(?:[a-z]{2}(?:-[a-z]{2,4})?/)?"
SEARCH_PATH = re.compile(rf"/{LOCALE_PART}search/?", re.I)
JOB_PATH = re.compile(rf"/{LOCALE_PART}details/(?:[A-Z]+-)?(\d+)(?:-[0-9A-Za-z]+)?(?:/[^/]*)?/?", re.I)
ROLE_ID = re.compile(r"(?:[A-Z]+-)?(\d+)(?:-[0-9A-Za-z]+)?")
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
    if parts.scheme.lower() not in ("http", "https") or host not in HOSTS:
        return None
    return parts


def recognized(url: str) -> bool:
    """A search link (§2.2): `/{locale}/search` on jobs.apple.com."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(host, role id) for a job link (§5): `/{locale}/details/{id}`, the id with or without its location's suffix
    (`200678312-0836`) and the title after it; None for anything else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return HOST, found[1]


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{host}/{LOCALE}/search"


def posting_url(host: str, job_id) -> str:
    """A role's own page, the canonical URL (§2.3, §5): `https://jobs.apple.com/en-us/details/{id}`, its role id."""
    return f"https://{host}/{LOCALE}/details/{job_id}"


def _locale(link: str) -> str:
    parts = _parts(link)
    segs = [s for s in (parts.path if parts else "").split("/") if s]
    return segs[0].lower() if len(segs) == 2 else LOCALE


def _query(link: str) -> list[tuple[str, str]]:
    parts = _parts(link)
    return parse_qsl(parts.query if parts else "", keep_blank_values=True)


def _codes(value: str) -> list[str]:
    """`united-states-USA cupertino-CUP` (a `+` read as a space) as the page reads it: each one's code, after its last
    hyphen."""
    return [v.rsplit("-", 1)[-1] for v in value.split() if v.rsplit("-", 1)[-1]]


def filters(link: str) -> dict:
    """The user's link as the search request's body asks it (§2.3), `page` aside: {query, locations}. A parameter the reader
    doesn't read raises BoardError, so the search fails rather than being read wider than the user's link."""
    query, locations = "", []
    for key, value in _query(link):
        if key == "search":
            query = value.strip()
        elif key == "location":
            locations += [f"postLocation-{code}" for code in _codes(value) if f"postLocation-{code}" not in locations]
        elif key not in SET:
            raise ats.BoardError(f"search: a filter the reader doesn't read: {key}", answered=True)
    return {"query": query, "locations": locations}


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the link's locale, which the search sends (en-us when the link names
    none, issue 640), and the filters, in any order, `page` and `sort` aside."""
    return HOST, _locale(link), tuple(sorted((k, " ".join(sorted(_codes(v))) if k == "location" else v)
                                             for k, v in _query(link) if k not in SET))


class Site:
    """The site as one read finds it (§2.3): its host, and the token its search page asks for, once a search needs it."""

    def __init__(self, host: str = HOST):
        self.host = host
        self.token = None


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def _token(client: httpx.Client, where: Site) -> str:
    """The token the search page asks for before it searches (§2.3); "" when the 200 carries none, so the search is sent
    without one, as it answered on Nov 22."""
    response, _ = sites.request(client, f"https://{where.host}/api/v1/CSRFToken", platform=sys.modules[__name__])
    if response.status_code != 200:
        raise ats.BoardError(f"token: HTTP {response.status_code}", answered=True, status=response.status_code)
    return response.headers.get("x-apple-csrf-token", "")


def _role_id(job: dict) -> str:
    for field in ("positionId", "jobNumber", "id"):
        found = job.get(field)
        if isinstance(found, str) and (m := ROLE_ID.fullmatch(found.strip())) is not None:
            return m[1]
    raise ValueError(f"positionId {job.get('positionId')!r}")


def _place(place: dict) -> str:
    """One location by its name, its state and its country, a repeat dropped ("Cupertino, California, United States")."""
    names = []
    for key in ("name", "stateProvince", "countryName"):
        value = place.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in names:
            names.append(value.strip())
    return ", ".join(names)


def _places(job: dict) -> list[str]:
    found = job.get("locations")
    return [n for n in (_place(p) for p in (found if isinstance(found, list) else []) if isinstance(p, dict)) if n]


def _remote(job: dict) -> bool | None:
    """Its `homeOffice` (§2.3): true a home office role, false one at its location; else None."""
    found = job.get("homeOffice")
    return found if isinstance(found, bool) else None


def _posted(job: dict) -> float:
    try:
        return datetime.fromisoformat(job["postDateInGMT"].replace("Z", "+00:00")).timestamp()
    except (KeyError, TypeError, ValueError, AttributeError):
        return 0


SECTIONS = (("jobSummary", "Summary"), ("description", "Description"), ("responsibilities", "Responsibilities"),
            ("minimumQualifications", "Minimum Qualifications"),
            ("preferredQualifications", "Preferred Qualifications"))   # the job page's order and headings


def _text(value: str) -> str:
    """A plain-text field as HTML: each line a paragraph."""
    return "".join(f"<p>{html.escape(line.strip())}</p>" for line in value.splitlines() if line.strip())


def _footers(job: dict) -> list[str]:
    """Each location's footers (Pay & Benefits, EEO Statement, ..) in their order, each text once."""
    out, seen = [], set()
    found = job.get("postingFooters")
    for footer in found if isinstance(found, list) else []:
        texts = footer.get("localizations") if isinstance(footer, dict) else None
        items = (texts.get("en_US") or next(iter(texts.values()), None)) if isinstance(texts, dict) and texts else None
        for item in sorted((i for i in items if isinstance(i, dict)) if isinstance(items, list) else [],
                           key=lambda i: i.get("displayOrder") if isinstance(i.get("displayOrder"), int) else 0):
            name, content = item.get("name"), item.get("content")
            if isinstance(content, str) and content.strip() and content not in seen:
                seen.add(content)
                out.append(f"<h2>{html.escape(name if isinstance(name, str) else '')}</h2>{content}")
    return out


def _described(job: dict) -> str | None:
    """The job's description as its page shows it, one HTML text: Summary, Description, Responsibilities, the
    qualifications, each under its heading, then its footers; None when it carries no description (§2.3)."""
    if not isinstance(job.get("description"), str) or not job["description"].strip():
        return None
    out = [f"<h2>{heading}</h2>{_text(job[field])}" for field, heading in SECTIONS
           if isinstance(job.get(field), str) and job[field].strip()]
    return "".join(f"<div>{part}</div>" for part in out + _footers(job))


def _one(job: dict, host: str) -> dict:
    """A listed result in the canonical shape, its description its jd when it carries one (no search result did on
    Nov 22), and `posted`, for the order descriptions are fetched in (§2.3)."""
    ats.required(job, dict, "job")
    title = ats.required(job["postingTitle"], str, "title").strip()
    described = _described(job)
    places = _places(job)
    return {"title": title, "location": "; ".join(dict.fromkeys(places)) or None, "url": posting_url(host, _role_id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job),
            "jd_html": described, "posted": _posted(job)}


def _merged(p: dict, other: dict) -> None:
    """Another location of a role already read joins it (§2.3): its location added, `remote` kept only if they agree."""
    places = [s for s in (p["location"] or "").split("; ") + (other["location"] or "").split("; ") if s]
    p["location"] = "; ".join(dict.fromkeys(places)) or None
    if p["remote"] != other["remote"]:
        p["remote"] = None
    if p["jd"] is None and other["jd"] is not None:
        p["jd"], p["jd_html"] = other["jd"], other["jd_html"]
    p["posted"] = max(p["posted"], other["posted"])


def _page(client: httpx.Client, where: Site, asked: dict, locale: str, page: int) -> tuple[list, int | None]:
    if where.token is None:
        where.token = _token(client, where)
    body = {"query": asked["query"], "filters": {"locations": asked["locations"]} if asked["locations"] else {},
            "page": page, "locale": locale, "sort": SORT, "format": FORMAT}
    headers = {"browserlocale": locale, "locale": locale.split("-")[0] + "_" + locale.split("-")[-1].upper()}
    if where.token:
        headers["x-apple-csrf-token"] = where.token
    status, reply = fetch(client, f"https://{where.host}/api/v1/search", post=body, headers=headers)
    data = sites.as_json(status, reply, "search")
    try:
        res = ats.required(ats.required(data, dict, "reply")["res"], dict, "res")
        found = ats.required(res["searchResults"], list, "searchResults")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    total = res.get("totalRecords")
    return found, total if isinstance(total, int) and not isinstance(total, bool) else None


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from 1, sorted newest (§2.3): {postings, errors, complete, pages},
    a role listed in several locations one posting. The reading ends at a page with no result, one shorter than the
    first, one adding no result not already read, or once `totalRecords` results are read; `complete` is False only
    when MAX_PAGES ended it. A page that fails raises BoardError, Stopped on a second 429; a result that won't parse is
    listed in errors, still on the site."""
    where = where or site(client, link)
    asked, locale = filters(link), _locale(link)
    roles, errors, seen, read, size, total, pages = {}, [], set(), 0, None, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": list(roles.values()), "errors": errors, "complete": False, "pages": pages}
        found, said = _page(client, where, asked, locale, pages + 1)
        pages += 1
        total = total if total is not None else said
        fresh = 0
        for job in found:
            entry = job.get("id") if isinstance(job, dict) else None
            key = entry if isinstance(entry, str) else repr(job)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(job, where.host)
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.host, _role_id(job))
                except ats.PARSE_ERRORS:
                    url = None
                if url not in roles:
                    errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                continue
            if not p["title"]:
                errors.append({"url": p["url"], "error": "ValueError: title: empty"})
            elif p["url"] in roles:
                _merged(roles[p["url"]], p)
            else:
                roles[p["url"]] = p
        size = size or len(found)
        read += len(found)
        if not found or not fresh or len(found) < size or (total is not None and read >= total):
            return {"postings": list(roles.values()), "errors": errors, "complete": True, "pages": pages}


def _details(client: httpx.Client, where: Site, job_id: str) -> dict:
    """A role's details call (§2.3, §5); one the site doesn't have answers 404, BoardError with status 404."""
    status, body = fetch(client, f"https://{where.host}/api/v1/jobDetails/{job_id}", [("locale", LOCALE)],
                         headers={"browserlocale": LOCALE, "locale": LOCALE})
    data = sites.as_json(status, body, "job details")
    try:
        return ats.required(ats.required(data, dict, "reply")["res"], dict, "res")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed role's description, from its details call: (jd, jd_html) (§2.3)."""
    described = _described(_details(client, where, job_id))
    if described is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One role read alone from its details call, in the canonical shape with its description and every location it
    lists: a link added (§5)."""
    try:
        posting = _one(_details(client, where, job_id), where.host)
        if not posting["title"]:
            raise ValueError("title: empty")
        if posting["jd"] is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
