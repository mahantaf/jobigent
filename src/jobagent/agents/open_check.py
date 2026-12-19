"""
check_open: every live posting read again, one at a time, to learn whether it is still open. Implements
docs/architecture.md §2.3 (Is it still open, issue 1278), with the `check_open` kind of §2.1 in the fetch lane.

No model call and not an agent. The night's timer and `cli check-open` enqueue it (`jobs.enqueue_check_open`); it
runs while `policy.poller_paused` is on, since it fetches no new posting and starts nothing that spends. It reads each
posting whose state is neither `rejected` nor `expired`, that is not archived and that has a web address, oldest
first, skipping one read in the last RECHECK_HOURS, each at its site's pace (ats/sites.py), for at most CHECK_SECONDS,
then hands the rest to a `check_open` of its own at BACKGROUND, so a link he adds never waits behind the whole night.

Each ATS answers from its own job-level read: Greenhouse's and Lever's job endpoints, Ashby's posting call, a YC job's
page and each search platform's one-job read (`job`, §5). Gone (404 or 410, or Ashby's empty posting) is `closed`; a
read that finds the job is `open`; anything else is `unknown`. A posting with no adapter is read at its URL: a 404 or
410 is closed, a redirect that ends on a search or careers home page is closed, everything else is unknown. Python
reads no page text to decide, and unknown changes nothing but its own count, which a read at its URL never adds to:
it can never find the posting open, so its unknown is evidence of nothing (issue 1347).

A closed posting becomes `expired`, as a board that stops listing it would make it (db.expire_missing): an applied one
only has its result recorded, `open_result` and `closed_at`, its state, archive and place untouched (Robin, Dec 16),
and so does a lead while a copy of it is live. Three unknowns in a row are listed in GET /api/alarms (`open_unknown`),
an applied posting never (issue 1347). A site stopped by a second 429 stays stopped for the rest of the run, its
follow-on jobs included: the rest's payload carries the stopped sites.

The deadline (§2.3, The deadline; issue 1377): a run's first job, under policy.jev_deadline decide, archives every live
posting whose stored deadline is before today, Pacific (deadline.archive_passed), with no model call, since the fetch
lane makes none; its result's `deadlines` holds what it archived and how many postings are not yet read. The read
itself, Jev's, is never made here (§2.1, Lanes).
"""

import sys
import time
from urllib.parse import urlsplit

from jobagent import ats, db, deadline, jobs
from jobagent.ats import ashby, sites, ycombinator

CHECK_SECONDS = 240                                  # a job starts no read after this, then hands the rest on (§2.3)
RECHECK_HOURS = 20                                   # a posting read this recently waits for the next night (§2.3)
SAID_AT_MOST = 50                                    # the unknowns a result names, at most
CLOSED_STATUSES = (404, 410)                         # gone (§2.3)
GAP, RETRY_AFTER, MAX_WAIT = sites.GAP, sites.RETRY_AFTER, sites.MAX_WAIT   # each site's pace, as a platform's (§2.3)
clock = time.monotonic                               # tests replace these
sleep = time.sleep

JOB_READS = {"greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}",
             "lever": "https://api.lever.co/v0/postings/{slug}/{job_id}"}   # 200 open, 404 closed (§2.3)
ASHBY_QUERY = """query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
  jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) { id }
}"""
# The last part of a path a redirect may end on that is a search or a careers home page, not a job (§2.3).
HOMES = {"", "careers", "career", "jobs", "job", "search", "job-search", "jobsearch", "search-jobs", "searchjobs",
         "search-results", "openings", "open-positions", "positions", "opportunities", "vacancies", "join-us", "joinus",
         "careers-home", "home", "index.html"}

_SELF = sys.modules[__name__]                        # the pace's knobs, read as a platform's (sites.pace)


class Skip(Exception):
    """A site that stopped this run (a second 429, YC's stop or wait): its postings are left for the next run."""


def due(conn, after: int) -> list:
    """The postings to read, past `after` by id (§2.3): live, not archived, with a web address, not read in the last
    RECHECK_HOURS. Applied, tailored, queued, parked and hand-added ones included."""
    return conn.execute(
        """SELECT id, url, state, copy_of, closed_at, open_unknowns FROM posting
           WHERE user_id = 1 AND id > ? AND state NOT IN ('rejected', 'expired') AND archived_at IS NULL
             AND (url LIKE 'http://%' OR url LIKE 'https://%')
             AND (open_checked_at IS NULL OR open_checked_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))
           ORDER BY id""", (after, f"-{RECHECK_HOURS} hours")).fetchall()


