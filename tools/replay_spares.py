#!/usr/bin/env python3
"""
replay_spares.py: would code alone have filled the pages Opus planned twice for length? (docs/architecture.md §2.6, The
page's length; issue 2023). Free: no model call, no network, no key.

    python tools/replay_spares.py --db out/live-copy.db
    python tools/replay_spares.py --db out/live-copy.db --jobs 8015,8018 --out out/spares.md

It reads every finished or parked tailor job in DB, a sqlite3 .backup copy, never a checkout's own data/pipeline.db (it
refuses that one), whose first pass failed only on being too short and that ran a second. That first reply is built again
on today's bank and checks, code's rules applied as a pass applies them and Jev's two reads taken from the job; the
bullets the second pass added stand in for the spares the plan would have named, in that pass's order, each under the
requirement its plan names it for; and `tailor.fill_spares` fills the page. For each it prints whether code alone was
enough, the builds, the seconds, and code's bullets beside Opus's. A page today's bank or rules no longer find short, or
no longer let print, is named and counted apart, never as a page code filled.

The spares are Opus's second thoughts, not a list it was asked for, so the count says what code can do with good spares,
not how good the ones it will name are: the paid test says that. Run it in the project's venv, from the repository's root.
"""

import argparse
import contextlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from jobagent import bench, db                       # noqa: E402
from jobagent.agents import tailor                   # noqa: E402

ENOUGH, NOT_ENOUGH, NOT_SHORT, NOT_NOW = "code alone was enough", "not enough", "no longer short", "no longer prints"


def stored_passes(result: dict) -> list[dict]:
    """A tailor job's passes, a landed page's `layers` or a parked one's `passes`."""
    return result.get("layers") or (result.get("detail") or {}).get("passes") or []


def second_thoughts(first: dict, second: dict) -> list[dict]:
    """The bullets the second reply prints and the first didn't, in its order, as spares: each with the requirement the
    second plan names it for, by ID or by its quoted line."""
    had = {b["id"] for b in first["bullets"]}
    out = []
    for bid in dict.fromkeys(b["id"] for b in second["bullets"] if b["id"] not in had):
        item = next((it for it in second.get("plan") or [] if bid in (it.get("bullets") or [])), {})
        out.append({"id": bid, "requirement": item.get("requirement") or item.get("text") or ""})
    return out


def cases(conn, jobs: list[int] | None = None) -> list[dict]:
    """Each tailor job whose first pass was a plan that failed only on being too short, with a second pass after it."""
    out = []
    for row in conn.execute("SELECT * FROM job WHERE kind = 'tailor_resume' AND state IN ('done', 'needs_input') ORDER BY id"):
        job = db.decode("job", row)
        if jobs and job["id"] not in jobs:
            continue
        result = job["result"] or {}
        passes = [p for p in stored_passes(result) if p.get("reply")]
        if len(passes) < 2 or "plan" not in passes[0]["reply"] or not tailor.length_only(passes[0].get("failures") or []):
            continue
        last = result.get("last_reply") or (result.get("detail") or {}).get("last_reply") or {}
        posting = conn.execute("SELECT * FROM posting WHERE id = ?", (job["payload"]["posting_id"],)).fetchone()
        if posting is None:
            continue
        posting = db.decode("posting", posting)
        out.append({"job": job["id"], "posting": posting, "company": db.posting_company(conn, posting["id"]),
                    "first": passes[0]["reply"], "failed": [f["where"] for f in passes[0]["failures"]],
                    "spares": second_thoughts(passes[0]["reply"], passes[1]["reply"]),
                    "research": last.get("research"), "degree": last.get("degree")})
    return out


