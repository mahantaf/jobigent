"""
Calibration of the review against Robin's labels. Implements docs/architecture.md §2.6 ("Calibration of v2", build 7.4,
whose measures the typed review's reads; "The review, typed": Calibration).

Pure functions over what a calibration run stored, the answers on the 38 frozen pages, and his labels in
config/review-labels. Nothing here calls a model, reads the database or changes a knob:

  kappa, weighted_kappa, auc, best_line, bootstrap     the measures, intervals from seeded resamples
  standing                                             a kappa and its interval in a word
  check_bank_texts                                     his bank labels were made on bank.json's texts: refuse any other
  check_requirements                                   his page labels were made on each page's own list: refuse any other
  typed_build, typed_report_md                         the typed review's (build 7.6, "The review, typed": Calibration):
                                                       verdicts, asked items, the park line on the reachable score, the
                                                       send line held at 75 until 8 sends
  jev_build, jev_report_md                             the jev engine's (issue 233, Calibration: the jev engine): Jev's
                                                       coverage and agreement at each confidence threshold, the
                                                       fallback's on the same items, the cascade, and the cost
"""

import random

from jobagent.verify import review_score

SEED, RESAMPLES = 0, 2000                            # every interval: 2,000 seeded bootstrap resamples, 95% percentile
GOOD, WEAK_FLOOR, LOWER_BOUND = 0.6, 0.4, 0.4        # agrees: kappa >= 0.6 with its lower bound >= 0.4; weak: 0.4 to 0.6
STATUS_ORDER = ("missing", "named", "shown")          # his three answers, in order for the weighted kappa
VERDICTS = ("send", "revise", "park")


# ---------------------------------------------------------------- the measures


def kappa(pairs: list[tuple]) -> float | None:
    """Cohen's kappa of (answer, label) pairs; None with no pair. 1 when both always agree on one category."""
    if not pairs:
        return None
    n = len(pairs)
    cats = sorted({c for p in pairs for c in p}, key=str)
    observed = sum(a == b for a, b in pairs) / n
    expected = sum((sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in cats)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def weighted_kappa(pairs: list[tuple], order: tuple) -> float | None:
    """Linearly weighted kappa over ordered categories: a disagreement costs its distance in `order` over the widest."""
    if not pairs:
        return None
    n, k = len(pairs), len(order) - 1
    w = lambda a, b: abs(order.index(a) - order.index(b)) / k
    observed = sum(w(a, b) for a, b in pairs) / n
    pa = {c: sum(a == c for a, _ in pairs) / n for c in order}
    pb = {c: sum(b == c for _, b in pairs) / n for c in order}
    expected = sum(pa[a] * pb[b] * w(a, b) for a in order for b in order)
    return 1.0 if expected == 0 else 1 - observed / expected


def auc(positive: list[float], negative: list[float]) -> float | None:
    """The chance a positive scores above a negative, ties half (Mann-Whitney); None without both."""
    if not positive or not negative:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in positive for q in negative)
    return wins / (len(positive) * len(negative))


def best_line(scores: list[float], parked: list[bool]) -> dict | None:
    """The line under which a score parks that best matches the park labels by balanced accuracy (the mean of the share
    of parks under it and of the rest at or above it), the lowest such line on a tie; None without both kinds."""
    if not any(parked) or all(parked):
        return None
    values = sorted(set(scores))
    candidates = [values[0] - 0.05] + [(a + b) / 2 for a, b in zip(values, values[1:])] + [values[-1] + 0.05]
    best = None
    for line in candidates:
        caught = sum(s < line for s, p in zip(scores, parked) if p) / sum(parked)
        kept = sum(s >= line for s, p in zip(scores, parked) if not p) / (len(parked) - sum(parked))
        balanced = (caught + kept) / 2
        if best is None or balanced > best["balanced"]:
            best = {"line": round(line, 2), "balanced": round(balanced, 3), "parks_caught": round(caught, 3), "rest_kept": round(kept, 3)}
    return best


def bootstrap(units: list, stat, resamples: int = RESAMPLES, seed: int = SEED) -> tuple | None:
    """The 95% percentile interval of stat(sample), each sample `units` drawn with replacement: a unit is one bullet for a
    bullet question, one whole page for a page question, so a page's items move together. None when stat never has a
    value."""
    if not units:
        return None
    rng = random.Random(seed)
    values = sorted(v for v in (stat([units[rng.randrange(len(units))] for _ in units]) for _ in range(resamples)) if v is not None)
    if not values:
        return None
    pick = lambda q: values[min(len(values) - 1, max(0, int(round(q * (len(values) - 1)))))]
    return round(pick(0.025), 3), round(pick(0.975), 3)


def standing(value: float | None, interval: tuple | None) -> str:
    """agrees, weak or fails, for a kappa and its interval (§2.6, Calibration of v2)."""
    if value is None:
        return "no data"
    if value >= GOOD and interval and interval[0] >= LOWER_BOUND:
        return "agrees"
    return "weak" if value >= WEAK_FLOOR else "fails"


