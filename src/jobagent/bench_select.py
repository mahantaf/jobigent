"""
cli bench-select: choosing bullets with Jev and Python, an experiment (issue 343). Implements docs/architecture.md §2.6
(Experiment: choosing bullets with Jev), over §3's decisions (`llm.decide`, prompt jev_select.md).

Three runs, none touching the pipeline: no knob, no job kind, and no prompt the pipeline calls.

  labels   For each of the 38 pages the user labelled (config/review-labels) and each requirement, Jev asks of every bullet
           printed on that page whether it shows the requirement, names it or not; the report sets Jev's top bullet,
           the user's missing items and the status against the user's labels, beside the typed review's stored answers on the same
           items, and lists today's bank bullets Jev scores shows at 0.8 or more on each item the user labelled missing.
  pages    For the postings with an unsent page the Opus plan built, a second page with no Claude call: the posting's
           version's bullets, swapped by Python to cover the most required items, then preferred ones, as Jev scored
           every requirement against every bullet of today's bank; every rule the layers check kept, the two pages
           checked by compiling. The Opus page is rebuilt from today's bank (refresh.rebuilt_tex), and the two go to
           out/select-blind.json, named "first" and "second" in random order, the key in out/select-blind-key.json.
  version  Issue 383, §2.6 (The version route): on the postings of an earlier pages run, each version page built as the
           version route builds it, the typed review with its fixes asked, the fixes code builds applied one at a time,
           and the page that stands set beside the Opus page in out/select-blind.json, as pages sets its two.

Each prints its estimate before any call, spends nothing without --yes, and stops at --cap dollars (0.50 by default; 2
for version).
"""

import contextlib
import json
import random
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Callable, TextIO

from jobagent import bench, db, llm, refresh
from jobagent.agents import review, tailor
from jobagent.verify import review_calibration as cal
from jobagent.verify import review_checks, review_inputs, review_score, review_typed

PROMPT = "jev_select"
MODEL = llm.JEV_MODEL                                 # Jev's pinned version (§3, Decisions); --model names another
CHOICES = ("shows", "names", "no")                   # the prompt's options, strongest first
STATUS_OF = {"shows": "shown", "names": "named", "no": "missing"}   # the user's codebook's words for each (issue 343)
CAP = 0.50                                           # dollars: no run spends past it unless --cap says otherwise
POSTINGS = 10                                        # pages: how many postings, unless --postings says otherwise
THRESHOLDS = cal.JEV_THRESHOLDS                      # 0.5 to 0.9: where the user's missing items are read (issue 343)
EXPLORE = 0.8                                        # today's bank bullets listed for the user's missing items at or above it
COVER = 0.5                                          # pages: a bullet covers a requirement at this shows probability
PER_CALL = 25                                        # bullets asked in one call; more go in further calls on the same state
MAX_TRIES = 20                                       # pages: compiles a page may fail before its swaps stop
SELECT_DIR = db.ROOT / "out" / "select"              # out/select/<label>/: run.json, report.json, report.md, scratch.db
BLIND = db.ROOT / "out" / "select-blind.json"
BLIND_KEY = db.ROOT / "out" / "select-blind-key.json"
NAMES = ("first", "second")


# ---------------------------------------------------------------- the questions


def state_of(text: str, section: str, title: str, company: str) -> str:
    """The decision's state: one requirement, required or preferred, and the posting's title and company."""
    return f"Job: {' '.join((title or '').split())} at {' '.join((company or '').split())}\n" \
           f"Requirement ({section}): {' '.join(text.split())}\n"


def requests_for(state: str, bullets: dict[str, str], **tag) -> list[dict]:
    """One request per PER_CALL bullets, each bullet a question named by its ID holding its text, every one tagged."""
    ids = list(bullets)
    return [{**tag, "state": state, "questions": {bid: {"bullet": " ".join(bullets[bid].split())} for bid in ids[i:i + PER_CALL]}}
            for i in range(0, len(ids), PER_CALL)]


def estimate(requests: list[dict], pol: dict, model: str) -> dict:
    """What the requests would send and cost, as bench.estimate_jev reckons it: expected at bench.CHARS_PER_TOKEN, at

your own text goes here
"""
    rate = llm.price(pol, model)["input"]
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}
    for r in requests:
        _, body = llm.decision_request(PROMPT, model, r["state"], r["questions"])
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        for side, tokens in (("expected", bench._tokens(text)), ("worst", len(text.encode()))):
            tally[side]["calls"] += 1
            tally[side]["dollars"] += tokens * rate / 1_000_000
    return {"questions": sum(len(r["questions"]) for r in requests), **tally}


def shows(answer: dict | None) -> float | None:
    """A bullet's shows probability: the reply's, else its confidence when it chose shows and 0 when it didn't."""
    if answer is None:
        return None
    probs = answer.get("probabilities") or {}
    if "shows" in probs:
        return probs["shows"]
    return answer["confidence"] if answer["choice"] == "shows" else 0.0


def refusal(pol: dict, model: str, cap: float) -> str | None:
    """Why a run can't start, before anything is read or sent: an unpinned model, no price entry, a cap not above 0, or
    no gateway key."""
    if not llm.PINNED_DECIDER.fullmatch(model or ""):
        return f"--model {model!r}: a pinned version, as {MODEL} is, never the bare alias"
    try:
        llm.price(pol, model)
    except KeyError as e:
        return f"{e.args[0]}: give the Jev price in the profile's or a --policy file's prices: lines"
    if cap <= 0:
        return "--cap must be above 0"
    if llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except (ValueError, RuntimeError) as e:
            return str(e)
    return None


def say_estimate(what: str, requests: list[dict], guess: dict, model: str, out: TextIO) -> None:
    print(f"bench-select {what}: {len(requests)} calls to Jev ({model}), {guess['questions']:,} bullet questions; no Claude call", file=out)
    print(f"  estimate: about ${guess['expected']['dollars']:.4f}, at most ${guess['worst']['dollars']:.4f} (a token per byte); "
          "output is free", file=out)


def gate(guess: dict, cap: float, yes: bool, out: TextIO) -> bool:
    """May the run spend? Not above --cap, and not without --yes; each refusal says what was sent: nothing."""
    if guess["expected"]["dollars"] > cap:
        print(f"the estimate, ${guess['expected']['dollars']:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return False
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        return False
    return True


def spent(folder: Path) -> dict:
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        dollars, gateway, calls = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0), SUM(gateway_cost), "
                                               "COUNT(*) FROM llm_call").fetchone()
    return {"dollars": dollars, "gateway_dollars": gateway, "calls": calls}


def merged(entries: list[dict], key: Callable[[dict], tuple]) -> dict:
    """{key: {bullet: answer}} over the entries, a key with any failed call None: its answers are incomplete."""
    out: dict = {}
    for e in entries:
        k = key(e)
        if e.get("error"):
            out[k] = None
        elif k not in out or out[k] is not None:
            out.setdefault(k, {}).update(e["answers"])
    return out


def start(root: Path, label: str | None, out: TextIO) -> Path | None:
    if not label or not bench.LABEL.fullmatch(label):
        print(f"--label {label!r}: letters, digits, dots, dashes and underscores only", file=out)
        return None
    if (root / label).exists():
        print(f"{root / label} already exists: choose another label", file=out)
        return None
    return root / label


# ---------------------------------------------------------------- labels: Jev on the user's labels


