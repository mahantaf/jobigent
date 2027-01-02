"""
Triage calibration: the user's labels, scores recomputed with no model call, the
postings an older prompt or candidate block judged, and cli compare's and
cli recheck's estimates and reports; cli bench-triage's sample, its two arms and its report (issue 2072; the
run itself is bench.py's); and cli jev-replay's postings, what the new
title and description reads make of each, and the lists by name (issue 1701).
Implements docs/architecture.md §2.4 (Calibration; The replay by name).

Nothing here migrates a database: the CLI checks db.require_current first, so
dev code pointed at the live database can't upgrade it under the worker.
"""

import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from pathlib import Path

from jobagent import db, gate, jobs, llm, posting_read
from jobagent.agents import triage

ROOT = Path(__file__).resolve().parents[2]
LABELS_PATH = ROOT / "config" / "triage-labels.yaml"   # resolved from the module, as db.py's paths are (§1)
LABEL_KEYS = {"posting_id", "company", "title", "verdict"}   # verdicts only since step 5f (§2.4)
VERDICTS = ("apply", "consider", "skip")
RETRIAGE_STATES = ("triaged", "rejected")             # never one you selected, sent or saw expire (§2.4)
HELD_STATES = ("queued", "tailored")                 # keep their verdict and state; a lower one is a flag (§2.4)


def load_labels(path: str | Path = LABELS_PATH) -> list[dict]:
    """The labels: each {posting_id, company, title, verdict}. Anything else in
    an entry, a score range included, or a posting labelled twice, by id or
    by company and title once normalized (the key match_labels reads), raises
    ValueError: the file holds the user's reading and nothing else (§2.4)."""
    data = llm.load_yaml(Path(path).read_text(encoding="utf-8")) or {}
    labels = data.get("labels")
    if not isinstance(labels, list):
        raise ValueError(f"{path}: no labels list")
    seen, keys = set(), set()
    for i, label in enumerate(labels, 1):
        if not isinstance(label, dict) or set(label) != LABEL_KEYS:
            raise ValueError(f"{path}: label {i} must hold posting_id, company, title and verdict, nothing else")
        if not all(type(label[k]) is str and label[k] for k in ("company", "title")):
            raise ValueError(f"{path}: label {i} needs a company and a title, each a non-empty string")
        if type(label["posting_id"]) is not int or label["posting_id"] in seen:
            raise ValueError(f"{path}: label {i} has a posting_id that is not an int, or is used twice")
        if label["verdict"] not in VERDICTS:
            raise ValueError(f"{path}: label {i} has verdict {label['verdict']!r}, not apply, consider or skip")
        if (key := (normalized(label["company"]), normalized(label["title"]))) in keys:
            raise ValueError(f"{path}: label {i} has the company and title of another label: one label a posting")
        seen.add(label["posting_id"])
        keys.add(key)
    return labels


def normalized(text: str | None) -> str:
    """A company or title as labels are matched on it: case folded, every run of

your own text goes here
"""
    return " ".join(re.sub(r"(?:[^\w+#]|_)+", " ", unicodedata.normalize("NFKC", text or "").casefold()).split())


def match_labels(labels: list[dict], postings: list[dict]) -> dict:
    """Each label matched to a posting of the database being read, each
    posting {id, company, title, replied}: one whose company and title equal the
    label's once normalized. The label's posting_id only chooses among several
    matches: the one with that id, if there is one; failing that, a repost, the
    one posting among them with a triage reply (replied), if exactly one has
    one. The ids come from the
    database the labels were made on, which may number postings differently
    (§2.4). {matched: each matched label with posting_id this database's id
    and label_id its own, missing: the labels with no match, several: (label,
    how many it matches) for each it can't choose among}."""
    by_key: dict[tuple[str, str], list[int]] = {}
    replied = {p["id"] for p in postings if p.get("replied")}
    for p in postings:
        if p["company"] is not None:
            by_key.setdefault((normalized(p["company"]), normalized(p["title"])), []).append(p["id"])
    out = {"matched": [], "missing": [], "several": []}
    for label in labels:
        found = by_key.get((normalized(label["company"]), normalized(label["title"])), [])
        if len(found) > 1 and label["posting_id"] in found:
            found = [label["posting_id"]]
        elif len(found) > 1 and len(answered := [pid for pid in found if pid in replied]) == 1:
            found = answered                         # a repost: the one triaged
        if not found:
            out["missing"].append(label)
        elif len(found) > 1:
            out["several"].append((label, len(found)))
        else:
            out["matched"].append({**label, "posting_id": found[0], "label_id": label["posting_id"]})
    return out


def unmatched(match: dict, where: str = "this database") -> list[str]:
    """One line per label match_labels() couldn't match: not in `where`, or
    matching several postings, which it then can't choose among (§2.4)."""
    return ([f"{x['company']}, {x['title']}: not in {where}" for x in match["missing"]]
            + [f"{x['company']}, {x['title']}: matches {n} postings" for x, n in match["several"]])


def match_warning(match: dict, where: str = "this database") -> str | None:
    """The report's first line when fewer than half the labels match (§2.4)."""
    total = len(match["matched"]) + len(match["missing"]) + len(match["several"])
    if 2 * len(match["matched"]) >= total:
        return None
    return (f"Most labels don't match {where}'s postings; agreement here covers only"
            f" {len(match['matched'])} of them.")


def gate_1(posting: dict, overridden: bool) -> dict | None:
    """Gate 1's decision on a posting as the pipeline would make it today, as
    {verdict, gate_1: its rationale}; None when it goes to gate 2 or its latest
    triage job overrode gate 1 (§2.4). The posting carries its company name, which the field rule reads (issue 189), and
    its source and kept_at, since no title rule reads the user's own (triage.own; issues 1682 and 1696; an older compare file has
    neither)."""
    if overridden:
        return None
    decided = triage.gate_1(posting["title"] or "", posting.get("jd_text", posting.get("jd")) or "",
                            posting["location"] or "", posting["company"] or "", own=triage.own(posting))
    return {"verdict": decided["verdict"], "gate_1": decided["rationale"]} if decided else None


def recompute(posting: dict, threshold: int, overridden: bool = False) -> dict | None:
    """The score, scoring, flags and Python's verdict today's WEIGHTS and checks
    give a stored reply, with no model call, and model_verdict, the reply's own,
    for comparison; None for a reply from before step 5d, which has no
    requirement rows. stored is the verdict --write would store: Python's,
    except on a queued or tailored posting, which keeps its own and is flagged
    check_lowered_verdict when Python's is lower. Gate 1 first, as the pipeline applies it: a posting
    gate 1 decides today is {verdict, gate_1}, with no score. The facts are
    the ones the block printed when it was triaged, as triage_scoring kept
    them, so a ledger edit since changes nothing. A posting whose evidence
    check has landed is rescored with its rulings, so a recomputed score never
    undoes the check (§2.4)."""
    if (decided := gate_1(posting, overridden)) is not None:
        return decided
    fields = posting["triage_fields"] or {}
    if "requirements" not in fields:
        return None
    facts, projects = triage.kept_facts(posting["triage_scoring"]), triage.kept_projects(posting["triage_scoring"])
    rulings = (posting["evidence_fields"] or {}).get("rulings", []) if posting.get("evidence_at") else None
    title, jd = posting["title"] or "", posting["jd_text"] or ""
    scored = triage.judged(fields, triage.scoring(fields, title=title, jd=jd, facts=facts, rulings=rulings,
                                                  projects=projects))
    verdict = stored = scored["verdict"]["verdict"]
    lowered = False
    if posting.get("state") in HELD_STATES and posting.get("triage_verdict") in triage.RANK:
        stored = posting["triage_verdict"]
        lowered = triage.RANK[verdict] < triage.RANK[stored]
    flags = list(dict.fromkeys(fields.get("flags", []) + triage.python_flags(fields, title, jd, threshold, scored,
                                                                              verdict=stored, lowered=lowered)))
    return {"score": scored["score"], "scoring": scored, "flags": flags, "verdict": verdict,
            "model_verdict": fields["verdict"], "stored": stored}