# ---------------------------------------------------------------- the labels and their texts


def check_bank_texts(labelled: dict, bank_json: list[dict], bank: dict) -> None:
    """ValueError unless every labelled bullet's bank.json text is the judged bank's text, strictly (review_score.strict:
    spacing and case aside, every digit and number mark kept): his labels were made on bank.json's texts, and a verdict on
    any other text is never compared with them (§2.6)."""
    texts = {b["id"]: b["text"] for b in bank_json}
    wrong = sorted(bid for bid in labelled if bid not in texts or bid not in bank
                   or review_score.strict(texts[bid]) != review_score.strict(bank[bid]))
    if wrong:
        raise ValueError(f"labelled bullets whose text isn't the judged bank's: {wrong}")


def check_requirements(pairs: list[dict], labelled_pairs: list[dict], labels: dict) -> None:
    """ValueError unless each frozen page's requirement list is, ID for ID and text for text (strictly), the list his
    labelling page showed him (pairs.json), and his labels name exactly those IDs: an R4 he labelled is never compared
    with another item's answer (§2.6, build 7.4)."""
    shown = {p["id"]: p["posting"]["requirements"] for p in labelled_pairs}
    wrong = []
    for pair in pairs:
        if pair["id"] not in labels["pairs"]:
            continue
        his = shown.get(pair["id"])
        ours = [(r["id"], review_score.strict(r["text"])) for r in pair["requirements"]]
        if his is None or ours != [(r["id"], review_score.strict(r["text"])) for r in his]:
            wrong.append(f"{pair['id']}: its requirement list isn't the one he labelled")
        elif set(labels["pairs"][pair["id"]]["requirements"]) != {r["id"] for r in pair["requirements"]}:
            wrong.append(f"{pair['id']}: his labels name {sorted(labels['pairs'][pair['id']]['requirements'])}, the page {[r['id'] for r in pair['requirements']]}")
    if wrong:
        raise ValueError("; ".join(wrong))


# ---------------------------------------------------------------- the typed review (build 7.6)


SENDS_TO_FIT = 8                                     # the send line stays 75 until his labels hold at least this many sends


def typed_build(pages: list[dict], labels: dict, verdicts: dict | None = None) -> dict:
    """The typed calibration's measures (§2.6, The review, typed: Calibration): the verdict against his, with its kappa;
    the asked items' statuses against his (shown, named, missing; linearly weighted kappa); the park line fitted on the
    reachable score by balanced accuracy, with the reachable score's AUC for his parks; and the send line, held at
    review_typed.SEND_TYPED until his labels hold SENDS_TO_FIT sends, then fitted on the plain score. `verdicts` ({pair:
    verdict}, typed-labels.json's) take the place of labels.json's when given (Robin, Nov 8)."""
    from jobagent.verify import review_typed
    his = verdicts if verdicts is not None else {pid: lab.get("verdict") for pid, lab in labels["pairs"].items()}
    scored = [p for p in pages if p.get("computed") and (p["id"] in his or p["id"] in labels["pairs"])]
    failed = [{"page": p["id"], "error": p.get("error")} for p in pages if not p.get("computed")]
    verdict = [{"unit": p["id"], "typed": p["computed"]["verdict"], "label": his.get(p["id"]),
                "score": p["computed"]["score"], "reachable": p["computed"].get("reachable") or {},
                "blocks": [b["block"] for b in p["computed"].get("blocks") or []], "must_revise": p["computed"].get("must_revise")}
               for p in scored]
    labelled = [r for r in verdict if r["label"] in VERDICTS]
    pairs = [(r["typed"], r["label"]) for r in labelled]
    reqs = []
    for p in scored:
        mine = (labels["pairs"].get(p["id"]) or {}).get("requirements") or {}
        for q in p.get("view", {}).get("requirements", []):
            if q.get("type") in review_typed.ASKED and q["id"] in mine:
                reqs.append({"unit": p["id"], "item": q["id"], "text": q["text"], "typed": q["answer"], "label": mine[q["id"]]["status"]})
    reach = [r["reachable"].get("plain", r["score"]) for r in labelled]
    parked = [r["label"] == "park" for r in labelled]
    sends = sum(r["label"] == "send" for r in labelled)
    if sends >= SENDS_TO_FIT:
        fit = best_line([r["score"] for r in labelled], [r["label"] != "send" for r in labelled])
        send = {"line": fit["line"] if fit else review_typed.SEND_TYPED, "fitted": bool(fit), "sends": sends, "fit": fit}
    else:
        send = {"line": review_typed.SEND_TYPED, "fitted": False, "sends": sends,
                "why": f"his labels hold {sends} sends, fewer than {SENDS_TO_FIT}: the send line stays {review_typed.SEND_TYPED:g}"}
    source = "labels.json" if verdicts is None else "typed-labels.json" if verdicts else "typed-labels.json, no verdicts labelled"
    return {"pages": len(scored), "failed": failed, "verdict_source": source,
            "verdict": {"n": len(pairs), "agreement": round(sum(a == b for a, b in pairs) / len(pairs), 3) if pairs else None,
                        "kappa": None if kappa(pairs) is None else round(kappa(pairs), 3), "rows": verdict,
                        "confusion": {f"{a}->{b}": sum(1 for x, y in pairs if (x, y) == (a, b)) for a in VERDICTS for b in VERDICTS}},
            "requirements": {"n": len(reqs), "agreement": round(sum(r["typed"] == r["label"] for r in reqs) / len(reqs), 3) if reqs else None,
                             "weighted_kappa": None if weighted_kappa([(r["typed"], r["label"]) for r in reqs], STATUS_ORDER) is None
                             else round(weighted_kappa([(r["typed"], r["label"]) for r in reqs], STATUS_ORDER), 3),
                             "over_credit": sum(STATUS_ORDER.index(r["typed"]) > STATUS_ORDER.index(r["label"]) for r in reqs),
                             "under_credit": sum(STATUS_ORDER.index(r["typed"]) < STATUS_ORDER.index(r["label"]) for r in reqs),
                             "rows": reqs},
            "lines": {"park": best_line(reach, parked), "park_now": review_typed.PARK_TYPED, "send": send,
                      "reachable_auc_for_parks": auc([s for s, p in zip(reach, parked) if not p], [s for s, p in zip(reach, parked) if p])}}