def label_pages(pairs_path: Path | None = None, labels_path: Path | None = None) -> list[dict]:
    """Each page the user labelled (pairs.json beside labels.json): its posting, its requirement list, its bullets as printed
    then by ID in print order, and the user's label on each requirement, {status, bullets}."""
    pairs = json.loads(Path(pairs_path or bench.LABELS / "pairs.json").read_text(encoding="utf-8"))
    labels = json.loads(Path(labels_path or bench.LABELS / "labels.json").read_text(encoding="utf-8"))["pairs"]
    out = []
    for pair in pairs:
        his = (labels.get(pair["id"]) or {}).get("requirements")
        if not his:
            continue
        bullets = {b["id"]: b["text"] for s in pair["page"]["sections"] for e in s.get("entries") or [] for b in e.get("bullets") or []}
        out.append({"id": pair["id"], "posting": {k: pair["posting"].get(k) for k in ("id", "company", "title")},
                    "requirements": [r for r in pair["posting"]["requirements"] if r["id"] in his], "bullets": bullets, "labels": his})
    return out


def printable(corpus: tailor.Corpus) -> list[str]:
    """Today's bank bullets a page may print: backed by a project, not held, and of a project the page may show."""
    return [bid for bid in corpus.bank if bid in corpus.backers and bid not in corpus.held
            and any(p.get("audience") == "page" for p in corpus.backers[bid])]


def label_requests(pages: list[dict], bank: dict[str, str]) -> list[dict]:
    """Every requirement of every labelled page against the bullets printed on it, then each item the user labelled missing
    against every bullet of today's bank (`bank`, ID to text), for the exploratory list."""
    out = []
    for page in pages:
        p = page["posting"]
        for r in page["requirements"]:
            state = state_of(r["text"], r["section"], p["title"], p["company"])
            out += requests_for(state, page["bullets"], page=page["id"], item=r["id"], kind="page")
    for page in pages:
        p = page["posting"]
        for r in page["requirements"]:
            if page["labels"][r["id"]]["status"] == "missing":
                out += requests_for(state_of(r["text"], r["section"], p["title"], p["company"]), bank, page=page["id"], item=r["id"], kind="bank")
    return out


def typed_runs(root: Path, wanted: list[str] | None = None, pairs_path: Path | None = None) -> list[dict]:
    """The typed review's stored calibration runs (calibrate-review --engine typed, read as --from reads them, no call):
    the runs named, else every one in `root`. Each {label, model, answers: {(page, R-id): {answer, bullet}}}, holding only
    the pages whose requirement list is, ID for ID and text for text, the one the user labelled (pairs.json's), each answer as
    today's rules read it (a soft or mixed item's shown read as named, bench.rescored_pages) and its bullet the first
    bullet its answer placed. `pairs_path` is the pairs.json the labels were read from, bench.LABELS's unless given
    (issue 357). ValueError naming a run that is not a typed calibration."""
    folders = [Path(root) / w for w in wanted] if wanted else sorted(p.parent for p in Path(root).glob("*/run.json"))
    pairs = {p["id"]: p for p in json.loads(Path(pairs_path or bench.LABELS / "pairs.json").read_text(encoding="utf-8"))}
    out = []
    for folder in folders:
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            if wanted:
                raise ValueError(f"--typed {folder.name}: no run.json in {folder}") from None
            continue
        if run.get("kind") != "calibration" or (run.get("config") or {}).get("engine") != "typed":
            if wanted:
                raise ValueError(f"--typed {folder.name}: not a calibrate-review --engine typed run")
            continue
        answers = {}
        for e in run.get("pages") or []:
            pair = pairs.get(e.get("id"))
            if not e.get("computed") or pair is None:
                continue
            same = lambda items: [(it.get("id"), review_score.strict(str(it.get("text")))) for it in items]
            if same(e.get("items") or []) != same(pair["posting"]["requirements"]):
                continue
            by_text = {review_score.compared(b["text"]): b["id"] for s in pair["page"]["sections"] for en in s.get("entries") or []
                       for b in en.get("bullets") or []}
            for q in (e.get("view") or {}).get("requirements") or []:
                answer = q.get("answer")
                if answer == "shown" and q.get("type") in review_typed.SOFT:
                    answer = "named"
                bullet = next((by_text.get(review_score.compared(pl.get("place") or "")) for pl in q.get("places") or []
                               if pl.get("kind") == "bullet"), None)
                if answer in cal.STATUS_ORDER:
                    answers[(e["id"], q["id"])] = {"answer": answer, "bullet": bullet}
        out.append({"label": folder.name, "model": ((run.get("config") or {}).get("models") or {}).get("review_requirements"),
                    "answers": answers})
    return out


def label_rows(pages: list[dict], entries: list[dict]) -> list[dict]:
    """One row per requirement the user labelled: the user's status and bullets, Jev's answer on each printed bullet (None when a call
    failed), the strongest answer as Jev's status, the top bullet by its shows probability (the first printed on a tie),
    and the bank bullets at EXPLORE or above for an item the user labelled missing."""
    page_answers = merged([e for e in entries if e["kind"] == "page"], lambda e: (e["page"], e["item"]))
    bank_answers = merged([e for e in entries if e["kind"] == "bank"], lambda e: (e["page"], e["item"]))
    rows = []
    for page in pages:
        for r in page["requirements"]:
            his = page["labels"][r["id"]]
            got = page_answers.get((page["id"], r["id"]))
            if got is not None and set(got) != set(page["bullets"]):
                got = None                           # a stopped run: the item's bullets weren't all asked
            row = {"page": page["id"], "item": r["id"], "text": r["text"], "section": r["section"], "label": his["status"],
                   "his_bullets": list(his.get("bullets") or []), "jev": None, "status": None, "top": None, "max_shows": None}
            if got is not None:
                scored = [(bid, shows(got[bid])) for bid in page["bullets"]]
                best = max(scored, key=lambda x: x[1]) if scored else None
                strongest = min((CHOICES.index(a["choice"]) for a in got.values()), default=CHOICES.index("no"))
                row.update(jev={bid: {"choice": got[bid]["choice"], "shows": p} for bid, p in scored},
                           status=STATUS_OF[CHOICES[strongest]], top=None if best is None else best[0],
                           max_shows=None if best is None else best[1])
            if his["status"] == "missing":
                bank = bank_answers.get((page["id"], r["id"]))
                row["explore"] = None if bank is None else sorted(
                    [{"id": bid, "shows": shows(a)} for bid, a in bank.items() if shows(a) >= EXPLORE], key=lambda x: (-x["shows"], x["id"]))
            rows.append(row)
    return rows


def share(n: int, of: int) -> float | None:
    return round(n / of, 3) if of else None


