"""
Calibration of the v2 review against Robin's labels. Implements docs/architecture.md §2.6 ("Calibration of v2",
build 7.4).

Pure functions over what a calibration run stored: the v2 answers on the 38 frozen pages and on the 56 labelled bank
bullets, and his labels in config/review-labels. Nothing here calls a model, reads the database or changes a knob:

  kappa, weighted_kappa, auc, best_line, bootstrap     the measures, intervals from seeded resamples
  check_bank_texts                                     his bank labels were made on bank.json's texts: refuse any other
  level_label                                          code's level_steps in his labels' words
  build                                                every question's agreement, raw and corrected, and the evidence
                                                       build 7.6 reads (factor AUCs, the lines, gates, pairs, elsewhere)
  disagreements, report_md, disagreements_md           what he reads
  typed_build, typed_report_md                         the typed review's (build 7.6, "The review, typed": Calibration):
                                                       verdicts, asked items, the park line on the reachable score, the
                                                       send line held at 75 until 8 sends
  jev_build, jev_report_md                             the jev engine's (issue 233, Calibration: the jev engine): Jev's
                                                       coverage and agreement at each confidence threshold, the
                                                       fallback's on the same items, the cascade, and the cost
"""

import random
import statistics

from jobagent.verify import review_score

SEED, RESAMPLES = 0, 2000                            # every interval: 2,000 seeded bootstrap resamples, 95% percentile
GOOD, WEAK_FLOOR, LOWER_BOUND = 0.6, 0.4, 0.4        # agrees: kappa >= 0.6 with its lower bound >= 0.4; weak: 0.4 to 0.6
MISSING_FLOOR, OVERLAP_FLOOR, LEVEL_FLOOR, AUC_GOOD, AUC_LOWER = 0.8, 0.7, 0.9, 0.75, 0.6
SEND, PARK = review_score.SEND_V2, review_score.PARK_V2
BULLET_QUESTIONS = ("outcome", "clear", "doubt")      # the bullet questions his bank labels answer
STATUS_ORDER = ("missing", "named", "shown")          # his three answers, in order for the weighted kappa
FOLD = {"shown": "shown", "named": "named", "elsewhere": "named", "missing": "missing"}   # v2's elsewhere read as named
LABEL_CREDIT = {"shown": 1.0, "named": 0.5, "missing": 0.0}
ELSEWHERE_STEPS = (0.25, 0.5, 0.75, 1.0)
VERDICTS = ("send", "revise", "park")

# His labelling page's own words for the level labels: the posting set against the page, not the page against the posting.
LEVEL_WORDS = {
    "below": "Underqualified: the posting asks for more seniority or years than the page shows",
    "fits": "Fits: the page shows what the posting asks for",
    "above": "Overqualified: the page shows more than the posting asks for",
}


# ---------------------------------------------------------------- the measures


def kappa(pairs: list[tuple]) -> float | None:
    """Cohen's kappa of (v2, label) pairs; None with no pair. 1 when both always agree on one category."""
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


def level_label(steps: int | None) -> str | None:
    """Code's level_steps in his labels' words (LEVEL_WORDS): a posting above the page's level is "below", the page
    underqualified; at it "fits"; below it "above", the page overqualified; None when the page's level can't be read."""
    if steps is None:
        return None
    return "below" if steps > 0 else "fits" if steps == 0 else "above"


def majority(votes: list[str]) -> str | None:
    tally = review_score.tally(votes, {v: 0.0 for v in set(votes)})
    return tally["answer"]


# ---------------------------------------------------------------- the comparison


def question(name: str, rows: list[dict], *, field: str = "v2", weighted: tuple | None = None, cluster: str | None = None) -> dict:
    """One question's agreement over rows {v2, raw, label, uncertain, unit}: kappa (weighted over `weighted` when given)
    over the rows with an answer, its interval resampled by `cluster` (the page) or by row, raw agreement, the confusion
    table, how many labelled rows had no answer (a split with no majority), and the same for the model's raw answers and
    for certain and uncertain items apart (§2.6, build 7.4)."""
    labelled = [r for r in rows if r["label"] is not None]
    usable = [r for r in labelled if r[field] is not None]
    measure = (lambda ps: weighted_kappa(ps, weighted)) if weighted else kappa
    pairs = lambda rs: [(r[field], r["label"]) for r in rs]
    if cluster:
        units = {}
        for r in usable:
            units.setdefault(r[cluster], []).append(r)
        interval = bootstrap(list(units.values()), lambda sample: measure(pairs([r for u in sample for r in u])))
    else:
        interval = bootstrap(usable, lambda sample: measure(pairs(sample)))
    value = measure(pairs(usable))
    confusion = {}
    for r in usable:
        confusion.setdefault(str(r[field]), {}).setdefault(str(r["label"]), 0)
        confusion[str(r[field])][str(r["label"])] += 1
    out = {"question": name, "n": len(usable), "no_answer": len(labelled) - len(usable), "kappa": None if value is None else round(value, 3),
           "interval": interval, "agreement": round(sum(r[field] == r["label"] for r in usable) / len(usable), 3) if usable else None,
           "standing": standing(value, interval), "confusion": confusion}
    if field == "v2" and any("raw" in r for r in rows):
        raw = question(name, rows, field="raw", weighted=weighted, cluster=cluster)
        out["raw"] = {k: raw[k] for k in ("kappa", "interval", "agreement", "standing", "confusion", "n")}
    if field == "v2" and any("uncertain" in r for r in usable):   # v1 has no votes: no certain or uncertain split (build 7.4)
        for split, keep in (("certain", False), ("uncertain", True)):
            part = [r for r in usable if bool(r.get("uncertain")) == keep]
            out[split] = {"n": len(part), "agreement": round(sum(r["v2"] == r["label"] for r in part) / len(part), 3) if part else None}
    return out