def agrees(verdict: str, label: str) -> bool:
    """Does a verdict agree with a label? Gate 1's blocked agrees with skip (§2.4)."""
    return verdict == label or (verdict == "blocked" and label == "skip")


def disagreements(labels: list[dict], results: dict[int, dict | None]) -> list[str]:
    """One line per label the recomputed triage disagrees with: a verdict that
    differs, gate 1's named with its rationale. A label with nothing to
    compare is not a disagreement: not_comparable() lists it (§2.4)."""
    out = []
    for label in labels:
        pid, name = label["posting_id"], label["title"]
        if (got := results.get(pid)) is None or agrees(got["verdict"], label["verdict"]):
            continue
        by = f" (gate 1: {got['gate_1']})" if "gate_1" in got else ""
        model = f" (the model's {got['model_verdict']})" if got.get("model_verdict", got["verdict"]) != got["verdict"] else ""
        out.append(f"{pid} {name}: verdict {got['verdict']}{by}{model}, labelled {label['verdict']}")
    return out


def agreement(labels: list[dict], results: dict[int, dict | None]) -> str:
    """How many comparable labels Python's verdict agrees with, and the model's
    own past gate 1 beside it, for comparison (§2.4)."""
    got = [(x, results[x["posting_id"]]) for x in labels if results.get(x["posting_id"]) is not None]
    python = sum(agrees(r["verdict"], x["verdict"]) for x, r in got)
    model = sum(agrees(r.get("model_verdict", r["verdict"]), x["verdict"]) for x, r in got)
    return f"verdict agrees on {python} of {len(got)} (the model's own: {model})"


def not_comparable(labels: list[dict], postings: list[dict], results: dict[int, dict | None]) -> list[str]:
    """One line per posting nothing can be compared for, apart from the
    disagreements: a matched label (match_labels) whose posting neither the model nor gate 1 decided, then every
    posting the model triaged before step 5d, labelled or not, listed as one
    to retriage and never rescored (§2.4)."""
    out = [f"{label['posting_id']} {label['title']}: not triaged"
           for label in labels if label["posting_id"] not in results]
    return out + [f"{p['id']} {' '.join((p['title'] or '').split())}: v1 reply, retriage it"
                  for p in postings if p["id"] in results and results[p["id"]] is None]


def write_scores(conn: sqlite3.Connection, rescored: dict[int, dict],
                 read_at: dict[int, tuple[str | None, str | None, str]]) -> list[int]:
    """In one transaction, store each recomputed score, scoring, flags and
    verdict, but only on a posting whose (triage_at, evidence_at, state) are
    still the ones read: a triage that landed since wrote a newer reply, a
    check that landed since a reading an older recomputation lacks, and a
    state that moved since a verdict read for another; none may be overwritten.
    The state moves by the new verdict only where it is still the one the old
    verdict set (triaged for apply or consider, rejected for skip), so a state
    set by hand is never undone; a hand skip (db.hand_skip) keeps everything,
    so Undo skip still restores it; a queued or tailored posting keeps its
    verdict and state (§2.4). The ids written."""
    written = []
    with db.transaction(conn):
        for pid, r in rescored.items():
            now = conn.execute("SELECT triage_at, evidence_at, state, triage_verdict FROM posting WHERE id = ?",
                               (pid,)).fetchone()
            if now is None or (now["triage_at"], now["evidence_at"], now["state"]) != read_at[pid]:
                continue
            if db.hand_skip(now):                    # you skipped it: its verdict is what Undo skip reads
                continue
            columns = {"triage_score": r["score"], "triage_scoring": r["scoring"], "triage_flags": r["flags"],
                       "triage_verdict": r["stored"]}
            if now["state"] == triage.STATE.get(now["triage_verdict"]):
                columns["state"] = triage.STATE[r["stored"]]
            db.update(conn, "posting", pid, columns)
            written.append(pid)
    return written


def current_hashes() -> tuple[str, str]:
    """(triage.md's prompt hash, the candidate block's hash) as a call made now would record them (§3, §2.4): the brief
    wording's hash while policy.brief lists triage (#133)."""
    raw, _ = llm.load("triage")
    return llm.variant_hash(raw, None, brief=llm.brief_wanted("triage")), triage.block_hash(triage.candidate_block())


def stale(conn: sqlite3.Connection, *, prompt_hash: str, block_hash: str,
          posting_ids: list[int] | None = None) -> list[int]:
    """The postings cli retriage chooses (§2.4), by id: those the model judged
    with another prompt or candidate block, NULL counting as another, and those
    gate 1 would now decide (gate_1_now). Each has triage_model set, is in
    triaged or rejected and not a hand skip (db.hand_skip), with no triage job
    pending. Gate 1's decisions have no triage_model and never come back."""
    older = [r["id"] for r in _judged(conn, "AND (p.triage_prompt_hash IS NOT ? OR p.triage_block_hash IS NOT ?)",
                                      [prompt_hash, block_hash], posting_ids)]
    return sorted({*older, *gate_1_now(conn, posting_ids)})


def average_triage_cost(conn: sqlite3.Connection) -> float | None:
    """What one triage call has cost on average, or None with no priced one yet (§2.4)."""
    return conn.execute("SELECT avg(cost) FROM llm_call WHERE prompt = 'triage' AND cost IS NOT NULL").fetchone()[0]


def gate_1_now(conn: sqlite3.Connection, posting_ids: list[int] | None = None) -> list[int]:
    """The postings the model judged that gate 1 would now decide, so a gate-1
    rule change reaches them; one whose latest triage job overrode gate 1 is
    not one (§2.4). By id."""
    return [r["id"] for r in _judged(conn, "", [], posting_ids)
            if gate_1(dict(r), False) is not None and not db.overridden(conn, r["id"])]


def _judged(conn: sqlite3.Connection, also: str, args: list, posting_ids: list[int] | None) -> list[sqlite3.Row]:
    """The postings a retriage may choose: triage_model set, not archived, in triaged or
    rejected and not a hand skip, no triage job pending, and `also` (§2.4)."""
    sql = f"""SELECT p.id, p.state, p.triage_verdict, p.title, p.location, p.jd_text, p.source, p.kept_at,
                     c.name AS company FROM posting p
              LEFT JOIN company c ON c.id = p.company_id
              WHERE p.triage_model IS NOT NULL AND {db.LIVE}
                AND p.state IN ({', '.join('?' * len(RETRIAGE_STATES))})
                {also}
                AND NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'triage_posting'
                                  AND json_extract(j.payload, '$.posting_id') = p.id
                                  AND j.state IN ({', '.join('?' * len(db.PENDING))}))"""
    args = [*RETRIAGE_STATES, *args, *db.PENDING]
    if posting_ids is not None:
        sql += f" AND p.id IN ({', '.join('?' * len(posting_ids))})"
        args += posting_ids
    return [r for r in conn.execute(sql + " ORDER BY p.id", args).fetchall() if not db.hand_skip(r)]


def retriage(conn: sqlite3.Connection, posting_ids: list[int], *, priority: int | None,
             prompt_hash: str, block_hash: str) -> list[int]:
    """For each posting, one transaction checks again that it is still one
    stale() would choose (triaged or rejected, judged with another prompt or
    block or one gate 1 would now decide, no triage job pending), then sets it
    back to discovered and enqueues triage_posting, skip_gate_1 inherited from
    its latest triage job as an override's re-enqueue does (§2.4), at
    `priority`, or with None at 0 when gate 1 would now decide it, which costs
    no model call, else at the posting's place in the claim order (§2.1,
    Priority). A posting that changed
    since it was chosen is left alone. The job ids, in posting order."""
    out = []
    for posting_id in posting_ids:
        with db.transaction(conn):
            if not stale(conn, prompt_hash=prompt_hash, block_hash=block_hash, posting_ids=[posting_id]):
                continue
            if priority is not None:
                at = priority
            elif gate_1_now(conn, [posting_id]):         # read while it is still triaged or rejected
                at = jobs.BACKGROUND
            else:
                at = jobs.places(conn, [posting_id])[posting_id]
            db.update(conn, "posting", posting_id, {"state": "discovered"})
            payload = {"posting_id": posting_id, **({"skip_gate_1": True} if db.overridden(conn, posting_id) else {})}
            out.append(jobs.enqueue(conn, "triage_posting", payload, priority=at))
    return out