def typed_report_md(report: dict, label: str) -> str:
    """What Robin reads of a typed calibration run: the verdicts, the statuses, the lines; no knob is changed."""
    v, r, lines = report["verdict"], report["requirements"], report["lines"]
    park = lines["park"]
    out = [f"# Typed review calibration {label}", ""]
    if report.get("core_mode") == "off":             # Robin, Nov 9
        out += ["Core is off (review_typed.CORE_MODE): every required item counts the same, and the park decision is the "
                "score rule, so the core rule's rows read as the score rule's.", ""]
    elif report.get("core_mode") == "flag":          # Robin, Nov 9, 08:09
        out += ["Must-haves flag, never park (review_typed.CORE_MODE \"flag\"): every required item counts the same in the "
                "score; a missing must-have makes the page revise and is flagged, and the park decision is the score rule.", ""]
    if report.get("core_from"):                      # --core-from (0163)
        out += [f"Core flags from {report['core_from']}'s stored lists, matched by item ID; everything else from {label}'s pages.", ""]
    out += [f"{report['pages']} pages scored" + (f"; {len(report['failed'])} failed: "
           + "; ".join(f"{f['page']} ({f['error']})" for f in report["failed"]) if report["failed"] else "") + ".", "",
           "## Verdict", "", f"Agreement {v['agreement']} over {v['n']} labelled pages, kappa {v['kappa']}.", "",
           "| Typed -> his | " + " | ".join(VERDICTS) + " |", "|---|" + "---|" * len(VERDICTS)]
    for a in VERDICTS:
        out.append(f"| {a} | " + " | ".join(str(v["confusion"][f"{a}->{b}"]) for b in VERDICTS) + " |")
    out += ["", "## Asked items", "", f"Agreement {r['agreement']} over {r['n']} items (technical, domain, scale, track record), "
            f"weighted kappa {r['weighted_kappa']}; over-credited {r['over_credit']}, under-credited {r['under_credit']}.", "",
            "## Lines", "",
            (f"Park line fitted on the reachable score: {park['line']} (balanced accuracy {park['balanced']}, his parks caught "
             f"{park['parks_caught']}, the rest kept {park['rest_kept']}); the line in force is {lines['park_now']:g}."
             if park else f"No park line can be fitted: his labels need both parks and other verdicts; the line in force is {lines['park_now']:g}."),
            f"The reachable score's AUC for his parks: {lines['reachable_auc_for_parks']}.",
            (lines["send"]["why"] + "." if not lines["send"]["fitted"] else
             f"Send line fitted on the plain score: {lines['send']['line']} over {lines['send']['sends']} sends."),
            "", "No knob is changed: moving a line is Robin's decision."]
    out += typed_labels_md(report)
    out += park_rules_md(report)
    out += flag_counts_md(report)
    out += ["", "## Pages", "", f"His verdicts from {report.get('verdict_source', 'labels.json')}.", ""]
    for row in v["rows"]:
        out.append(f"- {row['unit']}: typed {row['typed']}, his {row['label']}; score {row['score']}, reachable "
                   f"{row['reachable'].get('plain')} (hopeful {row['reachable'].get('hopeful')})"
                   + (f"; blocks {', '.join(row['blocks'])}" if row["blocks"] else "") + ("; must revise" if row["must_revise"] else ""))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- Robin's typed labels (Nov 8: typed-labels.json)