def bullet_rows(verdicts: dict, labels: dict, texts: dict) -> dict:
    """Per bullet question, a row for each labelled bullet: its corrected and raw majorities, the votes, the first quote
    and reason, and his label; outcome "na" (a credential line, never asked) left out (§2.6). A bullet left with no vote
    on the question is a "no answer" row, its answer None, counted and listed as the requirement splits are (2026-11-07)."""
    out = {q: [] for q in BULLET_QUESTIONS}
    for bid, label in sorted(labels.items()):
        for q in BULLET_QUESTIONS:
            votes = (verdicts.get(bid) or {}).get(q)
            if label.get(q) in (None, "na"):
                continue
            if not votes:
                out[q].append({"unit": bid, "item": bid, "text": texts.get(bid, ""), "v2": None, "raw": None, "votes": [],
                               "raw_votes": [], "uncertain": True, "label": label[q], "note": label.get("note") or "",
                               "quote": "", "reason": "", "cause": "", "no_answer": True})
                continue
            answers, raws = [v["answer"] for v in votes], [v.get("raw", v["answer"]) for v in votes]
            changed = next((v for v in votes if v.get("raw", v["answer"]) == "yes" and v["answer"] == "no"), None)
            cause = "" if changed is None else ("quote not in the bullet" if review_score.quote_verified(changed.get("quote"), [texts.get(bid, "")]) != 1
                                                else "no number" if q == "outcome" else "")
            out[q].append({"unit": bid, "item": bid, "text": texts.get(bid, ""), "v2": majority(answers), "raw": majority(raws),
                           "votes": answers, "raw_votes": raws, "uncertain": review_score.tally(answers, {"yes": 1.0, "no": 0.0})["uncertain"],
                           "label": label[q], "note": label.get("note") or "",
                           "quote": next((v.get("quote") for v in votes if v.get("quote")), ""), "reason": next((v.get("reason") for v in votes if v.get("reason")), ""),
                           "cause": cause})
    return out


def requirement_rows(page: dict, label: dict) -> list[dict]:
    """A row per labelled requirement of one page: v2's corrected majority folded (elsewhere read as named), None for a
    split with no majority (kept, never dropped), its own unfolded answer, the model's raw majority, the votes, the quote
    and its places, whether only an education, publication or role line proves it, his status and bullets (§2.6)."""
    votes = page["votes"]["requirements"]
    picks = {q["id"]: q for q in page.get("view", {}).get("requirements", [])}
    rows = []
    for rid, lab in sorted(label["requirements"].items(), key=lambda kv: int(kv[0][1:])):
        v = votes.get(rid) or {}
        pick = (picks.get(rid) or {}).get("pick") or {}
        answer = v.get("answer")
        raw = majority([s for s, n in (v.get("raw_votes") or {}).items() for _ in range(n)]) if v.get("raw_votes") else None
        rows.append({"unit": page["id"], "item": rid, "text": page["texts"].get(rid, ""), "kind": page["kinds"].get(rid),
                     "v2": FOLD.get(answer), "status": answer, "raw": FOLD.get(raw), "votes": v.get("votes"),
                     "raw_votes": v.get("raw_votes"), "uncertain": v.get("uncertain"), "label": lab["status"],
                     "label_bullets": lab.get("bullets") or [], "proof": v.get("proof_ids") or [], "quote": pick.get("quote") or "",
                     "reason": pick.get("reason") or "", "places": [p.get("kind") for p in pick.get("places") or []],
                     "lines_only": answer == "shown" and bool(pick.get("lines")) and not pick.get("bullets"), "note": label.get("note") or ""})
    return rows


def pair_cost(page: dict) -> dict:
    """What consistency pairs cost the page on the point reading: the pairs counted, those including a summary sentence
    on their own, and the points, within the doubts' cap (§2.6, build 7.4: reported for build 7.6)."""
    counted = [p for p in page.get("view", {}).get("pairs", []) if p.get("verified") and (p.get("tally") or {}).get("answer") == "yes"]
    summary = [p for p in counted if any(k.startswith("S") for k in p["keys"])]
    points = lambda n: min(review_score.DOUBT_PENALTY * n, review_score.DOUBT_CAP)
    return {"pairs": len(counted), "with_summary": len(summary), "points": points(len(counted)),
            "points_without_summary_pairs": points(len(counted) - len(summary)),
            "summary_pairs": [{"keys": p["keys"], "kind": p["kind"], "quote": p.get("quote", "")} for p in summary]}


def failure(page: dict) -> str | None:
    """Why a stored page has no score, in words, or None (§2.6, build 7.4: every failed page is named)."""
    if page.get("computed"):
        return None
    err = page.get("error") or "no review stored"
    kind = ("the spending cap" if "cap" in err.lower() else "a reply cut short at max_tokens" if "max_tokens" in err
            else "the connection" if "connect" in err.lower() else "an error")
    return f"{kind}: {err}"