def check_open(payload: dict, *, conn, job_id: int) -> dict:
    after = int(payload.get("after") or 0)
    run = payload.get("run") or job_id
    rows = due(conn, after)
    deadline = clock() + CHECK_SECONDS
    skipped = {h for h in payload.get("stopped") or [] if isinstance(h, str)}   # stopped earlier in this run (§2.3)
    found, read, answered, last, rest = [], 0, 0, after, False
    where_of: dict = {}
    yc_stop = None
    with ats.client() as client:
        try:
            for n, row in enumerate(rows):
                if n and clock() > deadline:
                    rest = True
                    break
                last = row["id"]
                host = (urlsplit(row["url"]).hostname or "").lower()
                if host in skipped:
                    continue
                try:
                    result, said, heard = read_one(conn, row["url"], client=client, where_of=where_of)
                except Skip as e:
                    skipped.add(host)
                    if isinstance(e.__cause__, ycombinator.Blocked):
                        yc_stop = e.__cause__.stop()
                    continue
                read += 1
                answered += heard
                found.append((row, result, said))
        finally:
            for where in where_of.values():          # left out of the public code: the working candidate's own material
                if (close := getattr(where, "close", None)) is not None:
                    close()
    if read and not answered:                        # nothing answered: say nothing of any posting, read again (§2.3)
        raise RuntimeError(f"no read of {read} postings got an HTTP response, so nothing was recorded (§2.3)")
    counts, closed, expired = {"open": 0, "closed": 0, "unknown": 0}, [], 0
    with db.transaction(conn):
        stamp = db.now(conn)
        for row, result, said in found:
            counts[result] += 1
            changed = record(conn, row["id"], result, stamp, counts=adapter_reads(row["url"]))
            if result == "closed":
                closed.append({"posting_id": row["id"], "url": row["url"], "said": said, "expired": changed})
                expired += changed
    deadlines = passed_deadlines(conn) if not after else None
    enqueue = [{"kind": "check_open", "payload": {"after": last, "run": run, "stopped": sorted(skipped)}, "priority": jobs.BACKGROUND}] if rest else []
    return {"run": run, "checked": read, **counts, "expired": expired, "closed_postings": closed,
            "unknown_said": [{"posting_id": r["id"], "said": s} for r, res, s in found if res == "unknown"][:SAID_AT_MOST],
            "sites_stopped": sorted(skipped), **({"yc_stop": yc_stop} if yc_stop else {}),
            "rest": rest, **({"deadlines": deadlines} if deadlines is not None else {}), "enqueue": enqueue}


def passed_deadlines(conn) -> dict:
    """The night's deadline archive (§2.3, The deadline): {archived, unread}, the postings archived and how many are not
    yet read; under a policy.jev_deadline that is not a mode, {error}, the open check's reads kept (rule 6: named,
    never a default)."""
    try:
        archived = deadline.archive_passed(conn)
    except ValueError as e:
        return {"error": str(e)}
    return {"archived": archived, "unread": deadline.unread(conn)}


def adapter_reads(url: str) -> bool:
    """Does an adapter read this posting's job, so a read can find it open? A link only `by_url` reads cannot (§2.3)."""
    found = ats.recognize(url)
    return found is not None and found[2] is not None


def record(conn, posting_id: int, result: str, stamp: str, *, counts: bool = True) -> bool:
    """One posting's read written (§2.3): open_checked_at, open_result and the unknowns in a row; closed sets closed_at
    once and expires the posting, unless it is applied, or a lead with a live copy, which only record. An open read
    clears closed_at. An unknown adds to the count only when `counts`, a read that could have found it open (issue
    1347); otherwise the count goes back to 0. Whether its state changed."""
    now = conn.execute("SELECT state, copy_of, closed_at, open_unknowns, archived_at FROM posting WHERE id = ?",
                       (posting_id,)).fetchone()
    if now is None:
        return False
    fields = {"open_checked_at": stamp, "open_result": result,
              "open_unknowns": now["open_unknowns"] + 1 if result == "unknown" and counts else 0}
    if result == "open":
        fields["closed_at"] = None
    expire = False
    if result == "closed":
        fields["closed_at"] = now["closed_at"] or stamp
        expire = (now["state"] not in ("applied", "rejected", "expired") and now["archived_at"] is None
                  and not (now["copy_of"] is None and db.live_copy(conn, posting_id)))
        if expire:
            fields["state"] = "expired"
    db.update(conn, "posting", posting_id, fields)
    return expire