def labels_report(rows: list[dict], typed: list[dict], cost: dict, model: str) -> dict:
    """The labels run's measures (issue 343), Jev's beside each stored typed run's on the same items:
    - top: on the user's shown items that name bullets, how often the top bullet is one the user named (the typed review's, the
      first bullet it placed);
    - missing: on the user's missing items, the share where no printed bullet reaches shows at each threshold (the typed
      review's, the share it doesn't answer shown);
    - status: Jev's strongest answer against the user's status, share and Cohen's kappa with the confusion table, as issue
      233's tables give them (review_calibration._agreement and _confusion);
    - explore: today's bank bullets at EXPLORE or above on the user's missing items; and the cost. No call."""
    shown = [r for r in rows if r["label"] == "shown" and r["his_bullets"]]
    missing = [r for r in rows if r["label"] == "missing"]
    jev_top = [r for r in shown if r["top"] is not None]
    jev_missing = [r for r in missing if r["max_shows"] is not None]
    report = {"model": model, "n": len(rows), "pages": len({r["page"] for r in rows}),
              "top": {"n": len(shown), "jev": {"answered": len(jev_top), "hits": sum(r["top"] in r["his_bullets"] for r in jev_top),
                                               "share": share(sum(r["top"] in r["his_bullets"] for r in jev_top), len(jev_top))}},
              "missing": {"n": len(missing), "answered": len(jev_missing),
                          "thresholds": [{"threshold": t, "none": (k := sum(r["max_shows"] < t for r in jev_missing)),
                                          "share": share(k, len(jev_missing))} for t in THRESHOLDS]},
              "status": {"jev": cal._agreement([(r["status"], r["label"]) for r in rows]),
                         "confusion": {"jev": cal._confusion([(r["status"], r["label"]) for r in rows if r["status"] is not None])}},
              "typed": [], "explore": [], "cost": cost}
    for run in typed:
        a = run["answers"]
        held = [r for r in rows if (r["page"], r["item"]) in a]
        on_shown = [r for r in shown if (r["page"], r["item"]) in a]
        picked = [r for r in on_shown if a[(r["page"], r["item"])]["bullet"] is not None]
        hits = sum(a[(r["page"], r["item"])]["bullet"] in r["his_bullets"] for r in picked)
        on_missing = [r for r in missing if (r["page"], r["item"]) in a]
        clear = sum(a[(r["page"], r["item"])]["answer"] != "shown" for r in on_missing)
        pairs_ = [(a[(r["page"], r["item"])]["answer"], r["label"]) for r in held]
        report["typed"].append({"label": run["label"], "model": run["model"], "held": len(held),
                                "top": {"n": len(on_shown), "answered": len(picked), "hits": hits, "share": share(hits, len(picked))},
                                "missing": {"n": len(on_missing), "not_shown": clear, "share": share(clear, len(on_missing))},
                                "status": cal._agreement(pairs_), "confusion": cal._confusion(pairs_),
                                "jev_same": cal._agreement([(r["status"], r["label"]) for r in held])})
    for r in missing:
        if r.get("explore"):
            report["explore"].append({"page": r["page"], "item": r["item"], "text": r["text"], "bullets": r["explore"]})
    report["unexplored"] = sum(1 for r in missing if r.get("explore") is None)
    return report


def labels_md(report: dict, label: str, bank: dict[str, str]) -> str:
    """report.md of a labels run."""
    said = lambda a: f"{a['share']} of {a['answered']} (kappa {a['kappa']})"
    t, m, s = report["top"], report["missing"], report["status"]["jev"]
    out = [f"# bench-select {label}: Jev choosing bullets, on the user's labels", "",
           f"{report['n']} requirements he labelled on {report['pages']} pages; Jev {report['model']}, prompt `{PROMPT}.md`, "
           "asked of every bullet printed on the page whether it shows the requirement, names it or not, one bullet a question.",
           ""]
    if report["typed"]:
        out.append("Beside Jev, the typed review's answers on the same items, from its stored calibration runs (no call): "
                   + "; ".join(f"`{r['label']}` on {r['model'] or 'a model it did not record'}, {r['held']} items" for r in report["typed"]) + ".")
    else:
        out.append("No stored typed calibration run holds these items, so no typed review's answers stand beside Jev's.")
    out += ["", "## The top bullet", "",
            "On each requirement he labelled shown and named bullets for: is the bullet with the highest shows probability "
            "one of his? The typed review's bullet is the first its answer placed.", "",
            "| who | his shown items | answered | top bullet is his | share |", "|---|---|---|---|---|",
            f"| Jev | {t['n']} | {t['jev']['answered']} | {t['jev']['hits']} | {t['jev']['share']} |"]
    out += [f"| typed `{r['label']}` | {r['top']['n']} | {r['top']['answered']} | {r['top']['hits']} | {r['top']['share']} |" for r in report["typed"]]
    out += ["", "## His missing items", "",
            f"{m['n']} items he labelled missing, {m['answered']} with Jev's answers: the share where no printed bullet reaches "
            "shows at each threshold.", "", "| threshold | no bullet reaches it | share |", "|---|---|---|"]
    out += [f"| {x['threshold']} | {x['none']} | {x['share']} |" for x in m["thresholds"]]
    out += [f"\nThe typed review `{r['label']}` answers anything but shown on {r['missing']['not_shown']} of the {r['missing']['n']} "
            f"it holds: {r['missing']['share']}." for r in report["typed"]]
    out += ["", "## Status agreement", "",
            "Jev's status on a requirement is the strongest answer among the page's bullets: shows read as shown, names as "
            "named, no as missing. Jev reads the bullets alone, never the skills lines or the summary, so an item he labelled "
            "named for its skills line reads missing. A share is over the items answered, beside the count; a kappa always is.", "",
            f"Jev agrees with him on {said(s)}, {s['share_all']} of every item."]
    for r in report["typed"]:
        out.append(f"The typed review `{r['label']}` agrees on {said(r['status'])}; Jev, on the same {r['held']} items, on {said(r['jev_same'])}.")
    out += ["", *cal._confusion_md(report["status"]["confusion"]["jev"], "Jev")]
    for r in report["typed"]:
        out += ["", f"The typed review `{r['label']}`:", "", *cal._confusion_md(r["confusion"], "Typed")]
    out += ["", f"## Today's bank on his missing items, shows at {EXPLORE} or more", "",
            "For him to read: each bullet of today's bank Jev scores shows at or above the line on an item he labelled missing."]
    if report["unexplored"]:
        out.append(f"{report['unexplored']} missing items have no bank answers (a call failed or the run stopped).")
    out.append("")
    for e in report["explore"]:
        out.append(f"- {e['page']} {e['item']}: '{' '.join(e['text'].split())}'")
        out += [f"  - {b['id']} at {b['shows']:.2f}: {bank.get(b['id'], '(no longer in the bank)')}" for b in e["bullets"]]
    if not report["explore"]:
        out.append("- none")
    c = report["cost"]
    gateway = "" if c.get("gateway_dollars") is None else f", ${c['gateway_dollars']:.4f} as the gateway reported it"
    out += ["", "## Cost", "", f"Jev: ${c['dollars']:.4f} at the policy price over {c['calls']} calls{gateway}.", ""]
    return "\n".join(out)


def write_labels_report(folder: Path, run: dict, pages: list[dict], typed: list[dict], bank: dict[str, str]) -> dict:
    report = labels_report(label_rows(pages, run["calls"]), typed, run.get("spent") or {"dollars": 0.0, "calls": 0}, run["config"]["model"])
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    text = labels_md(report, run["label"], bank)
    if run.get("stopped"):
        text += f"\nThe run stopped: {run['stopped']}; the report covers what ran.\n"
    bench._report_md(folder, text, run)
    return report


