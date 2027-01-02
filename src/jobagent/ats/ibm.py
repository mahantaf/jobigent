"""
IBM's career site, www.ibm.com/careers: the user's search on it read through the search API its search page calls, `POST
https://www-api.ibm.com/search/api/v2`, page by page to its end, each result carrying its whole description. Implements
docs/architecture.md §2.3 (Search boards, The IBM reader), with the search links of §2.2 and the link shapes of §5
(issue 417).

A search link is the page the user filtered, `https://www.ibm.com/careers/search?{query}`, kept as the user gave it
(company.searches, §1): each filter a `field_keyword_{NN}[{i}]` parameter (the user's job areas `field_keyword_08`, the user's levels
`field_keyword_18`, the user's country `field_keyword_05`), a keyword `q`, the page's own page number `p`. Recorded in
Playwright from the user's link on Nov 23, the page sends an Elasticsearch body to the search API, `appId` `careers`, `scopes`
`careers2`: `post_filter` every value of one field any of them (`bool.should` of `term`s), every field all of them
(`bool.must`), `q` a `simple_query_string`, `size` 30 and `from` the offset. The reader sends the same, sorted by `_id`
whatever the page sorts by: the page sorts by `_score` and `pageviews`, which tie at 0 on a filter with no keyword, and
two reads of one page listed different jobs; sorted by `_id` the 721 came once each. A link with a parameter beyond
those fails its search rather than being read wider than the user asked. A result's `body` is the job's whole description,
plain text, so no job's own page is read: careers.ibm.com, where the job's page is, answers a plain client with an AWS
WAF challenge (a 202 with no body, `x-amzn-waf-action: challenge`), and a job read alone, or one whose result carries
no body, is asked of the same API by its id. The JSON never leaves this module; the pace is ats/sites.py's.
"""

import re
import sys
import time
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "ibm"
HOST = "www.ibm.com"                                 # the site's host, its ats_slug (§2.3)
HOSTS = {"www.ibm.com", "ibm.com"}                   # the hosts its search links come on (§2.2)
JOB_HOST = "careers.ibm.com"                         # the host a job's page is on (§5)
API = "https://www-api.ibm.com/search/api/v2"        # the search API the page calls (§2.3)
PAGE = 30                                            # results a page, as the site's own page asks (§2.3)
SORT = [{"_id": "asc"}]                              # the one order its pages hold steady in (§2.3)
FIELDS = ["_id", "title", "url", "body", "language", "field_keyword_05", "field_keyword_17", "field_keyword_19",
          "field_keyword_21", "field_text_01"]       # what a result is asked for: `body` is its description (§2.3)
SET = {"p"}                                          # the user's link's parameters that only page it (§2.2, §2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
SEARCH_PATH = re.compile(r"/careers/search/?", re.I)
JOB_PATH = re.compile(r"(?:/[a-z]{2}_[a-z]{2})?/careers/JobDetail/?", re.I)   # with or without its locale, /en_US
FILTER = re.compile(r"(field_keyword_\d+)(?:\[\d*\])?")   # one filter value, `field_keyword_08[1]` (§2.3)
QUERY_FIELDS = ["keywords^1", "body^1", "url^2", "description^2", "h1s_content^2", "title^3", "field_text_01"]
NO_CITY = "No City, "                                # a result's place with no city, `No City, US` (§2.3)
MANY = "Multiple Cities"                             # a result listed in several cities, each in field_keyword_21
REMOTE = {"remote": True, "hybrid": False, "onsite": False, "on-site": False}   # field_keyword_17 (§2.3)
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


def _parts(url: str, hosts):
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host not in hosts:
        return None
    return parts