TYPED_SECTIONS = ("items", "verdicts", "core")


def check_typed_labels(typed: dict, key: dict, pairs: set) -> dict:
    """typed-labels.json as §2.6 defines it, checked: {source, items: {pair: {"pid#n": shown|named|missing}}, verdicts: {pair:
    send|revise|park}, core: {"pid#n": bool}}, `pid#n` the n-th item (from 1) of the confirmed key's list for posting pid,
    `pair` a frozen page of pairs.json. A missing or empty section is not labelled. ValueError naming each entry held
    wrongly, never a default (rule 6)."""
    problems = []
    def item_ok(ref: str) -> bool:
        pid, _, n = ref.partition("#")
        return n.isdigit() and pid in key and 1 <= int(n) <= len(key[pid])
    for pair, items in (typed.get("items") or {}).items():
        if pair not in pairs:
            problems.append(f"items: {pair} is no frozen page")
        for ref, label in (items or {}).items():
            if not item_ok(ref) or label not in STATUS_ORDER:
                problems.append(f"items.{pair}.{ref}: {label!r}")
    for pair, verdict in (typed.get("verdicts") or {}).items():
        if pair not in pairs or verdict not in VERDICTS:
            problems.append(f"verdicts.{pair}: {verdict!r}")
    for ref, value in (typed.get("core") or {}).items():
        if not item_ok(ref) or not isinstance(value, bool):
            problems.append(f"core.{ref}: {value!r}")
    if problems:
        raise ValueError("typed-labels.json: " + "; ".join(problems))
    return typed


def key_matches(items: list[dict], key_items: list[dict], pid: str) -> dict:
    """{"pid#n": the reviewed item it matches}: requirement_eval.match, strict (a one-of item's differing alternatives
    included), then relaxed; the merges and splits left out: an item standing for two never carries one label."""
    from jobagent.verify import requirement_eval
    found = requirement_eval.match(items, key_items)
    index = {id(k): n for n, k in enumerate(key_items, 1)}
    return {f"{pid}#{index[id(k)]}": it for it, k in found["matched"] + found["alternatives"] + found["relaxed"]}


def typed_label_items(entries: list[dict], typed: dict, key: dict, posting_of: dict, old: dict | None = None) -> dict:
    """The review's plain answer on each item Robin labelled against his label: share and kappa overall, by scoring group
    and by his old label's class (`old`: {"pid#n": status} from labels.json through the pair's R list, where it can be
    told), the confusion table, the 10 worst disagreements with their quotes, and the labelled items no reviewed item
    matches. No call."""
    from jobagent.verify import requirement_eval
    rows, unmatched = [], []
    by_entry = {e["id"]: e for e in entries if e.get("computed")}
    for pair, labels in (typed.get("items") or {}).items():
        entry = by_entry.get(pair)
        pid = str(posting_of.get(pair, ""))
        if entry is None:
            unmatched += [{"page": pair, "item": ref, "why": "the page has no stored review"} for ref in labels]
            continue
        matched = key_matches(entry["items"], key.get(pid, []), pid)
        asked = {q["id"]: q for q in (entry.get("view") or {}).get("requirements") or []}
        for ref, label in labels.items():
            it = matched.get(ref)
            n = int(ref.split("#")[1])
            text = key[pid][n - 1]["text"] if pid in key and n <= len(key[pid]) else ""
            if it is None:
                unmatched.append({"page": pair, "item": ref, "text": text, "why": "no reviewed item matches it"})
                continue
            q = asked.get(it.get("id"))
            if q is None:
                unmatched.append({"page": pair, "item": ref, "text": text, "why": f"its reviewed item {it.get('id')} isn't scored"})
                continue
            quote = next((v.get("quote") for v in q.get("vote_list") or [] if v.get("quote")), "") or ((q.get("vote") or {}).get("quote") or "")
            rows.append({"page": pair, "item": ref, "reviewed": it.get("id"), "text": text, "typed": q["answer"], "label": label,
                         "group": requirement_eval.SCORING_GROUPS.get(key[pid][n - 1].get("type") or q.get("type"), "unknown"),
                         "old": (old or {}).get(ref), "quote": quote})
    pairs_ = [(r["typed"], r["label"]) for r in rows]
    share = lambda ps: round(sum(a == b for a, b in ps) / len(ps), 3) if ps else None
    split = lambda field: {g: {"n": len(ps), "share": share(ps), "kappa": None if kappa(ps) is None else round(kappa(ps), 3)}
                           for g in sorted({r[field] for r in rows if r[field]}) for ps in [[(r["typed"], r["label"]) for r in rows if r[field] == g]]}
    worst = sorted([r for r in rows if r["typed"] != r["label"]],
                   key=lambda r: (-abs(STATUS_ORDER.index(r["typed"]) - STATUS_ORDER.index(r["label"])), r["page"], r["item"]))[:10]
    return {"n": len(rows), "share": share(pairs_), "kappa": None if kappa(pairs_) is None else round(kappa(pairs_), 3),
            "by_group": split("group"), "by_old_label": split("old"),
            "confusion": {f"{a}->{b}": sum(1 for x, y in pairs_ if (x, y) == (a, b)) for a in STATUS_ORDER for b in STATUS_ORDER},
            "worst": worst, "unmatched": unmatched, "rows": rows}