def level_row(page: dict, label: dict) -> dict:
    """His level label beside code's: "no level" where the posting names none (out of the agreement, counted), None
    with a reason where the page's level can't be read (named), else level_steps in his words (§2.6, build 7.4)."""
    checks = page["view"]["checks"]
    posting, read = checks.get("posting_level") or {}, checks.get("page_level") or {}
    if read.get("level") is None:
        v2, why = None, "the page's level can't be read from its titles"
    elif not posting.get("range"):
        v2, why = "no level", "the posting names no level, by title or years"
    else:
        v2, why = level_label(checks.get("level_steps")), ""
    return {"unit": page["id"], "item": "level", "text": page.get("title", ""), "v2": None if v2 == "no level" else v2, "read": v2, "why": why,
            "label": label.get("level"), "uncertain": False, "note": label.get("note") or "",
            "basis": [posting.get("basis"), read.get("basis")]}


def verdict_standing(a: float | None, interval: tuple | None) -> str:
    """The verdict question's standing, by the score's park-vs-not AUC: agrees at AUC_GOOD with its lower bound at
    AUC_LOWER, weak at AUC_LOWER, else fails (§2.6, build 7.4)."""
    if a is None:
        return "no data"
    if a >= AUC_GOOD and interval and interval[0] >= AUC_LOWER:
        return "agrees"
    return "weak" if a >= AUC_LOWER else "fails"


def bullet_question(name: str, rows: list[dict]) -> dict:
    """A bullet question's agreement, its interval resampled by bullet (v1 reads a bullet once on each page that prints it,
    so its reads move together). With one row a bullet (v2) a bullet is a row, and the seeded draws, so the interval, are
    the same as by row (build 7.4 re-check)."""
    return question(name, rows, cluster="unit")


def measure(bullets: dict, reqs: list[dict], level: list[dict], verdict: list[dict], scored: list[dict], labels: dict, failed: list[dict],
            reading: str = "score") -> dict:
    """Every question's agreement from its rows, whichever engine answered (§2.6, build 7.4): the bullet questions by
    bullet; requirement status by page, its standing agreeing only when the weighted kappa agrees and v2's "missing"
    reaches MISSING_FLOOR in precision and in recall, a split with no majority counted against recall when he labelled
    the item missing; which bullet; level over the rows code read a level for; and the verdict by its score's
    park-vs-not AUC on `reading`, the score the verdict reads (policy.review_reading; plain by default)."""
    out = {"questions": {}, "failed": failed, "n_pages": len(scored)}
    for q in BULLET_QUESTIONS:
        out["questions"][q] = {**bullet_question(q, bullets.get(q, [])), "rows": bullets.get(q, [])}
    required = [r for r in reqs if r["kind"] == "required"]
    status = question("requirement status (required)", required, weighted=STATUS_ORDER, cluster="unit")
    called = [r for r in required if r["v2"] == "missing"]
    labelled = [r for r in required if r["label"] == "missing"]          # a no-majority row he labelled missing counts against recall
    status["missing_precision"] = round(sum(r["label"] == "missing" for r in called) / len(called), 3) if called else None
    status["missing_recall"] = round(sum(r["v2"] == "missing" for r in labelled) / len(labelled), 3) if labelled else None
    status["kappa_standing"] = status["standing"]
    if status["standing"] == "agrees" and not all(x is not None and x >= MISSING_FLOOR for x in (status["missing_precision"], status["missing_recall"])):
        status["standing"] = "weak"
    out["questions"]["requirements"] = {**status, "rows": required, "no_majority_rows": [r for r in required if r["v2"] is None],
                                        "preferred": question("requirement status (preferred)", [r for r in reqs if r["kind"] == "preferred"],
                                                              weighted=STATUS_ORDER, cluster="unit")}
    both = [r for r in reqs if r["v2"] == "shown" and r["label"] == "shown" and r["label_bullets"] and "proof" in r]
    overlap = [bool(set(r["proof"]) & set(r["label_bullets"])) for r in both]
    out["questions"]["which_bullet"] = {"n": len(both), "overlap": round(sum(overlap) / len(overlap), 3) if overlap else None,
                                        "standing": "no data" if not overlap else "agrees" if sum(overlap) / len(overlap) >= OVERLAP_FLOOR else "weak",
                                        "rows": [r for r, hit in zip(both, overlap) if not hit]}
    lq = question("level (code)", level)
    lq["standing"] = "no data" if lq["agreement"] is None else "agrees" if lq["agreement"] >= LEVEL_FLOOR else "weak"
    lq["no_level"] = [{"page": r["unit"], "label": r["label"]} for r in level if r["read"] == "no level"]
    lq["unread"] = [{"page": r["unit"], "label": r["label"], "why": r["why"]} for r in level if r["read"] is None]
    out["questions"]["level"] = {**lq, "rows": [r for r in level if r["v2"] is not None]}
    vq = question("verdict", verdict)
    label = lambda p: labels["pairs"][p["id"]].get("verdict")
    score = lambda p: p["computed"][reading]
    a = auc([score(p) for p in scored if label(p) in ("send", "revise")], [score(p) for p in scored if label(p) == "park"])
    interval = bootstrap(scored, lambda s: auc([score(p) for p in s if label(p) in ("send", "revise")], [score(p) for p in s if label(p) == "park"]))
    vq.update(verdict_kappa=vq["kappa"], auc=None if a is None else round(a, 3), auc_interval=interval, auc_reading=reading,
              standing=verdict_standing(a, interval))
    out["questions"]["verdict"] = {**vq, "rows": verdict}
    return out


