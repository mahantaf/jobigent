"""
Workday career sites, `*.myworkdayjobs.com`: the user's searches on a company's Workday site read through the JSON its
search page calls, `POST /wday/cxs/{tenant}/{site}/jobs`, page by page to its total, and a job's description from its
details call, `GET /wday/cxs/{tenant}/{site}/job/{id}`. Implements docs/architecture.md §2.3 (Search boards, The
Workday reader), with the search links of §2.2 and the link shapes of §5 (issue 394).

A search link is the page the user filtered, `https://{tenant}.wd{N}.myworkdayjobs.com/[{locale}/]{site}?{filters}`, kept
as the user gave it (company.searches, §1); a `/details/{id}` or `/job/../{id}` after the site names one job, which is no
filter, so the link's search is still the whole site with its filters. Recorded in Playwright from the user's three links on
Nov 23, the page first asks `/approot`, whose `facets` lists the filters the site takes, and sends those of the link's
query as `appliedFacets` (Visa's `categories`, which it doesn't list, is left out), with `limit` 20 and `offset` from
0; the reader does the same. The site's slug is its host and its name, `{host}/{site}` lowercased: the site's name is
read in any case, by its page and by its JSON. Every request goes over the stdlib's HTTP client (`Stdlib`): Cloudflare,
in front of every Workday site, answered httpx's own connections with a 429 challenge and the stdlib's never. The JSON
never leaves this module; the pace is ats/sites.py's.
"""

import http.client
import re
import socket
import ssl
import sys
import time
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "workday"
DOMAIN = ".myworkdayjobs.com"                        # every Workday site's host ends in it (§2.2, §5)
PAGE = 20                                            # results a page: the most the site answers (§2.3)
TEXT = "q"                                           # a link's search words, sent as searchText, never a facet (§2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LOCALE = re.compile(r"[a-z]{2}-[a-z]{2}", re.I)      # a locale before the site's name, `en-US` (§5)
JOB_PARTS = {"details", "job"}                       # what after the site's name names one job (§5)
POSTED = re.compile(r"posted\s+(today|yesterday|(\d+)\+?\s+days?\s+ago)", re.I)
DAY = 86400
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


# ------------------------------------------------------------- the stdlib's HTTP client

class _Body(httpx.SyncByteStream):
    """A stdlib response's body, read in chunks as ats.get reads it, so its size and deadline still bound it."""

    def __init__(self, response: http.client.HTTPResponse, connection: http.client.HTTPConnection, request):
        self.response, self.connection, self.request = response, connection, request

    def __iter__(self):
        try:
            while chunk := self.response.read(65536):
                yield chunk
        except (TimeoutError, socket.timeout) as e:
            raise httpx.ReadTimeout(str(e), request=self.request) from e
        except (OSError, http.client.HTTPException) as e:
            raise httpx.ReadError(str(e), request=self.request) from e

    def close(self) -> None:
        self.response.close()
        self.connection.close()


class Stdlib(httpx.BaseTransport):
    """httpx's requests sent over the stdlib's http.client, one connection each, the headers httpx made as they are;
    redirects, the deadline and the size limit stay httpx's and ats.get's (§2.3, The Workday reader)."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        timeout = (request.extensions.get("timeout") or {}).get("connect") or ats.TIMEOUT
        if url.scheme == "https":
            connection = http.client.HTTPSConnection(url.host, url.port, timeout=timeout,
                                                     context=ssl.create_default_context())
        else:
            connection = http.client.HTTPConnection(url.host, url.port, timeout=timeout)
        try:
            connection.putrequest(request.method, url.raw_path.decode("ascii"), skip_host=True,
                                  skip_accept_encoding=True)
            for key, value in request.headers.raw:
                connection.putheader(key.decode("latin-1"), value.decode("latin-1"))
            connection.endheaders(request.read() or None)
            response = connection.getresponse()
        except (TimeoutError, socket.timeout) as e:
            connection.close()
            raise httpx.ConnectTimeout(str(e), request=request) from e
        except (OSError, http.client.HTTPException) as e:
            connection.close()
            raise httpx.ConnectError(str(e), request=request) from e
        return httpx.Response(response.status, headers=response.getheaders(), request=request,
                              stream=_Body(response, connection, request))


def transport() -> httpx.BaseTransport:
    """The transport every Workday request goes over (tests replace it)."""
    return Stdlib()


# ------------------------------------------------------------- links (§2.2, §5)

def _parts(url: str):
    """(host, tenant, site, the path after the site) for a Workday URL, else None."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host.endswith(DOMAIN):
        return None
    labels = host.split(".")
    segs = [s for s in parts.path.split("/") if s]
    if len(labels) < 3 or labels[0] == "www" or not all(s.isascii() and s.isprintable() for s in segs):
        return None
    if segs and LOCALE.fullmatch(segs[0]):
        segs = segs[1:]
    if not segs or segs[0].lower() == "wday":
        return None
    return host, labels[0], segs[0], segs[1:]