def typed_label_core(entries: list[dict], typed: dict, key: dict, posting_of: dict, rescore, verdicts: dict) -> dict:
    """His core answers: how many core picks he rejected, and each page's score and verdict again with his answers in place
    of the model's (`rescore(entry, {item id: bool})`, no call), with how many verdicts change."""
    core = typed.get("core") or {}
    rows = []
    for entry in [e for e in entries if e.get("computed")]:
        pid = str(posting_of.get(entry["id"], ""))
        matched = key_matches(entry["items"], key.get(pid, []), pid)
        mine = {matched[ref]["id"]: value for ref, value in core.items() if ref in matched and matched[ref].get("id")}
        if not mine:
            continue
        again = rescore(entry, mine)
        rows.append({"page": entry["id"], "his_core": mine, "score": entry["computed"]["score"], "rescored": again["score"],
                     "verdict": entry["computed"]["verdict"], "verdict_after": again["verdict"], "his_verdict": verdicts.get(entry["id"])})
    return {"labelled": len(core), "rejected": sum(1 for v in core.values() if v is False),
            "changed": sum(r["verdict"] != r["verdict_after"] for r in rows), "rows": rows}


def typed_labels_md(report: dict) -> list[str]:
    """The typed-labels sections of the report: items, core, each only when labelled."""
    out = []
    items = report.get("typed_items")
    if items:
        out += ["", "## Items against his typed labels", "",
                f"Agreement {items['share']} over {items['n']} labelled items, kappa {items['kappa']}; "
                f"{len(items['unmatched'])} labelled items couldn't be matched or weren't scored.", "",
                "| Scoring group | n | share | kappa |", "|---|---|---|---|"]
        out += [f"| {g} | {v['n']} | {v['share']} | {v['kappa']} |" for g, v in items["by_group"].items()]
        if items["by_old_label"]:
            out += ["", "| His old label | n | share | kappa |", "|---|---|---|---|"]
            out += [f"| {g} | {v['n']} | {v['share']} | {v['kappa']} |" for g, v in items["by_old_label"].items()]
        out += ["", "| Review -> his | " + " | ".join(STATUS_ORDER) + " |", "|---|" + "---|" * len(STATUS_ORDER)]
        out += [f"| {a} | " + " | ".join(str(items["confusion"][f"{a}->{b}"]) for b in STATUS_ORDER) + " |" for a in STATUS_ORDER]
        out += ["", "The 10 worst disagreements:", ""]
        out += [f"- {r['page']} {r['item']}: review {r['typed']}, his {r['label']}: '{r['text']}'" + (f"; quoted '{r['quote']}'" if r["quote"] else "")
                for r in items["worst"]] or ["- none"]
        if items["unmatched"]:
            out += ["", "Labelled items not compared:", ""]
            out += [f"- {u['page']} {u['item']}: {u['why']}" + (f" ('{u['text']}')" if u.get("text") else "") for u in items["unmatched"]]
    core = report.get("typed_core")
    if core:
        out += ["", "## Core, his answers", "", f"He answered core on {core['labelled']} items and rejected {core['rejected']} of the "
                f"review's core picks. With his answers in place of the model's, {core['changed']} of {len(core['rows'])} pages' "
                "verdicts change (no call).", ""]
        out += [f"- {r['page']}: score {r['score']} -> {r['rescored']}, verdict {r['verdict']} -> {r['verdict_after']} (his {r['his_verdict']})"
                for r in core["rows"]]
    return out


# ---------------------------------------------------------------- the park rules, measured (Robin, Nov 8)


def core_overrides(entry: dict, typed: dict, key: dict, posting_of: dict) -> dict:
    """{reviewed item id: his core answer} for one stored page, his `pid#n` core labels matched to its items."""
    pid = str(posting_of.get(entry["id"], ""))
    matched = key_matches(entry["items"], key.get(pid, []), pid)
    return {matched[ref]["id"]: value for ref, value in (typed.get("core") or {}).items() if ref in matched and matched[ref].get("id")}


