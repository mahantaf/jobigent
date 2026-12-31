"""
discover_company, stages 1 and 2 (an ATS probe on name-derived slugs, and a
careers-page fingerprint scan), and ingest_url. Implements
docs/architecture.md §2.2 ("Stages 1 and 2") and §5 ("How ingest_url ingests").

left out of the public code: the working candidate's own material
"""

import datetime as dt
import json
import re
import sqlite3
import time
import unicodedata
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

import httpx

from jobagent import ats, db, jobs, llm
from jobagent.agents import poll, triage
from jobagent.ats import eightfold, names, sites, ycombinator
from jobagent.jobs import NeedsInput
from jobagent.verify import plain


def slug_candidates(name: str) -> list[str]:
    """The name with accents folded (Zoë is zoe) and lowercased, then with every
    non-alphanumeric removed, then with each run of them replaced by '-' and no
    '-' at either end, without repeats (§2.2)."""
    lower = unicodedata.normalize("NFKD", name).lower()   # ë becomes e plus a mark the first regex drops
    out = []
    for slug in (re.sub(r"[^a-z0-9]", "", lower), re.sub(r"[^a-z0-9]+", "-", lower).strip("-")):
        if slug and slug not in out:
            out.append(slug)
    return out


def _try(kind: str, slug: str, client: httpx.Client) -> tuple[list[dict], bool]:
    """A probe: the board's postings ([] on any miss) and whether anything answered."""
    try:
        return ats.fetch_board(kind, slug, client=client)[0], True
    except ats.BoardError as e:
        return [], e.answered


def probe(name: str, *, client: httpx.Client) -> tuple[tuple[str, str, list[dict]] | None, bool]:
    """Stage 1: each slug on Greenhouse, then Lever, then Ashby. The first board
    with at least one posting wins. Returns (hit or None, whether anything answered)."""
    answered = False
    for slug in slug_candidates(name):
        for kind in ats.ADAPTERS:
            postings, ok = _try(kind, slug, client)
            answered |= ok
            if postings:
                return (kind, slug, postings), True
    return None, answered


UNREAD = (401, 403, 408, 429)                        # and any 5xx: the site refused or failed, which says nothing of its board (issue 2335)
CAREERS = SimpleNamespace(GAP=0, RETRY_AFTER=sites.RETRY_AFTER, MAX_WAIT=sites.MAX_WAIT, clock=time.monotonic,
                          sleep=time.sleep)          # a careers page's 429 waits as a search link's; one page, so no pace


def careers_page(client: httpx.Client, url: str) -> tuple[httpx.Response, bytes] | Exception:
    """One careers page read, a 429 waited and asked once more (sites.request), or the error its read ended in."""
    try:
        return sites.request(client, url, platform=CAREERS, limit=ats.PAGE_LIMIT)
    except Exception as e:                           # a malformed URL included (§2.2)
        return e


def scan_careers(url: str, *, client: httpx.Client, yc: bool = True, unread: list | None = None, failed: list | None = None,
                 page: tuple[httpx.Response, bytes] | Exception | None = None) -> tuple[tuple[str, str, list[dict]] | None, bool, str]:
    """Stage 2: probe the ATS boards a URL names, the URL itself first (a board
    URL names its own board, §5), then the page it fetches: its URL after
    redirects, then its text. Returns (hit or None, whether anything answered,
    the page's URL after redirects, or the URL when the page wasn't fetched).
    A page over PAGE_LIMIT or past the deadline is a miss (§2.2). A YC page is never fetched as a careers page, and a
    YC board named is probed after every ATS board named with it, and not at all with `yc` False, when it is appended
    to `unread` (issue 180). A page that answers UNREAD or 5xx is appended to `failed`, {page, error}: unread, not a miss;
    a 429 waits and is asked once more first, as a search link's (sites.request, issue 2335), and one whose second try got
    no answer is unread too. `page`, careers_page's reply when is_search_link has read the URL already: never asked again
    (issue 2470)."""
    tried, answered = [], False

    def first_hit(boards: list[tuple[str, str]]) -> tuple[str, str, list[dict]] | None:
        nonlocal answered
        for kind, slug in sorted(boards, key=lambda b: b[0] == "ycombinator"):   # an ATS board wins (issue 180)
            if kind == "ycombinator" and not yc:
                if unread is not None and (kind, slug) not in unread:
                    unread.append((kind, slug))
                continue
            if (kind, slug) not in tried:
                tried.append((kind, slug))
                postings, ok = _try(kind, slug, client)
                answered |= ok
                if postings:
                    return kind, slug, postings
        return None

    hit = first_hit(ats.fingerprints(url))
    if hit:
        return hit, True, url
    if ycombinator.is_yc(url):                       # only its jobs page and job pages are read (§2.3)
        return None, answered, url

    def couldnt_read(error: str) -> None:
        if failed is not None:
            failed.append({"page": url, "error": error})

    got = careers_page(client, url) if page is None else page
    if isinstance(got, sites.Stopped):               # a second 429, or a wait too long
        couldnt_read(str(got))
        return None, True, url
    if isinstance(got, ats.BoardError):              # a redirect loop, a slow or huge page: answers (§2.2)
        if not got.answered and got.status == 429:   # it answered 429, then nothing (issue 2470)
            couldnt_read(f"HTTP 429, then no answer: {got}")
            return None, True, url
        return None, answered or got.answered, url
    if isinstance(got, Exception):                   # any other error, a malformed URL included, is a miss (§2.2)
        return None, answered, url
    response, body = got
    final = str(response.url)
    if response.status_code != 200:
        if response.status_code in UNREAD or response.status_code >= 500:
            couldnt_read(f"HTTP {response.status_code}")
        return None, True, final
    hit = first_hit(ats.fingerprints(final) + ats.fingerprints(body.decode(response.encoding, errors="replace")))
    return hit, True, final