def build(pages: list[dict], labels: dict, verdicts: dict, texts: dict) -> dict:
    """Every measure 7.4 reports and every piece of evidence 7.6 reads, from a calibration run's stored pages ({id,
    votes, computed, view, texts, kinds}, a failed page holding its error), the bank verdicts ({id: {question: votes}})
    and his labels (§2.6)."""
    scored = [p for p in pages if p.get("computed") and p["id"] in labels["pairs"]]
    failed = [{"page": p["id"], "failure": failure(p)} for p in pages if not p.get("computed")]
    reqs = [r for p in scored for r in requirement_rows(p, labels["pairs"][p["id"]])]
    level = [level_row(p, labels["pairs"][p["id"]]) for p in scored]
    verdict = [{"unit": p["id"], "item": "verdict", "text": p.get("title", ""), "v2": p["computed"]["verdict"],
                "label": labels["pairs"][p["id"]].get("verdict"), "uncertain": bool(p["computed"].get("uncertain")),
                "note": labels["pairs"][p["id"]].get("note") or "", "scores": {k: p["computed"][k] for k in ("score", "pessimistic", "optimistic")},
                "gates": [g["gate"] for g in p["computed"].get("gates", [])], "borderline": p["computed"].get("borderline") or [],
                "unscored": [u["question"] for u in p["computed"].get("unscored") or []]} for p in scored]
    reading = review_score.VERDICT_READINGS[(scored[0]["computed"].get("reading") if scored else None) or "plain"]
    out = measure(bullet_rows(verdicts, labels["bank"], texts), reqs, level, verdict, scored, labels, failed, reading)
    out["evidence"] = evidence(scored, labels, reqs)
    return out


def evidence(pages: list[dict], labels: dict, reqs: list[dict]) -> dict:
    """What 7.6 reads (§2.6): each factor part's and penalty's AUC for not-park against park, with its mean per label
    class; the park line on the optimistic and point scores with its interval; where the send pages score on each
    reading and each class's share above SEND and under PARK; gate rates by class; what pairs cost and the repeats
    listed at no cost; the credit his labels give the items v2 called met elsewhere, its interval resampling whole
    pages; and the items only an education, publication or role line proves."""
    label = lambda p: labels["pairs"][p["id"]].get("verdict")
    classes = {c: [p for p in pages if label(p) == c] for c in VERDICTS}
    parked = [p for p in pages if label(p) == "park"]
    rest = [p for p in pages if label(p) in ("send", "revise")]
    features = {f"part:{k}": (lambda p, k=k: p["computed"]["parts"][k]) for k in review_score.WEIGHTS_V2 if k != "title"}
    features.update({"errors": lambda p: -p["computed"]["errors"], "doubts": lambda p: -p["computed"]["doubts"],
                     "years_penalty": lambda p: -p["computed"].get("years_penalty", 0),
                     "pairs": lambda p: -pair_cost(p)["points"], "uncertain": lambda p: -p["computed"].get("uncertain", 0)})
    factors = {}
    for name, f in features.items():
        a = auc([f(p) for p in rest], [f(p) for p in parked])
        interval = bootstrap(pages, lambda s, f=f: auc([f(p) for p in s if label(p) in ("send", "revise")], [f(p) for p in s if label(p) == "park"]))
        factors[name] = {"auc": None if a is None else round(a, 3), "interval": interval,
                         "mean": {c: round(statistics.fmean(f(p) for p in ps), 3) if ps else None for c, ps in classes.items()}}
    lines = {}
    for reading in ("score", "pessimistic", "optimistic"):
        scores, flags = [p["computed"][reading] for p in pages if label(p)], [label(p) == "park" for p in pages if label(p)]
        fit = best_line(scores, flags)
        sample = [p for p in pages if label(p)]
        interval = bootstrap(sample, lambda s, r=reading: (best_line([p["computed"][r] for p in s], [label(p) == "park" for p in s]) or {}).get("line"))
        a = auc([p["computed"][reading] for p in rest], [p["computed"][reading] for p in parked])
        lines[reading] = {"park_line": fit, "interval": interval, "auc_not_park": None if a is None else round(a, 3)}
    readings = ("score", "pessimistic", "optimistic")
    shares = {c: {r: {"above_send": round(sum(p["computed"][r] >= SEND for p in ps) / len(ps), 3) if ps else None,
                      "under_park": round(sum(p["computed"][r] < PARK for p in ps) / len(ps), 3) if ps else None} for r in readings}
              for c, ps in classes.items()}
    gates = {c: {} for c in VERDICTS}
    for c, ps in classes.items():
        for p in ps:
            for g in {g["gate"] for g in p["computed"].get("gates", [])}:
                gates[c][g] = gates[c].get(g, 0) + 1
    pairs = {p["id"]: pair_cost(p) for p in pages}
    by_page: dict = {}
    for r in reqs:
        if r.get("status") == "elsewhere" and r["label"] in LABEL_CREDIT:
            by_page.setdefault(r["unit"], []).append(LABEL_CREDIT[r["label"]])
    elsewhere = [c for cs in by_page.values() for c in cs]
    credit = statistics.fmean(elsewhere) if elsewhere else None
    return {
        "factors": factors, "lines": lines,
        "send_pages": [{"page": p["id"], **{r: p["computed"][r] for r in readings}, "verdict": p["computed"]["verdict"],
                        "gates": [g["gate"] for g in p["computed"].get("gates", [])], "borderline": p["computed"].get("borderline") or []}
                       for p in classes["send"]],
        "shares": shares, "gates": gates, "gated_send_pages": [p["id"] for p in classes["send"] if p["computed"].get("gates")],
        "pairs": pairs, "pairs_total": {"points": sum(c["points"] for c in pairs.values()),
                                        "points_without_summary_pairs": sum(c["points_without_summary_pairs"] for c in pairs.values())},
        "elsewhere": {"n": len(elsewhere), "pages": len(by_page), "mean_label_credit": None if credit is None else round(credit, 3),
                      "interval": bootstrap(list(by_page.values()), lambda s: statistics.fmean(c for u in s for c in u) if s else None),
                      "nearest": None if credit is None else min(ELSEWHERE_STEPS, key=lambda s: abs(s - credit))},
        "lines_only": [{"page": r["unit"], "item": r["item"], "places": r["places"], "label": r["label"]} for r in reqs if r.get("lines_only")],
    }