# ------------------------------------------------------------- cli compare (§2.4)

CHARS_PER_TOKEN = 3                                  # the estimate's input count: an over-estimate for English
CHECK_ROWS_TOKENS = 1500                             # a check's input beyond triage's: the rendered rows
HISTORY_ROWS = 50                                    # the source's latest calls an expected output averages


def estimate(cases: list[dict], triage_models: list[str], check_models: list[str], pol: dict,
             history: dict[str, list[int]], brief: bool = False) -> dict:
    """What a compare run would send and cost, before it sends anything (§2.4), its triage prompt in the brief wording
    with `brief` (#133).
    Input is each filled triage prompt at CHARS_PER_TOKEN, a check's that plus
    CHECK_ROWS_TOKENS; output is at most max_tokens, and expected at the mean
    output of the source's own calls of that prompt capped at max_tokens, or a
    quarter of max_tokens when it has none. Priced at policy.prices with no cache counted, so the
    cost is high rather than low, and at llm.BATCH_PRICE_FACTOR of that."""
    _, body = llm.load("triage", brief)
    inputs = [math.ceil(len(f"{llm.CACHE_MARK}\n".join(llm.fill(body, case))) / CHARS_PER_TOKEN) for case in cases]
    out = {"triage_calls": len(cases) * len(triage_models),
           "check_calls": len(cases) * len(triage_models) * len(check_models),
           "input": 0, "expected_output": 0, "worst_output": 0, "expected": 0.0, "worst": 0.0}
    plan = [("triage", m, 0, 1) for m in triage_models]   # (prompt, model, extra input, runs per posting)
    plan += [("evidence_check", m, CHECK_ROWS_TOKENS, len(triage_models)) for m in check_models]
    for prompt, model, extra, times in plan:
        prices, ceiling = llm.price(pol, model), llm.knob(pol, "max_tokens", prompt)
        seen = history.get(prompt) or []
        expected = min(sum(seen) / len(seen), ceiling) if seen else ceiling / 4   # max_tokens may have fallen since
        tokens_in = times * sum(i + extra for i in inputs)
        calls = times * len(inputs)
        out["input"] += tokens_in
        out["expected_output"] += calls * expected
        out["worst_output"] += calls * ceiling
        out["expected"] += (tokens_in * prices["input"] + calls * expected * prices["output"]) / 1_000_000
        out["worst"] += (tokens_in * prices["input"] + calls * ceiling * prices["output"]) / 1_000_000
    out["calls"] = out["triage_calls"] + out["check_calls"]
    return out


def load_compare(path: str | Path) -> dict:
    """A compare file as cli compare wrote it (§2.4)."""
    run = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(run, dict) or not {"block", "postings", "triage", "pairings"} <= set(run):
        raise ValueError(f"{path}: not a compare file (no block, postings, triage and pairings)")
    return run


def pairing_results(run: dict, threshold: int) -> dict[tuple[str, str], dict[int, dict | None]]:
    """Per (triage model, check model), each posting's verdict, score and
    flags as Python computes them from the file's replies, with provenance
    checked against the block the file saved (§2.4). A posting whose triage
    failed is None; one whose check errored is scored at triage's reading, as
    the live pipeline leaves a failed check: no rulings, so no check_incomplete
    and nothing lowered, with first_score its score and checked False; so is
    one whose reply lists no rows, which gets no check, as in the pipeline.
    Gate 1 comes first, as in the pipeline: a posting it decides is {verdict,
    gate_1}, whatever reply an older file holds for it, an override read from
    the posting's skip_gate_1 (none in a file from before step 5f). The verdict
    is Python's, model_verdict the reply's own; as in the pipeline, a posting
    whose first reading is a skip is never checked, and the check's reading can
    only lower the verdict (§2.4, v3.1)."""
    facts, projects = triage.printed_facts(run["block"]), triage.project_ids(run["block"])
    postings = {p["posting_id"]: p for p in run["postings"]}
    decided = {pid: d for pid, p in postings.items() if (d := gate_1(p, p.get("skip_gate_1", False))) is not None}
    out = {}
    for pairing in run["pairings"]:
        firsts = {c["posting_id"]: c for c in run["triage"][pairing["triage_model"]]}
        results = dict(decided)
        for check in pairing["checks"]:
            pid = check["posting_id"]
            if pid in decided:
                continue
            first = firsts[pid]
            if first["fields"] is None:
                results[pid] = None
                continue
            fields, p = first["fields"], postings[pid]
            first_read = triage.judged(fields, triage.scoring(fields, title=p["title"], jd=p["jd"], facts=facts,
                                                              projects=projects))
            checked = check["fields"] is not None and first_read["verdict"]["verdict"] != "skip"   # never checked
            scored = first_read
            if checked:
                scored = triage.judged(fields, triage.scoring(fields, title=p["title"], jd=p["jd"], facts=facts,
                                                              rulings=check["fields"]["rulings"], projects=projects))
                scored["verdict"]["verdict"] = triage.lowest(first_read["verdict"]["verdict"],
                                                             scored["verdict"]["verdict"])
            scored.setdefault("first_score", scored["score"])   # an unchecked posting: nothing changed
            flags = list(dict.fromkeys(fields["flags"] + triage.python_flags(fields, p["title"], p["jd"], threshold,
                                                                              scored)))
            results[pid] = {"verdict": scored["verdict"]["verdict"], "model_verdict": fields["verdict"],
                            "score": scored["score"], "first_score": scored["first_score"],
                            "scoring": scored, "flags": flags, "checked": checked}
        out[(pairing["triage_model"], pairing["check_model"])] = results
    return out


def _tokens(calls: list[dict | None]) -> dict:
    """The four token counts and the dollars of some calls, NULL read as 0."""
    keys = ("tokens_in", "cache_read_tokens", "cache_write_tokens", "tokens_out", "cost")
    return {k: sum((c or {}).get(k) or 0 for c in calls) for k in keys}


def _cost_line(label: str, t: dict) -> str:
    return (f"  {label}: input {t['tokens_in']}, cache read {t['cache_read_tokens']},"
            f" cache write {t['cache_write_tokens']}, output {t['tokens_out']};"
            f" ${t['cost']:.2f} standard, ${t['cost'] * llm.BATCH_PRICE_FACTOR:.2f} batch")


BRIEF_PROMPTS = ("triage", "evidence_check")         # what cli compare --brief sends brief (#133, §2.4)
BRIEF_SAID = {"triage": "triage", "evidence_check": "the check"}   # each as brief_line names it


def brief_line(sent: list[str] | bool) -> str:
    """The line a compare file whose `sent` prompts were brief starts with, naming those alone (#133; issue 2199). A
    file from before issue 1135 holds true, both."""
    sent = BRIEF_PROMPTS if sent is True else sent
    return (f"brief wording: {' and '.join(BRIEF_SAID[p] for p in BRIEF_PROMPTS if p in sent)} replied without the "
            "explanations written after the answers (#133)")