def _triage(conn: sqlite3.Connection, *, placed: bool = False, **scope) -> list[dict]:
    """triage_posting items from state (§2.1): placed, each at its posting's
    place, which for a posting discovery wrote is the backlog by wave, and each company's held to its room for the
    night (§2.4, Spend per company; issue 1028); else, your adding it, they inherit the job's priority."""
    if placed and not llm.poll_triage():            # a discovery under poll_triage false enqueues none (issue 171)
        return []
    found = db.triage_payloads(conn, per_company=placed, **scope)   # a company's room for the night (issue 1028)
    return jobs.placed(conn, "triage_posting", found) if placed else [{"kind": "triage_posting", "payload": p}
                                                                       for p in found]


LINK_UNREAD = "The site of the link you gave couldn't be read, so the link may still be right."   # refused or an error (#2090)


PAGE_UNREAD = "Its careers site couldn't be read, so its jobs board may still be there."   # no link of his (issue 2335)


REFUSED_DAYS = 3                                     # tries on different days before Notifications says its site refuses (issue 2335)
UNREAD_SAID = (LINK_UNREAD, PAGE_UNREAD, plain.SITE_REFUSES)   # a review_reason one of these: no read has gone through since


def _day(at: str) -> dt.date:
    """A stored time's day in his clock."""
    return dt.datetime.strptime(at, jobs.TIME_FORMAT).replace(tzinfo=dt.timezone.utc).astimezone(plain.PACIFIC).date()


def refused_days(conn: sqlite3.Connection, company: dict) -> int:
    """On how many different days in a row, this try's included, a company's careers page couldn't be read: the count its
    last such search kept in its result, one more on another day; from one again once a read went through or he let it
    go, either of which empties its unread `review_reason` (§2.2, issue 2335)."""
    if company["review_reason"] not in UNREAD_SAID:
        return 1
    last = conn.execute("""SELECT json_extract(result, '$.refused_days') AS days, finished_at FROM job
                           WHERE kind = 'discover_company' AND state = 'done' AND json_extract(result, '$.refused_days') IS NOT NULL
                             AND json_extract(payload, '$.name') = ? COLLATE NOCASE
                           ORDER BY finished_at DESC, id DESC LIMIT 1""", (company["name"],)).fetchone()
    if last is None:
        return 1
    return last["days"] + (_day(last["finished_at"]) != _day(db.now(conn)))


def _same_page(url: str) -> str:
    """A URL as two of one page compare: its host in lower case, its path without the trailing slash (issue 2474)."""
    try:
        parts = urlsplit(url)
    except ValueError:                               # a malformed one is only itself
        return url
    return parts._replace(netloc=parts.netloc.lower(), path=parts.path.rstrip("/")).geturl()


def reads_own_page(company: dict, page: str) -> bool:
    """Is `page` the one the company's searches ask, its `careers_url` or its domain's: a read of another, a link he
    pasted, says nothing of whether that one still refuses (§2.2, issue 2470). With neither stored, any is."""
    own = company["careers_url"] or (f"https://{company['domain']}" if company["domain"] else None)
    return own is None or _same_page(page) == _same_page(own)


def keep_link(conn: sqlite3.Connection, company: dict, link: str, job_id: int) -> bool:
    """An unread link kept as the company's `careers_url`, so the scheduled searches ask it again; whether it changed. Not
    over one stored since this try read the company, nor over one a newer search kept, `link_kept` in its result: a
    scheduled search that waited behind the link he pasted holds the old one (§2.2, issue 2470)."""
    stored = db.get(conn, "company", company["id"])["careers_url"]
    if link == stored or stored != company["careers_url"] or conn.execute(
            """SELECT 1 FROM job WHERE kind = 'discover_company' AND state = 'done' AND id > ?
                 AND json_extract(payload, '$.name') = ? COLLATE NOCASE AND json_extract(result, '$.link_kept') LIMIT 1""",
            (job_id, company["name"])).fetchone():
        return False
    db.update(conn, "company", company["id"], {"careers_url": link})
    return True


def held_said(holder: dict) -> str:
    """Why a board found is not this company's: another holds it, followed or, `dormant`, read by no poll (#2090)."""
    if holder["status"] == "dormant":
        return f"Its jobs board belongs to {holder['name']}, which isn't checked for new jobs."
    return plain.held_said(holder["name"])


HELD_SAID = tuple(held_said({"status": status, "name": "\0"}).partition("\0")[0] for status in ("dormant", "active"))


