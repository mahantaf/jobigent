"""
poll_all: seed, then fetch every resolved board, diff against known URLs,
expire what left, count empty boards. Implements docs/architecture.md §2.3.

left out of the public code: the working candidate's own material
"""

import math
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from jobagent import ats, db, jobs, llm
from jobagent.agents import triage
from jobagent.ats import sites, ycombinator

SEED_PATH = db.DEFAULT_SEED_PATH                     # tests point this elsewhere; no test reads data/
YC_BATCH = 60                                        # YC companies per batch job: about 4 minutes at the pace (§2.3)
YC_SECONDS = 240                                     # a batch starts no fetch after this, so it holds the worker about 5 minutes
YC_LIMITED = "yc_limited"                            # the reason a batch or a job waiting out a 429 keeps (§2.3)


def poll_all(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    if llm.poller_paused():                          # paused: no fetch, no seeding, no successors (§2.3)
        return {"skipped": "paused"}
    if "yc_boards" in payload:                       # one of the night's YC batches (issue 180)
        return poll_yc(payload, conn=conn, job_id=job_id)
    triaging = llm.poll_triage()                     # false: gate 1 at the poll, no triage or check (issue 171)
    seed_errors = []
    seeded = db.seed_companies(conn, SEED_PATH, errors=seed_errors)
    jobs.replace(conn)                                   # committed, as seeding is, whatever follows (§2.3)
    companies = [db.get(conn, "company", r["id"]) for r in conn.execute(   # a search platform's site only from searches
        "SELECT id, ats FROM company WHERE ats_slug IS NOT NULL AND status = 'active' AND ats != 'ycombinator'"
        " AND json_array_length(searches) = 0 ORDER BY id") if r["ats"] not in ats.PLATFORMS]
    searchers = [db.get(conn, "company", r["id"]) for r in conn.execute(   # read from their searches (issue 373)
        "SELECT id FROM company WHERE status = 'active' AND json_array_length(searches) > 0 ORDER BY id")]
    yc = [r["id"] for r in conn.execute("SELECT id FROM company WHERE ats_slug IS NOT NULL AND status = 'active'"
                                        " AND ats = 'ycombinator' ORDER BY id")]
    new = expired = 0
    empty, failed, errors = [], [], []
    with ats.client() as client:
        for company in companies:
            try:
                postings, skipped = ats.fetch_board(company["ats"], company["ats_slug"], client=client)
            except ats.BoardError as e:
                failed.append((company, e))              # counted below, unless nothing answered
                continue
            errors += [{**board_of(company), **s} for s in skipped]
            if postings:
                found = db.add_postings(conn, company["id"], postings, source="poll", marked=not triaging)
                new += len(found["new"])
                if all(s["url"] for s in skipped):       # a skipped posting is still on the board (§2.3)
                    board = ats.posting_url(company["ats"], company["ats_slug"], "")
                    listed = {p["url"] for p in postings} | {s["url"] for s in skipped}
                    expired += db.expire_missing(conn, board, listed)
                db.update(conn, "company", company["id"], {"empty_streak": 0, "last_polled_at": db.now(conn)})
            else:
                empty.append(count_empty(conn, company, skipped[0]["error"] if skipped else None))
    searched = read_all(conn, searchers, source="poll", marked=not triaging)   # after the ATS boards (issues 373, 390)
    unanswered = [f"{c['ats']}/{c['ats_slug']}: {e}" for c, e in failed if not e.answered] + [
        f"{c['ats']}/{c['ats_slug']}: {r['failed'][0][1]}" for c, r in searched if r["unanswered"]]
    if (companies or searched) and len(unanswered) == len(companies) + len(searched):
        raise RuntimeError("no board got an HTTP response, so nothing was counted (§2.3): " + "; ".join(unanswered))
    empty += [count_empty(conn, company, str(error)) for company, error in failed]
    stops = {}
    for company, read in searched:
        new += read["new"]
        expired += read["expired"]
        errors += [{**board_of(company), **e} for e in read["errors"]]
        if read["stop"] is not None:                 # refused: nothing counted against it (§2.3)
            stops.setdefault(f"{company['ats']}_stop", []).append({**board_of(company), "why": read["stop"]})
        elif read["failed"] or read["nothing"]:      # a search that fails or lists nothing counts (rule 7)
            empty.append(count_empty(conn, company, searches_error(read)))
        else:
            db.update(conn, "company", company["id"], {"empty_streak": 0, "last_polled_at": db.now(conn)})
    gate = triage.gate_on_poll(conn)                 # from state, whatever the knob: an interrupted run's postings too (issue 171)
    if triaging and not sum(gate.values()):
        gate = None                                  # nothing waited and the knob is on: no gate_1 in the result
    enqueue = [{"kind": "poll_all", "payload": {"yc_boards": yc[i:i + YC_BATCH], "poll_job_id": job_id},
                "priority": jobs.BACKGROUND} for i in range(0, len(yc), YC_BATCH)]   # console work runs between them
    enqueue += [{"kind": "discover_company",               # never waits behind triage or a check (§2.1)
                "payload": {"name": c["name"], **({"url": c["careers_url"]} if c["careers_url"] else {})},
                "priority": jobs.BACKGROUND}
               for c in db.undiscovered(conn)]
    if triaging:
        enqueue += jobs.placed(conn, "triage_posting", db.triage_payloads(conn, per_company=True))   # a console poll never lifts these
        enqueue += jobs.placed(conn, "check_evidence", db.unchecked(conn))
    return {"seeded": seeded, "seed_errors": seed_errors, "polled": len(companies) + len(searched), "new": new,
            "expired": expired, "errors": errors, "empty": empty, **({} if gate is None else {"gate_1": gate}),
            "yc_batches": math.ceil(len(yc) / YC_BATCH),
            **({"searched": len(searched), "described": sum(r["described"] for _, r in searched),
                "described_later": sum(r["later"] for _, r in searched)} if searched else {}),
            **stops, "enqueue": enqueue}


def read_all(conn: sqlite3.Connection, companies: list[dict], *, source: str, marked: bool) -> list[tuple[dict, dict]]:
    """Companies' searches read at once, one thread per site (issue 390, §2.3, The night's read): each thread reads its
    site's companies with a client of its own, at the site's pace, and touches no database; the jobs already stored
    are read here first, and each company's read is written here after, in the companies' order. [(company, read)]
    as read_searches gives it."""
    known = {c["id"]: known_urls(conn, c) for c in companies}
    today = {c["id"]: described_today(conn, c) for c in companies}
    by_site: dict[tuple, list[dict]] = {}
    for c in companies:
        by_site.setdefault((c["ats"], (c["ats_slug"] or "").lower()), []).append(c)

    def one_site(group: list[dict]) -> list[dict]:
        with ats.client() as client:          # one company's unexpected error fails that company alone (issue 640)
            return [guarded(c, known[c["id"]], client=client, described=today[c["id"]]) for c in group]

    got = {}
    if by_site:
        with ThreadPoolExecutor(max_workers=len(by_site), thread_name_prefix="site") as pool:
            futures = [(group, pool.submit(one_site, group)) for group in by_site.values()]
            for group, future in futures:
                got.update(zip((c["id"] for c in group), future.result()))
    return [(c, store_searches(conn, c, got[c["id"]], source=source, marked=marked)) for c in companies]


def read_searches(conn: sqlite3.Connection, company: dict, *, client, source: str, marked: bool) -> dict:
    """A company's career-site searches read as one board (issues 373 and 390, §2.3, Search boards): fetch_searches
    with the jobs already stored, then store_searches. {new, expired, errors, failed [(link, BoardError)], nothing
    [(link, the first result's error or None) for a search that listed nothing that parses], unanswered, stop,
    described, later}, the caller counting what failed or listed nothing."""
    return store_searches(conn, company, guarded(company, known_urls(conn, company), client=client,
                                                 described=described_today(conn, company)),
                          source=source, marked=marked)


def described_today(conn: sqlite3.Connection, company: dict) -> int:
    """How many descriptions the company's site has had stored today (UTC, the day count_empty counts), a link added
    by hand aside: what a read takes from the platform's DESCRIPTIONS, so a night's reads, an Add company's and the
    poll's, fetch at most that many between them (issue 640, §2.3)."""
    board = ats.posting_url(company["ats"], company["ats_slug"], "")
    return conn.execute("SELECT count(*) FROM posting WHERE user_id = 1 AND substr(url, 1, length(?)) = ?"
                        " AND source != 'manual' AND jd_text IS NOT NULL"
                        " AND substr(jd_fetched_at, 1, 10) = strftime('%Y-%m-%d', 'now')", (board, board)).fetchone()[0]


# The errors a reader's own parsing raises on a reply it got (a parser's bug): the site answered (issue 640). Anything
# else, a Playwright launch failure or another local fault, says nothing about the site (issue 1127, from #649's review).
PARSE_ERRORS = (*ats.PARSE_ERRORS, LookupError)   # the readers' own, and an index or key a reply lacked


def guarded(company: dict, known: set[str], *, client, described: int = 0) -> dict:
    """fetch_searches, an error no reader expected (not a BoardError) failing every search of this company alone, so
    the other companies' reads are still stored (issue 640, §2.3): the reader's own parsing error (PARSE_ERRORS) as an
    answered failure, any other, a Playwright launch failure or another local fault, as an unanswered one, which a
    network failure would be: the job retries when no board answered, and the site is never told it answered
    (issue 1127)."""
    try:
        return fetch_searches(company, known, client=client, described=described)
    except Exception as e:                           # noqa: BLE001: what no reader names, kept to this company
        error = ats.BoardError(f"unexpected error: {type(e).__name__}: {e}", answered=isinstance(e, PARSE_ERRORS))
        return {"listed": {}, "ready": [], "need": 0, "errors": [], "failed": [(link, error) for link in company["searches"]],
                "nothing": [], "stop": None, "complete": False, "described": 0, "searches": len(company["searches"])}


def known_urls(conn: sqlite3.Connection, company: dict) -> set[str]:
    """The URLs stored under the company's site's prefix, whichever company holds them: a job read there is known."""
    board = ats.posting_url(company["ats"], company["ats_slug"], "")
    return {r[0] for r in conn.execute("SELECT url FROM posting WHERE user_id = 1 AND substr(url, 1, length(?)) = ?",
                                       (board, board))}


def fetch_searches(company: dict, known: set[str], *, client, described: int = 0) -> dict:
    """Every page of each of a company's searches, on the platform its link belongs to, and a description fetched for

left out of the public code: the working candidate's own material
"""
    where_of = {}
    try:
        return _fetch_searches(company, known, client=client, where_of=where_of, described=described)
    finally:
        for where in where_of.values():
            if (close := getattr(where, "close", None)) is not None:
                close()


def _fetch_searches(company: dict, known: set[str], *, client, where_of: dict, described: int = 0) -> dict:
    listed, errors, failed, nothing, stop, complete = {}, [], [], [], None, True
    origin = {}
    for link in company["searches"]:
        platform = ats.platform_of(link, company["ats"])
        try:
            if platform is None:
                raise ats.BoardError(f"no search platform reads {link}", answered=True)
            key = (platform.NAME, platform.host_of(link))
            where = where_of.get(key) or platform.site(client, link)
            where_of[key] = where                    # closed after the read (fetch_searches)
            found = platform.search(client, link, where)
        except sites.Stopped as e:
            stop, complete = e.why, False
            break
        except ats.BoardError as e:
            failed.append((link, e))
            complete = False
            continue
        complete &= found["complete"]
        errors += found["errors"]
        if not found["postings"]:                    # nothing listed, or nothing that parses (§2.3)
            nothing.append((link, found["errors"][0]["error"] if found["errors"] else None))
        for p in found["postings"]:
            if p["url"] not in listed:
                listed[p["url"]] = p
                origin[p["url"]] = (platform, where)
    ready, need = [], []
    for p in listed.values():
        if (p["url"] in known or p["jd"] is not None
                or triage.gate_1(p["title"], "", p["location"] or "", company["name"]) is not None):
            ready.append(p)
        else:
            need.append(p)
    need.sort(key=lambda p: p["posted"], reverse=True)   # newest first, so the nights after take the rest (§2.3)
    cap = max(0, getattr(ats.PLATFORMS.get(company["ats"]), "DESCRIPTIONS", sites.DESCRIPTIONS) - described)
    described = 0
    for p in need[:cap] if stop is None else []:
        platform, where = origin[p["url"]]
        try:
            p["jd"], p["jd_html"] = platform.describe(client, where, platform.job_ref(p["url"])[1])
        except sites.Stopped as e:
            stop = e.why
            break
        except ats.BoardError as e:                  # left out, still listed: read again the next night (§2.3)
            errors.append({"url": p["url"], "error": f"job details: {e}"})
            continue
        described += 1
        ready.append(p)
    return {"listed": listed, "ready": ready, "need": len(need), "errors": errors, "failed": failed,
            "nothing": nothing, "stop": stop, "complete": complete, "described": described,
            "searches": len(company["searches"])}


def store_searches(conn: sqlite3.Connection, company: dict, got: dict, *, source: str, marked: bool) -> dict:
    """A company's read written (§2.3): its ready jobs stored, a known one getting last_seen; what no search lists any
    more expired under the site's prefix, only when every search was read whole and every error names its job, and
    never a job added by hand (`source` `manual`, issue 640), which his searches' filters may leave out."""
    listed, errors, failed, stop = got["listed"], got["errors"], got["failed"], got["stop"]
    new = expired = 0
    if got["ready"]:
        new = len(db.add_postings(conn, company["id"], [{k: v for k, v in p.items() if k != "posted"}
                                                        for p in got["ready"]], source=source, marked=marked)["new"])
    if listed and got["complete"] and stop is None and all(e["url"] for e in errors):
        board = ats.posting_url(company["ats"], company["ats_slug"], "")
        mine = {r[0] for r in conn.execute(       # a job added by hand may sit outside his filters: never expired by them
            "SELECT url FROM posting WHERE user_id = 1 AND source = 'manual' AND substr(url, 1, length(?)) = ?",
            (board, board))}                         # (issue 640, §2.3)
        expired = db.expire_missing(conn, board, set(listed) | {e["url"] for e in errors} | mine)
    return {"new": new, "expired": expired, "errors": errors, "failed": failed, "nothing": got["nothing"],
            "unanswered": unanswered(got),
            "stop": stop, "described": got["described"], "later": max(0, got["need"] - got["described"] - sum(
                1 for e in errors if e["error"].startswith("job details:")))}


def unanswered(got: dict) -> bool:
    """Whether none of a company's searches got an answer at all, so its read is tried again (§2.2)."""
    failed = got["failed"]
    return bool(failed) and len(failed) == got["searches"] and not any(e.answered for _, e in failed)


def searches_error(read: dict) -> str | None:
    """What a company's alarm says (§2.3): each failed search's error, or None when every search answered with nothing."""
    said = [f"search {link}: {e}" for link, e in read["failed"]] + [
        f"search {link}: {error}" for link, error in read["nothing"] if error]
    return "; ".join(said) or None


def later(conn: sqlite3.Connection, seconds: float) -> str:
    """The time `seconds` from now, as run_after holds it."""
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                        (f"+{math.ceil(seconds)} seconds",)).fetchone()[0]


