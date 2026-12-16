"""
Requirement extraction's eval: extracted lists against the answer key. Implements docs/architecture.md §2.6
("Requirement extraction", build 7.5, The eval).

Pure functions over stored runs and the key (config/review-labels/requirements-gold.json, and the reworded set's keys):
nothing here calls a model or reads the database.

  match          an extracted list against a key: items matched by their exact text (and lead-in), spacing and case aside
  posting_score  one posting's recall, precision, section accuracy and completeness
  group_score    a group's postings together, with both bars
  groups         which group each posting falls in: its key's headings found word for word in the prompts' examples, or not;
                 the reworded set apart
  reworded_key   a reworded posting's key: its original's, only the heading text changed, the text checked line for line
  core_agreement core's run-to-run agreement over the items every run extracted
  report_md      what Robin reads
"""

import json
import statistics
from pathlib import Path

from jobagent import sections
from jobagent.agents.extract import TYPES
from jobagent.verify import review_score

# The two bars (Robin, Nov 7): postings complete, recall, precision, section accuracy.
BARS = {"standard": {"complete": 0.95, "recall": 0.98, "precision": 0.95, "section": 0.97},
        "stricter": {"complete": 0.97, "recall": 0.99, "precision": 0.97, "section": 0.98}}
CORE_AGREEMENT = 0.90                                # under it, the report recommends three core votes
TYPE_AGREEMENT = 0.90                                # the type gate: holdout agreement by scoring group (Robin, Nov 8)
# The typed review's scoring groups (§2.6, The review, typed): which check a type gets. Agreement by scoring group gates
# the typed engine (Robin, Nov 8); agreement by type is reported for information only.
SCORING_GROUPS = {"technical": "bullet check", "domain": "bullet check", "scale": "bullet check", "track_record": "bullet check",
                  "soft": "light read", "mixed": "light read", "years": "years", "education": "education",
                  "logistics": "not scored", "mission": "not scored"}
GROUPS = ("in_examples", "other", "reworded")
ERROR_TYPES = ("missed_list_line", "missed_outside_lists", "logistics_line", "section_label", "extra", "alternatives", "merge", "split")


def key_of(item: dict) -> tuple:
    return (review_score.strict(item.get("text") or ""), review_score.strict(item.get("lead_in") or ""))


def alternatives_of(item: dict) -> list[str]:
    return [review_score.strict(a) for a in item.get("alternatives") or []]


def words_of(text: str) -> set:
    return set(review_score.words(text or ""))


RELAXED_OVERLAP = 0.8                                # word overlap (Jaccard) at which two items match, relaxed


def contains(longer: str, shorter: str) -> bool:
    """Does `longer` hold `shorter` with word boundaries: the shorter text's normalized words a contiguous run of the
    longer's (review_score.words)? "Python" is in "Experience with Python and Go"; "Go" is not in "good judgment", "C"
    not in "React", "SQL" not in "NoSQL" (build 7.5 re-check). Relaxed pairing, merges and splits all use this one rule."""
    big, small = review_score.words(longer or ""), review_score.words(shorter or "")
    return bool(small) and any(big[i:i + len(small)] == small for i in range(len(big) - len(small) + 1))


def related(a: str, b: str) -> bool:
    """Relaxed: one text contains the other, word for word with word boundaries (contains), or their words overlap by
    RELAXED_OVERLAP or more."""
    if contains(a, b) or contains(b, a):
        return True
    wa, wb = words_of(a), words_of(b)
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= RELAXED_OVERLAP


def item_full(item: dict) -> str:
    return review_score.item_text(item)