def report(run: dict, labels: list[dict], threshold: int) -> str:
    """Per pairing (§2.4): the verdicts that agree with the labels, gate 1's
    included, and how many gate 1 decided with no call; what the check
    changed; the triage and check tokens, cache reads and writes apart, and
    their cost at standard and batch prices; then each disagreement."""
    lines = [brief_line(run["brief"])] if run.get("brief") else []   # a --brief run says so first (#133)
    marked = [x for x in labels if x["posting_id"] in {p["posting_id"] for p in run["postings"]}]
    for (tm, cm), results in pairing_results(run, threshold).items():
        pairing = next(p for p in run["pairings"] if (p["triage_model"], p["check_model"]) == (tm, cm))
        triaged_calls = [c["call"] for c in run["triage"][tm]]
        checked_calls = [c["call"] for c in pairing["checks"]]
        got = [(x, results.get(x["posting_id"])) for x in marked]
        got = [(x, r) for x, r in got if r is not None]
        done = [r for r in results.values() if r is not None and "gate_1" not in r]
        gated = sum(r is not None and "gate_1" in r for r in results.values())
        lowered = [sum(row["credit"] < row["first_credit"] for row in r["scoring"]["rows"]) for r in done
                   if r["checked"]]
        moved = [r["score"] - r["first_score"] for r in done if r["score"] != r["first_score"]]
        first_mismatch = sum(triage.mismatch(r["verdict"], r["first_score"]) for r in done)
        now_mismatch = sum(triage.mismatch(r["verdict"], r["score"]) for r in done)
        lines += [f"{tm} triage, {cm} check: {len(results)} postings",
                  f"  labels: {agreement(marked, results)}; gate 1 decided {gated} with no call",
                  f"  check: {sum(lowered)} rows lowered on {sum(1 for n in lowered if n)} postings;"
                  f" {len(moved)} scores changed"
                  + (f", by {sum(moved) / len(moved):+.1f} on average" if moved else "")
                  + f"; score mismatches {first_mismatch} before, {now_mismatch} after",
                  _cost_line("triage", _tokens(triaged_calls)),
                  _cost_line("check", _tokens(checked_calls)),
                  _cost_line("total", _tokens(triaged_calls + checked_calls))]
        errored = sum(c["error"] is not None and c["posting_id"] in {p for p, r in results.items()   # a reply, no check
                                                                      if r is not None and "gate_1" not in r}
                      for c in pairing["checks"])
        lines.append(f"  errors: {sum(c['error'] is not None for c in run['triage'][tm])} triage,"
                     f" {errored} check")
        lines += [f"  {line}" for line in disagreements(marked, results)]
    return "\n".join(lines)


# ------------------------------------------------------------- cli bench-triage (§2.4, issue 2072)

STORED_VERDICT = "COALESCE(json_extract(p.triage_scoring, '$.verdict.verdict'), p.triage_verdict)"
# ^ Python's own verdict of the stored result: a queued posting keeps its column when the check lowers it (§2.4)
STORED_CALLS = {"triage": ("triage_posting", "triage_prompt_hash", "triage_at"),   # prompt: its job's kind, its hash's
                "evidence_check": ("check_evidence", "evidence_prompt_hash", "evidence_at")}   # column, when it was stored


def bench_stopped(posting: dict, overridden: bool) -> str | None:
    """Why cli bench-triage can't take a posting, or None: gate 1 decided it, Python's rules or Jev's (a verdict and no
    model), or would today; or it has no company or no text, which live never sends either."""
    if posting["company"] is None:
        return "no company"
    if posting["triage_verdict"] is not None and posting["triage_model"] is None:
        return "gate 1 stopped it"
    if (decided := gate_1(posting, overridden)) is not None:
        return f"gate 1 would stop it today: {decided['gate_1']}"
    return None if (posting["jd_text"] or "").strip() else "no posting text"


def bench_sample(conn: sqlite3.Connection, n: int, *, model: str, prompt_hash: str) -> list[int]:
    """`--sample N`: the ids of N postings whose stored triage used this model and prompt, the newest triage first, taken
    from apply, consider and skip in turn, so in equal parts while each has one left and then from those that have."""
    queues = {v: iter([r[0] for r in conn.execute(
        f"""SELECT p.id FROM posting p WHERE p.triage_model = ? AND p.triage_prompt_hash = ? AND {STORED_VERDICT} = ?
            ORDER BY p.triage_at DESC, p.id DESC""", (model, prompt_hash, v))]) for v in VERDICTS}
    taken: list[int] = []
    while queues and len(taken) < n:
        for verdict in list(queues):
            if len(taken) == n:
                break
            found = next((pid for pid in queues[verdict] if not bench_stopped(*bench_posting(conn, pid))), None)
            if found is None:
                del queues[verdict]
            else:
                taken.append(found)
    return taken


def bench_posting(conn: sqlite3.Connection, posting_id: int) -> tuple[dict, bool] | None:
    """A posting with its company's name, and whether its latest triage overrode gate 1; None when there is none."""
    row = conn.execute("SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
                       " WHERE p.id = ?", (posting_id,)).fetchone()
    return None if row is None else (db.decode("posting", row), db.overridden(conn, posting_id))


def bench_labels(conn: sqlite3.Connection, labels: list[dict]) -> dict:
    """match_labels over every posting of the database, as cli compare reads them."""
    return match_labels(labels, [dict(r) for r in conn.execute(
        "SELECT p.id, p.title, c.name AS company, p.triage_model IS NOT NULL AS replied"
        " FROM posting p JOIN company c ON c.id = p.company_id")])


def at_standard(call: dict) -> float:
    """A call's dollars at the standard price: a batch's row holds its at BATCH_PRICE_FACTOR."""
    return (call["cost"] or 0) / (llm.BATCH_PRICE_FACTOR if call["batch_id"] is not None else 1)


def arm_cost(calls: list[dict]) -> dict:
    """What an arm's calls used: the four token counts, the dollars paid and the same at the standard price."""
    return {**_tokens(calls), "standard": sum(at_standard(c) for c in calls), "calls": len(calls)}


def _reading(fields: dict, rulings: list[dict] | None, case: dict, facts: dict, projects: dict | None,
             threshold: int) -> dict:
    """A triage reply and its check's rulings (None with no check) read as triage_posting and check_evidence read them:
    {verdict, fit, flags, rows}, the verdict only lowered by the check, each row {text, section, credit}."""
    title, jd = case["title"], case["jd"]
    scored = triage.judged(fields, triage.scoring(fields, title=title, jd=jd, facts=facts, projects=projects))
    verdict = scored["verdict"]["verdict"]
    flags = list(dict.fromkeys(fields["flags"] + triage.python_flags(fields, title, jd, threshold, scored)))
    if rulings is not None:
        scored = triage.judged(fields, triage.scoring(fields, title=title, jd=jd, facts=facts, rulings=rulings,
                                                      projects=projects))
        verdict = triage.lowest(verdict, scored["verdict"]["verdict"])
        flags = triage.rechecked_flags(flags, fields, scored, verdict)
    return {"verdict": verdict, "fit": scored["score"], "flags": flags, "rows": _arm_rows(fields, scored)}


def _arm_rows(fields: dict, scored: dict) -> list[dict]:
    credits = {r["n"]: r.get("credit") for r in scored.get("rows") or []}
    return [{"text": row["text"], "section": row.get("section"), "credit": credits.get(n)}
            for n, row in enumerate(fields.get("requirements") or [], 1)]


