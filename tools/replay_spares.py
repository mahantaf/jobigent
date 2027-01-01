#!/usr/bin/env python3
"""
replay_spares.py: would code alone have filled the pages Opus planned twice for length? (docs/architecture.md §2.6, The
page's length; issue 2023, any role since issue 2455). Free: no model call, no network, no key.

    python tools/replay_spares.py --db out/live-copy.db
    python tools/replay_spares.py --db out/live-copy.db --jobs 8015,8018 --out out/spares.md

It reads every finished or parked tailor job in DB, a sqlite3 .backup copy, never a checkout's own data/pipeline.db (it
refuses that one), whose first pass failed only on being too short and that ran a second. That first reply is built again
on today's bank and checks, code's rules applied as a pass applies them and Jev's two reads taken from the job; the
bullets the second pass added stand in for the spares the plan would have named, in that pass's order, each under the
requirement its plan names it for; and `tailor.fill_spares` fills the page. For each it prints whether code alone was
enough, the builds, the seconds, code's bullets beside Opus's, whether the page then prints the same bullets as Opus's
second plan, each spare refused with the check that refused it, and, on a page left short, the bullets past the most
spares the fill takes, which it never tried (issue 2463). The count at the end gives the pages filled against
the bar of 50 in 60, the pages the same as Opus's, what refused a spare on the pages left short, and the builds and
seconds. A page today's bank or rules no longer find short, or no longer let print, is named and counted apart, never as
a page code filled.

Three more readings of the same pages stand beside that one, each its own count (issue 2513): only the first 2 spares; the
spares the fill takes, in reverse order; and no spares at all, the pages that hold their floor as first built, with how
many of them print the Jobigent entry code put in. The replay runs as with `policy.plan_spares` on, whatever the
checkout's policy says, since that is what it measures: a short page keeps code's own Jobigent entry.

The spares are hindsight, and the report says so: Opus's second thoughts, not a list it was asked for, so the count says
what code can do with good spares, not how good the ones it will name are: the paid test says that. Run it in the
project's venv, from the repository's root.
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
FIRST_TWO, REVERSED = "only the first 2 spares", "the spares in reverse order"   # the readings beside today's (issue 2513)
BAR = (50, 60)                                       # Fable's bar of Dec 30: 50 of the 60 short pages filled
HINDSIGHT = ("These spares are hindsight: the bullets Opus added on its second pass, once it was told the page was short, not "
             "spares it named beforehand. This is what code can do with good spares, not how good the ones the plan names will be.")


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
                    "spares": second_thoughts(passes[0]["reply"], passes[1]["reply"]), "second": passes[1]["reply"],
                    "research": last.get("research"), "degree": last.get("degree")})
    return out


def admitted(corpus, posting: dict, second: dict, spare: dict) -> dict:
    """The spare under the first requirement the second plan names it for that admits it: a gated project's bullet (Gannet,
    Driftwood, the thesis) prints only for one about its terms, and the plan may name it under others first."""
    gated = {p["id"] for p in corpus.backers.get(spare["id"], [])} & set(tailor.PLAN_GATED)
    terms = [t for p in gated for t in tailor.plan_terms(corpus).get(p, [])]
    for item in (second.get("plan") or []) if gated else []:
        if spare["id"] in (item.get("bullets") or []) and tailor.about(tailor.cited_text(item, posting) or "", terms):
            return {**spare, "requirement": item.get("requirement") or item.get("text") or ""}
    return spare


def settled(run, stored: dict) -> dict:
    """A stored reply with today's bank wording and code's rules applied, as run_pass applies them before the checks."""
    corpus = run.corpus
    reply, _ = tailor.without_deleted(corpus, tailor.bank_wording(stored)[0])
    reply["research"] = tailor.page_research(run)
    tailor.education_rule(reply, tailor.page_degree(run))
    tailor.apply_plan_rules(corpus, reply, run.posting)
    tailor.settle_summary(run, reply)
    tailor.publications_rule(corpus, reply, reply["research"])
    return reply


@contextlib.contextmanager
def spares_on():
    """The tailor's code as it runs with policy.plan_spares on, for the replay alone (issue 2513)."""
    previous, tailor.plan_spares = tailor.plan_spares, lambda: True
    try:
        yield
    finally:
        tailor.plan_spares = previous