def match(items: list[dict], key: list[dict]) -> dict:
    """Extracted `items` against `key` (§2.6, build 7.5). Strict: each matched once by exact text and lead-in, spacing and case
    aside, a one-of item only when its alternatives match too (else an `alternatives` error). Then, among what strict left:
    `merges`, one extracted item holding two or more key items; `splits`, one key item holding two or more extracted ones;
    and `relaxed`, the rest paired one to one by containment or high word overlap. Returns {matched, alternatives, merges,
    splits, relaxed, extra, missed}, extra and missed being what strict left that none of these took."""
    pool: dict = {}
    for k in key:
        pool.setdefault(key_of(k), []).append(k)
    matched, alternatives, extra = [], [], []
    for it in items:
        bucket = pool.get(key_of(it))
        if not bucket:
            extra.append(it)
            continue
        k = bucket.pop(0)
        if alternatives_of(it) != alternatives_of(k):
            alternatives.append((it, k))
        else:
            matched.append((it, k))
    missed = [k for bucket in pool.values() for k in bucket]
    merges, splits, relaxed = [], [], []
    for it in list(extra):                           # one extracted item covering two or more key items
        held = [k for k in missed if contains(item_full(it), item_full(k))]
        if len(held) >= 2:
            merges.append((it, held))
            extra.remove(it)
            missed = [k for k in missed if all(k is not h for h in held)]
    for k in list(missed):                           # one key item split into two or more extracted ones
        parts = [it for it in extra if contains(item_full(k), item_full(it))]
        if len(parts) >= 2:
            splits.append((k, parts))
            missed.remove(k)
            extra = [it for it in extra if all(it is not x for x in parts)]
    for it in list(extra):
        k = next((k for k in missed if related(item_full(it), item_full(k))), None)
        if k is not None:
            relaxed.append((it, k))
            extra.remove(it)
            missed = [m for m in missed if m is not k]
    return {"matched": matched, "alternatives": alternatives, "merges": merges, "splits": splits, "relaxed": relaxed,
            "extra": extra, "missed": missed}


def posting_score(items: list[dict], key: list[dict]) -> dict:
    """One posting: strict recall, precision and completeness; relaxed recall and precision (strict matches, relaxed pairs
    and an alternatives error's pair, merges and splits counted for the key items they cover); section accuracy over the
    strict matches; and each error type: a missed list line, a missed line outside the lists, a logistics line (an extra
    the extractor typed logistics), a section label, an extra, an alternatives error, a merge, a split."""
    m = match(items, key)
    n = len(m["matched"])
    same = sum(it.get("section") == k.get("section") for it, k in m["matched"])
    covered = n + len(m["relaxed"]) + len(m["alternatives"]) + sum(len(h) for _, h in m["merges"]) + len(m["splits"])
    found = n + len(m["relaxed"]) + len(m["alternatives"]) + len(m["merges"]) + sum(len(p) for _, p in m["splits"])
    extras = [it for it in m["extra"] if it.get("type") != "logistics"]
    errors = {"missed_list_line": [k["text"] for k in m["missed"] if k.get("heading")],
              "missed_outside_lists": [k["text"] for k in m["missed"] if not k.get("heading")],
              "logistics_line": [it["text"] for it in m["extra"] if it.get("type") == "logistics"],
              "section_label": [it["text"] for it, k in m["matched"] if it.get("section") != k.get("section")],
              "extra": [it["text"] for it in extras],
              "alternatives": [k["text"] for _, k in m["alternatives"]],
              "merge": [it["text"] for it, _ in m["merges"]], "split": [k["text"] for k, _ in m["splits"]]}
    return {"key": len(key), "items": len(items), "matched": n, "recall": n / len(key) if key else 1.0,
            "precision": n / len(items) if items else 1.0, "section": same / n if n else 1.0, "section_right": same,
            "complete": n == len(key), "relaxed_covered": covered, "relaxed_found": found,
            "relaxed_recall": covered / len(key) if key else 1.0, "relaxed_precision": found / len(items) if items else 1.0,
            "errors": errors, "missed": [k["text"] for k in m["missed"]] + errors["alternatives"],
            "extra": [it["text"] for it in m["extra"]], "wrong_section": errors["section_label"],
            "types": [[it["type"], k["type"]] for it, k in m["matched"] if k.get("type") and it.get("type")]}   # both typed


def kappa(pairs: list) -> float | None:
    """Cohen's kappa over (extracted type, key type) pairs: agreement beyond what each side's own type shares give by
    chance; None with no pair, 1.0 when both sides use one type throughout and agree."""
    if not pairs:
        return None
    n = len(pairs)
    seen = sum(a == b for a, b in pairs) / n
    labels = {x for pair in pairs for x in pair}
    chance = sum((sum(a == t for a, _ in pairs) / n) * (sum(b == t for _, b in pairs) / n) for t in labels)
    return 1.0 if chance == 1 else (seen - chance) / (1 - chance)


def agreement(pairs: list) -> dict:
    """{pairs, share, kappa} over (extracted, key) pairs; share and kappa None with no pair."""
    return {"pairs": len(pairs), "share": sum(a == b for a, b in pairs) / len(pairs) if pairs else None, "kappa": kappa(pairs)}