def read_one(conn, url: str, *, client, where_of: dict) -> tuple[str, str, bool]:
    """(result, what was heard, whether anything answered) for one posting's URL (§2.3). Raises Skip when its site
    stopped this run."""
    try:
        if not adapter_reads(url):
            return by_url(client, url)
        kind, slug, job_id = ats.recognize(url)
        if kind in JOB_READS:
            status, _ = sites.fetch(client, JOB_READS[kind].format(slug=slug, job_id=job_id), platform=_SELF,
                                    limit=ats.PAGE_LIMIT)
            return by_status(status)
        if kind == "ashby":
            return ashby_read(client, slug, job_id)
        if kind == "ycombinator":
            return yc_read(conn, url, client=client)
        return platform_read(conn, kind, slug, job_id, client=client, where_of=where_of)
    except sites.Stopped as e:
        raise Skip(str(e)) from e
    except ats.BoardError as e:
        if e.status in CLOSED_STATUSES:
            return "closed", f"HTTP {e.status}", True
        return "unknown", str(e), e.answered
    except Exception as e:                           # noqa: BLE001: one posting's surprise is its own unknown
        return "unknown", f"unexpected error: {type(e).__name__}: {e}", True


def by_status(status: int) -> tuple[str, str, bool]:
    if status == 200:
        return "open", "HTTP 200", True
    if status in CLOSED_STATUSES:
        return "closed", f"HTTP {status}", True
    return "unknown", f"HTTP {status}", True


def ashby_read(client, slug: str, job_id: str) -> tuple[str, str, bool]:
    """Ashby's own posting call (the one its page makes): a posting it knows is open, `jobPosting` null is closed."""
    status, body = sites.fetch(client, ashby.FORM_API, platform=_SELF, limit=ats.PAGE_LIMIT, post={
        "operationName": "ApiJobPosting", "query": ASHBY_QUERY,
        "variables": {"organizationHostedJobsPageName": slug, "jobPostingId": job_id}})
    data = sites.as_json(status, body, "posting")
    posting = (data.get("data") or {}).get("jobPosting") if isinstance(data, dict) else None
    if isinstance(data, dict) and isinstance(data.get("data"), dict) and posting is None:
        return "closed", "Ashby knows no such posting", True
    if isinstance(posting, dict):
        return "open", "listed", True
    return "unknown", "posting: unexpected response", True


def yc_read(conn, url: str, *, client) -> tuple[str, str, bool]:
    """A YC job's own page: read is open, a 404 or 410 closed. While YC's stop or a 429's wait holds, Skip (§2.3)."""
    if db.yc_stopped(conn) is not None or db.yc_limited(conn) is not None:
        raise Skip("YC is stopped or waiting")
    try:
        ycombinator.describe(url, client=client)
    except (ycombinator.Limited, ycombinator.Blocked) as e:
        raise Skip(str(e)) from e
    return "open", "listed", True


def platform_read(conn, kind: str, host: str, job_id: str, *, client, where_of: dict) -> tuple[str, str, bool]:
    """A search platform's one-job read (`job`, §5): found is open, a 404 or 410 closed (§2.3)."""
    from jobagent.agents import discover            # on use: discover imports the poll and triage
    key = (kind, host.lower())
    if key not in where_of:
        try:
            where_of[key] = discover.search_site(conn, kind, host, client=client)
        except sites.NotASite as e:
            raise ats.BoardError(str(e), answered=True) from e
    ats.PLATFORMS[kind].job(client, where_of[key], job_id)
    return "open", "listed", True


def by_url(client, url: str) -> tuple[str, str, bool]:
    """A posting no adapter reads, at its own URL (§2.3): 404 or 410 closed, a redirect ending on a search or careers
    home page closed, everything else unknown. No page text is read."""
    response, _ = sites.request(client, url, platform=_SELF, limit=ats.PAGE_LIMIT)
    status = response.status_code
    if status in CLOSED_STATUSES:
        return "closed", f"HTTP {status}", True
    if response.history and home(str(response.url), url):
        return "closed", f"redirected to {response.url}", True
    return "unknown", f"HTTP {status}" + (f", redirected to {response.url}" if response.history else ""), True


def home(final: str, asked: str) -> bool:
    """Is `final`, where a redirect from `asked` ended, a search or careers home page: another path whose last part is
    one of HOMES, or the site's root (§2.3)?"""
    end, start = urlsplit(final), urlsplit(asked)
    path = end.path.rstrip("/").lower()
    if path == start.path.rstrip("/").lower() and end.hostname == start.hostname:
        return False
    return path.rsplit("/", 1)[-1] in HOMES