def stored_arm(conn: sqlite3.Connection, posting: dict, case: dict, threshold: int, *,
               no_check: bool = False) -> dict | None:
    """The stored result, the arm never paid for again: Python's verdict, the fit, the flags (without
    check_lowered_verdict, which says only that the posting was queued), the rows, whether its check landed, and the
    tokens and dollars of every priced call its two jobs made, a refused or failed try's too, as the new arm counts its
    own, None where their rows are gone. Each job is the last with a priced call no later than the result it stored
    (`triage_at`, `evidence_at`), so a later one that was paid for and stored nothing is not counted. `drifted` when today's Python reads the same stored
    replies to another verdict or fit, so a rule changed since is not taken for the new arm's doing. With `no_check`
    (issue 2514) a checked posting's arm is its stored rows scored again by today's Python without the check's rulings,
    the check's calls not counted, and `with_check` keeps the verdict and fit it was stored with. None for a posting no
    model triaged."""
    if posting["triage_model"] is None:
        return None
    fields, scored = posting["triage_fields"] or {}, posting["triage_scoring"] or {}
    was_checked = posting["evidence_at"] is not None
    checked = was_checked and not (no_check and "requirements" in fields)
    calls = []
    for prompt, (kind, column, at) in STORED_CALLS.items():
        if prompt == "evidence_check" and not checked:
            continue
        calls.append([dict(r) for r in conn.execute(
            """WITH paid AS (SELECT l.* FROM llm_call l JOIN job j ON j.id = l.job_id
                             WHERE l.prompt = ? AND l.prompt_hash = ? AND l.cost IS NOT NULL AND j.kind = ?
                               AND json_extract(j.payload, '$.posting_id') = ?)
               SELECT tokens_in, cache_read_tokens, cache_write_tokens, tokens_out, cost, batch_id FROM paid
               WHERE job_id = (SELECT job_id FROM paid WHERE created_at <= ? ORDER BY id DESC LIMIT 1) ORDER BY id""",
            (prompt, posting[column], kind, posting["id"], posting[at]))])
    arm = {"verdict": (scored.get("verdict") or {}).get("verdict") or posting["triage_verdict"],
           "fit": posting["triage_score"], "rows": _arm_rows(fields, scored), "checked": checked,
           "flags": [f for f in posting["triage_flags"] or [] if f != triage.CHECK_LOWERED_FLAG],
           "model": posting["triage_model"], "prompt_hash": posting["triage_prompt_hash"],
           "block_hash": posting["triage_block_hash"], "triage_at": posting["triage_at"],
           "cost": arm_cost([c for tries in calls for c in tries]) if all(calls) else None}
    if "requirements" in fields:                     # a reply from before step 5d has no rows to read again
        rulings = (posting["evidence_fields"] or {}).get("rulings", []) if checked else None
        facts, projects = triage.kept_facts(scored), triage.kept_projects(scored)
        now = _reading(fields, rulings, case, facts, projects, threshold)
        if checked == was_checked:
            arm["drifted"] = (now["verdict"], now["fit"]) != (arm["verdict"], arm["fit"])
        else:                                        # the arm is today's reading, so no rule has changed since it
            first = triage.scoring(fields, title=case["title"], jd=case["jd"], facts=facts, projects=projects)
            arm.update(with_check={"verdict": arm["verdict"], "fit": arm["fit"]}, verdict=now["verdict"], fit=now["fit"],
                       rows=now["rows"], drifted=False,      # every flag but the check's own three stays as stored
                       flags=triage.rechecked_flags(arm["flags"], fields, first, now["verdict"]))
    return arm


def check_rows(case: dict, fields: dict, block: str) -> str | None:
    """evidence_check.md's rows for a new triage reply, or None where live makes no check: a skip, no row, no part to
    ask, or `check` false on the case."""
    scored = triage.judged(fields, triage.scoring(fields, title=case["title"], jd=case["jd"],
                                                  facts=triage.printed_facts(block), projects=triage.project_ids(block)))
    if (not case["check"] or scored["verdict"]["verdict"] not in triage.CHECKED_VERDICTS or not fields["requirements"]
            or not triage.asked(scored)):
        return None
    return triage.rows_text(fields, scored, block)


def again_arm(case: dict, replies: dict, calls: list[dict], block: str, threshold: int) -> dict | None:
    """The new arm from its two saved replies; None with no triage reply. A check that failed leaves triage's reading,
    as live leaves it."""
    fields = (replies.get("triage") or {}).get("fields")
    if fields is None:
        return None
    check = (replies.get("evidence_check") or {}).get("fields")
    return {**_reading(fields, check["rulings"] if check else None, case, triage.printed_facts(block),
                       triage.project_ids(block), threshold),
            "checked": check is not None, "cost": arm_cost(calls)}


def compared_arms(stored: dict, again: dict, label: str | None) -> dict:
    """What moved between the two arms: the verdict, and against the user's label toward it, away from it or neither; the fit's
    difference, None where either has none; the flags and the rows only one arm has, rows matched by text as labels are
    (`normalized`), a text given twice matched twice."""
    old, new = Counter(normalized(r["text"]) for r in stored["rows"]), Counter(normalized(r["text"]) for r in again["rows"])

    def only(rows: list[dict], left: Counter) -> list[str]:
        out = []
        for r in rows:
            if left[key := normalized(r["text"])] > 0:
                left[key] -= 1
                out.append(r["text"])
        return out

    moved = stored["verdict"] != again["verdict"]
    was, now = (agrees(a["verdict"], label) for a in (stored, again)) if label else (None, None)
    return {"verdict_changed": moved,
            "against_label": (("toward" if now else "away" if was else "neither") if moved and label else None),
            "fit_difference": None if None in (stored["fit"], again["fit"]) else again["fit"] - stored["fit"],
            "flags_gained": [f for f in again["flags"] if f not in stored["flags"]],
            "flags_lost": [f for f in stored["flags"] if f not in again["flags"]],
            "rows_gained": only(again["rows"], new - old), "rows_lost": only(stored["rows"], old - new)}


def bench_totals(postings: list[dict]) -> dict:
    """The report's counts over the postings with both arms (`changes` set); the labels' over those of them the user labelled,
    those with a new arm only counted apart (`labelled_alone`), and the prices over those whose stored calls are still
    there, so both arms count the same postings."""
    both = [p for p in postings if p.get("changes")]
    labelled = [p for p in both if p["label"]]
    priced = [p for p in both if p["stored"]["cost"]]
    alone = [p for p in postings if p["label"] and p["again"] and not p["stored"]]   # no model had triaged them
    fits = [d for p in both if (d := p["changes"]["fit_difference"]) is not None]
    mean = lambda values: sum(values) / len(values) if values else None   # noqa: E731
    ways = Counter(f"{p['stored']['verdict']} to {p['again']['verdict']}" for p in both if p["changes"]["verdict_changed"])
    cost = {arm: {k: sum(p[arm]["cost"][k] for p in priced)
                  for k in ("tokens_in", "cache_read_tokens", "cache_write_tokens", "tokens_out", "cost", "standard")}
            for arm in ("stored", "again")}
    return {"postings": len(postings), "compared": len(both), "verdicts_changed": sum(ways.values()), "ways": dict(ways),
            "labelled": len(labelled),
            "agree": {arm: sum(agrees(p[arm]["verdict"], p["label"]) for p in labelled) for arm in ("stored", "again")},
            "labelled_alone": {"postings": len(alone), "agree": sum(agrees(p["again"]["verdict"], p["label"]) for p in alone)},
            "against_label": dict(Counter(w for p in labelled if (w := p["changes"]["against_label"]))),
            "fits": len(fits), "fit_difference": mean(fits), "fit_moved": mean([abs(d) for d in fits]),
            "flags_changed": sum(bool(p["changes"]["flags_gained"] or p["changes"]["flags_lost"]) for p in both),
            "rows_gained": mean([len(p["changes"]["rows_gained"]) for p in both]),
            "rows_lost": mean([len(p["changes"]["rows_lost"]) for p in both]),
            "priced": len(priced), "cost": cost,
            "rescored": sum("with_check" in p["stored"] for p in both),
            "checked_apart": sum(p["stored"]["checked"] != p["again"]["checked"] for p in both),
            "drifted": sum(bool(p["stored"].get("drifted")) for p in both)}


CHECK_FROM = {"flag": "from the flag --no-check", "setting": "from the console's setting", "profile": "from the profile"}