def failed_score(key: list[dict]) -> dict:
    """A posting whose extraction errored: a miss of every key item in that run (build 7.5)."""
    return {**posting_score([], key), "failed": True}


def group_score(scores: list[dict]) -> dict:
    """A group's postings together: the share complete; recall, precision and section accuracy pooled over items, strict
    and relaxed; each error type's count; each bar's pass or fail on the strict measures."""
    if not scores:
        return {"postings": 0}
    key = sum(s["key"] for s in scores)
    items = sum(s["items"] for s in scores)
    matched = sum(s["matched"] for s in scores)
    out = {"postings": len(scores), "complete": sum(s["complete"] for s in scores) / len(scores),
           "recall": matched / key if key else 1.0, "precision": matched / items if items else 1.0,
           "section": sum(s["section_right"] for s in scores) / matched if matched else 1.0,
           "relaxed_recall": sum(s["relaxed_covered"] for s in scores) / key if key else 1.0,
           "relaxed_precision": sum(s["relaxed_found"] for s in scores) / items if items else 1.0,
           "errors": {t: sum(len(s["errors"][t]) for s in scores) for t in scores[0]["errors"]},
           "failed": sum(bool(s.get("failed")) for s in scores)}
    pairs = [tuple(p) for s in scores for p in s.get("types") or []]
    out["types"] = agreement(pairs)
    out["type_groups"] = agreement([(SCORING_GROUPS.get(a, a), SCORING_GROUPS.get(b, b)) for a, b in pairs])
    out["bars"] = {name: all(out[k] >= v for k, v in bar.items()) for name, bar in BARS.items()}
    return out


def headings_of(key: list[dict]) -> set:
    return {k["heading"] for k in key if k.get("heading")}


def heading_norm(text: str) -> str:
    """A heading compared whole: spacing, case and typographic marks aside (review_score.strict), its closing punctuation
    and an ellipsis dropped."""
    return review_score.strict(text).rstrip(" .:…!?-").replace("...", "").strip()


def in_examples(key: list[dict], example_headings) -> bool:
    """Is every qualification heading of the posting's key one of the headings the prompts' examples use, normalized and
    whole (heading_norm), never a phrase found in their instructions (build 7.5)?"""
    examples = {heading_norm(h) for h in example_headings}
    heads = headings_of(key)
    return bool(heads) and all(heading_norm(h) in examples for h in heads)


HOLDOUT_SEED = "build 7.5 holdout"                   # fixed: the held-out third never changes, and never tunes a prompt


def holdout(posting_ids) -> set:
    """About a third of the key's postings, chosen once by a fixed seed: held out from prompt tuning, reported apart, and
    read for the final decision (build 7.5)."""
    import random
    ids = sorted(str(p) for p in posting_ids)
    picked = list(ids)
    random.Random(HOLDOUT_SEED).shuffle(picked)
    return set(picked[: round(len(ids) / 3)])


def reworded_key(original_jd: str, reworded_jd: str, headings: dict, key: list[dict]) -> list[dict]:
    """A reworded posting's key: its original's with only the heading text changed (`headings`, old line to new). ValueError
    unless the reworded text is the original with exactly those heading lines replaced, line for line."""
    old, new = original_jd.splitlines(), reworded_jd.splitlines()
    if len(old) != len(new):
        raise ValueError("a reworded posting must keep every line of its original: the line counts differ")
    for a, b in zip(old, new):
        if a == b:
            continue
        stripped = sections.MARKER.sub("", a).strip()
        if stripped not in headings or sections.MARKER.sub("", b).strip() != headings[stripped]:
            raise ValueError(f"a reworded posting changed a line that isn't a listed heading: {a!r} -> {b!r}")
    missing = [h for h in headings if not any(sections.MARKER.sub("", a).strip() == h for a in old)]
    if missing:
        raise ValueError(f"headings not in the original: {missing}")
    return [{**k, "heading": headings.get(k.get("heading"), k.get("heading"))} for k in key]


def core_agreement(runs: list[list[dict]]) -> float | None:
    """The share of items every run extracted (by exact text and lead-in) whose core every run gave alike; None with fewer
    than two runs or no such item."""
    if len(runs) < 2:
        return None
    by = [{key_of(it): it.get("core") for it in run} for run in runs]
    shared = set.intersection(*(set(b) for b in by))
    if not shared:
        return None
    return sum(len({b[k] for b in by}) == 1 for k in shared) / len(shared)