def yc_jobs(conn: sqlite3.Connection, company: dict, listed: list[dict], *, client, deadline: float) -> dict:
    """A YC board's listed jobs made ready to store (§2.3, The ycombinator board): a job's page is read only for a job
    the database doesn't hold, whose listing carries no description, and whose title and location pass gate 1's title
    and location rules; every other job is ready as listed, one gate 1 skips with no jd. A job's page that fails is
    left out and listed in errors, still on the board. No page is read after `deadline` (ycombinator.clock) but the
    first, so each read makes progress, and a 429 or a block stops the reading: the jobs not yet read are left out, for the next read. {ready, errors, complete,
    interrupted}: complete False when a job was left out unread, interrupted the Limited or Blocked that stopped it."""
    ready, errors, complete, interrupted, read = [], [], True, None, 0
    for p in listed:
        if (p["jd"] is not None or db.posting_by_url(conn, p["url"]) is not None
                or triage.gate_1(p["title"], "", p["location"] or "", company["name"]) is not None):
            ready.append(p)
            continue
        if not complete or (read and ycombinator.clock() > deadline):
            complete = False
            continue
        read += 1
        try:
            p["jd"], p["jd_html"] = ycombinator.describe(p["url"], client=client)
        except (ycombinator.Limited, ycombinator.Blocked) as e:
            complete, interrupted = False, e
            continue
        except ats.BoardError as e:
            errors.append({"url": p["url"], "error": f"job page: {e}"})
            continue
        ready.append(p)
    return {"ready": ready, "errors": errors, "complete": complete, "interrupted": interrupted}