def check_words(run: dict) -> str:
    """Whether a bench-triage run's evidence check runs, and where that came from (issue 2514): `run["check"]`, {on, from},
    absent on a run started before it was kept, whose cases alone say who is checked."""
    model, asked = run["models"]["evidence_check"], sum(c["check"] for c in run["cases"])
    if (check := run.get("check")) is None:
        return f"the check on {model} for {asked} of them, its setting not kept by this run"
    said = CHECK_FROM[check["from"]]
    if check["on"]:
        return f"the check on {model}, on {said}"
    return f"the check off, {said}" + (f", but asked on {model} for the {asked} whose stored result had it" if asked else "")


def _arm_line(name: str, arm: dict) -> str:
    fit = lambda a: "none" if a["fit"] is None else a["fit"]   # noqa: E731
    was = f" (stored with its check as {w['verdict']}, fit {fit(w)})" if (w := arm.get("with_check")) else ""
    paid = ("its calls are not in the copy" if arm["cost"] is None else
            f"{arm['cost']['tokens_in'] + arm['cost']['cache_read_tokens'] + arm['cost']['cache_write_tokens']:,} tokens in,"
            f" {arm['cost']['tokens_out']:,} out, ${arm['cost']['cost']:.4f} (${arm['cost']['standard']:.4f} standard)")
    return (f"  - {name}: {arm['verdict']}, fit {fit(arm)}, {len(arm['rows'])} rows,"
            f" {'checked' if arm['checked'] else 'no check'}{was};"
            f" flags {', '.join(arm['flags']) or 'none'}; {paid}")


def bench_triage_report(run: dict, postings: list[dict], totals: dict) -> str:
    """bench-triage's report.md (§2.4): the counts, then each posting with both arms, those whose verdict changed first."""
    t, n = totals, totals["compared"]
    count = lambda k, one: f"{k} {one}{'' if k == 1 else 's'}"   # noqa: E731
    how = [("the brief wording" if run["brief_run"] else "live's wording"), f"effort {run['effort'] or 'as live'}",
           "in batches" if run["batch"] else "at once"]
    out = [f"# bench-triage {run['label']}", "",
           f"{count(t['postings'], 'posting')}, {n} with both arms; again: {', '.join(how)}, triage on"
           f" {run['models']['triage']}, {check_words(run)}. Stored: the copy's own result, not"
           " paid for again.", ""]
    if n:
        ways = "".join(f"; {k} {v}" for k, v in sorted(t["ways"].items()))
        out.append(f"- Verdicts changed: {t['verdicts_changed']} of {n}{ways}")
        if t["labelled"]:
            moved = t["against_label"]
            out.append(f"- Against his label, {count(t['labelled'], 'posting')}: stored agrees on {t['agree']['stored']}, again on"
                       f" {t['agree']['again']}; changed toward it {moved.get('toward', 0)}, away from it {moved.get('away', 0)},"
                       f" neither {moved.get('neither', 0)}")
        else:
            out.append("- Against his label: no labelled posting has both arms")
        out.append("- Fit, again less stored: " + (f"{t['fit_difference']:+.1f} on average, {t['fit_moved']:.1f} either way,"
                                                   f" over {count(t['fits'], 'posting')}" if t["fits"] else "no fit in both arms"))
        out.append(f"- Flags changed on {t['flags_changed']} of {n}")
        out.append(f"- Requirement rows a posting: {t['rows_gained']:.1f} gained, {t['rows_lost']:.1f} lost")
        for arm in ("stored", "again") if t["priced"] else ():
            c = t["cost"][arm]
            out.append(f"- Price, {arm}, over {count(t['priced'], 'posting')}: ${c['cost']:.2f} paid, ${c['standard']:.2f} at the"
                       f" standard price, ${c['standard'] / t['priced']:.4f} a posting; {c['tokens_in']:,} input,"
                       f" {c['cache_read_tokens']:,} cache read, {c['cache_write_tokens']:,} cache write,"
                       f" {c['tokens_out']:,} output tokens")
        if not t["priced"]:
            out.append("- Price: no posting's stored calls are in the copy")
    if t["rescored"]:
        out.append(f"- The stored arm of {count(t['rescored'], 'posting')} that had the evidence check is scored again without"
                   " its rulings, from its stored rows, and its price leaves the check out, so both arms read alike")
    if alone := t["labelled_alone"]["postings"]:
        out.append(f"- Against his label, {count(alone, 'posting')} with no stored triage: again agrees on"
                   f" {t['labelled_alone']['agree']}")
    notes = [(t["checked_apart"], "had the evidence check in one arm only"),
             (t["drifted"], "stored under Python rules changed since: today's read the same stored reply otherwise"),
             (sum(p["stored"]["block_hash"] != run["block_hash"] for p in postings if p["stored"]),
              "stored with another candidate block than today's"),
             (sum(p["stored"]["prompt_hash"] != run["live_hash"] or p["stored"]["model"] != run["live_model"]
                  for p in postings if p["stored"]), "stored with another prompt or model than live's today")]
    out += [f"- Read with care: {count(k, 'posting')} {what}" for k, what in notes if k]
    if t["postings"]:
        out += ["", "## Postings"]
    for p in sorted(postings, key=lambda p: not (p.get("changes") or {}).get("verdict_changed")):
        c = p.get("changes")
        head = f"{p['posting_id']} {p['company']}, {' '.join(p['title'].split())}"
        if c and c["verdict_changed"]:
            head += f": {p['stored']['verdict']} to {p['again']['verdict']}"
            head += {"toward": ", toward his label", "away": ", away from his label",
                     "neither": ", neither agrees with his label"}.get(c["against_label"], "")
        out += ["", f"### {head}", "", *([f"  - his label: {p['label']}"] if p["label"] else [])]
        out += [_arm_line(name, p[name]) for name in ("stored", "again") if p[name]]
        out += [f"  - {prompt} failed: {e}" for prompt, e in p["errors"].items()]
        if p["again"] is None and not p["errors"]:
            out.append("  - again: not run")
        if p["stored"] is None:
            out.append("  - stored: no model triaged it")
        for key, said in (("rows_gained", "only again"), ("rows_lost", "only stored")) if c else ():
            out += [f"  - row {said}: {' '.join(text.split())}" for text in c[key]]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------- cli recheck (§2.4)

RECHECK_KEYS = {"models", "postings", "replies", "prompt_hash", "block_hash"}
DIRECTIONS = ("partial", "unsupported")              # the two rulings that lower a met part (§2.4)


def recheck_case(row: dict) -> dict | None:
    """A posting the evidence check has ruled, as cli recheck saves it (§2.4):
    its title, location and JD, the stored triage reply and the fact texts and
    projects triage_scoring kept, so the check is asked what it was asked, its
    stored verdict, and the stored check's model, prompt hash, block hash and
    rulings. None for a posting whose reply lists no requirement row."""
    fields = row["triage_fields"] or {}
    if not fields.get("requirements"):
        return None
    return {"posting_id": row["id"], "company": row["company"] or "", "title": row["title"] or "",
            "location": row["location"] or "", "jd": row["jd_text"] or "", "triage_verdict": row["triage_verdict"],
            "fields": fields, "facts": triage.kept_facts(row["triage_scoring"]),
            "projects": triage.kept_projects(row["triage_scoring"]),
            "stored": {"model": row["evidence_model"], "prompt_hash": row["evidence_prompt_hash"],
                       "block_hash": (row["evidence_scoring"] or {}).get("block_hash"), "at": row["evidence_at"],
                       "rulings": (row["evidence_fields"] or {}).get("rulings", [])}}


def _scored(case: dict, rulings: list[dict] | None) -> dict:
    return triage.judged(case["fields"], triage.scoring(case["fields"], title=case["title"], jd=case["jd"],
                                                        facts=case["facts"], rulings=rulings, projects=case["projects"]))


def recheck_first(case: dict) -> dict:
    """The case's first reading, before any ruling: what the check is asked on (§2.4)."""
    return triage.scoring(case["fields"], title=case["title"], jd=case["jd"], facts=case["facts"],
                          projects=case["projects"])


