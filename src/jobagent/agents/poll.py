"""
poll_all: seed, then fetch every resolved board, diff against known URLs,
expire what left, count empty boards. Implements the design document, §2.3.

No model call and not an agent. Every posting a board lists is written before
anything judges it (db.add_postings). Successors come from row state (§2.1): a
triage_posting per discovered posting that needs one, and a check_evidence per
posting whose evidence check is still to come (§2.4).

THE REAL MODULE, CUT. The ATS boards' loop, the count of empty boards and the
refusal to count a night when nothing answered are the working system's code.
Cut, each shipping with its own stage: the discovery jobs a poll enqueues, the
Y Combinator batches, the search platforms' read in threads, gate 1 run at the
poll for postings stored without a triage, and the switch that pauses the
poller.
"""

import sqlite3

from jobagent import ats, db
from jobagent.agents import triage

SEEDS = "companies.txt"                              # in db.config_dir(): one company a line, a careers URL after it
TRANSPORT = None    # set: every board is fetched through this httpx transport, as tests and the recorded run do (§3)


def poll_all(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    seed_errors = []
    seeded = db.seed_companies(conn, db.config_dir() / SEEDS, errors=seed_errors)
    resolved = db.resolve_from_links(conn)           # this release's stand-in for discovery (§2.2)
    companies = [db.get(conn, "company", r["id"]) for r in conn.execute(
        "SELECT id, ats FROM company WHERE ats_slug IS NOT NULL AND status = 'active' ORDER BY id")
        if r["ats"] in ats.ADAPTERS]
    new = expired = 0
    empty, failed, errors = [], [], []
    with ats.client(TRANSPORT) as client:
        for company in companies:
            try:
                postings, skipped = ats.fetch_board(company["ats"], company["ats_slug"], client=client)
            except ats.BoardError as e:
                failed.append((company, e))              # counted below, unless nothing answered
                continue
            errors += [{**board_of(company), **s} for s in skipped]
            if postings:
                found = db.add_postings(conn, company["id"], postings, source="poll")
                new += len(found["new"])
                if all(s["url"] for s in skipped):       # a skipped posting is still on the board (§2.3)
                    board = ats.posting_url(company["ats"], company["ats_slug"], "")
                    listed = {p["url"] for p in postings} | {s["url"] for s in skipped}
                    expired += db.expire_missing(conn, board, listed)
                db.update(conn, "company", company["id"], {"empty_streak": 0, "last_polled_at": db.now(conn)})
            else:
                empty.append(count_empty(conn, company, skipped[0]["error"] if skipped else None))
    unanswered = [f"{c['ats']}/{c['ats_slug']}: {e}" for c, e in failed if not e.answered]
    if companies and len(unanswered) == len(companies):
        raise RuntimeError("no board got an HTTP response, so nothing was counted (§2.3): " + "; ".join(unanswered))
    empty += [count_empty(conn, company, str(error)) for company, error in failed]
    enqueue = [{"kind": "triage_posting", "payload": p} for p in db.triage_payloads(conn)]
    enqueue += [{"kind": "check_evidence", "payload": p} for p in unchecked(conn)]
    return {"seeded": seeded, "seed_errors": seed_errors, "resolved": resolved, "polled": len(companies), "new": new,
            "expired": expired, "errors": errors, "empty": empty, "enqueue": enqueue}


def unchecked(conn: sqlite3.Connection) -> list[dict]:
    """A check_evidence payload for every posting whose check is still to come, from state (§2.1, §2.4)."""
    ids = [r[0] for r in conn.execute("SELECT id FROM posting WHERE triage_model IS NOT NULL AND evidence_at IS NULL"
                                      " ORDER BY id")]
    return [found for posting_id in ids if (found := triage.unchecked(conn, posting_id))]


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