# ---------------------------------------------------------------- v1 on the same pages (Robin, Nov 6)


V1_SHOWN = ("bullet", "education", "publications", "role")      # v1's `where`, in his three answers
V1_STATUS = {**{w: "shown" for w in V1_SHOWN}, "summary": "named", "skills": "named", "missing": "missing"}


def v1_outcome(result: str | None, reading: str) -> str | None:
    """A v1 bullet read's `result` as an outcome answer: "measured" alone is yes on v2's reading, "measured" or "stated"
    on his looser one (build 7.4)."""
    if result is None:
        return None
    return "yes" if result == "measured" or (reading == "looser" and result == "stated") else "no"


def v1_bullet_rows(pages: list[dict], labels: dict, texts: dict, reading: str = "v2") -> tuple[dict, list[str]]:
    """Per bullet question, one row per read of a labelled bullet on a page that prints his labelled text strictly: a
    bullet printed on several pages is several rows, its unit the bullet, so the interval resamples by bullet; outcome
    from `result` (v1_outcome), clarity from `clear`, doubt yes when a credibility quote is in the bullet; no field for
    a majority or uncertainty, which v1 doesn't have. Returns (rows, the labelled bullets no frozen page prints in his
    text: not covered)."""
    out, covered = {q: [] for q in BULLET_QUESTIONS}, set()
    for page in pages:
        reply, model = page["corrected"], page["reply"]
        own = {b.get("bullet_id"): b for b in model.get("bullets", [])}
        printed = {b["id"]: b["text"] for b in page["printed"] if b.get("id")}
        doubts = [d.get("quote") or "" for d in reply.get("credibility", [])]
        for read in reply.get("bullets", []):
            bid = read.get("bullet_id")
            label = labels.get(bid)
            if label is None or bid not in printed or not review_score.strict_equal(printed[bid], texts.get(bid, "")):
                continue
            covered.add(bid)
            text = printed[bid]
            answers = {"outcome": (v1_outcome(read.get("result"), reading), v1_outcome((own.get(bid) or {}).get("result"), reading)),
                       "clear": ("yes" if read.get("clear") else "no", "yes" if (own.get(bid) or {}).get("clear") else "no"),
                       "doubt": ("yes" if any(review_score.quote_verified(q, [text]) == 1 for q in doubts) else "no", None)}
            for q, (answer, raw) in answers.items():
                if label.get(q) in (None, "na") or answer is None:
                    continue
                row = {"unit": bid, "item": f"on {page['id']}", "text": text, "v2": answer, "label": label[q], "note": label.get("note") or "",
                       "quote": next((d for d in doubts if review_score.quote_verified(d, [text]) == 1), "") if q == "doubt" else "",
                       "reason": (read.get("unclear_because") or "") if q == "clear" else ""}
                if raw is not None:
                    row["raw"] = raw
                out[q].append(row)
    return out, sorted(set(labels) - covered)


def v1_requirement_rows(page: dict, label: dict) -> list[dict]:
    """A row per labelled requirement: v1's `where` in his three answers (bullet, education, publications, role shown;
    summary, skills named; missing), the model's own beside code's correction, the bullets holding its evidence quote
    as its proof, and its bank_id, a spare bullet v1 names as one that would cover it, kept beside (build 7.4)."""
    reqs = {q.get("id") or f"R{i}": q for i, q in enumerate(page["corrected"].get("requirements", []), 1)}   # by stored ID
    own = {q.get("id") or f"R{i}": q for i, q in enumerate(page["reply"].get("requirements", []), 1)}
    rows = []
    for rid, lab in sorted(label["requirements"].items(), key=lambda kv: int(kv[0][1:])):
        q, m = reqs.get(rid) or {}, own.get(rid) or {}
        quote = q.get("evidence") or ""
        proof = [b["id"] for b in page["printed"] if b.get("id") and quote and review_score.quote_verified(quote, [b["text"]]) == 1]
        rows.append({"unit": page["id"], "item": rid, "text": page["texts"].get(rid, ""), "kind": page["kinds"].get(rid),
                     "v2": V1_STATUS.get(q.get("where")), "status": q.get("where"), "raw": V1_STATUS.get(m.get("where")),
                     "label": lab["status"], "label_bullets": lab.get("bullets") or [], "proof": proof, "bank_id": q.get("bank_id") or "",
                     "quote": quote, "reason": "", "note": label.get("note") or ""})
    return rows


def v1_level_row(page: dict, label: dict) -> dict:
    """Code's level_steps on the page, as for v2 (level_row), with v1's own read of the posting and the page beside."""
    row = level_row({**page, "view": {"checks": page["checks"]}}, label)
    lv = page["reply"].get("level") or {}
    own = None
    if lv.get("posting") in review_score.LEVELS and lv.get("page_reads_as") in review_score.LEVELS:
        own = level_label(review_score.LEVELS.index(lv["posting"]) - review_score.LEVELS.index(lv["page_reads_as"]))
    return {**row, "v1_read": own, "v1_said": f"posting {lv.get('posting')}, page {lv.get('page_reads_as')}"}


