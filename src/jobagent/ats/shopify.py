"""
Shopify's career site, www.shopify.com/careers: every role it lists, read from the data its page is built from, React
Router's `GET https://www.shopify.com/careers.data`, and a new role's description from its own page's data. Implements
docs/architecture.md §2.3 (Search boards, The Shopify reader), with the search links of §2.2 and the link shapes of §5
(issue 420).

A search link is the careers page the user gave, `https://www.shopify.com/careers#find-your-quest`, or the page of its open
roles, `/careers/jobs`, either under a locale (`/ca/careers`), kept as the user gave it (company.searches, §1). Recorded in
Playwright from the user's link on Nov 23, the page makes no call for its roles: its document carries them inline, the same
data React Router serves for the route at `{path}.data`, a turbo-stream (one JSON array, each value an index into it).
Its `roles` are every listed role, 121 that day, the same on `/careers` and `/careers/jobs` and with any query: the page
filters them in the browser and the data has no filter, so every link is one search and gate 1 decides as for any
board. A role carries its id, its title, its `locations` and a line of pitch, not its description: a role new to the
pipeline whose title and location pass gate 1 gets its description from its own page's data,
`/careers/_{id}.data`, its `jobPosting`. A role's page is `https://www.shopify.com/careers?ashby_jid={id}`, the link
the role's own data names as its apply link, which the site redirects to the role's page. The JSON never leaves this
module; the pace is ats/sites.py's.
"""

import json
import math
import re
import sys
import time
from urllib.parse import parse_qs, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "shopify"
HOST = "www.shopify.com"                             # the site's host, its ats_slug (§2.3)
HOSTS = {"www.shopify.com", "shopify.com"}           # the hosts its links come on (§2.2, §5)
LIST = f"https://{HOST}/careers.data"                # every listed role, the careers page's data (§2.3)
DETAILS = f"https://{HOST}/careers/_{{id}}.data"     # one role's page's data, its id alone naming it (§2.3)
MISSING = {404, 410}                                 # a role the site doesn't have: it answered 410 on Nov 23 (§5)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LOCALE = r"(?:/[a-z]{2}(?:-[a-z]{2,4})?)?"           # `/ca`, `/uk`, `/es-es`: the site's locale prefixes
SEARCH_PATH = re.compile(LOCALE + r"/careers(?:/jobs)?/?", re.I)
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
JOB_PATH = re.compile(LOCALE + r"/careers/[a-z0-9-]*_(" + UUID + r")/?", re.I)
JOB_ID = re.compile(UUID, re.I)
JOB_KEY = "ashby_jid"                                # the query naming a role on /careers or /careers/jobs (§5)
CONSTANTS = {-1: None, -2: math.nan, -3: -math.inf, -4: -0.0, -5: None, -6: math.inf, -7: None}   # turbo-stream's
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


def _asked_id(parts) -> str | None:
    found = parse_qs(parts.query).get(JOB_KEY, [""])[0].strip()
    return found.lower() if JOB_ID.fullmatch(found) else None