def park_rules(entries: list[dict], his: dict, rescore, overrides: dict | None) -> dict:
    """Each park rule (review_typed.PARK_RULES) against his verdicts on the same run, with no call: parks caught (his
    parks the rule parks), others parked wrongly, and park-or-not agreement; with the run's core flags, and with his
    core labels in their place (`overrides`, {page: {item id: bool}}; None when he labelled no core).
    `rescore(entry, core, rule)` scores a stored page again."""
    from jobagent.verify import review_typed
    pages = [e for e in entries if e.get("computed") and his.get(e["id"]) in VERDICTS]
    out = {}
    for source, cores in (("run core", {}), ("his core", overrides)):
        if cores is None:
            out[source] = None
            continue
        rows = {}
        for rule in review_typed.PARK_RULES:
            parked = {e["id"]: rescore(e, cores.get(e["id"], {}), rule)["verdict"] == "park" for e in pages}
            mine = {e["id"]: his[e["id"]] == "park" for e in pages}
            rows[rule] = {"pages": len(pages), "his_parks": sum(mine.values()),
                          "parks_caught": sum(parked[p] and mine[p] for p in parked),
                          "parked_wrongly": sum(parked[p] and not mine[p] for p in parked),
                          "agreement": round(sum(parked[p] == mine[p] for p in parked) / len(parked), 3) if parked else None}
        out[source] = rows
    return out


def flag_counts(entries: list[dict], his: dict, rescore, overrides: dict | None) -> dict:
    """Must-haves flag, never park (Robin, Nov 9, 08:09), against his verdicts with no call, with the run's core flags
    and with his core labels in their place (`overrides`; None when he labelled no core): verdict agreement and kappa (a
    flagged revise counts as revise), how many of his parks carry a gap, which of his other verdicts carry one (with
    the gaps' texts), and how many of his sends come out send. `rescore(entry, core)` scores a stored page again."""
    pages = [e for e in entries if e.get("computed") and his.get(e["id"]) in VERDICTS]
    out = {}
    for source, cores in (("run core", {}), ("his core", overrides)):
        if cores is None:
            out[source] = None
            continue
        rows = []
        for e in pages:
            got = rescore(e, cores.get(e["id"], {}) if cores else {})
            text = {d.get("id"): d.get("why") for d in got["readings"]["score"]["deductions"]}
            rows.append({"page": e["id"], "his": his[e["id"]], "typed": got["verdict"],
                         "gaps": [text.get(rid) or rid for rid in got.get("uncovered_core") or []]})
        parks = [r for r in rows if r["his"] == "park"]
        others = [r for r in rows if r["his"] != "park"]
        sends = [r for r in rows if r["his"] == "send"]
        pairs = [(r["typed"], r["his"]) for r in rows]
        k = kappa(pairs)
        out[source] = {"pages": len(rows), "agreement": round(sum(a == b for a, b in pairs) / len(pairs), 3) if pairs else None,
                       "kappa": None if k is None else round(k, 3),
                       "his_parks": len(parks), "parks_flagged": sum(bool(r["gaps"]) for r in parks),
                       "others": len(others), "others_flagged": [r for r in others if r["gaps"]],
                       "his_sends": len(sends), "sends_sent": sum(r["typed"] == "send" for r in sends),
                       "typed_parks": sum(r["typed"] == "park" for r in rows)}
    return out


def flag_counts_md(report: dict) -> list[str]:
    flags = report.get("flags")
    if not flags:
        return []
    out = ["", "## Must-haves flag, never park (no call)", "",
           "A required core item missing with no counted fix proving it is a possible deal-breaker: the page is revise, "
           "never send and never parked for it; Robin makes the park call. A flagged revise counts as revise.", "",
           "| Core flags | Agreement | Kappa | His parks flagged | His other verdicts flagged | His sends sent | Typed parks |",
           "|---|---|---|---|---|---|---|"]
    for source, f in flags.items():
        if f is None:
            out.append(f"| {source} | (no core labels) | | | | | |")
            continue
        out.append(f"| {source} | {f['agreement']} | {f['kappa']} | {f['parks_flagged']} of {f['his_parks']} | "
                   f"{len(f['others_flagged'])} of {f['others']} | {f['sends_sent']} of {f['his_sends']} | {f['typed_parks']} |")
    for source, f in flags.items():
        if f and f["others_flagged"]:
            out += ["", f"His other verdicts flagged ({source}):", ""]
            out += [f"- {r['page']} (his {r['his']}): " + "; ".join(r["gaps"]) for r in f["others_flagged"]]
    return out


def park_rules_md(report: dict) -> list[str]:
    rules = report.get("park_rules")
    if not rules:
        return []
    out = ["", "## Park rules, against his verdicts (no call)", "",
           "score: today's rule. core: park when a required core item is missing and no counted fix proves it, else "
           "today's rule. The live rule is unchanged; Robin decides.", "",
           "| Core flags | Rule | Pages | His parks | Parks caught | Others parked wrongly | Park-or-not agreement |",
           "|---|---|---|---|---|---|---|"]
    for source, rows in rules.items():
        if rows is None:
            out.append(f"| {source} | (no core labels) | | | | | |")
            continue
        for rule, r in rows.items():
            out.append(f"| {source} | {rule} | {r['pages']} | {r['his_parks']} | {r['parks_caught']} | {r['parked_wrongly']} | {r['agreement']} |")
    return out