@spares_on()
def replay(corpus, case: dict) -> dict:
    """The case's first reply built and checked as run_pass does, then filled: {outcome, builds, seconds, code, opus, same,
    refused, untried, why, readings, entry}, `same` whether the filled page prints the bullets of Opus's second plan, in
    any order, and `untried` the bullets past tailor.MAX_SPARES on a page left short. `readings` says whether each other choice of spares
    filled the page too, and `entry`, on a page no longer short, whether it prints the Jobigent entry code put in. The
    page is written under tailor.OUT, which the caller points at a scratch folder."""
    posting = case["posting"]
    jd = posting.get("jd_text") or ""
    run = SimpleNamespace(corpus=corpus, job_id=case["job"], posting=posting, conn=None, change=None, own_summary=None,
                          history=[], rewrites=False, research=case["research"], degree=case["degree"],
                          domain="travel" if tailor.TRAVEL.search(jd) else "")
    reply = settled(run, case["first"])
    got = {"job": case["job"], "posting": posting["id"], "company": case["company"], "title": posting.get("title"),
           "failed": case["failed"], "opus": [s["id"] for s in case["spares"]], "code": [], "same": False, "refused": [],
           "untried": [], "builds": 0, "seconds": 0.0, "why": "", "readings": {}, "entry": False}
    failures = tailor.check_structure(corpus, reply, variant=posting.get("variant"), jd=jd, shaped=False, rewrites=False)
    failures += tailor.plan_failures(corpus, reply, posting, case["company"])
    compiled = None
    if not failures:
        failures, _, _, compiled = tailor.checked_page(run, 1, reply, [])
    if not failures:
        return {**got, "outcome": NOT_SHORT, "entry": bool(tailor.jobagent_droppable(corpus, reply))}
    if not tailor.length_only(failures):
        return {**got, "outcome": NOT_NOW, "why": failures[0]["message"]}
    reply["spare"] = [admitted(corpus, posting, case["second"], s) for s in case["spares"]]
    spared = tailor.spared_page(run, 1, reply, compiled, rewrites=False)
    taken = reply["spare"][:tailor.MAX_SPARES]
    readings = {}
    for name, folder, chosen in ((FIRST_TWO, "1-two", taken[:2]), (REVERSED, "1-reversed", taken[::-1])):
        readings[name] = (spared if chosen == taken else   # the same spares in the same order: the same page
                          tailor.spared_page(run, folder, {**reply, "spare": chosen}, compiled, rewrites=False)).filled
    ids = lambda r: {b["id"] for b in r["bullets"]}
    return {**got, "outcome": ENOUGH if spared.filled else NOT_ENOUGH, "builds": spared.builds, "seconds": round(spared.seconds, 1),
            "readings": readings, "code": spared.added, "same": spared.filled and ids(spared.reply) == ids(settled(run, case["second"])),
            "refused": [list(pair) for pair in spared.refused],
            "untried": [] if spared.filled else got["opus"][tailor.MAX_SPARES:], "why": spared.why}


def report(rows: list[dict]) -> str:
    """What the spares are, one entry a page, then the counts: the pages filled against the bar, those the same as Opus's
    second plan, why the rest weren't filled and which checks refused a spare on them, the builds and the seconds, and the
    three other readings."""
    lines = [HINDSIGHT]
    for r in rows:
        said = f"job {r['job']}, posting {r['posting']}, {r['company'] or 'no company'}, {r['title']}: {r['outcome']}"
        if r["outcome"] in (ENOUGH, NOT_ENOUGH):
            said += (f", {r['builds']} build{'' if r['builds'] == 1 else 's'}, {r['seconds']} s"
                     f"{', the same bullets as Opus' if r['same'] else ''}\n"
                     f"  code: {', '.join(r['code']) or 'nothing kept'}\n  Opus: {', '.join(r['opus']) or 'nothing added'}")
            said += "".join(f"\n  refused {bid}: {check}" for bid, check in r["refused"])
            if r.get("untried"):
                said += f"\n  not tried, past the {tailor.MAX_SPARES} spares the fill takes: {', '.join(r['untried'])}"
            said += "".join(f"\n  {name}: {ENOUGH if filled else NOT_ENOUGH}" for name, filled in r.get("readings", {}).items())
        lines.append(said + (f"\n  why: {r['why']}" if r["why"] else ""))
    count = lambda what: sum(r["outcome"] == what for r in rows)
    short = [r for r in rows if r["outcome"] == NOT_ENOUGH]
    tried = [r for r in rows if r["outcome"] in (ENOUGH, NOT_ENOUGH)]
    lines += [f"not enough on {n}: {why}" for why, n in Counter(r["why"] for r in short).most_common()]
    checks = Counter(check for r in short for check in {check for _, check in r["refused"]})   # each page once a check
    lines += [f"a spare refused on {n} of the pages left short: {check}" for check, n in checks.most_common()]
    lines.append(f"{len(rows)} first passes failed only on being too short: code alone was enough on {count(ENOUGH)}, not on "
                 f"{count(NOT_ENOUGH)}; {count(NOT_SHORT)} no longer short on today's bank, {count(NOT_NOW)} no longer printing")
    lines.append(f"the same bullets as Opus's second plan on {sum(r['same'] for r in rows)} of the {count(ENOUGH)} filled")
    lines.append(f"{sum(r['builds'] for r in tried)} builds, at most {max((r['builds'] for r in tried), default=0)} a page; "
                 f"{sum(r['seconds'] for r in tried):.1f} s, at most {max((r['seconds'] for r in tried), default=0.0):.1f} a page")
    met = count(ENOUGH) * BAR[1] >= BAR[0] * len(tried) if tried else False
    lines.append(f"the bar is {BAR[0]} of {BAR[1]} filled: {count(ENOUGH)} of {len(tried)} here, {'met' if met else 'not met'}")
    lines += [f"{name}: {sum(r.get('readings', {}).get(name, False) for r in tried)} of {len(tried)} filled"
              for name in (FIRST_TWO, REVERSED)]
    lines.append(f"no spares at all: {count(NOT_SHORT)} of {len(tried) + count(NOT_SHORT)} hold their floor as first built, "
                 f"{sum(r.get('entry', False) for r in rows)} of them printing the Jobigent entry code put in")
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