def says_held(reason: str | None) -> bool:
    """Is a `review_reason` one of held_said's: its board was found, and is another company's (issue 2474)."""
    return (reason or "").startswith(HELD_SAID)


def let_go_since(conn: sqlite3.Connection, company: dict) -> bool:
    """Did he let the company go since this try read it, as `company`: one stopped by hand was `dormant` already, so for
    it only the reason his letting it go writes tells (§2.2; #2134, #2142)."""
    now = db.get(conn, "company", company["id"])
    return now["status"] == "dormant" and (company["status"] != "dormant" or now["review_reason"] == plain.DROPPED_REASON)


def discover_company(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    name = payload["name"]
    company = db.company_by_name(conn, name)
    if company is None:
        db.insert(conn, "company", {"name": name})
        company = db.company_by_name(conn, name)
    # He let it go before this try; adding it again clears it (#2090). By its reason: a try that got no answer writes review_at too (#2125).
    if company["status"] == "dormant" and company["review_reason"] == plain.DROPPED_REASON:
        return {"company_id": company["id"], "resolved": False, "stages": [], "reason": "dropped"}
    link = (payload.get("url") or "").strip()
    asked: list = []                                 # his link's page, when telling what it is read it
    if link and is_search_link(link, asked):         # never to stage 1's probe (issue 373)
        return add_search(conn, company, link)
    moving = bool(company["ats_slug"] and link and company["empty_streak"])   # his link for a board that lists nothing (issue 2073)
    if company["ats_slug"] and not moving:
        return {"company_id": company["id"], "resolved": True, "already": True, **_gate(conn, company["id"]),
                "enqueue": _triage(conn, company_id=company["id"], placed=True)}   # never lifts a board's backlog (§2.1)
    page = payload.get("url") or company["careers_url"] or (
        f"https://{company['domain']}" if company["domain"] else None)
    if page is None and not slug_candidates(name):   # nothing to try, now or on a retry (§2.2)
        db.set_review(conn, company["id"], plain.NOTHING_TO_SEARCH)
        return {"company_id": company["id"], "resolved": False, "stages": [], "reason": "no_slug_candidates"}
    stages, answered, hit, method, unread, failed, page_read = [], False, None, None, [], [], False
    stopped = db.yc_stopped(conn)
    if stopped is not None and page and ycombinator.is_yc(page):   # its one board can't be read now (issue 180)
        return {"company_id": company["id"], "resolved": False, "stages": [], "reason": "yc_stopped"}
    if page and ycombinator.is_yc(page) and (until := db.yc_limited(conn)) is not None:
        raise jobs.Defer(poll.YC_LIMITED, run_after=until)   # a 429's wait holds every YC read (§2.3)
    with ats.client() as client:
        try:
            if page:
                stages.append("careers_scan")
                hit, ok, scanned = scan_careers(page, client=client, yc=stopped is None, unread=unread, failed=failed,
                                                page=asked[0] if asked else None)
                answered |= ok
                page_read = ok and not failed
                method = "careers_scan"
            if hit is None and not moving:           # its name found the board that lists nothing
                stages.append("api_probe")
                hit, ok = probe(name, client=client)
                answered |= ok
                method = "api_probe"
        except ycombinator.Limited as e:             # waits its Retry-After, then tries again (§2.3)
            raise jobs.Defer(poll.YC_LIMITED, run_after=poll.later(conn, e.retry_after)) from e
        except ycombinator.Blocked as e:             # never counted: YC refused, the board may be fine (§2.3)
            return {"company_id": company["id"], "resolved": False, "stages": stages, "yc_stop": e.stop()}
        read = None
        if hit is not None and hit[0] == "ycombinator":   # its jobs' descriptions, as a poll reads them (§2.3)
            read = poll.yc_jobs(conn, company, hit[2], client=client,
                                deadline=ycombinator.clock() + poll.YC_SECONDS)
    if hit is None and not answered:
        raise RuntimeError(f"discovery of {name!r}: no request got an answer, so the attempt is not counted (§2.2)")
    if let_go_since(conn, company):
        return {"company_id": company["id"], "resolved": False, "stages": stages, "reason": "dropped"}
    if page_read and not moving and company["review_reason"] in UNREAD_SAID and reads_own_page(company, link or page):
        # a read of its own page went through: it refuses no more
        db.update(conn, "company", company["id"], db.NOT_IN_REVIEW)
    if hit is None and failed:                       # its careers page couldn't be read: not counted, its state kept (issue 2335)
        days = None if moving else refused_days(conn, company)   # a silent board has its own notification
        if moving or company["status"] != "dormant":   # review_at on one a paste left dormant would read as let go (db.follow)
            db.note_review(conn, company["id"], plain.SITE_REFUSES if days is not None and days >= REFUSED_DAYS else
                           LINK_UNREAD if link or company["careers_url"] else PAGE_UNREAD)
        kept = bool(link) and not moving and keep_link(conn, company, link, job_id)
        return {"company_id": company["id"], "resolved": False, "stages": stages, "reason": "page_unread", "failed": failed,
                **({"refused_days": days} if days is not None else {}), **({"link_kept": True} if kept else {})}
    if hit is None and moving:                       # its board stays, and so does its alarm (issue 2073)
        if not unread:
            db.note_review(conn, company["id"], plain.NO_BOARD_AT_LINK)
        return {"company_id": company["id"], "resolved": False, "stages": stages,
                "reason": "yc_stopped" if unread else "no_board_at_link"}
    if hit is None:
        earlier = [json.loads(r["result"] or "{}") for r in conn.execute(
            """SELECT result FROM job WHERE kind = 'discover_company' AND state = 'done' AND id != ?
                 AND json_extract(payload, '$.name') = ? COLLATE NOCASE
               ORDER BY finished_at DESC, id DESC""", (job_id, name))]
        second = bool(earlier) and earlier[0].get("resolved") is False and not uncounted(earlier[0])
        if (second or company["status"] == "needs_review") and not unread:
            db.set_review(conn, company["id"], plain.no_board_said(1 + misses(earlier), page=bool(page)))
        return {"company_id": company["id"], "resolved": False, "stages": stages,
                **({"reason": "yc_stopped"} if unread else {})}
    kind, slug, postings = hit
    errors = []
    if read is not None:                             # a job left unread is found by the next poll (§2.3)
        postings, errors = read["ready"], read["errors"]
    holder = db.company_by_slug(conn, kind, slug)
    if holder is not None and holder["id"] != company["id"]:   # one board, one company (§1, §2.2)
        (db.note_review if moving else db.set_review)(conn, company["id"], held_said(holder))
        return {"company_id": company["id"], "resolved": False, "stages": stages,
                "held_by": {"company_id": holder["id"], "name": holder["name"]}}
    fields = {"ats": kind, "ats_slug": slug, "resolution_method": method, "resolved_at": db.now(conn),
              "status": "active", **db.NOT_IN_REVIEW}
    if moving:                                       # the new board starts from no silent night, and no old search
        fields |= {"empty_streak": 0, "searches": []}
    if method == "careers_scan":                     # the page after redirects (§2.2)
        fields |= {"careers_url": scanned, "domain": urlsplit(scanned).hostname}
    with db.transaction(conn):
        db.update(conn, "company", company["id"], fields)
        found = db.add_postings(conn, company["id"], postings, source="discovery", marked=not llm.poll_triage())
    stop = read["interrupted"].stop() if read and isinstance(read["interrupted"], ycombinator.Blocked) else None
    return {"company_id": company["id"], "resolved": True, "stages": stages, "ats": kind, "slug": slug,
            "new": len(found["new"]), **({"errors": errors} if errors else {}),
            **({"yc_stop": stop} if stop is not None else {}), **_gate(conn, company["id"]),
            "enqueue": _triage(conn, company_id=company["id"], placed=True)}


def is_search_link(url: str, asked: list | None = None) -> bool:
    """A search platform's search link (§2.2): known from its URL (ats.platform_of), or a `/careers` page whose own
    text names an Eightfold site (one read, careers_page; a page that fails is none). What that read ended in is appended
    to `asked` for scan_careers, so the site isn't asked again (issue 2470); one with no answer at all is left to it."""
    if ats.platform_of(url) is not None:
        return True
    if not eightfold.searchable(url):
        return False
    with ats.client() as client:
        got = careers_page(client, url)
    failed = isinstance(got, Exception)
    if asked is not None and (not failed or isinstance(got, ats.BoardError) and (got.answered or got.status == 429)):
        asked.append(got)
    if failed:                                       # any error is a miss, as stage 2's (§2.2)
        return False
    response, body = got
    return response.status_code == 200 and eightfold.site_domain(body.decode("utf-8", errors="replace")) is not None


def add_search(conn: sqlite3.Connection, company: dict, link: str) -> dict:
    """A search link added to a company (issues 373 and 390, §2.2, A search link): kept in `searches` as given, unless a
    link for the same search is there already; `ats` its platform, `ats_slug` the site's host, `resolution_method` `manual`,
    `status` `active`; then every search read at once as a poll reads them (poll.read_searches), with source
    `discovery`, and gate 1 after. A company on another board, or a site another company holds with searches of its
    own, is not changed, but one whose board lists nothing (empty_streak) moves to the link's site, its old searches
    left behind, once the link is read and lists a posting: one that lists none, or can't be read, leaves the board, its
    searches and its streak, and so its alarm (rule 7, issue 2073); a site a company holds with no searches (one a job link made, named by the host) moves
    here, its postings with it, and that company is left with no board, dormant."""
    platform = ats.platform_of(link, "eightfold")    # an Eightfold site its page named (is_search_link)
    kind, host = platform.NAME, platform.host_of(link)
    stages = ["search_link"]
    elsewhere = bool(company["ats_slug"]) and (company["ats"], company["ats_slug"].lower()) != (kind, host.lower())   # in any case (§5, issue 640)
    if elsewhere and not company["empty_streak"]:
        return {"company_id": company["id"], "resolved": False, "stages": stages, "reason": "other_board",
                "board": {"ats": company["ats"], "slug": company["ats_slug"]}}
    holder = db.company_by_slug(conn, kind, host)
    if holder is not None and holder["id"] != company["id"] and holder["searches"]:   # one board, one company (§1, §2.2)
        (db.note_review if elsewhere else db.set_review)(conn, company["id"], held_said(holder))
        return {"company_id": company["id"], "resolved": False, "stages": stages,
                "held_by": {"company_id": holder["id"], "name": holder["name"]}}
    taken = holder if holder is not None and holder["id"] != company["id"] else None
    got = None
    if elsewhere:                                    # read before anything is written: its board stays until postings are found
        there = {**company, "ats": kind, "ats_slug": host, "searches": [link]}
        with ats.client() as client:
            got = poll.guarded(there, poll.known_urls(conn, there), client=client, described=poll.described_today(conn, there))
        if let_go_since(conn, company):
            return {"company_id": company["id"], "resolved": False, "stages": stages, "reason": "dropped"}
        if not got["listed"]:
            unread = got["stop"] or got["failed"]    # refused or an error: it says nothing about the link (#2090)
            db.note_review(conn, company["id"], LINK_UNREAD if unread else plain.NO_BOARD_AT_LINK)
            if poll.unanswered(got):
                raise RuntimeError(f"discovery of {company['name']!r}: its search got no answer, so it is read again (§2.2)")
            return {"company_id": company["id"], "resolved": False, "stages": stages, "reason": "no_board_at_link",
                    **({"failed": _failed(got)} if got["failed"] else {}),
                    **({f"{kind}_stop": got["stop"]} if got["stop"] else {})}
    searches = [] if elsewhere else list(company["searches"])
    added = all(platform.search_key(s) != platform.search_key(link) for s in searches)
    if added:
        searches.append(link)
    with db.transaction(conn):
        if taken is not None:                        # a company a job link made, with no search: its site and postings move here
            conn.execute("UPDATE posting SET company_id = ? WHERE company_id = ?", (company["id"], taken["id"]))
            db.update(conn, "company", taken["id"], {"ats": None, "ats_slug": None, "resolution_method": None,
                                                     "resolved_at": None, "status": "dormant", **db.NOT_IN_REVIEW})
        db.update(conn, "company", company["id"], {
            "ats": kind, "ats_slug": host, "resolution_method": "manual", "status": "active",
            "resolved_at": company["resolved_at"] if company["ats"] == kind else db.now(conn),
            "searches": searches, **({"empty_streak": 0} if elsewhere else {}), **db.NOT_IN_REVIEW})
    company = db.get(conn, "company", company["id"])
    marked = not llm.poll_triage()
    if got is not None:
        read = poll.store_searches(conn, company, got, source="discovery", marked=marked)
    else:
        with ats.client() as client:
            read = poll.read_searches(conn, company, client=client, source="discovery", marked=marked)
    if read["unanswered"]:
        raise RuntimeError(f"discovery of {company['name']!r}: no search got an answer, so it is read again (§2.2)")
    return {"company_id": company["id"], "resolved": True, "stages": stages, "ats": kind, "slug": host,
            "searches": len(searches), "added": added, "new": read["new"], "expired": read["expired"],
            **({"took_from": {"company_id": taken["id"], "name": taken["name"]}} if taken is not None else {}),
            "described": read["described"], "described_later": read["later"],
            **({"errors": read["errors"]} if read["errors"] else {}),
            **({"failed": _failed(read)} if read["failed"] else {}),
            **({"listed_nothing": [s for s, _ in read["nothing"]]} if read["nothing"] else {}),
            **({f"{kind}_stop": read["stop"]} if read["stop"] else {}),
            **_gate(conn, company["id"]), "enqueue": _triage(conn, company_id=company["id"], placed=True)}


def _failed(read: dict) -> list[dict]:
    """A read's failed searches as a job's result keeps them."""
    return [{"search": link, "error": str(e)} for link, e in read["failed"]]


def uncounted(result: dict) -> bool:
    """A zero-yield attempt that doesn't count toward needs_review: YC refused it, or a stop kept its YC board unread
    (issue 180, §2.2), its careers page couldn't be read (issue 2335), or he let the company go while it ran (issue
    2073)."""
    return "yc_stop" in result or result.get("reason") in ("yc_stopped", "page_unread", "dropped")


def misses(earlier: list[dict]) -> int:
    """How many counted attempts in a row found no board, from a company's earlier results, newest first: what its
    review_reason counts as tries (issue 2073)."""
    n = 0
    for result in earlier:
        if result.get("resolved") is not False:
            break
        n += not uncounted(result)
    return n


def _gate(conn: sqlite3.Connection, company_id: int) -> dict:
    """Gate 1 from state over the company's marked postings gate 1 hasn't read (triage.gate_on_poll), whatever the
    knob, as {"gate_1": counts} when policy.poll_triage is false or it read any; else {} (issue 171, §2.3)."""
    counts = triage.gate_on_poll(conn, company_id=company_id)
    return {"gate_1": counts} if not llm.poll_triage() or sum(counts.values()) else {}


def _stored_url(conn: sqlite3.Connection, kind: str, slug: str, posting_id: str) -> tuple[str, str]:
    """(slug, canonical url), the stored slug building the URL when a company holds this board (§5)."""
    resolved = db.company_by_slug(conn, kind, slug)
    if resolved is not None:
        slug = resolved["ats_slug"]
    return slug, ats.posting_url(kind, slug, posting_id)


def known_posting(conn: sqlite3.Connection, url: str) -> dict | None:
    """The posting a link names, read as ingest_url reads it, or None: POST /api/ingest
    asks before enqueuing, so a posting already waiting can move up (§5)."""
    canonical = link_url(conn, url)
    return None if canonical is None else db.posting_by_url(conn, canonical, nocase=True)


def link_url(conn: sqlite3.Connection, url: str) -> str | None:
    """A job link's canonical URL as ingest_url stores it, the stored slug in it, or None when it names no posting of a
    board the pipeline reads (§5): what `/en-US/`, a location or a query in the link never changes."""
    try:
        found = ats.recognize(url)
    except ValueError:                               # "http://[x" and the like: no URL at all
        return None
    return None if found is None or found[2] is None else _stored_url(conn, *found)[1]


COMPANY_MADE = "company_made"                        # payload: the add made its company, dormant until the page is read (issue 1705)


def given_company(conn: sqlite3.Connection, name: str | None) -> tuple[int | None, bool]:
    """(its id, whether this made it) for a company he named: found by name in any case, keeping its status, else
    inserted `dormant`, so it is neither polled nor discovered (§5); (None, False) for no name."""
    if not name:
        return None, False
    if (company := db.company_by_name(conn, name)) is not None:
        return company["id"], False
    return db.insert(conn, "company", {"name": name, "status": "dormant"}), True


def save_link(conn: sqlite3.Connection, url: str, *, title: str | None = None, name: str | None = None) -> tuple[int, bool]:
    """The posting a job link names, written before anything reads its page, inside the caller's transaction (issue 1705,
    §5; Robin, Dec 24: "Save the job row the moment I press add"): its canonical URL, `source` `manual`, and only what
    he gave, his title and company, or the company already holding the board; no text and no `jd_fetched_at`, so it is
    `db.unfilled` until its read. An older add of the same link parked with no posting ends as this one's. (its id,
    whether his company was made for it)."""
    kind, slug, posting_id = ats.recognize(url)
    slug, canonical = _stored_url(conn, kind, slug, posting_id)
    holder = db.company_by_slug(conn, kind, slug)
    company_id, made = (holder["id"], False) if holder is not None else given_company(conn, name)
    new_id = db.insert(conn, "posting", {"company_id": company_id, "url": canonical, "title": title, "source": "manual"})
    settle_adds(conn, canonical, new_id)
    return new_id, made


def settle_adds(conn: sqlite3.Connection, url: str, posting_id: int) -> list[int]:
    """Every parked add of this link ends as this posting's (db.settle_link_jobs), so answering one later never writes a
    second posting (issue 1705, §5): links compared in canonical form, in any case, as ingest_url compares them."""
    same = []
    for r in conn.execute("SELECT id, json_extract(payload, '$.url') AS url FROM job WHERE kind = 'ingest_url'"
                          " AND state = 'needs_input' ORDER BY id").fetchall():
        if isinstance(r["url"], str) and (link_url(conn, r["url"]) or "").lower() == url.lower():
            same.append(r["id"])
    return db.settle_link_jobs(conn, posting_id, same)


def _todays(conn: sqlite3.Connection, job_id: int, payload: dict) -> None:
    """The payload as its job row holds it now, read inside the write's transaction and kept in the same dict, which
    jobs.run_job reads `night` from: the same link added again while its page is being read is this job's too, and what
    that add asked, Tonight or a triage now, is written on the job (issue 1705, §5)."""
    row = conn.execute("SELECT payload FROM job WHERE id = ? AND kind = 'ingest_url'", (job_id,)).fetchone()
    if row is not None:
        now = json.loads(row["payload"])
        payload.clear()
        payload.update(now)


def wants_triage(payload: dict) -> bool:
    """Does the add ask for a triage once its page is read: a one-click Add under add_triage now (issue 178), or Tonight,
    which is his asking too (issue 1017); never a held one, added while nothing runs tonight (issue 214)."""
    return payload.get(jobs.HOLD) is not True and (payload.get(jobs.TRIAGE_NOW) is True
                                                   or payload.get(jobs.TONIGHT_ASKED) is True)


def ingest_url(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """Read a link's page and fill in the posting its add saved (issue 1705, §5, How ingest_url ingests); whatever stops
    it leaves that posting as it is, and the stop is this job's. A job with no saved posting, queued before the add
    saved one, writes it."""
    found = ats.recognize(payload["url"])
    if found is None or found[2] is None:
        raise NeedsInput("unsupported_url")
    kind, slug, posting_id = found
    slug, url = _stored_url(conn, kind, slug, posting_id)
    known = db.posting_by_url(conn, url, nocase=True)   # slugs and Lever and Ashby ids match in any case (§5)
    if known is not None and not db.unfilled(conn, known):
        return _known(conn, known, payload)
    if kind == "ycombinator" and (stop := db.yc_stopped(conn)) is not None:
        raise NeedsInput("yc_stopped", detail={"stop": stop})   # read once the next poll clears it (issue 180)
    if kind == "ycombinator" and (until := db.yc_limited(conn)) is not None:
        raise jobs.Defer(poll.YC_LIMITED, run_after=until)   # a 429's wait holds every YC read (§2.3)
    with ats.client() as client:
        try:
            if kind in ats.PLATFORMS:                    # one job read on its own (§5, issues 373, 390)
                postings, skipped = [search_job(conn, kind, slug, posting_id, client=client)], []
            else:
                postings, skipped = ats.fetch_board(kind, slug, client=client)
            match = [p for p in postings if p["url"].lower() == url.lower()]    # written as the board lists it
            if match and match[0]["jd"] is None:         # a YC job: its description is on its own page (§2.3)
                match[0]["jd"], match[0]["jd_html"] = ycombinator.describe(match[0]["url"], client=client)
        except ycombinator.Limited as e:                 # waits its Retry-After, then reads again (§2.3)
            raise jobs.Defer(poll.YC_LIMITED, run_after=poll.later(conn, e.retry_after)) from e
        except ycombinator.Blocked as e:                 # every YC read stops until the next poll (§2.3)
            raise NeedsInput("yc_stopped", detail={"yc_stop": e.stop()}) from e
        except ats.BoardError as e:
            if e.status == 404:
                raise NeedsInput("not_on_board") from e
            raise                                        # any other error retries (§5)
    if not match and any((s["url"] or "").lower() == url.lower() for s in skipped):
        raise NeedsInput("unparseable")                # listed, but won't parse (§5)
    if not match:
        raise NeedsInput("not_on_board")
    name, named_by = link_name(conn, payload, kind, slug)
    with db.transaction(conn):
        _todays(conn, job_id, payload)
        saved = db.posting_by_url(conn, url, nocase=True)   # read again: he may have pasted its description meanwhile
        if saved is not None and not db.unfilled(conn, saved):
            return _known(conn, saved, payload)
        company = db.company_by_slug(conn, kind, slug)
        if company is None:
            company = db.company_by_name(conn, name)
            if company is None:
                db.insert(conn, "company", {"name": name})
                company = db.company_by_name(conn, name)
            if not company["ats_slug"] and not company["searches"]:   # a board or searches it has are kept (§2.3)
                fields = {"ats": kind, "ats_slug": slug, "resolution_method": "manual", "resolved_at": db.now(conn)}
                if company["status"] == "needs_review" or (company["status"] == "dormant" and payload.get(COMPANY_MADE)):
                    fields |= {"status": "active", **db.NOT_IN_REVIEW}   # resolved now, or made by this add, so polled; dormant stays (§5)
                db.update(conn, "company", company["id"], fields)
        new_id = saved["id"] if saved is not None else save_link(conn, payload["url"])[0]
        if described := bool((match[0]["jd"] or "").strip()):
            db.fill_posting(conn, new_id, match[0], company["id"])
            blocked = triage.block_on_add(conn, new_id)   # the two hard stops once its text is fetched; nothing else runs
        else:                                        # what the page did give; it waits for a description (issue 1705)
            gave = {k: match[0][k] for k in ("url", "title", "location")}
            db.update(conn, "posting", new_id, {"company_id": company["id"], **gave})
            conn.execute("UPDATE job SET payload = json_set(payload, '$.posting_id', ?) WHERE id = ? AND kind = 'ingest_url'",
                         (new_id, job_id))
    if not described:
        raise NeedsInput("no_description")
    return {"posting_id": new_id, "created": True, "company_id": company["id"], "named_by": named_by, "blocked": blocked,
            **skip_said(conn, {"posting_id": new_id, "blocked": blocked}),
            "enqueue": _chained(payload, _asked(conn, new_id)) if wants_triage(payload) else []}


def _known(conn: sqlite3.Connection, known: dict, payload: dict) -> dict:
    """A link whose posting has its text already: nothing read, nothing written (§5). You started it, so earlier triage
    failures don't count; one you added yourself waits for you (Robin, Nov 8), unless the add asked for its triage."""
    if payload.get(jobs.HOLD) is True:
        items = []
    elif known["source"] == "manual":
        items = _asked(conn, known["id"]) if wants_triage(payload) else []
    else:
        items = _triage(conn, posting_id=known["id"], started=True)
    return {"posting_id": known["id"], "created": False, **skip_said(conn, {"posting_id": known["id"]}),
            "enqueue": _chained(payload, items)}


IN_QUEUE = "It is in the queue."


def skip_said(conn, reply: dict) -> dict:
    """What an add's reply, and a link's ingest_url result once its page is read (issue 1686), says when a rule skips the
    posting he added (issue 1678, §5): `skip_said`, the rule's reason and that it is in the queue; {} when no rule does,
    or the queue doesn't hold it. The reason is the stored one once triage or a hard stop decided it (`blocked` already
    gives it for one blocked by this add), else gate 1's own rules' read of an untriaged one: a read alone, no verdict
    written and no model asked."""
    posting_id = reply.get("posting_id")
    if posting_id is None or not db.in_queue_by_hand(conn, posting_id):
        return {}
    row = db.get(conn, "posting", posting_id)
    if db.unfilled(conn, row):                       # no rule reads a page nobody has read (issue 1705)
        return {}
    if row["state"] == "rejected":
        if reply.get("blocked"):
            return {"skip_said": IN_QUEUE}
        head, why = "Blocked" if row["triage_verdict"] == "blocked" else "Skipped", row["triage_rationale"] or "no reason was kept"
    elif row["state"] == "discovered" and not db.overridden(conn, posting_id) and (found := triage.gate_1(
            row["title"] or "", row["jd_text"] or "", row["location"] or "", triage.company_name(conn, row),
            own=triage.own(row))):
        head, why = "A rule skips it", found["rationale"]
    else:
        return {}
    why = why.removeprefix("Skip: ").rstrip(".")      # gate 1's title rule words its own "Skip: "
    return {"skip_said": f"{head}: {why}. {IN_QUEUE}"}


COMPANY_FIELD = "company_name"                       # the answer a link parked unnamed asks for (issue 1002)


def link_name(conn: sqlite3.Connection, payload: dict, kind: str, slug: str) -> tuple[str | None, str]:
    """(the name a company made from this link takes, never a URL; where it came from, the result's `named_by`) (§2.3, A
    company named from a link; issues 1002 and 1707): the name sent with the link, `given`, or his answer to
    `company_unnamed`, `answer`; None when a company already holds the board, `board`, so none is made; a Greenhouse,
    Lever, Ashby or YC slug percent-decoded, as written, `slug`; a search platform's site's own company, `own`, or the
    name its page gives, `page` (ats/names.py); the one stored company a Workday site's first label spells, `label`. A
    search platform's site that none of these names parks `company_unnamed`, asking for `company_name`, the site in
    `detail.site`: a host is never a company's name. A name or answer that is not words
    (a JSON number, a list) parks `company_unnamed` again, `detail.why` saying so (issue 1127). A site whose page no
    answer reached raises its BoardError, so the link retries (names.site_name)."""
    for given, source in ((payload.get("company_name"), "given"),
                          ((payload.get("answers") or {}).get(COMPANY_FIELD), "answer")):
        if given is None or given == "":
            continue
        if not isinstance(given, str):
            raise NeedsInput("company_unnamed", field=COMPANY_FIELD, detail={
                "site": slug, "why": f"The company's name must be words, not {type(given).__name__} {given!r}."})
        if given.strip():
            return given.strip(), source
    if db.company_by_slug(conn, kind, slug) is not None:
        return None, "board"
    if kind not in ats.PLATFORMS:
        return unquote(slug), "slug"                 # the slug as words; it stays as written (§2.3)
    with ats.client() as client:
        found = names.site_name(client, kind, slug)
    if found is None and (stored := label_company(conn, kind, slug)) is not None:
        found = stored, "label"
    if found is None:
        raise NeedsInput("company_unnamed", field=COMPANY_FIELD, detail={"site": slug})
    return found


def label_company(conn: sqlite3.Connection, kind: str, slug: str) -> str | None:
    """The stored name of the one company a Workday site's first label spells (names.label_key), None for no company or
    for two (§2.3, issue 1707)."""
    if (key := names.label_key(kind, slug)) is None:
        return None
    same = [r["name"] for r in conn.execute("SELECT name FROM company WHERE user_id = 1") if names.spelled(r["name"]) == key]
    return same[0] if len(same) == 1 else None


def search_job(conn: sqlite3.Connection, kind: str, host: str, job_id: str, *, client) -> dict:
    """A search platform's job link's posting, read on its own (§5, issues 373, 390, 391 and 392): an Eightfold job from

left out of the public code: the working candidate's own material
"""
    try:
        where = search_site(conn, kind, host, client=client)
        return ats.PLATFORMS[kind].job(client, where, job_id)
    except sites.NotASite as e:
        raise NeedsInput("unsupported_url") from e


def search_site(conn: sqlite3.Connection, kind: str, host: str, *, client):
    """The platform's site at `host` as a read finds it, from the search links of the company holding it, else from
    the site's own page (§2.3)."""
    platform = ats.PLATFORMS[kind]
    holder = db.company_by_slug(conn, kind, host)
    link = next(iter(holder["searches"]), None) if holder is not None else None
    return platform.site(client, link or platform.home(host))


def _asked(conn: sqlite3.Connection, posting_id: int) -> list[dict]:
    """The triage a link added under policy.add_triage now starts once it is read (issue 178): none for a posting a hard
    stop blocked, already triaged or with a triage pending (db.asked_triage)."""
    return [{"kind": "triage_posting", "payload": p} for p in db.asked_triage(conn, posting_id)]


def _chained(payload: dict, items: list[dict]) -> list[dict]:
    """A chain link's triage carries the chain on (§2.1, The chain); a Tonight link's starts the
    night, which the worker reads from this job's payload.night (jobs.NIGHT)."""
    if payload.get(db.CHAIN) is not True:
        return items
    return [{**item, "payload": {**item["payload"], db.CHAIN: True}} for item in items]