# ---------------------------------------------------------------- the jev engine (issue 233)

JEV_THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9)           # the confidence thresholds the report reads (issue 233)


def _agreement(pairs: list[tuple]) -> dict:
    """Agreement of (answer, label) pairs: `share` over the pairs with an answer, `share_all` over every pair, an answer
    None counting there as a disagreement, and the kappa over the answered pairs only."""
    answered = [(a, b) for a, b in pairs if a is not None]
    agree = sum(a == b for a, b in answered)
    k = kappa(answered)
    return {"n": len(pairs), "answered": len(answered), "agree": agree,
            "share": round(agree / len(answered), 3) if answered else None,
            "share_all": round(agree / len(pairs), 3) if pairs else None, "kappa": None if k is None else round(k, 3)}


def _confusion(pairs: list[tuple]) -> dict:
    return {f"{a}->{b}": sum(1 for x, y in pairs if (x, y) == (a, b)) for a in STATUS_ORDER for b in STATUS_ORDER}


def jev_build(items: list[dict], cost: dict, thresholds: tuple = JEV_THRESHOLDS) -> dict:
    """The jev calibration's measures (§2.6, Calibration: the jev engine). `items`, one per item Robin labelled: {page,
    item, text, label, jev: {choice, confidence} or None, fallback: shown|named|missing or None}. `cost`: {jev_dollars,
    jev_calls, fallback_dollars (the fallback run's review_requirements, from its stored calls), fallback_calls,
    fallback_pages}. At each threshold: coverage, the share of labelled items Jev answers at or above it; Jev's and
    the fallback's agreement with his labels on those items; the cascade (Jev at or above it, the fallback below it)
    against the fallback alone, over every labelled item (`share_all`, an item with no answer a disagreement) and over
    the items the fallback answered (`share`, like for like); and what the cascade would take off review_requirements,
    its dollars times the coverage. Jev on the items the fallback never answered is apart. No call."""
    n = len(items)
    jev_of = lambda r: (r["jev"] or {}).get("choice")
    conf_of = lambda r: (r["jev"] or {}).get("confidence")
    rows = []
    for t in thresholds:
        covered = [r for r in items if r["jev"] is not None and conf_of(r) >= t]
        coverage = len(covered) / n if n else 0.0
        taken = {id(r) for r in covered}
        cascade = [(jev_of(r) if id(r) in taken else r["fallback"], r["label"]) for r in items]
        theirs = [pair for pair, r in zip(cascade, items) if r["fallback"] is not None]
        rows.append({"threshold": t, "covered": len(covered), "coverage": round(coverage, 3),
                     "jev": _agreement([(jev_of(r), r["label"]) for r in covered]),
                     "fallback_same": _agreement([(r["fallback"], r["label"]) for r in covered]),
                     "cascade": _agreement(cascade), "cascade_on_fallback": _agreement(theirs),
                     "cascade_confusion": _confusion([p for p in cascade if p[0] is not None]),
                     "taken_off": round(cost.get("fallback_dollars", 0.0) * coverage, 4)})
    jev_all = [(jev_of(r), r["label"]) for r in items]
    fallback_all = [(r["fallback"], r["label"]) for r in items]
    wrong = [r for r in items if r["jev"] is not None and jev_of(r) != r["label"]]
    worst = sorted(wrong, key=lambda r: (-abs(STATUS_ORDER.index(jev_of(r)) - STATUS_ORDER.index(r["label"])), -conf_of(r),
                                         r["page"], r["item"]))[:10]
    return {"n": n, "pages": len({r["page"] for r in items}), "thresholds": rows,
            "jev_all": _agreement(jev_all), "fallback_all": _agreement(fallback_all),
            "jev_on_fallback": _agreement([(jev_of(r), r["label"]) for r in items if r["fallback"] is not None]),
            "jev_without_fallback": _agreement([(jev_of(r), r["label"]) for r in items if r["fallback"] is None]),
            "confusion": {"jev": _confusion([p for p in jev_all if p[0] is not None]),
                          "fallback": _confusion([p for p in fallback_all if p[0] is not None])},
            "worst": [{"page": r["page"], "item": r["item"], "text": r["text"], "label": r["label"], "jev": jev_of(r),
                       "confidence": conf_of(r), "fallback": r["fallback"]} for r in worst],
            "unanswered": {"jev": sum(r["jev"] is None for r in items), "fallback": sum(r["fallback"] is None for r in items)},
            "cost": cost}


def _confusion_md(table: dict, who: str) -> list[str]:
    return ([f"| {who} -> his | " + " | ".join(STATUS_ORDER) + " |", "|---|" + "---|" * len(STATUS_ORDER)]
            + [f"| {a} | " + " | ".join(str(table[f"{a}->{b}"]) for b in STATUS_ORDER) + " |" for a in STATUS_ORDER])


