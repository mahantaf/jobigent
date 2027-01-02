"""
Meta's career site, www.metacareers.com: the user's search on it read through the GraphQL call its search page makes, and a
job's description from the job's own page. Implements docs/architecture.md §2.3 (Search boards, The Meta reader;
Reading a site through Playwright), with the search links of §2.2 and the link shapes of §5 (issue 393).

A search link is the page the user filtered, `https://www.metacareers.com/jobsearch/?{query}`, kept as the user gave it
(company.searches, §1). Recorded in Playwright from the user's link on Nov 23, the page sends `POST /graphql`, a form whose
`variables` hold the user's filters as `search_input` (`q`, and the lists `roles` and `teams` from the user's `roles[0]`, `teams[0]`
to `teams[3]`) and whose `doc_id` names the stored query, `CareersJobSearchResultsDataQuery`; its reply lists every
result of the search at once, `all_jobs`, which the page pages itself. A second call, `CareersJobSearchHideFiltersBarQuery`,
gives the search's count. Both carry the token the page hands out, `lsd`, from its `["LSD",[],{"token":..}]` entry,
in the form and as `x-fb-lsd`. The reader does the same; a link with a filter beyond `q`, `roles` and `teams` fails its
search rather than being read wider than the user asked. A result names no date, no description and no remote field: its
`title`, its `locations` (each a name, "Menlo Park, CA") and its `id`. A job's description is its page's JSON-LD
`JobPosting`, the same in a plain client's page and a browser's.

When the site refuses the plain client (a 400 or 403, a search page carrying no token, or a search reply that isn't
its JSON data), the rest of the company's read goes through Playwright, as the form filler reads a page: one headless
Chromium for the read, launched then and closed by the poll after the company (Site.close), on every path; a job page
read outside a poll (a link added, an overridden job's details) launches its own and closes it at once. The browser
opens the user's link, and the reader reads the two replies the page itself receives; a job's page is read from the browser's
own navigation. The pace and the caps are the same. The JSON never leaves this module; the pace is ats/sites.py's.
"""

import html
import json
import re
import sys
import time
import types
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "meta"
HOST = "www.metacareers.com"                         # the site's host, its ats_slug (§2.3)
HOSTS = {"www.metacareers.com", "metacareers.com"}   # the hosts its links come on (§2.2, §5)
GRAPHQL = f"https://{HOST}/graphql"
RESULTS = ("CareersJobSearchResultsDataQuery", "40084319704492118")   # (friendly name, doc_id), recorded Nov 23
COUNT = ("CareersJobSearchHideFiltersBarQuery", "29014565394804958")
LISTS = ("roles", "teams")                           # the user's link's list filters the reader reads, `name[i]` (§2.3)
SEARCH_INPUT = {"q": "", "divisions": [], "offices": [], "roles": [], "leadership_levels": [], "saved_jobs": [],
                "saved_searches": [], "sub_teams": [], "teams": [], "is_leadership": False, "is_remote_only": False,
                "sort_by_new": False}                # as the page sends it, every field in its order
REFUSED = {400, 403}                                 # a plain client refused: the browser reads it (§2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
NAVIGATION = 45_000                                  # ms a browser waits for a page or a reply, as the form reader does
SEARCH_PATH = re.compile(r"/jobsearch/?", re.I)
JOB_PATH = re.compile(r"/(?:jobs|profile/job_details)/(\d+)/?", re.I)
TOKEN = re.compile(r'\["LSD",\[\],\{"token":"([^"]+)"\}')
LD_JSON = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
LIST_KEY = re.compile(r"([a-z_]+)\[(\d+)\]")
PLAYWRIGHT = None                                    # tests point this at a factory; None imports Playwright's
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


class Refused(ats.BoardError):
    """The site refused the plain client (§2.3): the read goes through the browser."""

    def __init__(self, why: str, status: int | None = None):
        super().__init__(why, answered=True, status=status)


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
    """A search link (§2.2): `/jobsearch` on www.metacareers.com."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(host, job id) for a job link (§5): `/jobs/{id}` or `/profile/job_details/{id}`, where the first redirects; None
    for anything else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return HOST, found[1]


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return f"https://{host}/jobsearch/"


def posting_url(host: str, job_id) -> str:
    """A job's own page, the canonical URL (§2.3, §5): `https://www.metacareers.com/jobs/{id}`, from its id."""
    return f"https://{host}/jobs/{job_id}"