def checked_verdict(case: dict, rulings: list[dict]) -> str:
    """The verdict a set of rulings gives, as check_evidence computes it: the
    lower of the first reading's and the one with the rulings (§2.4)."""
    return triage.lowest(_scored(case, None)["verdict"]["verdict"], _scored(case, rulings)["verdict"]["verdict"])


def ruled_parts(case: dict, rulings: list[dict]) -> dict[tuple[int, int], str | None]:
    """Each asked part's (n, part) with the ruling that lowered it, partial or
    unsupported, or None when it kept its credit; and "unruled" for an asked
    part given no ruling, which keeps its first reading (§2.4)."""
    out = {}
    for r in _scored(case, rulings)["rows"]:
        for x in r["parts"]:
            if x.get("asked"):
                lowered = x["ruling"] is not None and triage.WEIGHTS["check"][x["ruling"]] < x["first_credit"]
                out[(r["n"], x["p"])] = x["ruling"] if lowered else "unruled" if x["unruled"] else None
    return out


def recheck_estimate(inputs: list[int], models: list[str], pol: dict, history: list[int]) -> dict:
    """What a recheck run would send and cost, before it sends anything (§2.4):
    one evidence_check call per posting and model, input each filled prompt at
    CHARS_PER_TOKEN, output expected at the mean of the source's own latest
    check calls capped at max_tokens, or a quarter of max_tokens with none, and
    at most max_tokens; priced at policy.prices with no cache counted."""
    ceiling = llm.knob(pol, "max_tokens", "evidence_check")
    expected = min(sum(history) / len(history), ceiling) if history else ceiling / 4
    out = {"calls": len(inputs) * len(models), "input": len(models) * sum(inputs),
           "expected_output": len(inputs) * len(models) * expected, "worst_output": len(inputs) * len(models) * ceiling,
           "expected": 0.0, "worst": 0.0}
    for model in models:
        prices = llm.price(pol, model)
        out["expected"] += (sum(inputs) * prices["input"] + len(inputs) * expected * prices["output"]) / 1_000_000
        out["worst"] += (sum(inputs) * prices["input"] + len(inputs) * ceiling * prices["output"]) / 1_000_000
    return out


def load_recheck(path: str | Path) -> dict:
    """A recheck file as cli recheck wrote it (§2.4)."""
    run = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(run, dict) or not RECHECK_KEYS <= set(run):
        raise ValueError(f"{path}: not a recheck file (no models, postings, replies, prompt_hash and block_hash)")
    return run


def _short(h: str | None) -> str:
    return h[:12] if h else "none"


def _directions(counts: list[str]) -> str:
    return ", ".join(f"{d} {counts.count(d)}" for d in DIRECTIONS)


def recheck_report(run: dict) -> str:
    """cli recheck's report (§2.4): the stored check's models and prompt
    hashes, the postings checked with another prompt or candidate block than
    the run's, then per model against the stored rulings: each asked part
    agreed (neither lowered it), lowered by both (and how many to one
    ruling), lowered only by the stored check or only by the model, each by
    direction, and those the model left unruled;
    the verdicts each set of rulings gives, as check_evidence computes them,
    and every posting whose verdict differs; and the calls, tokens and
    dollars."""
    cases = {c["posting_id"]: c for c in run["postings"]}
    asked = [c for c in run["postings"] if not c.get("nothing_to_ask")]
    stored = {}
    for c in run["postings"]:
        key = (c["stored"]["model"], c["stored"]["prompt_hash"])
        stored[key] = stored.get(key, 0) + 1
    lines = [f"recheck: {len(run['postings'])} checked postings, {len(run['postings']) - len(asked)} with no part"
             f" to ask today; evidence_check prompt {_short(run['prompt_hash'])}, block {_short(run['block_hash'])}"]
    lines += [f"  stored check: {model} (prompt {_short(h)}) on {n}" for (model, h), n in sorted(stored.items(), key=str)]
    if run.get("policy_lines"):                      # the run's own policy lines, --policy (§7)
        lines.append(f"  this run's policy lines: {llm.lines_text(run['policy_lines'])}")
    prompt = sum(c["stored"]["prompt_hash"] != run["prompt_hash"] for c in run["postings"])
    block = sum(c["stored"]["block_hash"] != run["block_hash"] for c in run["postings"])
    if prompt or block:
        lines.append(f"  changed since checked: the prompt on {prompt}, the candidate block on {block}")
    alike = sum(checked_verdict(c, c["stored"]["rulings"]) == c["triage_verdict"] for c in asked)
    lines.append(f"  the stored rulings give the stored verdict on {alike} of {len(asked)}")
    if run.get("stopped"):
        lines.append(f"  stopped at the cap, ${run['cap']:.2f}: the postings after it were not sent")
    for model in run["models"]:
        replies = run["replies"].get(model, [])
        got = [x for x in replies if x["fields"] is not None]
        tally = {"agreed": 0, "both": [], "both_alike": 0, "stored": [], "new": [], "unruled": 0, "asked": 0}
        differ = []
        for x in got:
            case = cases[x["posting_id"]]
            old, new = ruled_parts(case, case["stored"]["rulings"]), ruled_parts(case, x["fields"]["rulings"])
            for key in old:
                s, m = (None if v == "unruled" else v for v in (old[key], new.get(key)))
                tally["asked"] += 1
                tally["unruled"] += new.get(key) == "unruled"
                if s and m:
                    tally["both"].append(m)
                    tally["both_alike"] += s == m
                elif s:
                    tally["stored"].append(s)
                elif m:
                    tally["new"].append(m)
                else:
                    tally["agreed"] += 1
            before, after = checked_verdict(case, case["stored"]["rulings"]), checked_verdict(case, x["fields"]["rulings"])
            if before != after:
                differ.append(f"    {case['posting_id']} {' '.join(case['title'].split())}: stored {before}, {model} {after}")
        errors = sum(x["error"] is not None for x in replies)
        calls = [x["call"] for x in replies if x["call"] is not None]
        lines += [f"{model} (prompt {_short(run['prompt_hash'])}): {len(got)} postings rechecked, {errors} errors,"
                  f" {len(asked) - len(replies)} not sent",
                  f"  rows: {tally['asked']} asked; agreed {tally['agreed']}; lowered by both {len(tally['both'])}"
                  f" ({tally['both_alike']} to one ruling; {model}: {_directions(tally['both'])});"
                  f" only by the stored check {len(tally['stored'])} ({_directions(tally['stored'])});"
                  f" only by {model} {len(tally['new'])} ({_directions(tally['new'])});"
                  f" {tally['unruled']} left unruled by {model}",
                  f"  verdicts: {len(differ)} of {len(got)} differ from the stored check's"]
        lines += differ
        lines += [f"  {len(calls)} calls", _cost_line("tokens", _tokens(calls))]
    return "\n".join(lines)


# ------------------------------------------------------------- the replay by name (§2.4, issue 1701)

REPLAY_RULES = ("short_term", "off_target", "not_engineering", "off_field")   # gate 1's title rules, Python's
REPLAY_LISTS = {"would-come-back": "Python's title rules skipped it, and the new read does not",
                "newly-skipped": "Python passed it and triage read it, and the new read would skip it",
                "wrong-skips": "the new read would skip it, and triage judged it apply or consider, you tailored or "
                               "applied to it, or it is one of your must-hold rows",
                "both-skip": "Python skipped it, and the new read would too"}