def recognized(url: str) -> bool:
    """A search link (§2.2): `/careers` or `/careers/jobs` on www.shopify.com, under a locale or not, with any query
    and fragment but an `ashby_jid`, whatever it holds: one that names a role is a role's link, and one that doesn't
    names nothing (issue 639)."""
    parts = _parts(url)
    return (parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None
            and JOB_KEY not in parse_qs(parts.query, keep_blank_values=True))


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, role id) for a role's link (§5): its page, `/careers/{slug}_{id}`, or `/careers?ashby_jid={id}` or
    `/careers/jobs?ashby_jid={id}`, under a locale or not, with any other query; the id lowercased; None for anything
    else (issue 639)."""
    parts = _parts(url)
    if parts is None:
        return None
    if (found := JOB_PATH.fullmatch(parts.path)) is not None:
        return HOST, found[1].lower()
    if SEARCH_PATH.fullmatch(parts.path) is not None:
        found = _asked_id(parts)
        return (HOST, found) if found is not None else None
    return None


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{HOST}/careers"


def posting_url(host: str, job_id) -> str:
    """A role's canonical URL (§2.3, §5): `https://www.shopify.com/careers?ashby_jid={id}`, the link its own data
    names, which the site redirects to the role's page."""
    return f"https://{HOST}/careers?{JOB_KEY}={job_id}"


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site, since its data has no filter."""
    return (HOST,)


class Site:
    """The site as one read finds it (§2.3): its host."""

    def __init__(self, host: str = HOST):
        self.host = host


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def decode(body: bytes):
    """A turbo-stream reply's value (§2.3): its first line a JSON array, the value its first entry; in it a number is
    the index of an entry, a negative one a constant (undefined, null and the like); an object's keys `_{index}` name
    the entry holding the key; a list opening with a string is a typed value (a date, an error), kept as the list."""
    entries = json.loads(body.decode("utf-8").split("\n", 1)[0])
    if not isinstance(entries, list) or not entries:
        raise ValueError("not a turbo-stream")
    built: dict[int, object] = {}

    def value(i):
        if not isinstance(i, int) or isinstance(i, bool):
            raise ValueError(f"index {i!r}")
        if i < 0:
            return CONSTANTS[i]
        if i in built:
            return built[i]
        entry = entries[i]
        if isinstance(entry, list) and not (entry and isinstance(entry[0], str)):
            out = built[i] = []
            out.extend(value(x) for x in entry)
            return out
        if isinstance(entry, dict):
            out = built[i] = {}
            for key, x in entry.items():
                out[entries[int(key[1:])]] = value(x)
            return out
        built[i] = entry
        return entry

    return value(0)


def _route(body: bytes, what: str, field: str) -> dict:
    """The data of the route whose data holds `field` (§2.3): `roles` on the careers page, `jobPosting` on a role's."""
    try:
        for route in ats.required(decode(body), dict, "reply").values():
            data = route.get("data") if isinstance(route, dict) else None
            if isinstance(data, dict) and field in data:
                return data
        raise KeyError(field)
    except (*ats.PARSE_ERRORS, IndexError, UnicodeDecodeError) as e:
        raise ats.BoardError(f"{what}: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def _roles(client: httpx.Client) -> list:
    status, reply = fetch(client, LIST)
    if status != 200:
        raise ats.BoardError(f"search: HTTP {status}", answered=True, status=status)
    found = _route(reply, "search", "roles")["roles"]
    if not isinstance(found, list):
        raise ats.BoardError(f"search: unexpected response: roles {type(found).__name__}", answered=True)
    return found


def job_id(role: dict) -> str:
    """A role's id, the uuid its links carry, lowercased (§2.3)."""
    found = ats.required(ats.required(role, dict, "role").get("id"), str, "id").strip()
    if not JOB_ID.fullmatch(found):
        raise ValueError(f"id {found!r}")
    return found.lower()


def _location(role: dict) -> str | None:
    """Every location it lists (§2.3): its `locations` (`Remote - Ireland`, `Remote - United Kingdom`), joined with
    `; `, each once; else its `location`."""
    found = role.get("locations")
    names = [p.strip() for p in found if isinstance(p, str) and p.strip()] if isinstance(found, list) else []
    if not names and isinstance(role.get("location"), str) and role["location"].strip():
        names = [role["location"].strip()]
    return "; ".join(dict.fromkeys(names)) or None


def _one(role: dict) -> dict:
    """A role in the canonical shape (§2.3): no description, which its own page carries (its `description` is a line
    of pitch); `remote` None, since the list names no work arrangement, only places; `posted` 0, since the list
    names no date: its roles keep the site's order."""
    found = job_id(role)
    title = ats.required(role.get("title"), str, "title").strip()
    if not title:
        raise ValueError("title: empty")
    return {"title": title, "location": _location(role), "url": posting_url(HOST, found), "jd": None,
            "remote": None, "jd_html": None, "posted": 0}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every role the site lists, from its one reply (§2.3): {postings, errors, complete, pages}; the one page is the
    last. A reply that fails raises BoardError, Stopped on a second 429; a role that won't parse is listed in errors,
    still on the site; a role listed twice is one posting."""
    jobs, errors = {}, []
    for role in _roles(client):
        try:
            p = _one(role)
        except ats.PARSE_ERRORS as e:
            try:
                url = posting_url(HOST, job_id(role))
            except ats.PARSE_ERRORS:
                url = None
            if url not in jobs:
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
            continue
        jobs.setdefault(p["url"], p)
    return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": 1}


def _details(client: httpx.Client, wanted: str) -> dict:
    """A role's page's `jobPosting` (§2.3, §5); a role the site doesn't have (410, or 404) raises BoardError with status
    404."""
    if not JOB_ID.fullmatch(str(wanted)):
        raise ats.BoardError(f"job details: no role {wanted!r}", answered=True, status=404)
    status, reply = fetch(client, DETAILS.format(id=str(wanted).lower()))
    if status in MISSING:
        raise ats.BoardError(f"job details: HTTP {status}", answered=True, status=404)
    if status != 200:
        raise ats.BoardError(f"job details: HTTP {status}", answered=True, status=status)
    found = _route(reply, "job details", "jobPosting")["jobPosting"]
    if not isinstance(found, dict):
        raise ats.BoardError("job details: unexpected response: no jobPosting", answered=True)
    return found


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str | None]:
    """A listed role's description, from its page's data (§2.3): (jd, jd_html), the text its `descriptionPlain`, else
    the text of its `descriptionHtml`."""
    posting = _details(client, job_id)
    markup = ats.html_or_none(posting.get("descriptionHtml"))
    plain = posting.get("descriptionPlain")
    described = (ats.clean(plain) if isinstance(plain, str) else "") or (ats.html_to_text(markup) if markup else "")
    if not described:
        raise ats.BoardError("job details: unexpected response: ValueError: description: empty", answered=True)
    return described, markup


def job(client: httpx.Client, where: Site, role_id: str) -> dict:
    """One role read alone, a link added (§5): the role as the site's list names it, so the reader's posting and the
    link's are one, with its description from its page's data. A role the list doesn't name raises BoardError with
    status 404; one it names that won't parse raises BoardError."""
    wanted = str(role_id).lower()
    for role in _roles(client):
        try:
            found = job_id(role)
        except ats.PARSE_ERRORS:
            continue
        if found == wanted:
            try:
                posting = _one(role)
            except ats.PARSE_ERRORS as e:
                raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
            break
    else:
        raise ats.BoardError(f"search: no role {wanted}", answered=True, status=404)
    posting["jd"], posting["jd_html"] = describe(client, where, wanted)
    posting.pop("posted")
    return posting