def filters(link: str) -> dict:
    """The user's link as the page's `search_input` (§2.3): `q`, and `roles` and `teams` in their indexes' order. A parameter
    the reader doesn't read raises BoardError, so the search fails rather than being read wider than the user's link."""
    parts = _parts(link)
    asked, lists = dict(SEARCH_INPUT), {name: {} for name in LISTS}
    for key, value in parse_qsl(parts.query if parts else "", keep_blank_values=True):
        listed = LIST_KEY.fullmatch(key)
        if key == "q":
            asked["q"] = value.strip()
        elif listed is not None and listed[1] in LISTS:
            lists[listed[1]][int(listed[2])] = value
        else:
            raise ats.BoardError(f"search: a filter the reader doesn't read: {key}", answered=True)
    for name, values in lists.items():
        asked[name] = list(dict.fromkeys(values[i] for i in sorted(values)))
    return asked


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): `q`, and each list filter in any order."""
    parts = _parts(link)
    query = parse_qs(parts.query if parts else "", keep_blank_values=True)
    out = []
    for key, values in query.items():
        listed = LIST_KEY.fullmatch(key)
        name = listed[1] if listed is not None else key
        out += [(name, v.strip() if name == "q" else v) for v in values]
    return HOST, tuple(sorted(set(out)))


# ------------------------------------------------------------- the browser (§2.3, Reading a site through Playwright)

def playwright():
    if PLAYWRIGHT is not None:
        return PLAYWRIGHT()
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _name(response) -> str | None:
    """The GraphQL query a browser's reply answers, from its request's form."""
    if not response.url.startswith(GRAPHQL):
        return None
    form = dict(parse_qsl(response.request.post_data or ""))
    return form.get("fb_api_req_friendly_name")


class Browser:
    """One headless Chromium for one company's read, or for one job page read alone (§2.3): never resident, closed by
    whoever opened it, on every path."""

    def __init__(self):
        self.session = self.browser = self.page = None
        try:
            self.session = playwright()
            pw = self.session.__enter__()
            self.browser = pw.chromium.launch(headless=True)
            self.page = self.browser.new_page()
        except Exception as e:                       # Playwright missing, or Chromium that won't start
            self.close()
            raise ats.BoardError(f"browser: {type(e).__name__}: {e}", answered=True) from e

    def close(self) -> None:
        """The browser and its driver torn down; a teardown that fails is past caring about."""
        browser, session, self.browser, self.session, self.page = self.browser, self.session, None, None, None
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
        finally:
            if session is not None:
                try:
                    session.__exit__(None, None, None)
                except Exception:
                    pass

    def _navigate(self, url: str, wanted: tuple = ()) -> tuple[object, dict]:
        """The page at `url`, paced as any request to the site, a 429 waited as sites.request waits one; and, once the
        page answers 200, the replies named in `wanted` it receives as it loads, {name: (status, body)}, waited for
        NAVIGATION ms at most."""
        limited = False
        while True:
            sites.pace(HOST, _me())
            seen = {}

            def heard(reply):
                if (name := _name(reply)) in wanted and name not in seen:
                    seen[name] = reply

            try:
                self.page.on("response", heard)
                try:
                    response = self.page.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION)
                    deadline = clock() + NAVIGATION / 1000
                    while (response is not None and response.status == 200 and len(seen) < len(wanted)
                           and clock() < deadline):
                        self.page.wait_for_timeout(250)
                finally:
                    self.page.remove_listener("response", heard)
                got = {name: (reply.status, reply.body()) for name, reply in seen.items()}
            except Exception as e:
                raise ats.BoardError(f"browser: {type(e).__name__}: {e}", answered=True) from e
            status = response.status if response is not None else None
            if status != 429:
                return response, got
            if limited:
                raise Stopped(f"{HOST} answered 429 (too many requests) twice in a row")
            wait = sites.retry_after(types.SimpleNamespace(headers=response.headers), _me())
            if wait > MAX_WAIT:
                raise Stopped(f"{HOST} answered 429 asking a wait of {wait:g}s, over {MAX_WAIT}s")
            limited = True
            sleep(wait)

    def search(self, link: str) -> tuple[bytes, bytes]:
        """The user's search opened in the browser: the replies to its results call and its count call, as the page got them."""
        response, got = self._navigate(link, (RESULTS[0], COUNT[0]))
        if response is None or response.status != 200:
            status = None if response is None else response.status
            raise ats.BoardError(f"search page: HTTP {status}", answered=True, status=status)
        for name in (RESULTS[0], COUNT[0]):
            if name not in got:
                raise ats.BoardError(f"search: no reply to {name} within {NAVIGATION // 1000}s", answered=True)
            status, body = got[name]
            if status != 200:
                raise ats.BoardError(f"search: HTTP {status}", answered=True, status=status)
        return got[RESULTS[0]][1], got[COUNT[0]][1]

    def job_page(self, url: str) -> tuple[int, str]:
        """A job's page as the browser's navigation got it: (status, the page's HTML)."""
        response, _ = self._navigate(url)
        if response is None:
            raise ats.BoardError("job page: no response", answered=True)
        try:
            return response.status, response.text() if response.status == 200 else ""
        except Exception as e:
            raise ats.BoardError(f"browser: {type(e).__name__}: {e}", answered=True) from e