def recognized(url: str) -> bool:
    """A search link (§2.2): `/careers/search` on www.ibm.com or ibm.com."""
    parts = _parts(url, HOSTS)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, job id) for a job link (§5): `/careers/JobDetail?jobId={id}` on careers.ibm.com, with or without its
    locale (`/en_US/careers/JobDetail`, where the site redirects) and with any other query; None for anything else."""
    parts = _parts(url, {JOB_HOST})
    if parts is None or JOB_PATH.fullmatch(parts.path) is None:
        return None
    found = parse_qs(parts.query).get("jobId", [""])[0].strip()
    return (HOST, found) if found.isascii() and found.isdigit() else None


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{host}/careers/search"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://careers.ibm.com/careers/JobDetail?jobId={id}`."""
    return f"https://{JOB_HOST}/careers/JobDetail?jobId={job_id}"


def _query(link: str) -> list[tuple[str, str]]:
    parts = _parts(link, HOSTS)
    return parse_qsl(parts.query if parts else "", keep_blank_values=True)


def filters(link: str) -> dict:
    """The user's link as the search's body asks it (§2.3), `p` aside: {query, fields}, `fields` each field's values in the user's
    link's order. A parameter the reader doesn't read raises BoardError, so the search fails rather than being read
    wider than the user's link."""
    query, fields = "", {}
    for key, value in _query(link):
        if key == "q":
            query = value.strip()
        elif (found := FILTER.fullmatch(key)) is not None:
            if value.strip() and value.strip() not in fields.setdefault(found[1], []):
                fields[found[1]].append(value.strip())
        elif key not in SET:
            raise ats.BoardError(f"search: a filter the reader doesn't read: {key}", answered=True)
    return {"query": query, "fields": {k: v for k, v in fields.items() if v}}


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): `q`, and each filter's values in any order of their indexes, `p`
    aside."""
    out = []
    for key, value in _query(link):
        found = FILTER.fullmatch(key)
        if key not in SET:
            out.append((found[1] if found is not None else key, value.strip()))
    return HOST, tuple(sorted(set(out)))


def _term(field: str, values: list[str]) -> dict:
    terms = [{"term": {field: v}} for v in values]
    return terms[0] if len(terms) == 1 else {"bool": {"should": terms}}


def body(asked: dict, start: int, size: int = PAGE) -> dict:
    """The search request as the site's page sends it (§2.3), from `start`, sorted by `_id`, asking each result's
    description."""
    must = [{"simple_query_string": {"query": asked["query"], "fields": QUERY_FIELDS}}] if asked["query"] else []
    out = {"appId": "careers", "scopes": ["careers2"], "query": {"bool": {"must": must}}}
    if asked["fields"]:
        out["post_filter"] = {"bool": {"must": [_term(f, v) for f, v in asked["fields"].items()]}}
    return {**out, "size": size, "from": start, "sort": SORT, "lang": "zz", "localeSelector": {},
            "sm": {"query": asked["query"], "lang": "zz"}, "_source": FIELDS}


class Site:
    """The site as one read finds it (§2.3): its host."""

    def __init__(self, host: str = HOST):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def _hits(client: httpx.Client, sent: dict, what: str) -> tuple[list, int | None]:
    status, reply = fetch(client, API, post=sent)
    data = sites.as_json(status, reply, what)
    try:
        hits = ats.required(ats.required(data, dict, "reply")["hits"], dict, "hits")
        found = ats.required(hits["hits"], list, "hits")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"{what}: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    total = hits.get("total")
    exact = isinstance(total, dict) and total.get("relation") == "eq"       # `gte` is a floor, not the total
    count = total.get("value") if exact else None
    return found, count if isinstance(count, int) and not isinstance(count, bool) else None


def job_id(job: dict) -> int:
    """A result's job id, its `field_text_01` (§2.3): the id its page's link carries."""
    found = ats.required(ats.required(job, dict, "job")["_source"], dict, "_source").get("field_text_01")
    if isinstance(found, str) and found.strip().isdigit():
        found = int(found.strip())
    if isinstance(found, bool) or not isinstance(found, int) or found <= 0:
        raise ValueError(f"field_text_01 {found!r}")
    return found


def _strings(value) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [v.strip() for v in items if isinstance(v, str) and v.strip()]


def _location(job: dict) -> str | None:
    """Every location it lists (§2.3): its `field_keyword_19` (`Tempe, US`), `No City` dropped (`US`); listed in
    `Multiple Cities`, each city of its `field_keyword_21` with its country (`field_keyword_05`, `United States`),
    joined with `; `."""
    place = next(iter(_strings(job.get("field_keyword_19"))), "")
    cities, countries = _strings(job.get("field_keyword_21")), _strings(job.get("field_keyword_05"))
    if place.lower() == MANY.lower() or (not place and cities):
        tail = f", {countries[0]}" if len(countries) == 1 else ""
        names = [f"{c}{tail}" for c in cities] + (countries if len(countries) > 1 else [])
        return "; ".join(dict.fromkeys(names)) or "; ".join(countries) or None
    if place.lower().startswith(NO_CITY.lower()):
        place = place[len(NO_CITY):].strip()
    return place or "; ".join(countries) or None


def _remote(job: dict) -> bool | None:
    """Only from its explicit work arrangement, `field_keyword_17` (§2.3): `Remote` true, `Hybrid` or `Onsite` false;
    else None (some results leave it empty)."""
    found = job.get("field_keyword_17")
    return REMOTE.get(found.strip().lower()) if isinstance(found, str) else None


def _described(job: dict) -> str | None:
    found = job.get("body")
    return (ats.clean(found) or None) if isinstance(found, str) else None


def _one(job: dict) -> dict:
    """A result in the canonical shape, its description its `body`, plain text, no HTML to keep; `posted` 0, since no
    result names a date: its jobs keep the site's order (§2.3)."""
    found = job_id(job)
    source = job["_source"]
    title = ats.required(source.get("title"), str, "title").strip()
    if not title:
        raise ValueError("title: empty")
    return {"title": title, "location": _location(source), "url": posting_url(HOST, found), "jd": _described(source),
            "remote": _remote(source), "jd_html": None, "posted": 0}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from 0, sorted by `_id` (§2.3): {postings, errors, complete,
    pages}. The reading ends at a page with no result, one shorter than the first, one adding no result not already
    read, or once `hits.total` results are read; `complete` is False only when MAX_PAGES ended it. A page that fails
    raises BoardError, Stopped on a second 429; a result that won't parse is listed in errors, still on the site; a job
    two results list is one posting."""
    where = where or site(client, link)
    asked = filters(link)
    jobs, errors, seen, read, size, total, pages = {}, [], set(), 0, None, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": list(jobs.values()), "errors": errors, "complete": False, "pages": pages}
        found, said = _hits(client, body(asked, read), "search")
        pages += 1
        total = total if total is not None else said
        fresh = 0
        for job in found:
            key = job.get("_id") if isinstance(job, dict) else None
            key = key if isinstance(key, str) else repr(job)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(job)
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(HOST, job_id(job))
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


def _details(client: httpx.Client, wanted: str) -> dict:
    """A job asked of the search API by its id, with no other filter (§2.3, §5); one the site doesn't list raises
    BoardError with status 404."""
    if not str(wanted).isdigit():
        raise ats.BoardError(f"job details: no job {wanted!r}", answered=True, status=404)
    sent = body({"query": "", "fields": {}}, 0, size=1)
    sent["post_filter"] = {"bool": {"must": [{"term": {"field_text_01": int(wanted)}}]}}
    found, _ = _hits(client, sent, "job details")
    for job in found:
        try:
            if job_id(job) == int(wanted):
                return job
        except ats.PARSE_ERRORS:
            continue
    raise ats.BoardError(f"job details: no job {wanted}", answered=True, status=404)


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, None]:
    """A listed job's description, asked of the search API by its id: (jd, None), plain text (§2.3)."""
    described = _described(_details(client, job_id)["_source"])
    if described is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return described, None


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone, asked of the search API by its id, in the canonical shape with its description and every
    location it lists: a link added (§5). Its URL is built from the id, as the reader builds it."""
    try:
        posting = _one(_details(client, job_id))
        if posting["jd"] is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    posting.pop("posted")
    return posting