def v1_build(pages: list[dict], labels: dict, texts: dict) -> dict:
    """v1's answers on the frozen pages against his labels, on the same measures as v2's (measure), from stored pages
    ({id, title, reply, corrected, computed, checks, printed, texts, kinds}, a failed page holding its error): both
    outcome readings, v1's own level read beside code's, the verdict from v1's score and lines; no pessimistic or
    optimistic reading, so no park line on those (§2.6, build 7.4)."""
    scored = [p for p in pages if p.get("computed") and p["id"] in labels["pairs"]]
    failed = [{"page": p["id"], "failure": failure(p)} for p in pages if not p.get("computed")]
    bullets, uncovered = v1_bullet_rows(scored, labels["bank"], texts)
    looser, _ = v1_bullet_rows(scored, labels["bank"], texts, "looser")
    reqs = [r for p in scored for r in v1_requirement_rows(p, labels["pairs"][p["id"]])]
    level = [v1_level_row(p, labels["pairs"][p["id"]]) for p in scored]
    verdict = [{"unit": p["id"], "item": "verdict", "text": p.get("title", ""), "v2": p["computed"]["verdict"],
                "label": labels["pairs"][p["id"]].get("verdict"), "note": labels["pairs"][p["id"]].get("note") or "",
                "scores": {"score": p["computed"]["score"]}} for p in scored]
    out = measure(bullets, reqs, level, verdict, scored, labels, failed, reading="score")
    out["engine"] = "v1"
    out["questions"]["outcome (measured or stated)"] = {**bullet_question("outcome (measured or stated)", looser["outcome"]), "rows": looser["outcome"]}
    own = [{**r, "v2": r["v1_read"]} for r in level if r["read"] not in (None, "no level")]
    out["questions"]["level (v1's own read)"] = {**question("level (v1's own read)", own), "rows": own}
    out["not_covered"] = uncovered
    label = lambda p: labels["pairs"][p["id"]].get("verdict")
    a = auc([p["computed"]["score"] for p in scored if label(p) in ("send", "revise")], [p["computed"]["score"] for p in scored if label(p) == "park"])
    out["evidence"] = {"lines": {"score": {"park_line": best_line([p["computed"]["score"] for p in scored if label(p)], [label(p) == "park" for p in scored if label(p)]),
                                           "interval": bootstrap([p for p in scored if label(p)], lambda s: (best_line([p["computed"]["score"] for p in s], [label(p) == "park" for p in s]) or {}).get("line")),
                                           "auc_not_park": None if a is None else round(a, 3)}},
                       "send_pages": [{"page": p["id"], "score": p["computed"]["score"], "verdict": p["computed"]["verdict"]} for p in scored if label(p) == "send"]}
    out["extra_lines"] = [f"Labelled bullets no frozen page prints in his labelled text, not covered ({len(uncovered)}): {', '.join(uncovered) or 'none'}.",
                          "v1 has no votes: no question has a majority or uncertain split, and it has no pessimistic or optimistic reading, "
                          "so no park line on those."]
    return out


def side_by_side(v1: dict, v2: dict, v2_label: str) -> list[str]:
    """report.md's lines setting v1 beside a v2 calibration run, question by question, each engine's agreement over the
    rows both answered: the same page and item, or for a bullet question the same bullet (build 7.4, --beside). The level
    is code's for both engines, so it shows once, marked the same for both; v1's own read of it is a row of its own
    against his labels, v2's column empty (build 7.4 re-check)."""
    lines = [f"## v1 beside v2 ({v2_label}), on rows both answered", "",
             "| Question | rows v1 | rows v2 | v1 kappa | v2 kappa | v1 agreement | v2 agreement |", "|---|---|---|---|---|---|---|"]
    for name in ("outcome", "clear", "doubt", "requirements", "verdict"):
        a_rows, b_rows = v1["questions"].get(name, {}).get("rows", []), v2["questions"].get(name, {}).get("rows", [])
        if name == "requirements":
            a_rows = a_rows + v1["questions"].get(name, {}).get("no_majority_rows", [])
            b_rows = b_rows + v2["questions"].get(name, {}).get("no_majority_rows", [])
        key = (lambda r: r["unit"]) if name in BULLET_QUESTIONS else (lambda r: (r["unit"], r["item"]))
        answered = lambda rows: {key(r) for r in rows if r.get("v2") is not None}
        both = answered(a_rows) & answered(b_rows)
        weighted = STATUS_ORDER if name == "requirements" else None
        qa = question(name, [r for r in a_rows if key(r) in both], weighted=weighted)
        qb = question(name, [r for r in b_rows if key(r) in both], weighted=weighted)
        lines.append(f"| {name} | {qa['n']} | {qb['n']} | {qa['kappa']} | {qb['kappa']} | {qa['agreement']} | {qb['agreement']} |")
    code = question("level (code)", v1["questions"].get("level", {}).get("rows", []))
    own = question("level (v1's own read)", v1["questions"].get("level (v1's own read)", {}).get("rows", []))
    lines.append(f"| level (code's, the same for both engines) | {code['n']} | {code['n']} | {code['kappa']} | {code['kappa']} | "
                 f"{code['agreement']} | {code['agreement']} |")
    lines.append(f"| level (v1's own read) | {own['n']} |  | {own['kappa']} |  | {own['agreement']} |  |")
    return lines