def unarchive(conn: sqlite3.Connection, company: dict) -> None:
    """A YC company whose page failed is archived no more, so its empty_streak reaches the alarm as any board's
    (rule 7; issue 180, §2.3): only a page that answers with no jobs archives one."""
    if company["archived_at"] is not None:
        db.update(conn, "company", company["id"], {"archived_at": None})


def poll_yc(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """One batch of the night's ycombinator boards (issue 180, §2.3): each board read as a poll reads one, but a page
    that answers with no jobs archives its company (archived_at, no alarm, still polled) and a board with jobs
    unarchives it; a failed page, a 404 included, counts toward empty_streak as any board's does (rule 7)."""
    after = max(payload.get("after") or "", db.yc_limited(conn) or "")
    if after and after > db.now(conn):                # waiting out a 429's Retry-After, whoever got it (§2.3)
        raise jobs.Defer(YC_LIMITED, run_after=after)
    if (stop := db.yc_stopped(conn)) is not None:
        return {"skipped": "yc_stopped", "polled": 0, "new": 0, "stop": stop}
    triaging = llm.poll_triage()
    boards, rest, wait, stop = list(payload["yc_boards"]), [], None, None
    deadline = ycombinator.clock() + YC_SECONDS
    polled = new = expired = 0
    archived, empty, failed, errors = [], [], [], []
    with ats.client() as client:
        for n, company_id in enumerate(boards):
            company = db.get(conn, "company", company_id)
            if company is None or company["ats"] != "ycombinator" or not company["ats_slug"] or company["status"] != "active":
                continue                             # changed since the poll enqueued it
            if ycombinator.clock() > deadline:
                rest = boards[n:]
                break
            try:
                listed, skipped, block = ycombinator.board(company["ats_slug"], client=client)
            except ycombinator.Limited as e:
                rest, wait = boards[n:], e.retry_after
                break
            except ycombinator.Blocked as e:
                stop = e.stop()
                break
            except ats.BoardError as e:
                failed.append((company, e))
                continue
            polled += 1
            keep_about(conn, company, block)
            read = yc_jobs(conn, company, listed, client=client, deadline=deadline)
            skipped += read["errors"]
            errors += [{**board_of(company), **s} for s in skipped]
            if listed:
                found = db.add_postings(conn, company["id"], read["ready"], source="poll", marked=not triaging)
                new += len(found["new"])
                if all(s["url"] for s in skipped):   # a job left out or unread is still on the board (§2.3)
                    board = ats.posting_url("ycombinator", company["ats_slug"], "")
                    expired += db.expire_missing(conn, board, {p["url"] for p in listed} | {s["url"] for s in skipped})
                db.update(conn, "company", company["id"], {"empty_streak": 0, "last_polled_at": db.now(conn),
                                                           "archived_at": None})
            elif skipped:                            # listed, but none parses: a failure, as on any board (§2.3)
                empty.append(count_empty(conn, company, skipped[0]["error"]))
                unarchive(conn, company)
            else:                                    # no jobs listed: archived, no alarm (Robin, Nov 19)
                db.update(conn, "company", company["id"], {"empty_streak": 0, "last_polled_at": db.now(conn),
                                                           "archived_at": company["archived_at"] or db.now(conn)})
                expired += db.expire_missing(conn, ats.posting_url("ycombinator", company["ats_slug"], ""), set(),
                                             nothing_listed=True)   # its jobs are gone (fix round 2)
                archived.append(board_of(company))
            if isinstance(read["interrupted"], ycombinator.Blocked):
                stop = read["interrupted"].stop()
                break
            if not read["complete"]:                 # its unread jobs wait for the next batch, this board first
                rest = boards[n:]
                if isinstance(read["interrupted"], ycombinator.Limited):
                    wait = read["interrupted"].retry_after
                break
    if failed and not polled and stop is None and wait is None and not any(e.answered for _, e in failed):
        raise RuntimeError("no YC page got an HTTP response, so nothing was counted (§2.3): "
                           + "; ".join(f"{c['ats_slug']}: {e}" for c, e in failed))
    empty += [count_empty(conn, company, str(error)) for company, error in failed]
    for company, _ in failed:
        unarchive(conn, company)
    gate = triage.gate_on_poll(conn)
    enqueue = []
    if rest and stop is None:
        enqueue.append({"kind": "poll_all", "priority": jobs.BACKGROUND,
                        "payload": {"yc_boards": rest, "poll_job_id": payload.get("poll_job_id"),
                                    **({"after": later(conn, wait)} if wait is not None else {})}})
    if triaging:
        enqueue += jobs.placed(conn, "triage_posting", db.triage_payloads(conn, per_company=True))   # issue 1028
        enqueue += jobs.placed(conn, "check_evidence", db.unchecked(conn))
    return {"polled": polled, "new": new, "expired": expired, "errors": errors, "empty": empty,
            "archived": archived, "rest": len(rest), **({"waits": wait} if wait is not None else {}),
            **({"yc_stop": stop} if stop is not None else {}),
            **({} if triaging and not sum(gate.values()) else {"gate_1": gate}), "enqueue": enqueue}


def keep_about(conn: sqlite3.Connection, company: dict, block: dict) -> None:
    """YC's own block about the company, from the jobs page just read (issue 710; §2.6, The form questions: company
    research): kept on company.about, stamped, when it changed, and its site set as company.domain, the host alone,
    only while the company has none, so company research has a site to read with no new request to YC."""
    if not block:
        return
    fields = {}
    if {k: v for k, v in (company.get("about") or {}).items() if k != "at"} != block:
        fields["about"] = {**block, "at": db.now(conn)}
    host = (urlsplit(block.get("site") or "").hostname or "").lower()
    if host and not (company.get("domain") or "").strip():
        fields["domain"] = host
    if fields:
        with db.transaction(conn):
            db.update(conn, "company", company["id"], fields)


def board_of(company: dict) -> dict:
    return {"company_id": company["id"], "name": company["name"], "ats": company["ats"],
            "slug": company["ats_slug"]}


def count_empty(conn: sqlite3.Connection, company: dict, error: str | None) -> dict:
    """An empty or failed board, a 404 included: empty_streak + 1 unless
    last_polled_at is already today (UTC), and last_polled_at now (§2.3).
    Returns its `empty` entry."""
    with db.transaction(conn):
        today = conn.execute("SELECT strftime('%Y-%m-%d', 'now')").fetchone()[0]
        streak = company["empty_streak"]
        if (company["last_polled_at"] or "")[:10] != today:
            streak += 1
        db.update(conn, "company", company["id"], {"empty_streak": streak, "last_polled_at": db.now(conn)})
    return {**board_of(company), "empty_streak": streak, "error": error}
