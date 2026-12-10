"""
python -m jobagent.cli: run the pipeline's spine and read what it stored.

WRITTEN FOR THE PUBLIC REPOSITORY. The working system's command line has about
forty commands over parts not published yet; this one has the five that the
published spine needs. `poll` is the same command there: it enqueues a
poll_all and returns.

    run        enqueue a poll and drain the table in this process, then list
    poll       enqueue a poll_all for a worker to take
    postings   list every stored posting with its verdict, fit and reason
    show ID    one posting: its rows, where the score lost points, its calls
    alarms     boards that have returned nothing for too many days

`--recorded` runs with no network and no key: boards are answered from
examples/boards and model calls from examples/replies. `--recorded-boards`
answers the boards from files and sends the model calls live, which needs a
key. With neither, boards are fetched live too.
"""

import argparse
import sys
from pathlib import Path

from jobagent import db, jobs, llm, recorded, worker
from jobagent.agents import poll, triage

BOARDS = db.ROOT / "examples" / "boards"
REPLIES = db.ROOT / "examples" / "replies"


def use_recordings(boards: Path = BOARDS, replies: Path = REPLIES) -> None:
    """Every board from `boards` and every model reply from `replies`, for this process."""
    poll.TRANSPORT = recorded.transport(boards)
    llm.REPLAY_DIR = Path(replies)


def reason(p: dict) -> str:
    """The one line why, as the list shows it: Python's line for a scored posting, the rationale otherwise."""
    return triage.verdict_line(p) or "not triaged yet"


def listing(conn) -> str:
    """Every posting, best fit first: verdict, fit, state, company, title, and the line why."""
    lines = []
    for p in db.postings(conn):
        fit = "  -" if p["triage_score"] is None else f"{p['triage_score']:3d}"
        lines.append(f"{p['id']:>3}  {p['triage_verdict'] or '-':8}  {fit}  {p['state']:10}  "
                     f"{p['company'] or '-'}: {p['title']}")
        lines.append(f"     {reason(p)}")
        if p["triage_flags"]:
            lines.append(f"     flags: {', '.join(p['triage_flags'])}")
    return "\n".join(lines) or "no postings stored"


def shown(conn, posting_id: int) -> str:
    """One posting in full: what the model extracted, what code made of it, and the calls behind it."""
    p = db.get(conn, "posting", posting_id)
    out = [f"{p['title']}  ({p['location'] or 'no location'})", p["url"],
           f"state {p['state']}, verdict {p['triage_verdict'] or '-'}, fit {p['triage_score']}",
           f"why: {reason(p)}"]
    fields, scored = p["triage_fields"] or {}, p["triage_scoring"] or {}
    if db.gate_1_decided(p):
        out.append("decided by gate 1: rules in code, no model call")
    for r, row in zip(scored.get("rows", []), fields.get("requirements", [])):
        out.append(f"  row {r['n']} [{row['section']}, weight {row['weight']}] {r['status']} "
                   f"(credit {r['credit']:.2f}{'' if r['scored'] else ', not scored'}): {row['text']}")
        for x, part in zip(r["parts"], row["parts"]):
            notes = [n for n, on in (("quote not in the posting", x["unverified"]), ("no usable evidence", x["no_evidence"]),
                                     ("never claimed", x["never_claimed"]), (f"check: {x.get('ruling')}", x.get("ruling")))
                     if on]
            out.append(f"    part {x['p']} model said {part['status']}, cites {x['evidence'] or 'nothing'}"
                       + (f" [{'; '.join(notes)}]" if notes else ""))
    account = triage.score_account(fields, scored) if fields else None
    if account and account["before_check"] is not None:
        out.append(f"  the evidence check moved the fit from {account['before_check']} to {scored['score']}")
    if p["triage_model"]:
        out.append(f"triage: model {p['triage_model']}, prompt {p['triage_prompt_hash']}, block {p['triage_block_hash']}")
    if p["evidence_at"]:
        out.append(f"evidence check: model {p['evidence_model']}, prompt {p['evidence_prompt_hash']}")
        extras = p["evidence_scoring"] or {}
        for item in (p["evidence_fields"] or {}).get("left_out", []):
            out.append(f"  a qualification no row covered: {item['text']}")
        if extras.get("ignored"):
            out.append(f"  rulings ignored: {extras['ignored']}")
    return "\n".join(out)


def alarms(conn) -> str:
    streak = llm.policy()["empty_streak_alarm"]
    found = db.empty_boards(conn, streak)
    return "\n".join(f"{c['name']} ({c['ats']}/{c['slug']}): {c['empty_streak']} days with no postings"
                     for c in found) or f"no board has been empty for {streak} days"


def run(conn) -> str:
    """Enqueue a poll, drain the table, and say what happened: the poll's own result, each job's end, the list."""
    job_id, _ = jobs.enqueue_poll(conn)
    ran = worker.run(conn, until_empty=True)
    polled = db.get(conn, "job", job_id)["result"]
    out = [f"ran {ran} jobs",
           f"poll: {polled.get('polled', 0)} boards, {polled.get('new', 0)} new postings stored, "
           f"{len(polled.get('errors', []))} entries that would not parse, {len(polled.get('empty', []))} empty or failed"]
    out += [f"  {e['name']} ({e['ats']}/{e['slug']}): {e['error'] or 'no postings'}, day {e['empty_streak']}"
            for e in polled.get("empty", [])]
    ends = conn.execute("SELECT state, count(*) FROM job GROUP BY state ORDER BY state").fetchall()
    calls = conn.execute("SELECT count(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0) FROM llm_call").fetchone()
    out.append("jobs: " + ", ".join(f"{n} {state}" for state, n in ends))
    out.append(f"model calls logged: {calls[0]} ({calls[1]} tokens in, {calls[2]} out)")
    waiting = conn.execute("SELECT id, kind, state, error FROM job WHERE state NOT IN ('done')").fetchall()
    out += [f"  job {j['id']} ({j['kind']}) is {j['state']}: {((j['error'] or '').strip().splitlines() or [''])[-1]}"
            for j in waiting]
    return "\n".join(out) + "\n\n" + listing(conn)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobagent.cli", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("run", "poll", "postings", "show", "alarms"))
    ap.add_argument("id", nargs="?", type=int, help="a posting's id, for show")
    ap.add_argument("--recorded", action="store_true", help="no network, no key: recorded boards and replies")
    ap.add_argument("--recorded-boards", action="store_true", help="recorded boards, live model calls (needs a key)")
    ap.add_argument("--db", type=Path, help="the database file; default JOBAGENT_DB, else var/jobigent.db")
    args = ap.parse_args(argv)
    if args.command == "show" and args.id is None:
        ap.error("show needs a posting's id")
    if args.recorded:
        use_recordings()
    elif args.recorded_boards:
        poll.TRANSPORT = recorded.transport(BOARDS)
    conn = db.connect(args.db)
    try:
        db.migrate(conn)
        if args.command == "run":
            if errors := worker.start_errors():
                raise SystemExit(f"not started: {'; '.join(errors)}")
            print(run(conn))
        elif args.command == "poll":
            job_id, new = jobs.enqueue_poll(conn)
            print(f"poll_all job {job_id} {'enqueued' if new else 'is already waiting'}")
        elif args.command == "postings":
            print(listing(conn))
        elif args.command == "show":
            print(shown(conn, args.id))
        else:
            print(alarms(conn))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