def _job(rest: list[str]) -> str | None:
    """The job a path after the site names: the segment after `details`, or the last one after `job` (its location's
    segment before it), an `apply` and what follows it dropped; None for no job."""
    if not rest or rest[0].lower() not in JOB_PARTS:
        return None
    rest = rest[1:]
    for i, seg in enumerate(rest):
        if seg.lower() == "apply":
            rest = rest[:i]
            break
    return rest[-1] if rest else None


def recognized(url: str) -> bool:
    """A search link (§2.2): a site on `*.myworkdayjobs.com`, `/[{locale}/]{site}`, its filters in the query, with or
    without one job's `/details/..` or `/job/..` after it."""
    found = _parts(url)
    return found is not None and (not found[3] or _job(found[3]) is not None)


def job_ref(url: str) -> tuple[str, str] | None:
    """(slug, job id) for a job link (§5): `/[{locale}/]{site}/details/{id}` or `/[{locale}/]{site}/job/{location}/{id}`,
    the id the job's own segment (`Senior-Application-Engineer_R027730`); None for anything else."""
    found = _parts(url)
    if found is None or (job := _job(found[3])) is None:
        return None
    return f"{found[0]}/{found[2]}".lower(), job


def host_of(link: str) -> str:
    """The site's slug, its `ats_slug` (§2.3): `{host}/{site}` lowercased."""
    found = _parts(link)
    return f"{found[0]}/{found[2]}".lower() if found else ""


def home(slug: str) -> str:
    return f"https://{slug}"