def fmt(x) -> str:
    return "n/a" if x is None else f"{x:.3f}" if isinstance(x, float) else str(x)


def report_md(report: dict) -> str:
    """report.md: per mode and group, the four measures and both bars; then escalations, core agreement, cost, and each
    posting's misses, extras and wrong sections."""
    lines = [f"# Requirement extraction eval {report['label']}", "", f"Model: {report.get('model')}; escalation "
             f"{'on' if report.get('escalation') else 'off'}; runs {report.get('runs')}; core votes {report.get('core_votes')}.", ""]
    lines += ["Groups: in_examples (every key heading is one the prompts' examples use), other, reworded; all together; and the "
              "dev and holdout splits apart. The final decision reads the holdout.", ""]
    lines += ["| Mode | Group | Postings | Failed | Complete | Recall | Precision | Section | Relaxed recall | Relaxed precision | Standard bar | Stricter bar |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for mode, groups_ in report["modes"].items():
        for group, g in groups_.items():
            if not g.get("postings"):
                continue
            bars = g["bars"]
            lines.append(f"| {mode} | {group} | {g['postings']} | {g.get('failed', 0)} | {fmt(g['complete'])} | {fmt(g['recall'])} | "
                         f"{fmt(g['precision'])} | {fmt(g['section'])} | {fmt(g['relaxed_recall'])} | {fmt(g['relaxed_precision'])} | "
                         f"{'pass' if bars['standard'] else 'fail'} | {'pass' if bars['stricter'] else 'fail'} |")
    lines += ["", "Error types (strict), all postings:", "", "| Mode | " + " | ".join(ERROR_TYPES) + " |", "|---|" + "---|" * len(ERROR_TYPES)]
    for mode, groups_ in report["modes"].items():
        errs = (groups_.get("all") or {}).get("errors") or {}
        lines.append(f"| {mode} | " + " | ".join(str(errs.get(e, 0)) for e in ERROR_TYPES) + " |")
    if report.get("two_votes"):
        tv = report["two_votes"]
        lines += ["", f"Two votes plus escalation, simulated with no call (each of the three votes dropped in turn): recall "
                      f"{fmt(tv['recall'])}, precision {fmt(tv['precision'])}, section {fmt(tv['section'])}, complete {fmt(tv['complete'])}; "
                      f"saved about ${tv['saved_per_posting']:.4f} a posting ({tv['basis']})."]
    lines += ["", "Type agreement over strict matches where both the extracted item and the key item have a type (share and "
              "Cohen's kappa), by type and by scoring group (bullet check: technical, domain, scale, track_record; light read: "
              "soft, mixed; years; education; not scored: logistics, mission). A mode whose list carries no types reads n/a.", "",
              "| Mode | Split | Pairs | By type: share | By type: kappa | By group: share | By group: kappa |",
              "|---|---|---|---|---|---|---|"]
    for mode, groups_ in report["modes"].items():
        for group in ("dev", "holdout", "all"):
            g = groups_.get(group) or {}
            if not g.get("postings"):
                continue
            t, s = g.get("types") or {}, g.get("type_groups") or {}
            lines.append(f"| {mode} | {group} | {t.get('pairs', 0)} | {fmt(t.get('share'))} | {fmt(t.get('kappa'))} | "
                         f"{fmt(s.get('share'))} | {fmt(s.get('kappa'))} |")
    for mode, groups_ in report["modes"].items():
        g = groups_.get("holdout") or {}
        if not g.get("postings"):
            continue
        gate, info = (g.get("type_groups") or {}).get("share"), (g.get("types") or {}).get("share")
        lines += ["", f"{mode}: the type gate, holdout agreement by scoring group, {fmt(gate)}" + (
            "" if gate is None else f" ({'reaches' if gate >= TYPE_AGREEMENT else 'is under'} {TYPE_AGREEMENT})")
            + f"; by type {fmt(info)}, for information only. The gate is agreement by scoring group at {TYPE_AGREEMENT} on the "
            "holdout (Robin, Nov 8); switching the live engine to typed is his deploy decision."]
    esc = report.get("escalations") or {}
    lines += ["", f"Escalations: {esc.get('count', 0)} over {esc.get('lines', 0)} lines (rate {fmt(esc.get('rate'))}); "
                  f"postings escalated whole: {esc.get('whole', 0)}; cores escalated: {esc.get('core', 0)}."]
    agreement = report.get("core_agreement")
    lines += [f"Core's run-to-run agreement: {fmt(agreement)}" + (
        f", under {CORE_AGREEMENT}: three core votes (policy.requirement_core_votes: 3) are recommended." if agreement is not None
        and agreement < CORE_AGREEMENT else ".")]
    lines += ["Cost per posting: " + "; ".join(f"{mode} ${cost:.4f}" for mode, cost in (report.get("cost_per_posting") or {}).items()) + "."]
    if report.get("escalation_list"):
        lines += ["", "## Escalations", "", "| Posting | Run | Kind | Line or item | Votes | Question | Answer | Reason |", "|---|---|---|---|---|---|---|---|"]
        cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ")[:120]
        for e in report["escalation_list"]:
            votes = "; ".join(f"{v.get('role', v.get('core'))}" for v in e.get("votes") or [])
            lines.append(f"| {e['posting']} | {e['run']} | {e['kind']}/{e['why']} | {cell(e['text'])} | {cell(votes)} | "
                         f"{cell('; '.join(e.get('questions') or []))} | {cell(e.get('answer'))} | {cell(e.get('reason'))} |")
    if report.get("failed"):
        lines += ["", "Failed extractions, each counted as missing every key item in its run: "
                  + "; ".join(f"{f['posting']} run {f['run']}: {f['error']}" for f in report["failed"]) + "."]
    lines += ["", "## Per posting (each run, after escalation)", ""]
    for p in report.get("postings", []):
        s = p["score"]
        lines.append(f"- {p['posting']} ({p['group']}, {p.get('split', 'dev')}, run {p['run']}): recall {fmt(s['recall'])}, precision {fmt(s['precision'])}, "
                     f"section {fmt(s['section'])}" + (f"; missed {s['missed']}" if s["missed"] else "")
                     + (f"; extra {s['extra']}" if s["extra"] else "") + (f"; wrong section {s['wrong_section']}" if s["wrong_section"] else ""))
    return "\n".join(lines) + "\n"


def summarize(postings: list[dict]) -> dict:
    """Per mode and group, the group scores, from each posting run's {posting, group, split, run, scores: {mode: score}}; the
    groups also together ("all"), and dev and holdout apart ("dev", "holdout")."""
    modes: dict = {}
    for p in postings:
        for mode, score in p["scores"].items():
            for group in (p["group"], "all", p.get("split") or "dev"):
                modes.setdefault(mode, {}).setdefault(group, []).append(score)
    return {mode: {g: group_score(scores) for g, scores in sorted(gs.items())} for mode, gs in modes.items()}


def mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


# ---------------------------------------------------------------- the answer key (tools/build_requirement_gold.py)


PAGE_DECISIONS = 30                                  # the most decisions on one check page: Robin's limit for any manual coding
KINDS = ("item", "each", "one")


def check_independent(independent: dict, jds: dict) -> None:
    """ValueError unless every item of the independent list has the agreed shape and its text, heading and lead-in are
    each an exact line of its posting, a leading bullet marker stripped."""
    problems = []
    for pid, items in independent.items():
        lines = {x["text"] for x in sections.lines(jds.get(pid, ""))}
        if pid not in jds:
            problems.append(f"{pid}: no posting text")
            continue
        for n, it in enumerate(items, 1):
            if set(it) - {"type"} != {"text", "section", "heading", "lead_in", "kind", "alternatives"}:
                problems.append(f"{pid} #{n}: keys {sorted(it)}")
                continue
            if "type" in it and it["type"] not in TYPES:
                problems.append(f"{pid} #{n}: type {it['type']!r}")
            if it["section"] not in ("required", "preferred") or it["kind"] not in KINDS:
                problems.append(f"{pid} #{n}: section {it['section']!r} or kind {it['kind']!r}")
            for field in ("text", "heading", "lead_in"):
                if it[field] is not None and it[field] not in lines:
                    problems.append(f"{pid} #{n}: its {field} is no line of the posting: {it[field]!r}")
            if (it["kind"] == "one") != bool(it["alternatives"]) or any(a not in lines for a in it["alternatives"]):
                problems.append(f"{pid} #{n}: alternatives belong to kind one only, each a line of the posting")
    if problems:
        raise ValueError("; ".join(problems))


def context(jd: str, text: str, around: int = 3) -> list[str]:
    """The posting's lines around the one that is `text` (or holds it), the line itself marked with "»"."""
    ls = [x["text"] for x in sections.lines(jd)]
    at = next((i for i, x in enumerate(ls) if review_score.strict(x) == review_score.strict(text)), None)
    if at is None:
        at = next((i for i, x in enumerate(ls) if review_score.strict(text) in review_score.strict(x)
                   or review_score.strict(x) in review_score.strict(text)), None)
    if at is None:
        return [f"» {text} (no single line of the posting)"]
    return [("» " if i == at else "  ") + ls[i] for i in range(max(0, at - around), min(len(ls), at + around + 1))]


def gold_decisions(independent: dict, pairs: dict, jds: dict) -> tuple[dict, list[dict]]:
    """(the items both lists agree on, by posting; the disagreements for Robin, numbered D1, D2, ...). `pairs` is each
    posting's pairs.json list ({id, text, section}). Items match by exact text; a match whose sections differ is a
    section decision; an item only one list holds is a keep-or-drop decision."""
    agreed, decisions = {}, []
    for pid in sorted(set(independent) | set(pairs), key=lambda p: int(p) if p.isdigit() else p):
        mine, theirs = list(independent.get(pid, [])), list(pairs.get(pid, []))
        left = list(theirs)
        agreed[pid] = []
        for it in mine:
            twin = next((t for t in left if review_score.strict(t["text"]) == review_score.strict(it["text"])), None)
            if twin is None:
                decisions.append({"posting": pid, "kind": "only_independent", "item": it, "options": ["keep", "drop"]})
                continue
            left.remove(twin)
            if twin["section"] == it["section"]:
                agreed[pid].append(it)
            else:
                decisions.append({"posting": pid, "kind": "section", "item": it, "pairs_section": twin["section"],
                                  "options": ["required", "preferred"]})
        for t in left:
            item = {"text": t["text"], "section": t["section"], "heading": None, "lead_in": None, "kind": "item", "alternatives": []}
            decisions.append({"posting": pid, "kind": "only_pairs", "item": item, "pairs_id": t.get("id"), "options": ["keep", "drop"]})
    for n, d in enumerate(decisions, 1):
        d["id"] = f"D{n}"
        d["context"] = context(jds.get(d["posting"], ""), d["item"]["text"])
    return agreed, decisions


def check_pages(decisions: list[dict], names: dict | None = None) -> list[str]:
    """The decisions as markdown pages of at most PAGE_DECISIONS each, grouped by posting in order, each line in its
    posting's context."""
    pages, current, count = [], [], 0
    words = {"only_independent": "only in the independent list: keep it in the key?",
             "only_pairs": "only in today's list (pairs.json): keep it in the key?",
             "section": "in both lists, with different sections: which is right?"}
    for d in decisions:
        if count == PAGE_DECISIONS:
            pages.append(current)
            current, count = [], 0
        current.append(d)
        count += 1
    if current:
        pages.append(current)
    out = []
    for n, page in enumerate(pages, 1):
        lines = [f"# Requirement key check, page {n} of {len(pages)} ({len(page)} decisions)", "",
                 "Mark each decision in marks.json as {\"D1\": \"keep\"} and so on, one of the options shown.", ""]
        posting = None
        for d in page:
            if d["posting"] != posting:
                posting = d["posting"]
                lines += [f"## Posting {posting}" + (f": {names[posting]}" if names and names.get(posting) else ""), ""]
            it = d["item"]
            extra = f" Today's list says {d['pairs_section']}; the independent list says {it['section']}." if d["kind"] == "section" else ""
            where = (f" Under heading '{it['heading']}'." if it.get("heading") else "") + (f" Lead-in '{it['lead_in']}'." if it.get("lead_in") else "")
            lines += [f"**{d['id']}** ({it['section']}, {it['kind']}) {words[d['kind']]}{extra}{where} Options: {' / '.join(d['options'])}.",
                      "", "```", *d["context"], "```", ""]
        out.append("\n".join(lines))
    return out


def merge_gold(agreed: dict, decisions: list[dict], marks: dict, jds: dict | None = None) -> dict:
    """The key: the agreed items, and each decision's item as Robin marked it (kept or dropped, or its section chosen).
    ValueError naming every decision unmarked or marked with no option it offers, and every kept item found only in
    pairs.json that is no line of its posting, nor a verbatim part of one: no extraction could ever match it (build 7.5)."""
    bad = [d["id"] for d in decisions if marks.get(d["id"]) not in d["options"]]
    if bad:
        raise ValueError(f"decisions unmarked or marked with no option they offer: {bad}")
    if jds is not None:
        unmatched = [f"{d['id']} ({d['posting']}: {d['item']['text']!r})" for d in decisions
                     if d["kind"] == "only_pairs" and marks[d["id"]] == "keep"
                     and not any(sections.verbatim(d["item"]["text"], x["text"]) for x in sections.lines(jds.get(d["posting"], "")))]
        if unmatched:
            raise ValueError(f"kept items that are no line of their posting, nor a verbatim part of one: {unmatched}")
    gold = {pid: list(items) for pid, items in agreed.items()}
    for d in decisions:
        mark = marks[d["id"]]
        if d["kind"] == "section":
            gold.setdefault(d["posting"], []).append({**d["item"], "section": mark})
        elif mark == "keep":
            gold.setdefault(d["posting"], []).append(d["item"])
    return gold


def gold_inputs(independent: Path, pairs_path: Path, jds_dir: Path) -> tuple[dict, dict, dict, dict]:
    """(the independent list, pairs.json's list per posting id, each posting's text, each posting's company)."""
    independent_ = json.loads(Path(independent).read_text(encoding="utf-8"))
    pairs = json.loads(Path(pairs_path).read_text(encoding="utf-8"))
    lists = {str(p["posting"]["id"]): p["posting"]["requirements"] for p in pairs}
    names = {str(p["posting"]["id"]): p["posting"].get("company") for p in pairs}
    jds = {pid: (Path(jds_dir) / f"{pid}.txt").read_text(encoding="utf-8") for pid in set(independent_) | set(lists)
           if (Path(jds_dir) / f"{pid}.txt").is_file()}
    return independent_, lists, jds, names


def gold_check(independent: Path, out: Path, pairs_path: Path, jds_dir: Path) -> dict:
    """The tool's check: the independent list checked against its postings, compared with pairs.json's lists, and the
    disagreements written as check pages (check-1.md and on) with decisions.json, under `out`. Returns the counts."""
    independent_, lists, jds, names = gold_inputs(independent, pairs_path, jds_dir)
    check_independent(independent_, jds)
    agreed, decisions = gold_decisions(independent_, lists, jds)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    pages = check_pages(decisions, names)
    for old in out.glob("check-*.md"):
        old.unlink()
    for n, page in enumerate(pages, 1):
        (out / f"check-{n}.md").write_text(page, encoding="utf-8")
    (out / "decisions.json").write_text(json.dumps({"agreed": agreed, "decisions": decisions}, ensure_ascii=False, indent=1) + "\n",
                                        encoding="utf-8")
    return {"agreed": sum(len(v) for v in agreed.values()), "decisions": len(decisions), "pages": len(pages)}


def gold_merge(marks: Path, out: Path, gold: Path, jds_dir: Path) -> dict:
    """The tool's merge: Robin's marks with the agreed items, written as the key at `gold`. Returns the counts."""
    saved = json.loads((Path(out) / "decisions.json").read_text(encoding="utf-8"))
    jds = {d["posting"]: (Path(jds_dir) / f"{d['posting']}.txt").read_text(encoding="utf-8") for d in saved["decisions"]
           if (Path(jds_dir) / f"{d['posting']}.txt").is_file()}
    key = merge_gold(saved["agreed"], saved["decisions"], json.loads(Path(marks).read_text(encoding="utf-8")), jds)
    Path(gold).write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"items": sum(len(v) for v in key.values()), "postings": len(key)}


def gold_promote(confirmed: Path, gold: Path, jds_dir: Path) -> dict:
    """The confirmed key (Robin checked it on the independent list's own pages, outside the check pages) written as the key
    as is, unchanged (build 7.5). Returns the counts, and each way it departs from the independent list's shape or
    lines, reported, never fixed."""
    key = json.loads(Path(confirmed).read_text(encoding="utf-8"))
    jds = {pid: (Path(jds_dir) / f"{pid}.txt").read_text(encoding="utf-8") for pid in key if (Path(jds_dir) / f"{pid}.txt").is_file()}
    try:
        check_independent(key, jds)
        problems = []
    except ValueError as e:
        problems = str(e).split("; ")
    Path(gold).write_text(Path(confirmed).read_text(encoding="utf-8"), encoding="utf-8")
    return {"items": sum(len(v) for v in key.values()), "postings": len(key), "problems": problems}