def _me():
    return sys.modules[__name__]


# ------------------------------------------------------------- one read of the site

class Site:
    """The site as one read finds it (§2.3): its host, the token its search page hands out once a search needs it, and
    the browser, once the site refused the plain client in a read the poll closes (`read`)."""

    def __init__(self, host: str = HOST):
        self.host = host
        self.token = None
        self.browser: Browser | None = None
        self.read = False

    def close(self) -> None:
        """The read is over: its browser, if one was opened, torn down (§2.3)."""
        browser, self.browser = self.browser, None
        if browser is not None:
            browser.close()


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=_me(), **sent)


def _token(client: httpx.Client, link: str) -> str:
    """The token the user's search page hands out (§2.3); a refusal, or a page that carries none, raises Refused."""
    parts = _parts(link) or urlsplit(home(HOST))
    status, body = fetch(client, f"https://{HOST}{parts.path}", parse_qsl(parts.query, keep_blank_values=True))
    if status in REFUSED:
        raise Refused(f"search page: HTTP {status}", status)
    if status != 200:
        raise ats.BoardError(f"search page: HTTP {status}", answered=True, status=status)
    found = TOKEN.search(body.decode("utf-8", errors="replace"))
    if found is None:
        raise Refused("search page: no token on it")
    return found[1]


def _call(client: httpx.Client, token: str, query: tuple, variables: dict) -> bytes:
    """One GraphQL call as the page makes it (§2.3): the form with the token, the query's name and its doc_id."""
    name, doc = query
    status, body = fetch(client, GRAPHQL, form={"lsd": token, "fb_api_req_friendly_name": name,
                                                "variables": json.dumps(variables, separators=(",", ":")),
                                                "doc_id": doc},
                         headers={"x-fb-lsd": token, "x-fb-friendly-name": name})
    if status in REFUSED:
        raise Refused(f"search: HTTP {status}", status)
    if status != 200:
        raise ats.BoardError(f"search: HTTP {status}", answered=True, status=status)
    try:
        data = json.loads(body)
        ats.required(ats.required(data, dict, "reply")["data"], dict, "data")
    except ats.PARSE_ERRORS as e:                    # an error page, or an error reply: a stale token or query
        raise Refused(f"search: unexpected response: {type(e).__name__}: {e}") from e
    return body


def _plain(client: httpx.Client, where: Site, link: str, asked: dict) -> tuple[bytes, bytes]:
    if where.token is None:
        where.token = _token(client, link)
    results = _call(client, where.token, RESULTS, {"search_input": {**asked, "results_per_page": None},
                                                   "viewasUserID": None, "isLoggedIn": False})
    count = _call(client, where.token, COUNT, {"search_input": {**asked, "page": 1, "results_per_page": None}})
    return results, count


def _reply(body: bytes, what: str) -> dict:
    try:
        data = ats.required(json.loads(body), dict, "reply")
        return ats.required(ats.required(data["data"], dict, "data")["job_search_with_featured_jobs_v2"], dict, what)
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"{what}: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def _one(job: dict, host: str) -> dict:
    """A listed result in the canonical shape (§2.3): no description, no date and no remote field, so jd and remote
    None and `posted` 0, the site's own order kept."""
    ats.required(job, dict, "job")
    job_id = ats.required(job["id"], str, "id").strip()
    if not job_id.isdigit():
        raise ValueError(f"id {job_id!r}")
    title = ats.required(job["title"], str, "title").strip()
    found = job.get("locations")
    places = [p.strip() for p in (found if isinstance(found, list) else []) if isinstance(p, str) and p.strip()]
    return {"title": title, "location": "; ".join(dict.fromkeys(places)) or None, "url": posting_url(host, job_id),
            "jd": None, "remote": None, "jd_html": None, "posted": 0}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every result of one search (§2.3): {postings, errors, complete, pages}. The results call lists the whole search
    in one reply, its first page and its last, so `pages` is 1; `complete` is True when it lists at least the count
    the count call gives, so a reply cut short expires nothing. With the plain client refused, the rest of the read
    goes through the browser, kept on the Site until the poll closes it. A call that fails raises BoardError, Stopped
    on a second 429; a result that won't parse is listed in errors, still on the site."""
    if where is None:                                # a read of its own: its browser closed with it
        where = site(client, link)
        try:
            return search(client, link, where)
        finally:
            where.close()
    where.read = True
    asked = filters(link)
    if where.browser is None:
        try:
            results, count = _plain(client, where, link, asked)
        except Refused:
            where.browser = Browser()
    if where.browser is not None:
        results, count = where.browser.search(link)
    found = _reply(results, "search").get("all_jobs")
    if not isinstance(found, list):
        raise ats.BoardError(f"search: unexpected response: all_jobs: {type(found).__name__}", answered=True)
    total = _reply(count, "count").get("job_count")
    roles, errors = {}, []
    for job in found:
        try:
            p = _one(job, where.host)
        except ats.PARSE_ERRORS as e:
            raw = job.get("id") if isinstance(job, dict) else None
            url = posting_url(where.host, raw) if isinstance(raw, str) and raw.strip().isdigit() else None
            errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
            continue
        if not p["title"]:
            errors.append({"url": p["url"], "error": "ValueError: title: empty"})
        elif p["url"] not in roles:
            roles[p["url"]] = p
    listed = len(roles) + len(errors)
    complete = isinstance(total, int) and not isinstance(total, bool) and listed >= total
    return {"postings": list(roles.values()), "errors": errors, "complete": complete, "pages": 1}