# ---------------------------------------------------------------- the disagreement list


def rank(row: dict) -> tuple:
    """Confident disagreements first: unanimous v2 answers against the label, then majorities, then uncertain items."""
    votes = row.get("votes") or []
    counts = votes if isinstance(votes, dict) else {v: votes.count(v) for v in set(votes)}
    unanimous = len(counts) == 1
    return (0 if unanimous else 1 if not row.get("uncertain") else 2, str(row.get("unit")), str(row.get("item")))


def correction(row: dict) -> str:
    """Code's correction of the votes, in words, where it changed the majority."""
    if row.get("raw") is None or row.get("raw") == row.get("v2"):
        return ""
    return f"model said {row['raw']}, code read {row['v2']}" + (f": {row['cause']}" if row.get("cause") else "")


def disagreements(report: dict) -> dict:
    """Per question, the rows where the engine and his label differ, ordered by rank, each with what he needs to read it;
    the requirement splits with no majority under a heading of their own (build 7.4)."""
    out = {}
    for name, q in report["questions"].items():
        rows = [r for r in q.get("rows", []) if name == "which_bullet" or (r.get("v2") is not None and r.get("v2") != r.get("label"))]
        out[name] = [{**r, "question": name, "correction": correction({**r, "question": name})} for r in sorted(rows, key=rank)]
        if name == "requirements":
            out["requirements: no majority"] = [{**r, "question": name, "correction": correction(r)}
                                                for r in sorted(q.get("no_majority_rows", []), key=rank)]
        if name in BULLET_QUESTIONS:                  # a labelled bullet the question never answered
            out[f"{name}: no answer"] = [{**r, "question": name, "correction": ""} for r in q.get("rows", []) if r.get("v2") is None]
    return out