def jev_report_md(report: dict, label: str) -> str:
    """report.md of a jev calibration run: Jev against the fallback at each threshold, the cascade, the confusion tables,
    the 10 worst disagreements with each item's text, and the cost."""
    c, fb = report["cost"], report.get("fallback_label")
    money = lambda v: "n/a" if v is None else f"${v:.4f}"
    said = lambda a: f"{a['share']} of {a['answered']} (kappa {a['kappa']})"
    ja, fa = report["jev_all"], report["fallback_all"]
    out = [f"# calibrate-review {label}: Jev on Robin's typed labels", "",
           f"{report['n']} labelled items on {report['pages']} frozen pages; Jev {report.get('model')}, the fallback "
           f"`{fb}` (calibrate-review --engine typed) standing in for Sonnet. A share is over the items a side answered, "
           "and a kappa always is; \"every item\" counts an unanswered item as a disagreement. Jev left "
           f"{report['unanswered']['jev']} items unanswered and the fallback {report['unanswered']['fallback']}: the fallback "
           "answers only the items its review's list matched to the key, as the typed report reads them.", "",
           f"Jev agrees with him on {said(ja)}, {ja['share_all']} of every item; the fallback on {said(fa)}, {fa['share_all']} "
           f"of every item. On the items the fallback answered, Jev agrees on {said(report['jev_on_fallback'])}; on those it "
           f"never answered, on {said(report['jev_without_fallback'])}.", "",
           "## Jev against the fallback, by confidence threshold", "",
           "Coverage is the share of labelled items Jev answers at or above the threshold; both agreement columns are on "
           "those items only.", "",
           "| threshold | coverage | Jev share | Jev kappa | fallback share, same items | fallback kappa, same items | off review_requirements |",
           "|---|---|---|---|---|---|---|"]
    for r in report["thresholds"]:
        f_ = r["fallback_same"]
        out.append(f"| {r['threshold']} | {r['coverage']} ({r['covered']}) | {r['jev']['share']} | {r['jev']['kappa']} | "
                   f"{f_['share']} ({f_['answered']} answered) | {f_['kappa']} | {money(r['taken_off'])} |")
    out += ["", "## The cascade", "",
            "Jev's answer at or above the threshold and the fallback's below it, against the fallback alone: over every "
            "labelled item (share of every item, kappa over the answered), and like for like, over the items the fallback "
            "answered.", "",
            "| threshold | cascade, every item | cascade kappa | fallback alone, every item | fallback alone kappa | cascade, fallback's items | cascade kappa | fallback alone, its items | fallback alone kappa |",
            "|---|---|---|---|---|---|---|---|---|"]
    for r in report["thresholds"]:
        a, b = r["cascade"], r["cascade_on_fallback"]
        out.append(f"| {r['threshold']} | {a['share_all']} | {a['kappa']} | {fa['share_all']} | {fa['kappa']} | "
                   f"{b['share']} ({b['answered']}) | {b['kappa']} | {fa['share']} ({fa['answered']}) | {fa['kappa']} |")
    out += ["", "## Confusion tables", "", "Jev, every item it answered:", "", *_confusion_md(report["confusion"]["jev"], "Jev"),
            "", "The fallback, every item it answered:", "", *_confusion_md(report["confusion"]["fallback"], "Fallback")]
    for r in report["thresholds"]:
        out += ["", f"The cascade at {r['threshold']}:", "", *_confusion_md(r["cascade_confusion"], "Cascade")]
    out += ["", "## The 10 worst disagreements", "", "Jev against his label, the widest gap first, then the most confident:", ""]
    out += [f"- {w['page']} {w['item']}: Jev {w['jev']} at {w['confidence']}, his {w['label']}, the fallback {w['fallback'] or 'no answer'}: '{w['text']}'"
            for w in report["worst"]] or ["- none"]
    out += ["", "## Cost", "",
            f"Jev: {money(c.get('jev_dollars'))} at the policy price over {c.get('jev_calls')} calls"
            + (f", {money(c.get('jev_gateway_dollars'))} as the gateway reported it" if c.get("jev_gateway_dollars") is not None else "") + ".",
            f"The fallback's review_requirements: {money(c.get('fallback_dollars'))} over {c.get('fallback_calls')} calls on "
            f"{c.get('fallback_pages')} pages, from its stored calls.",
            f"A page: {money(c['fallback_dollars'] / c['fallback_pages'] if c.get('fallback_pages') else None)} of review_requirements, "
            f"{money(c['jev_dollars'] / c['jev_calls'] if c.get('jev_calls') and c.get('jev_dollars') is not None else None)} of Jev.",
            "What the cascade would take off review_requirements at each threshold is those dollars times the coverage: the "
            "share of labelled items Jev takes, read as the share of that question's work. It is an estimate: the page block "
            "a review_requirements call caches is paid while any item on the page is still asked.", ""]
    return "\n".join(out)