# ------------------------------------------------------------- a job's page

def _page(client: httpx.Client, where: Site, job_id: str, alone: bool = True) -> str:
    """A job's page (§2.3, §5): from the plain client, else the read's browser, else, when `alone` allows it, a browser
    of its own, closed at once; refused outside a poll's read with `alone` False, Refused, no browser opened (issue
    430: a triage slot's read, four slots at once on the server); a job the site doesn't have answers 404, BoardError
    with status 404."""
    url = posting_url(where.host, job_id)
    if where.browser is None:
        status, body = fetch(client, url)
        if status not in REFUSED:
            if status != 200:
                raise ats.BoardError(f"job page: HTTP {status}", answered=True, status=status)
            return body.decode("utf-8", errors="replace")
        if where.read:                               # the poll's read: its browser, closed with the read
            where.browser = Browser()
        elif not alone:
            raise Refused(f"job page: HTTP {status}", status)
    browser = where.browser or Browser()
    try:
        status, text = browser.job_page(url)
    finally:
        if browser is not where.browser:
            browser.close()
    if status != 200:
        raise ats.BoardError(f"job page: HTTP {status}", answered=True, status=status)
    return text


def _posting_ld(text: str) -> dict:
    """The page's JSON-LD JobPosting (§2.3)."""
    for block in LD_JSON.findall(text):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    raise ats.BoardError("job page: unexpected response: no job posting on it", answered=True)


def _items(value) -> list[str]:
    """A JSON-LD text field's items: the site separates them with `&nbsp;`."""
    if not isinstance(value, str):
        return []
    return [html.unescape(v).strip() for v in value.split("&nbsp;") if html.unescape(v).strip()]


SECTIONS = (("responsibilities", "Responsibilities"), ("qualifications", "Qualifications"))   # the page's order


def _described(ld: dict) -> str | None:
    """The job's description as one HTML text (§2.3): its description, then Responsibilities and Qualifications under
    their headings, each item a list item; None when it carries no description."""
    about = _items(ld.get("description"))
    if not about:
        return None
    out = ["<div>" + "".join(f"<p>{html.escape(p)}</p>" for p in about) + "</div>"]
    for field, heading in SECTIONS:
        if items := _items(ld.get(field)):
            out.append(f"<div><h2>{heading}</h2><ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in items)
                       + "</ul></div>")
    return "".join(out)


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description, from its page: (jd, jd_html) (§2.3). Outside a poll's read (an overridden job's
    details, §2.4) a refused page opens no browser: Refused (issue 430)."""
    described = _described(_posting_ld(_page(client, where, job_id, alone=False)))
    if described is None:
        raise ats.BoardError("job page: unexpected response: ValueError: description: empty", answered=True)
    return ats.html_to_text(described), described


def _places(ld: dict) -> list[str]:
    found = ld.get("jobLocation")
    places = found if isinstance(found, list) else [found] if isinstance(found, dict) else []
    names = [p.get("name") for p in places if isinstance(p, dict)]
    return [n.strip() for n in names if isinstance(n, str) and n.strip()]


def job(client: httpx.Client, where: Site, job_id: str) -> dict:
    """One job read alone from its page, in the canonical shape with its description and every location it lists: a
    link added (§5). `remote` True when the page says `jobLocationType` TELECOMMUTE, else None."""
    ld = _posting_ld(_page(client, where, job_id))
    try:
        title = ats.required(ld.get("title"), str, "title").strip()
        if not title:
            raise ValueError("title: empty")
        described = _described(ld)
        if described is None:
            raise ValueError("description: empty")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"job page: unexpected response: {type(e).__name__}: {e}", answered=True) from e
    return {"title": html.unescape(title), "location": "; ".join(dict.fromkeys(_places(ld))) or None,
            "url": posting_url(where.host, job_id), "jd": ats.html_to_text(described),
            "remote": True if ld.get("jobLocationType") == "TELECOMMUTE" else None, "jd_html": described}