def votes_text(votes) -> str:
    if not votes:
        return ""
    counts = votes if isinstance(votes, dict) else {v: votes.count(v) for v in set(votes)}
    return ", ".join(f"{k} {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))


QUESTION_OF = {"review_requirements": "requirements", "review_traits": "traits", "review_consistency": "consistency",
               "item_outcome": "outcome", "item_clear": "clear", "item_ownership": "ownership", "item_doubt": "doubt"}


def unanswered(run: dict) -> dict:
    """How many items each question left unanswered over a calibration run, its bank fill's and every page's: keys a reply
    missed even when asked again alone, recorded and passed over (review.Calls.keyed, 2026-11-07)."""
    out: dict = {}
    for u in list(run.get("unanswered") or []) + [u for p in run.get("pages", []) for u in p.get("unanswered") or []]:
        name = QUESTION_OF.get(u["prompt"], u["prompt"])
        out[name] = out.get(name, 0) + 1
    return out


def split_text(q: dict) -> str:
    c, u = q.get("certain") or {}, q.get("uncertain") or {}
    return f"certain {c.get('agreement')} over {c.get('n')}, uncertain {u.get('agreement')} over {u.get('n')}" if c else ""


def report_md(report: dict, label: str) -> str:
    """report.md: one line per question first (kappa, interval, standing, certain and uncertain apart, rows with no
    answer), the failed and unread pages named, then the evidence for 7.6 (§2.6)."""
    engine = report.get("engine", "v2")
    lines = [f"# Calibration {label}: {engine} against Robin's labels", ""]
    if report.get("scoring"):
        lines += [f"Scored under: {report['scoring']}.", ""]
    for note in report.get("notes", []):
        lines += [f"- {note}"]
    if report.get("notes"):
        lines.append("")
    failed = report.get("failed") or []
    lines += [f"Pages: {report.get('n_pages')} scored, {len(failed)} failed.", ""]
    if "unanswered" in report:
        left = report["unanswered"]
        lines += ["Items left unanswered, by question (a reply missed them even when asked again alone): "
                  + (", ".join(f"{q} {n}" for q, n in sorted(left.items())) or "none") + ".", ""]
    verdicts = (report["questions"].get("verdict") or {}).get("rows", [])
    if any("unscored" in r for r in verdicts):        # a question that answered none of its items: the verdict read both bounds
        hit = [r for r in verdicts if r.get("unscored")]
        lines += [f"Pages with an unscored question (one that answered none of its items; the verdict reads both bounds) "
                  f"({len(hit)}): " + ("; ".join(f"{r['unit']} {r['v2']}, {', '.join(r['unscored'])}" for r in hit) or "none") + ".", ""]
    for name, q in report["questions"].items():
        if name == "which_bullet":
            lines.append(f"- **which bullet**: overlap {q['overlap']} over {q['n']} items both call shown ({q['standing']}).")
            continue
        raw = f"; as the model answered: kappa {q['raw']['kappa']}, {q['raw']['standing']}" if q.get("raw") else ""
        extra = ""
        if name == "requirements":
            extra = (f"; missing precision {q.get('missing_precision')}, recall {q.get('missing_recall')} (floor {MISSING_FLOOR}); "
                     f"weighted kappa alone {q.get('kappa_standing')}")
        if name == "verdict":
            extra = f"; park-vs-not AUC on the {q.get('auc_reading')} score {q.get('auc')} ({q.get('auc_interval')}), which decides its standing"
        why = "no vote: left unanswered" if name in BULLET_QUESTIONS else "no majority"
        none = f", {q['no_answer']} with no answer ({why})" if q.get("no_answer") else ""
        lines.append(f"- **{q['question']}**: kappa {q['kappa']} ({q['interval']}), agreement {q['agreement']} over {q['n']}{none}; "
                     f"{split_text(q)}; **{q['standing']}**{raw}{extra}.")
    lv = report["questions"].get("level") or {}
    if lv.get("no_level"):
        lines += ["", f"Postings naming no level, out of the level agreement ({len(lv['no_level'])}): "
                  + ", ".join(f"{x['page']} (his label {x['label']})" for x in lv["no_level"]) + "."]
    if lv.get("unread"):
        lines += ["", f"Pages whose level can't be read ({len(lv['unread'])}): "
                  + "; ".join(f"{x['page']} (his label {x['label']}): {x['why']}" for x in lv["unread"]) + "."]
    if failed:
        lines += ["", f"Failed pages ({len(failed)}):"] + [f"- {f['page']}: {f['failure']}" for f in failed]
    for extra in report.get("extra_lines", []):
        lines += ["", extra]
    ev = report.get("evidence")
    if not ev:
        return "\n".join(lines) + "\n"
    lines += ["", "## Evidence for 7.6"]
    if "factors" in ev:
        lines += ["", "| Factor | AUC not-park vs park | interval | send | revise | park |", "|---|---|---|---|---|---|"]
        lines += [f"| {k} | {f['auc']} | {f['interval']} | {f['mean']['send']} | {f['mean']['revise']} | {f['mean']['park']} |" for k, f in ev["factors"].items()]
    lines += ["", "Park line (best balanced accuracy against his park labels):"]
    lines += [f"- on the {r} score: {v['park_line']}, interval {v['interval']}, AUC {v['auc_not_park']}" for r, v in ev["lines"].items()]
    lines += ["", "The send pages:"] + [f"- {s['page']}: " + ", ".join(f"{k} {s[k]}" for k in ("score", "pessimistic", "optimistic") if k in s)
                                         + f", {engine} {s['verdict']}, gates {s.get('gates') or 'none'}"
                                         + (f", borderline across the {' and '.join(c['line'] for c in s['borderline'])} line" if s.get("borderline") else "")
                                         for s in ev["send_pages"]]
    bl = [r for r in (report["questions"].get("verdict") or {}).get("rows", []) if r.get("borderline")]
    if bl:
        lines += ["", f"Borderline pages, a warning that never changes the verdict ({len(bl)}): "
                  + "; ".join(f"{r['unit']} {r['v2']} (his label {r['label']}), across the {' and '.join(c['line'] for c in r['borderline'])} line"
                              for r in bl) + "."]
    if "shares" in ev:
        lines += ["", "Share of each label class at or above 65 and under 50, by reading:"]
        lines += [f"- {c}: " + "; ".join(f"{r} {v['above_send']} above, {v['under_park']} under" for r, v in rs.items()) for c, rs in ev["shares"].items()]
        lines += ["", f"Gates by label class: {ev['gates']}; on a page labelled send: {ev['gated_send_pages'] or 'none'}."]
    if "pairs_total" in ev:
        lines += [f"Consistency pairs cost {ev['pairs_total']['points']} points over the pages, "
                  f"{ev['pairs_total']['points_without_summary_pairs']} without the pairs that include a summary sentence.",
                  "Per page: " + "; ".join(f"{pid} {c['points']} ({c['pairs']} pairs, {c['with_summary']} with a summary sentence)"
                                            for pid, c in ev["pairs"].items()) + "."]
    if "elsewhere" in ev:
        e = ev["elsewhere"]
        lines += [f"Met elsewhere: {e['n']} items on {e['pages']} pages; his labels credit them {e['mean_label_credit']} "
                  f"({e['interval']}, whole pages resampled), nearest step {e['nearest']}."]
    if "lines_only" in ev:
        lines += [f"Proven only by an education, publication or role line, credited as shown ({len(ev['lines_only'])}): "
                  + (", ".join(f"{x['page']} {x['item']} ({'/'.join(x['places'])}; his label {x['label']})" for x in ev["lines_only"]) or "none") + "."]
    return "\n".join(lines) + "\n"


def disagreements_md(report: dict) -> str:
    """disagreements.md: per question, every disagreement in rank order, a row he can read without the run."""
    engine = report.get("engine", "v2")
    out = [f"# Where {engine} and Robin's labels disagree", ""]
    for name, rows in disagreements(report).items():
        out += [f"## {name} ({len(rows)})", "", f"| Item | Text | Label | {engine} (votes) | Model's own | Quote | Reason | Correction | Note |",
                "|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ")[:160]
            label = f"{r.get('label')}" + (f" {r['label_bullets']}" if r.get("label_bullets") else "")
            v2 = (f"{r.get('status') or r.get('v2')} ({votes_text(r.get('votes'))})" + (f" {r['proof']}" if r.get("proof") else "")
                  + (f" [borderline: across the {' and '.join(c['line'] for c in r['borderline'])} line]" if r.get("borderline") else "")
                  + (f" [unscored: {', '.join(r['unscored'])}]" if r.get("unscored") else ""))
            out.append(f"| {r['unit']} {r['item']} | {cell(' '.join(str(r.get('text', '')).split()[:12]))} | {cell(label)} | {cell(v2)} | "
                       f"{cell(votes_text(r.get('raw_votes')) or (r.get('raw') if r.get('raw') != r.get('v2') else ''))} | {cell(r.get('quote'))} | {cell(r.get('reason'))} | {cell(r.get('correction'))} | "
                       f"{cell(r.get('note'))} |")
        out.append("")
    return "\n".join(out)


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