@bench.keeps_replies
def labels_run(*, label: str | None, root: Path = SELECT_DIR, typed_root: Path | None = None, typed: list[str] | None = None,
               model: str = MODEL, cap: float = CAP, yes: bool = False, from_label: str | None = None, out: TextIO,
               corpus: tailor.Corpus | None = None, pairs_path: Path | None = None, labels_path: Path | None = None,
               first_run_all: bool = False) -> int:
    """cli bench-select labels (issue 343): Jev on every requirement of every page the user labelled, against the bullets
    printed on it, and on the user's missing items against today's bank; the estimate printed first, nothing sent above --cap
    or without --yes, the run stopped at the lower of the cap and its at-most. With --from, the report again from a
    run's stored answers, no call."""
    pages = label_pages(pairs_path, labels_path)
    corpus = corpus or tailor.Corpus()
    bank = {bid: corpus.bank[bid][1] for bid in printable(corpus)}
    try:
        runs = typed_runs(typed_root or bench.CALIBRATION_DIR, typed, pairs_path)
    except ValueError as e:
        print(e, file=out)
        return 1
    if from_label:
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        if run.get("kind") != "select-labels":
            print(f"--from {from_label}: not a bench-select labels run", file=out)
            return 1
        write_labels_report(folder, run, pages, runs, bank)
        print(f"report recomputed from {folder / 'run.json'}, no call made: {folder / 'report.md'}", file=out)
        return 0
    pol = llm.policy()
    if refused := refusal(pol, model, cap):
        print(refused, file=out)
        return 1
    if (folder := start(root, label, out)) is None:
        return 1
    pages, first = bench.first_run(pages, [PROMPT], path=None, root=root, everything=first_run_all, out=out, unit="page",
                                   name=lambda p: f"page {p['id']} (posting {p['posting']['id']})")
    requests = label_requests(pages, bank)
    guess = estimate(requests, pol, model)
    say_estimate("labels", requests, guess, model, out)
    bench.print_first(first, out)
    print(f"  {len(pages)} labelled pages, {sum(len(p['requirements']) for p in pages)} requirements against their printed bullets, "
          f"{sum(1 for p in pages for r in p['requirements'] if p['labels'][r['id']]['status'] == 'missing')} missing items "
          f"against {len(bank)} bank bullets", file=out)
    if not gate(guess, cap, yes, out):
        return 1 if guess["expected"]["dollars"] > cap else 0
    folder.mkdir(parents=True)
    limit = min(cap, bench.at_most(guess))
    run = {"kind": "select-labels", "label": label, "at_most": limit, "cap": cap, "config": {"model": model},
           "prompt_hashes": bench._prompt_hashes(PROMPT), "calls": [], "first_run": first}
    scratch = bench.scratch_db(folder)
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        run["calls"], stop = bench.decide_run(PROMPT, scratch, model, requests, limit, lambda done: bench._write_run(folder, {**run, "calls": done}))
    finally:
        scratch.close()
    run["spent"] = spent(folder)
    if stop:
        run["stopped"] = stop
    bench._write_run(folder, run, final=True)
    report = write_labels_report(folder, run, pages, runs, bank)
    print(f"  top bullet his on {report['top']['jev']['share']} of {report['top']['jev']['answered']}; status {report['status']['jev']['share']} "
          f"(kappa {report['status']['jev']['kappa']})", file=out)
    print(f"spent ${run['spent']['dollars']:.4f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


# ---------------------------------------------------------------- pages: a second page, chosen by Jev and Python


def version_reply(corpus: tailor.Corpus, variant: str) -> dict:
    """The posting's version as a reply: its bullets in print order, each tagged with its page projects, its summary and
    its skills rows; no rewrite and no phrase. The version route's own (tailor.version_reply, issue 383)."""
    return tailor.version_reply(corpus, variant)


def tagged(corpus: tailor.Corpus, bid: str, pages: set | None = None) -> dict:
    return tailor.version_bullet(corpus, bid, pages)


def prints_jobagent(corpus: tailor.Corpus, reply: dict) -> bool:
    """Does the page print the Jobigent entry: one of its bullets under the entry's header (issue 357)?"""
    return any(b["id"] in corpus.backers and tailor.role_of(corpus, b["id"]) == tailor.JOBAGENT_HEADER for b in reply["bullets"])


def r2_refuses(corpus: tailor.Corpus, reply: dict, new: str, ai: bool) -> bool:
    """Rule R2's skip (issue 357): a Jobigent bullet comes in for a posting that asks no AI work, on a page that doesn't
    already print the Jobigent entry. Inside an entry the page prints, layer 0's structure (`rule_failures`) decides."""
    return tailor.role_of(corpus, new) == tailor.JOBAGENT_HEADER and not ai and not prints_jobagent(corpus, reply)


def rule_failures(corpus: tailor.Corpus, reply: dict, posting: dict) -> list[dict]:
    """The layers' rules a swap is held to before its page compiles: layer 0's structure on a version's page (its roles
    fixed, no rewrite), and layer 3's clarity: the role caps, pins and entry pins, pairs, selections and version groups."""
    return (tailor.check_structure(corpus, reply, variant=reply["variant"], jd=posting.get("jd_text") or "", shaped=True, rewrites=False)
            + tailor.check_clarity(corpus, reply, domain=refresh.domain_of(posting)))


def page_failures(corpus: tailor.Corpus, reply: dict, compiled: tailor.Compiled) -> list[dict]:
    """your own text goes here"""
    allowed = tailor.founding_printed(corpus, reply)
    return tailor.check_page(compiled, reply["variant"], [], corpus, **({"allowed": allowed} if allowed else {}))


def coverage(ids: list[str], items: list[dict], scores: dict, line: float) -> tuple[int, int, dict]:
    """(required items covered, preferred items covered, {item: (its best bullet, its shows)}): an item is covered when
    a printed bullet's shows probability is at or above `line`."""
    best = {}
    for it in items:
        got = max(((bid, scores.get(it["id"], {}).get(bid, 0.0)) for bid in ids), key=lambda x: x[1], default=(None, 0.0))
        best[it["id"]] = got
    req = sum(1 for it in items if it["section"] == "required" and best[it["id"]][1] >= line)
    pref = sum(1 for it in items if it["section"] == "preferred" and best[it["id"]][1] >= line)
    return req, pref, best


def swap_reason(new: str, items: list[dict], scores: dict, before: dict, line: float) -> str:
    """Why a swap was made, in the issue's words: each item the new bullet now covers, "shows R3 at 0.91"."""
    shown = [(it["id"], scores.get(it["id"], {}).get(new, 0.0)) for it in items
             if before[it["id"]][1] < line <= scores.get(it["id"], {}).get(new, 0.0)]
    return ", ".join(f"shows {rid} at {p:.2f}" for rid, p in shown)


def build_page(corpus: tailor.Corpus, posting: dict, variant: str, items: list[dict], scores: dict, *,
               compile_page: Callable[[str], tailor.Compiled], line: float = COVER) -> dict:
    """The Jev page (issue 343): from the version's bullets, Python swaps one bullet for another under the same role, the
    swap that covers the most required items first, then the most preferred, then the new bullet's highest shows and
    the bullet out that shows least; one at a time until no swap covers more. A swap is skipped, with its reason, when
    it takes out a pin, an entry pin or the founding bullet, brings in a Jobigent bullet the posting asks no AI work for
    on a page that doesn't already print the Jobigent entry (rule R2; a swap inside the entry the version prints is
    allowed, as the Opus rebuild allows it, issue 357), breaks a rule the layers check that the version's own page doesn't (`rule_failures`), or leaves a page
    that fails a check the version's own compiled page passes (`page_failures`, two pages among them). `scores`:
    {item ID: {bullet ID: shows}}. {reply, swaps, skipped, covered, failures}: `failures` what the version's own page
    failed, which no swap is blamed for."""
    reply = version_reply(corpus, variant)
    messages = lambda found: {f["message"] for f in found}
    base_rules = messages(rule_failures(corpus, reply, posting))
    base_page = messages(page_failures(corpus, reply, compile_page(tailor.render(corpus, reply))))
    fixed = set(corpus.pinned_for(variant)) | set(corpus.founding) | set(corpus.entry_pins)
    ai = tailor.ai_asked(corpus, posting) is not None
    pool = [bid for bid in printable(corpus) if any(bid in scores.get(it["id"], {}) for it in items)]
    swaps, skipped, tried, failed_compiles = [], [], set(), 0
    while failed_compiles < MAX_TRIES:
        ids = [b["id"] for b in reply["bullets"]]
        req, pref, best = coverage(ids, items, scores, line)
        value = lambda bid: max((scores.get(it["id"], {}).get(bid, 0.0) for it in items), default=0.0)
        options = []
        for new in pool:
            if new in ids:
                continue
            header = tailor.role_of(corpus, new)
            for old in ids:
                if (new, old) in tried or old not in corpus.backers or tailor.role_of(corpus, old) != header:
                    continue
                after = [new if x == old else x for x in ids]
                r2, p2, _ = coverage(after, items, scores, line)
                if (r2 - req, p2 - pref) > (0, 0):
                    options.append(((-(r2 - req), -(p2 - pref), -value(new), value(old), new, old), new, old))
        accepted = False
        for _, new, old in sorted(options):
            tried.add((new, old))
            reason = swap_reason(new, items, scores, best, line)
            said = {"in": new, "out": old, "reason": reason}
            if old in fixed:
                skipped.append({**said, "why": f"{old} is pinned on this page and never swapped out"})
                continue
            if r2_refuses(corpus, reply, new, ai):
                skipped.append({**said, "why": "rule R2: Jobigent's entry takes no bullet for a posting that asks for no AI work"})
                continue
            candidate = {**reply, "bullets": [tagged(corpus, new) if b["id"] == old else b for b in reply["bullets"]]}
            if broke := [f for f in rule_failures(corpus, candidate, posting) if f["message"] not in base_rules]:
                skipped.append({**said, "why": broke[0]["message"]})
                continue
            if broke := [f for f in page_failures(corpus, candidate, compile_page(tailor.render(corpus, candidate)))
                         if f["message"] not in base_page]:
                failed_compiles += 1
                skipped.append({**said, "why": f"the compiled page: {broke[0]['message']}"})
                if failed_compiles >= MAX_TRIES:
                    break
                continue
            reply = candidate
            swaps.append(said)
            accepted = True
            break
        if not accepted:
            break
    ids = [b["id"] for b in reply["bullets"]]
    req, pref, best = coverage(ids, items, scores, line)
    return {"reply": reply, "swaps": swaps, "skipped": skipped, "failures": sorted(base_rules | base_page),
            "covered": {"required": req, "preferred": pref, "items": {rid: {"bullet": b, "shows": p} for rid, (b, p) in best.items()}}}


def compiler(corpus: tailor.Corpus, folder: Path) -> Callable[[str], tailor.Compiled]:
    """A compile of a .tex in its own numbered folder under `folder`, beside today's two files it reads, as a rebuild
    compiles (refresh.build)."""
    count, stem = [0], tailor.file_name()            # a profile with no name stops here (issue 2573)

    def compile_page(tex: str) -> tailor.Compiled:
        count[0] += 1
        here = folder / str(count[0])
        shutil.rmtree(here, ignore_errors=True)
        here.mkdir(parents=True)
        for name in ("resume-common.sty", "bullets.tex"):
            shutil.copyfile(corpus.latex / name, here / name)
        path = here / f"{stem}.tex"
        path.write_text(tex, encoding="utf-8")
        return tailor.compile_latex(path)
    return compile_page


def page_text(corpus: tailor.Corpus, tex: str, pdf_path: Path) -> dict:
    """A compiled page's text in the shape pairs.json gives a page: {summary, sections: [{name, entries: [{title, dates,
    sub, bullets: [{id, text}]}], lines}]}, read from the PDF as printed (review_checks.items_of), a bullet's ID where its
    words are one bank bullet's."""
    fields = {"resume_text": review_inputs.pdf_text(str(pdf_path), layout=True), "skim_view": review_inputs.skim_view(tex, corpus.bank_src, corpus.bank)}
    items = review_checks.items_of(fields, review_inputs.page_bullets(tex, corpus.bank_src, corpus.bank))
    summary, sections = [], []
    for item in items:
        body = item["body"]
        if item["kind"] == "summary":
            summary.append(review_checks.flat(body))
            continue
        if item["kind"] in ("header", "other") or not item["section"]:
            continue
        if not sections or sections[-1]["key"] != item["section"]:
            sections.append({"key": item["section"], "name": item["section"].title(), "entries": [], "lines": []})
        section = sections[-1]
        if item["kind"] == "heading":
            first, *rest = [line for line in body.split("\n") if line.strip()] or [""]
            span = review_checks.SPAN.search(first)
            section["entries"].append({"title": review_checks.flat(first[:span.start()] if span else first), "dates": review_checks.flat(span[0]) if span else "",
                                       "sub": review_checks.flat(" ".join(rest)), "bullets": []})
        elif item["kind"] == "bullet":
            text = review_checks.flat(body.strip().removeprefix(review_checks.BULLET_MARK))
            if not section["entries"]:
                section["entries"].append({"title": "", "dates": "", "sub": "", "bullets": []})
            section["entries"][-1]["bullets"].append({"id": item.get("id"), "text": text})
        else:
            section["lines"] += [review_checks.flat(line) for line in body.split("\n") if line.strip()]
    return {"summary": " ".join(summary), "sections": [{k: v for k, v in s.items() if k != "key"} for s in sections]}


def opus_rows(conn: sqlite3.Connection) -> list[dict]:
    """The unsent pages (refresh.unsent_pages) the Opus plan built: a reply with a plan behind them, tailored on Opus."""
    out = []
    for row in refresh.unsent_pages(conn):
        app = db.get(conn, "application", row["id"])
        kept = tailor.page_reply(conn, row["posting_id"], row["resume_path"])
        if kept and "plan" in kept and "opus" in (app["tailor_model"] or "").lower():
            out.append(row)
    return out


def asked_items(posting: dict) -> list[dict]:
    """The posting's requirement list, required and preferred items, each {id, text, section}, by its stored ID or its place."""
    return [{"id": it.get("id") or f"R{n}", "text": review_score.item_text(it), "section": it["section"]}
            for n, it in enumerate(posting.get("requirement_list") or [], 1) if it.get("section") in ("required", "preferred")]


def blind_files(chosen: list[dict], rng: random.Random) -> tuple[list[dict], dict]:
    """(select-blind.json, select-blind-key.json): each posting's two pages under "first" and "second" in random order,
    with its posting and requirement list as pairs.json gives them and nothing that says which page is which; the key,
    by posting, which is which, the swaps and their reasons, and the skipped swaps."""
    blind, key = [], {}
    for c in chosen:
        order = ["jev", "opus"]
        rng.shuffle(order)
        p = c["posting"]
        blind.append({"id": str(p["id"]), "posting": {"id": p["id"], "company": c["company"], "title": p["title"], "url": p.get("url"),
                                                     "requirements": c["items"]},
                      **{name: c["pages"][which] for name, which in zip(NAMES, order)}})
        key[str(p["id"])] = {**dict(zip(NAMES, order)), "variant": c["variant"], "swaps": c["built"]["swaps"],
                             "skipped": c["built"]["skipped"], "covered": c["built"]["covered"], "version_failures": c["built"]["failures"],
                             "opus_rebuild": c["rebuild_swaps"]}
    return blind, key


@bench.keeps_replies
def pages_run(*, label: str | None, path: str | Path | None, postings: int = POSTINGS, root: Path = SELECT_DIR,
              model: str = MODEL, cap: float = CAP, yes: bool = False, out: TextIO, corpus: tailor.Corpus | None = None,
              pages_root: Path | None = None, blind_path: Path = BLIND, key_path: Path = BLIND_KEY,
              rng: random.Random | None = None, first_run_all: bool = False) -> int:
    """cli bench-select pages (issue 343): for the first --postings postings with an unsent page the Opus plan built and
    a page today's bank rebuilds, Jev scores every requirement against every bullet of today's bank, and Python builds
    the second page from the version's bullets (build_page); both pages' text go to out/select-blind.json under random
    names, the key apart. The database is a .backup copy, read read-only; the estimate prints first, nothing is sent
    above --cap or without --yes."""
    pol = llm.policy()
    if path is None:
        print("--db PATH is needed: a copy made with sqlite3 .backup, whose unsent pages are read", file=out)
        return 1
    if refused := bench._place_refusal(path) or refusal(pol, model, cap):
        print(refused, file=out)
        return 1
    if postings < 1:
        print("--postings must be 1 or more", file=out)
        return 1
    if (folder := start(root, label, out)) is None:
        return 1
    if (src := bench._source(path, out)) is None:
        return 1
    corpus = corpus or tailor.Corpus()
    work = folder / "work"
    chosen, left = [], []
    try:
        for row in opus_rows(src):
            if len(chosen) >= postings:
                break
            said, page = refresh.rebuilt_tex(src, corpus, row, root=pages_root)
            if page is None:
                left.append({"posting_id": row["posting_id"], "why": said.why})
                continue
            posting, items = page.posting, asked_items(page.posting)
            variant = posting["variant"] if posting["variant"] in corpus.exemplars else page.reply["variant"]
            if not items:
                left.append({"posting_id": row["posting_id"], "why": "no requirement list"})
                continue
            compiled = compiler(corpus, work / f"posting-{posting['id']}" / "opus")(page.tex)
            if failures := refresh.checks(corpus, page.reply, compiled, domain=refresh.domain_of(posting)):
                left.append({"posting_id": row["posting_id"], "why": f"its Opus page fails today's checks: {refresh.first_failure(failures)}"})
                continue
            chosen.append({"posting": posting, "company": row["company"], "variant": variant, "items": items,
                           "opus": {"tex": page.tex, "pdf": compiled.pdf}, "rebuild_swaps": said.swaps})
    finally:
        src.close()
    for x in left:
        print(f"  left: posting {x['posting_id']}: {x['why']}", file=out)
    if not chosen:
        print("no posting with an unsent Opus plan page that today's bank rebuilds: nothing to compare", file=out)
        shutil.rmtree(folder, ignore_errors=True)
        return 1
    chosen, first = bench.first_run(chosen, [PROMPT], path=path, root=root, everything=first_run_all, out=out,
                                    name=lambda c: f"posting {c['posting']['id']} ({c['company']})")
    bank = {bid: corpus.bank[bid][1] for bid in printable(corpus)}
    requests = [r for c in chosen for it in c["items"]
                for r in requests_for(state_of(it["text"], it["section"], c["posting"]["title"], c["company"]), bank,
                                      posting=c["posting"]["id"], item=it["id"])]
    guess = estimate(requests, pol, model)
    say_estimate("pages", requests, guess, model, out)
    bench.print_first(first, out)
    print(f"  {len(chosen)} postings, {sum(len(c['items']) for c in chosen)} requirements against {len(bank)} bank bullets", file=out)
    if not gate(guess, cap, yes, out):
        shutil.rmtree(folder, ignore_errors=True)
        return 1 if guess["expected"]["dollars"] > cap else 0
    limit = min(cap, bench.at_most(guess))
    run = {"kind": "select-pages", "label": label, "at_most": limit, "cap": cap, "config": {"model": model, "cover": COVER},
           "prompt_hashes": bench._prompt_hashes(PROMPT), "calls": [], "left": list(left), "first_run": first}
    scratch = bench.scratch_db(folder)
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        run["calls"], stop = bench.decide_run(PROMPT, scratch, model, requests, limit, lambda done: bench._write_run(folder, {**run, "calls": done}))
    finally:
        scratch.close()
    run["spent"] = spent(folder)
    if stop:
        run["stopped"] = stop
    answers = merged(run["calls"], lambda e: (e["posting"], e["item"]))
    done = []
    for c in chosen:
        got = {it["id"]: answers.get((c["posting"]["id"], it["id"])) for it in c["items"]}
        if any(a is None or set(a) != set(bank) for a in got.values()):
            run["left"].append({"posting_id": c["posting"]["id"], "why": "Jev's scores are incomplete: a call failed or the run stopped"})
            continue
        scores = {rid: {bid: shows(a) for bid, a in got[rid].items()} for rid in got}
        c["built"] = build_page(corpus, c["posting"], c["variant"], c["items"], scores,
                                compile_page=compiler(corpus, work / f"posting-{c['posting']['id']}" / "jev"))
        final = compiler(corpus, work / f"posting-{c['posting']['id']}" / "final")(tailor.render(corpus, c["built"]["reply"]))
        c["pages"] = {"jev": page_text(corpus, final.pdf.with_suffix(".tex").read_text(encoding="utf-8"), final.pdf),
                      "opus": page_text(corpus, c["opus"]["tex"], c["opus"]["pdf"])}
        done.append(c)
        print(f"  {c['company']} | {c['posting']['title']} | version {c['variant']} | "
              + ("; ".join(f"{s['in']} for {s['out']}: {s['reason']}" for s in c["built"]["swaps"]) or "no swap"), file=out)
    run["postings"] = [{"posting_id": c["posting"]["id"], "variant": c["variant"], "swaps": c["built"]["swaps"], "skipped": c["built"]["skipped"],
                        "covered": c["built"]["covered"], "scores": {it["id"]: {bid: shows(a) for bid, a in answers[(c["posting"]["id"], it["id"])].items()}
                                                                     for it in c["items"]}} for c in done]
    bench._write_run(folder, run, final=True)
    shutil.rmtree(work, ignore_errors=True)
    for x in run["left"][len(left):]:
        print(f"  left: posting {x['posting_id']}: {x['why']}", file=out)
    if done:
        blind, key = blind_files(done, rng or random.SystemRandom())
        blind_path.parent.mkdir(parents=True, exist_ok=True)
        blind_path.write_text(json.dumps(blind, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        key_path.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{len(done)} pairs in {blind_path}, the key in {key_path}", file=out)
    print(f"spent ${run['spent']['dollars']:.4f}; {folder / 'run.json'}", file=out)
    if stop:
        print(f"stopped: {stop}; the pages cover what ran", file=out)
        return 1
    return 0 if done else 1


# ---------------------------------------------------------------- version: your version, reviewed, revised in code (issue 383)

VERSION_CAP = 2.0                                    # dollars: bench-select version refuses an estimate above it unless --cap says otherwise
REVIEWS = 10                                         # the typed reviews that asked for fixes the estimate's mean is taken over
VERSION_NAMES = ("version", "opus")                  # the key's names for the two pages; the blind file says first and second


def asked_review_costs(conn: sqlite3.Connection, n: int = REVIEWS) -> list[float]:
    """The cost of each of the last `n` typed reviews that asked for fixes: done review_resume jobs whose stored review is
    the typed engine's with `fixes_asked`, each its calls' cost at the price it ran at, newest first."""
    out = []
    for row in conn.execute("SELECT id, result FROM job WHERE kind = 'review_resume' AND state = 'done' ORDER BY id DESC"):
        try:
            stored = (json.loads(row["result"] or "{}") or {}).get("review") or {}
        except ValueError:
            continue
        if stored.get("engine") != "typed" or not stored.get("fixes_asked"):
            continue
        out.append(conn.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call WHERE job_id = ?",
                                (row["id"],)).fetchone()[0])
        if len(out) >= n:
            break
    return out


def version_estimate(costs: list[float], postings: int) -> dict:
    """What reviewing `postings` version pages costs: each at the mean of `costs`, at most each at the dearest of them."""
    mean, top = (sum(costs) / len(costs), max(costs)) if costs else (0.0, 0.0)
    return {"reviews": len(costs), "mean": mean,
            "expected": {"calls": float(postings), "output": 0.0, "dollars": mean * postings},
            "worst": {"calls": float(postings), "output": 0.0, "dollars": top * postings}}


def version_refusal(pol: dict, cap: float) -> str | None:
    """Why a version run can't start, before anything is read or sent: a cap not above 0, a review engine that isn't the
    typed one, a line the typed review needs missing, or no key."""
    if cap <= 0:
        return "--cap must be above 0"
    if llm.review_engine(pol) != "typed":
        return "the typed review runs only with policy.review_engine typed: set it in the profile or a --policy file"
    if missing := llm.typed_entry_errors(pol):
        return "the typed review needs these lines under policy: " + ", ".join(missing)
    if llm.REPLAY_DIR is None:
        try:
            llm.check_key()
        except ValueError as e:
            return str(e)
    return None


def earlier_pages_run(root: Path, from_label: str | None) -> tuple[str | None, list[int]]:
    """(why not, None) or (None, the posting IDs of an earlier bench-select pages run, in its order)."""
    if not from_label:
        return "--from LABEL is needed: an earlier bench-select pages run, whose postings are read in its order", []
    try:
        run = json.loads((root / from_label / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"--from {from_label}: no run.json in {root / from_label}", []
    if run.get("kind") != "select-pages":
        return f"--from {from_label}: not a bench-select pages run", []
    return None, [p["posting_id"] for p in run.get("postings") or []]


def version_blind(chosen: list[dict], rng: random.Random) -> tuple[list[dict], dict]:
    """(select-blind.json, select-blind-key.json) for a version run: each posting's final page and its Opus page under
    "first" and "second" in random order, with its posting and requirement list and nothing that says which page is
    which; the key, by posting, which is which, the version, the review's score and verdict, the fixes kept and skipped,
    the projected score, whether the revised page landed, and what the version page failed."""
    blind, key = [], {}
    for c in chosen:
        order = list(VERSION_NAMES)
        rng.shuffle(order)
        p = c["posting"]
        blind.append({"id": str(p["id"]), "posting": {"id": p["id"], "company": c["company"], "title": p["title"], "url": p.get("url"),
                                                     "requirements": c["items"]},
                      **{name: c["pages"][which] for name, which in zip(NAMES, order)}})
        key[str(p["id"])] = {**dict(zip(NAMES, order)), **{k: c["row"][k] for k in ("variant", "review_score", "review_verdict",
                                                                                     "fixes_kept", "fixes_skipped", "projected",
                                                                                     "final", "version_failures")},
                             "opus_rebuild": c["rebuild_swaps"]}
    return blind, key


def version_md(label: str, from_label: str, rows: list[dict], left: list[dict], spent: float) -> str:
    """report.md of a version run: per posting, the version, the review's score and verdict, each fix kept or skipped
    with its reason, the projected score, the page that stands, and any check the version page failed."""
    fix = lambda f: f"{f['action']} {f['target'] or ''}{' for ' + f['with'] if f.get('with') and f['action'] == 'swap' else ''}" \
                    f"{' ' + f['with'] if f.get('with') and f['action'] == 'add' else ''}".replace("  ", " ").strip()
    out = [f"# bench-select {label}: your version, reviewed, revised in code", "",
           f"The postings of the pages run `{from_label}`, in its order: each version page built as the version route builds "
           "it, the typed review asked for its fixes, and the fixes code builds applied one at a time, each kept only while "
           "the page passes every check the version page passed. The revised page stands when a fix was kept and its "
           "projected score is above the review's.", ""]
    for r in rows:
        out += [f"## {r['company']} | {r['title']} (posting {r['posting_id']})", "", f"- version {r['variant']}"]
        if r["version_failures"]:
            out.append("- the version page failed: " + "; ".join(r["version_failures"]))
        if r.get("error"):
            out.append(f"- the review stopped: {r['error']}")
        if r["review_score"] is not None:
            out.append(f"- the review: {r['review_score']}, {r['review_verdict']}")
        out += [f"- kept: {fix(f)}" for f in r["fixes_kept"]]
        out += [f"- skipped: {fix(f)}: {f['why']}" for f in r["fixes_skipped"]]
        out += [f"- projected: {r['projected'] if r['projected'] is not None else 'none'}", f"- the page that stands: {r['final']}", ""]
    out += [f"- left: posting {x['posting_id']}: {x['why']}" for x in left]
    out += ["", "## Cost", "", f"${spent:.4f} at the policy's daytime price.", ""]
    return "\n".join(out)


@bench.keeps_replies
def version_run(*, label: str | None, path: str | Path | None, from_label: str | None, root: Path = SELECT_DIR,
                cap: float = VERSION_CAP, yes: bool = False, out: TextIO, corpus: tailor.Corpus | None = None,
                pages_root: Path | None = None, blind_path: Path = BLIND, key_path: Path = BLIND_KEY,
                rng: random.Random | None = None, first_run_all: bool = False) -> int:
    """cli bench-select version --from LABEL (issue 383): on the postings of an earlier pages run, in its order, each
    version page built as the version route builds it (tailor.build_version), the typed review with its fixes asked
    (review.review_page, fixes_mode auto; its calls logged with no job, at the daytime price, in scratch.db), and the
    fixes applied as the version page's revise applies them (tailor.code_fixes, the revised page standing when a fix was
    kept and its projected score is above the review's); the page that stands and the posting's Opus page, rebuilt from
    today's bank as `pages` rebuilds it, go to out/select-blind.json under random names, the key apart. The estimate,
    from the mean cost of the last ten typed reviews that asked for fixes, prints first; nothing is sent above --cap or
    without --yes. The database is a .backup copy, read read-only."""
    pol = llm.policy()
    if path is None:
        print("--db PATH is needed: a copy made with sqlite3 .backup, whose postings and pages are read", file=out)
        return 1
    if refused := bench._place_refusal(path) or version_refusal(pol, cap):
        print(refused, file=out)
        return 1
    why, ids = earlier_pages_run(root, from_label)
    if why:
        print(why, file=out)
        return 1
    if not ids:
        print(f"--from {from_label}: its run built no page, so there is no posting to read", file=out)
        return 1
    if (folder := start(root, label, out)) is None:
        return 1
    ids, first = bench.first_run(ids, bench.FIRST_TYPED, path=path, root=root, everything=first_run_all, out=out,
                                 name=lambda pid: f"posting {pid}")
    if (src := bench._source(path, out)) is None:
        return 1
    try:
        costs = asked_review_costs(src)
    except sqlite3.Error as e:
        src.close()
        print(f"{path}: {e}", file=out)
        return 1
    guess = version_estimate(costs, len(ids))
    print(f"bench-select version: {len(ids)} postings of {from_label}, each version page reviewed once by the typed review with "
          "its fixes asked, then revised in code; no tailor call", file=out)
    if not costs:
        src.close()
        print(f"{path} holds no typed review that asked for fixes, so there is nothing to estimate from: nothing sent", file=out)
        return 1
    print(f"  estimate: about ${guess['expected']['dollars']:.4f} ({len(ids)} at ${guess['mean']:.4f}, the mean of the last "
          f"{guess['reviews']} typed reviews that asked for fixes), at most ${guess['worst']['dollars']:.4f}", file=out)
    bench.print_first(first, out)
    if not gate(guess, cap, yes, out):
        src.close()
        return 1 if guess["expected"]["dollars"] > cap else 0
    corpus = corpus or tailor.Corpus()
    work = folder / "work"
    latex = tailor.CONFIG / "latex"
    chosen, left = [], []
    try:
        opus = {row["posting_id"]: row for row in opus_rows(src) if row["posting_id"] in ids}
        postings = bench.bench_postings(src, ids)
        for pid in ids:
            row = opus.get(pid)
            if row is None or pid not in postings:
                left.append({"posting_id": pid, "why": "no unsent Opus plan page in the copy"})
                continue
            said, page = refresh.rebuilt_tex(src, corpus, row, root=pages_root)
            if page is None:
                left.append({"posting_id": pid, "why": said.why})
                continue
            compiled = compiler(corpus, work / f"posting-{pid}" / "opus")(page.tex)
            if failures := refresh.checks(corpus, page.reply, compiled, domain=refresh.domain_of(page.posting)):
                left.append({"posting_id": pid, "why": f"its Opus page fails today's checks: {refresh.first_failure(failures)}"})
                continue
            chosen.append({"posting": {**postings[pid], **{k: page.posting[k] for k in ("requirement_list",) if k in page.posting}},
                           "company": row["company"], "items": asked_items(page.posting), "opus": {"tex": page.tex, "pdf": compiled.pdf},
                           "rebuild_swaps": said.swaps})
    finally:
        src.close()
    for x in left:
        print(f"  left: posting {x['posting_id']}: {x['why']}", file=out)
    if not chosen:
        print("no posting of that run has an unsent Opus plan page today's bank rebuilds: nothing to compare", file=out)
        shutil.rmtree(folder, ignore_errors=True)
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    limit = min(cap, bench.at_most(guess))
    run = {"kind": "select-version", "label": label, "from": from_label, "source": str(path), "at_most": limit, "cap": cap,
           "estimate": guess, "postings": [], "left": list(left), "first_run": first}
    scratch = bench.scratch_db(folder)
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with contextlib.closing(db.read_only(path)) as again:
            run["bank_verdicts_read"] = bench.copy_clarity_cache(again, scratch)
        with bench.spend_capped(limit):
            for c in chosen:
                p = c["posting"]
                bench._copy_posting(scratch, {**p, "requirements": p["requirement_list"]}, route=False, listed=True)
                c["row"] = version_posting(scratch, corpus, p, latex, work / f"posting-{p['id']}")
                c["row"].update(company=c["company"], title=p["title"])
                stop = bench._stop_reason(c["row"].pop("stop", None))
                final = c["row"].pop("final_page", None)
                if final is not None:
                    c["pages"] = {"version": page_text(corpus, final.pdf.with_suffix(".tex").read_text(encoding="utf-8"), final.pdf),
                                  "opus": page_text(corpus, c["opus"]["tex"], c["opus"]["pdf"])}
                run["postings"].append(c["row"])
                bench._write_run(folder, run)
                r = c["row"]
                print(f"  {c['company']} | {p['title']} | version {r['variant']} | "
                      + (f"failed: {r['version_failures'][0]}" if r["version_failures"] else
                         f"review {r['review_score']} {r['review_verdict']}, {len(r['fixes_kept'])} kept, {len(r['fixes_skipped'])} skipped, "
                         f"projected {r['projected']}, {r['final']} stands" if r["review_score"] is not None else f"stopped: {r.get('error')}"),
                      file=out)
                if stop:
                    break
    finally:
        scratch.close()
    run["spent"] = spent(folder)
    if stop:
        run["stopped"] = stop
    bench._write_run(folder, run, final=True)
    (folder / "report.md").write_text(version_md(label, from_label, run["postings"], run["left"], run["spent"]["dollars"]), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    done = [c for c in chosen if "pages" in c]
    if done:
        blind, key = version_blind(done, rng or random.SystemRandom())
        blind_path.parent.mkdir(parents=True, exist_ok=True)
        blind_path.write_text(json.dumps(blind, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        key_path.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{len(done)} pairs in {blind_path}, the key in {key_path}", file=out)
    print(f"spent ${run['spent']['dollars']:.4f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0 if done else 1


def version_posting(scratch: sqlite3.Connection, corpus: tailor.Corpus, posting: dict, latex: Path, folder: Path) -> dict:
    """One posting of a version run: its version page built (tailor.build_version), the typed review with its fixes
    asked, against the scratch database, and the fixes applied (tailor.code_fixes). Its report row, with `final_page`,
    the compile of the page that stands (None when the version page failed or the review stopped), and `stop`, a
    review's stop reason."""
    run = tailor.CodeRun(corpus, posting, compiler(corpus, folder / "pages"))
    built = tailor.build_version(run)
    row = {"posting_id": posting["id"], "variant": posting.get("variant"), "version_failures": [f["message"] for f in built.failures],
           "review_score": None, "review_verdict": None, "fixes_kept": [], "fixes_skipped": [], "projected": None,
           "final": None, "final_page": None}
    if built.failures:
        return row
    try:
        read = review.review_page(posting_id=posting["id"], letter=posting["variant"], tex_path=built.compiled.pdf.with_suffix(".tex"),
                                  pdf_path=built.compiled.pdf, jd=posting.get("jd_text") or "", latex=latex, conn=scratch,
                                  job_id=None, plan=False, fixes_mode=review.VERSION_FIXES)
    except Exception as e:                           # recorded, and the run goes on unless it was the cap or the connection
        return {**row, "error": bench.error_said(scratch, e), "stop": getattr(e, "reason", None)}
    row.update(review_score=read.score, review_verdict=read.verdict, final="version", final_page=built.compiled)
    if read.verdict == "send":
        return row
    usable = tailor.fixes_of(corpus, built.reply, read)[0]
    fixes = [f for f in usable if f["action"] in tailor.STRUCTURAL]
    words = [{**tailor.fix_said(f), "why": tailor.WORDS_ONLY} for f in usable if f["action"] not in tailor.STRUCTURAL]
    got = tailor.code_fixes(run, posting, built.reply, read, fixes) if fixes else \
        {"kept": [], "skipped": [], "projected": None, "page": None}
    row.update(fixes_kept=got["kept"], fixes_skipped=got["skipped"] + words, projected=got["projected"])
    if got["kept"] and got["projected"] is not None and got["projected"] > read.score:
        row.update(final="revised", final_page=got["page"][3])
    return row