def replay_postings(conn: sqlite3.Connection, days: int) -> list[dict]:
    """The postings a replay asks about (§2.4, The replay by name), newest first, no copy among them: each one a Python
    title rule skipped in the last `days` days, and each one Python passed that triage then read in the same days, by
    triage_at. Each with its facts as they stand now: {id, company, title, location, url, date, own (added or brought back
    by the user), described, open, verdict, tailored, sent, then: {skipped, group, leaving, words}}, `leaving` when a family of
    triage.JEV_FAMILIES skipped it, whose list Python stops reading under policy.title_read `decide`. A skip of Jev's or of
    another rule is in neither set."""
    families = {spec["label"]: f for f, spec in triage.OFF_FIELD.items()}
    out = []
    for r in conn.execute(
            f"""SELECT p.id, p.title, p.location, p.url, p.first_seen, p.source, p.kept_at, p.open_result, p.open_checked_at,
                       p.closed_at, p.triage_verdict, p.triage_model, p.triage_rationale, ({db.fit_sql('p')}) AS fit,
                       TRIM(IFNULL(p.jd_text, '')) != '' AS described, json_type(p.triage_fields, '$.jev') AS jev,
                       c.name AS company, IFNULL(a.tailored, 0) AS tailored, IFNULL(a.sent, 0) AS sent
                FROM posting p LEFT JOIN company c ON c.id = p.company_id
                LEFT JOIN (SELECT posting_id, MAX(resume_path IS NOT NULL) AS tailored, MAX(submitted_at IS NOT NULL) AS sent
                           FROM application GROUP BY posting_id) a ON a.posting_id = p.id
                WHERE p.triage_verdict IS NOT NULL AND {db.LEAD} AND julianday(p.triage_at) >= julianday('now', ?)
                ORDER BY p.first_seen DESC, p.id DESC""", (f"-{days} days",)):
        words = gate.clean(r["triage_rationale"])
        if r["triage_model"] is not None:
            fit = "no fit" if r["fit"] is None else f"fit {r['fit']}"
            then = {"skipped": False, "group": "triage", "leaving": False,
                    "words": f"triage: {r['triage_verdict']}, {fit}" + (", tailored" if r["tailored"] else "")
                             + (", applied" if r["sent"] else "")}
        else:
            rule = next((k for k in REPLAY_RULES if words.startswith(db.GATE_1_RATIONALES[k].strip())), None)
            if rule is None or r["triage_verdict"] != "skip" or r["jev"] is not None:
                continue
            group = db.GATE_1_SKIP_LABELS[rule]
            if rule == "off_field":
                group = words[len(db.GATE_1_RATIONALES[rule]):].split(": ", 1)[0]
            then = {"skipped": True, "group": group, "leaving": families.get(group) in triage.JEV_FAMILIES, "words": words}
        checked = f" at the check of {r['open_checked_at'][:10]}" if r["open_checked_at"] else ""
        out.append({"id": r["id"], **{k: gate.clean(r[k]) for k in ("company", "title", "location")}, "url": r["url"],
                    "date": r["first_seen"][:10], "own": r["source"] == "manual" or r["kept_at"] is not None,
                    "described": bool(r["described"]),
                    "open": (f"closed {r['closed_at'][:10]}" if r["closed_at"] else
                             f"{r['open_result']}{checked}" if r["open_result"] else "open or not: never checked"),
                    "verdict": r["triage_verdict"] if r["triage_model"] is not None else None,
                    "tailored": bool(r["tailored"]), "sent": bool(r["sent"]), "then": then})
    return out


def replay_now(p: dict, answers: dict, blocks: list[dict], *, jev: dict | None = None, haiku: dict | None = None) -> dict:
    """What the new read makes of one of replay_postings', from recorded answers (§2.4, The replay by name): `answers` the
    first Jev call's, `jev` the description call's where the years run asked it, `haiku` one kept reply of the
    description read (its `broken`, `skip` and `figure`). {skip, group (the block's label), words, unsure (its block, or
    None), asks (the parts of the description read it would be asked for), would}. While both arms of the years are
    measured, either one's skip is a skip and the words give both. The user's own posting is skipped only by a block that skips
    the user's in the triage job (gate.read's `own`: the location's), and `would` says that another read would have (issue 2224)."""
    state = gate.state(p, p["company"])
    his = gate.read(answers, state, blocks=blocks, own=True) if p["own"] else None   # what skips the user's own too
    found = his or gate.read(answers, state, blocks=blocks)
    if found is not None:
        group, words, unsure, asks = found["label"], gate.reason(found, state), None, []
    else:
        lean, reading = gate.lean(answers, state, blocks), gate.reads(answers, state, blocks)
        unsure, asks, group = lean and lean["id"], posting_read.asked(answers, lean, reading=reading), None
        said = ["the title read passes it" + (f", unsure: {lean['meta']['label']} (Jev {answers[unsure]:.2f})" if lean else "")]
        if jev is not None:
            second = {b["id"]: gate.FLOOR for b in blocks if gate.field(b) == gate.DESCRIPTION}   # measured, on report or not
            arm = gate.read({**answers, **jev}, {**state, gate.DESCRIPTION: "read"}, blocks=blocks, added=second)
            group = arm and arm["label"]
            said.append(gate.reason(arm, state) if arm else
                        "Jev's description call skips nothing (" + ", ".join(f"{k} {v:.2f}" for k, v in jev.items()) + ")")
        if haiku is not None and (skip := haiku.get("skip")):
            group = group or skip["label"]
            said.append(db.GATE_1_RATIONALES[skip["rule"]] + posting_read.said(skip))
        elif haiku is not None:
            years = f" ({haiku['figure']} years required)" if haiku.get("figure") is not None else ""
            said.append("Haiku's reply was broken, which skips nothing" if haiku["broken"] else f"Haiku's read skips nothing{years}")
        elif asks:
            said.append("description not read: " + ("Haiku would read it" if p["described"] else "none is stored"))
        words = "; ".join(said[1:] if group else said)
    skip = group is not None
    if skip and p["own"] and his is None:
        return {"skip": False, "group": group, "words": f"his own, which this read never skips; for another's: {words}",
                "unsure": unsure, "asks": asks, "would": True}
    return {"skip": skip, "group": group, "words": words, "unsure": unsure, "asks": asks, "would": False}


def must_hold(titles: list[dict]) -> set[tuple[str, str]]:
    """(company, title) of the user's rows that must pass (gate_regression.yaml's `titles`), as `holds` compares them; the
    company empty where the row names none."""
    return {(gate.clean(r["company"]).casefold(), gate.clean(r["title"]).casefold()) for r in titles
            if r.get("must_hold") and r["expected"] == "pass"}


def holds(p: dict, must: set[tuple[str, str]]) -> bool:
    """Is the posting one of the user's must-hold rows: the row's title, at its company where the row names one."""
    title = p["title"].casefold()
    return (p["company"].casefold(), title) in must or ("", title) in must


def replay_lists(rows: list[dict]) -> dict:
    """The lists the user reads by name before `decide` (§2.4, The replay by name): {list: {group:
    [rows]}} for each of REPLAY_LISTS, the largest group first, its rows newest first. Each row is replay_postings' with
    `now`, replay_now's, and `must_hold`. A posting that both let through is on none. What Python skipped is grouped by
    Python's rule or family, and what only the new read skips by its block. A wrong skip stays on its own list too."""
    out: dict[str, dict[str, list]] = {name: {} for name in REPLAY_LISTS}
    for r in sorted(rows, key=lambda r: (r["date"], r["id"]), reverse=True):
        then, now = r["then"], r["now"]
        if then["skipped"]:
            out["both-skip" if now["skip"] else "would-come-back"].setdefault(then["group"], []).append(r)
        elif now["skip"]:
            out["newly-skipped"].setdefault(now["group"], []).append(r)
        if now["skip"] and (r["verdict"] in ("apply", "consider") or r["tailored"] or r["sent"] or r["must_hold"]):
            out["wrong-skips"].setdefault(now["group"], []).append(r)
    return {name: dict(sorted(groups.items(), key=lambda kv: -len(kv[1]))) for name, groups in out.items()}


def replay_line(r: dict) -> str:
    """One posting of a list on one line: its id, company, title, date and link, what decided it then, whether it is
    still open, and what would decide it now."""
    return " | ".join((f"- {r['id']}", r["company"] or "no company", r["title"], r["date"], r["url"], r["open"],
                       f"then: {r['then']['words']}", f"now: {r['now']['words']}") + (("a must-hold row",) if r["must_hold"] else ()))