def replay(corpus, case: dict) -> dict:
    """The case's first reply built and checked as run_pass does, then filled: {outcome, builds, seconds, code, opus, why}.
    The page is written under tailor.OUT, which the caller points at a scratch folder."""
    posting = case["posting"]
    jd = posting.get("jd_text") or ""
    run = SimpleNamespace(corpus=corpus, job_id=case["job"], posting=posting, conn=None, change=None, own_summary=None,
                          history=[], rewrites=False, research=case["research"], degree=case["degree"],
                          domain="travel" if tailor.TRAVEL.search(jd) else "")
    reply, _ = tailor.without_deleted(corpus, tailor.bank_wording(case["first"])[0])
    reply["research"] = tailor.page_research(run)
    tailor.education_rule(reply, tailor.page_degree(run))
    tailor.apply_plan_rules(corpus, reply, posting)
    tailor.settle_summary(run, reply)
    tailor.publications_rule(corpus, reply, reply["research"])
    got = {"job": case["job"], "posting": posting["id"], "company": case["company"], "title": posting.get("title"),
           "failed": case["failed"], "opus": [s["id"] for s in case["spares"]], "code": [], "builds": 0, "seconds": 0.0, "why": ""}
    failures = tailor.check_structure(corpus, reply, variant=posting.get("variant"), jd=jd, shaped=False, rewrites=False)
    failures += tailor.plan_failures(corpus, reply, posting, case["company"])
    compiled = None
    if not failures:
        failures, _, _, compiled = tailor.checked_page(run, 1, reply, [])
    if not failures:
        return {**got, "outcome": NOT_SHORT}
    if not tailor.length_only(failures):
        return {**got, "outcome": NOT_NOW, "why": failures[0]["message"]}
    reply["spare"] = case["spares"]
    spared = tailor.spared_page(run, 1, reply, compiled, rewrites=False)
    return {**got, "outcome": ENOUGH if spared.filled else NOT_ENOUGH, "builds": spared.builds, "seconds": round(spared.seconds, 1),
            "code": [*spared.added, *(f"{new} for {old}" for old, new in spared.lengthened)],
            "why": spared.why}


def report(rows: list[dict]) -> str:
    """One line a page, why code alone wasn't enough, counted, then the count."""
    lines = []
    for r in rows:
        said = f"job {r['job']}, posting {r['posting']}, {r['company'] or 'no company'}, {r['title']}: {r['outcome']}"
        if r["outcome"] in (ENOUGH, NOT_ENOUGH):
            said += (f", {r['builds']} build{'' if r['builds'] == 1 else 's'}, {r['seconds']} s\n"
                     f"  code: {', '.join(r['code']) or 'nothing kept'}\n  Opus: {', '.join(r['opus']) or 'nothing added'}")
        lines.append(said + (f"\n  why: {r['why']}" if r["why"] else ""))
    count = lambda what: sum(r["outcome"] == what for r in rows)
    whys = Counter(r["why"] for r in rows if r["outcome"] == NOT_ENOUGH)
    lines += [f"not enough on {n}: {why}" for why, n in whys.most_common()]
    lines.append(f"{len(rows)} first passes failed only on being too short: code alone was enough on {count(ENOUGH)}, not on "
                 f"{count(NOT_ENOUGH)}; {count(NOT_SHORT)} no longer short on today's bank, {count(NOT_NOW)} no longer printing")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay stored short first passes with code's fill alone; no model call.")
    parser.add_argument("--db", required=True, help="a copy made with sqlite3 .backup, never a checkout's own; opened read-only")
    parser.add_argument("--jobs", help="comma-separated tailor job ids; every one in the copy if absent")
    parser.add_argument("--out", help="write the report here too")
    args = parser.parse_args(argv)
    if refused := bench._place_refusal(args.db):
        print(refused, file=sys.stderr)
        return 1
    if not Path(args.db).is_file():
        print(f"no database at {args.db}", file=sys.stderr)
        return 1
    with contextlib.closing(db.read_only(args.db)) as conn:
        found = cases(conn, [int(x) for x in args.jobs.split(",")] if args.jobs else None)
    rows = []
    with tempfile.TemporaryDirectory(prefix="replay-spares-") as folder, bench.tailor_out(Path(folder)):
        corpus = tailor.Corpus() if found else None
        for case in found:
            rows.append(replay(corpus, case))
            print(json.dumps(rows[-1], ensure_ascii=False), file=sys.stderr, flush=True)
    text = report(rows)
    print(text, end="")
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