def posting_url(slug: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://{host}/{site}/details/{id}`, built from the site and the
    job's id, the last segment of its path."""
    return f"https://{slug}/details/{job_id}"


def _query(link: str) -> list[tuple[str, str]]:
    try:
        return parse_qsl(urlsplit(link.strip()).query, keep_blank_values=True)
    except ValueError:
        return []


def filters(link: str) -> tuple[str, dict[str, list[str]]]:
    """The user's link as the search asks it (§2.3): (its `q`, the search words, and every other parameter by name, its values
    in order, each once)."""
    text, asked = "", {}
    for key, value in _query(link):
        if key == TEXT:
            text = value.strip()
        elif value and value not in asked.setdefault(key, []):
            asked[key].append(value)
    return text, {k: v for k, v in asked.items() if v}


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site and the filters, in any order; a job the link names aside."""
    text, asked = filters(link)
    return host_of(link), text, tuple(sorted((k, tuple(sorted(v))) for k, v in asked.items()))


# ------------------------------------------------------------- the site (§2.3)

class Site:
    """The site as one read finds it (§2.3): its host, tenant and name, and the filters it takes, once a search asks
    `/approot` for them (None until then; every filter when its reply lists none)."""

    def __init__(self, host: str, tenant: str, name: str):
        self.host, self.tenant, self.name = host, tenant, name
        self.slug = f"{host}/{name}".lower()
        self.facets: set[str] | None = None
        self.asked = False

    @property
    def api(self) -> str:
        return f"https://{self.host}/wday/cxs/{self.tenant}/{self.name}"


def site(client: httpx.Client, link: str) -> Site:
    found = _parts(link)
    if found is None:
        raise ats.BoardError(f"not a Workday site: {link}", answered=True)
    return Site(found[0], found[1], found[2])


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3), over the stdlib's client (`Stdlib`); `client`, the
    caller's, is not used."""
    with ats.client(transport()) as own:
        return sites.fetch(own, url, params, platform=sys.modules[__name__], **sent)


def _facets(client: httpx.Client, where: Site) -> set[str] | None:
    """The filters the site takes, from `/approot`'s `facets`, asked once a read; None when it lists none, as
    Broadcom's didn't on Nov 23, so every filter is sent, as the page sent them. A reply that isn't a 200 or isn't JSON
    fails the search."""
    if not where.asked:
        data = sites.as_json(*fetch(client, f"{where.api}/approot"), "approot")
        names = data.get("facets") if isinstance(data, dict) else None
        where.facets = {n for n in names if isinstance(n, str)} if isinstance(names, list) else None
        where.asked = True
    return where.facets


def applied(client: httpx.Client, where: Site, link: str) -> tuple[str, dict, list[str]]:
    """(search words, appliedFacets, the filters left out): the link's filters the site takes, in the link's order, and
    the names of those it doesn't (§2.3)."""
    text, asked = filters(link)
    taken = _facets(client, where)
    kept = {k: v for k, v in asked.items() if taken is None or k in taken}
    return text, kept, [k for k in asked if k not in kept]


def _job_id(job: dict) -> str:
    path = job.get("externalPath")
    if not isinstance(path, str) or not (found := [s for s in path.split("/") if s]) or found[0].lower() != "job":
        raise ValueError(f"externalPath {path!r}")
    return found[-1]


def _remote(value) -> bool | None:
    """Its `remoteType` (§2.3): remote true, on site or hybrid false ("Fully Onsite", "Hybrid"); else None."""
    said = re.sub(r"[^a-z]", "", value.lower()) if isinstance(value, str) else ""
    if said in ("remote", "fullyremote"):
        return True
    if said in ("onsite", "fullyonsite", "hybrid"):
        return False
    return None


def _posted(job: dict) -> float:
    """When it was posted, from `postedOn` ("Posted Today", "Posted 3 Days Ago", "Posted 30+ Days Ago"); 0 unread."""
    found = POSTED.search(job.get("postedOn") or "") if isinstance(job.get("postedOn"), str) else None
    if found is None:
        return 0
    days = 0 if found[1].lower() == "today" else 1 if found[1].lower() == "yesterday" else int(found[2])
    return time.time() - days * DAY


def _described(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _one(job: dict, slug: str) -> dict:
    """A listed result in the canonical shape (§2.3): `location` its `locationsText` as the site gives it, the
    description its jd when it carries one (no result did on Nov 23), and `posted`, for the order descriptions are
    fetched in."""
    ats.required(job, dict, "job")
    title = ats.required(job["title"], str, "title").strip()
    notes: list = []
    location = ats.optional(job.get("locationsText"), str, "locationsText", notes)
    described = _described(job.get("jobDescription"))
    return {"title": title, "location": (location or "").strip() or None, "url": posting_url(slug, _job_id(job)),
            "jd": ats.html_to_text(described) if described else None, "remote": _remote(job.get("remoteType")),
            "jd_html": described, "posted": _posted(job)}


def _page(client: httpx.Client, where: Site, text: str, kept: dict, offset: int) -> tuple[list, int | None]:
    body = {"appliedFacets": kept, "limit": PAGE, "offset": offset, "searchText": text}
    status, reply = fetch(client, f"{where.api}/jobs", post=body, headers={"Accept": "application/json"})
    data = sites.as_json(status, reply, "search")
    try:
        found = ats.required(ats.required(data, dict, "reply")["jobPostings"], list, "jobPostings")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    total = data.get("total")
    return found, total if isinstance(total, int) and not isinstance(total, bool) else None


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search, page after page from offset 0 (§2.3): {postings, errors, complete, pages, left_out}.
    The reading ends once the first page's `total` results are read (the pages after it say 0, and past the end Visa's
    and Zillow's sites list earlier results again), at a page with no result, one shorter than a full page, or one
    adding no result not already read; `complete` is False only when MAX_PAGES ended it. A page that fails raises
    BoardError, Stopped on a second 429; a result that won't parse is listed in errors, still on the site."""
    where = where or site(client, link)
    text, kept, left_out = applied(client, where, link)
    jobs, errors, seen, read, total, pages = {}, [], set(), 0, None, 0
    while True:
        if pages >= MAX_PAGES:
            return {"postings": list(jobs.values()), "errors": errors, "complete": False, "pages": pages,
                    "left_out": left_out}
        found, said = _page(client, where, text, kept, read)
        pages += 1
        total = said if pages == 1 else total
        fresh = 0
        for job in found:
            path = job.get("externalPath") if isinstance(job, dict) else None
            key = path if isinstance(path, str) else repr(job)[:200]
            fresh += key not in seen
            seen.add(key)
            try:
                p = _one(job, where.slug)
            except ats.PARSE_ERRORS as e:
                try:
                    url = posting_url(where.slug, _job_id(job))
                except ats.PARSE_ERRORS:
                    url = None
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
                continue
            if not p["title"]:
                errors.append({"url": p["url"], "error": "ValueError: title: empty"})
            elif p["url"] not in jobs:
                jobs[p["url"]] = p
        read += len(found)
        if not found or not fresh or len(found) < PAGE or (total and read >= total):
            return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": pages,
                    "left_out": left_out}


def _details(client: httpx.Client, where: Site, job_id: str) -> dict:
    """A job's details call (§2.3, §5); one the site doesn't have answers 404, BoardError with status 404."""
    status, body = fetch(client, f"{where.api}/job/{job_id}", headers={"Accept": "application/json"})
    data = sites.as_json(status, body, "job details")
    try:
        return ats.required(ats.required(data, dict, "reply")["jobPostingInfo"], dict, "jobPostingInfo")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its details call's `jobDescription`: (jd, jd_html) (§2.3)."""
    described = _described(_details(client, where, job_id).get("jobDescription"))
    if described is None:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def _places(info: dict) -> str | None:
    """The details' `location` and each of its `additionalLocations`, joined with "; ", each once."""
    found = [info.get("location")] + (info["additionalLocations"] if isinstance(info.get("additionalLocations"), list)
                                      else [])
    return "; ".join(dict.fromkeys(p.strip() for p in found if isinstance(p, str) and p.strip())) or None


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its details call, in the canonical shape with its description and every location it
    lists: a link added (§5)."""
    info = _details(client, where, job_id)
    try:
        title = ats.required(info["title"], str, "title").strip()
        described = _described(info.get("jobDescription"))
        if not title:
            raise ValueError("title: empty")
        if described is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job details: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return {"title": title, "location": _places(info), "url": posting_url(where.slug, job_id),
            "jd": ats.html_to_text(described), "remote": _remote(info.get("remoteType")), "jd_html": described}
