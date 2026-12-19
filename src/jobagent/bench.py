"""
The benchmark: the tailor loop and the recruiter review on chosen models and
efforts, side by side. Implements docs/architecture.md §2.6 (The benchmark).

In the spirit of cli compare (§2.4): the database it reads, named by --db and never
either checkout's own file, is opened read-only, read in one pass and closed before the
first call. It refuses to run from a checkout on main. Each run has its own folder,
out/bench/<label>/, with its own scratch database, pages and run.json, and the day's
ceiling is skipped through llm.OVERLAY, which also carries the models and efforts,
so no agent passes a model. A real posting's page and rows are never touched: the
posting is copied into the scratch database under its own id. It estimates and asks
before it sends anything. Only you run it; tests use recordings.
"""

import contextlib
import datetime as dt
import functools
import hashlib
import json
import math
import random
import re
import shutil
import sqlite3
import string
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, TextIO

from jobagent import db, jobs, llm, mindset, roles, worker, writer
from jobagent.agents import extract, review, tailor, tailor_facts, triage
from jobagent.verify import ledger, page_read, requirement_eval, review_calibration, review_checks, review_inputs, review_score, review_suite
from jobagent.verify import pdf, review_typed

BENCH_DIR = db.ROOT / "out" / "bench"
SUITE = db.ROOT / "tests" / "fixtures" / "review" / "suite" / "suite.json"   # the review's fixed suite (§2.6, Calibration)
ENGINES = ("v1", "v2")                               # the review engines review-suite runs (build 7.3)
V2_OUT = 600                                         # a v2 call's expected output with no past calls: closed answers and a line each
MIN_SOURCE_VERSION = 8                               # a source this old has every column read here (§2.6)
CHARS_PER_TOKEN = 3                                  # the estimate's input count: an over-estimate for English
HISTORY_ROWS = 50                                    # the latest calls an expected output averages
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
READERS = ("entailment_judge", "rewrite_judge", "page_read", "page_read_judge")   # what a tailor pass calls besides itself (§2.6)
CHECK_CHARS, TITLE_CHARS, ERROR_CHARS = 70, 32, 48   # where a check's name, a title and a failed page's error are cut (§2.6)
MAIN = "main"                                        # live's branch: no bench runs from a checkout on it (§2.6)
POSTING_COLUMNS = ("id", "company_id", "url", "title", "location", "source", "jd_text", "variant", "state", "triage_verdict")


@contextlib.contextmanager
def tailor_out(folder: Path):
    """tailor.py's output folder, for this run only: nothing lands in the real out/."""
    previous, tailor.OUT = tailor.OUT, Path(folder)
    try:
        yield
    finally:
        tailor.OUT = previous


def checkouts() -> list[tuple[Path, str | None]]:
    """Every checkout of this repository, (its folder, its branch or None), from git (§2.6)."""
    listed = subprocess.run(["git", "-C", str(db.ROOT), "worktree", "list", "--porcelain"], capture_output=True, text=True, check=True, timeout=30).stdout
    found = []
    for block in listed.strip().split("\n\n"):
        lines = dict(line.partition(" ")[::2] for line in block.splitlines())
        found.append((Path(lines["worktree"]), lines["branch"].removeprefix("refs/heads/") if "branch" in lines else None))
    return found


def _same_file(a: Path, b: str | Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:                                  # one doesn't exist: compare where they'd be
        return a.resolve() == Path(b).resolve()


def _place_refusal(path: str | Path) -> str | None:
    """Why this checkout can't run a benchmark on this database: a checkout on main, or either
    checkout's own database, which a copy made with sqlite3 .backup stands in for (§2.6)."""
    try:
        found = checkouts()
    except (OSError, subprocess.SubprocessError, KeyError) as e:     # unknown is no: live's out/ may be this one
        return f"can't tell which checkout this is: {e}"
    for folder, branch in found:
        if branch == MAIN and folder.resolve() == db.ROOT.resolve():
            return f"{folder} is on {MAIN}: the bench runs only from a development checkout"
        if _same_file(folder / "data" / "pipeline.db", path):
            return f"{path} is {folder}'s own database: pass a copy made with sqlite3 .backup"
    return None


def _refusal(pol: dict, label: str, root: Path, pairs: list[tuple[str | None, str | None]], path: str | Path,
             existing: bool = False) -> str | None:
    """Why a run can't start, before anything is read: where it is and what it would read,
    a bad label, one already used, a bad model or effort (§2.6). `existing`, a resume's own label, which must be used."""
    if refused := _place_refusal(path):
        return refused
    if not LABEL.fullmatch(label):
        return f"label {label!r}: letters, digits, dots, dashes and underscores only"
    if (root / label).exists() != existing:
        return (f"{root / label} does not exist: nothing to resume" if existing
                else f"{root / label} already exists: choose another label")
    for model, effort in pairs:
        if model is not None:
            try:
                llm.price(pol, model)
            except KeyError as e:
                return e.args[0]
        if effort is not None and effort not in llm.EFFORTS:
            return f"effort {effort!r} is none of {', '.join(llm.EFFORTS)}"
    if llm.REPLAY_DIR is None:
        try:
            llm.check_key()
        except ValueError as e:
            return str(e)
    return None


def _source(path: str | Path, out: TextIO) -> sqlite3.Connection | None:
    """The read-only source, at or below the code's version and no older than
    MIN_SOURCE_VERSION, or None after printing why not. Older is fine, unlike
    compare: only stable columns are read, so you can bench against live before deploying."""
    if not Path(path).is_file():
        print(f"no database at {path}", file=out)
        return None
    src = db.read_only(path)
    version = src.execute("PRAGMA user_version").fetchone()[0]
    if not MIN_SOURCE_VERSION <= version <= len(db.MIGRATIONS):
        src.close()
        print(f"{path}: user_version {version}, and this code reads {MIN_SOURCE_VERSION} to {len(db.MIGRATIONS)}", file=out)
        return None
    return src


def _usage(conn: sqlite3.Connection, prompt: str) -> dict:
    """A prompt's latest calls made for a job: their mean output, or nothing."""
    rows = conn.execute("""SELECT tokens_out FROM llm_call WHERE prompt = ? AND job_id IS NOT NULL AND tokens_out IS NOT NULL
                           ORDER BY id DESC LIMIT ?""", (prompt, HISTORY_ROWS)).fetchall()
    return {"tokens_out": sum(r[0] or 0 for r in rows) / len(rows)} if rows else {}


def _per_tailor_call(conn: sqlite3.Connection) -> dict:
    """How many calls of each reader past jobs made per tailor_resume call, or nothing with no tailor call."""
    counts = dict(conn.execute("SELECT prompt, count(*) FROM llm_call WHERE job_id IS NOT NULL GROUP BY prompt").fetchall())
    tailored = counts.get("tailor_resume")
    return {p: counts.get(p, 0) / tailored for p in READERS} if tailored else {}


def _mean_passes(conn: sqlite3.Connection) -> float | None:
    found = [r[0] for r in conn.execute("""SELECT json_extract(result, '$.passes') FROM job WHERE kind = 'tailor_resume'
                                           AND state = 'done' AND json_extract(result, '$.passes') IS NOT NULL""")]
    return sum(found) / len(found) if found else None


def history(path: str | Path, src: sqlite3.Connection) -> dict:
    """What past calls say: from the source, then from this worktree's own database (§2.6)."""
    sources, opened = [src], None
    if Path(db.DEFAULT_PATH).is_file() and Path(db.DEFAULT_PATH).resolve() != Path(path).resolve():
        opened = db.read_only(db.DEFAULT_PATH)
        sources.append(opened)
    out = {"tailor_resume": {}, **{p: {} for p in READERS}, "recruiter_review": {}, "passes": None, "per_tailor_call": {}}
    try:
        for conn in sources:
            for prompt in ("tailor_resume", *READERS, "recruiter_review"):
                out[prompt] = out[prompt] or _usage(conn, prompt)
            out["passes"] = out["passes"] or _mean_passes(conn)
            out["per_tailor_call"] = out["per_tailor_call"] or _per_tailor_call(conn)
    finally:
        if opened:
            opened.close()
    return out


def _tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def reader_calls(corpus: tailor.Corpus) -> dict:
    """The most calls of each reader one tailor pass makes, as the tailor makes them: a judge on the summary and one per
    sentence for a waiver, one before-and-after judge with rewrites on, and a reader and a judge on the page unless page_read is skip (§2.6)."""
    sentences = max((len(ledger.SENTENCES.split(ledger.plain(e["summary"]))) for e in corpus.exemplars.values()), default=0)
    read = 0 if llm.policy()["page_read"] == "skip" else 1
    return {"entailment_judge": 1 + sentences, "rewrite_judge": 1 if tailor.rewrites_enabled() else 0, "page_read": read, "page_read_judge": read}


def reader_input(corpus: tailor.Corpus) -> dict:
    """The tokens of each reader's longest prompt: every page project's facts and the longest
    summary for the judge, every bullet of the longest exemplar rewritten for the before-and-after judge,
    and the longest page for the page read (§2.6)."""
    longest = max((text for _, text in corpus.bank.values()), key=len, default="")
    summary = max((ledger.plain(e["summary"]) for e in corpus.exemplars.values()), key=len, default="")
    most = max((sum(len(ids) for _, ids in e["roles"]) for e in corpus.exemplars.values()), default=0)
    fields = {"entailment_judge": {"project_facts": tailor.facts_block(corpus, corpus.page_projects(), summary=True),
                                   "text": summary, "restatement": "none"},
              "rewrite_judge": {"rewrites": tailor.facts_block(corpus, corpus.page_projects()) + longest * (2 * most)},
              "page_read": {"page": max((page_read.page_view(e["src"], corpus.bank_src, corpus.bank)[0] for e in corpus.exemplars.values()), key=len, default="")},
              "page_read_judge": {"facts": tailor.facts_block(corpus, corpus.page_projects(), summary=True),
                                  "takeaways": longest * (review_inputs.TAKEAWAYS * 4)}}   # the summary's and three roles' takeaways, none longer than a bullet
    return {p: _tokens("".join(llm.fill(llm.load(p)[1], fields[p]))) for p in READERS}


PLAN_ITEMS = 8                                       # the requirements a plan lists, expected: the reply's extra length (Nov 10)


def plan_reply_tokens() -> int:
    """What the plan adds to a tailor reply, sized from tailor_plan.md's reply template, not from past replies without a
    plan (the check of c680a21): PLAN_ITEMS plan entries at the template entry's length, the order and its reason."""
    body = llm.load(tailor.PLAN_PROMPT)[1]
    entry = re.search(r'"plan": \[\n(.*?)\n  \]', body, re.S)[1]
    order = re.findall(r'^  "order(?:_reason)?": .*$', body, re.M)
    return PLAN_ITEMS * _tokens(entry) + sum(_tokens(line) for line in order)


def estimate_tailor(cases: list[dict], pol: dict, model: str, judge_model: str, seen: dict, corpus: tailor.Corpus,
                    prompt: str = "tailor_resume") -> dict:
    """What a bench-tailor run would send and cost (§2.6). One write of the fixed part at its
    cache_ttl rate, then reads; each pass's plain part; from pass 2 on the revision, the last reply,
    at the pass's output; each pass's reader calls. Expected at the mean passes,
    output and reader calls of past jobs, worst at every pass, max_tokens and reader_calls. Past calls
    don't tell efforts apart, so high and medium on one model estimate the same. With `prompt` tailor_plan, its own
    prompt and lines, and a reply the plan's template longer than past tailor_resume replies (the check of c680a21)."""
    prices = llm.price(pol, model)
    models = {"entailment_judge": judge_model, **{p: llm.knob(pol, "models", p) for p in READERS if p != "entailment_judge"}}
    rates = {p: llm.price(pol, models[p]) for p in READERS}
    ceilings = {"tailor_resume": llm.knob(pol, "max_tokens", prompt), **{p: llm.knob(pol, "max_tokens", p) for p in READERS}}
    _, body = llm.load(prompt)
    parts = [llm.fill(body, case) for case in cases]
    fixed = _tokens(parts[0][0]) if parts else 0
    plain = sum(_tokens(p[1]) for p in parts)
    write = prices["input"] * llm.CACHE_1H_FACTOR if pol["cache_ttl"].get(prompt) == "1h" else prices["cache_write"]
    most = pol["tailor_passes"]
    mean = min(seen.get("passes") or most, most)
    usual = {p: min(seen[p].get("tokens_out", ceilings[p] / 4), ceilings[p]) for p in ceilings}
    if prompt == tailor.PLAN_PROMPT:                 # the plan's entries, the order and its reason, on top of a past reply
        usual["tailor_resume"] = min(usual["tailor_resume"] + plan_reply_tokens(), ceilings["tailor_resume"])
    worst_calls, inputs = reader_calls(corpus), reader_input(corpus)
    usual_calls = {p: min(seen["per_tailor_call"].get(p, worst_calls[p]), worst_calls[p]) for p in READERS}
    if worst_calls["rewrite_judge"] and not usual_calls["rewrite_judge"]:   # past jobs ran with rewrites off: one a pass (Nov 10)
        usual_calls["rewrite_judge"] = worst_calls["rewrite_judge"]

    def priced(passes: float, out: dict, readers: dict) -> dict:
        calls = len(cases) * passes
        revision = len(cases) * max(passes - 1, 0) * out["tailor_resume"]
        dollars = (fixed * write + max(calls - 1, 0) * fixed * prices["cache_read"] + (passes * plain + revision) * prices["input"]
                   + calls * out["tailor_resume"] * prices["output"]
                   + calls * sum(readers[p] * (inputs[p] * rates[p]["input"] + out[p] * rates[p]["output"]) for p in READERS)) / 1_000_000
        return {"calls": calls * (1 + sum(readers.values())),
                "output": calls * (out["tailor_resume"] + sum(readers[p] * out[p] for p in READERS)), "dollars": dollars}

    return {"fixed": fixed, "plain": plain, "mean_passes": mean, "expected": priced(mean, usual, usual_calls),
            "worst": priced(most, ceilings, worst_calls)}


FACTS_REPLY_SHARE = 0.5                             # a facts reply's expected share of max_tokens, with no past calls: the first
                                                     # A/B run's 15 replies averaged 8,135 of 16,000, thinking included (Nov 9)
FACTS_BULLETS = (16, 24)                             # written bullets a facts page judges: expected, and at most (§2.6, The facts mode)


def facts_judge_input(corpus: tailor.Corpus) -> tuple[int, int]:
    """The tokens of the facts mode's longest judge prompts: a bullet's, its project's facts whole and the longest bank
    bullet; the summary's, every page project's facts and the longest exemplar summary (§2.6, The facts mode)."""
    _, body = llm.load("entailment_judge")
    longest = max((text for _, text in corpus.bank.values()), key=len, default="")
    bullet = max((_tokens("".join(llm.fill(body, {"project_facts": tailor.facts_block(corpus, [p]), "text": longest, "restatement": "none"})))
                  for p in corpus.page_projects()), default=0)
    summary = max((ledger.plain(e["summary"]) for e in corpus.exemplars.values()), key=len, default="")
    whole = _tokens("".join(llm.fill(body, {"project_facts": tailor.facts_block(corpus, corpus.page_projects(), summary=True),
                                             "text": summary, "restatement": "none"})))
    return bullet, whole


def review_page_estimate(pol: dict, page_tokens: int, jd_tokens: int, seen: dict) -> dict:
    """One typed review of a bench page, before the page exists: each call it makes at the page and the posting's
    length, the voted ones three times; worst at every try and max_tokens, with requirement extraction's worst, since the
    scratch posting may extract its list again (§2.6, build 7.6)."""
    out = {}
    for worst in (False, True):
        calls = dollars = output = 0.0
        for prompt in review_typed_calls():
            rates = llm.price(pol, llm.knob(pol, "models", prompt))
            ceiling = llm.knob(pol, "max_tokens", prompt)
            reply = ceiling if worst else min(seen.get(prompt, {}).get("tokens_out", V2_OUT), ceiling)
            n = (review.VOTES if prompt in TYPED_VOTED else 1) * (review.KEYED_TRIES if worst else 1)
            inp = page_tokens + jd_tokens + _tokens(llm.load(prompt)[1]) + schema_tokens(prompt)
            calls, output = calls + n, output + n * reply
            dollars += n * (inp * rates["input"] + reply * rates["output"]) / 1_000_000
        out["worst" if worst else "expected"] = {"calls": calls, "output": output, "dollars": dollars}
    return out


def review_typed_calls() -> tuple:
    return llm.TYPED_CALLS


def estimate_facts(cases: list[dict], pol: dict, model: str, judge_model: str, seen: dict, corpus: tailor.Corpus,
                   review_on: bool = False) -> dict:
    """What a facts-mode bench run would send and cost (§2.6, The facts mode): the tailor_facts prompt as estimate_tailor
    prices tailor_resume's, and the judges, one per written bullet and one on the summary. The judges run only on a
    page whose other layers passed: expected once a posting, on the pass that lands, at past judge output where there is
    any; worst on every pass (the check of 7b35b3d). Expected at the mean passes and FACTS_BULLETS[0] bullets, worst at
    every pass, FACTS_BULLETS[1] bullets and max_tokens. With `review_on`, a typed review of each page besides."""
    prices, judge = llm.price(pol, model), llm.price(pol, judge_model)
    ceiling, judge_ceiling = llm.knob(pol, "max_tokens", "tailor_facts"), llm.knob(pol, "max_tokens", "entailment_judge")
    _, body = llm.load("tailor_facts")
    parts = [llm.fill(body, case) for case in cases]
    fixed = _tokens(parts[0][0]) if parts else 0
    plain = sum(_tokens(p[1]) for p in parts)
    write = prices["input"] * llm.CACHE_1H_FACTOR if pol["cache_ttl"].get("tailor_facts") == "1h" else prices["cache_write"]
    most = pol["tailor_passes"]
    mean = min(seen.get("passes") or most, most)
    bullet_in, summary_in = facts_judge_input(corpus)
    page_tokens = max((_tokens(page_read.page_view(e["src"], corpus.bank_src, corpus.bank)[0]) for e in corpus.exemplars.values()), default=0)

    def priced(passes: float, out: int, judged: int, judge_out: int, worst: bool) -> dict:
        calls = len(cases) * passes
        judging = calls if worst else len(cases)     # the passes the judges run on: every one at worst, the landing one expected
        revision = len(cases) * max(passes - 1, 0) * out
        readers = judging * (judged * (bullet_in * judge["input"] + judge_out * judge["output"])
                             + summary_in * judge["input"] + judge_out * judge["output"])
        dollars = (fixed * write + max(calls - 1, 0) * fixed * prices["cache_read"] + (passes * plain + revision) * prices["input"]
                   + calls * out * prices["output"] + readers) / 1_000_000
        guess = {"calls": calls + judging * (1 + judged), "output": calls * out + judging * (judged + 1) * judge_out, "dollars": dollars}
        if review_on:
            for case in cases:
                one = review_page_estimate(pol, page_tokens, _tokens(case["jd"]), seen)["worst" if worst else "expected"]
                guess = {k: guess[k] + one[k] for k in guess}
        return guess

    usual = min(seen.get("tailor_facts", {}).get("tokens_out", ceiling * FACTS_REPLY_SHARE), ceiling)
    judge_usual = min(seen.get("entailment_judge", {}).get("tokens_out", judge_ceiling / 4), judge_ceiling)
    return {"fixed": fixed, "plain": plain, "mean_passes": mean,
            "expected": priced(mean, usual, FACTS_BULLETS[0], judge_usual, False),
            "worst": priced(most, ceiling, FACTS_BULLETS[1], judge_ceiling, True)}


def extracted_first(postings: list[dict], pol: dict) -> list[dict]:
    """The postings a tailor job extracts a list for before anything else (the typed engine's knockout check): with the
    typed engine and extraction on, each whose source list isn't the extractor's (the first A/B run, Nov 9)."""
    if llm.review_engine(pol) != "typed" or not llm.extraction_on(pol):
        return []
    return [p for p in postings if p.get("requirement_list_source") != "extractor" or not p.get("requirements")]


def with_extraction(guess: dict, postings: list[dict], pol: dict) -> dict:
    """The estimate with the extraction those postings will pay for, which the bank run of Nov 9 spent ($0.60 of $2.33)
    and the estimate left out."""
    if not (todo := extracted_first(postings, pol)):
        return {**guess, "extracted": 0}
    extra = estimate_extract([p["jd_text"] for p in todo], pol)
    return {**guess, "extracted": len(todo), **{k: {f: guess[k][f] + extra[k][f] for f in ("calls", "output", "dollars")}
                                               for k in ("expected", "worst")}}


def facts_cases(postings: list[dict], corpus: tailor.Corpus) -> list[dict]:
    """The tailor_facts prompt's fields for each posting, its list as the scratch copy holds it (§2.6, The facts mode)."""
    fixed = tailor_facts.prompt_fields(corpus)
    out = []
    for p in postings:
        listed = {**p, "requirement_list": p.get("requirements") or []}
        out.append({**fixed, **tailor_facts.posting_fields(corpus, listed, p["company"])})
    return out


def facts_page_file(folder: Path, conn: sqlite3.Connection, outcome: dict) -> Path:
    """What one facts-mode posting left, beside its PDF and .tex: the order and its reason, the bullets with their facts,
    and every layer's result, landed or parked (§2.6, The facts mode)."""
    job = db.get(conn, "job", outcome["job_id"])
    result = job["result"] or {}
    detail = result.get("detail") or {}
    reply = result.get("last_reply") or detail.get("last_reply") or {}
    layers = result.get("layers") or detail.get("passes") or []
    work = Path(folder) / "work" / f"job-{outcome['job_id']}"
    page = {"posting_id": outcome["posting_id"], "title": outcome["title"], "outcome": outcome["outcome"], "reason": outcome["reason"],
            "pdf": outcome.get("pdf"), "tex": result.get("tex_path") or (str(sorted(work.glob("*.tex"))[-1]) if work.is_dir() and any(work.glob("*.tex")) else None),
            "order": reply.get("order"), "order_reason": reply.get("order_reason"),
            "bullets": result.get("bullets") or (layers[-1].get("bullets") if layers else []), "summary": reply.get("summary"),
            "skills": reply.get("skills"), "phrases": reply.get("phrases"), "review_score": result.get("review_score"),
            "review_verdict": result.get("review_verdict"), "layers": layers}
    (Path(folder) / "pages").mkdir(exist_ok=True)
    path = Path(folder) / "pages" / f"posting-{outcome['posting_id']}.json"
    path.write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


REPLY_MODELS = {"recruiter_review": lambda: review.ReviewReply, "posting_requirements": lambda: review.PostingRequirementsReply,
                "review_requirements": lambda: review.StatusReply, "review_soft": lambda: review.SoftReply, "review_traits": lambda: review.YesNoReply,
                "review_consistency": lambda: review.PairsReply, "review_fixes": lambda: review.FixesReply,
                **{p: (lambda: review.YesNoReply) for p in review.ITEM_PROMPTS},
                "item_outcome": lambda: review.QuotedReply, "item_ownership": lambda: review.QuotedReply,
                "requirement_lines": lambda: extract.LinesReply, "requirement_lines_check": lambda: extract.CheckReply,
                "requirement_items": lambda: extract.ItemsReply, "requirement_core_check": lambda: extract.CoreReply,
                "requirement_split": lambda: extract.SplitReply}


def schema_tokens(prompt: str) -> int:
    """The input a prompt's sent schema adds to each call, 0 for a prompt sent with none (§3)."""
    return _tokens(json.dumps(llm.output_schema(REPLY_MODELS[prompt]()))) if prompt in llm.STRUCTURED else 0


# The typed review's reply models (§2.6, The review, typed): its answers reason before they answer, so nothing is left out
# and its calls send the full wording and schema whatever policy.brief says (#133; issue 1135).
TYPED_REPLY_MODELS = {"review_requirements": lambda: review.TypedReply, "review_soft": lambda: review.SoftReply,
                      "review_consistency": lambda: review.TypedPairsReply, "item_clear": lambda: review.TypedYesNoReply,
                      "review_fixes": lambda: review.FixesReply}


def _sent_model(name: str, replies: dict):
    """The reply model a prompt's calls are validated against in this run, brief when its brief wording is sent (#133)."""
    model = replies[name]()
    return llm.brief_model(model) if llm.brief_on(name, model) else model


def schema_hashes(*names: str, replies: dict = REPLY_MODELS) -> dict:
    """Each prompt's sent schema hash, None for one sent with none, as run.json gives them beside prompt_hashes (§2.6, §3):
    the brief schema's when the call sends it (issue 1135), `replies` the run's reply models (TYPED_REPLY_MODELS for the
    typed review)."""
    return {name: llm.schema_hash(llm.output_schema(_sent_model(name, replies))) if name in llm.HASHED else None
            for name in names}


def thinking_refusal(pol: dict, prompt: str, model: str | None, effort: str | None) -> str | None:
    """Why a benchmark can't send `prompt` on this model and effort, the overlay applied: a pinned thinking mode is
    checked only on the policy's own model for the prompt, and between_tools only on Sonnet 5.5 (llm.BETWEEN_TOOLS_MODELS)
    and only at effort high or below (§3, §7)."""
    thinking = (pol.get("thinking") or {}).get(prompt)
    if not thinking:
        return None
    own = llm.knob(pol, "models", prompt)
    if model is not None and model != own:
        return f"{prompt} pins thinking {thinking}, which is checked on {own} alone: model {model} is refused"
    if thinking == "between_tools" and own not in llm.BETWEEN_TOOLS_MODELS:
        return (f"{prompt} pins between_tools, which runs only on {', '.join(llm.BETWEEN_TOOLS_MODELS)}, "
                f"and {prompt} runs on {own}: it is refused")
    effort = effort or (pol.get("effort") or {}).get(prompt)
    if thinking == "between_tools" and effort not in llm.BETWEEN_TOOLS_EFFORTS:
        return f"{prompt} pins between_tools, which the API takes only at effort {', '.join(llm.BETWEEN_TOOLS_EFFORTS)}: effort {effort or 'unset'} is refused"
    return None


def estimate_review(fields: list[dict], pol: dict, model: str, repeat: int, seen: dict, unlisted: list[str] = ()) -> dict:
    """What a bench-review run would send and cost (§2.6): every filled prompt at the plain
    input price, the review having no cache mark; output at the mean of past calls, worst at max_tokens.
    `unlisted` holds the text of each posting with no list, which costs one posting_requirements call,
    on its own model, at a quarter of max_tokens, worst at max_tokens; a field still unfilled reads as its posting."""
    prices, ceiling = llm.price(pol, model), llm.knob(pol, "max_tokens", "recruiter_review")
    _, body = llm.load("recruiter_review")
    tokens_in = sum(_tokens("".join(llm.fill(body, {**f, "requirements": f.get("requirements") or f["jd"]}))) + schema_tokens("recruiter_review")
                    for f in fields)
    calls = len(fields) * repeat
    mean = min(seen["recruiter_review"].get("tokens_out", ceiling / 4), ceiling)
    list_prices = llm.price(pol, llm.knob(pol, "models", "posting_requirements")) if unlisted else None
    list_ceiling = llm.knob(pol, "max_tokens", "posting_requirements")
    _, list_body = llm.load("posting_requirements")
    list_in = sum(_tokens("".join(llm.fill(list_body, {"jd": jd}))) + schema_tokens("posting_requirements") for jd in unlisted)

    def priced(out_tokens: float, list_out: float) -> dict:
        lists = (list_in * list_prices["input"] + len(unlisted) * list_out * list_prices["output"]) if unlisted else 0
        return {"calls": calls + len(unlisted), "output": calls * out_tokens + len(unlisted) * list_out,
                "dollars": (repeat * tokens_in * prices["input"] + calls * out_tokens * prices["output"] + lists) / 1_000_000}
    return {"input": repeat * tokens_in + list_in, "expected": priced(mean, list_ceiling / 4), "worst": priced(ceiling, list_ceiling)}


# Requirement extraction's estimate (build 7.5): the expected count reads these shares until past runs measure them.
LINE_OUT, ITEM_OUT, CASE_IN = 45, 50, 60             # output tokens a line's answer and an item's take; input a case adds
ESCALATED_SHARE, ITEM_SHARE, SPLIT_CALLS = 0.2, 0.35, 0.5   # lines escalated, lines that are items, split calls a posting
NO_SECTION_CALLS = 0.25                              # no-section escalations a posting, expected; the worst case counts one at most
WORST_SPLITS = 6                                     # split calls a posting's worst case counts; more stop at the run's cap


def estimate_extract(jds: list[str], pol: dict, runs: int = 1, *, escalation: bool = True, core_votes: int = 1,
                     lean: bool | None = None) -> dict:
    """What extracting each posting's list `runs` times would send and cost (§2.6, build 7.5). Expected: three line votes,
    one escalation call over ESCALATED_SHARE of the lines, the items call `core_votes` times over ITEM_SHARE of them, a
    core escalation with three votes, SPLIT_CALLS splits; each at the past-free shares above. Worst, the run's spending
    cap: every vote at its most calls (asked, asked again, its missing keys alone), all three escalations (split lines,
    the whole posting, lines with no section), WORST_SPLITS splits, every reply at max_tokens. Each vote is priced at its
    own wording's length (build 7.5 re-check). In lean mode (policy.requirement_lines_mode, issue 152, the policy's if
    `lean` is None) two votes, each with its lean lines, and a third in the third wording over ESCALATED_SHARE of the
    lines, the posting shown whole; every vote's output still priced at every line's answer, an upper bound."""
    lean = llm.requirement_lines_mode(pol) == "lean" if lean is None else lean
    tries = review.KEYED_TRIES
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}

    def add(prompt: str, inp: int, calls: float, out: float, worst: bool, wording: str | None = None) -> None:
        rates = llm.price(pol, llm.knob(pol, "models", prompt))
        brief = prompt in llm.BRIEF_PROMPTS and llm.brief_wanted(prompt, pol)    # the brief wording when asked for (#133)
        body = llm.select_variant(llm.load(prompt, brief)[1], wording)   # the wording this call sends, lean or full
        body = _tokens(llm.select_lean(body, lean) if prompt == "requirement_lines" else body) + schema_tokens(prompt)
        out = llm.knob(pol, "max_tokens", prompt) if worst else min(out, llm.knob(pol, "max_tokens", prompt))
        t = tally["worst" if worst else "expected"]
        t["calls"] += calls
        t["output"] += calls * out
        t["dollars"] += calls * ((inp + body) * rates["input"] + out * rates["output"]) / 1_000_000

    for _ in range(runs):
        for jd in jds:
            n = len(extract.sections.lines(jd))
            block = _tokens(jd) + 4 * n                  # the numbered lines
            items = ITEM_SHARE * n
            wordings = (llm.variants("requirement_lines") or [None] * extract.VOTES)[:extract.VOTES]
            for v, wording in enumerate(wordings, 1):   # each vote its own wording; lean, the third over its share of lines
                third = lean and v > extract.LEAN_VOTES
                add("requirement_lines", block, 1, (ESCALATED_SHARE if third else 1) * n * LINE_OUT, False, wording)
                add("requirement_lines", block, tries, 0, True, wording)
            if escalation:
                add("requirement_lines_check", block + ESCALATED_SHARE * n * CASE_IN, 1, ESCALATED_SHARE * n * LINE_OUT, False)
                add("requirement_lines_check", block + n * CASE_IN, 2 * tries, 0, True)
                add("requirement_lines_check", block + CASE_IN, NO_SECTION_CALLS, LINE_OUT, False)   # a line with no section
                add("requirement_lines_check", block + n * CASE_IN, tries, 0, True)
            add("requirement_items", _tokens(jd) + items * 30, core_votes, items * ITEM_OUT, False)
            add("requirement_items", _tokens(jd) + n * 30, core_votes * tries, 0, True)
            if escalation and core_votes > 1:
                add("requirement_core_check", _tokens(jd) + 0.2 * items * CASE_IN, 1, 0.2 * items * ITEM_OUT, False)
                add("requirement_core_check", _tokens(jd) + n * CASE_IN, tries, 0, True)
            add("requirement_split", 80, SPLIT_CALLS, 120, False)
            add("requirement_split", 120, WORST_SPLITS, 0, True)
    return tally


def reextract_requirements(*, states: list[str], ask: Callable[[], bool], out: TextIO, path: str | Path | None = None) -> int:
    """cli reextract-requirements: extract and store the list of every posting in `states` whose list isn't the
    extractor's, in this process, after printing the count, the estimate and the cap and asking (§2.6, build 7.5). Built,
    not run: postings are extracted when they are next reviewed."""
    pol = llm.policy()
    if errors := llm.extract_entry_errors(pol):
        print("requirement extraction needs these lines under policy: in config/profile.yaml:", file=out)
        for line in errors:
            print(f"  {line}", file=out)
        return 1
    conn = db.connect(path or db.DEFAULT_PATH)
    try:
        marks = ", ".join("?" for _ in states)
        rows = conn.execute(f"SELECT id, jd_text FROM posting WHERE state IN ({marks}) AND archived_at IS NULL"
                            " AND COALESCE(requirement_list_source, '') <> 'extractor' ORDER BY id", states).fetchall()
        guess = estimate_extract([r["jd_text"] or "" for r in rows], pol, escalation=llm.requirement_escalation(pol),
                                 core_votes=llm.requirement_core_votes(pol))
        print(f"reextract-requirements: {len(rows)} postings in {', '.join(states)} whose list isn't the extractor's", file=out)
        _print_estimate(guess, out)
        if not rows or not ask():
            print("nothing sent", file=out)
            return 0
        done, failed = 0, []
        with llm.overlaid({"spend_cap": at_most(guess)}):
            for r in rows:
                try:
                    extract.extract_posting(conn, r["id"], None)
                    done += 1
                except Exception as e:               # recorded; the cap or the connection stops the run
                    failed.append((r["id"], error_said(conn, e)))
                    if _stop_reason(getattr(e, "reason", None)):
                        break
        print(f"extracted {done} of {len(rows)}" + "".join(f"\n  posting {pid}: {err}" for pid, err in failed), file=out)
        return 1 if failed else 0
    finally:
        conn.close()


def at_most(guess: dict) -> float:
    """The worst case in whole cents, rounded up: the "at most" printed, and the run's spending cap (§2.6)."""
    return math.ceil(guess["worst"]["dollars"] * 100) / 100


def spend_capped(dollars: float):
    """The run's spending cap, for a check outside this module (bench-select version, issue 383): no call starts once
    the run has spent `dollars` (§2.6). Only this module overlays the policy (§3, §10)."""
    return llm.overlaid({"spend_cap": dollars})


REFUSED = "refused"                                  # a run's stop on a model's refusal (issue 881)


def max_tokens_said(row: dict | sqlite3.Row | None, limit: int | None) -> str:
    """A reply stopped at max_tokens, with what it used against the limit (issue 896): "max_tokens: 8,000 of 8,000,
    3,348 thinking" from its llm_call row; the bare reason when the row or the limit is unknown, the thinking left out
    when the row has none."""
    if row is None or limit is None or row["tokens_out"] is None:
        return "max_tokens"
    thinking = f", {row['thinking_tokens']:,} thinking" if row["thinking_tokens"] is not None else ""
    return f"max_tokens: {row['tokens_out']:,} of {limit:,}{thinking}"


def stop_said(conn: sqlite3.Connection, reason: str | None, detail: dict | None) -> str | None:
    """A failed call's reason as a bench prints it: a max_tokens stop with the tokens its call used, read from `conn`'s
    llm_call row that llm.call's detail names (issue 896); any other reason as it is."""
    if reason != "max_tokens" or not isinstance(detail, dict) or detail.get("llm_call_id") is None:
        return reason
    row = conn.execute("SELECT tokens_out, thinking_tokens FROM llm_call WHERE id = ?", (detail["llm_call_id"],)).fetchone()
    return max_tokens_said(row, detail.get("max_tokens"))


def error_said(conn: sqlite3.Connection, e: Exception) -> str:
    """An exception as a bench records it, `Type: reason`, a max_tokens stop with what it used (stop_said)."""
    reason = getattr(e, "reason", None)
    return f"{type(e).__name__}: {stop_said(conn, reason, getattr(e, 'detail', None)) if reason else e}"


def _stop_reason(reason: str | None) -> str | None:
    """Why a run stops after a posting or a repeat: its cap, a decision call's 429 (§3, Decisions), a reply whose
    stop_reason is refusal (issue 881: a paid run stops at once, its next calls likely refused too), or five connection
    errors in a row (§2.6)."""
    if reason in (llm.SPEND_CAP, "rate_limited"):
        return reason
    if reason == "refusal":
        return REFUSED
    return "connection_errors" if llm.connection_failures >= worker.CONNECTION_PAUSE_AFTER else None


def _job_stop(reason: str | None) -> str | None:
    """_stop_reason for a run of whole jobs (issue 936): also "rate_limited" when a 429 came back during the job that the
    job itself absorbed, as a Jev read inside a tailor or an answer draft decides nothing on a failed call and goes on
    (llm.rate_limited, reset at the run's start), so the run stops after that job instead of paying for more."""
    return _stop_reason(reason) or ("rate_limited" if llm.rate_limited else None)


def _run_spent(scratch: sqlite3.Connection) -> float:
    """What a run has spent so far: every row of its scratch database, a timeout's most included; under a rehearsal,
    whose rows carry no cost, what its calls would have cost (llm.rehearsed, issue 1300)."""
    return scratch.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0] \
        + llm.rehearsed()


REPLIES_DIR = "replies"                              # each reply of a paid run kept raw, out/bench/<label>/replies/ (issue 1300)


def scratch_db(folder: Path) -> sqlite3.Connection:
    """A run's scratch database, and replies/ beside it (issue 1300): from here every reply the run gets, a reply that
    broke it included, is kept raw in replies/<prompt>/ (llm.KEEP_DIR) until the bench returns (`keeps_replies`), so
    tools/reply_fixture.py can make a test of it."""
    llm.KEEP_DIR = Path(folder) / REPLIES_DIR
    return db.connect(Path(folder) / "scratch.db")


def keeps_replies(fn):
    """A bench that opens its scratch database through `scratch_db`: llm.KEEP_DIR as it was once it returns."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        previous = llm.KEEP_DIR
        try:
            return fn(*args, **kwargs)
        finally:
            llm.KEEP_DIR = previous
    wrapped.__kwdefaults__ = fn.__kwdefaults__       # the same dict: a test that sets a default sets the bench's
    return wrapped


def _report_md(folder: Path, text: str, run: dict) -> None:
    """report.md, closed by the run's own policy lines when it had some (`--policy FILE`, §7)."""
    if lines := run.get("policy_lines"):
        text = text.rstrip("\n") + f"\n\n## Policy lines\n\nThis run's own lines, over the checkout's policy: {llm.lines_text(lines)}.\n"
    (folder / "report.md").write_text(text, encoding="utf-8")


def _print_estimate(guess: dict, out: TextIO) -> None:
    e, w = guess["expected"], guess["worst"]
    print(f"  about {e['calls']:,.0f} calls, about {e['output']:,.0f} output tokens; at most {w['calls']:,.0f} calls, {w['output']:,.0f} output", file=out)
    print(f"  about ${e['dollars']:.2f}, at most ${at_most(guess):.2f}; the run stops there", file=out)
    print("  past calls don't tell efforts apart: high and medium on one model estimate the same", file=out)


def with_policy(policy_file: str | Path | None, out: TextIO, run: Callable[[], int]) -> int:
    """A paid check run under its own policy lines (`--policy FILE`, §7): the file read and its lines checked over the
    checkout's policy as the profile's are (`llm.knob_errors`, the between_tools rule included) before anything is
    read or sent, printed first, laid over the policy for the run alone through `llm.overlaid`, and recorded in its
    files (`policy_lines` in run.json, a section of report.md, compare's json). Nothing is written to config/."""
    if policy_file is None:
        return run()
    try:
        lines = llm.run_lines(policy_file)
        with llm.overlaid(lines):
            errors = llm.knob_errors(llm.policy())
    except Exception as e:                           # a missing or unparsable file, a line that is no knob: refused
        print(f"refused, nothing read or sent: {e}", file=out)
        return 1
    if errors:
        print(f"refused, nothing read or sent: the policy with --policy {policy_file}'s lines has wrong or missing knobs: "
              + ", ".join(errors), file=out)
        return 1
    print(f"this run's policy lines: {llm.lines_text(lines)}", file=out)
    previous, llm.RUN_LINES = llm.RUN_LINES, lines
    try:
        with llm.overlaid(lines):
            return run()
    finally:
        llm.RUN_LINES = previous


def _write_run(folder: Path, run: dict, *, final: bool = False) -> None:
    """run.json through run.json.partial and a rename, so a run that stops or crashes keeps every page it paid for.
    During a run compact, which json's C encoder writes; once more indented when the run ends, by finishing, a stop or
    the cap, so the file a person opens reads as it always has (issue 207: an indent falls back to the pure Python
    encoder, and rewriting the whole file after every page cost the square of the page count)."""
    if brief := _brief_recorded(run):                # a check's --brief or policy.brief, recorded (#133; issue 1135)
        run = {**run, "brief": brief}
    if llm.RUN_LINES is not None:                    # what the run ran under, so its report can say (§7)
        run["policy_lines"] = llm.RUN_LINES
    else:                                            # never lines it didn't run under, as a rejudge's source run's
        run.pop("policy_lines", None)
    partial = folder / "run.json.partial"
    partial.write_text(json.dumps(run, ensure_ascii=False, indent=1 if final else None) + "\n", encoding="utf-8")
    partial.replace(folder / "run.json")


def _brief_sent(name: str, replies: dict | None = None) -> bool:
    """Whether this run's calls of `name` send its brief wording: asked for, and, where the run's reply model is known,
    a reply with something to leave out, as llm.call decides (#133; issue 1135: the typed review sends the full one)."""
    if name not in llm.BRIEF_PROMPTS:
        return False
    if replies is not None and name in replies:
        return llm.brief_on(name, replies[name]())
    return llm.brief_wanted(name)


def _prompt_hashes(*names: str, replies: dict | None = None) -> dict:
    """Each prompt's hash in the wording its calls send, the brief one's apart (#133); `replies`, the run's reply models
    where they decide it (TYPED_REPLY_MODELS: the typed review always sends the full wording, issue 1135)."""
    return {name: llm.variant_hash(llm.load(name)[0], None, brief=_brief_sent(name, replies)) for name in names}


def _brief_recorded(run: dict) -> list[str]:
    """The prompts whose brief wording this run sent, for run.json's `brief`: a check's --brief (llm.BRIEF_RUN), and each
    prompt of its prompt_hashes whose recorded hash is its brief wording's, which policy.brief makes too (issue 1135)."""
    named = set(llm.BRIEF_RUN)
    for name, recorded in (run.get("prompt_hashes") or {}).items():
        if name in llm.BRIEF_PROMPTS and name not in named and llm.brief_wanted(name):
            raw = llm.load(name)[0]
            if recorded == llm.variant_hash(raw, None, brief=True) != llm.variant_hash(raw, None):
                named.add(name)
    return sorted(named)


# ---------------------------------------------------------------- the first paid run of a new prompt (issue 890)

FIRST_RUN_ALL = "--first-run-all"                    # the flag that lifts the limit, as every paid bench command takes it
# The typed review's prompts every page sends: review_fixes is left out, since live skips it on a page whose fixes can't
# change its verdict, and a prompt a first page never sent would hold every later run to one posting.
FIRST_TYPED = tuple(p for p in llm.TYPED_CALLS if p != "review_fixes")


def prompt_versions(name: str) -> set[str]:
    """Every hash a call of this prompt file, as it stands, can log (§3): the file's, each wording's, lean and brief."""
    raw = llm.load(name)[0]
    labels = sorted({label for m in llm.VARIANT.findall(raw) for label in m[0].split()})
    return {llm.variant_hash(raw, wording, lean, brief)
            for wording in [None, *labels] for lean in (False, True) for brief in (False, True)}


def _answered_in(path: Path, hashes: set[str]) -> set[str]:
    """The hashes among `hashes` with an answered call in this database (llm_call.answered 1, migration 52); none from a
    file that can't be read or predates the column."""
    if not path.is_file() or not hashes:
        return set()
    try:
        with contextlib.closing(db.read_only(path)) as conn:
            if "answered" not in {r[1] for r in conn.execute("PRAGMA table_info(llm_call)")}:
                return set()
            return {r[0] for r in conn.execute(
                f"SELECT DISTINCT prompt_hash FROM llm_call WHERE answered = 1 AND prompt_hash IN ({', '.join('?' * len(hashes))})",
                sorted(hashes))}
    except sqlite3.DatabaseError:
        return set()


def never_answered(names, path: str | Path | None, roots) -> list[str]:
    """The prompts among `names` that no call has answered as their files stand (§2.6, The first paid run of a new
    prompt): no `llm_call` row with one of the file's current hashes, `answered` 1, in the database the run reads
    (`path`) nor in any earlier run's scratch database under each of `roots` (`<root>/<label>/scratch.db`). In order,
    each once."""
    names = list(dict.fromkeys(names))
    versions = {name: prompt_versions(name) for name in names}
    wanted = set().union(*versions.values()) if versions else set()
    files = [Path(path)] if path else []
    for root in dict.fromkeys(Path(r) for r in roots):
        if root.is_dir():
            files += sorted(root.glob("*/scratch.db"))
    found: set[str] = set()
    for file in files:
        found |= _answered_in(file, wanted - found)
        if found >= wanted:
            break
    return [name for name in names if not versions[name] & found]


def first_run(items: list, prompts, *, path: str | Path | None, root: str | Path, everything: bool, out: TextIO,
              unit: str = "posting", name: Callable[[object], str] = str, rest: str | None = None,
              key: Callable[[object], object] | None = None) -> tuple[list, dict]:
    """The first paid run of a new prompt goes to one posting (issue 890; §2.6, The first paid run of a new prompt;
    Robin, Dec 3): when a prompt the run will send has never answered (never_answered, over the run's own root and
    out/bench/), the run is cut to its first item, said before the estimate with the prompt, the item and what to run
    for the rest once it passes; `everything` (--first-run-all) lifts the cut. With `key`, the items are pages and the
    first posting's are every item whose key is the first's (a page of no posting is its own). (the items to run, the
    record run.json keeps and print_first names in the estimate)."""
    new = never_answered(prompts, path, (root, BENCH_DIR))
    group = (lambda x: x is items[0] or (key(x) is not None and key(x) == key(items[0]))) if key and items else None
    kept = [x for x in items if group(x)] if group else items[:1]
    left = len(items) - len(kept)
    record = {"new_prompts": new, "limited": False, "first_run_all": bool(everything and new)}
    if not new or not left:
        if new and items:
            print(f"new prompt{'s' if len(new) > 1 else ''}, never answered: {', '.join(new)}; one {unit} in this run, "
                  f"{name(items[0])}", file=out)
        return items, record
    if everything:
        print(f"new prompt{'s' if len(new) > 1 else ''}, never answered: {', '.join(new)}; {FIRST_RUN_ALL}: every {unit} "
              f"of {len(items)} goes at once", file=out)
        return items, record
    record["limited"] = True
    record["left_out"] = left
    print(f"new prompt{'s' if len(new) > 1 else ''}, never answered: {', '.join(new)}; one {unit} goes first, "
          f"{name(items[0])}, and {left} more wait{'s' if left == 1 else ''} for it", file=out)
    print(f"  once it passes, the rest: {rest or f'the same command under a new --label, which reads its answer and runs every {unit}'}"
          f" (or {FIRST_RUN_ALL} to send them all now)", file=out)
    return kept, record


def _page_name(page: dict) -> str:
    """A page as the first-run line names it: its posting and page, or the page alone."""
    return f"posting {page['posting_id']} ({page['page']})" if page.get("posting_id") is not None else f"page {page['page']}"


def print_first(record: dict, out: TextIO) -> None:
    """The estimate's line naming the new prompts (issue 890): with the run cut to one posting, or every one sent under
    --first-run-all. Nothing when every prompt has answered before."""
    if not record.get("new_prompts"):
        return
    said = ", ".join(record["new_prompts"])
    if record.get("first_run_all"):
        print(f"  new prompts, never answered: {said}; {FIRST_RUN_ALL}: the estimate counts every one", file=out)
    elif record.get("limited"):
        print(f"  new prompts, never answered: {said}; the estimate counts the first alone", file=out)
    else:
        print(f"  new prompts, never answered: {said}", file=out)


# ---------------------------------------------------------------- bench-tailor


CHECK_BULLET_ID = r"[GLJTU]\d+[a-z]?"                 # the bank's bullet letters, so a rule name (R2) stays apart (issue 1135)


def check_name(failure: dict) -> str:
    """A failure's check: the PDF's label, the tell's rule, or the message with
    its IDs, quoted text and numbers normalized, so the same check counts as one (§2.6)."""
    layer, where, message = failure["layer"], failure["where"], failure["message"]
    if layer in ("pdf", "compile"):
        return where
    if layer == "ai_tells" and (found := re.match(r".*?: (.+?) '", message)):
        return found[1]
    if message.startswith(f"{where}: "):
        message = message[len(where) + 2:]
    message = re.sub(rf"\b{CHECK_BULLET_ID}\b", "ID", message)   # a bullet's ID, never a rule's name (R2, R7)
    message = re.sub(r"'[^']*'|\"[^\"]*\"", "'…'", message)
    return re.sub(r"\d+(\.\d+)?", "N", message)[:CHECK_CHARS]


def failures_by_check(passes: list[dict]) -> dict:
    """{layer: {check: how many}} over every pass (§2.6)."""
    counts: dict[str, dict[str, int]] = {}
    for one in passes:
        for failure in one["failures"]:
            layer = counts.setdefault(failure["layer"], {})
            name = check_name(failure)
            layer[name] = layer.get(name, 0) + 1
    return counts


def _copy_posting(conn: sqlite3.Connection, posting: dict, route: bool, listed: bool = False) -> None:
    """The posting and its company in the scratch database, under their own ids, queued whatever
    the real one's state or verdict. With route, no variant, so the model chooses (§2.6). With `listed`, as the
    facts mode asks, its requirement list too, which its prompt reads."""
    company_id = posting["company_id"]
    if company_id is not None and conn.execute("SELECT 1 FROM company WHERE id = ?", (company_id,)).fetchone() is None:
        db.insert(conn, "company", {"id": company_id, "name": posting["company"]})
    db.insert(conn, "posting", {"id": posting["id"], "company_id": company_id, "url": posting["url"], "title": posting["title"],
                                "location": posting["location"], "source": posting["source"], "jd_text": posting["jd_text"],
                                "state": "queued", "variant": None if route else posting["variant"],
                                **({"requirement_list": posting.get("requirements") or [],
                                    "requirement_list_source": posting.get("requirement_list_source")} if listed else {})})


def _spent(conn: sqlite3.Connection, job_id: int) -> dict:
    rows = conn.execute("""SELECT prompt, count(*) AS calls, SUM(COALESCE(cost, timeout_cost, 0)) AS cost, SUM(COALESCE(tokens_out, 0)) AS tokens_out
                           FROM llm_call WHERE job_id = ? GROUP BY prompt""", (job_id,)).fetchall()
    return {r["prompt"]: {"calls": r["calls"], "cost": r["cost"], "tokens_out": r["tokens_out"]} for r in rows}


def run_posting(conn: sqlite3.Connection, posting: dict, route: bool, listed: bool = False) -> dict:
    """One posting through the real job, in the scratch database: what it did, whatever happened (§2.6).
    It runs the job it enqueued, never what the queue offers, and that job gets one attempt, so an
    error or a deferral is recorded once, under this posting, and never comes back."""
    _copy_posting(conn, posting, route, listed)
    job_id = jobs.enqueue(conn, "tailor_resume", {"posting_id": posting["id"]}, priority=jobs.CONSOLE_PRIORITY)
    db.update(conn, "job", job_id, {"max_attempts": 1})
    started = time.monotonic()
    jobs.run_job(conn, jobs.claim_job(conn, job_id))
    seconds = time.monotonic() - started
    job = db.get(conn, "job", job_id)
    result = job["result"] or {}
    detail = result.get("detail") or {}
    passes = result.get("layers") or detail.get("passes") or []
    if job["state"] == "done":
        outcome, reason = ("landed", None) if result.get("resume_path") else ("skipped", result.get("skipped"))
    elif job["state"] == "needs_input":
        outcome, reason = "parked", stop_said(conn, result.get("reason"), result.get("detail"))
    elif job["state"] == "queued" and result.get("reason"):
        outcome, reason = "deferred", result["reason"]
    else:
        outcome, reason = "error", (job["error"] or "").strip().splitlines()[-1] if job["error"] else None
    chosen = result.get("variant") or (detail.get("last_reply") or {}).get("variant")
    spent = _spent(conn, job_id)
    return {"posting_id": posting["id"], "company": posting["company"], "title": posting["title"], "state": posting["state"],
            "verdict": posting["triage_verdict"], "variant_stored": posting["variant"], "variant_chosen": chosen,
            "routed": route or posting["variant"] is None, "outcome": outcome, "reason": reason, "passes": len(passes),
            "landed_pass": result.get("landed_pass"), "failures": failures_by_check(passes),
            "pass_failures": [len(p["failures"]) for p in passes], "cost": sum(s["cost"] for s in spent.values()),
            "by_prompt": spent, "seconds": round(seconds, 1), "pdf": result.get("resume_path"), "warnings": result.get("warnings", []),
            "job_id": job_id}


def tailor_cases(postings: list[dict], corpus: tailor.Corpus, route: bool, planned: bool = False) -> list[dict]:
    fixed = tailor.prompt_fields(corpus)
    return [{**fixed, "company": p["company"] or "", "title": p["title"] or "", "jd": p["jd_text"],
             "variant": "none given: choose one by the routing table" if route or p["variant"] is None else p["variant"],
             **({"requirements": tailor.requirements_field({"requirement_list": p.get("requirements") or []}, corpus),
                 "change": "none"} if planned else {}),
             "revision": "none"}
            for p in postings]


@keeps_replies
def bench_tailor(posting_ids: list[int], *, model: str, effort: str, label: str, path: str | Path, judge_model: str | None = None,
                 judge_effort: str | None = None, route: bool = False, rewrites: bool | None = None, mode: str | None = None,
                 cap: float | None = None, review_pages: bool = False, select: str | None = None,
                 root: str | Path = BENCH_DIR, ask: Callable[[], bool] = lambda: False, out: TextIO,
                 first_run_all: bool = False) -> int:
    """Run the tailor loop with the review off on each posting (§2.6): any posting with a
    JD, whatever its state or verdict. Refusals print a reason and return 1; a no sends nothing.
    `mode` overlays policy.tailor_mode for this run, the policy's by default; `--model` and `--effort` are the mode's
    own prompt's. `cap` refuses a run whose at-most is above it, before asking. `review_pages`, the facts mode's
    --review, runs the typed review on each page as a scorecard (§2.6, The facts mode)."""
    root, pol = Path(root), llm.policy()
    mode = mode or llm.tailor_mode(pol)
    selected = select or llm.tailor_select(pol)
    prompt = "tailor_facts" if mode == "facts" else tailor.PLAN_PROMPT if selected == "plan" else "tailor_resume"
    if refused := (_refusal(pol, label, root, [(model, effort), (judge_model, judge_effort)], path)
                   or (f"mode {mode!r}: bench-tailor reads {' or '.join(llm.TAILOR_MODES)}" if mode not in llm.TAILOR_MODES else None)
                   or ("--review goes with --mode facts" if review_pages and mode != "facts" else None)
                   or (f"select {select!r}: bench-tailor reads {' or '.join(llm.TAILOR_SELECTS)}" if select and select not in llm.TAILOR_SELECTS else None)
                   or ("--select goes with --mode bank" if select and mode != "bank" else None)
                   or ("policy.tailor_select is version: bench-tailor reads variant or plan; pass --select"
                       if mode == "bank" and not select and selected == "version" else None)   # issue 640
                   or ("; ".join(f"policy lacks {e}" for e in llm.facts_entry_errors(pol)) if mode == "facts" else None)
                   or ("; ".join(f"policy lacks {e}" for e in llm.plan_entry_errors(pol)) if prompt == tailor.PLAN_PROMPT else None)
                   or ("; ".join(f"policy lacks {e}" for e in llm.typed_entry_errors(pol)) if review_pages else None)
                   or thinking_refusal(pol, prompt, model, effort) or thinking_refusal(pol, "entailment_judge", judge_model, judge_effort)):
        print(refused, file=out)
        return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        marks = ", ".join("?" * len(posting_ids)) or "NULL"
        found = {r["id"]: dict(r) for r in src.execute(
            f"""SELECT {', '.join(f'p.{c}' for c in POSTING_COLUMNS)}, c.name AS company FROM posting p
                LEFT JOIN company c ON c.id = p.company_id WHERE p.id IN ({marks})""", posting_ids)}
        for posting_id, row in found.items():
            row["requirements"] = source_items(src, posting_id)
            row["requirement_list_source"] = list_source(src, posting_id)
        seen = history(path, src)
    finally:
        src.close()
    postings = []
    for pid in posting_ids:
        if pid not in found:
            print(f"posting {pid}: not in the database, left out", file=out)
        elif not (found[pid]["jd_text"] or "").strip():
            print(f"posting {pid}: no posting text, left out", file=out)
        else:
            postings.append(found[pid])
    if not postings:
        print("no posting to run: nothing sent", file=out)
        return 1
    postings, first = first_run(postings, [prompt], path=path, root=root, everything=first_run_all, out=out,
                                name=lambda p: f"posting {p['id']}",
                                rest=f"--postings {','.join(str(p['id']) for p in postings[1:])} under a new --label")
    judge = judge_model or llm.knob(pol, "models", "entailment_judge")
    measure = root / ".measure"                      # outside any run: a no leaves the label free
    switched = {} if rewrites is None else {"rewrites": rewrites}   # policy.rewrites otherwise; the prompt and the estimate read it too (§2.6)
    switched["tailor_mode"] = mode
    if select:                                       # policy.tailor_select for this run alone (Robin, Nov 10)
        switched["tailor_select"] = select
    with tailor_out(measure), llm.overlaid(switched):
        corpus = tailor.Corpus()
        if mode == "facts":
            cases = facts_cases(postings, corpus)
            guess = estimate_facts(cases, pol, model, judge, seen, corpus, review_on=review_pages)
        else:
            cases = tailor_cases(postings, corpus, route, prompt == tailor.PLAN_PROMPT)
            guess = estimate_tailor(cases, pol, model, judge, seen, corpus, prompt)
        guess = with_extraction(guess, postings, llm.policy())
        rewrites_used = tailor.rewrites_enabled()
        select_used = llm.tailor_select()
    rewrites_said = f", rewrites {'on' if rewrites_used else 'off'}, selection {select_used}"
    print(f"bench-tailor {label}: {len(postings)} postings, mode {mode}, {prompt} on {model} {effort}, entailment_judge on {judge}"
          f"{f' {judge_effort}' if judge_effort else ''}, the review {'typed, a scorecard' if review_pages else 'off'}"
          f"{rewrites_said if mode == 'bank' else ''}", file=out)
    print(f"  fixed part about {guess['fixed']:,} tokens; {guess['mean_passes']:.2f} passes a posting expected, from past jobs", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if guess.get("extracted"):
        print(f"  {guess['extracted']} posting(s) extract their requirement list first, for the typed engine's knockout check: "
              "counted above", file=out)
    expected = guess["expected"]["dollars"]
    if cap is not None and expected > cap:            # the expected figure, not the worst (the checks of ced86aa)
        print(f"refused: about ${expected:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    stop_at = at_most(guess) if cap is None else min(cap, at_most(guess))
    if cap is not None:
        print(f"  --cap ${cap:.2f} against about ${expected:.2f} expected and at most ${at_most(guess):.2f}: once the spend "
              f"reaches ${stop_at:.2f} no call starts, and a page finishes only while its calls fit", file=out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    if (measure / "line-counts.json").is_file():     # the same prompt in every run, measured once
        shutil.copyfile(measure / "line-counts.json", folder / "line-counts.json")
    run = {"kind": "tailor", "label": label, "source": str(path), "source_user_version": version, "at_most": at_most(guess),
           "expected": round(expected, 4), "spend_cap": stop_at,
           "config": {"model": model, "effort": effort, "judge_model": judge_model, "judge_effort": judge_effort,
                      "judge_used": judge, "route": route, "rewrites": rewrites_used, "mode": mode, "review": review_pages,
                      "select": select_used,
                      "cap": cap},
           "prompt_hashes": _prompt_hashes(prompt, "entailment_judge", "rewrite_judge", "page_read", "page_read_judge"),
           "postings": [{"posting_id": p["id"], "title": p["title"], "jd": p["jd_text"], "requirements": p["requirements"]} for p in postings],
           "results": [], "first_run": first}
    overlay = {**switched, "spend_cap": stop_at, "review_in_tailor": review_pages,
               **({"review_engine": "typed"} if review_pages else {}),
               "models": {prompt: model, **({"entailment_judge": judge_model} if judge_model else {})},
               "effort": {prompt: effort, **({"entailment_judge": judge_effort} if judge_effort else {})}}
    scratch = scratch_db(folder)      # its own new file: the one it migrates
    llm.connection_failures, llm.rate_limited = 0, False
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with tailor_out(folder), llm.overlaid(overlay):
            for posting in postings:
                outcome = run_posting(scratch, posting, route, True)   # its list and the list's source, as live has them (the first A/B run)
                if mode == "facts":
                    outcome["page_file"] = str(facts_page_file(folder, scratch, outcome))
                run["results"].append(outcome)
                _write_run(folder, run)
                why = f" ({outcome['reason']})" if outcome["reason"] else ""   # Python 3.11: no quote of the f-string inside it
                print(f"  {posting['id']}: {outcome['outcome']}{why},"
                      f" variant {outcome['variant_chosen']}, {outcome['passes']} passes, ${outcome['cost']:.3f}, {outcome['seconds']:.0f}s", file=out)
                if stop := _job_stop(outcome["reason"]):   # a 429 a Jev read absorbed too (issue 936)
                    print(f"stopped: {stop}; spent ${_run_spent(scratch):.2f}; {folder / 'run.json'} has what ran", file=out)
                    run["stopped"] = stop
                    run["finished"], run["not_finished"] = finished_split(run["results"], postings)
                    _write_run(folder, run, final=True)
                    print_finished(run, out)
                    return 1
    finally:
        scratch.close()
    run["finished"], run["not_finished"] = finished_split(run["results"], postings)
    _write_run(folder, run, final=True)
    print_finished(run, out)
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


def finished_split(results: list[dict], postings: list[dict]) -> tuple[list[int], list[int]]:
    """The postings whose page finished (landed, or parked by its own layers), and those that didn't: stopped at the cap
    or by connection errors mid-page, or never started (the checks of ced86aa)."""
    done = [r["posting_id"] for r in results if not _stop_reason(r["reason"])]
    return done, [p["id"] for p in postings if p["id"] not in done]


def print_finished(run: dict, out: TextIO) -> None:
    said = lambda ids: ", ".join(map(str, ids)) or "none"
    print(f"  finished: {said(run['finished'])}; not finished: {said(run['not_finished'])}", file=out)


# ---------------------------------------------------------------- bench-review


def _resolved(path: str, checkout: Path | None = None) -> Path:
    """A run's relative path under this checkout, or, where nothing is there, under `checkout`, the one whose
    `out/bench/` holds the run file (issue 195: dev's runs read from a build's worktree)."""
    found = Path(path)
    if found.is_absolute():
        return found
    here = db.ROOT / found
    return checkout / found if checkout is not None and not here.exists() and (checkout / found).exists() else here


def run_checkout(file: str | Path) -> Path | None:
    """The checkout whose `out/bench/<label>/run.json` this is, or None for a run file anywhere else."""
    folder = Path(file).resolve().parent
    return folder.parents[2] if len(folder.parents) > 2 and folder.parent.name == "bench" and folder.parents[1].name == "out" else None


def source_items(conn: sqlite3.Connection, posting_id: int | None) -> list[dict]:
    """A posting's list from the source database, at any version: its stored list, or triage's items
    read from its reply where the column isn't there yet (§2.6)."""
    if posting_id is None:
        return []
    columns = {r[1] for r in conn.execute("PRAGMA table_info(posting)")}
    wanted = ", ".join(c for c in ("requirement_list", "triage_fields") if c in columns)
    row = conn.execute(f"SELECT {wanted} FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if row is None:
        return []
    stored = json.loads(row["requirement_list"] or "[]") if "requirement_list" in columns else []
    return stored or triage.requirement_items(json.loads(row["triage_fields"] or "{}"))


def list_source(conn: sqlite3.Connection, posting_id: int) -> str | None:
    """Where the posting's stored list came from (`requirement_list_source`), so a bench page's summary is held to the
    tools rule as a real page is; None where the source has no such column or no stored list (the checks of ced86aa)."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(posting)")}
    if not {"requirement_list", "requirement_list_source"} <= columns:
        return None
    row = conn.execute("SELECT requirement_list, requirement_list_source FROM posting WHERE id = ?", (posting_id,)).fetchone()
    return row["requirement_list_source"] if row and json.loads(row["requirement_list"] or "[]") else None


FROZEN_BANKS = db.ROOT / "tests" / "fixtures" / "review" / "pairs" / "latex"   # a frozen bank is named by its commit


def bank_source(latex_dir: str | Path) -> str:
    """Which bank a page's bullets were resolved against, for run.json (§2.6): a frozen snapshot's commit, its folder's
    name, or for any other folder HEAD's short hash, "+changes" when that folder differs from HEAD; "unknown" where
    git can't say."""
    folder = Path(latex_dir).resolve()
    if folder.parent == FROZEN_BANKS.resolve():
        return folder.name
    try:
        head = subprocess.run(["git", "-C", str(db.ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        changed = subprocess.run(["git", "-C", str(db.ROOT), "status", "--porcelain", "--", str(folder)], capture_output=True, text=True, check=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return f"{head}+changes" if changed else head


def landed_replies(scratch_path: Path, results: list[dict]) -> dict[int, dict]:
    """Each landed page's tailor reply, by its job id, from the run's scratch database (`last_reply`, as live's
    `review_resume` reads the page's own reply through `tailor.page_reply`, issue 201): empty where the database is gone,
    and a job with no reply kept is left out, so its page falls back to the run's selection."""
    ids = [r["job_id"] for r in results if r.get("outcome") == "landed" and r.get("job_id") is not None]
    if not ids or not Path(scratch_path).is_file():
        return {}
    replies = {}
    with contextlib.closing(db.read_only(scratch_path)) as conn:
        try:
            rows = conn.execute(f"SELECT * FROM job WHERE id IN ({', '.join('?' * len(ids))})", ids).fetchall()
        except sqlite3.DatabaseError:                # not a scratch database this code can read: the fallback
            return {}
        for row in rows:
            reply = (db.decode("job", row)["result"] or {}).get("last_reply")
            if isinstance(reply, dict):
                replies[row["id"]] = reply
    return replies


def pages_from_runs(files: list[str | Path], posting_ids: list[int] | None) -> list[dict]:
    """Every landed page of these bench-tailor runs, or of these postings, each with its prompt's fields and the list its run kept (§2.6)."""
    pages = []
    for file in files:
        run = load_run(file)
        if run["kind"] != "tailor":
            raise ValueError(f"{file} is a {run['kind']} run, not a tailor run")
        jds = {p["posting_id"]: p["jd"] for p in run["postings"]}
        kept = {p["posting_id"]: p.get("requirements") or [] for p in run["postings"]}
        titles = {p["posting_id"]: p.get("title") for p in run["postings"]}   # a run from before 7.2 kept none
        selected = (run.get("config") or {}).get("select") == "plan"   # the run's selection: the fallback (issue 201)
        replies = landed_replies(Path(file).parent / "scratch.db", run["results"])
        for result in run["results"]:
            if result["outcome"] != "landed" or (posting_ids is not None and result["posting_id"] not in posting_ids):
                continue
            reply = replies.get(result.get("job_id"))
            plan = "plan" in reply if reply is not None else selected   # a requirement-first page, as live's review reads it
            pdf = _resolved(result["pdf"], run_checkout(file))
            pages.append({"page": f"{run['label']}/{result['posting_id']}", "tailor_label": run["label"], "posting_id": result["posting_id"],
                          "items": kept[result["posting_id"]], "title": titles[result["posting_id"]],
                          "company": result.get("company"), "letter": result["variant_chosen"], "plan": plan, "pdf": pdf,
                          "jd": jds[result["posting_id"]],
                          "bullets": review_inputs.page_bullets_at(pdf.with_suffix(".tex"), tailor.CONFIG / "latex"), "unmatched": 0,
                          "bank": bank_source(tailor.CONFIG / "latex"),
                          "fields": review_inputs.fields(result["variant_chosen"], pdf.with_suffix(".tex"), pdf, jds[result["posting_id"]],
                                                         tailor.CONFIG / "latex", requirements=kept[result["posting_id"]])})
    return pages


def pages_from_cases(file: str | Path) -> list[dict]:
    """The calibration cases, `expect` kept out of the fields (§2.6, §3)."""
    pages = []
    for line in Path(file).read_text(encoding="utf-8").splitlines():
        if line.strip():
            case = json.loads(line)
            expect = case.pop("expect", {})
            items = case.pop("requirement_items", [])
            bullets, unmatched = review_inputs.resolve_bullets(review_inputs.parse_page_bullets(case["page_bullets"]),
                                                               tailor.CONFIG / "latex" / "bullets.tex")   # a case keeps no IDs: the bank's, by text
            pages.append({"page": f"case/{expect.get('name', len(pages) + 1)}", "tailor_label": None, "posting_id": None, "items": items,
                          "bullets": bullets, "unmatched": unmatched, "bank": bank_source(tailor.CONFIG / "latex"),
                          "fields": {**case, "requirements": review_inputs.requirements_field(items)}})
    return pages


def review_once(conn: sqlite3.Connection, fields: dict, items: list[dict], vote: int = 1, page: list[dict] | None = None,
                latex: Path | None = None, title: str | None = None, frozen: bool = False) -> dict:
    """One review into the scratch database, against the posting's list: score, verdict and coverage, or the error,
    with what it cost and the llm_call it wrote, whenever it wrote one; a review that scores writes its review_item
    rows there, `vote` its repeat, each bullet's read under its bank ID from `page`, the page's bullets resolved in
    its own bank, or under its page key without one (§1, §2.6). The score is v1's on the reply as the page's
    checks in code correct it (`corrected`, beside the model's `reply`), the bank and ledger in `latex`, today's by
    default, `title` the posting's, `frozen` for a frozen bank, today's words counting beside its own (build 7.2)."""
    before = conn.execute("SELECT max(id) FROM llm_call").fetchone()[0] or 0
    outcome = {"score": None, "verdict": None, "coverage": None, "error": None, "gut_call": None}
    started = time.monotonic()
    try:
        page = page or review_inputs.parse_page_bullets(fields["page_bullets"])
        for attempt in range(1, review.REVIEW_ATTEMPTS + 1):   # a reply that won't parse, validate or join: asked again once (§2.6)
            try:
                reply = llm.call("recruiter_review", conn=conn, job_id=None, reply=review.ReviewReply, jd=fields["jd"], requirements=fields["requirements"],
                                 skim_view=fields["skim_view"], page_bullets=fields["page_bullets"], resume_text=fields["resume_text"],
                                 bank=fields["bank"], selections=fields["selections"], pinned=fields["pinned"], target_traits=fields["target_traits"])
                whole = review.joined_reply(reply, items, page)
                break
            except (review.Unjoined, *review.UNPARSED):
                if attempt == review.REVIEW_ATTEMPTS:
                    raise
        review.log_items(conn, reply, whole, page, fields, posting_id=None, vote=vote)
        fixed, checks = review.checked(whole, fields, page, items, latex or tailor.CONFIG / "latex", title, strict=not frozen,
                                       also=(tailor.CONFIG / "latex",) if frozen else ())   # today's words beside a frozen bank's
        computed = review_score.score(fixed)
        outcome.update(score=computed["score"], verdict=computed["verdict"], coverage=computed["parts"]["coverage"],
                       gut_call=whole["gut_call"]["interview"], reply=whole, corrected=fixed, checks=checks, llm_call_id=reply.llm_call_id)
    except Exception as e:                           # recorded, and the run goes on
        outcome["error"] = error_said(conn, e)
        outcome["stop"] = getattr(e, "reason", None)
    row = conn.execute("SELECT id, tokens_out FROM llm_call WHERE id > ? ORDER BY id DESC LIMIT 1", (before,)).fetchone()
    calls, cost = _spent_since(conn, before)         # every call it made, a reply asked again or stopped included (issue 896)
    outcome.update(seconds=round(time.monotonic() - started, 1), cost=cost, calls=calls,
                   tokens_out=row["tokens_out"] if row else None, llm_call_id=row["id"] if row else None)
    return outcome


def gap(repeats: list[dict]) -> float | None:
    """The highest score less the lowest, over one page's repeats: None with fewer than two scores (§2.6)."""
    scores = [r["score"] for r in repeats if r["score"] is not None]
    return round(max(scores) - min(scores), 1) if len(scores) > 1 else None


@keeps_replies
def bench_review(*, model: str | None, effort: str | None, repeat: int, label: str, path: str | Path, runs: list[str | Path] = (),
                 posting_ids: list[int] | None = None, cases: str | Path | None = None, root: str | Path = BENCH_DIR,
                 engine: str = "v1", cap: float | None = None, ask: Callable[[], bool] = lambda: False, out: TextIO,
                 first_run_all: bool = False) -> int:
    """Score each page with recruiter_review `repeat` times (§2.6). The database is read only for past calls. With
    `engine` "typed", live's typed review instead (bench_review_typed, issue 195). A recruiter_review that has never
    answered goes to the first posting's pages alone, unless `first_run_all` (issue 890)."""
    if refused := engine_refusal(engine, model, effort, cases, cap):
        print(refused, file=out)
        return 1
    if engine == "typed":
        return bench_review_typed(repeat=repeat, label=label, path=path, runs=runs, posting_ids=posting_ids, cap=cap, root=root, ask=ask,
                                  out=out, first_run_all=first_run_all)
    root, pol = Path(root), llm.policy()
    if refused := _refusal(pol, label, root, [(model, effort)], path) or thinking_refusal(pol, "recruiter_review", model, effort):
        print(refused, file=out)
        return 1
    if repeat < 1:
        print("--repeat must be 1 or more", file=out)
        return 1
    try:
        pages = pages_from_runs(list(runs), posting_ids) + (pages_from_cases(cases) if cases else [])
        review_checks.ready(tailor.CONFIG / "latex")  # the checks in code, before any call (§2.6)
    except (OSError, ValueError) as e:
        print(e, file=out)
        return 1
    if not pages:
        print("no page to score: nothing sent", file=out)
        return 1
    pages, first = first_run(pages, ["recruiter_review"], path=path, root=root, everything=first_run_all, out=out,
                             name=_page_name, key=lambda p: p["posting_id"])
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = history(path, src)
        lists = {}                                   # posting id -> its one list, so every page of it is scored against the same items
        for page in pages:
            if page["posting_id"] is not None:
                lists[page["posting_id"]] = lists.get(page["posting_id"]) or page["items"] or source_items(src, page["posting_id"])
    finally:
        src.close()
    unlisted = {p["posting_id"]: p["fields"]["jd"] for p in pages if p["posting_id"] is not None and not lists[p["posting_id"]]}
    guess = estimate_review([p["fields"] for p in pages], pol, model, repeat, seen, list(unlisted.values()))
    print(f"bench-review {label}: {len(pages)} pages, {repeat} each, recruiter_review on {model} {effort}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "review", "label": label, "source": str(path), "at_most": at_most(guess), "config": {"model": model, "effort": effort, "repeat": repeat},
           "prompt_hashes": _prompt_hashes("recruiter_review", "posting_requirements"),
           "schema_hashes": schema_hashes("recruiter_review", "posting_requirements"), "requirements": {}, "pages": [],
           "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": at_most(guess), "models": {"recruiter_review": model}, "effort": {"recruiter_review": effort}}):
            list_errors: dict[int, str] = {}
            for posting_id, jd in unlisted.items():
                try:
                    lists[posting_id] = review.quoted_requirements(jd, conn=scratch, job_id=None).fields["items"]
                except Exception as e:               # its pages record the error, and the run goes on
                    list_errors[posting_id] = f"no requirement list: {error_said(scratch, e)}"
                    print(f"  posting {posting_id}: {list_errors[posting_id]}", file=out)
            run["requirements"] = {str(pid): items for pid, items in lists.items()}
            for page in pages:
                repeats, stop = [], None
                items = lists.get(page["posting_id"], page["items"])
                fields = {**page["fields"], "requirements": review_inputs.requirements_field(items)}
                while len(repeats) < repeat and not stop:
                    repeats.append(review_once(scratch, fields, items, len(repeats) + 1, page["bullets"], title=page.get("title")) if items else
                                   {"score": None, "verdict": None, "coverage": None, "error": list_errors.get(page["posting_id"], "no requirement list"), "gut_call": None, "seconds": 0, "cost": 0, "tokens_out": None})
                    stop = _stop_reason(repeats[-1].pop("stop", None))
                run["pages"].append({k: page[k] for k in ("page", "tailor_label", "posting_id")}
                                    | {"repeats": repeats, "gap": gap(repeats), "unmatched_bullets": page["unmatched"], "bank": page["bank"]})
                _write_run(folder, run)
                print(f"  {page['page']}: " + ", ".join(f"{r['score']} {r['verdict']}" if r["error"] is None else r["error"] for r in repeats)
                      + f"; gap {gap(repeats)}" + (f"; {page['unmatched']} bullets matched no bank text" if page["unmatched"] else ""), file=out)
                if stop:
                    print(f"stopped: {stop}; {folder / 'run.json'} has what ran", file=out)
                    run["stopped"] = stop
                    _write_run(folder, run, final=True)
                    return 1
    finally:
        scratch.close()
    _write_run(folder, run, final=True)
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


# ---------------------------------------------------------------- bench-review --engine typed (§2.6, issue 195)


REVIEW_ENGINES = ("v1", "typed")                     # what bench-review reviews with: v1's recruiter_review, or live's typed review


def engine_refusal(engine: str, model: str | None, effort: str | None, cases, cap: float | None) -> str | None:
    """Why bench-review won't run these flags together, or None (issue 195): v1 needs --model and --effort and takes no
    --cap, as before; typed takes the policy's models and efforts, so it refuses both, and reads pages from --from only."""
    if engine not in REVIEW_ENGINES:
        return f"--engine {engine!r}: bench-review reads {' or '.join(REVIEW_ENGINES)}"
    if engine == "v1":
        if model is None or effort is None:
            return "--engine v1 needs --model and --effort, recruiter_review's"
        return "--cap goes with --engine typed" if cap is not None else None
    if model is not None or effort is not None:
        return ("refused: --engine typed uses the policy's models and efforts for its prompts, as live's review does; "
                "drop --model and --effort, and put any other in a --policy FILE")
    if cases:
        return "--cases goes with --engine v1: the typed review reads a posting's list from --db, and a case has no posting"
    if cap is not None and cap <= 0:
        return "--cap must be above 0"
    return None


def bench_postings(src: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    """Each posting's row in the source, with its company's name and its stored list as live's review reads it: the
    `requirement_list` column whole and its source, None where the source has no such column (issue 195)."""
    columns = {r[1] for r in src.execute("PRAGMA table_info(posting)")}
    listed = [c for c in ("requirement_list", "requirement_list_source", "requirement_list_model", "requirement_list_prompt_hash") if c in columns]
    marks = ", ".join("?" * len(ids)) or "NULL"
    found = {}
    for r in src.execute(f"""SELECT {', '.join(f'p.{c}' for c in (*POSTING_COLUMNS, *listed))}, c.name AS company FROM posting p
                             LEFT JOIN company c ON c.id = p.company_id WHERE p.id IN ({marks})""", ids):
        row = dict(r)
        row["requirement_list"] = json.loads(row.get("requirement_list") or "[]")
        found[row["id"]] = row
    return found


def needs_list(posting: dict, pol: dict) -> bool:
    """Does live's review get this posting a list before it reviews (review.posting_list): with extraction on, any list
    that isn't the extractor's, an extractor's empty list read as it stands; without it, no stored list at all (issue 195)."""
    if llm.extraction_on(pol):
        return posting.get("requirement_list_source") != "extractor"
    return not posting["requirement_list"]


def estimate_lists(postings: list[dict], pol: dict) -> dict:
    """What getting those postings their lists costs, as live gets them: requirement extraction with the policy's escalation
    and core votes (estimate_extract), or with extraction off one posting_requirements call each, at a quarter of
    max_tokens, worst at max_tokens (issue 195)."""
    zero = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}
    if not postings:
        return zero
    if llm.extraction_on(pol):
        return estimate_extract([p["jd_text"] for p in postings], pol, escalation=llm.requirement_escalation(pol),
                                core_votes=llm.requirement_core_votes(pol))
    rates, ceiling = llm.price(pol, llm.knob(pol, "models", "posting_requirements")), llm.knob(pol, "max_tokens", "posting_requirements")
    _, body = llm.load("posting_requirements")
    tokens = sum(_tokens("".join(llm.fill(body, {"jd": p["jd_text"]}))) + schema_tokens("posting_requirements") for p in postings)
    priced = lambda out: {"calls": float(len(postings)), "output": len(postings) * out,
                          "dollars": (tokens * rates["input"] + len(postings) * out * rates["output"]) / 1_000_000}
    return {"expected": priced(ceiling / 4), "worst": priced(ceiling)}


def bank_entries(fields: dict, page: dict, latex: Path) -> tuple[str, list[dict]]:
    """The page's bank bullets as review_typed asks item_clear of them: their family's bank block, and each entry."""
    family = review_inputs.variant_family(page["letter"], latex, review.CONFIG / "latex")
    context = review_inputs.family_block(family, review_inputs.bank_block(latex))
    keyed = review_inputs.keyed_items(fields, page["bullets"])
    entries = review.item_entries(keyed, page["bullets"], review_checks.bank_of(latex), set(), review.block_ids(context))
    return context, [e for e in entries if e["kind"] == "bullet" and e["scope"] == "bank"]


def bank_cached(conn: sqlite3.Connection, fields: dict, page: dict, latex: Path) -> bool:
    """Does `conn` hold every bank bullet's clarity verdict this page's review would read, under today's stamp, so the
    review asks the bank nothing: three votes each, or under policy.review_votes adaptive two that settle it (issue 195)."""
    context, entries = bank_entries(fields, page, latex)
    stamp = review.cache_stamp("item_clear", context, "typed")
    adaptive = llm.review_votes() == "adaptive"
    for e in entries:
        try:
            votes = review.cached_votes(conn, "clear", e["hash"], stamp)
        except sqlite3.OperationalError:             # a source from before the review's tables: nothing cached
            return False
        if not (len(votes) == review.VOTES or (adaptive and len(votes) >= review.ADAPTIVE_VOTES and review.clear_settled(votes))):
            return False
    return True


def estimate_bench_typed(pages: list[dict], pol: dict, seen: dict, repeat: int, cached: set, lists: list[dict]) -> dict:
    """What a typed bench-review would send and cost (issue 195): every page's typed review `repeat` times as the
    calibration estimate counts it (estimate_typed, three votes a question), a bank's clarity fill only where the copy's
    cache lacks a verdict a page reads (`cached`, each (latex, letter) whose pages it covers), and the lists live would get
    first (estimate_lists)."""
    guess = estimate_typed([p for p in pages for _ in range(repeat)], pol, seen, filled=cached)
    extra = estimate_lists(lists, pol)
    return {**guess, **{k: {f: guess[k][f] + extra[k][f] for f in ("calls", "output", "dollars")} for k in ("expected", "worst")}}


def copy_clarity_cache(src: sqlite3.Connection, scratch: sqlite3.Connection) -> int:
    """The source's bank clarity verdicts into the scratch database, each with the stamp of the call that gave it and no
    cost, so the run's spending cap counts only its own calls (issue 195). Returns how many verdict rows."""
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "review_item" not in tables:
        return 0
    item_cols = [c for c in (r[1] for r in src.execute("PRAGMA table_info(review_item)"))
                 if c != "id" and c in {r[1] for r in scratch.execute("PRAGMA table_info(review_item)")}]
    rows = [dict(r) for r in src.execute(f"SELECT {', '.join(item_cols)} FROM review_item WHERE scope = 'bank' AND factor IN (?, ?)",
                                         ("clear", "clear" + review.MODEL))]
    call_ids = sorted({r["llm_call_id"] for r in rows})
    call_cols = [c for c in ("id", "prompt", "prompt_hash", "model", "created_at", "thinking", "effort", "schema_hash")
                 if c in {r[1] for r in src.execute("PRAGMA table_info(llm_call)")}]
    calls = [dict(r) for r in src.execute(f"SELECT {', '.join(call_cols)} FROM llm_call WHERE id IN ({', '.join('?' * len(call_ids))})",
                                          call_ids)] if call_ids else []
    with db.transaction(scratch):
        for c in calls:
            c["cost"] = 0.0                          # spent before this run: outside its cap and its spend
            scratch.execute(f"INSERT INTO llm_call ({', '.join(c)}) VALUES ({', '.join('?' * len(c))})", list(c.values()))
        for r in rows:
            scratch.execute(f"INSERT INTO review_item ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))
    return len(rows)


def _spent_since(conn: sqlite3.Connection, before: int) -> tuple[int, float]:
    row = conn.execute("SELECT count(*), COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call WHERE id > ?", (before,)).fetchone()
    return row[0], row[1]


def _last_call(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT max(id) FROM llm_call").fetchone()[0] or 0


def typed_outcome(stored: dict) -> dict:
    """What one typed review stores in a bench run (issue 195): the verdict, the plain and reachable scores, the blocks,
    the must-revise fixes and the items missing or only named (`partial`)."""
    computed, view = stored["computed"], stored.get("view") or {}
    found = lambda answer: [{"id": q["id"], "text": q["text"], "type": q["type"], "section": q["section"], "core": q["core"]}
                            for q in view.get("requirements", []) if q["answer"] == answer]
    return {"verdict": computed["verdict"], "score": computed["score"], "reachable": computed.get("reachable"),
            "blocks": computed.get("blocks") or [], "must_revise": [f for f in view.get("fixes", []) if f.get("must_revise")],
            "missing": found("missing"), "partial": found("named"), "uncovered_core": computed.get("uncovered_core") or [],
            "unanswered": stored.get("unanswered") or []}


def review_once_typed(conn: sqlite3.Connection, page: dict, items: list[dict], latex: Path, folder: Path, vote: int) -> dict:
    """One typed review of a bench page into the scratch database, as live's review_page runs it, against the posting's
    list: its outcome (typed_outcome), calls, cost and seconds, or the error; the whole stored review in
    `reviews/<page>-<vote>.json` beside run.json (issue 195)."""
    before, started = _last_call(conn), time.monotonic()
    outcome: dict = {"verdict": None, "score": None, "error": None}
    try:
        fields = review_inputs.fields(page["letter"], page["pdf"].with_suffix(".tex"), page["pdf"], page["jd"], latex, requirements=items,
                                      plan=page["plan"])
        stored = review.review_typed(conn, None, fields=fields, page=page["bullets"], items=items, latex=latex, title=page.get("title"),
                                     posting_id=page["posting_id"], letter=page["letter"], keep_view=True)
        outcome.update(typed_outcome(stored))
        file = folder / "reviews" / f"{page['page'].replace('/', '-')}-{vote}.json"
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
        outcome["review_file"] = str(file.relative_to(folder))
    except Exception as e:                           # recorded, and the run goes on unless it was the cap or the connection
        outcome["error"] = error_said(conn, e)
        outcome["stop"] = getattr(e, "reason", None)
    calls, cost = _spent_since(conn, before)
    return {**outcome, "calls": calls, "cost": cost, "seconds": round(time.monotonic() - started, 1)}


@keeps_replies
def bench_review_typed(*, repeat: int, label: str, path: str | Path, runs: list[str | Path], posting_ids: list[int] | None,
                       cap: float | None, root: str | Path, ask: Callable[[], bool], out: TextIO, first_run_all: bool = False) -> int:
    """bench-review --engine typed (§2.6, issue 195): each landed page of the --from runs reviewed `repeat` times by live's
    typed review, on the policy's models and efforts (and a --policy file's lines), against its posting's list from the
    source, a posting live would get a list for first getting one in scratch, the bank's clarity verdicts read from the
    source's cache. Refused above --cap before asking; the run stops at the cap or its at-most, whichever is lower."""
    root, pol = Path(root), llm.policy()
    if missing := llm.typed_entry_errors(pol):
        print("the typed review needs these lines under policy: in config/profile.yaml or a --policy file:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    prompts = llm.TYPED_CALLS
    models = {p: llm.knob(pol, "models", p) for p in prompts}
    efforts = {p: (pol.get("effort") or {}).get(p) for p in prompts}
    if refused := _refusal(pol, label, root, [(models[p], efforts[p]) for p in prompts], path) or next(
            (r for p in prompts if (r := thinking_refusal(pol, p, models[p], efforts[p]))), None):
        print(refused, file=out)
        return 1
    if repeat < 1:
        print("--repeat must be 1 or more", file=out)
        return 1
    latex = tailor.CONFIG / "latex"
    try:
        pages = pages_from_runs(list(runs), posting_ids)
        review_checks.ready(latex)                   # the checks in code, before any call (§2.6)
    except (OSError, ValueError) as e:
        print(e, file=out)
        return 1
    if not pages:
        print("no page to review: nothing sent", file=out)
        return 1
    pages, first = first_run(pages, FIRST_TYPED, path=path, root=root, everything=first_run_all, out=out,
                             name=_page_name, key=lambda p: p["posting_id"])
    if (src := _source(path, out)) is None:
        return 1
    try:
        postings = bench_postings(src, sorted({p["posting_id"] for p in pages}))
        if gone := sorted({p["posting_id"] for p in pages} - set(postings)):
            print(f"postings {', '.join(map(str, gone))}: not in {path}, so no list to review against; nothing sent", file=out)
            return 1
        seen = {p: _usage(src, p) for p in prompts}
        todo = [p for p in postings.values() if needs_list(p, pol)]
        for page in pages:                           # the estimate's page block, on the list live would read where there is one
            known = postings[page["posting_id"]]["requirement_list"]
            items = extract.scored(known) if known and page["posting_id"] not in {p["id"] for p in todo} else page["items"]
            page["fields"] = review_inputs.fields(page["letter"], page["pdf"].with_suffix(".tex"), page["pdf"], page["jd"], latex,
                                                  requirements=items, plan=page["plan"])
            page["latex"] = latex
        covered = {(str(latex), letter) for letter in {p["letter"] for p in pages}
                   if all(bank_cached(src, p["fields"], p, latex) for p in pages if p["letter"] == letter)}
    finally:
        src.close()
    guess = estimate_bench_typed(pages, pol, seen, repeat, covered, todo)
    expected = guess["expected"]["dollars"]
    print(f"bench-review {label}: {len(pages)} pages, {repeat} each, the typed review on the policy's models "
          f"({', '.join(sorted(set(models.values())))}), review_votes {llm.review_votes(pol)}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    print(FIXES_HIGH, file=out)
    if todo:
        print(f"  {len(todo)} posting(s) get their requirement list first, as live's review would: counted above", file=out)
    if lacking := sorted({p["letter"] for p in pages if (str(latex), p["letter"]) not in covered}):
        said = f"variant {lacking[0]} lacks" if len(lacking) == 1 else f"variants {', '.join(lacking)} lack"
        print(f"  bank clarity verdicts read from the copy; {said} some, filled first as live would: counted above", file=out)
    else:
        print("  bank clarity verdicts read from the copy: every bank bullet these pages print is cached, none asked", file=out)
    if cap is not None and expected > cap:          # the expected figure, as bench-tailor's
        print(f"refused: about ${expected:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    stop_at = at_most(guess) if cap is None else min(cap, at_most(guess))
    if cap is not None:
        print(f"  --cap ${cap:.2f} against about ${expected:.2f} expected and at most ${at_most(guess):.2f}: once the spend "
              f"reaches ${stop_at:.2f} no call starts", file=out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "review", "label": label, "source": str(path), "at_most": at_most(guess), "expected": round(expected, 4), "spend_cap": stop_at,
           "config": {"engine": "typed", "repeat": repeat, "cap": cap, "models": models, "efforts": efforts,
                      "thinking": {p: (pol.get("thinking") or {}).get(p) for p in prompts}, "review_votes": llm.review_votes(pol)},
           "prompt_hashes": _prompt_hashes(*prompts, replies=TYPED_REPLY_MODELS),
           "schema_hashes": schema_hashes(*prompts, replies=TYPED_REPLY_MODELS), "requirements": {}, "lists": {}, "pages": [],
           "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with contextlib.closing(db.read_only(path)) as again:
            run["bank_verdicts_read"] = copy_clarity_cache(again, scratch)
        with llm.overlaid({"spend_cap": stop_at}):
            lists: dict[int, list[dict]] = {}
            list_errors: dict[int, str] = {}
            for pid, posting in postings.items():
                _copy_posting(scratch, {**posting, "requirements": posting["requirement_list"]}, route=False, listed=True)
                before = _last_call(scratch)
                try:
                    lists[pid] = review.requirement_list(scratch, pid, posting["jd_text"] or "", None)
                except Exception as e:               # its pages record the error, and the run goes on unless it was the cap
                    list_errors[pid] = f"no requirement list: {error_said(scratch, e)}"
                    print(f"  posting {pid}: {list_errors[pid]}", file=out)
                    stop = _stop_reason(getattr(e, "reason", None))
                calls, cost = _spent_since(scratch, before)
                run["lists"][str(pid)] = {"got": calls > 0, "source": db.get(scratch, "posting", pid)["requirement_list_source"],
                                          "calls": calls, "cost": cost, "error": list_errors.get(pid)}
                if stop:
                    break
            run["requirements"] = {str(pid): items for pid, items in lists.items()}
            _write_run(folder, run)
            for page in pages if not stop else []:
                repeats = []
                while len(repeats) < repeat and not stop:
                    if page["posting_id"] in lists:
                        repeats.append(review_once_typed(scratch, page, lists[page["posting_id"]], latex, folder, len(repeats) + 1))
                    else:
                        repeats.append({"verdict": None, "score": None, "error": list_errors.get(page["posting_id"], "no requirement list"),
                                        "calls": 0, "cost": 0, "seconds": 0})
                    stop = _stop_reason(repeats[-1].pop("stop", None))
                run["pages"].append({k: page[k] for k in ("page", "tailor_label", "posting_id", "title", "company")}
                                    | {"repeats": repeats, "gap": gap(repeats), "unmatched_bullets": page["unmatched"], "bank": page["bank"]})
                _write_run(folder, run)
                print(f"  {page['page']}: " + ", ".join(f"{r['verdict']} {r['score']}" if r["error"] is None else r["error"] for r in repeats)
                      + f"; ${sum(r['cost'] for r in repeats):.3f}", file=out)
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    print(f"spent ${run['spent']:.2f}", file=out)
    if stop:
        print(f"stopped: {stop}; {folder / 'run.json'} has what ran", file=out)
        return 1
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


# ---------------------------------------------------------------- review-suite (§2.6, Calibration)


def suite_summary(pages: list[dict], repeats: dict[str, list[dict]]) -> dict:
    """Each suite page's runs (n, mean, SD) and the suite's separation, from the scores that landed (§2.6)."""
    scores = {p["name"]: [r["score"] for r in repeats.get(p["name"], []) if r["score"] is not None] for p in pages}
    return {"pages": {p["name"]: {"kind": p["kind"], "gate": p["gate"], **review_suite.page_stats(scores[p["name"]])} for p in pages},
            **review_suite.separation(scores, {p["name"]: p["kind"] for p in pages})}


def suite_lines(summary: dict) -> list[str]:
    """The suite's table, a row per page with its runs, mean, SD, gap from the good page and separation, then the
    pooled SD and the headline in words; a gap is always printed, a weak page's beside the bad pages' (§2.6)."""
    fmt = lambda v: "-" if v is None else str(v) if isinstance(v, str) else f"{v:.2f}"
    rows = [["page", "kind", "runs", "mean", "SD", "gap", "separation"]]
    for name, s in summary["pages"].items():
        rows.append([name, s["kind"], str(s["n"]), fmt(s["mean"]), fmt(s["sd"]), fmt(summary["gaps"].get(name)),
                     fmt(summary["separations"].get(name)) if s["kind"] == "bad" else ""])
    return _table(rows) + [f"pooled run SD {fmt(summary['pooled_sd'])}; {summary['said']}"]


@keeps_replies
def review_suite_run(*, engine: str, runs: int, label: str, path: str | Path, suite: str | Path = SUITE, model: str | None = None,
                     effort: str | None = None, root: str | Path = BENCH_DIR, ask: Callable[[], bool] = lambda: False, out: TextIO,
                     bank_from: str | None = None, fresh_bank: bool = False, cap: float | None = None, pages: int | None = None,
                     first_run_all: bool = False) -> int:
    """Review every page of the fixed suite `runs` times, as bench-review does, the repeats going round the pages in
    turn so a run that stops leaves each page with nearly as many, and report each page's mean and SD and the
    separations (§2.6, The fixed suite). The model, effort and thinking are the policy's unless given; the database is
    read only for past calls. Writes out/bench/<label>/run.json, kind "suite". Engine typed measures the live review's
    swing instead (typed_suite_run, issue 168); `cap` and `pages` are its own."""
    root, pol = Path(root), llm.policy()
    if engine == "typed":
        return typed_suite_run(runs=runs, label=label, path=path, suite=suite, model=model, effort=effort, root=root, ask=ask, out=out,
                               bank_from=bank_from, fresh_bank=fresh_bank, cap=cap, pages=pages, first_run_all=first_run_all)
    if engine not in ENGINES:
        print(f"engine {engine!r}: only {', '.join((*ENGINES, 'typed'))} runs", file=out)
        return 1
    if cap is not None or pages is not None:
        print("--cap and --pages go with --engine typed", file=out)
        return 1
    if engine == "v2":
        return v2_suite_run(runs=runs, label=label, path=path, suite=suite, model=model, effort=effort, root=root, ask=ask, out=out,
                            bank_from=bank_from, fresh_bank=fresh_bank, first_run_all=first_run_all)
    if bank_from or fresh_bank:
        print("--bank-from and --fresh-bank are the v2 engine's: v1 has no bank cache", file=out)
        return 1
    model = model or llm.knob(pol, "models", "recruiter_review")
    effort = effort or (pol.get("effort") or {}).get("recruiter_review")
    if refused := _refusal(pol, label, root, [(model, effort)], path) or thinking_refusal(pol, "recruiter_review", model, effort):
        print(refused, file=out)
        return 1
    if runs < 1:
        print("--runs must be 1 or more", file=out)
        return 1
    try:
        pages = review_suite.load_suite(suite)
        for latex in {p["latex"] for p in pages}:
            review_checks.ready(latex, strict=False)   # the checks in code, before any call; a frozen bank's ledger (§2.6)
    except (OSError, ValueError, KeyError) as e:
        print(f"{suite}: {e}", file=out)
        return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = history(path, src)
    finally:
        src.close()
    filled = {p["name"]: {**p["fields"], "requirements": review_inputs.requirements_field(p["items"])} for p in pages}
    bullets = {p["name"]: review_inputs.resolve_bullets(review_inputs.parse_page_bullets(p["fields"]["page_bullets"]), p["latex"] / "bullets.tex")
               for p in pages}
    sent, first = first_run(pages, ["recruiter_review"], path=path, root=root, everything=first_run_all, out=out,
                            unit="page", name=lambda p: f"page {p['name']}")
    guess = estimate_review([filled[p["name"]] for p in sent], pol, model, runs, seen)
    thinking = (pol.get("thinking") or {}).get("recruiter_review")
    print(f"review-suite {label}: {len(sent)} pages, {runs} runs each, engine {engine}, recruiter_review on {model} "
          f"{effort or 'the model default effort'}, thinking {thinking or 'the model default'}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    for name, (_, unmatched) in bullets.items():
        if unmatched:
            print(f"  {name}: {unmatched} bullet{'' if unmatched == 1 else 's'} matched no bank text and keep their page keys", file=out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "suite", "label": label, "source": str(path), "at_most": at_most(guess),
           "config": {"engine": engine, "model": model, "effort": effort, "thinking": thinking, "runs": runs, "suite": str(suite)},
           "suite_sha256": review_suite.sha(suite), "prompt_hashes": _prompt_hashes("recruiter_review"),
           "schema_hashes": schema_hashes("recruiter_review"),
           "pages": [{"page": p["name"], "kind": p["kind"], "gate": p["gate"], "unmatched_bullets": bullets[p["name"]][1],
                      "bank": bank_source(p["latex"]), "repeats": []} for p in pages], "first_run": first}
    repeats = {p["name"]: entry["repeats"] for p, entry in zip(pages, run["pages"])}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        overlay = {"spend_cap": at_most(guess), "models": {"recruiter_review": model}, **({"effort": {"recruiter_review": effort}} if effort else {})}
        with llm.overlaid(overlay):
            for vote in range(1, runs + 1):          # round the pages, a repeat of each, then the next
                for page in sent:
                    done = repeats[page["name"]]
                    done.append(review_once(scratch, filled[page["name"]], page["items"], vote, bullets[page["name"]][0], page["latex"],
                                            title=page["title"], frozen=True))
                    stop = _stop_reason(done[-1].pop("stop", None))
                    for entry in run["pages"]:
                        entry["gap"] = gap(entry["repeats"])
                    run["summary"] = suite_summary(pages, repeats)
                    _write_run(folder, run)
                    if stop:
                        break
                if stop:
                    break
    finally:
        scratch.close()
    for name, done in repeats.items():
        print(f"  {name}: " + (", ".join(f"{r['score']}" if r["error"] is None else r["error"] for r in done) or "no run"), file=out)
    for line in suite_lines(run["summary"]):
        print(line, file=out)
    if stop:
        run["stopped"] = stop
        left_out(run)
    _write_run(folder, run, final=True)
    if stop:
        print(f"stopped: {stop}; the table is what ran, and {folder / 'run.json'} has it", file=out)
        return 1
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


def left_out(run: dict) -> None:
    """A stopped suite run's pages it never sent marked `left_out`, so a reader tells a page left out from one whose
    repeats failed (issue 1135)."""
    for entry in run["pages"]:
        if not entry["repeats"]:
            entry["left_out"] = True


# ---------------------------------------------------------------- review-suite --engine typed: the review's swing (§2.6, issue 168)

SWING_LINE = 5.0                                     # Fable's line (Robin, Nov 17): a swing over 5 points shows no score
SUITE_LETTER = re.compile(r"([a-e])-")               # a suite base is named for its variant's letter first: c-today is C's page


def suite_letter(base: str) -> str:
    """The variant a suite base prints, from its name (`c-today`, variant C's page, §2.6, The fixed suite), which the
    typed review's clarity reader hires for; ValueError for a base named no variant's letter, never a default (rule 6)."""
    if not (m := SUITE_LETTER.match(base)):
        raise ValueError(f"suite base {base!r} names no variant: the typed review's clarity reader needs one (§2.6)")
    return m[1].upper()


def typed_suite_pages(loaded: list[dict]) -> list[dict]:
    """The suite's pages as the typed review reads them (issue 168): the variant from the base's name, the bullets
    resolved in the suite's bank, the fields' requirements from the page's items, each item its ID (R1..). The suite's
    items carry no type, so the review asks each as technical (review_typed.scored_items)."""
    pages = []
    for p in loaded:
        bullets, unmatched = review_inputs.resolve_bullets(review_inputs.parse_page_bullets(p["fields"]["page_bullets"]), p["latex"] / "bullets.tex")
        items = [{**it, "id": rid} for rid, it in zip(review_score.item_ids(p["items"]), p["items"])]
        pages.append({**p, "letter": suite_letter(p["base"]), "items": items, "bullets": bullets, "unmatched": unmatched,
                      "fields": {**p["fields"], "requirements": review_inputs.requirements_field(items)}})
    return pages


def typed_suite_outcome(stored: dict) -> dict:
    """What one typed review of a suite page keeps for the swing (issue 168): the verdict, the plain score and the
    reachable one, the blocks, each requirement item's answer and each bullet's clarity answer, by ID or key."""
    computed, view = stored["computed"], stored.get("view") or {}
    reach = computed.get("reachable")
    return {"verdict": computed["verdict"], "score": computed["score"],
            "reachable": reach.get("plain") if isinstance(reach, dict) else reach,
            "blocks": sorted({b.get("block") for b in computed.get("blocks") or [] if isinstance(b, dict)} - {None}),
            "items": {q["id"]: q["answer"] for q in view.get("requirements", [])},
            "item_texts": {q["id"]: q.get("text") for q in view.get("requirements", [])},
            "clear": {b["key"]: (b.get("clear") or {}).get("answer") for b in view.get("bullets", [])},
            "unanswered": stored.get("unanswered") or []}


def review_once_typed_suite(conn: sqlite3.Connection, page: dict, folder: Path, vote: int) -> dict:
    """One typed review of a suite page into the scratch database, as calibrate-review's typed run calls it (the frozen
    bank, no posting): its outcome (typed_suite_outcome), calls, cost and seconds, or the error; the whole stored review
    in `reviews/<page>-<run>.json` beside run.json (issue 168)."""
    before, started = _last_call(conn), time.monotonic()
    outcome: dict = {"verdict": None, "score": None, "error": None}
    try:
        stored = review.review_typed(conn, None, fields=page["fields"], page=page["bullets"], items=page["items"], latex=page["latex"],
                                     title=page["title"], posting_id=None, strict=False, also=(tailor.CONFIG / "latex",), keep_view=True,
                                     letter=page["letter"])
        outcome.update(typed_suite_outcome(stored))
        file = folder / "reviews" / f"{page['name']}-{vote}.json"
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
        outcome["review_file"] = str(file.relative_to(folder))
    except Exception as e:                           # recorded, and the run goes on unless it was the cap or the connection
        outcome["error"] = error_said(conn, e)
        outcome["stop"] = getattr(e, "reason", None)
    calls, cost = _spent_since(conn, before)
    return {**outcome, "calls": calls, "cost": cost, "seconds": round(time.monotonic() - started, 1)}


def _flips(done: list[dict], field: str) -> dict:
    """{ID: each scored run's answer, in run order} for every ID whose answer was not the same in every scored run."""
    ids = sorted({k for r in done for k in r[field]}, key=lambda k: (len(k), k))
    return {k: [r[field].get(k) for r in done] for k in ids if len({r[field].get(k) for r in done}) > 1}


def swing(repeats: list[dict]) -> dict:
    """One page's swing over its scored runs (issue 168): the plain score's n, mean, SD (None under two runs), lowest,
    highest and range; the reachable score's mean and SD; each verdict's count and `verdict_off`, the runs whose verdict
    is not the page's most common one (the first to reach that count on a tie), so 0 is a verdict that never changed;
    and the requirement items and bullets whose answer changed between runs, with each run's answer (`flipped_items`,
    `flipped_bullets`)."""
    done = [r for r in repeats if r.get("error") is None and r.get("score") is not None]
    scores = [r["score"] for r in done]
    reach = [r["reachable"] for r in done if r.get("reachable") is not None]
    verdicts = [r["verdict"] for r in done]
    counts: dict = {}
    for v in verdicts:
        counts[v] = counts.get(v, 0) + 1
    common = max(counts, key=lambda v: (counts[v], -verdicts.index(v))) if counts else None
    texts = {k: t for r in done for k, t in (r.get("item_texts") or {}).items()}
    items = _flips(done, "items")
    return {**review_suite.page_stats(scores), "low": min(scores, default=None), "high": max(scores, default=None),
            "range": round(max(scores) - min(scores), review_suite.DIGITS) if scores else None,
            "reachable": {k: v for k, v in review_suite.page_stats(reach).items() if k != "n"},
            "verdicts": counts, "verdict_off": sum(v != common for v in verdicts),
            "flipped_items": {k: {"text": texts.get(k), "answers": a} for k, a in items.items()},
            "flipped_bullets": _flips(done, "clear"), "errors": len(repeats) - len(done)}


def swing_summary(swings: dict[str, dict]) -> dict:
    """The run's headline (issue 168): the largest SD and the largest range among the pages, and the pages over Fable's
    5-point line by either."""
    sds = {n: s["sd"] for n, s in swings.items() if s["sd"] is not None}
    ranges = {n: s["range"] for n, s in swings.items() if s["range"] is not None and s["n"] >= review_suite.MIN_RUNS}
    return {"largest_sd": max(sds.values(), default=None), "largest_range": max(ranges.values(), default=None), "line": SWING_LINE,
            "over_line": [n for n in swings if (sds.get(n) or 0) > SWING_LINE or (ranges.get(n) or 0) > SWING_LINE]}


def swing_lines(swings: dict[str, dict], summary: dict) -> list[str]:
    """The swing table, a row per page (runs, mean, SD, range, the reachable score's mean and SD, the verdicts and the
    runs off the most common one, how many items and bullets flipped), then each flip with each run's answer, then the
    headline against Fable's line."""
    fmt = lambda v: "-" if v is None else f"{v:.2f}"
    rows = [["page", "runs", "mean", "SD", "range", "reachable", "verdicts", "off", "flipped"]]
    for name, s in swings.items():
        rows.append([name, str(s["n"]), fmt(s["mean"]), fmt(s["sd"]), "-" if s["range"] is None else f"{fmt(s['low'])} to {fmt(s['high'])} ({fmt(s['range'])})",
                     f"{fmt(s['reachable']['mean'])} SD {fmt(s['reachable']['sd'])}",
                     ", ".join(f"{v} {c}" for v, c in s["verdicts"].items()) or "-", str(s["verdict_off"]),
                     f"{len(s['flipped_items'])} items, {len(s['flipped_bullets'])} bullets"])
    lines = _table(rows)
    for name, s in swings.items():
        for rid, f in s["flipped_items"].items():
            lines.append(f"  {name} {rid} ({(f['text'] or '')[:TITLE_CHARS * 2]}): {', '.join(map(str, f['answers']))}")
        for key, answers in s["flipped_bullets"].items():
            lines.append(f"  {name} {key} clear: {', '.join(map(str, answers))}")
    if summary["largest_sd"] is None:
        lines.append("one run per page: no SD and no swing")
    else:
        over = summary["over_line"]
        lines.append(f"largest SD {fmt(summary['largest_sd'])}, largest range {fmt(summary['largest_range'])}; the line is a swing over "
                     f"{summary['line']:g} points: " + (f"over it on {', '.join(over)}" if over else "no page over it"))
    return lines


@keeps_replies
def typed_suite_run(*, runs: int, label: str, path: str | Path, suite: str | Path, model: str | None, effort: str | None, root: Path,
                    ask: Callable[[], bool], out: TextIO, bank_from: str | None, fresh_bank: bool, cap: float | None,
                    pages: int | None, first_run_all: bool = False) -> int:
    """review-suite --engine typed (§2.6, the review's swing; issue 168): each suite page, or the first `pages` of them,
    reviewed `runs` times by live's typed review on the policy's models and efforts (and a --policy file's lines), the
    repeats going round the pages; per page the score's mean, SD and range, how often the verdict changed and which
    items flipped. The estimate prints before any call; refused above --cap, the run stops at the lower of it and the
    at-most."""
    pol = llm.policy()
    if model is not None or effort is not None:
        print("refused: --engine typed uses the policy's models and efforts for its prompts, as live's review does; "
              "drop --model and --effort, and put any other in a --policy FILE", file=out)
        return 1
    if bank_from or fresh_bank:
        print("--bank-from and --fresh-bank are the v2 engine's: the typed review fills the bank once a run, as live caches it", file=out)
        return 1
    if missing := llm.typed_entry_errors(pol):
        print("the typed review needs these lines under policy: in config/profile.yaml or a --policy file:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    prompts = llm.TYPED_CALLS
    models = {p: llm.knob(pol, "models", p) for p in prompts}
    efforts = {p: (pol.get("effort") or {}).get(p) for p in prompts}
    if refused := _refusal(pol, label, root, [(models[p], efforts[p]) for p in prompts], path) or next(
            (r for p in prompts if (r := thinking_refusal(pol, p, models[p], efforts[p]))), None):
        print(refused, file=out)
        return 1
    if runs < 1:
        print("--runs must be 1 or more", file=out)
        return 1
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    try:
        loaded = review_suite.load_suite(suite)
        if pages is not None and not 1 <= pages <= len(loaded):
            print(f"--pages must be 1 to {len(loaded)}, the suite's pages", file=out)
            return 1
        chosen = typed_suite_pages(loaded[:pages])
        for latex in {p["latex"] for p in chosen}:
            review_checks.ready(latex, strict=False)   # the checks in code, before any call; a frozen bank's ledger (§2.6)
    except (OSError, ValueError, KeyError) as e:
        print(f"{suite}: {e}", file=out)
        return 1
    chosen, first = first_run(chosen, FIRST_TYPED, path=path, root=root, everything=first_run_all, out=out, unit="page",
                              name=lambda p: f"page {p['name']}")
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = {p: _usage(src, p) for p in prompts}
    finally:
        src.close()
    guess = estimate_typed([p for _ in range(runs) for p in chosen], pol, seen)
    expected = guess["expected"]["dollars"]
    print(f"review-suite {label}: {len(chosen)} of {len(loaded)} pages, {runs} runs each, engine typed on the policy's models "
          f"({', '.join(sorted(set(models.values())))}), review_votes {llm.review_votes(pol)}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    print("  the estimate counts three votes a question and the bank's clarity filled once a variant, as the calibration estimate does",
          file=out)
    print(FIXES_HIGH, file=out)                      # review_fixes counted on every page, an upper bound (issue 1135)
    for p in chosen:
        if p["unmatched"]:
            print(f"  {p['name']}: {p['unmatched']} bullet{'' if p['unmatched'] == 1 else 's'} matched no bank text and keep their page keys",
                  file=out)
    if cap is not None and expected > cap:
        print(f"refused: about ${expected:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    stop_at = at_most(guess) if cap is None else min(cap, at_most(guess))
    if cap is not None:
        print(f"  --cap ${cap:.2f} against about ${expected:.2f} expected and at most ${at_most(guess):.2f}: once the spend "
              f"reaches ${stop_at:.2f} no call starts", file=out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "suite", "label": label, "source": str(path), "at_most": at_most(guess), "expected": round(expected, 4), "spend_cap": stop_at,
           "config": {"engine": "typed", "runs": runs, "pages": len(chosen), "cap": cap, "suite": str(suite), "models": models,
                      "efforts": efforts, "thinking": {p: (pol.get("thinking") or {}).get(p) for p in prompts},
                      "review_votes": llm.review_votes(pol)},
           "suite_sha256": review_suite.sha(suite), "prompt_hashes": _prompt_hashes(*prompts, replies=TYPED_REPLY_MODELS),
           "schema_hashes": schema_hashes(*prompts, replies=TYPED_REPLY_MODELS),
           "pages": [{"page": p["name"], "kind": p["kind"], "gate": p["gate"], "letter": p["letter"], "unmatched_bullets": p["unmatched"],
                      "bank": bank_source(p["latex"]), "repeats": []} for p in chosen], "first_run": first}
    entries = {p["name"]: e for p, e in zip(chosen, run["pages"])}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": stop_at}):
            for vote in range(1, runs + 1):          # round the pages, a review of each, then the next
                for page in chosen:
                    entry = entries[page["name"]]
                    entry["repeats"].append(review_once_typed_suite(scratch, page, folder, vote))
                    stop = _stop_reason(entry["repeats"][-1].pop("stop", None))
                    entry["swing"] = swing(entry["repeats"])
                    run["summary"] = swing_summary({n: e["swing"] for n, e in entries.items() if "swing" in e})
                    _write_run(folder, run)
                    if stop:
                        break
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    for name, entry in entries.items():
        print(f"  {name}: " + (", ".join(f"{r['verdict']} {r['score']}" if r["error"] is None else r["error"] for r in entry["repeats"])
                               or "no run"), file=out)
    swings = {n: e["swing"] for n, e in entries.items() if "swing" in e}
    for line in swing_lines(swings, run.get("summary") or swing_summary(swings)):
        print(line, file=out)
    print(f"spent ${run['spent']:.2f}", file=out)
    if stop:
        print(f"stopped: {stop}; the table is what ran, and {folder / 'run.json'} has it", file=out)
        return 1
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


# ---------------------------------------------------------------- bench-report


def load_run(path: str | Path) -> dict:
    run = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(run, dict) or run.get("kind") not in ("tailor", "review"):
        raise ValueError(f"{path}: not a bench run")
    return run


def _table(rows: list[list[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _fmt(value: float | None, pattern: str = "{:.1f}") -> str:
    return "-" if value is None else pattern.format(value)


def _config(run: dict) -> str:
    c = run["config"]
    if c.get("engine") == "typed":
        return (f"{run['label']}: the typed review on {', '.join(sorted(set((c.get('models') or {}).values())))}, "
                f"review_votes {c.get('review_votes')}, {c['repeat']} each"
                + (f", policy lines {llm.lines_text(run['policy_lines'])}" if run.get("policy_lines") else ""))
    return (f"{run['label']}: {c['model']} {c['effort']}" + (f", judge {c['judge_model']} {c.get('judge_effort') or ''}".rstrip() if c.get("judge_model") else "")
            + (f", rewrites {'on' if c['rewrites'] else 'off'}" if "rewrites" in c else "")
            + (f", policy lines {llm.lines_text(run['policy_lines'])}" if run.get("policy_lines") else ""))


def _tailor_cell(result: dict | None) -> str:
    if result is None:
        return "-"
    what = result["outcome"] if result["outcome"] == "landed" else f"{result['outcome']} ({result['reason']})"
    return f"{what}, {result['passes']}p, ${result['cost']:.3f}, {result['seconds']:.0f}s"


def tailor_report(runs: list[dict]) -> list[str]:
    """Per posting and per config, with the means, the variants and the failures (§2.6)."""
    ids = list(dict.fromkeys(r["posting_id"] for run in runs for r in run["results"]))
    by_run = [{r["posting_id"]: r for r in run["results"]} for run in runs]
    named = {r["posting_id"]: r for run in runs for r in run["results"]}
    head = lambda pid: f"{pid} {named[pid]['company'] or ''}: {' '.join((named[pid]['title'] or '').split())[:TITLE_CHARS]}"
    lines = ["Tailor runs:"] + [f"  {_config(run)}" for run in runs]
    rows = [["posting", *[run["label"] for run in runs]]]
    rows += [[head(pid), *[_tailor_cell(results.get(pid)) for results in by_run]] for pid in ids]
    means = ["mean"]
    for results in by_run:
        done = list(results.values())
        landed = sum(r["outcome"] == "landed" for r in done)
        means.append(f"{landed}/{len(done)} landed, {_fmt(_mean([r['passes'] for r in done]))}p,"
                     f" ${_fmt(_mean([r['cost'] for r in done]), '{:.3f}')}, {_fmt(_mean([r['seconds'] for r in done]), '{:.0f}')}s")
    lines += _table(rows + [means])
    lines += ["", "Variants: stored by triage, then each run's choice; * the model chose, otherwise the stored one bound it:"]
    rows = [["posting", "stored", *[run["label"] for run in runs]]]
    for pid in ids:
        rows.append([head(pid), named[pid]["variant_stored"] or "-",
                     *[(f"{r['variant_chosen'] or '-'}{'*' if r['routed'] else ''}" if (r := results.get(pid)) else "-") for results in by_run]])
    lines += _table(rows)
    lines += ["", "Failures by layer and check, every pass:"]
    for run in runs:
        counts: dict[tuple[str, str], int] = {}
        for result in run["results"]:
            for layer, checks in result["failures"].items():
                for check, n in checks.items():
                    counts[(layer, check)] = counts.get((layer, check), 0) + n
        lines.append(f"  {run['label']}: {'none' if not counts else ''}")
        lines += [f"    {n} [{layer}] {check}" for (layer, check), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return lines


def _review_scores(page: dict) -> list[float]:
    return [r["score"] for r in page["repeats"] if r["score"] is not None]


def _review_cell(page: dict | None) -> str:
    if page is None:
        return "-"
    scored = [r for r in page["repeats"] if r["score"] is not None]
    if not scored:
        return f"failed: {page['repeats'][0]['error']}"[:ERROR_CHARS]
    coverage = _mean([r["coverage"] for r in scored])
    scores = "/".join(f"{r['score']:g}" for r in scored)   # Python 3.11: no quote of the f-string inside it
    return (f"{scores} {'/'.join(dict.fromkeys(r['verdict'] for r in scored))},"
            f" cov {coverage:.2f}, gap {_fmt(page['gap'])}, ${sum(r['cost'] for r in page['repeats']):.3f}")


def review_report(runs: list[dict]) -> list[str]:
    """Per page and per config, with the means (§2.6)."""
    by_run = [{p["page"]: p for p in run["pages"]} for run in runs]
    pages = list(dict.fromkeys(p for pages in by_run for p in pages))
    lines = ["Review runs:"] + [f"  {_config(run)}, {run['config']['repeat']} each" for run in runs]
    rows = [["page", *[run["label"] for run in runs]]]
    rows += [[page, *[_review_cell(found.get(page)) for found in by_run]] for page in pages]
    means = ["mean"]
    for found in by_run:
        scored = [s for p in found.values() for s in _review_scores(p)]
        coverage = [r["coverage"] for p in found.values() for r in p["repeats"] if r["coverage"] is not None]
        gaps = [p["gap"] for p in found.values() if p["gap"] is not None]
        means.append(f"{_fmt(_mean(scored))}, cov {_fmt(_mean(coverage), '{:.2f}')}, gap {_fmt(_mean(gaps))},"
                     f" ${_fmt(_mean([sum(r['cost'] for r in p['repeats']) for p in found.values()]), '{:.3f}')}")
    return lines + _table(rows + [means])


def yardstick_report(tailor_runs: list[dict], review_run: dict) -> list[str]:
    """The scores one review run gave tailor runs' pages: the builders on one yardstick (§2.6)."""
    pages = {(p["tailor_label"], p["posting_id"]): p for p in review_run["pages"] if p["tailor_label"]}
    runs = [run for run in tailor_runs if any(label == run["label"] for label, _ in pages)]
    if not runs:
        return []
    ids = list(dict.fromkeys(pid for _, pid in pages))
    rows = [["posting", *[run["label"] for run in runs]]]
    for pid in ids:
        rows.append([str(pid), *[_fmt(_mean(_review_scores(pages[(run["label"], pid)]))) if (run["label"], pid) in pages else "-" for run in runs]])
    rows.append(["mean", *[_fmt(_mean([s for (label, _), p in pages.items() if label == run["label"] for s in _review_scores(p)])) for run in runs]])
    return [f"Yardstick {_config(review_run)}:"] + _table(rows)


def is_typed(run: dict) -> bool:
    return run["kind"] == "review" and run["config"].get("engine") == "typed"


def _typed_cell(page: dict | None) -> str:
    """One page's typed reviews (issue 195): verdict, plain score, blocks and must-revise fixes, each repeat's; with more
    than one repeat, the plain score's mean and spread."""
    if page is None:
        return "-"
    done = [r for r in page["repeats"] if r["error"] is None]
    if not done:
        return f"failed: {page['repeats'][0]['error']}"[:ERROR_CHARS] if page["repeats"] else "-"
    each = lambda key: "/".join(str(len(r[key])) for r in done)
    cell = f"{'/'.join(r['verdict'] for r in done)} {'/'.join(format(r['score'], 'g') for r in done)}"
    cell += f", blocks {each('blocks')}, must revise {each('must_revise')}"
    if len(page["repeats"]) > 1:
        scores = [r["score"] for r in done]
        cell += f", mean {_fmt(_mean(scores))}, spread {_fmt(gap(done) if len(scores) > 1 else None)}"
    if failed := len(page["repeats"]) - len(done):
        cell += f", {failed} failed"
    return cell


def typed_report(tailor_runs: list[dict], review_run: dict) -> list[str]:
    """A typed bench-review run over the tailor runs it read (issue 195): a row a posting, a column a tailor run, each cell
    its page's verdict, plain score, blocks and must-revise fixes, with the mean and spread over repeats; then each
    run's verdicts totalled and its review cost."""
    labels = list(dict.fromkeys(p["tailor_label"] for p in review_run["pages"]))
    pages = {(p["tailor_label"], p["posting_id"]): p for p in review_run["pages"]}
    ids = list(dict.fromkeys(p["posting_id"] for p in review_run["pages"]))
    named = {p["posting_id"]: p for p in review_run["pages"]} | {r["posting_id"]: r for run in tailor_runs for r in run["results"]}

    def head(pid: int) -> str:
        found = named.get(pid, {})
        return f"{pid} {found.get('company') or ''}: {' '.join((found.get('title') or '').split())[:TITLE_CHARS]}"
    lines = [f"Typed review {_config(review_run)}:"]
    rows = [["posting", *labels]]
    rows += [[head(pid), *[_typed_cell(pages.get((label, pid))) for label in labels]] for pid in ids]
    totals = ["total"]
    for label in labels:
        done = [r for (l, _), p in pages.items() if l == label for r in p["repeats"]]
        verdicts = [r["verdict"] for r in done if r["error"] is None]
        said = ", ".join(f"{n} {v}" for v in ("send", "revise", "park") if (n := verdicts.count(v)))
        totals.append(f"{said or 'no verdict'}{f', {len(done) - len(verdicts)} failed' if len(done) > len(verdicts) else ''},"
                      f" ${sum(r['cost'] for r in done):.2f}")
    lines += _table(rows + [totals])
    if lists := sum((v.get("cost") or 0) for v in (review_run.get("lists") or {}).values()):
        lines.append(f"  the lists got first: ${lists:.2f}, outside each run's total")
    return lines


def report(files: list[str | Path]) -> str:
    """Runs side by side (§2.6). It writes nothing."""
    loaded = [load_run(f) for f in files]
    tailored = [r for r in loaded if r["kind"] == "tailor"]
    reviewed = [r for r in loaded if r["kind"] == "review" and not is_typed(r)]
    parts = []
    if tailored:
        parts.append(tailor_report(tailored))
    if reviewed:
        parts.append(review_report(reviewed))
    parts += [lines for run in reviewed if tailored and (lines := yardstick_report(tailored, run))]
    parts += [typed_report(tailored, run) for run in loaded if is_typed(run)]
    return "\n\n".join("\n".join(part) for part in parts)


def blind(files: list[str | Path], folder: str | Path, *, rng: random.Random | None = None) -> dict:
    """Each posting's landed PDFs, from these runs, in `folder` as <posting id>-<letter>.pdf, the
    letters shuffled within the posting, and the key in key.json. The copies lose the PDF's dates
    and metadata, which could show run order; pages and text stay. Written in name order, so file
    times say nothing. A folder that isn't empty raises ValueError (§2.6)."""
    from pypdf import PdfReader, PdfWriter
    folder, rng = Path(folder), rng or random.SystemRandom()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} is not empty")
    pages: dict[int, list[dict]] = {}
    for file in files:
        run = load_run(file)
        if run["kind"] != "tailor":
            continue
        for result in run["results"]:
            if result["outcome"] == "landed":
                pages.setdefault(result["posting_id"], []).append({"label": run["label"], "source": _resolved(result["pdf"])})
    folder.mkdir(parents=True, exist_ok=True)
    key = {}
    for posting_id in sorted(pages):
        rng.shuffle(pages[posting_id])
        for letter, page in zip(string.ascii_uppercase, pages[posting_id]):
            name = f"{posting_id}-{letter}.pdf"
            writer = PdfWriter()
            writer.append(PdfReader(str(page["source"])))
            writer.metadata = None
            with open(folder / name, "wb") as handle:
                writer.write(handle)
            key[name] = {"label": page["label"], "posting_id": posting_id, "source": str(page["source"]),
                         "sha256": hashlib.sha256(page["source"].read_bytes()).hexdigest()}
    (folder / "key.json").write_text(json.dumps(key, indent=1) + "\n", encoding="utf-8")
    return key


# ---------------------------------------------------------------- review-suite, engine v2 (§2.6, The review, v2; build 7.3)

V2_SUITE_PROMPTS = (*review.PAGE_PROMPTS, *review.ITEM_PROMPTS)   # the suite asks no fixes: separation doesn't read them


def bank_fills(path: Path) -> tuple[set, int]:
    """(each (item hash, question, bank block hash) a bank in this scratch database holds a complete fill of, how many
    bullet-and-question verdicts hold only an incomplete one): what --bank-from reads and refuses (§2.6, The review, v2)."""
    src = db.read_only(path)
    try:
        rows = [dict(r) for r in src.execute(
            "SELECT r.item_hash, r.factor, r.model, r.prompt_hash, r.page_hash, c.thinking, c.effort, r.vote FROM review_item r"
            " JOIN llm_call c ON c.id = r.llm_call_id WHERE r.scope = 'bank' ORDER BY r.id")]
    finally:
        src.close()
    groups: dict = {}
    for r in rows:
        if r["factor"].endswith(review.MODEL):      # the model's own answers beside corrected votes: no fill of their own
            continue
        groups.setdefault(tuple(r[k] for k in ("item_hash", "factor", "model", "prompt_hash", "page_hash", "thinking", "effort")), []).append(r)
    full = lambda g: len(review.fill_votes(g)) == review.VOTES
    complete = {(k[0], k[1], k[4]) for k, g in groups.items() if full(g)}   # item hash, question, bank block hash
    return complete, sum(1 for g in groups.values() if not full(g))


def bank_blocks(path: Path) -> set:
    """The bank blocks' hashes an earlier run's bank verdicts were given under (§2.6)."""
    src = db.read_only(path)
    try:
        return {h for (h,) in src.execute("SELECT DISTINCT page_hash FROM review_item WHERE scope = 'bank'")}
    finally:
        src.close()


def estimate_v2(pages: list[dict], pol: dict, runs: int, seen: dict, bank: str = "first", complete: set | None = None,
                bank_groups: int = 1) -> dict:
    """What a v2 suite run would send and cost, counting every call it can make (§2.6, The review, v2). Per page and run:
    the three page questions three times, the page block written to the cache once and read by the others, the part below
    the mark at the input price; the bullet questions three times over the page's own items (its summary sentences and
    any rewrite). The bank's bullets are asked once per bank, four questions three times over the fixed bank context: in
    the first run (`bank` "first"), in every run ("fresh", --fresh-bank), or with --bank-from ("cached") in the first run
    for each question any page's bank bullet lacks a complete fill of in the source, `complete`: the refill of every
    bullet the source holds no complete verdict for. Expected at
    past calls' mean output, else V2_OUT; no question is asked more than three times (Robin, Nov 7). Worst, the run's
    spending cap: every page filling its bank as if alone, every vote at its most calls (review.KEYED_TRIES: asked, asked
    again, its missing keys alone), every reply at
    max_tokens. `bank_groups` is how many calls one vote of a bank fill takes: calibration judges its labelled bullets in
    one call per role section of the bank block (review.block_groups), each with the whole block."""
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}

    def add(prompt: str, inp: int, calls: float, cached: bool, worst: bool) -> None:
        rates = llm.price(pol, llm.knob(pol, "models", prompt))
        body = _tokens(llm.load(prompt)[1]) + schema_tokens(prompt)
        ceiling = llm.knob(pol, "max_tokens", prompt)
        out = ceiling if worst else min(seen.get(prompt, {}).get("tokens_out", V2_OUT), ceiling)
        first = rates["cache_write"] if cached else rates["input"]
        dollars = (inp * first + (calls - 1) * inp * (rates["cache_read"] if cached else rates["input"])
                   + calls * body * rates["input"] + calls * out * rates["output"]) / 1_000_000
        t = tally["worst" if worst else "expected"]
        t["calls"], t["output"], t["dollars"] = t["calls"] + calls, t["output"] + calls * out, t["dollars"] + dollars

    banks_filled: set = set()
    for run in range(1, runs + 1):
        for page in pages:
            fields, bullets, latex = page["fields"], page["bullets"], page["latex"]
            keyed = review_inputs.keyed_items(fields, bullets)
            block = _tokens(review_inputs.page_block(fields, keyed))
            for worst in (False, True):
                votes = review.VOTES * review.KEYED_TRIES if worst else review.VOTES
                for prompt in review.PAGE_PROMPTS:
                    add(prompt, block, votes, True, worst)
            entries = review.item_entries(keyed, bullets, review_checks.bank_of(latex), set(), review.block_ids(review_inputs.bank_block(latex)))
            own = [e for e in entries if e["scope"] == "page"]
            factors = {f for e in own for f in review.item_factors(e)}
            context = _tokens(review_inputs.role_block([("", [{"key": e["ask_key"], "text": e["text"]} for e in entries])]))
            for prompt, factor in review.ITEM_PROMPTS.items():
                if factor in factors:
                    add(prompt, context, review.VOTES, False, False)
                    add(prompt, context, review.VOTES * review.KEYED_TRIES, False, True)
            block_hash = review_score.text_hash(review_inputs.bank_block(latex))   # complete only under the block this run uses
            missing = bank == "cached" and run == 1 and complete is not None and any(
                (e["hash"], f, block_hash) not in complete for e in entries if e["scope"] == "bank" for f in review.item_factors(e))
            fills = bank == "fresh" or (bank == "first" and run == 1) or missing
            if fills:
                bank_tokens = _tokens(review_inputs.bank_block(latex))
                for prompt in review.ITEM_PROMPTS:
                    first = (run, str(latex)) not in banks_filled   # the run's first fill of this bank: in sections when grouped
                    if first:
                        add(prompt, bank_tokens, review.VOTES * bank_groups, True, False)
                    add(prompt, bank_tokens, review.VOTES * review.KEYED_TRIES * (bank_groups if first else 1), True, True)
                banks_filled.add((run, str(latex)))
    tokens_in = sum(_tokens(review_inputs.page_block(p["fields"], review_inputs.keyed_items(p["fields"], p["bullets"]))) for p in pages)
    return {"input": tokens_in * runs, **tally}


def copy_bank(source: Path, scratch: sqlite3.Connection) -> int:
    """An earlier v2 run's bank verdicts, with the calls they name, into this run's scratch database (§2.6): how
    --bank-from reuses a filled cache. Returns how many verdicts."""
    src = db.read_only(source)
    try:
        rows = [dict(r) for r in src.execute("SELECT * FROM review_item WHERE scope = 'bank'")]
        call_ids = sorted({r["llm_call_id"] for r in rows})
        calls = [dict(r) for r in src.execute(f"SELECT * FROM llm_call WHERE id IN ({', '.join('?' * len(call_ids))})", call_ids)] if call_ids else []
    finally:
        src.close()
    with db.transaction(scratch):
        for c in calls:
            scratch.execute(f"INSERT INTO llm_call ({', '.join(c)}) VALUES ({', '.join('?' * len(c))})", list(c.values()))
        for r in rows:
            r.pop("id")
            scratch.execute(f"INSERT INTO review_item ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))
    return len(rows)


def bank_stamp(config: dict, hashes: dict) -> dict:
    """What a run's bank verdicts were given under, per bullet question: model, prompt hash, thinking mode and effort."""
    return {p: {"model": (config.get("models") or {}).get(p), "prompt_hash": hashes.get(p), "thinking": (config.get("thinking") or {}).get(p),
                "effort": (config.get("efforts") or {}).get(p)} for p in review.ITEM_PROMPTS}


def bank_from_refusal(root: Path, bank_from: str, banks: set[str], stamp: dict | None = None, blocks: set | None = None) -> str | None:
    """Why --bank-from can't be read: no such v2 suite run, one resolved against another bank, or one whose bank verdicts
    were given under another model, prompt, thinking mode or effort than this run would give them (§2.6)."""
    folder = root / bank_from
    try:
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"--bank-from {bank_from}: no run.json in {folder}"
    if run.get("kind") != "suite" or (run.get("config") or {}).get("engine") != "v2" or not (folder / "scratch.db").is_file():
        return f"--bank-from {bank_from}: not a v2 suite run with its scratch database"
    theirs = {p.get("bank") for p in run.get("pages", [])}
    if theirs != banks:
        return f"--bank-from {bank_from}: its pages read the bank {', '.join(sorted(map(str, theirs)))}, and these read {', '.join(sorted(banks))}"
    if stamp is not None:
        made = bank_stamp(run.get("config") or {}, run.get("prompt_hashes") or {})
        differ = [f"{p} {k}" for p in stamp for k in stamp[p] if made[p][k] != stamp[p][k]]
        if differ:
            return f"--bank-from {bank_from}: its bank verdicts were given under another {', '.join(differ)}"
    if blocks is not None and (other := bank_blocks(folder / "scratch.db") - blocks):
        return f"--bank-from {bank_from}: its bank verdicts were given under another bank block ({', '.join(sorted(other))})"
    _, incomplete = bank_fills(folder / "scratch.db")
    if incomplete:                                   # a stopped fill: every verdict must be three votes of one fill
        return f"--bank-from {bank_from}: {incomplete} bank verdict{'' if incomplete == 1 else 's'} hold fewer than three votes of one fill"
    return None


def review_once_v2(conn: sqlite3.Connection, page: dict, since: int = 0) -> dict:
    """One v2 review of a suite page into the scratch database: the score, its pessimistic and optimistic readings, the
    verdict, the gates and the uncertain items, or the error, with its calls and what they cost (§2.6)."""
    before = conn.execute("SELECT max(id) FROM llm_call").fetchone()[0] or 0
    outcome = {"score": None, "pessimistic": None, "optimistic": None, "verdict": None, "gates": [], "uncertain": None, "coverage": None, "error": None}
    started = time.monotonic()
    try:
        stored = review.review_v2(conn, None, fields=page["fields"], page=page["bullets"], items=page["items"], latex=page["latex"],
                                  title=page["title"], posting_id=None, strict=False, also=(tailor.CONFIG / "latex",), fixes=False, since=since)
        c = stored["computed"]
        outcome.update(score=c["score"], pessimistic=c["pessimistic"], optimistic=c["optimistic"], verdict=c["verdict"],
                       gates=sorted({g["gate"] for g in c["gates"]}), uncertain=c["uncertain"], coverage=c["parts"]["coverage"],
                       votes=stored["reply"]["votes"], corrected=stored["corrected"], checks=stored["checks"], llm_call_ids=stored["llm_call_ids"])
    except Exception as e:                           # recorded, and the run goes on
        outcome["error"] = error_said(conn, e)
        outcome["stop"] = getattr(e, "reason", None)
    rows = conn.execute("SELECT count(*), COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call WHERE id > ?", (before,)).fetchone()
    outcome.update(seconds=round(time.monotonic() - started, 1), calls=rows[0], cost=rows[1])
    return outcome


def gate_hits(pages: list[dict], repeats: dict[str, list[dict]]) -> dict:
    """For each bad suite page, in how many of its scored repeats it was caught: its named gate tripped, or, for the page
    with a planted required item, which is no gate since build 7.4 (Robin, Nov 6), its review named that item missing
    (§2.6, The fixed suite)."""
    out = {}
    for p in pages:
        if p["kind"] != "bad":
            continue
        done = [r for r in repeats[p["name"]] if r["score"] is not None]
        if p["gate"]:
            hit = sum(p["gate"] in r["gates"] for r in done)
        else:
            planted = ((p.get("plant") or {}).get("add_requirement") or {}).get("text")
            hit = sum(any(q.get("text") == planted and q.get("where") == "missing" for q in (r.get("corrected") or {}).get("requirements", []))
                      for r in done)
        out[p["name"]] = f"{hit} of {len(done)}"
    return out


@keeps_replies
def v2_suite_run(*, runs: int, label: str, path: str | Path, suite: str | Path, model: str | None, effort: str | None, root: Path,
                 ask: Callable[[], bool], out: TextIO, bank_from: str | None, fresh_bank: bool, first_run_all: bool = False) -> int:
    """review-suite --engine v2: each suite page reviewed `runs` times by the v2 engine, its bullets' verdicts cached by
    their text's hash across runs (or re-judged each run with --fresh-bank, or read from an earlier v2 run with
    --bank-from), the repeats going round the pages; each page's mean and SD, the separations and whether each bad
    page tripped its named gate (§2.6, The review, v2). `model` and `effort`, given, apply to every v2 prompt."""
    pol = llm.policy()
    if missing := llm.v2_entry_errors(pol):
        print("the v2 review needs these lines under policy: in config/profile.yaml:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    models = {p: model or llm.knob(pol, "models", p) for p in V2_SUITE_PROMPTS}
    efforts = {p: effort or (pol.get("effort") or {}).get(p) for p in V2_SUITE_PROMPTS}
    if refused := _refusal(pol, label, root, [(models[p], efforts[p]) for p in V2_SUITE_PROMPTS], path) or next(
            (r for p in V2_SUITE_PROMPTS if (r := thinking_refusal(pol, p, models[p], efforts[p]))), None):
        print(refused, file=out)
        return 1
    if runs < 1:
        print("--runs must be 1 or more", file=out)
        return 1
    if bank_from and fresh_bank:
        print("--bank-from and --fresh-bank: choose one", file=out)
        return 1
    try:
        loaded = review_suite.load_suite(suite)
        for latex in {p["latex"] for p in loaded}:
            review_checks.ready(latex, strict=False)
    except (OSError, ValueError, KeyError) as e:
        print(f"{suite}: {e}", file=out)
        return 1
    pages = []
    for p in loaded:
        bullets, unmatched = review_inputs.resolve_bullets(review_inputs.parse_page_bullets(p["fields"]["page_bullets"]), p["latex"] / "bullets.tex")
        pages.append({**p, "fields": {**p["fields"], "requirements": review_inputs.requirements_field(p["items"])}, "bullets": bullets, "unmatched": unmatched})
    banks = {bank_source(p["latex"]) for p in pages}
    stamp = bank_stamp({"models": models, "efforts": efforts, "thinking": {p: (pol.get("thinking") or {}).get(p) for p in V2_SUITE_PROMPTS}},
                       _prompt_hashes(*review.ITEM_PROMPTS))
    blocks = {review_score.text_hash(review_inputs.bank_block(p["latex"])) for p in pages}
    if bank_from and (refused := bank_from_refusal(root, bank_from, banks, stamp, blocks)):
        print(refused, file=out)
        return 1
    sent, first = first_run(pages, review.PAGE_PROMPTS if bank_from else V2_SUITE_PROMPTS, path=path, root=root,
                            everything=first_run_all, out=out, unit="page", name=lambda p: f"page {p['name']}")
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = {p: _usage(src, p) for p in V2_SUITE_PROMPTS}
    finally:
        src.close()
    overlay = {"models": models, "effort": {p: e for p, e in efforts.items() if e}}
    with llm.overlaid(overlay):
        guess = estimate_v2(sent, llm.policy(), runs, seen, "cached" if bank_from else "fresh" if fresh_bank else "first",
                            bank_fills(root / bank_from / "scratch.db")[0] if bank_from else None)
    print(f"review-suite {label}: {len(sent)} pages, {runs} runs each, engine v2, {', '.join(sorted(set(models.values())))}, "
          f"thinking {', '.join(sorted({str((pol.get('thinking') or {}).get(p) or 'the model default') for p in V2_SUITE_PROMPTS}))}"
          + (f", the bank's verdicts from {bank_from}" if bank_from else ", the bank judged afresh each run" if fresh_bank
             else ", the bank's verdicts judged in the first run and reused"), file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "suite", "label": label, "source": str(path), "at_most": at_most(guess),
           "config": {"engine": "v2", "models": models, "efforts": efforts, "thinking": {p: (pol.get("thinking") or {}).get(p) for p in V2_SUITE_PROMPTS},
                      "runs": runs, "suite": str(suite), "bank_from": bank_from, "fresh_bank": fresh_bank},
           "suite_sha256": review_suite.sha(suite), "prompt_hashes": _prompt_hashes(*V2_SUITE_PROMPTS),
           "schema_hashes": schema_hashes(*V2_SUITE_PROMPTS),
           "pages": [{"page": p["name"], "kind": p["kind"], "gate": p["gate"], "unmatched_bullets": p["unmatched"],
                      "bank": bank_source(p["latex"]), "repeats": []} for p in pages], "first_run": first}
    repeats = {p["name"]: entry["repeats"] for p, entry in zip(pages, run["pages"])}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        if bank_from:
            print(f"  {copy_bank(root / bank_from / 'scratch.db', scratch)} bank verdicts read from {bank_from}", file=out)
        with llm.overlaid({**overlay, "spend_cap": at_most(guess)}):
            for vote in range(1, runs + 1):
                since = (scratch.execute("SELECT max(id) FROM llm_call").fetchone()[0] or 0) if fresh_bank else 0
                for page in sent:
                    done = repeats[page["name"]]
                    done.append(review_once_v2(scratch, page, since))
                    stop = _stop_reason(done[-1].pop("stop", None))
                    for entry in run["pages"]:
                        entry["gap"] = gap(entry["repeats"])
                    run["summary"] = {**suite_summary(pages, repeats), "gate_hits": gate_hits(pages, repeats)}
                    _write_run(folder, run)
                    if stop:
                        break
                if stop:
                    break
    finally:
        scratch.close()
    for name, done in repeats.items():
        print(f"  {name}: " + (", ".join(f"{r['score']} ({r['pessimistic']} to {r['optimistic']}) {r['verdict']}"
                                         + (f" gates {'+'.join(r['gates'])}" if r["gates"] else "") if r["error"] is None else r["error"]
                                         for r in done) or "no run"), file=out)
    for line in suite_lines(run["summary"]):
        print(line, file=out)
    for name, hits in run["summary"]["gate_hits"].items():
        caught = "its gate tripped" if next(p for p in pages if p["name"] == name)["gate"] else "its missing item was named"
        print(f"  {name}: {caught} in {hits} runs", file=out)
    if stop:
        run["stopped"] = stop
        left_out(run)
    _write_run(folder, run, final=True)
    if stop:
        print(f"stopped: {stop}; the table is what ran, and {folder / 'run.json'} has it", file=out)
        return 1
    print(f"results in {folder / 'run.json'}", file=out)
    return 0


# ---------------------------------------------------------------- calibrate-review (§2.6, Calibration of v2; build 7.4)

CALIBRATION_DIR = db.ROOT / "out" / "calibration"
PAIRS = db.ROOT / "tests" / "fixtures" / "review" / "pairs"
LABELS = db.ROOT / "config" / "review-labels"
LABELLED_BANK = "53f4166"                            # bank.json's texts are this frozen bank's: the bank labels are judged in it


def calibration_inputs(pairs_dir: Path = PAIRS, labels_dir: Path = LABELS, only: set | None = None) -> tuple[list[dict], dict, dict, Path]:
    """(the frozen pairs as pages ready to review, his labels, bank.json's texts by ID, the labelled bank's folder), or
    ValueError: a changed pair, labels off their shape, or a labelled text that isn't the labelled bank's (§2.6)."""
    pairs = review_suite.load_pairs(pairs_dir)
    bank_json = json.loads((labels_dir / "bank.json").read_text(encoding="utf-8"))
    banks = {p["latex"].name: p["latex"] for p in pairs}
    if LABELLED_BANK not in banks:
        raise ValueError(f"no frozen pair prints from {LABELLED_BANK}, the bank his labels were made on")
    latex = banks[LABELLED_BANK]
    ids = {b["id"] for b in bank_json} | set(review_checks.bank_of(latex))
    labels = review_suite.load_labels(labels_dir / "labels.json", pairs, ids)
    review_calibration.check_bank_texts(labels["bank"], bank_json, review_checks.bank_of(latex))
    review_calibration.check_requirements(pairs, json.loads((labels_dir / "pairs.json").read_text(encoding="utf-8")), labels)
    pages = []
    for pair in pairs if only is None else [p for p in pairs if p["id"] in only]:   # `only`: a few pairs, for a test
        items = review_suite.pair_items(pair)
        jd = pair["jd"].read_text(encoding="utf-8")
        fields = review_inputs.fields(pair["letter"], pair["tex"], pair["pdf"], jd, pair["latex"], requirements=items)
        pages.append({**pair, "name": pair["id"], "items": items, "fields": fields, "bullets": review_inputs.page_bullets_at(pair["tex"], pair["latex"]),
                      "texts": {r["id"]: r["text"] for r in pair["requirements"]}, "kinds": {r["id"]: r["section"] for r in pair["requirements"]}})
    return pages, labels, {b["id"]: b["text"] for b in bank_json}, latex


def rescored_run(run: dict, pages: list[dict], latex: Path) -> tuple[dict, list[str]]:
    """A calibration run's stored pages and bank verdicts judged and scored again with no call, under the scoring in force:
    every vote corrected again from the model's own answer and quote by today's rules (review.rejudged), the checks
    recomputed, the score and verdict from review_score.score_v2, never the stored ones (§2.6, build 7.4). Returns (the
    run, notes on what couldn't be corrected again)."""
    by_id = {p["id"]: p for p in pages}
    notes, out = [], []
    for entry in run["pages"]:
        page = by_id.get(entry["id"])
        if not entry.get("view") or page is None:    # a failed page: no score, named in the report
            out.append({**entry, "computed": None})
            continue
        view, kept = review.rejudged(entry["view"], fields=page["fields"], page=page["bullets"], items=page["items"], latex=page["latex"],
                                     title=page["title"], also=(tailor.CONFIG / "latex",))
        if kept:
            notes.append(f"{entry['id']}: stored without the model's own answers, so kept as stored: {', '.join(kept)}")
        out.append({**entry, "view": view, "computed": review_score.score_v2(view), "votes": review.calls_summary(view)})
    bank = review.rejudged_bank(run.get("bank") or {}, bank=review_checks.bank_of(latex), latex=latex)
    return {**run, "pages": out, "bank": bank}, notes


def write_calibration(folder: Path, run: dict, labels: dict, texts: dict, pages: list[dict] | None = None, latex: Path | None = None) -> dict:
    """The report from a run's stored pages and bank verdicts, written beside them: report.json, report.md and
    disagreements.md, every page judged and scored again under the scoring in force when `pages` are given (rescored_run).
    Makes no call (§2.6)."""
    notes = []
    if pages is not None:
        run, notes = rescored_run(run, pages, latex)
        notes = ["Every page's votes were corrected again by today's rules and its score and verdict recomputed from them; no stored "
                 "score or verdict is reused. Consistency pairs keep their stored tallies: a pair whose quote failed was never kept.", *notes]
    report = review_calibration.build(run["pages"], labels, run["bank"], texts)
    report["unanswered"] = review_calibration.unanswered(run)
    report["scoring"] = review_score.scoring_v2()
    report["notes"] = notes
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    _report_md(folder, review_calibration.report_md(report, run["label"]), run)
    (folder / "disagreements.md").write_text(review_calibration.disagreements_md(report), encoding="utf-8")
    return report


def write_v1_calibration(folder: Path, run: dict, labels: dict, texts: dict, pages: list[dict], beside: str | None, root: Path) -> dict:
    """v1's report from its stored pages, the printed bullets joined from the frozen pairs, and, with `beside`, a v2
    calibration run's report set beside it on the rows both answered (§2.6, build 7.4). Makes no call."""
    printed = {p["id"]: p for p in pages}
    stored = []
    for e in run["pages"]:
        if e["id"] not in printed:
            continue
        page = printed[e["id"]]
        if e.get("reply"):                            # corrected and scored again from the model's own reply, by today's code
            fixed, checks = review.checked(e["reply"], page["fields"], page["bullets"], page["items"], page["latex"], page["title"],
                                           strict=False, also=(tailor.CONFIG / "latex",))
            e = {**e, "corrected": fixed, "checks": checks, "computed": review_score.score(fixed)}
        stored.append({**e, "printed": page["bullets"], "texts": page["texts"], "kinds": page["kinds"]})
    report = review_calibration.v1_build(stored, labels, texts)
    report["scoring"] = {"engine": "v1", "weights": review_score.WEIGHTS, "lines": [review_score.SEND, review_score.REVISE]}
    report["notes"] = ["Every page's reply was corrected again by today's checks and scored by today's v1 scoring; no stored score is reused."]
    if beside:
        v2 = json.loads((root / beside / "report.json").read_text(encoding="utf-8"))
        report["extra_lines"].append("\n".join(review_calibration.side_by_side(report, v2, beside)))
        report["beside"] = beside
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    _report_md(folder, review_calibration.report_md(report, run["label"]), run)
    (folder / "disagreements.md").write_text(review_calibration.disagreements_md(report), encoding="utf-8")
    return report


@keeps_replies
def calibrate_v1(*, label: str | None, path: str | Path | None, root: Path, ask: Callable[[], bool], out: TextIO, from_label: str | None,
                 beside: str | None, pages: list[dict], labels: dict, texts: dict, first: dict | None = None) -> int:
    """v1 on the same 38 frozen pages and labels as v2's calibration, one recruiter_review call a page, read into the
    same measures by review_calibration.v1_build; --beside LABEL sets a v2 calibration run beside it (Robin, Nov 6)."""
    pol = llm.policy()
    if beside and not (root / beside / "report.json").is_file():
        print(f"--beside {beside}: no report.json in {root / beside}", file=out)
        return 1
    if from_label:
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        write_v1_calibration(folder, run, labels, texts, pages, beside, root)
        print(f"report recomputed from {folder / 'run.json'}, no call made: {folder / 'report.md'}", file=out)
        return 0
    if label is None or path is None:
        print("--label and --db are needed for a run (or --from LABEL to recompute one)", file=out)
        return 1
    model = llm.knob(pol, "models", "recruiter_review")
    effort = (pol.get("effort") or {}).get("recruiter_review")
    if refused := _refusal(pol, label, root, [(model, effort)], path) or thinking_refusal(pol, "recruiter_review", model, effort):
        print(refused, file=out)
        return 1
    try:
        for latex in {p["latex"] for p in pages}:
            review_checks.ready(latex, strict=False)
    except (OSError, ValueError) as e:
        print(e, file=out)
        return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = history(path, src)
    finally:
        src.close()
    guess = estimate_review([p["fields"] for p in pages], pol, model, 1, seen)
    print(f"calibrate-review {label}: {len(pages)} frozen pages, 1 run, engine v1, recruiter_review on {model} "
          f"{effort or 'the model default effort'}" + (f", beside {beside}" if beside else ""), file=out)
    _print_estimate(guess, out)
    print_first(first or {}, out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "calibration", "label": label, "source": str(path), "at_most": at_most(guess), "runs": 1,
           "config": {"engine": "v1", "model": model, "effort": effort, "thinking": (pol.get("thinking") or {}).get("recruiter_review")},
           "prompt_hashes": _prompt_hashes("recruiter_review"), "schema_hashes": schema_hashes("recruiter_review"), "pages": [],
           "first_run": first or {}}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": at_most(guess)}):
            for page in pages:
                got = review_once(scratch, page["fields"], page["items"], 1, page["bullets"], page["latex"], title=page["title"], frozen=True)
                stop = _stop_reason(got.pop("stop", None))
                run["pages"].append({"id": page["id"], "title": page["title"], "bank": page["latex"].name, "error": got["error"],
                                     **({"reply": got["reply"], "corrected": got["corrected"], "checks": got["checks"],
                                         "computed": review_score.score(got["corrected"])} if got["error"] is None else {}),
                                     "cost": got["cost"], "llm_call_id": got["llm_call_id"]})
                _write_run(folder, run)
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    report = write_v1_calibration(folder, run, labels, texts, pages, beside, root)
    for name, q in report["questions"].items():
        print(f"  {name}: {q.get('standing')}" + (f", kappa {q['kappa']} {q['interval']}" if "kappa" in q else ""), file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'report.md'} and {folder / 'disagreements.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


@keeps_replies
def calibrate_review_run(*, engine: str, runs: int, label: str | None, path: str | Path | None, root: str | Path = CALIBRATION_DIR,
                         ask: Callable[[], bool] = lambda: False, out: TextIO, from_label: str | None = None,
                         pairs_dir: Path = PAIRS, labels_dir: Path = LABELS, only: set | None = None, beside: str | None = None,
                         lists: str | None = None, cap: float | None = None, core_from: str | None = None,
                         model: str | None = None, fallback: str | None = None, first_run_all: bool = False) -> int:
    """cli calibrate-review: v2 on the 38 frozen pairs and the 56 labelled bank bullets, against Robin's labels, question
    by question; or v1 on the same pairs (calibrate_v1); or typed (calibrate_typed); or jev, Jev beside a stored typed
    run (calibrate_jev, issue 233); or with --from, the report again from a run's stored answers, with no call. It
    changes no knob (§2.6, Calibration of v2)."""
    root, pol = Path(root), llm.policy()
    if engine not in (*ENGINES, "typed", "jev"):
        print(f"engine {engine!r}: calibrate-review reads v2, v1, typed or jev", file=out)
        return 1
    if (model is not None or fallback is not None) and engine != "jev":
        print("--model and --fallback go with --engine jev", file=out)
        return 1
    if engine == "jev" and (beside or lists or core_from):
        print("--beside, --lists and --core-from don't go with --engine jev", file=out)
        return 1
    if beside and engine != "v1":
        print("--beside sets a v2 run beside v1's: it goes with --engine v1", file=out)
        return 1
    if cap is not None and engine not in ("typed", "jev"):
        print("--cap goes with --engine typed or jev", file=out)
        return 1
    if core_from is not None and (engine != "typed" or not from_label):
        print("--core-from goes with --engine typed and --from", file=out)
        return 1
    if runs != 1:                                    # build 7.4: the report counts one review per page
        print("calibrate-review takes --runs 1 only: its report counts one review per page, and a second run's pages would "
              "count twice in every measure and interval", file=out)
        return 1
    try:
        pages, labels, texts, labelled = calibration_inputs(Path(pairs_dir), Path(labels_dir), only)
    except (OSError, ValueError, KeyError) as e:
        print(f"calibration inputs: {e}", file=out)
        return 1
    first = {}
    if not from_label and label is not None and (path is not None or engine == "jev"):   # a run that calls (issue 890)
        sends = {"v1": ["recruiter_review"], "jev": [JEV_PROMPT], "typed": list(FIRST_TYPED)}.get(
            engine, [*review.PAGE_PROMPTS, *review.ITEM_PROMPTS])
        pages, first = first_run(pages, sends, path=path, root=root, everything=first_run_all, out=out, unit="page",
                                 name=lambda p: f"page {p['name']}",
                                 rest="the same command under a new --label, which reads its answer and runs every page")
    if engine == "v1":
        return calibrate_v1(label=label, path=path, root=root, ask=ask, out=out, from_label=from_label, beside=beside,
                            pages=pages, labels=labels, texts=texts, first=first)
    if engine == "jev":                              # issue 233
        return calibrate_jev(label=label, root=root, ask=ask, out=out, from_label=from_label, pages=pages, model=model,
                             fallback=fallback, cap=cap, first=first)
    if engine == "typed":                            # build 7.6
        return calibrate_typed(label=label, path=path, root=root, ask=ask, out=out, from_label=from_label, pages=pages, labels=labels,
                               lists=lists, cap=cap, core_from=core_from, first=first)
    if from_label:                                   # the report again, from what a run stored: no call
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        write_calibration(folder, run, labels, texts, pages, labelled)
        print(f"report recomputed from {folder / 'run.json'}, no call made: {folder / 'report.md'}", file=out)
        return 0
    if label is None or path is None:
        print("--label and --db are needed for a run (or --from LABEL to recompute one)", file=out)
        return 1
    if missing := llm.v2_entry_errors(pol):
        print("the v2 review needs these lines under policy: in config/profile.yaml:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    prompts = (*review.PAGE_PROMPTS, *review.ITEM_PROMPTS)
    models = {p: llm.knob(pol, "models", p) for p in prompts}
    efforts = {p: (pol.get("effort") or {}).get(p) for p in prompts}
    if refused := _refusal(pol, label, root, [(models[p], efforts[p]) for p in prompts], path) or next(
            (r for p in prompts if (r := thinking_refusal(pol, p, models[p], efforts[p]))), None):
        print(refused, file=out)
        return 1
    try:
        for latex in {p["latex"] for p in pages}:
            review_checks.ready(latex, strict=False)
    except (OSError, ValueError) as e:
        print(e, file=out)
        return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = {p: _usage(src, p) for p in prompts}
    finally:
        src.close()
    labelled_groups = [g for g in review.block_groups(review_inputs.bank_block(labelled)) if g & set(labels["bank"])]
    guess = estimate_v2(pages, pol, runs, seen, "first", bank_groups=len(labelled_groups))
    print(f"calibrate-review {label}: {len(pages)} frozen pages, {runs} run{'' if runs == 1 else 's'}, and the {len(labels['bank'])} "
          f"labelled bank bullets in the {labelled.name} bank, engine v2, {', '.join(sorted(set(models.values())))}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "calibration", "label": label, "source": str(path), "at_most": at_most(guess), "runs": runs,
           "config": {"engine": "v2", "models": models, "efforts": efforts, "thinking": {p: (pol.get("thinking") or {}).get(p) for p in prompts}},
           "prompt_hashes": _prompt_hashes(*prompts), "schema_hashes": schema_hashes(*prompts), "pages": [], "bank": {},
           "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": at_most(guess)}):
            try:                                     # the labelled bullets, every one, in the bank their labels were made on
                judged = review.judge_bank(scratch, None, latex=labelled, ids=sorted(labels["bank"]), also=(tailor.CONFIG / "latex",))
                judged.pop("_calls", None)
                run["unanswered"] = judged.pop("_unanswered", [])
                run["bank"] = judged
            except Exception as e:
                stop = getattr(e, "reason", None) or f"{type(e).__name__}: {e}"
            for n in range(1, runs + 1):
                for page in pages if not stop else []:
                    entry = {"id": page["id"], "run": n, "title": page["title"], "bank": page["latex"].name, "texts": page["texts"],
                             "kinds": page["kinds"], "error": None}
                    try:
                        stored = review.review_v2(scratch, None, fields=page["fields"], page=page["bullets"], items=page["items"], latex=page["latex"],
                                                  title=page["title"], posting_id=None, strict=False, also=(tailor.CONFIG / "latex",),
                                                  fixes=False, keep_view=True)
                        entry.update(votes=stored["reply"]["votes"], computed=stored["computed"], view=stored["view"], calls=stored["calls"],
                                     unanswered=stored.get("unanswered", []))
                    except Exception as e:           # recorded, and the run goes on unless it was the cap or the connection
                        entry["error"] = error_said(scratch, e)
                        stop = _stop_reason(getattr(e, "reason", None))
                    run["pages"].append(entry)
                    _write_run(folder, run)
                    if stop:
                        break
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    report = write_calibration(folder, run, labels, texts, pages, labelled)
    for name, q in report["questions"].items():
        print(f"  {name}: {q.get('standing')}" + (f", kappa {q['kappa']} {q['interval']}" if "kappa" in q else ""), file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'report.md'} and {folder / 'disagreements.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


# ---------------------------------------------------------------- eval-requirements (§2.6, Requirement extraction, build 7.5)


REQUIREMENTS_DIR = db.ROOT / "out" / "requirements"
GOLD = LABELS / "requirements-gold.json"
JDS = PAIRS / "jds"
REWORDED = db.ROOT / "tests" / "fixtures" / "requirements" / "reworded"
EXTRACTION_MODEL_PROMPTS = ("requirement_lines", "requirement_items", "requirement_split")   # what --model replaces
EXTRACT_FIRST = ("requirement_lines", "requirement_items")   # what every posting's extraction sends (issue 890)
ESCALATION_PROMPTS = ("requirement_lines_check", "requirement_core_check")


def eval_postings(which: str = "all", gold: Path = GOLD, jds: Path = JDS, reworded: Path = REWORDED) -> list[dict]:
    """The postings an eval reads, each {posting, group, split, jd, key}: the 38 under the confirmed key, each in group
    in_examples when every heading of its key is one the prompts' examples use (extract.EXAMPLE_HEADINGS, normalized and
    whole), else other; and the reworded set, each <id>.txt with <id>.json {original, headings}, its key its original's with
    only the heading text changed. `split` is holdout for the seeded third (requirement_eval.holdout), a reworded posting
    taking its original's, else dev. `which` "holdout" keeps all's holdout postings only: the 13 and their reworded
    copies (build 7.6)."""
    if which == "holdout":
        return [p for p in eval_postings("all", gold, jds, reworded) if p["split"] == "holdout"]
    key = json.loads(Path(gold).read_text(encoding="utf-8"))
    held = requirement_eval.holdout(key)
    out = []
    if which in ("gold", "all"):
        for pid, items in key.items():
            out.append({"posting": pid, "group": "in_examples" if requirement_eval.in_examples(items, extract.EXAMPLE_HEADINGS) else "other",
                        "split": "holdout" if pid in held else "dev", "jd": (Path(jds) / f"{pid}.txt").read_text(encoding="utf-8"), "key": items})
    if which in ("reworded", "all") and Path(reworded).is_dir():
        for text in sorted(Path(reworded).glob("*.txt")):
            meta = json.loads(text.with_suffix(".json").read_text(encoding="utf-8"))
            original = (Path(jds) / f"{meta['original']}.txt").read_text(encoding="utf-8")
            jd = text.read_text(encoding="utf-8")
            out.append({"posting": f"reworded-{text.stem}", "group": "reworded", "split": "holdout" if str(meta["original"]) in held else "dev",
                        "jd": jd, "key": requirement_eval.reworded_key(original, jd, meta["headings"], key[str(meta["original"])])})
    return out


def simulate_two_votes(entry: dict) -> list[list[dict]] | None:
    """What two votes plus escalation would have given, from a three-vote run's stored view, with no call: each vote
    dropped in turn; a line its two votes agree on takes that answer, one they split on the escalation model's stored
    answer (every two-vote split was a three-vote split, so it was escalated), else its guarded majority; items built and
    split lines expanded from the stored pieces as the run did (build 7.5, the research)."""
    view = entry.get("view") or {}
    if not view.get("votes") or not view.get("lines"):
        return None
    ls = [{"key": x["key"], "text": x["text"]} for x in view["lines"]]
    answered = {e["key"]: e["answer"] for e in view.get("escalations", []) if e["kind"] == "line" and e.get("answer")}
    pieces = {k: v.get("pieces") or [] for k, v in (view.get("splits") or {}).items()}
    out = []
    for drop in range(extract.VOTES):
        final = {}
        for k, votes in view["votes"].items():
            two = [v for v in votes if v.get("vote") != drop + 1][:2]
            if len(two) == 2 and (two[0]["role"], two[0]["section"]) == (two[1]["role"], two[1]["section"]) and two[0]["role"] != "unsure":
                final[k] = {x: two[0][x] for x in ("role", "section", "section_quote")}
            elif k in answered:
                final[k] = answered[k]
            else:
                final[k] = extract.guarded(two)[0]
        items = []
        for it in extract.sections.build(ls, final):
            if it.get("multi"):
                got = pieces.get(it["keys"][0]) or []
                items += [{**{a: b for a, b in it.items() if a != "multi"}, "text": x} for x in got] or [{a: b for a, b in it.items() if a != "multi"}]
            else:
                items.append(it)
        out.append(extract.default_required(items))
    return out


def eval_report(run: dict, postings: list[dict]) -> dict:
    """The eval's report from a run's stored extractions (§2.6): per mode, group and split the measures and both bars, a
    failed extraction counting as a miss of every key item in its run; error types; escalations, each line counted once;
    core's run-to-run agreement; cost per posting per mode; and, for a three-vote run, two votes simulated (never for a
    lean run, issue 152: most of its lines hold two votes already, and its requirement_lines cost is no three votes')."""
    keys = {p["posting"]: p for p in postings}
    simulate = run["escalation"] and run.get("requirement_lines_mode") != "lean"
    rows, escalations, lines, cost, sims, saved = [], [], 0, {}, [], []
    by_posting: dict = {}
    for e in run["extractions"]:
        p = keys.get(e["posting"])
        if p is None:
            continue
        names = ["before_escalation", "after_escalation"] if run["escalation"] else ["alone"]
        if e.get("error"):
            scores = {m: requirement_eval.failed_score(p["key"]) for m in names}
            if simulate:            # a failed run misses every key item in the simulation too
                sims += [requirement_eval.failed_score(p["key"])] * extract.VOTES
        else:
            lists = {"before_escalation": e.get("before", []), "after_escalation": e["items"], "alone": e["items"]}
            scores = {m: requirement_eval.posting_score(lists[m], p["key"]) for m in names}
            lines += e.get("lines", 0)
            escalations += [{**x, "posting": e["posting"], "run": e["run"]} for x in e.get("escalations", [])]
            by_posting.setdefault(e["posting"], []).append(e["items"])
            if simulate and (two := simulate_two_votes(e)):
                sims += [requirement_eval.posting_score(items, p["key"]) for items in two]
                saved.append((e.get("cost") or {}).get("by_prompt", {}).get("requirement_lines", 0.0) / extract.VOTES)
        rows.append({"posting": e["posting"], "group": p["group"], "split": p.get("split", "dev"), "run": e["run"], "scores": scores,
                     "score": scores[names[-1]]})
        for m in names:
            spent = (e.get("cost") or {}).get("all", 0.0)
            if m == "before_escalation":
                spent -= (e.get("cost") or {}).get("escalation", 0.0)
            cost.setdefault(m, []).append(spent)
    agreements = [a for runs_ in by_posting.values() if (a := requirement_eval.core_agreement(runs_)) is not None]
    line_escalations = [x for x in escalations if x["kind"] == "line"]
    distinct = {(x["posting"], x["run"], x["key"]) for x in line_escalations}   # a line escalated twice is one line
    report = {"label": run["label"], "model": run["model"], "escalation": run["escalation"], "runs": run["runs"],
              "core_votes": run.get("core_votes"), "modes": requirement_eval.summarize(rows),
              "escalations": {"count": len(distinct), "lines": lines, "rate": len(distinct) / lines if lines else None,
                              "whole": len({(x["posting"], x["run"]) for x in line_escalations if x["why"] == "no_required"}),
                              "no_section": len({(x["posting"], x["run"], x["key"]) for x in line_escalations if x["why"] == "no_section"}),
                              "core": sum(x["kind"] == "core" for x in escalations)},
              "escalation_list": escalations, "core_agreement": requirement_eval.mean(agreements),
              "cost_per_posting": {m: requirement_eval.mean(v) for m, v in cost.items()}, "postings": rows,
              "failed": [{"posting": e["posting"], "run": e["run"], "error": e["error"]} for e in run["extractions"] if e.get("error")]}
    if sims:
        g = requirement_eval.group_score(sims)
        report["two_votes"] = {**{k: g[k] for k in ("recall", "precision", "section", "complete")},
                               "saved_per_posting": requirement_eval.mean(saved) or 0.0,
                               "basis": "one requirement_lines vote's cost; escalation calls kept"}
    return report


def write_eval(folder: Path, run: dict, postings: list[dict]) -> dict:
    report = eval_report(run, postings)
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    _report_md(folder, requirement_eval.report_md(report), run)
    return report


def eval_baseline(postings: list[dict], pairs_path: Path, out: TextIO, folder: Path) -> int:
    """--baseline: today's lists (pairs.json, triage's) scored against the confirmed key, with no call; prints the counts."""
    lists = {str(p["posting"]["id"]): p["posting"]["requirements"] for p in json.loads(Path(pairs_path).read_text(encoding="utf-8"))}
    run = {"label": "baseline", "model": "today's lists (pairs.json)", "escalation": False, "runs": 1, "core_votes": None,
           "extractions": [{"posting": p["posting"], "run": 1, "items": lists.get(p["posting"], []), "before": [], "escalations": [],
                            "lines": 0, "cost": {"all": 0.0, "escalation": 0.0}} for p in postings if p["group"] != "reworded"]}
    folder.mkdir(parents=True, exist_ok=True)
    report = write_eval(folder, run, postings)
    rows = report["postings"]
    print(f"baseline: {sum(len(r['score']['missed']) for r in rows)} key items missed, {sum(len(r['score']['extra']) for r in rows)} extra, "
          f"{sum(len(r['score']['wrong_section']) for r in rows)} in the wrong section, over {len(rows)} postings; {folder / 'report.md'}", file=out)
    return 0


@keeps_replies
def eval_requirements(*, model: str | None, runs: int, label: str | None, path: str | Path | None, cap: float | None,
                      escalation: bool | None = None, which: str = "all", root: str | Path = REQUIREMENTS_DIR,
                      ask: Callable[[], bool] = lambda: False, out: TextIO, from_label: str | None = None, baseline: bool = False,
                      gold: Path = GOLD, jds: Path = JDS, reworded: Path = REWORDED, pairs_path: Path = LABELS / "pairs.json",
                      rejudge: str | None = None, first_run_all: bool = False) -> int:
    """cli eval-requirements (§2.6, build 7.5): extract each posting's list `runs` times and score it against the key, before
    and after escalation from the same runs, or one model alone with escalation off. Per group, split and together,
    against both bars, with each item's type against the key's where the key gives one.
    Prints the estimate first, refuses to run when it is above --cap, and stops at --cap. --from recomputes a run's report
    with no call; --baseline scores today's lists with no call."""
    root = Path(root)
    if rejudge:                                      # requirement_items again on a stored run's lists (Robin, Nov 8)
        return rejudge_requirements(source=rejudge, label=label, path=path, cap=cap, root=root, ask=ask, out=out,
                                    gold=gold, jds=jds, reworded=reworded, first_run_all=first_run_all)
    try:
        postings = eval_postings(which, gold, jds, reworded)
    except (OSError, ValueError, KeyError) as e:
        print(f"eval inputs: {e}", file=out)
        return 1
    if baseline:
        return eval_baseline(postings, pairs_path, out, root / "baseline")
    if from_label:
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        write_eval(folder, reverified_run(run), postings)
        print(f"report recomputed from {folder / 'run.json'}, no call made: {folder / 'report.md'}", file=out)
        return 0
    if label is None or path is None or cap is None:
        print("--label, --db and --cap are needed for a run (or --from LABEL, or --baseline)", file=out)
        return 1
    pol = llm.policy()
    if missing := llm.extract_entry_errors(pol):
        print("requirement extraction needs these lines under policy: in config/profile.yaml:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    if runs < 1:
        print("--runs must be 1 or more", file=out)
        return 1
    escalation = llm.requirement_escalation(pol) if escalation is None else escalation
    models = {p: model or llm.knob(pol, "models", p) for p in EXTRACTION_MODEL_PROMPTS}
    core_votes = llm.requirement_core_votes(pol)
    if refused := _refusal(pol, label, root, [(m, None) for m in models.values()], path):
        print(refused, file=out)
        return 1
    postings, first = first_run(postings, EXTRACT_FIRST, path=path, root=root, everything=first_run_all, out=out,
                                name=lambda p: f"posting {p['posting']}")
    with llm.overlaid({"models": models}):
        guess = estimate_extract([p["jd"] for p in postings], llm.policy(), runs, escalation=escalation, core_votes=core_votes)
    lines_mode = llm.requirement_lines_mode(pol)
    what = (f"extraction on {', '.join(sorted(set(models.values())))}, line votes {lines_mode}, escalation "
            f"{'on, ' + llm.knob(pol, 'models', 'requirement_lines_check') if escalation else 'off'}")
    print(f"eval-requirements {label}: {len(postings)} postings, {runs} run{'' if runs == 1 else 's'}, {what}", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if guess["expected"]["dollars"] > cap:
        print(f"the estimate, ${guess['expected']['dollars']:.2f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "requirements", "label": label, "model": ", ".join(sorted(set(models.values()))), "escalation": escalation,
           "escalation_model": llm.knob(pol, "models", "requirement_lines_check"), "runs": runs, "core_votes": core_votes, "cap": cap,
           "requirement_lines_mode": lines_mode,
           "prompt_hashes": _prompt_hashes(*llm.EXTRACT_PROMPTS), "postings": [p["posting"] for p in postings], "extractions": [],
           "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        with llm.overlaid({"spend_cap": cap, "models": models}):
            for n in range(1, runs + 1):
                for p in postings:
                    since = scratch.execute("SELECT COALESCE(max(id), 0) FROM llm_call").fetchone()[0]
                    entry = {"posting": p["posting"], "run": n, "error": None}
                    try:
                        got = extract.extract(scratch, None, jd=p["jd"], escalation=escalation, core_votes=core_votes)
                        entry.update(items=got["items"], before=got["before"], escalations=got["view"]["escalations"],
                                     flags=got["view"]["flags"], lines=len(got["view"]["lines"]), calls=got["calls"], view=got["view"])
                    except Exception as e:           # recorded, counted as a miss of every key item; the cap or the connection stops the run
                        entry["error"] = error_said(scratch, e)
                        stop = _stop_reason(getattr(e, "reason", None))
                    spent = dict(scratch.execute(
                        "SELECT prompt, SUM(COALESCE(cost, timeout_cost, 0)) FROM llm_call WHERE id > ? GROUP BY prompt", (since,)).fetchall())
                    entry["cost"] = {"all": sum(spent.values()), "escalation": sum(v for k, v in spent.items() if k in ESCALATION_PROMPTS),
                                     "by_prompt": spent}
                    run["extractions"].append(entry)
                    _write_run(folder, run)
                    if stop:
                        break
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    report = write_eval(folder, run, postings)
    for mode, groups_ in report["modes"].items():
        for part in ("all", "holdout"):
            g = groups_.get(part) or {}
            if g.get("postings"):
                print(f"  {mode} ({part}): recall {g['recall']:.3f}, precision {g['precision']:.3f}, section {g['section']:.3f}, "
                      f"complete {g['complete']:.3f}; standard {'pass' if g['bars']['standard'] else 'fail'}, "
                      f"stricter {'pass' if g['bars']['stricter'] else 'fail'}", file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


# ---------------------------------------------------------------- calibrate-review --engine typed (§2.6, build 7.6)


TYPED_VOTED = ("review_requirements", "review_consistency")   # three votes each, a page's block cached


def typed_pages(pages: list[dict], gold: Path = GOLD, lists: dict | None = None) -> list[dict]:
    """Each frozen page with its list typed (build 7.6): the pair's own items, keyed by their IDs as his labels are, each
    given its type from the confirmed key (config/review-labels/requirements-gold.json) where one matches it, and its
    core and closed fields (hard_minimum, years_skill, degree_floor and the rest) from a stored extraction run's items
    (`lists`, {posting: items}, eval-requirements' run.json) where one matches; an item neither matches is asked as
    technical (review_typed.scored_items). With `lists` holding the page's posting, the page is reviewed on that run's
    own items instead, as extracted (Robin, Nov 8: his typed labels are on the key's items, which those match). No call."""
    key = json.loads(Path(gold).read_text(encoding="utf-8"))
    closed = ("core", "hard_minimum", "minimum_quote", "years_skill", "preferred_years", "degree_floor", "in_progress_ok", "floor_kind")
    out = []
    for page in pages:
        extracted = (lists or {}).get(str(page["posting_id"]))
        if extracted:
            out.append({**page, "items": [dict(it) for it in extracted], "items_source": "lists"})
            continue
        items = [dict(it) for it in page["items"]]
        found = requirement_eval.match(items, key.get(str(page["posting_id"]), []))
        for it, k in found["matched"] + found["relaxed"]:
            if k.get("type"):
                it["type"] = k["type"]
        extracted = (lists or {}).get(str(page["posting_id"])) or []
        got = requirement_eval.match(items, extracted)
        for it, x in got["matched"] + got["relaxed"]:
            it.setdefault("type", x.get("type"))
            it.update({f: x[f] for f in closed if f in x})
        out.append({**page, "items": items, "items_source": "pairs"})
    return out


def lists_of(label: str | None, root: Path = REQUIREMENTS_DIR) -> dict | None:
    """{posting: items} from an eval-requirements run's first run per posting (--lists LABEL), or None."""
    if label is None:
        return None
    run = json.loads((Path(root) / label / "run.json").read_text(encoding="utf-8"))
    out: dict = {}
    for e in run["extractions"]:
        if not e.get("error") and e["posting"] not in out:
            out[e["posting"]] = extract.reverify(e["items"])   # its closed fields checked again by today's rules
    return out


def reverified_run(run: dict) -> dict:
    """A stored extraction run with every list's closed fields checked again by today's rules (extract.reverify)."""
    return {**run, "extractions": [{**e, "items": extract.reverify(e.get("items") or []), "before": extract.reverify(e.get("before") or [])}
                                   for e in run.get("extractions") or []]}


FIXES_HIGH = ("  the estimate counts three votes a question, as the calibration estimate does, and review_fixes on every page, "
              "which live skips on a page whose fixes can't change its verdict, so the about figure can run high")


def estimate_typed(pages: list[dict], pol: dict, seen: dict, filled: set = frozenset()) -> dict:
    """What a typed calibration run would send and cost (§2.6, build 7.6): per page, the requirement and consistency
    questions three times and review_soft and review_fixes once, the page block cached; item_clear three times over the
    page's own bullets; each bank's clarity fill once per family. Expected at past calls' mean output, else V2_OUT; worst,
    every vote at its most calls and every reply at max_tokens. `filled`, each (latex, letter) whose bank verdicts a cache
    already holds, so no fill is counted for it (bench-review --engine typed, issue 195)."""
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}

    def add(prompt: str, inp: int, calls: float, cached: bool, worst: bool) -> None:
        rates = llm.price(pol, llm.knob(pol, "models", prompt))
        body = _tokens(llm.load(prompt)[1]) + schema_tokens(prompt)
        if prompt in ("review_requirements", "review_soft", "review_fixes"):   # each fills the codebook's slot, read fresh (0151)
            body += _tokens(review.codebook())
        ceiling = llm.knob(pol, "max_tokens", prompt)
        out = ceiling if worst else min(seen.get(prompt, {}).get("tokens_out", V2_OUT), ceiling)
        first = rates["cache_write"] if cached else rates["input"]
        dollars = (inp * first + (calls - 1) * inp * (rates["cache_read"] if cached else rates["input"])
                   + calls * body * rates["input"] + calls * out * rates["output"]) / 1_000_000
        t = tally["worst" if worst else "expected"]
        t["calls"], t["output"], t["dollars"] = t["calls"] + calls, t["output"] + calls * out, t["dollars"] + dollars

    filled = set(filled)
    for page in pages:
        keyed = review_inputs.keyed_items(page["fields"], page["bullets"])
        block = _tokens(review_inputs.page_block(page["fields"], keyed))
        entries = review.item_entries(keyed, page["bullets"], review_checks.bank_of(page["latex"]), set(),
                                      review.block_ids(review_inputs.bank_block(page["latex"])))
        own = _tokens(review_inputs.role_block([("", [{"key": e["ask_key"], "text": e["text"]} for e in entries if e["scope"] == "page"])]))
        for worst in (False, True):
            tries = review.KEYED_TRIES if worst else 1
            for prompt in TYPED_VOTED:
                add(prompt, block, review.VOTES * tries, True, worst)
            add("review_soft", block, tries, True, worst)
            add("review_fixes", block, review.REVIEW_ATTEMPTS if worst else 1, True, worst)
            if any(e["scope"] == "page" for e in entries):
                add("item_clear", own, review.VOTES * tries, False, worst)
        bank = (str(page["latex"]), page["letter"])
        if bank not in filled:
            filled.add(bank)
            tokens = _tokens(review_inputs.bank_block(page["latex"]))
            add("item_clear", tokens, review.VOTES, True, False)
            add("item_clear", tokens, review.VOTES * review.KEYED_TRIES, True, True)
    return {"input": sum(_tokens(review_inputs.page_block(p["fields"], review_inputs.keyed_items(p["fields"], p["bullets"]))) for p in pages),
            **tally}


TYPED_LABELS = LABELS / "typed-labels.json"           # Robin's typed labels, on the confirmed key's items (§2.6, Nov 8)


def typed_labels(path: Path = TYPED_LABELS, gold: Path = GOLD, pairs_dir: Path = PAIRS) -> dict | None:
    """typed-labels.json, checked against the key and the frozen pages, or None when the file doesn't exist."""
    if not Path(path).is_file():
        return None
    key = json.loads(Path(gold).read_text(encoding="utf-8"))
    pairs = {p["id"] for p in review_suite.load_pairs(pairs_dir)}
    return review_calibration.check_typed_labels(json.loads(Path(path).read_text(encoding="utf-8")), key, pairs)


def old_key_labels(pages: list[dict], labels: dict, key: dict) -> dict:
    """{"pid#n": his old labels.json status}, through each pair's R list matched to the key: the class a typed label's
    item had before, where it can be told."""
    out = {}
    for page in pages:
        pid = str(page["posting_id"])
        old = (labels["pairs"].get(page["id"]) or {}).get("requirements") or {}
        for ref, it in review_calibration.key_matches(page["items"], key.get(pid, []), pid).items():
            if it.get("id") in old:
                out[ref] = old[it["id"]]["status"]
    return out


def core_from_folder(root: Path, from_label: str, core_from: str) -> Path:
    """Where `--from LABEL --core-from LISTS` writes its report: out/calibration/<LABEL>-core-<LISTS>-<mode>/, beside the
    run's own folder and never in it (0163), named by review_typed.CORE_MODE so a flag re-score never lands on a park
    one (0177)."""
    return Path(root) / f"{from_label}-core-{core_from}-{review_typed.CORE_MODE}"


def with_core_from(run: dict, lists: dict) -> dict:
    """A stored calibration run with each page's item core taken from another run's stored lists ({posting: items}),
    matched by item ID (0157). ValueError when a page's items aren't that run's items (the same IDs and texts): core
    flags are only moved between the same items."""
    pages = []
    for e in run["pages"]:
        if not e.get("computed"):
            pages.append(e)
            continue
        theirs = lists.get(str(e.get("posting_id")))
        same = lambda items: [(it.get("id"), " ".join(str(it.get("text")).split())) for it in items or []]
        if theirs is None or same(theirs) != same(e["items"]):
            raise ValueError(f"page {e['id']}: its items aren't that run's items for posting {e.get('posting_id')}")
        core = {it["id"]: bool(it.get("core")) for it in theirs}
        pages.append({**e, "items": [{**it, "core": core[it["id"]]} for it in e["items"]]})
    return {**run, "pages": pages}


def rescored_pages(entries: list[dict], banks: dict, ruled: dict | None = None, credential: dict | None = None,
                   spelled=None) -> list[dict]:
    """Each stored typed page scored again with no call under today's rules (the check of 0147): its list re-checked
    (extract.reverify, preferred never core among them), a soft item read present as named, and its score, reachable
    score and verdict recomputed by review_typed.rescored against its own bank at the live park rule, a repeat on a pair
    its `ruled` gives (ledger.two_achievements, by page id; issue 221), or with a credential line its `credential` gives
    on either side (ledger.credential_lines, by page id; issue 953), dropped as a fresh review drops it, and its view
    marked as excused_view marks it; a spelling block whose word `spelled` (a word -> bool) passes today dropped
    (issue 1003)."""
    out = []
    for e in entries:
        if not e.get("computed"):
            out.append(e)
            continue
        view = dict(e.get("view") or {})
        view["requirements"] = [{**q, "answer": "named", "tally": {"answer": "named"}}
                                if q.get("type") in review_typed.SOFT and q.get("answer") == "shown" else q
                                for q in view.get("requirements") or []]
        again = {**e, "items": extract.reverify(e["items"]), "view": view}
        rule = {"ruled": (ruled or {}).get(e["id"], frozenset()), "credential": (credential or {}).get(e["id"], frozenset())}
        out.append({**again, "view": review_typed.excused_view(view, **rule),
                    "computed": {**e["computed"], **review_typed.rescored(again, {}, banks.get(e["id"], ()), **rule,
                                                                          spelled=spelled)}})
    return out


def page_ruled(pages: list[dict]) -> dict:
    """Each calibration page's pairs ruled two achievements, from the ledger beside its own bank (ledger.two_achievements,
    issue 221): page id -> frozensets of bank IDs, so a frozen page reads under the ledger it was frozen with."""
    return {p["id"]: ledger.two_achievements(review_inputs.read_claims(p["latex"])) for p in pages}


def page_credential(pages: list[dict]) -> dict:
    """Each calibration page's credential lines, from the ledger beside its own bank (ledger.credential_lines, issue
    953): page id -> bank IDs, so a frozen page reads under the ledger it was frozen with."""
    return {p["id"]: frozenset(ledger.credential_lines(review_inputs.read_claims(p["latex"]))) for p in pages}


def rescore_reviews(path: str | Path, out: TextIO, latex: Path | None = None, write: bool = False) -> int:
    """cli rescore-reviews --db PATH (0163): every stored live typed review in a database, scored again under today's
    rules with no call (rescored_pages, against the bank, the ledger's two_achievements and its credential_lines as they
    stand), the verdict changes printed, and the repeated pairs today's rules drop counted, before and after, with a
    credential line and ruled two. Without `write` the database is opened read-only and nothing is written to it; run it
    on a .backup copy. With `write` (issue 953) each review of an application not yet sent that the rescore changes is
    written back, its view (pairs marked dropped, must-revise fixes made again), its v1-shaped reply, its score and
    verdict and the application's review_score and review_verdict, in one transaction that writes a row only while it
    still holds the review read and is unsent; a sent page keeps what it was sent with. A typed review stored before
    0163 kept no view or items, so it can't be rescored and is counted apart."""
    src = _source(path, out)
    if src is None:
        return 1
    latex = Path(latex or tailor.CONFIG / "latex")
    with contextlib.closing(src):
        rows = src.execute("""SELECT a.id, a.posting_id, a.review, a.submitted_at, p.title FROM application a
                              JOIN posting p ON p.id = a.posting_id WHERE a.review IS NOT NULL ORDER BY a.id""").fetchall()
    entries, without = [], []
    for row in rows:
        stored = json.loads(row["review"])
        if stored.get("engine") != "typed" or not stored.get("computed"):
            continue
        if stored.get("view") is None or stored.get("items") is None:
            without.append(row["id"])
            continue
        entries.append({"id": row["id"], "posting_id": row["posting_id"], "title": row["title"], "computed": stored["computed"],
                        "items": stored["items"], "view": stored["view"], "fixes_mode": stored.get("fixes_mode"),
                        "fixes_asked": stored.get("fixes_asked"), "sent": row["submitted_at"] is not None,
                        "stored": stored, "raw": row["review"]})
    claims = review_inputs.read_claims(latex) if entries else {}
    bank = set(review_checks.bank_of(latex)) if entries else set()
    ruled = ledger.two_achievements(claims) if entries else frozenset()   # issue 221
    credential = frozenset(ledger.credential_lines(claims)) if entries else frozenset()   # issue 953
    own = review_checks.inputs(latex)["words"] if entries else frozenset()   # the skills block's words too (issue 1003)
    words = review_checks.dictionary() if entries else frozenset()
    wrong = review_checks.misspellings(pdf.load_checks(tailor.CONFIG / "resume-checks.yaml")) if entries else frozenset()
    again = rescored_pages(entries, {e["id"]: bank for e in entries}, {e["id"]: ruled for e in entries},
                           {e["id"]: credential for e in entries},
                           spelled=lambda w: review_checks.known(w, words, own, wrong))
    changed, writes = 0, []
    for before, after in zip(entries, again):
        old, new = before["computed"], after["computed"]
        if (old.get("verdict"), old.get("score")) != (new.get("verdict"), new.get("score")):
            changed += 1
            print(f"application {before['id']} (posting {before['posting_id']}, {before['title']}): {old.get('verdict')} {old.get('score')} -> "
                  f"{new.get('verdict')} {new.get('score')}" + (f"; parks on {', '.join(new.get('uncovered_core') or [])}"
                                                             if new.get("verdict") == "park" and new.get("uncovered_core") else ""), file=out)
        if not before["sent"] and ((old.get("verdict"), old.get("score")) != (new.get("verdict"), new.get("score"))
                                   or before["view"] != after["view"]):
            writes.append((before, after))
    for when, rows_ in (("before", entries), ("after", again)):
        counts = dropped_counts(rows_, credential, ruled)
        print(f"repeated pairs counted {when}: {counts['credential']} with a credential line, {counts['ruled']} ruled two achievements "
              f"({counts['credential_unsent']} and {counts['ruled_unsent']} on unsent pages)", file=out)
    print(f"{len(entries)} typed review{'' if len(entries) == 1 else 's'} rescored with no call, {changed} changed; "
          f"{len(without)} stored before 0163 with no view to rescore" + (f" (applications {', '.join(map(str, without))})" if without else "")
          + (f"; nothing written to {path}" if not write else ""), file=out)
    if write:
        print(f"{write_rescored(path, writes)} unsent review{'' if len(writes) == 1 else 's'} written to {path}, "
              f"of {len(writes)} the rescore changed", file=out)
    return 0


def dropped_counts(entries: list[dict], credential, ruled=frozenset()) -> dict:
    """How many repeated bullet pairs the stored views count with a credential line on either side, and on a pair Robin
    ruled two achievements, in all and on unsent pages (issue 953's ground truth)."""
    counts = {"credential": 0, "ruled": 0, "credential_unsent": 0, "ruled_unsent": 0}
    for e in entries:
        ids = {b.get("key"): b.get("id") for b in (e.get("view") or {}).get("bullets") or []}
        for p in (e.get("view") or {}).get("pairs") or []:
            if p.get("kind") != "repeat" or not p.get("counted") or p.get("summary"):
                continue
            kind = review_typed.excused(p.get("keys") or [], ids, frozenset(ruled), credential)
            kind = {"ruled_two": "ruled"}.get(kind, kind)
            if kind:
                counts[kind] += 1
                counts[kind + "_unsent"] += not e.get("sent")
    return counts


def write_rescored(path: str | Path, writes: list[tuple[dict, dict]]) -> int:
    """rescore-reviews --write (issue 953): each (stored, rescored) review written to the application it was read from,
    in one transaction, only while the row still holds the review read and is unsent. How many it wrote."""
    wrote = 0
    conn = db.connect(path)
    with contextlib.closing(conn), db.transaction(conn):
        for before, after in writes:
            row = conn.execute("SELECT review, submitted_at FROM application WHERE id = ?", (before["id"],)).fetchone()
            if row is None or row["submitted_at"] is not None or row["review"] != before["raw"]:
                continue                             # sent or reviewed again since it was read: left as it is
            computed = {k: v for k, v in after["computed"].items() if k not in ("view", "items")}
            review_ = {**before["stored"], "computed": computed, "view": after["view"], "items": after["items"],
                       "corrected": review_typed.as_v1(after["view"], computed), "rescored_on": dt.date.today().isoformat()}
            db.update(conn, "application", before["id"], {"review": review_, "review_score": computed.get("score"),
                                                         "review_verdict": computed.get("verdict")})
            wrote += 1
    return wrote


def write_typed_calibration(folder: Path, run: dict, labels: dict, pages: list[dict] | None = None,
                            typed: dict | None = None, gold: Path = GOLD) -> dict:
    # `typed` None: no typed-labels.json, and labels.json's verdicts stand; a file, even one with no verdicts, replaces them
    """The typed calibration's report from a run's stored pages, written beside them: report.json and report.md, with
    the park line fitted on the reachable score and the send line held at 75 until his labels hold 8 sends; with his
    typed labels (`typed`), the items against them, his verdicts in place of labels.json's, and his core answers with
    each page rescored. No call."""
    verdicts = None if typed is None else dict(typed.get("verdicts") or {})
    typed = typed or {}
    if pages is not None:                            # a recompute applies today's rules to every stored page (0147)
        banks = {p["id"]: set(review_checks.bank_of(p["latex"])) for p in pages}
        run = {**run, "pages": rescored_pages(run["pages"], banks, page_ruled(pages), page_credential(pages))}
    report = review_calibration.typed_build(run["pages"], labels, verdicts)
    report["core_mode"] = review_typed.CORE_MODE      # Robin, Nov 9: "off", "park" or "flag"
    if run.get("core_from"):                         # core taken from another run's stored lists (0163)
        report["core_from"] = run["core_from"]
    if pages is not None and (typed.get("items") or typed.get("core")):
        key = json.loads(Path(gold).read_text(encoding="utf-8"))
        posting_of = {p["id"]: p["posting_id"] for p in pages}
        banks, ruled = {p["id"]: set(review_checks.bank_of(p["latex"])) for p in pages}, page_ruled(pages)
        cred = page_credential(pages)
        if typed.get("items"):
            report["typed_items"] = review_calibration.typed_label_items(run["pages"], typed, key, posting_of,
                                                                         old_key_labels(pages, labels, key))
        if typed.get("core"):
            his = verdicts if verdicts is not None else {pid: lab.get("verdict") for pid, lab in labels["pairs"].items()}
            report["typed_core"] = review_calibration.typed_label_core(
                run["pages"], typed, key, posting_of, lambda e, core: review_typed.rescored(e, core, banks.get(e["id"], ()), ruled=ruled.get(e["id"], frozenset()), credential=cred.get(e["id"], frozenset())), his)
    if pages is not None:                            # both park rules on this run, with no call (Robin, Nov 8)
        key = json.loads(Path(gold).read_text(encoding="utf-8"))
        posting_of = {p["id"]: p["posting_id"] for p in pages}
        banks, ruled = {p["id"]: set(review_checks.bank_of(p["latex"])) for p in pages}, page_ruled(pages)
        cred = page_credential(pages)
        his = verdicts if verdicts is not None else {pid: lab.get("verdict") for pid, lab in labels["pairs"].items()}
        overrides = ({e["id"]: review_calibration.core_overrides(e, typed, key, posting_of) for e in run["pages"] if e.get("computed")}
                     if typed.get("core") else None)
        report["park_rules"] = review_calibration.park_rules(
            run["pages"], his, lambda e, core, rule: review_typed.rescored(e, core, banks.get(e["id"], ()), rule, ruled=ruled.get(e["id"], frozenset()), credential=cred.get(e["id"], frozenset())), overrides)
        if review_typed.CORE_MODE == "flag":         # must-haves flag, never park (Robin, Nov 9, 08:09)
            report["flags"] = review_calibration.flag_counts(
                run["pages"], his, lambda e, core: review_typed.rescored(e, core, banks.get(e["id"], ()), ruled=ruled.get(e["id"], frozenset()), credential=cred.get(e["id"], frozenset())), overrides)
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    _report_md(folder, review_calibration.typed_report_md(report, run["label"]), run)
    return report


@keeps_replies
def calibrate_typed(*, label: str | None, path: str | Path | None, root: Path, ask: Callable[[], bool], out: TextIO,
                    from_label: str | None, pages: list[dict], labels: dict, lists: str | None = None, cap: float | None = None,
                    core_from: str | None = None, first: dict | None = None) -> int:
    """The typed review on the 38 frozen pages against his labels (§2.6, build 7.6): each page's typed score, reachable
    score and verdict, the asked items' statuses, and the lines fitted; or with --from, the report again from a run's
    stored pages, no call. It changes no knob."""
    pol = llm.policy()
    if from_label:
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        if core_from:                                # each item's core from another run's stored lists (0157)
            try:
                run = with_core_from(run, lists_of(core_from))
            except (OSError, ValueError, KeyError) as e:
                print(f"--core-from {core_from}: {e}", file=out)
                return 1
            print(f"core flags from {core_from}'s stored lists, matched by item ID", file=out)
            run = {**run, "core_from": core_from}
            folder = core_from_folder(root, from_label, core_from)   # its own report, never over the run's (0163)
            folder.mkdir(parents=True, exist_ok=True)
        write_typed_calibration(folder, run, labels, pages, typed_labels())
        print(f"report recomputed from {root / from_label / 'run.json'}, no call made: {folder / 'report.md'}", file=out)
        return 0
    if label is None or path is None:
        print("--label and --db are needed for a run (or --from LABEL to recompute one)", file=out)
        return 1
    if missing := llm.typed_entry_errors(pol):
        print("the typed review needs these lines under policy: in config/profile.yaml:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    prompts = llm.TYPED_CALLS
    models = {p: llm.knob(pol, "models", p) for p in prompts}
    efforts = {p: (pol.get("effort") or {}).get(p) for p in prompts}
    if refused := _refusal(pol, label, root, [(models[p], efforts[p]) for p in prompts], path) or next(
            (r for p in prompts if (r := thinking_refusal(pol, p, models[p], efforts[p]))), None):
        print(refused, file=out)
        return 1
    try:
        stored = lists_of(lists)
        typed_ = typed_pages(pages, lists=stored)
        for latex in {p["latex"] for p in pages}:
            review_checks.ready(latex, strict=False)
    except (OSError, ValueError, KeyError) as e:
        print(e, file=out)
        return 1
    if lists:                                        # coverage, before anything is asked (the re-check of 0128)
        # covered only by a non-empty stored list, as typed_pages reads it (the re-check of 0130)
        missing = sorted({str(p["posting_id"]) for p in pages if not stored.get(str(p["posting_id"]))}, key=lambda x: int(x) if x.isdigit() else 0)
        covered = sum(bool(stored.get(str(p["posting_id"]))) for p in pages)
        print(f"--lists {lists}: {covered} of {len(pages)} frozen pages have their posting in that run"
              + (f"; missing postings: {', '.join(missing)}" if missing else ""), file=out)
        if missing:
            print(f"refused: {len(pages) - covered} pages would fall back to their old R lists (postings {', '.join(missing)}); "
                  "nothing sent", file=out)
            return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        seen = {p: _usage(src, p) for p in prompts}
    finally:
        src.close()
    guess = estimate_typed(typed_, pol, seen)
    print(f"calibrate-review {label}: {len(pages)} frozen pages, engine typed, {', '.join(sorted(set(models.values())))}"
          + (f", lists from {lists}" if lists else ", no stored lists: no item is core"), file=out)
    _print_estimate(guess, out)
    print_first(first or {}, out)
    print(FIXES_HIGH, file=out)                      # review_fixes counted on every page, an upper bound (issue 1135)
    if cap is not None and guess["expected"]["dollars"] > cap:   # --cap: refused above it, as eval-requirements' (Nov 8)
        print(f"the estimate, ${guess['expected']['dollars']:.2f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if not ask():
        print("nothing sent", file=out)
        return 0
    limit = at_most(guess) if cap is None else min(cap, at_most(guess))   # the run stops there, what ran kept for --from
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "calibration", "label": label, "source": str(path), "at_most": limit, "cap": cap, "runs": 1, "lists": lists,
           "config": {"engine": "typed", "models": models, "efforts": efforts, "thinking": {p: (pol.get("thinking") or {}).get(p) for p in prompts}},
           "prompt_hashes": _prompt_hashes(*prompts, replies=TYPED_REPLY_MODELS),
           "schema_hashes": schema_hashes(*prompts, replies=TYPED_REPLY_MODELS), "pages": [], "first_run": first or {}}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": limit}):
            for page in typed_:
                entry = {"id": page["id"], "posting_id": page["posting_id"], "title": page["title"], "bank": page["latex"].name,
                         "texts": page["texts"], "kinds": page["kinds"], "items": page["items"],
                         "items_source": page.get("items_source"), "error": None}
                try:
                    stored = review.review_typed(scratch, None, fields=page["fields"], page=page["bullets"], items=page["items"],
                                                 latex=page["latex"], title=page["title"], posting_id=None, strict=False,
                                                 also=(tailor.CONFIG / "latex",), keep_view=True, letter=page["letter"])
                    entry.update(votes=stored["reply"]["votes"], computed=stored["computed"], view=stored["view"], calls=stored["calls"],
                                 unanswered=stored.get("unanswered", []))
                except Exception as e:               # recorded, and the run goes on unless it was the cap or the connection
                    entry["error"] = error_said(scratch, e)
                    stop = _stop_reason(getattr(e, "reason", None))
                run["pages"].append(entry)
                _write_run(folder, run)
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    report = write_typed_calibration(folder, run, labels, pages, typed_labels())
    print(f"  verdict agreement {report['verdict']['agreement']}; park line {report['lines']['park']}; send line {report['lines']['send']['line']}",
          file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


# ---------------------------------------------------------------- calibrate-review --engine jev (§2.6, issue 233)


JEV_PROMPT = "jev_requirements"
PAGE_ITEMS = "== The page's items, keyed, in print order =="


def jev_state(page: dict) -> str:
    """A frozen page's text as the typed review reads it: its items keyed in print order under their sections, the part
    of the page block below the posting and its list (review_inputs.page_block)."""
    block = review_inputs.page_block(page["fields"], review_inputs.keyed_items(page["fields"], page["bullets"]))
    return block[block.index(PAGE_ITEMS):]


def jev_questions(page: dict, labels: dict, key: dict) -> dict[str, dict]:
    """{question name: its fields} for each item of the page he labelled, `i<n>` for the key's n-th item of its posting:
    the item's text and its section, from the confirmed key his labels are on."""
    items = key[str(page["posting_id"])]
    out = {}
    for ref in labels:
        n = int(ref.split("#")[1])
        out[f"i{n}"] = {"item": " ".join(items[n - 1]["text"].split()), "section": items[n - 1]["section"]}
    return out


def jev_requests(pages: list[dict], typed: dict, key: dict) -> list[dict]:
    """Each frozen page he labelled items on, with its state and its questions, in the pairs' order."""
    out = []
    for page in pages:
        labels = (typed.get("items") or {}).get(page["id"]) or {}
        if labels:
            out.append({"page": page, "state": jev_state(page), "questions": jev_questions(page, labels, key), "labels": labels})
    return out


def estimate_jev(requests: list[dict], pol: dict, model: str) -> dict:
    """What a jev run would send and cost: one call a page; expected at CHARS_PER_TOKEN, at most a token per byte of the

left out of the public code: the working candidate's own material
"""
    rate = llm.price(pol, model)["input"]
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}
    for r in requests:
        _, body = llm.decision_request(JEV_PROMPT, model, r["state"], r["questions"])
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        tally["expected"]["calls"] += 1
        tally["worst"]["calls"] += 1
        tally["expected"]["dollars"] += _tokens(text) * rate / 1_000_000
        tally["worst"]["dollars"] += len(text.encode()) * rate / 1_000_000
    return {"input": sum(_tokens(r["state"]) for r in requests), "questions": sum(len(r["questions"]) for r in requests), **tally}


def fallback_of(root: Path, label: str) -> tuple[dict, dict]:
    """(the stored typed calibration run named by --fallback, its review_requirements spend from its scratch database:
    {dollars, calls, pages}). ValueError when it is no typed calibration run (§2.6, Calibration: the jev engine)."""
    folder = Path(root) / label
    try:
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"--fallback {label}: no run.json in {folder}") from None
    if run.get("kind") != "calibration" or (run.get("config") or {}).get("engine") != "typed":
        raise ValueError(f"--fallback {label}: not a calibrate-review --engine typed run")
    if not (folder / "scratch.db").is_file():
        raise ValueError(f"--fallback {label}: no scratch.db in {folder}, so no stored calls to price")
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        dollars, calls = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0), COUNT(*) FROM llm_call "
                                      "WHERE prompt = 'review_requirements'").fetchone()
    return run, {"dollars": dollars, "calls": calls, "pages": sum(1 for e in run["pages"] if e.get("computed"))}


def write_jev_calibration(folder: Path, run: dict, pages: list[dict], typed: dict, key: dict, fallback: dict, spend: dict) -> dict:
    """report.json and report.md of a jev run, from its stored answers and the fallback run's, each fallback page scored
    again under today's rules as the typed report reads it (rescored_pages). No call."""
    banks = {p["id"]: set(review_checks.bank_of(p["latex"])) for p in pages}
    again = rescored_pages(fallback["pages"], banks, page_ruled(pages))
    posting_of = {p["id"]: p["posting_id"] for p in pages}
    theirs = review_calibration.typed_label_items(again, typed, key, posting_of)
    fallback_answer = {(r["page"], r["item"]): r["typed"] for r in theirs["rows"]}
    answered = {e["id"]: e.get("answers") or {} for e in run["pages"] if not e.get("error")}
    items = []
    for pair, labels in (typed.get("items") or {}).items():
        if pair not in posting_of:                   # the frozen pages the run was given: all 38 but in a test
            continue
        pid = str(posting_of[pair])
        for ref, label in labels.items():
            n = int(ref.split("#")[1])
            got = (answered.get(pair) or {}).get(f"i{n}")
            items.append({"page": pair, "item": ref, "label": label, "text": key[pid][n - 1]["text"] if pid in key else "",
                          "jev": None if got is None else {"choice": got["choice"], "confidence": got["confidence"]},
                          "fallback": fallback_answer.get((pair, ref))})
    ok = [e for e in run["pages"] if not e.get("error")]
    cost = {"jev_dollars": run.get("spent", sum(e.get("cost") or 0 for e in ok)), "jev_calls": len(ok),
            "jev_gateway_dollars": run.get("gateway_spent"),
            "fallback_dollars": spend["dollars"], "fallback_calls": spend["calls"], "fallback_pages": spend["pages"]}
    report = review_calibration.jev_build(items, cost)
    report.update(model=run["config"]["model"], fallback_label=run["fallback"],
                  errors=[{"page": e["id"], "error": e["error"]} for e in run["pages"] if e.get("error")])
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    text = review_calibration.jev_report_md(report, run["label"])
    if report["errors"]:
        text += "\n## Pages with no answer\n\n" + "\n".join(f"- {e['page']}: {e['error']}" for e in report["errors"]) + "\n"
    if run.get("stopped"):
        text += f"\nThe run stopped: {run['stopped']}; the report covers what ran.\n"
    _report_md(folder, text, run)
    return report


@keeps_replies
def calibrate_jev(*, label: str | None, root: Path, ask: Callable[[], bool], out: TextIO, from_label: str | None, pages: list[dict],
                  model: str | None, fallback: str | None, cap: float | None, first: dict | None = None) -> int:
    """calibrate-review --engine jev (§2.6, Calibration: the jev engine; issue 233): one llm.decide call a frozen page he

left out of the public code: the working candidate's own material
"""
    typed = typed_labels()
    if not typed or not typed.get("items"):
        print(f"no typed item labels in {TYPED_LABELS}: the jev engine is measured against them", file=out)
        return 1
    key = json.loads(GOLD.read_text(encoding="utf-8"))
    if not fallback:
        print("--fallback LABEL is needed: a stored calibrate-review --engine typed run, whose answers stand in for Sonnet", file=out)
        return 1
    try:
        fb_run, spend = fallback_of(root, fallback)
    except (OSError, ValueError, sqlite3.Error) as e:
        print(e, file=out)
        return 1
    if from_label:
        folder = root / from_label
        try:
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--from {from_label}: no run.json in {folder}", file=out)
            return 1
        if (run.get("config") or {}).get("engine") != "jev":
            print(f"--from {from_label}: not a jev run", file=out)
            return 1
        write_jev_calibration(folder, {**run, "fallback": fallback}, pages, typed, key, fb_run, spend)
        print(f"report recomputed from {folder / 'run.json'} beside {fallback}, no call made: {folder / 'report.md'}", file=out)
        return 0
    if label is None or model is None:
        print("--label and --model are needed for a run (or --from LABEL to recompute one)", file=out)
        return 1
    pol = llm.policy()
    if not LABEL.fullmatch(label):
        print(f"label {label!r}: letters, digits, dots, dashes and underscores only", file=out)
        return 1
    if (root / label).exists():
        print(f"{root / label} already exists: choose another label", file=out)
        return 1
    if not llm.PINNED_DECIDER.fullmatch(model):
        print(f"--model {model!r}: a pinned version, as typesafe-ai/jev-1.14.0 is, never the bare alias", file=out)
        return 1
    try:
        llm.price(pol, model)
    except KeyError as e:
        print(f"{e.args[0]}: give the Jev price in a --policy file's prices: lines", file=out)
        return 1
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    requests = jev_requests(pages, typed, key)
    guess = estimate_jev(requests, pol, model)
    print(f"calibrate-review {label}: {len(requests)} frozen pages with his typed labels, {guess['questions']} items, engine jev on "
          "left out of the public code: the working candidate's own material", file=out)
    print(f"  {len(requests)} calls, about {guess['input']:,} tokens of page; about ${guess['expected']['dollars']:.4f}, at most "
          f"${guess['worst']['dollars']:.4f} (a token per byte); output is free", file=out)
    print_first(first or {}, out)
    if cap is not None and guess["expected"]["dollars"] > cap:
        print(f"the estimate, ${guess['expected']['dollars']:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if not ask():
        print("nothing sent", file=out)
        return 0
    limit = at_most(guess) if cap is None else min(cap, at_most(guess))
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "calibration", "label": label, "at_most": limit, "cap": cap, "runs": 1, "fallback": fallback,
           "config": {"engine": "jev", "model": model}, "prompt_hashes": _prompt_hashes(JEV_PROMPT), "pages": [],
           "first_run": first or {}}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        with llm.overlaid({"spend_cap": limit}):
            for r in requests:
                page = r["page"]
                entry = {"id": page["id"], "posting_id": page["posting_id"], "title": page["title"], "error": None}
                try:
                    got = llm.decide(JEV_PROMPT, conn=scratch, job_id=None, model=model, state=r["state"], questions=r["questions"])
                    llm.connection_failures = 0      # Jev's reply breaks this run's row; decide leaves it to the run (#528)
                    row = scratch.execute("SELECT tokens_in, cost, gateway_cost FROM llm_call WHERE id = ?", (got.llm_call_id,)).fetchone()
                    entry.update(answers=got.answers, llm_call_id=got.llm_call_id, tokens_in=row["tokens_in"], cost=row["cost"],
                                 gateway_cost=row["gateway_cost"])
                except Exception as e:               # recorded, and the run goes on unless it was the cap, a 429 or the connection
                    entry["error"] = f"{type(e).__name__}: {getattr(e, 'reason', None) or e}"
                    stop = _stop_reason(getattr(e, "reason", None))
                run["pages"].append(entry)
                _write_run(folder, run)
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"], run["gateway_spent"] = done.execute(
            "SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0), SUM(gateway_cost) FROM llm_call").fetchone()
    if stop:
        run["stopped"] = stop
    _write_run(folder, run, final=True)
    report = write_jev_calibration(folder, run, pages, typed, key, fb_run, spend)
    for t in report["thresholds"]:
        print(f"  at {t['threshold']}: coverage {t['coverage']}, Jev {t['jev']['share']} (kappa {t['jev']['kappa']}), the fallback "
              f"{t['fallback_same']['share']} on the same items; cascade {t['cascade']['share']} against "
              f"{report['fallback_all']['share']}", file=out)
    print(f"spent ${run['spent']:.4f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


def decide_run(prompt: str, scratch: sqlite3.Connection, model: str, requests: list[dict], limit: float,
               save: Callable[[list], None]) -> tuple[list[dict], str | None]:
    """Each request, {state, questions, and its tag}, sent through llm.decide in turn under the spend cap `limit`, the
    calls written to `scratch` (cli bench-select, issue 343): (one entry per request sent, its tag with its answers or
    its error, and its call; why the run stopped, or None), `save` given the entries after each. A failed call is
    recorded and the run goes on, unless it was the cap, a 429 or the connection (_stop_reason)."""
    done, stop = [], None
    llm.connection_failures = 0
    with llm.overlaid({"spend_cap": limit}):
        for r in requests:
            entry = {**{k: v for k, v in r.items() if k not in ("state", "questions")}, "error": None}
            try:
                got = llm.decide(prompt, conn=scratch, job_id=None, model=model, state=r["state"], questions=r["questions"])
                llm.connection_failures = 0          # Jev's reply breaks this run's row; decide leaves it to the run (#528)
                entry.update(answers=got.answers, llm_call_id=got.llm_call_id)
            except Exception as e:                   # recorded, and the run goes on unless it was the cap, a 429 or the connection
                entry.update(error=f"{type(e).__name__}: {getattr(e, 'reason', None) or e}", asked=list(r["questions"]))
                stop = _stop_reason(getattr(e, "reason", None))
            done.append(entry)
            save(done)
            if stop:
                break
    return done, stop


# ---------------------------------------------------------------- eval-requirements --rejudge (Robin, Nov 8)


JUDGED = ("type", "core", "core_reason", *extract.CLOSED_FIELDS)
JUDGED_FLAGS = ("type_unanswered", "core_split", "preferred_never_core", "minimum_quote_unverified", "years_skill_unverified",
                "preferred_years_unverified", "experience_kind_unverified", "degree_floor_unverified", "degree_floor_not_minimum",
                "in_progress_unverified", "clearance_unverified")
REJUDGE_ITEM_OUT = 175                               # an item's answer with its closed fields, output tokens


def unjudged(items: list[dict]) -> list[dict]:
    """A stored list's items with every judgment the items call gave taken off, each item's text, section, lead-in,
    alternatives, keys, source and ID kept: what --rejudge asks again."""
    return [{**{k: v for k, v in it.items() if k not in JUDGED},
             "flags": [f for f in it.get("flags") or [] if f not in JUDGED_FLAGS]} for it in items]


def repriced_ratio(folder: Path, pol: dict, model: str) -> tuple[float | None, bool]:
    """The source run's requirement_items calls in its scratch.db, read read-only, that have tokens and a recorded cost:
    their total repriced at `model`'s prices (`llm.cost`) over their total recorded cost, and whether every one of them
    ran on `model` (the ratio then exactly 1). (None, False) when there is no scratch.db or no such call (issue 304)."""
    path = Path(folder) / "scratch.db"
    if not path.is_file():
        return None, False
    try:
        with contextlib.closing(db.read_only(path)) as conn:
            rows = conn.execute(
                "SELECT model, tokens_in, tokens_out, cache_read_tokens, cache_write_tokens, cache_write_1h_tokens, cost "
                "FROM llm_call WHERE prompt = 'requirement_items' AND cost IS NOT NULL "
                "AND (tokens_in IS NOT NULL OR tokens_out IS NOT NULL)").fetchall()
    except sqlite3.Error:
        return None, False
    recorded = sum(r["cost"] for r in rows)
    if not rows or recorded <= 0:
        return None, False
    if all(r["model"] == model for r in rows):
        return 1.0, True
    repriced = sum(llm.cost(pol, model, tokens_in=r["tokens_in"], tokens_out=r["tokens_out"], cache_read=r["cache_read_tokens"],
                            cache_write=r["cache_write_tokens"], cache_write_1h=r["cache_write_1h_tokens"]) or 0.0 for r in rows)
    return repriced / recorded, False


def estimate_rejudge(entries: list[dict], jds: dict, pol: dict, core_votes: int, *, source: Path | None = None,
                     source_model: str | None = None) -> dict:
    """What asking requirement_items again over each stored list costs: `core_votes` calls a list over its own item count,
    the posting and the listing in; worst, every call at its most tries and max_tokens. The expected figure is at least
    110% of what the source run spent on requirement_items, where it recorded that, repriced at the asked model's prices
    from the source run's calls in its scratch.db (issue 304): with none there to reprice, the floor stands as spent when
    the source's `model` names exactly the asked model, and there is no floor otherwise. Without `source`, the floor is
    the spend as recorded."""
    model = llm.knob(pol, "models", "requirement_items")
    rates = llm.price(pol, model)
    body = _tokens(llm.load("requirement_items")[1]) + schema_tokens("requirement_items")
    ceiling = llm.knob(pol, "max_tokens", "requirement_items")
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}
    spent = 0.0
    for e in entries:
        n = len(e["items"])
        inp = _tokens(jds[e["posting"]]) + n * 30 + body
        for worst, calls, out in ((False, core_votes, n * REJUDGE_ITEM_OUT), (True, core_votes * review.KEYED_TRIES, ceiling)):
            t = tally["worst" if worst else "expected"]
            t["calls"] += calls
            t["output"] += calls * out
            t["dollars"] += calls * (inp * rates["input"] + out * rates["output"]) / 1_000_000
        spent += ((e.get("cost") or {}).get("by_prompt") or {}).get("requirement_items", 0.0)
    same, repriced = True, spent
    if source is not None:
        ratio, same = repriced_ratio(source, pol, model)
        if ratio is None:
            same = [m.strip() for m in (source_model or "").split(",") if m.strip()] == [model]
            repriced = spent if same else None
        else:
            repriced = spent * ratio
    if repriced is not None:
        tally["expected"]["dollars"] = max(tally["expected"]["dollars"], 1.1 * repriced)
    return {"input": 0, **tally, "source_items_spend": spent, "repriced_items_spend": repriced, "same_model": same, "model": model}


def core_changes(old: list[dict], new: list[dict]) -> dict:
    """How many items changed core between two runs' lists, matched by posting, run and item ID, required and preferred
    apart: {section: {items, changed, to_core, from_core}}."""
    before = {(e["posting"], e["run"], it.get("id")): bool(it.get("core")) for e in old if not e.get("error") for it in e["items"]}
    out = {s: {"items": 0, "changed": 0, "to_core": 0, "from_core": 0} for s in ("required", "preferred")}
    for e in new:
        if e.get("error"):
            continue
        for it in e["items"]:
            was = before.get((e["posting"], e["run"], it.get("id")))
            if was is None:
                continue
            row = out["required" if it.get("section") == "required" else "preferred"]
            row["items"] += 1
            if bool(it.get("core")) != was:
                row["changed"] += 1
                row["to_core" if it.get("core") else "from_core"] += 1
    return out


@keeps_replies
def rejudge_requirements(*, source: str, label: str | None, path: str | Path | None, cap: float | None, root: Path, ask, out: TextIO,
                         gold: Path = GOLD, jds: Path = JDS, reworded: Path = REWORDED, first_run_all: bool = False) -> int:
    """eval-requirements --rejudge SOURCE --label NEW --cap X (Robin, Nov 8): requirement_items asked again, at the source
    run's core votes, on each stored list of run SOURCE; no line votes, no split, no core escalation. Writes run NEW with
    the same items, their new types, core and closed fields, and its usual report, which carries the type gate against
    the key, and how many items changed core, required and preferred apart. Paid: the estimate, the y/N question and
    --cap as a normal run."""
    if label is None or path is None or cap is None:
        print("--rejudge needs --label, --db and --cap", file=out)
        return 1
    try:
        src_run = json.loads((root / source / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"--rejudge {source}: no run.json in {root / source}", file=out)
        return 1
    pol = llm.policy()
    if missing := llm.extract_entry_errors(pol):
        print("requirement extraction needs these lines under policy: in config/profile.yaml:", file=out)
        for line in missing:
            print(f"  {line}", file=out)
        return 1
    postings = {p["posting"]: p for p in eval_postings("all", gold, jds, reworded)}
    entries = [e for e in src_run["extractions"] if not e.get("error") and e["posting"] in postings]
    core_votes = src_run.get("core_votes") or 1
    if refused := _refusal(pol, label, root, [(llm.knob(pol, "models", "requirement_items"), None)], path):
        print(refused, file=out)
        return 1
    entries, first = first_run(entries, ["requirement_items"], path=path, root=root, everything=first_run_all, out=out,
                               name=lambda e: f"posting {e['posting']}", key=lambda e: e["posting"])
    guess = estimate_rejudge(entries, {k: p["jd"] for k, p in postings.items()}, pol, core_votes, source=root / source,
                             source_model=src_run.get("model"))
    model = guess["model"]
    spend = f"the source run spent ${guess['source_items_spend']:.2f} on that call"
    if not guess["same_model"] and guess["repriced_items_spend"] is not None:
        spend += f"; at {model}'s prices, ${guess['repriced_items_spend']:.2f}"
    print(f"eval-requirements --rejudge {source} as {label}: {len(entries)} stored lists, {sum(len(e['items']) for e in entries)} items, "
          f"requirement_items on {model}, {core_votes} core vote{'' if core_votes == 1 else 's'}; {spend}", file=out)
    if guess["repriced_items_spend"] is None:
        print(f"no floor: the source run's calls aren't there to reprice at {model}'s prices", file=out)
    _print_estimate(guess, out)
    print_first(first, out)
    if guess["expected"]["dollars"] > cap:
        print(f"the estimate, ${guess['expected']['dollars']:.2f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if not ask():
        print("nothing sent", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    run = {**{k: v for k, v in src_run.items() if k not in ("extractions", "spent", "stopped", "policy_lines")}, "label": label, "cap": cap,
           "rejudged_from": source, "prompt_hashes": _prompt_hashes(*llm.EXTRACT_PROMPTS), "extractions": [], "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures = 0
    stop = None
    try:
        db.migrate(scratch)
        with llm.overlaid({"spend_cap": cap}):
            for e in entries:
                since = scratch.execute("SELECT COALESCE(max(id), 0) FROM llm_call").fetchone()[0]
                entry = {**e, "error": None}
                try:
                    calls = extract.Calls(scratch, None)
                    view = {"escalations": []}
                    entry["items"] = extract.judge_items(calls, unjudged(e["items"]), postings[e["posting"]]["jd"], core_votes, False, view)
                    entry["core_votes"] = view.get("core_votes")
                except Exception as err:             # recorded, counted as a miss of every key item; the cap or the connection stops it
                    entry["error"] = f"{type(err).__name__}: {getattr(err, 'reason', err)}"
                    stop = _stop_reason(getattr(err, "reason", None))
                spent = dict(scratch.execute(
                    "SELECT prompt, SUM(COALESCE(cost, timeout_cost, 0)) FROM llm_call WHERE id > ? GROUP BY prompt", (since,)).fetchall())
                entry["cost"] = {"all": sum(spent.values()), "escalation": 0.0, "by_prompt": spent}
                run["extractions"].append(entry)
                _write_run(folder, run)
                if stop:
                    break
    finally:
        scratch.close()
    with contextlib.closing(db.read_only(folder / "scratch.db")) as done:
        run["spent"] = done.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    if stop:
        run["stopped"] = stop
    run["core_changes"] = core_changes(src_run["extractions"], run["extractions"])
    _write_run(folder, run, final=True)
    report = write_eval(folder, run, list(postings.values()))
    changes = run["core_changes"]
    lines = ["", "## Core, rejudged", "", f"Against {source}: " + "; ".join(
        f"{s}: {c['changed']} of {c['items']} items changed core ({c['to_core']} to core, {c['from_core']} from core)" for s, c in changes.items()) + "."]
    with open(folder / "report.md", "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    for mode, groups_ in report["modes"].items():
        g = (groups_.get("holdout") or {}).get("type_groups") or {}
        print(f"  {mode}: holdout agreement by scoring group {requirement_eval.fmt(g.get('share'))}", file=out)
    for s, c in changes.items():
        print(f"  {s}: {c['changed']} of {c['items']} items changed core ({c['to_core']} to core, {c['from_core']} from core)", file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'report.md'}", file=out)
    if stop:
        print(f"stopped: {stop}; the report covers what ran", file=out)
        return 1
    return 0


# ---------------------------------------------------------------- bench-answers (issue 715)
#
# §2.6, The form questions: round 2 of the blind test. The forms behind round 1's items, drafted again by the topics
# writer in a scratch database of their own, the whole new path run on each (the posting's sections, the company's
# research and notes, the classifier, the gate, the choices, the writer, its checks, the readers and the edit pass), and
# the items written to a file the page embeds. No live draft changes.

# Round 1's items (Nov 25) that round 2 draws again: (item, application, posting, the question's label). Left out, as
# Robin ruled: t02, t21, t25, t34 and t37, personal or optional, and t40, the same question at the same company as t32.
ROUND2 = (
    ("left out of the public code: the working candidate's own material", 175, 36756, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 55, 78, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 11, 31, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 68, 51, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 31, 28, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 24, 26, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 179, 36757, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 19, 29, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 79, 85, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 34, 7, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 46, 100, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 42, 96, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 19, 29, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 43, 53, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 150, 3741, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 73, 95, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 12, 16, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 36, 47, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 59, 45, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 78, 67, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 59, 45, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 36, 47, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 19, 29, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 50, 61, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 183, 36758, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 53, 58, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 25, 34, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 177, 36762, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 10, 18, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 4, 2, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 20, 24, "left out of the public code: the working candidate's own material"), ("left out of the public code: the working candidate's own material", 150, 3741, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 24, 26, "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", 5, 12, "left out of the public code: the working candidate's own material"),
)
# The items where the company matters (Fable, Nov 27, 8.2): the 11 letters and the 8 answers on why this company or role.
# A seeded draw writes about half of their companies from the job description alone.
ROUND2_COMPANY = ("t01", "t03", "t08", "t12", "t13", "t18", "t24", "t27", "t28", "t31", "t36",
                  "t04", "t11", "t15", "t16", "t20", "t22", "t35", "t39")
ROUND2_SEED = 20261129

# Round 3 (issue 746; Fable's design of Nov 29, section 6.2): 28 items. Round 2's 11 letters, the 5 why answers he did
# not send and t16 and t22, which he sent, drafted again under policy.letter_plan on; six letters for postings in the
# queue that no blind test showed, drawn by seed; and four of the answers he sent in round 2, shown as they were.
ROUND3_LETTERS = ("t01", "t03", "t08", "t12", "t13", "t18", "t24", "t27", "t28", "t31", "t36")
ROUND3_WHY = ("t04", "t11", "t15", "t35", "t39", "t16", "t22")
ROUND3 = tuple(i for i in ROUND2 if i[0] in ROUND3_LETTERS + ROUND3_WHY)
ROUND3_COMPANY = ROUND3_LETTERS + ROUND3_WHY        # every redrafted item is a letter or a why answer (6.2)
ROUND3_SEED = 20261130
# The answers he marked send in round 2 (keys/round2c-choices.json, Nov 29) less t16 and t22, which round 3 drafts
# again, and t20, which was left to him and has no text: the pool the four shown unchanged are drawn from (6.2, item 5).
ROUND2_SENT = ("t05", "t07", "t09", "t14", "t19", "t23", "t26", "t29", "t30", "t32", "t33", "t38")
SENT_SHOWN = 4                                       # round 2's sent answers shown again unchanged (6.2, item 5)
SENT_FROM = "round2c"                                # the round 2 run he marked: out/bench/round2c/answers.json
NEW_LETTERS = 6                                      # letters for postings no blind test showed (6.2, item 4)
NEW_BACKEND = 2                                      # of them, at least this many backend roles with no AI line
NEW_LETTER_LABEL = "left out of the public code: the working candidate's own material"                    # the question added, as his own, to a drawn form that asks none
ANSWER_SETS = {"round2": (ROUND2, ROUND2_COMPANY, ROUND2_SEED), "round3": (ROUND3, ROUND3_COMPANY, ROUND3_SEED)}
ANSWERS_CAP = 8.0                                    # dollars: the ceiling Fable set for round 2 (8.5)
SET_CAPS = {"round2": ANSWERS_CAP, "round3": 6.0}    # round 3's: Fable's 6.5, "A cap of $6 covers it"
SET_ROUNDS = {"round2": 2, "round3": 3}
# The policy each set's run drafts under, for the run only. Round 3 is the letter plan's round: the letter written by
# the topics writer (policy.letter_writer, issue 740) following its plan (policy.letter_plan on, 6.2).
SET_POLICY = {"round2": {"answer_writer": "topics"},
              "round3": {"answer_writer": "topics", "letter_writer": "topics", "letter_plan": "on"}}
# 6.5: what the plan adds to a form with a letter or a why answer. Jev's reads (one work read, up to eight evidence
# reads, a domain read, up to three interest and three closing reads, five more draft blocks), at their upper end; the
# writer's plan lines in and the longer letter out; more first drafts failing the new checks while the prompt settles.
PLAN_JEV_TOKENS = 40_000
PLAN_IN, PLAN_LETTER_OUT = 500, 150
PLAN_REWRITE_SHARE = 0.75
ARMS = ("site", "jd_only")                           # the key's names: the company's notes, or the job description alone
JD_ONLY = "Left out of this run: written from the job description alone."   # the scratch research of a jd_only company
COPIED = ("company", "posting", "application", "company_page")   # the rows a form's drafting reads, in this order
# The estimate's expectations, from Fable's (8.5): a letter's and an answer's reply, the writer's thinking, the share of
# forms that take the rewrite, the edit pass's sections and passes, a notes call, and Jev's input a drafted field.
LETTER_OUT, ANSWER_OUT, THINKING_OUT = 600, 250, 2000
REWRITE_SHARE = 0.5
EDIT_SHARE, EDIT_PASSES_EXPECTED, EDIT_IN, EDIT_OUT = 0.4, 1.3, 3000, 300
NOTES_IN, NOTES_OUT_TOKENS = 8000, 700
NAME_IN, NAME_OUT = 1500, 200
JEV_FIELD_TOKENS, JEV_WORST = 80_000, 3            # Jev's input tokens a drafted field, expected, and the worst's multiple
PAGE_MARKS = {"company_only": "About the company only", "part_yours": "Part of this is yours"}   # the app's words (§2.6)


def answer_items(set_name: str) -> tuple[tuple, tuple, int]:
    """(the items, the items where the company matters, the draw's seed) of a set `cli bench-answers --set` names."""
    if set_name not in ANSWER_SETS:
        raise KeyError(f"set {set_name!r}: bench-answers knows {', '.join(ANSWER_SETS)}")
    return ANSWER_SETS[set_name]


def draw_arms(company_ids: list[int], seed: int) -> dict[int, str]:
    """{company id: arm}: the companies of the items where the company matters, in id order, shuffled by `seed`, the
    first half (rounded down) written from the job description alone, the rest with the company's notes (8.2)."""
    ids = sorted(set(company_ids))
    random.Random(seed).shuffle(ids)
    half = len(ids) // 2
    return {cid: ("jd_only" if n < half else "site") for n, cid in enumerate(ids)}


def _field_for(form: dict | None, label: str) -> dict | None:
    """The drafted field of a stored form whose label is the item's, spaces aside; None when the form no longer asks it."""
    want = " ".join(label.split())
    for f in tailor.drafted_fields(form or {}):
        if " ".join((f.get("label") or "").split()) == want:
            return f
    return None


def _rows(src: sqlite3.Connection, table: str, column: str, ids: list[int]) -> list[dict]:
    if not ids or src.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is None:
        return []
    marks = ", ".join("?" * len(ids))
    return [dict(r) for r in src.execute(f"SELECT * FROM {table} WHERE {column} IN ({marks}) ORDER BY id", ids)]


def copy_rows(conn: sqlite3.Connection, rows: dict[str, list[dict]]) -> None:
    """The source's rows into the scratch database under their own ids, as stored (a JSON column's text as it is), only
    the columns both share; a reference to a row not copied is left empty, so no foreign key points nowhere."""
    with db.transaction(conn):
        for table in COPIED:
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            refs = {r["from"]: r["table"] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
            for row in rows.get(table) or []:
                kept = {k: v for k, v in row.items() if k in have}
                for col, parent in refs.items():
                    if kept.get(col) is not None and conn.execute(
                            f"SELECT 1 FROM {parent} WHERE id = ?", (kept[col],)).fetchone() is None:
                        kept[col] = None
                cols = list(kept)
                conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                             [kept[c] for c in cols])


def estimate_answers(forms: list[dict], pol: dict, notes_companies: int, *, plan: bool = False) -> dict:
    """What drafting `forms` again would cost (Fable, 8.5): per form the writer's call, at the prompt's wording t with
    his topics file as its fixed part, written to the cache once and read from it after, the posting and the questions, a letter's or an answer's reply and its thinking,
    the rewrite on REWRITE_SHARE of the forms; the edit pass and its judge on EDIT_SHARE of the drafted fields; the name
    reader once a form; a notes call for each company read from its site; and Jev's reads of each drafted field. The
    worst: both writer passes uncached, both edit passes on every field, every reply at max_tokens, Jev at JEV_WORST times.
    Each call at its model's price; Jev's input at its price, its output free. `plan`, under policy.letter_plan on
    (round 3, Fable 6.5): the writer at wording p, PLAN_IN more tokens in and PLAN_LETTER_OUT more out a letter, the
    rewrite on PLAN_REWRITE_SHARE of the forms, and PLAN_JEV_TOKENS of Jev's input a form, three times that at worst."""
    tally = {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}}

    def add(prompt: str, inp: float, calls: float, out: float, worst: bool, cached: float = 0) -> None:
        rates = llm.price(pol, llm.knob(pol, "models", prompt))
        out = llm.knob(pol, "max_tokens", prompt) if worst else out
        t = tally["worst" if worst else "expected"]
        t["calls"] += calls
        t["output"] += calls * out
        t["dollars"] += calls * (inp * rates["input"] + cached * rates["cache_read"] + out * rates["output"]) / 1_000_000

    body = llm.select_variant(llm.load(tailor.ANSWER_PROMPT)[1], tailor.PLAN_WORDING if plan else tailor.WORDINGS["topics"])
    topics_file = tailor.CONFIG / "topics.yaml"
    fixed = _tokens(body) + (_tokens(topics_file.read_text(encoding="utf-8")) if topics_file.is_file() else 0)
    jev = llm.price(pol, llm.JEV_MODEL)["input"]
    writer = llm.price(pol, llm.knob(pol, "models", tailor.ANSWER_PROMPT))
    if forms:                                        # the first call writes the cache the others read
        tally["expected"]["dollars"] += fixed * (writer["cache_write"] - writer["cache_read"]) / 1_000_000
    for form in forms:
        fields = form["fields"]
        letters = sum(1 for f in fields if f["group"] == tailor.COVER)
        inp = _tokens(form["jd"]) + sum(_tokens(f.get("label") or "") + 60 for f in fields) + plan * letters * PLAN_IN
        reply = letters * (LETTER_OUT + plan * PLAN_LETTER_OUT) + (len(fields) - letters) * ANSWER_OUT + THINKING_OUT
        rewrite = PLAN_REWRITE_SHARE if plan else REWRITE_SHARE
        add(tailor.ANSWER_PROMPT, inp, 1 + rewrite, reply, False, fixed)   # the fixed part read from the cache
        add(tailor.ANSWER_PROMPT, inp + fixed + reply, tailor.ANSWER_PASSES, 0, True)   # the worst: never cached
        for prompt in ("voice_edit", "rewrite_judge"):
            add(prompt, EDIT_IN, EDIT_SHARE * EDIT_PASSES_EXPECTED * len(fields), EDIT_OUT, False)
            add(prompt, EDIT_IN, tailor.EDIT_PASSES * len(fields), 0, True)
        add(tailor.NAME_PROMPT, NAME_IN, 1, NAME_OUT, False)
        add(tailor.NAME_PROMPT, NAME_IN, tailor.ANSWER_PASSES + tailor.EDIT_PASSES, 0, True)
        sections = 2 * _tokens(form["jd"])
        tally["expected"]["dollars"] += (JEV_FIELD_TOKENS * len(fields) + sections) * jev / 1_000_000
        tally["worst"]["dollars"] += JEV_WORST * (JEV_FIELD_TOKENS * len(fields) + sections) * jev / 1_000_000
        if plan:                                     # the plan's reads, once a form: round 3's each have a letter or why answer
            tally["expected"]["dollars"] += PLAN_JEV_TOKENS * jev / 1_000_000
            tally["worst"]["dollars"] += JEV_WORST * PLAN_JEV_TOKENS * jev / 1_000_000
    from jobagent import research
    for _ in range(notes_companies):
        add(research.NOTES_PROMPT, NOTES_IN, 1, NOTES_OUT_TOKENS, False)
        add(research.NOTES_PROMPT, NOTES_IN, 1, 0, True)
    return tally


def answer_refusal(pol: dict) -> str | None:
    """Why the topics writer can't run on this policy, before anything is read: its lines, the readers' and the edit
    pass's, the research notes', and a price for each model it calls."""
    from jobagent import research
    missing = llm.answer_entry_errors(pol) + llm.voice_entry_errors(pol) + research.entry_errors(pol)
    if missing:
        return f"policy lacks {', '.join(dict.fromkeys(missing))}"
    try:
        for prompt in (tailor.ANSWER_PROMPT, "voice_edit", "rewrite_judge", tailor.NAME_PROMPT, research.NOTES_PROMPT):
            llm.price(pol, llm.knob(pol, "models", prompt))
        llm.price(pol, llm.JEV_MODEL)
    except KeyError as e:
        return e.args[0]
    if llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            return str(e)
    return None


@contextlib.contextmanager
def stored_forms():
    """The form job's read, for this run only: each application's stored questions as they are, never fetched again and
    never closed, so a posting that has closed since is drafted all the same (no site, no browser)."""
    from jobagent.agents import apply
    previous = apply.read_form
    apply.read_form = lambda posting, stored=None: {"source": (stored or {}).get("source") or "not_read",
                                                    "fields": list((stored or {}).get("fields") or [])}
    try:
        yield
    finally:
        apply.read_form = previous


def run_job_once(conn: sqlite3.Connection, kind: str, payload: dict) -> dict:
    """One job through its real handler in the scratch database, one attempt: (the job row, its cost by prompt, seconds)."""
    job_id = jobs.enqueue(conn, kind, payload, priority=jobs.CONSOLE_PRIORITY)
    db.update(conn, "job", job_id, {"max_attempts": 1})
    started = time.monotonic()
    jobs.run_job(conn, jobs.claim_job(conn, job_id))
    return {"job": db.get(conn, "job", job_id), "spent": _spent(conn, job_id), "seconds": round(time.monotonic() - started, 1)}


def _outcome(job: dict, conn: sqlite3.Connection | None = None) -> tuple[str, str | None]:
    result = job["result"] or {}
    if job["state"] == "done":
        return "done", result.get("not_drafted") or result.get("skipped")
    if job["state"] == "needs_input":             # a max_tokens park with what its call used, given `conn` (issue 896)
        return "parked", stop_said(conn, result.get("reason"), result.get("detail")) if conn else result.get("reason")
    if job["state"] == "queued" and result.get("reason"):
        return "deferred", result["reason"]
    return "error", (job["error"] or "").strip().splitlines()[-1] if job["error"] else None


def page_item(item: str, form: dict, draft: dict | None) -> dict:
    """One item as the page shows it (8.3): the company, the role, the question and what the app would show, a draft
    or the question left to him with its sentence, and the marks in the app's words. No writer, score, arm or kind, and
    no research mark, which would name the arm."""
    out = {"id": item, "company": form["company"], "title": form["title"], "question": form["label"]}
    if draft is None:
        return {**out, "state": "missing", "text": None}
    if draft.get("state") == "manual":
        withdrawn = (draft.get("withdrawn") or {}).get("text")
        return {**out, "state": "yours", "text": None, "sentence": draft.get("sentence"),
                **({"withdrawn": withdrawn} if withdrawn else {})}
    marks = [PAGE_MARKS[draft["mark"]]] if draft.get("mark") in PAGE_MARKS else []
    if draft.get("voice_rule"):
        marks.append(tailor.VOICE_RULE)
    if not draft.get("passed"):
        marks.append("Didn't pass its checks")
    return {**out, "state": "draft", "text": draft.get("text"), "marks": marks,
            **({"lacks": draft["lacks"]} if draft.get("lacks") else {})}


def with_letter(form: dict, mine: list[dict]) -> dict:
    """A drawn form with the letter question added as his, after the questions he had already added, which
    apply.with_added would drop (issue 1135): the scratch copy's form is the one he sees, and the estimate covers it."""
    from jobagent.agents import apply
    his = [f for f in (form or {}).get("fields") or [] if apply.is_added(f)]
    return apply.with_added(form or {"source": "not_read", "fields": []}, [*his, *mine])


def queue_letters(src: sqlite3.Connection, seen: set[int], asks: list) -> list[dict]:
    """Round 3's pool of new letters (Fable 6.2, item 4): each unsent application with a page whose posting is in the
    queue (db.QUEUE_STATES, not archived) and was in no blind test (`seen`, round 2's postings, round 1's items), one
    {application_id, posting_id, backend} each in application id order. `backend`: a backend role by its kind
    (roles.kind_of, §2.4) with no AI line, its requirement list asking for no LLM, agent or AI tooling work (rule R2's
    ledger.entry_asked over resume-checks.yaml's `jobagent_asks`)."""
    from jobagent import roles
    apps = [dict(r) for r in src.execute(
        "SELECT id, posting_id FROM application WHERE submitted_at IS NULL AND resume_path IS NOT NULL "
        "AND posting_id IS NOT NULL ORDER BY id")]
    postings = {r["id"]: r for r in _rows(src, "posting", "id", sorted({a["posting_id"] for a in apps}))}
    out, taken = [], set()
    for a in apps:
        p = postings.get(a["posting_id"])
        if (p is None or p["id"] in seen or p["id"] in taken or p["state"] not in db.QUEUE_STATES
                or p.get("archived_at") is not None):
            continue
        taken.add(p["id"])                           # a posting once, at its first application
        items = p.get("requirement_list")
        items = json.loads(items) if isinstance(items, str) and items else items or []
        kind = p.get("role_kind") or roles.kind_of(p["title"])
        out.append({"application_id": a["id"], "posting_id": p["id"],
                    "backend": kind == "backend" and ledger.entry_asked(items, asks) is None})
    return out


def draw_letters(pool: list[dict], seed: int, n: int = NEW_LETTERS, backend: int = NEW_BACKEND) -> list[int]:
    """The application ids of round 3's new letters (6.2, item 4), by seed: `backend` of the pool's backend roles with
    no AI line first, as many as it holds up to that, then the rest of the pool, shuffled, to `n` in all."""
    rng = random.Random(seed)
    ends = sorted(p["application_id"] for p in pool if p["backend"])
    rng.shuffle(ends)
    first = ends[:backend]
    rest = sorted(p["application_id"] for p in pool if p["application_id"] not in first)
    rng.shuffle(rest)
    return first + rest[:max(0, n - len(first))]


def sent_shown(path: Path, seed: int) -> list[dict]:
    """Round 3's four unchanged answers (6.2, item 5): SENT_SHOWN of ROUND2_SENT drawn by seed, each as round 2's
    answers.json at `path` holds it, in item order. Raises ValueError, in words, when the file or an item is missing."""
    if not path.is_file():
        raise ValueError(f"no round 2 answers at {path}: --sent-from names the answers.json of the run he marked")
    held = {i["id"]: i for i in json.loads(path.read_text(encoding="utf-8")).get("items") or []}
    picked = sorted(random.Random(seed).sample(sorted(ROUND2_SENT), SENT_SHOWN))
    if missing := [i for i in picked if not (held.get(i) or {}).get("text")]:
        raise ValueError(f"{path} holds no text for {', '.join(missing)}: it isn't round 2's answers.json")
    return [held[i] for i in picked]


def letter_ticks(draft: dict) -> dict:
    """What the page needs to ask 6.3's two ticks of a drafted letter: its first sentence ("Is the first sentence about
    the work of this role?") and the sentences that say its closing ("Is the closing about this job?"), None with
    none; each from the final text, split as the writer's sentences are, or from the sentence as written where an edit
    changed the count."""
    from jobagent import stories
    said = [x for para in tailor.paragraphs(draft.get("body") or "") for x in stories.split(para)]
    sources = draft.get("sources") or []
    shut = [said[n] if len(said) == len(sources) else s.get("text") for n, s in enumerate(sources) if s.get("closing")]
    return {"first_sentence": said[0] if said else None, "closing": " ".join(x for x in shut if x) or None}


def blind_order(entries: list[dict], seed: int) -> list[tuple[str, dict]]:
    """Round 3's page order (6.2, "in shuffled order"): every entry shuffled by seed and named r01, r02, ... so neither
    its place nor its name says whether it was drafted again, drawn new or shown as he sent it."""
    order = list(entries)
    random.Random(seed).shuffle(order)
    return [(f"r{n:02d}", e) for n, e in enumerate(order, 1)]


@keeps_replies
def bench_answers(set_name: str, *, label: str, path: str | Path, yes: bool = False, cap: float | None = None,
                  items: tuple | None = None, company_items: tuple | None = None, seed: int | None = None,
                  sent_from: str | Path | None = None, root: str | Path = BENCH_DIR, out: TextIO, first_run_all: bool = False) -> int:
    """cli bench-answers (issue 715; §2.6, The form questions: round 2 of the blind test; issue 746, round 3). The set's
    forms, read from a copy of the database, drafted again whole by the topics writer in out/bench/<label>/scratch.db,
    their rows copied under their own ids; each company's research run first (a fresh one reused), except the companies
    the seeded draw writes from the job description alone, whose research and YC description the scratch copy leaves
    out. Round 3 drafts under SET_POLICY's letter plan, adds the letters drawn from the queue (queue_letters,
    draw_letters) and shows four of round 2's sent answers unchanged (sent_shown, from `sent_from`, absent
    out/bench/round2c/answers.json). The estimate prints first; nothing is sent without `yes` or when the expected cost
    is above `cap` (absent, the set's SET_CAPS), and no call starts past the run's at-most. answers.json holds the items
    as the page shows them, key.json the draw and what each item came from, run.json each form's job. `items`,
    `company_items` and `seed` stand in for the set's in a test."""
    from jobagent.agents import apply
    from jobagent.verify import pdf
    root, pol = Path(root), llm.policy()
    try:
        listed, company_listed, drawn = answer_items(set_name)
    except KeyError as e:
        print(e.args[0], file=out)
        return 1
    round3 = set_name == "round3"
    items = listed if items is None else items
    company_items = company_listed if company_items is None else company_items
    seed = drawn if seed is None else seed
    cap = SET_CAPS[set_name] if cap is None else cap
    with llm.overlaid(SET_POLICY[set_name]):
        topics_pol = llm.policy()
    if refused := (("--cap must be above 0" if cap <= 0 else None) or _refusal(pol, label, root, [], path)
                   or answer_refusal(topics_pol)):
        print(refused, file=out)
        return 1
    sent = []
    if round3:
        try:
            sent = sent_shown(Path(sent_from) if sent_from else root / SENT_FROM / "answers.json", seed)
        except ValueError as e:
            print(e, file=out)
            return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        new_ids, added = [], {}
        if round3:
            asks = pdf.load_checks(tailor.CONFIG / "resume-checks.yaml").get("jobagent_asks")
            pool = queue_letters(src, {i[2] for i in ROUND2} | {i[2] for i in items}, asks)
            new_ids = draw_letters(pool, seed)
            backend = {p["application_id"] for p in pool if p["backend"]}
            print(f"  the queue: {len(pool)} postings no blind test showed, {len(backend)} of them backend roles with "
                  f"no AI line; {len(new_ids)} drawn, {len(backend & set(new_ids))} of those backend", file=out)
        apps = {r["id"]: r for r in _rows(src, "application", "id", sorted({i[1] for i in items} | set(new_ids)))}
        postings = {r["id"]: r for r in _rows(src, "posting", "id", sorted({r["posting_id"] for r in apps.values()}))}
        companies = {r["id"]: r for r in _rows(src, "company", "id",
                                               sorted({p["company_id"] for p in postings.values() if p["company_id"]}))}
        pages = _rows(src, "company_page", "company_id", sorted(companies))
    finally:
        src.close()
    new_items = []
    for n, application_id in enumerate(new_ids, 1):  # a drawn form's letter, the one it asks or one added as his
        app = apps[application_id]
        form = json.loads(app["form"]) if app["form"] else {}
        have = next((f for f in tailor.drafted_fields(form) if f["group"] == tailor.COVER), None)
        if have is None:
            mine, _ = apply.added_fields([NEW_LETTER_LABEL], form.get("fields") or [])
            added[application_id] = with_letter(form, mine)
            have = mine[0]
        new_items.append((f"n{n}", application_id, app["posting_id"], have["label"]))
    for application_id, form in added.items():       # the scratch copy's form carries it, as if he had added it
        apps[application_id] = {**apps[application_id], "form": json.dumps(form, ensure_ascii=False)}
    new_names = {i[0] for i in new_items}
    company_items = (*company_items, *new_names)
    forms, found, left = {}, [], []
    for item, application_id, _, question in (*items, *new_items):
        app = apps.get(application_id)
        posting = postings.get(app["posting_id"]) if app else None
        form = json.loads(app["form"]) if app and app["form"] else None
        field = _field_for(form, question)
        if field is None:
            left.append(item)
            why = "not in the database" if app is None else "its form no longer asks it"
            print(f"  {item}: application {application_id}, {question!r}: {why}, left out", file=out)
            continue
        company = companies.get(posting["company_id"]) or {}
        forms.setdefault(application_id, {"application_id": application_id, "posting_id": posting["id"],
                                          "company_id": posting["company_id"], "company": company.get("name") or "",
                                          "title": posting["title"] or "", "jd": posting["jd_text"] or "",
                                          "fields": tailor.drafted_fields(form)})
        found.append({"item": item, "application_id": application_id, "key": field["name"], "label": field["label"],
                      "from": "new" if item in new_names else "redraft"})
    if not found:
        print("no item to draft: nothing sent", file=out)
        return 1
    kept, first = first_run(list(forms.values()), [tailor.ANSWER_PROMPT], path=path, root=root, everything=first_run_all,
                            out=out, name=lambda f: f"posting {f['posting_id']} (form {f['application_id']}, {f['company']})")
    forms = {f["application_id"]: f for f in kept}
    found = [i for i in found if i["application_id"] in forms]
    matters = {f["company_id"] for f in forms.values() for i in found
               if i["item"] in company_items and i["application_id"] == f["application_id"] and f["company_id"]}
    arms = draw_arms(sorted(matters), seed)
    read_site = {f["company_id"] for f in forms.values() if f["company_id"] and arms.get(f["company_id"]) != "jd_only"}
    guess = estimate_answers(list(forms.values()), topics_pol, len(read_site), plan=round3)
    n_fields = sum(len(f["fields"]) for f in forms.values())
    print(f"bench-answers {label}: set {set_name}, {len(found)} items from {len(forms)} forms ({n_fields} drafted fields), "
          f"the topics writer{' following the letter plan' if round3 else ''}"
          f"{f', and {len(sent)} of round 2 shown as he sent them' if round3 else ''}; "
          f"{sum(a == 'jd_only' for a in arms.values())} of {len(arms)} companies where the company "
          "matters written from the job description alone, by a seeded draw", file=out)
    e, w = guess["expected"], guess["worst"]
    stop_at = min(cap, at_most(guess))
    print(f"  about {e['calls']:,.0f} calls, about {e['output']:,.0f} output tokens; at most {w['calls']:,.0f} calls, "
          f"{w['output']:,.0f} output", file=out)
    print(f"  about ${e['dollars']:.2f}, at most ${at_most(guess):.2f}; no call starts once the run has spent "
          f"${stop_at:.2f}{' (--cap)' if stop_at < at_most(guess) else ''}", file=out)
    print_first(first, out)
    expected = e["dollars"]
    if expected > cap:
        print(f"refused: about ${expected:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        return 0
    if llm.REPLAY_DIR is None:
        try:
            llm.check_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "answers", "set": set_name, "label": label, "source": str(path), "source_user_version": version,
           "at_most": at_most(guess), "expected": round(expected, 4), "spend_cap": stop_at, "cap": cap, "seed": seed,
           "policy": SET_POLICY[set_name], "items": [i["item"] for i in found], "left_out": left,
           "prompt_hashes": {tailor.ANSWER_PROMPT: llm.variant_hash(
               llm.load(tailor.ANSWER_PROMPT)[0], tailor.PLAN_WORDING if round3 else tailor.WORDINGS["topics"])},
           "research": [], "results": [], "first_run": first}
    if round3:
        run["new_letters"] = {i[0]: i[1] for i in new_items}
        run["added_letter"] = sorted(added)
        run["sent"] = [x["id"] for x in sent]
    scratch = scratch_db(folder)
    llm.connection_failures, llm.rate_limited = 0, False
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        copy_rows(scratch, {"company": list(companies.values()), "posting": list(postings.values()),
                            "application": [apps[a] for a in forms], "company_page": pages})
        with db.transaction(scratch):
            for application_id in forms:                 # a fresh draft of an unsent form, whatever it is in live
                scratch.execute("UPDATE application SET form_drafts = '{}', submitted_at = NULL WHERE id = ?", (application_id,))
            scratch.execute(f"UPDATE posting SET archived_at = NULL WHERE id IN ({', '.join('?' * len(postings))})", list(postings))
            for cid, arm in arms.items():
                if arm == "jd_only":
                    db.update(scratch, "company", cid, {"research": {"state": "none", "reason": JD_ONLY, "pages": [],
                                                                     "at": None, "notes": None}, "about": {}})
        with stored_forms(), llm.overlaid({**SET_POLICY[set_name], "spend_cap": stop_at}):
            for cid in sorted(read_site):
                posting_id = next(f["posting_id"] for f in forms.values() if f["company_id"] == cid)
                done = run_job_once(scratch, "research_company", {"company_id": cid, "posting_id": posting_id})
                outcome, reason = _outcome(done["job"], scratch)
                state = (db.get(scratch, "company", cid)["research"] or {}).get("state")
                run["research"].append({"company_id": cid, "outcome": outcome, "reason": reason, "state": state,
                                        "seconds": done["seconds"]})
                print(f"  research {cid}: {state or outcome}", file=out)
                if stop := _job_stop(reason):         # its cap, a 429 or five connection errors: no form starts (issue 1135)
                    run["stopped"] = stop
                    researched = {r["company_id"] for r in run["research"]}
                    run["not_sent"] = unsent = ([f"research {c}" for c in sorted(read_site) if c not in researched]
                                                + [f"form {f['application_id']} ({f['company']})" for f in forms.values()])
                    _write_run(folder, run)
                    print(f"stopped: {stop}; spent ${_run_spent(scratch):.2f}; not sent: {'; '.join(unsent) or 'nothing'}; "
                          f"what ran is in {folder}", file=out)
                    break
            for form in (() if stop else forms.values()):
                done = run_job_once(scratch, "tailor_answer", {"posting_id": form["posting_id"],
                                                               "application_id": form["application_id"], "draft": "again"})
                outcome, reason = _outcome(done["job"], scratch)
                cost = sum(s["cost"] for s in done["spent"].values())
                run["results"].append({"application_id": form["application_id"], "posting_id": form["posting_id"],
                                       "outcome": outcome, "reason": reason, "cost": cost, "by_prompt": done["spent"],
                                       "seconds": done["seconds"], "job_id": done["job"]["id"]})
                _write_run(folder, run)
                print(f"  form {form['application_id']} ({form['company']}): {outcome}"
                      f"{f' ({reason})' if reason else ''}, ${cost:.3f}, {done['seconds']:.0f}s", file=out)
                if stop := _job_stop(reason):         # a 429 a Jev read absorbed too (issue 936)
                    run["stopped"] = stop
                    drafted = {r["application_id"] for r in run["results"]}
                    unsent = [f"form {f['application_id']} ({f['company']})" for f in forms.values()
                              if f["application_id"] not in drafted]
                    run["not_sent"] = unsent
                    print(f"stopped: {stop}; spent ${_run_spent(scratch):.2f}; not sent: {'; '.join(unsent) or 'nothing'}; "
                          f"what ran is in {folder}", file=out)
                    break
        drafts = {a: (db.get(scratch, "application", a)["form_drafts"] or {}).get("fields") or {} for a in forms}
        companies_after = {cid: db.get(scratch, "company", cid) for cid in {f["company_id"] for f in forms.values()} if cid}
        run["spent"] = scratch.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    finally:
        scratch.close()
    entries, key = [], {"set": set_name, "seed": seed, "made": run["created_at"], "items": {}}
    for i in found:
        form = forms[i["application_id"]]
        draft = drafts[i["application_id"]].get(i["key"])
        shown = page_item(i["item"], {**form, "label": i["label"]}, draft)
        research_state = ((companies_after.get(form["company_id"]) or {}).get("research") or {}).get("state")
        told = {"application_id": i["application_id"], "posting_id": form["posting_id"], "key": i["key"],
                "arm": arms.get(form["company_id"]) if i["item"] in company_items else None, "research": research_state,
                "state": (draft or {}).get("state"), "reason": (draft or {}).get("reason"),
                "passed": (draft or {}).get("passed"), "failures": (draft or {}).get("failures") or [],
                "notes": [n["id"] for n in (draft or {}).get("notes") or []]}
        if round3:
            told = {"item": i["item"], "from": i["from"], **told}
            if (draft or {}).get("group") == tailor.COVER:
                told["plan"], told["closing_read"] = draft.get("plan"), draft.get("closing_read")
                if shown["state"] == "draft":
                    shown["ticks"] = letter_ticks(draft)
        entries.append((shown, told))
    if round3:                                       # his sent answers as they were, then every item shuffled and renamed
        entries += [(dict(x), {"item": x["id"], "from": "sent", "state": "as_sent"}) for x in sent]
        page = []
        for rid, (shown, told) in blind_order(entries, seed):
            page.append({**shown, "id": rid})
            key["items"][rid] = told
    else:
        page = [shown for shown, _ in entries]
        key["items"] = {i["item"]: told for i, (_, told) in zip(found, entries)}
    (folder / "answers.json").write_text(json.dumps({"round": SET_ROUNDS[set_name], "items": page}, ensure_ascii=False,
                                                    indent=1) + "\n", encoding="utf-8")
    (folder / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    _write_run(folder, run, final=True)
    drafted = sum(1 for p in page if p["state"] == "draft")
    print(f"{len(page)} items: {drafted} drafted, {sum(p['state'] == 'yours' for p in page)} left to him; "
          f"spent ${run['spent']:.2f}. The page's data: {folder / 'answers.json'}; the key apart: {folder / 'key.json'}", file=out)
    if round3:
        failed = sorted(t["item"] for t in key["items"].values() if t["from"] != "sent" and t.get("passed") is False)
        print(f"  Python's checks: {'every draft passed' if not failed else 'failed on ' + ', '.join(failed)}", file=out)
    return 1 if stop else 0


# ---------------------------------------------------------------- bench-mindset: test 1 of the mindset writer (issue 846)

OPUS, SONNET = "claude-opus-5-5", "claude-sonnet-5-5"
# The five columns of test 1 (Fable's design of Dec 2, 5.1), each a mindset and a judgment for every posting, in two
# calls or one: the model and effort of each read. sonnet-then-opus reuses the sonnet column's mindset.
MINDSET_COLUMNS = {
    "opus-medium": {"reads": "two", "letter_mindset": (OPUS, "medium"), "letter_judgment": (OPUS, "medium")},
    "opus-one-call": {"reads": "one", "letter_mindset_judgment": (OPUS, "medium")},
    "opus-low": {"reads": "two", "letter_mindset": (OPUS, "low"), "letter_judgment": (OPUS, "low")},
    "sonnet": {"reads": "two", "letter_mindset": (SONNET, "medium"), "letter_judgment": (SONNET, "medium")},
    "sonnet-then-opus": {"reads": "two", "mindset_from": "sonnet", "letter_judgment": (OPUS, "medium")},
}
# bench.MINDSET1, the set (design 5.2): each posting as the design names it, then its company and title as the
# database stores them, which find it in the copy. The name the design gives is the {company} sent.
MINDSET1 = (
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
)
MINDSET_SEED = 20261202                              # the seeded draw of the Model numbers and of the idea shown left
MINDSET_CAP = 16.0                                   # dollars: --cap absent (design 5.1)
# Each read's output tokens at medium, thinking included, and the thinking among them, from the real calls of
# mindset-check2 (issue 897; tests/fixtures/mindset/real/): the mindset 11,939 (3,951 thinking), the judgment's two
# calls 6,667 and 5,539 (2,209 and 1,398), the one call's two 14,782 and 15,259 (4,570 and 4,564), each the calls' mean.
# mindset-check1's mindset, cut at 8,000, is no length. Low has no real call yet: medium scaled by the design's ratio of
# low to medium for that read (section 6: 2,300 to 3,500, 2,400 to 3,800, 4,700 to 6,300).
MINDSET_REAL = {"letter_mindset": (11939, 3951), "letter_judgment": (6103, 1804), "letter_mindset_judgment": (15020, 4567)}
LOW_SHARE = {"letter_mindset": 2300 / 3500, "letter_judgment": 2400 / 3800, "letter_mindset_judgment": 4700 / 6300}
MINDSET_OUT = {(prompt, effort): round(out * (LOW_SHARE[prompt] if effort == "low" else 1))
               for prompt, (out, _) in MINDSET_REAL.items() for effort in ("low", "medium")}
MINDSET_THINKING = {(prompt, effort): round(thinking * (LOW_SHARE[prompt] if effort == "low" else 1))
                    for prompt, (_, thinking) in MINDSET_REAL.items() for effort in ("low", "medium")}
# Jev's input for one column's check (issue 1135): estimate_check's sizing of the plan units alone, a quote making no call
# since issue 957, on mindset-check2's two columns (tests/fixtures/mindset/real/), 96,465 and 107,099 tokens, their mean,
# since the ledger view leaves out what his review of Dec 14 withdrew (issue 1271).
PLAN_CHECK_TOKENS = 102_000
PLAN_CHECK_WORST = CHARS_PER_TOKEN                   # at most a token per byte, as estimate_check and llm.decide count it
RENDERED_MINDSET = 7093                              # tokens of the real mindset as the judgment read it (mindset-check2)
MINDSET_RETRY_SHARE = 0.1                            # "plus a tenth for retries" (section 6)
CALL_COLUMNS = ("id", "prompt", "model", "effort", "tokens_in", "tokens_out", "thinking_tokens", "cache_read_tokens",
                "cache_write_tokens", "cache_write_1h_tokens", "cost")


def _key(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def mindset_postings(src: sqlite3.Connection, ids: list[int] | None) -> tuple[list[dict], list[str]]:
    """The postings test 1 reads from the copy, [{posting_id, name, company, title, url, jd}], and what refuses the run:
    with `ids`, each id's posting; else each MINDSET1 row found by its company and title, case and spacing aside, among
    the postings that are no copy and that triage did not skip or block; a row that finds none, or two, refuses."""
    found, refused = [], []
    if ids:
        for pid in ids:
            row = src.execute("""SELECT p.id, p.title, p.url, p.jd_text, c.name AS company FROM posting p
                                 LEFT JOIN company c ON c.id = p.company_id WHERE p.id = ?""", (pid,)).fetchone()
            if row is None:
                refused.append(f"posting {pid} is not in the copy")
            else:
                found.append({"posting_id": row["id"], "name": row["company"] or "", "company": row["company"] or "",
                              "title": row["title"] or "", "url": row["url"], "jd": row["jd_text"] or ""})
        return found, refused
    for name, company, title in MINDSET1:
        rows = src.execute("""SELECT p.id, p.title, p.url, p.jd_text, c.name AS company FROM posting p
                              JOIN company c ON c.id = p.company_id
                              WHERE lower(trim(c.name)) = ? AND p.copy_of IS NULL
                              AND COALESCE(p.triage_verdict, '') NOT IN ('skip', 'blocked')""",
                           (company.strip().lower(),)).fetchall()
        rows = [r for r in rows if _key(r["title"]) == _key(title)]
        if len(rows) != 1:
            refused.append(f"{name}, {title}: {'no posting' if not rows else f'{len(rows)} postings'} in the copy "
                           f"({', '.join(str(r['id']) for r in rows) or 'none'}); name the set with --postings")
            continue
        r = rows[0]
        found.append({"posting_id": r["id"], "name": name, "company": r["company"], "title": r["title"] or "",
                      "url": r["url"], "jd": r["jd_text"] or ""})
    return found, refused


def _column_calls(column: str) -> list[tuple[str, str, str]]:
    """(prompt, model, effort) of each read a column makes for one posting, a reused mindset left out."""
    spec = MINDSET_COLUMNS[column]
    return [(prompt, *spec[prompt]) for prompt in mindset.PROMPTS if prompt in spec]


def estimate_mindset(found: list[dict], columns: list[str], pol: dict, view: str, material: dict) -> dict:
    """What test 1 costs, per column and in all (design 5.1, 6). Expected: each read's input from its filled prompt, the
    ledger head read from the cache but for one write per model and effort, the judgment's rendered mindset at
    RENDERED_MINDSET, the read's output at its effort from the real calls (MINDSET_OUT, its thinking MINDSET_THINKING;
    issue 897), and a tenth more for retries. At most: every read asked
    twice (rule 8), every reply at its max_tokens, nothing cached, the rendered mindset as long as the mindset's
    max_tokens."""
    tally = {"expected": {"calls": 0.0, "output": 0.0, "thinking": 0.0, "dollars": 0.0},
             "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "columns": {}}
    head = _tokens(llm.MARK_LINE.split(llm.load(mindset.MINDSET_PROMPT)[1])[0].format(ledger=view))
    written = set()
    for column in columns:
        mine = {"expected": 0.0, "worst": 0.0}
        for prompt, model, effort in _column_calls(column):
            rates, most = llm.price(pol, model), llm.knob(pol, "max_tokens", prompt)
            ttl = (pol.get("cache_ttl") or {}).get(prompt)
            write = llm.CACHE_1H_FACTOR * rates["input"] if ttl == "1h" else rates["cache_write"]
            out = MINDSET_OUT.get((prompt, effort), MINDSET_OUT[(prompt, "medium")])
            thinking = MINDSET_THINKING.get((prompt, effort), MINDSET_THINKING[(prompt, "medium")])
            if found and (model, effort) not in written:
                written.add((model, effort))
                mine["expected"] += head * (write - rates["cache_read"]) / 1_000_000
            for p in found:
                text = mindset.posting_text(p["jd"])["text"]
                if prompt == mindset.MINDSET_PROMPT:
                    fields, extra, worst_extra = mindset.mindset_fields(view, p["name"], p["title"], text), 0, 0
                elif prompt == mindset.JUDGMENT_PROMPT:
                    fields = {**mindset.judgment_fields(view, material, p["name"], p["title"], text,
                                                        {"read": [], "not_read": [], "notes": []}), "read": "", "mindset": ""}
                    extra, worst_extra = RENDERED_MINDSET, llm.knob(pol, "max_tokens", mindset.MINDSET_PROMPT)
                else:
                    fields, extra, worst_extra = mindset.one_call_fields(view, material, p["name"], p["title"], text), 0, 0
                below = _tokens(llm.fill(llm.load(prompt)[1], fields)[-1])
                calls = 1 + MINDSET_RETRY_SHARE
                expected = calls * ((below + extra) * rates["input"] + head * rates["cache_read"] + out * rates["output"]) / 1_000_000
                worst = mindset.CALLS * ((head + below + worst_extra) * rates["input"] + most * rates["output"]) / 1_000_000
                mine["expected"] += expected
                mine["worst"] += worst
                tally["expected"]["calls"] += calls
                tally["expected"]["output"] += calls * out
                tally["expected"]["thinking"] += calls * thinking
                tally["worst"]["calls"] += mindset.CALLS
                tally["worst"]["output"] += mindset.CALLS * most
        jev = len(found) * PLAN_CHECK_TOKENS * llm.price(pol, llm.JEV_MODEL)["input"] / 1_000_000
        mine["expected"] += jev                      # Jev's check of the column's plans (issue 897)
        mine["worst"] += jev * PLAN_CHECK_WORST
        tally["jev"] = tally.get("jev", 0.0) + jev
        tally["columns"][column] = mine
        tally["expected"]["dollars"] += mine["expected"]
        tally["worst"]["dollars"] += mine["worst"]
    return tally


def _calls_of(scratch: sqlite3.Connection, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    rows = scratch.execute(f"SELECT {', '.join(CALL_COLUMNS)} FROM llm_call WHERE id IN ({', '.join('?' * len(ids))}) "
                           "ORDER BY id", ids).fetchall()
    return [dict(r) for r in rows]


SAID_CHARS = 300                                     # the characters of a stopped reply's text the line shows (issue 872)


def _picked(record: dict) -> str:
    """A column's result in a few words for the terminal: its pick's name, or why it failed."""
    if failure := record.get("failure"):
        said = ""
        if "text" in failure:                        # a stopped reply: what it said and why, to be read (issue 872)
            why = failure.get("stop_details") if isinstance(failure.get("stop_details"), dict) else {}
            category = f" ({why['category']})" if why.get("category") else ""
            text = " ".join(str(failure["text"]).split())[:SAID_CHARS]
            said = f"{category}; it said: {json.dumps(text, ensure_ascii=False)}" if text else f"{category}; it said nothing"
        reason = failure["reason"]
        if reason == "max_tokens":                   # what the stopped call used against the limit (issue 896)
            row = next((c for c in record.get("calls") or [] if c["id"] == failure.get("llm_call_id")), None)
            reason = max_tokens_said(row, failure.get("max_tokens"))
        return f"failed at {failure['stage']}: {reason}{said}"
    reply = (record.get("judgment") or {}).get("reply") or {}
    pick = (reply.get("pick") or {}).get("idea")
    ideas = reply.get("ideas") or []
    return ideas[mindset.PICKS.index(pick)]["name"] if pick in mindset.PICKS and len(ideas) == 2 else "no pick"


def _mindset_finished(entries: list[dict], columns: list[str], total: int) -> dict:
    """What a stopped run finished (issue 855): the postings read in every column, and each column's postings, a read
    the stop cut short not counted."""
    def done(record):
        return (record.get("failure") or {}).get("reason") not in (llm.SPEND_CAP, "rate_limited", "connection_errors",
                                                                   "refusal")
    per = {c: sum(1 for x in entries if c in x["columns"] and done(x["columns"][c])) for c in columns}
    whole = sum(1 for x in entries if all(c in x["columns"] and done(x["columns"][c]) for c in columns))
    return {"postings": whole, "of": total, "columns": per}


def _refused(record: dict, spent: float, unsent: list[str]) -> tuple[dict, str]:
    """A refusal's stop (issue 881): the category from its stop_details, the spend so far and what was not sent, for
    run.json and in words."""
    why = (record.get("failure") or {}).get("stop_details")
    category = why.get("category") if isinstance(why, dict) else None
    said = (f"the model refused ({category or 'no category given'}); spent ${spent:.2f} so far; not sent: "
            f"{'; '.join(unsent) if unsent else 'nothing'}")
    return {"category": category, "spent": round(spent, 6), "not_sent": unsent}, said


def _mindset_unsent(p: dict, entry: dict, columns: list[str], found: list[dict], done: int) -> list[str]:
    """What a stopped bench-mindset run never sent: the stopped posting's columns not read, then every later posting."""
    left = [c for c in columns if c not in entry["columns"]]
    return ([f"{p['name']} ({p['posting_id']}): {', '.join(left)}"] if left else []) + [
        f"{q['name']} ({q['posting_id']})" for q in found[done:]]


def _finished_said(finished: dict, stop: str, scratch: sqlite3.Connection, stop_at: float) -> str:
    spent = scratch.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    said = (f"spent ${spent:.2f}, the stop at ${stop_at:.2f} reached; " if stop == llm.SPEND_CAP else "")
    cols = ", ".join(f"{c} {n}" for c, n in finished["columns"].items())
    return f"{said}{finished['postings']} of {finished['of']} postings finished in every column ({cols})"


@keeps_replies
def bench_mindset(*, label: str, path: str | Path, columns: list[str] | None = None, postings: list[int] | None = None,
                  yes: bool = False, cap: float | None = None, seed: int = MINDSET_SEED, root: str | Path = BENCH_DIR,
                  out: TextIO, first_run_all: bool = False) -> int:
    """cli bench-mindset (issue 846; §2.6, The mindset writer; Fable's design of Dec 2, 5.1 to 5.3): the mindset and the
    judgment, and no letter, for bench.MINDSET1's fifteen postings, or the --postings ids, read once from a sqlite3
    .backup copy, in each column of `columns` (absent, all five). The estimate prints first, per column and in all,
    expected and at most; nothing is sent without `yes`, nor when the expected cost is above `cap` (absent, 16 dollars)
    or past the day's room (the copy's spend today against policy.daily_cost_ceiling), nor with a model that has no price
    or a read with no max_tokens line. Once what the run has spent reaches the cap, or the day's room when that is less,
    no call starts (issue 855): it spends at most that plus the one call in flight, and says what it finished. A reply that does not parse is asked once more; a failed read is shown
    failed with its reason; every reply that parsed is kept, Jev's check of its plan beside it (`mindset.check`, issue
    897), and shown with Jev's marks; nothing parks and nothing is stored on a posting. Writes mindset.json, run.json and key.json under
    out/bench/<label>/, the calls' rows in its scratch.db. Robin runs it; tests replay recordings."""
    from jobagent import refresh
    from jobagent import topics as topics_file
    root, pol = Path(root), llm.policy()
    cap = MINDSET_CAP if cap is None else cap
    columns = list(MINDSET_COLUMNS) if columns is None else list(dict.fromkeys(columns))
    if unknown := [c for c in columns if c not in MINDSET_COLUMNS]:
        print(f"no column {', '.join(unknown)}: the columns are {', '.join(MINDSET_COLUMNS)}", file=out)
        return 1
    if not columns:
        print("--columns names no column", file=out)
        return 1
    if "sonnet-then-opus" in columns and "sonnet" not in columns:
        print("sonnet-then-opus reuses the sonnet column's mindset: add sonnet to --columns", file=out)
        return 1
    columns = [c for c in MINDSET_COLUMNS if c in columns]   # sonnet before sonnet-then-opus, whose mindset it reads
    pairs = sorted({(model, effort) for c in columns for _, model, effort in _column_calls(c)})
    prompts = [p for p in mindset.PROMPTS if any(p == prompt for c in columns for prompt, _, _ in _column_calls(c))]
    if refused := (("--cap must be above 0" if cap <= 0 else None) or _refusal(pol, label, root, pairs, path)):
        print(refused, file=out)
        return 1
    if missing := llm.mindset_entry_errors(pol, prompts):
        print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (design 7.2); nothing "
              "read or sent", file=out)
        return 1
    try:                                             # Jev checks each column's plan (issue 897)
        llm.price(pol, llm.JEV_MODEL)
    except Exception as e:
        print(f"{e}: Jev checks each plan; nothing read or sent", file=out)
        return 1
    if refused := _gateway_refusal():                # with no gateway key every plan would come back not checked (issue 1135)
        print(f"{refused}: Jev checks each plan", file=out)
        return 1
    try:
        material = topics_file.load()
    except (OSError, ValueError) as e:
        print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
        return 1
    claims = mindset.load_ledger()
    view = mindset.ledger_view(claims)
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        found, refused_rows = mindset_postings(src, postings)
        if refused_rows:
            print("refused, nothing sent:", file=out)
            for line in refused_rows:
                print(f"  {line}", file=out)
            return 1
        found, first = first_run(found, prompts, path=path, root=root, everything=first_run_all, out=out,
                                 name=lambda p: f"posting {p['posting_id']} ({p['name']})",
                                 rest=f"--postings {','.join(str(p['posting_id']) for p in found[1:])} under a new --label")
        guess = estimate_mindset(found, columns, pol, view, material)
        no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects to spend", bound="about")
        budget = refresh.research_budget(src)
    finally:
        src.close()
    print(f"bench-mindset {label}: {len(found)} postings, {len(columns)} columns ({', '.join(columns)}); the mindset and "
          "the judgment, no letter", file=out)
    for column in columns:
        c = guess["columns"][column]
        reads = ", ".join(f"{prompt} on {model} {effort}" for prompt, model, effort in _column_calls(column))
        reused = " (the sonnet column's mindset reused)" if MINDSET_COLUMNS[column].get("mindset_from") else ""
        print(f"  {column}: {reads}{reused}; about ${c['expected']:.2f}, at most ${math.ceil(c['worst'] * 100) / 100:.2f}",
              file=out)
    e, w = guess["expected"], guess["worst"]
    thinking = f" ({e['thinking']:,.0f} of them thinking)" if "thinking" in e else ""
    print(f"  in all: about {e['calls']:,.0f} calls and {e['output']:,.0f} output tokens{thinking}, about "
          f"${e['dollars']:.2f}; at most "
          f"{w['calls']:,.0f} calls, {w['output']:,.0f} output, ${at_most(guess):.2f} (every read asked twice, every reply "
          "at its max_tokens, nothing cached)", file=out)
    print_first(first, out)
    if e["dollars"] > cap:                        # the expected cost, not the at-most (issue 855)
        print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    if no_room:
        print(f"refused: {no_room}. Nothing sent.", file=out)
        return 1
    stop_at = min(cap, budget[1] - budget[0]) if budget else cap   # the day's room, checked the same way
    if "jev" in guess:
        print(f"  Jev's check of each column's plan (issue 897): about ${guess['jev']:.4f}, in the sums above", file=out)
    print(f"  --cap ${cap:.2f} against about ${e['dollars']:.2f} expected and at most ${at_most(guess):.2f}: once the run "
          f"has spent ${stop_at:.2f} no call starts, so it spends at most that plus the one call in flight", file=out)
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        return 0
    folder = root / label
    folder.mkdir(parents=True)
    rng = random.Random(seed)
    numbered = list(columns)
    rng.shuffle(numbered)
    key = {"seed": seed, "models": {f"Model {n}": c for n, c in enumerate(numbered, 1)}, "left": {}}
    run = {"kind": "mindset", "label": label, "source": str(path), "source_user_version": version, "seed": seed,
           "columns": {c: {"reads": MINDSET_COLUMNS[c]["reads"], "mindset_from": MINDSET_COLUMNS[c].get("mindset_from"),
                           **{prompt: {"model": model, "effort": effort} for prompt, model, effort in _column_calls(c)}}
                       for c in columns},
           "prompt_hashes": _prompt_hashes(*mindset.PROMPTS), "ledger_hash": mindset.ledger_hash(view),
           "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "stop_at": round(stop_at, 4),
                        "columns": {c: {k: round(v, 4) for k, v in guess["columns"][c].items()} for c in columns}},
           "postings": [p["posting_id"] for p in found], "results": [], "first_run": first}
    entries = []
    scratch = scratch_db(folder)
    llm.connection_failures, llm.rate_limited = 0, False
    stop = None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        _write_run(folder, run)
        refused = None
        with llm.overlaid({llm.SPEND_STOP: stop_at}):
            for p in found:
                sent = mindset.posting_text(p["jd"])
                entry = {"posting_id": p["posting_id"], "name": p["name"], "company": p["company"], "title": p["title"],
                         "url": p["url"], "text": {"chars": sent["chars"], "cut": sent["cut"], "hash": sent["hash"],
                                                   "text": sent["text"]}, "columns": {}}
                key["left"][str(p["posting_id"])] = {}
                for column in columns:
                    spec = MINDSET_COLUMNS[column]
                    reuse = None
                    if source := spec.get("mindset_from"):
                        earlier = entry["columns"].get(source) or {}
                        reuse = earlier.get("mindset")
                        if reuse is None or reuse.get("problems") or "error" in reuse:
                            entry["columns"][column] = {"failure": {"stage": mindset.MINDSET_PROMPT, "reason": f"the {source} "
                                                                    "column's mindset failed, so there is none to reuse"},
                                                        "calls": [], "cost": 0.0}
                            continue
                    calls = _column_calls(column)
                    overlay = {"models": {prompt: model for prompt, model, _ in calls},
                               "effort": {prompt: effort for prompt, _, effort in calls}}
                    before = _last_call(scratch)   # every call this column makes, a stopped one included (issue 896)
                    with llm.overlaid(overlay):
                        record = mindset.read(scratch, company=p["name"], title=p["title"], jd=p["jd"], ledger=claims,
                                              material=material, reads=spec["reads"], mindset=reuse)
                    made = _calls_of(scratch, [r[0] for r in scratch.execute("SELECT id FROM llm_call WHERE id > ?",
                                                                             (before,))])
                    record["calls"] = made
                    shown = {**record, "mindset": record.get("mindset") if record.get("mindset") is not reuse else None}
                    record["plan_check"] = check = (mindset.check(scratch, shown, jd=p["jd"], ledger=claims)
                                                    if not _job_stop((record.get("failure") or {}).get("reason"))
                                                    else None)
                    jev_cost = _check_spent(scratch, _check_ids(check))
                    record["plan_check_cost"] = round(jev_cost, 6)
                    record["cost"] = round(sum(c["cost"] or 0 for c in made) + jev_cost, 6)
                    if source:
                        record["mindset_reused_from"] = source
                    entry["columns"][column] = record
                    key["left"][str(p["posting_id"])][column] = rng.choice(mindset.PICKS)
                    print(f"  {p['name']} ({p['posting_id']}), {column}: {_picked(record)}, ${record['cost']:.3f}", file=out)
                    for line in plan_report(shown, check):
                        print(line, file=out)
                    if stop := (_job_stop((record.get("failure") or {}).get("reason"))   # a read's 429 too (issue 1135)
                                or (check or {}).get("stopped")):   # a 429 in Jev's check of the plan (issue 936)
                        refused = record if stop == REFUSED else None
                        break
                entries.append(entry)
                run["results"].append({"posting_id": p["posting_id"], "cost": round(sum(c.get("cost") or 0
                                                                                     for c in entry["columns"].values()), 6),
                                       "failed": {c: r["failure"]["reason"] for c, r in entry["columns"].items()
                                                  if r.get("failure")}})
                (folder / "mindset.json").write_text(json.dumps({"postings": entries}, ensure_ascii=False, indent=1) + "\n",
                                                     encoding="utf-8")
                _write_run(folder, run)
                if stop:
                    run["stopped"] = stop
                    run["finished"] = _mindset_finished(entries, columns, len(found))
                    said = _finished_said(run["finished"], stop, scratch, stop_at)
                    unsent = _mindset_unsent(p, entry, columns, found, len(entries))
                    if refused is not None:            # its category, the spend so far and what was not sent (issue 881)
                        run["refused"], said = _refused(refused, _run_spent(scratch), unsent)
                    elif (check or {}).get("stopped"):   # the plan check's 429: what was spent and not sent (issue 936)
                        run["not_sent"] = unsent
                        said = (f"Jev's check of the plan was rate limited, so the plan of {p['name']} ({p['posting_id']}), "
                                f"{column}, is partly not checked; spent ${_run_spent(scratch):.2f} so far; not sent: "
                                f"{'; '.join(unsent) if unsent else 'nothing'}; {said}")
                    print(f"stopped: {stop}; {said}; what ran is in {folder}", file=out)
                    break
        run["spent"] = scratch.execute("SELECT COALESCE(SUM(COALESCE(cost, timeout_cost, 0)), 0) FROM llm_call").fetchone()[0]
    finally:
        scratch.close()
        (folder / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        _write_run(folder, run, final=True)
    failed = sum(1 for x in entries for r in x["columns"].values() if r.get("failure"))
    print(f"{len(entries)} postings in {len(columns)} columns, {failed} failed; spent ${run.get('spent', 0):.2f}. The page's "
          f"data: {folder / 'mindset.json'}; the key apart: {folder / 'key.json'}", file=out)
    return 1 if stop else 0


# ---------------------------------------------------------------- test 1 in stages: his marks as the key, and the comparison (issue 855)

MARK_IDEAS = ("first", "second", "neither")


def _mindset_run(folder: Path) -> tuple[dict, dict] | str:
    """A bench-mindset run's mindset.json and key.json, or why they can't be read."""
    try:
        data = json.loads((folder / "mindset.json").read_text(encoding="utf-8"))
        key = json.loads((folder / "key.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return f"{folder} holds no bench-mindset run that can be read: {e}"
    return data, key


def _idea_sets(idea: dict) -> tuple[list[str], list[list[str]]]:
    """An idea's spine projects and its supports' projects, each sorted, the supports in sorted order: order ignored."""
    spine = sorted(set((idea.get("spine") or {}).get("projects") or []))
    supports = sorted(sorted(set(s.get("projects") or [])) for s in idea.get("supports") or [])
    return spine, supports


def _marks(path: str | Path) -> list[dict] | str:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return f"--marks {path} can't be read: {e}"
    marks = raw.get("marks") if isinstance(raw, dict) else raw
    if not isinstance(marks, list) or not all(isinstance(m, dict) for m in marks):
        return f"--marks {path}: not a list of marks, nor an object with one under marks"
    return marks


def bench_mindset_key(*, label: str, column: str, marks: str | Path, root: str | Path = BENCH_DIR, out: TextIO) -> int:
    """cli bench-mindset-key (issue 855; §2.6, The mindset writer, test 1 in stages): his marks for one column of a
    bench-mindset run, the review page's export, made the answer key. Each mark names a posting, the idea he would build
    on (first, second or neither, in the page's order unless the mark says `"order": "reply"`; the page's order is turned
    into the reply's through key.json's `left`), whether the pick was right and his note; a mark with a `column`, a
    column's name or the page's "Model N", counts only for that column. Writes key-approved.json under
    out/bench/<label>/: per posting, the approved idea's spine projects and its supports' projects; a posting marked
    neither, not marked, or with no ideas in that column has no key and is listed as such. No model call."""
    folder = Path(root) / label
    if isinstance(got := _mindset_run(folder), str):
        print(got, file=out)
        return 1
    data, key = got
    entries = {str(x["posting_id"]): x for x in data.get("postings") or []}
    run_columns = {c for x in entries.values() for c in x["columns"]}
    if column not in run_columns:
        print(f"run {label} has no column {column}: its columns are {', '.join(sorted(run_columns)) or 'none'}", file=out)
        return 1
    if isinstance(listed := _marks(marks), str):
        print(listed, file=out)
        return 1
    models = key.get("models") or {}
    mine, refused = {}, []
    for n, mark in enumerate(listed, 1):
        named = mark.get("column")
        if named is not None and named not in models and named not in MINDSET_COLUMNS:   # a typo is refused (issue 1135)
            refused.append(f"mark {n}: column {named!r} is neither one of {', '.join(MINDSET_COLUMNS)} nor a Model of "
                           f"run {label}'s key.json")
            continue
        if named is not None and models.get(named, named) != column:
            continue
        pid, idea = str(mark.get("posting_id")), mark.get("idea")
        order = mark.get("order", "page")
        if pid not in entries:
            refused.append(f"mark {n}: posting {mark.get('posting_id')} is not in run {label}")
        elif idea not in MARK_IDEAS:
            refused.append(f"mark {n}: idea {idea!r} is none of {', '.join(MARK_IDEAS)}")
        elif order not in ("page", "reply"):
            refused.append(f"mark {n}: order {order!r} is neither page nor reply")
        elif pid in mine:
            refused.append(f"mark {n}: posting {pid} is marked twice for {column}")
        else:
            mine[pid] = mark
    if refused:
        print("refused, nothing written:", file=out)
        for line in refused:
            print(f"  {line}", file=out)
        return 1
    approved, no_key = {}, []
    for pid, entry in entries.items():
        said = {"posting_id": entry["posting_id"], "name": entry["name"], "title": entry["title"]}
        mark = mine.get(pid)
        if mark is None:
            no_key.append({**said, "reason": "not marked"})
            continue
        notes = {"pick_right": mark.get("pick_right"), "note": mark.get("note") or ""}
        if mark["idea"] == "neither":
            no_key.append({**said, "reason": "neither", **notes})
            continue
        record = entry["columns"].get(column) or {}
        reply = (record.get("judgment") or {}).get("reply") or {}
        ideas = reply.get("ideas") or []
        if len(ideas) != 2:
            no_key.append({**said, "reason": f"no ideas in {column}", **notes})
            continue
        idea = mark["idea"]
        if mark.get("order", "page") == "page" and (key.get("left") or {}).get(pid, {}).get(column) == "second":
            idea = "first" if idea == "second" else "second"     # the page showed the reply's second idea first
        chosen = ideas[mindset.PICKS.index(idea)]
        spine, supports = _idea_sets(chosen)
        approved[pid] = {**said, "idea": idea, "idea_name": chosen.get("name"), "spine": spine, "supports": supports,
                         "model_pick": (reply.get("pick") or {}).get("idea"), **notes}
    result = {"kind": "mindset-key", "label": label, "column": column, "marks": str(marks), "postings": approved,
              "no_key": no_key}
    (folder / "key-approved.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"bench-mindset-key {label}, {column}: {len(approved)} postings keyed, {len(no_key)} with no key "
          f"({', '.join(x['name'] + ' (' + x['reason'] + ')' for x in no_key) or 'none'}); {folder / 'key-approved.json'}",
          file=out)
    return 0


def _compared(approved: dict, idea: dict) -> dict:
    """One pick against the approved idea, order ignored: agrees, or differs with what differs."""
    spine, supports = _idea_sets(idea)
    want, got = [tuple(s) for s in approved["supports"]], [tuple(s) for s in supports]
    missing, added = list(want), []
    for s in got:
        if s in missing:
            missing.remove(s)
        else:
            added.append(list(s))
    what = {}
    if spine != approved["spine"]:
        what["spine"] = {"approved": approved["spine"], "picked": spine}
    if missing:
        what["supports_missing"] = [list(s) for s in missing]
    if added:
        what["supports_added"] = added
    return {"result": "differs", "what": what} if what else {"result": "agrees"}


def bench_mindset_compare(*, key_label: str, run_label: str, columns: list[str] | None = None,
                          root: str | Path = BENCH_DIR, out: TextIO) -> int:
    """cli bench-mindset-compare (issue 855; §2.6, The mindset writer, test 1 in stages), no model call: each column of
    run `run_label` against the key `key_label`'s key-approved.json. For each posting and column, `agrees` when its pick's
    spine names the approved spine's projects and its supports the approved supports' (order ignored), else `differs`
    with what differs (the spine, a support missing, a support added); a column that failed or made no pick is
    `no_pick`. Writes compare.json under out/bench/<run_label>/: per column, how many agree, which differ and how, its
    cost per posting (a reused mindset's calls counted); and the postings with no key. It decides nothing."""
    root = Path(root)
    try:
        approved = json.loads((root / key_label / "key-approved.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"no key {key_label}: {e}; make it with bench-mindset-key", file=out)
        return 1
    folder = root / run_label
    if isinstance(got := _mindset_run(folder), str):
        print(got, file=out)
        return 1
    data, _ = got
    entries = data.get("postings") or []
    run_columns = [c for c in MINDSET_COLUMNS if any(c in x["columns"] for x in entries)]
    columns = run_columns if columns is None else list(dict.fromkeys(columns))
    if unknown := [c for c in columns if c not in run_columns]:
        print(f"run {run_label} has no column {', '.join(unknown)}: its columns are {', '.join(run_columns) or 'none'}",
              file=out)
        return 1
    keyed, unkeyed = approved.get("postings") or {}, {str(x["posting_id"]): x for x in approved.get("no_key") or []}
    no_key = []
    for x in entries:
        pid = str(x["posting_id"])
        if pid not in keyed:
            no_key.append(unkeyed.get(pid) or {"posting_id": x["posting_id"], "name": x["name"], "title": x["title"],
                                               "reason": "not in the key"})
    result = {"kind": "mindset-compare", "key": key_label, "key_column": approved.get("column"), "run": run_label,
              "columns": {}, "no_key": no_key}
    for column in columns:
        spec = MINDSET_COLUMNS[column]
        tally = {"agree": 0, "differ": 0, "no_pick": 0, "agrees": [], "differs": [], "no_picks": [], "cost": 0.0,
                 "postings": 0}
        for x in entries:
            record = x["columns"].get(column)
            if record is None:
                continue
            cost = record.get("cost") or 0.0
            if source := spec.get("mindset_from"):          # the mindset it reused was paid for in its source column
                cost += sum(c.get("cost") or 0 for c in (x["columns"].get(source) or {}).get("calls") or []
                            if c.get("prompt") == mindset.MINDSET_PROMPT)
            tally["cost"] += cost
            tally["postings"] += 1
            pid = str(x["posting_id"])
            if pid not in keyed:
                continue
            said = {"posting_id": x["posting_id"], "name": x["name"], "title": x["title"]}
            reply = (record.get("judgment") or {}).get("reply") or {}
            ideas, pick = reply.get("ideas") or [], (reply.get("pick") or {}).get("idea")
            if record.get("failure") or pick not in mindset.PICKS or len(ideas) != 2:
                reason = (record.get("failure") or {}).get("reason") or "no pick"
                tally["no_pick"] += 1
                tally["no_picks"].append({**said, "reason": reason})
                continue
            compared = _compared(keyed[pid], ideas[mindset.PICKS.index(pick)])
            if compared["result"] == "agrees":
                tally["agree"] += 1
                tally["agrees"].append(said)
            else:
                tally["differ"] += 1
                tally["differs"].append({**said, "pick": pick, "idea_name": ideas[mindset.PICKS.index(pick)].get("name"),
                                         "approved": keyed[pid].get("idea_name"), "what": compared["what"]})
        tally["cost"] = round(tally["cost"], 6)
        tally["cost_per_posting"] = round(tally["cost"] / tally["postings"], 6) if tally["postings"] else None
        result["columns"][column] = tally
    (folder / "compare.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"bench-mindset-compare {run_label} against key {key_label}: {len(entries) - len(no_key)} postings keyed, "
          f"{len(no_key)} with no key", file=out)
    for column, t in result["columns"].items():
        per = f"${t['cost_per_posting']:.3f}" if t["cost_per_posting"] is not None else "nothing"
        differs = "; ".join(f"{d['name']} ({', '.join(d['what'])})" for d in t["differs"])
        print(f"  {column}: {t['agree']} agree, {t['differ']} differ{f' ({differs})' if differs else ''}, "
              f"{t['no_pick']} no pick; {per} a posting", file=out)
    print(f"{folder / 'compare.json'}", file=out)
    return 0


# ---------------------------------------------------------------- Jev's check of the plan, shown and rechecked (issue 897)

PLAN_REGRESSION = db.ROOT / "tests" / "fixtures" / "plan_check_regression.yaml"   # Fable's rows (Dec 3)
SAY_CHARS = 160                                      # the characters of a point's note a report line shows


def _request_bytes(state: dict, ask: list[str]) -> int:
    """A decision request's bytes, a token per byte as llm.decide counts its most (§3, Decisions)."""
    _, body = llm.decision_request(mindset.CHECK_PROMPT, llm.JEV_MODEL, state, ask)
    return len(json.dumps(body, ensure_ascii=False, sort_keys=True).encode())


def estimate_check(records: list[tuple[dict, str | None]], pol: dict) -> dict:
    """What Jev's check costs over (record, posting text) pairs, one call a plan unit (a quote is Python's and costs
    nothing, issue 957): expected, a token per CHARS_PER_TOKEN characters of each request; at most, a token per byte,
    as llm.decide counts its most. Dollars at policy.prices' Jev entry, input only (output is free)."""
    rate = llm.price(pol, llm.JEV_MODEL)["input"]
    tally = {"expected": {"calls": 0, "tokens": 0}, "worst": {"calls": 0, "tokens": 0}}
    for record, jd in records:
        for r in mindset.check_requests(record, jd=jd, ledger=mindset.load_ledger()):
            n = _request_bytes(r["state"], r["ask"])
            tally["worst"]["calls"] += 1
            tally["worst"]["tokens"] += n
            tally["expected"]["calls"] += 1
            tally["expected"]["tokens"] += math.ceil(n / CHARS_PER_TOKEN)
    for k in ("expected", "worst"):
        tally[k]["dollars"] = tally[k]["tokens"] * rate / 1_000_000
    return tally


def _short(text: str, n: int = SAY_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 3].rstrip() + "..."


def plan_report(record: dict, check: dict | None) -> list[str]:
    """A column's mindset and plan as lines, each plan unit with Jev's marks under it (issue 897): what the mindset found
    (what the company does, the job, each note's opening words and its best candidate), the pick, each paragraph's
    points with their fact ids, its rest, figure and names, the role answer, and the quotes Python did not find in the
    posting (issue 957), their marks with no probability. A unit Jev could not check says so. Whatever the marks say,
    everything is shown."""
    units = {u["where"]: u for u in (check or {}).get("units") or []}
    lines = []

    def marks(where, indent):
        u = units.get(where)
        if check is None or u is None:
            return []
        if not u["checked"]:
            return [f"{indent}! not checked ({u.get('error') or 'no answer'})"]
        return [f"{indent}! {m['mark']}" + (f" ({m['p']:.2f})" if m.get("p") is not None else "") for m in u["marks"]]

    mind = ((record.get("mindset") or {}).get("reply")) or {}
    if mind:
        lines.append(f"    mindset: the company: {_short(mind.get('company_does'))}")
        lines.append(f"      the job: {_short(mind.get('job'))}")
        for n, note in enumerate(mind.get("notes") or []):
            lines.append(f"      note {n + 1}, from \"{_short(note.get('from'), 60)}\": {note.get('place')}, best here "
                         f"{note.get('best_here') or 'none'}")
    judgment = ((record.get("judgment") or {}).get("reply")) or {}
    if judgment:
        pick = (judgment.get("pick") or {}).get("idea")
        ideas = judgment.get("ideas") or []
        name = ideas[mindset.PICKS.index(pick)].get("name") if pick in mindset.PICKS and len(ideas) > mindset.PICKS.index(pick) else pick
        lines.append(f"    plan, for the {pick} idea, \"{_short(name, 80)}\" ({(judgment.get('pick') or {}).get('margin')}):")
        for n, para in enumerate((judgment.get("plan") or {}).get("paragraphs") or []):
            base = f"plan.paragraphs[{n}]"
            lines.append(f"      {para.get('part')}{', ' + para['size'] if para.get('size') else ''}:")
            for m, p in enumerate(para.get("points") or []):
                lines.append(f"        - {_short(p.get('say'))} [{', '.join(p.get('facts') or []) or 'no facts'}]")
                lines += marks(f"{base}.points[{m}]", "          ")
            rest = para.get("rest") or {}
            if (rest.get("say") or "").strip():
                lines.append(f"        rest: {_short(rest['say'])} [{', '.join(rest.get('facts') or []) or 'no facts'}]")
                lines += marks(f"{base}.rest", "          ")
            if (para.get("figure") or "").strip():
                lines.append(f"        figure: {para['figure']}")
                lines += marks(f"{base}.figure", "          ")
            for k, nm in enumerate(para.get("names") or []):
                lines.append(f"        name: {nm}")
                lines += marks(f"{base}.names[{k}]", "          ")
        role = judgment.get("role_answer") or {}
        if role:
            lines.append(f"      role answer: {_short(role.get('wants'))}")
            for m, p in enumerate(role.get("points") or []):
                lines.append(f"        - {_short(p.get('say'))} [{', '.join(p.get('facts') or []) or 'no facts'}]")
                lines += marks(f"role_answer.points[{m}]", "          ")
            if (role.get("figure") or "").strip():
                lines.append(f"        figure: {role['figure']}")
                lines += marks("role_answer.figure", "          ")
            for k, nm in enumerate(role.get("names") or []):
                lines.append(f"        name: {nm}")
                lines += marks(f"role_answer.names[{k}]", "          ")
    if check is not None:
        quotes = [u for u in check["units"] if u["unit"] == "quote"]
        for u in quotes:
            if u["marks"] or not u["checked"]:
                lines.append(f"      quote {u['where']}:")
                lines += marks(u["where"], "        ")
        quote_marks = sum(len(u["marks"]) for u in quotes)
        lines.append(f"    Jev: {len(check['marks']) - quote_marks} marks, {len(check['not_checked'])} units not checked, "
                     f"{check['calls']} calls; Python: {len(quotes)} quotes, {quote_marks} marked "
                     f"(policy.letter_plan_check {check['policy']})")
    return lines


def _check_spent(conn: sqlite3.Connection, ids: list[int]) -> float:
    if not ids:
        return 0.0
    return conn.execute(f"SELECT COALESCE(SUM(cost), 0) FROM llm_call WHERE id IN ({', '.join('?' * len(ids))})",
                        ids).fetchone()[0]


def _check_ids(check: dict | None) -> list[int]:
    return sorted({i for u in (check or {}).get("units") or [] for i in u["llm_call_ids"]})


def load_plan_regression(path: str | Path = PLAN_REGRESSION) -> list[dict]:
    from jobagent.yamlio import load_yaml
    return load_yaml(Path(path).read_text(encoding="utf-8"))["rows"]


def python_regression(rows: list[dict]) -> dict:
    """The regression set's quote rows answered by mindset.quote_found, no call (issue 957): {"python": {"quote_found":
    {right, of, meets}}, "misses": [{id, check: quote_found, got, key}]}."""
    tally, misses = {"right": 0, "of": 0}, []
    for row in rows:
        if row.get("unit") != "quote":
            continue
        got = mindset.quote_found(row["state"]["quote"], row["state"]["passage"])
        tally["of"] += 1
        if got == (row["expect"]["quote_found"] == "yes"):
            tally["right"] += 1
        else:
            misses.append({"id": row["id"], "check": "quote_found", "got": got, "key": row["expect"]["quote_found"]})
    tally["meets"] = tally["right"] == tally["of"]
    return {"python": {"quote_found": tally}, "misses": misses}


def plan_regression(conn: sqlite3.Connection, rows: list[dict]) -> dict:
    """Fable's bar for jev_plan_check.md (Fable 8): each row's state sent with its ask; per block, its counted
    expectations right at the block's `at` (a yes at or above, a no under), the misses by row id, and the `unsure`
    readings apart. A failed call is a miss of every block it asked. A quote row is never sent: Python's quote_found
    answers it, tallied under out["python"] (issue 957), and a 429 that stops the Jev rows does not stop it."""
    out = python_regression(rows)
    blocks = mindset.check_blocks()
    out.update({"blocks": {}, "unsure": [], "failed": []})
    for row in rows:
        if row.get("unit") == "quote":
            continue
        try:
            got = llm.decide(mindset.CHECK_PROMPT, conn=conn, job_id=None, model=llm.JEV_MODEL, state=row["state"],
                             questions=row["ask"]).answers
        except Exception as e:
            out["failed"].append({"id": row["id"], "error": type(e).__name__})
            if isinstance(e, llm.DecideError) and e.status == 429:
                out["stopped"] = "rate_limited"
                break
            got = {}
        for block, want in row["expect"].items():
            p = got.get(block)
            if block in (row.get("unsure") or {}):
                out["unsure"].append({"id": row["id"], "block": block, "p": p, "key": want, "why": row["unsure"][block]})
                continue
            tally = out["blocks"].setdefault(block, {"right": 0, "of": 0})
            tally["of"] += 1
            right = p is not None and ((p >= blocks[block]["at"]) == (want == "yes"))
            tally["right"] += right
            if not right:
                out["misses"].append({"id": row["id"], "block": block, "p": p, "key": want})
    for block, tally in out["blocks"].items():
        tally["meets"] = tally["right"] == tally["of"]
    return out


def bench_mindset_recheck(*, label: str, yes: bool = False, regression: bool = False, root: str | Path = BENCH_DIR,
                          out: TextIO) -> int:
    """cli bench-mindset-recheck (issue 897; §2.6, The mindset writer: Jev's check of the plan): Jev's check rerun on a
    saved bench-mindset run's replies, no Claude call. The estimate prints first; nothing is sent without `yes`. It
    writes recheck-<UTC time>.json under out/bench/<label>/, each posting's and column's `plan_check`, its calls' rows in
    the folder's recheck.db, and prints each column's mindset and plan with the marks. With `regression`, Fable's
    regression set is sent in place of the run's replies, and each block's count against the bar is printed."""
    pol = llm.policy()
    folder = Path(root) / label
    try:
        llm.price(pol, llm.JEV_MODEL)
    except Exception as e:
        print(f"refused: {e}; nothing sent", file=out)
        return 1
    rate = llm.price(pol, llm.JEV_MODEL)["input"]
    if regression:
        rows = load_plan_regression()
        sent = [r for r in rows if r.get("unit") != "quote"]
        tokens = sum(_request_bytes(r["state"], r["ask"]) for r in sent)
        python = python_regression(rows)
        q = python["python"]["quote_found"]
        print(f"bench-mindset-recheck --regression: {len(rows)} rows of {PLAN_REGRESSION.name}; quote_found (Python): "
              f"{q['right']} of {q['of']} right", file=out)
        for m in python["misses"]:
            print(f"  miss {m['id']}, quote_found: {'yes' if m['got'] else 'no'}, key {m['key']}; a bug in quote_found or "
                  "in the row, for Fable", file=out)
        print(f"Jev ({llm.JEV_MODEL}): {len(sent)} calls, at most {tokens:,} input tokens, about "
              f"${tokens * rate / 1_000_000:.4f}", file=out)
        if not yes:
            print("nothing sent: run again with --yes to send it", file=out)
            return 0 if q["meets"] else 1
        if refused := _gateway_refusal():
            print(refused, file=out)
            return 1
        folder.mkdir(parents=True, exist_ok=True)
        conn = _recheck_db(folder)
        try:
            result = plan_regression(conn, rows)
            result["spent"] = conn.execute("SELECT COALESCE(SUM(cost), 0) FROM llm_call").fetchone()[0]
        finally:
            conn.close()
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (folder / f"regression-{stamp}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                                                         encoding="utf-8")
        for block, t in result["blocks"].items():
            print(f"  {block}: {t['right']} of {t['of']} right{'' if t['meets'] else ', under the bar'}", file=out)
        for m in result["misses"]:
            if m.get("check") == "quote_found":
                continue                             # printed before the gate
            print(f"  miss {m['id']}, {m['block']}: {m['p'] if m['p'] is None else round(m['p'], 2)}, key {m['key']}", file=out)
        for u in result["unsure"]:
            print(f"  unsure {u['id']}, {u['block']}: {u['p'] if u['p'] is None else round(u['p'], 2)}, key {u['key']}: "
                  f"{u['why']}", file=out)
        under = [b for b, t in result["blocks"].items() if not t["meets"]]
        print(f"{'every block meets the bar' if not under else 'under the bar: ' + ', '.join(under) + '; the readings go to Fable'}"
              f"; spent ${result['spent']:.4f}; {folder / f'regression-{stamp}.json'}", file=out)
        return 0 if not under and q["meets"] and not result.get("stopped") else 1
    try:
        data = json.loads((folder / "mindset.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"{folder} holds no bench-mindset run that can be read: {e}", file=out)
        return 1
    pairs = [(x, c, rec) for x in data["postings"] for c, rec in x["columns"].items()
             if (rec.get("mindset") or {}).get("reply") or (rec.get("judgment") or {}).get("reply")]
    guess = estimate_check([(rec, x["text"]["text"]) for x, _, rec in pairs], pol)
    e, w = guess["expected"], guess["worst"]
    print(f"bench-mindset-recheck {label}: {len(pairs)} replies kept in {len(data['postings'])} postings, Jev "
          f"({llm.JEV_MODEL}), no Claude call; about {e['calls']:,} calls and {e['tokens']:,} input tokens, about "
          f"${e['dollars']:.4f}; at most {w['calls']:,} calls, ${w['dollars']:.4f} (a token per byte); the quotes are "
          f"Python's, no call", file=out)
    if not yes:
        print("nothing sent: run again with --yes to send it", file=out)
        return 0
    if refused := _gateway_refusal():
        print(refused, file=out)
        return 1
    conn = _recheck_db(folder)
    result = {"kind": "mindset-recheck", "label": label, "prompt_hash": llm.prompt_hash(llm.load(mindset.CHECK_PROMPT)[0]),
              "ledger_hash": mindset.ledger_hash(mindset.ledger_view(mindset.load_ledger())), "postings": []}
    stop = None
    try:
        claims = mindset.load_ledger()
        for x in data["postings"]:
            entry = {"posting_id": x["posting_id"], "columns": {}}
            for column, rec in x["columns"].items():
                if not ((rec.get("mindset") or {}).get("reply") or (rec.get("judgment") or {}).get("reply")):
                    continue
                check = mindset.check(conn, rec, jd=x["text"]["text"], ledger=claims)
                entry["columns"][column] = check
                spent = _check_spent(conn, _check_ids(check))
                print(f"  {x['name']} ({x['posting_id']}), {column}: {len(check['marks'])} marks, ${spent:.4f}", file=out)
                for line in plan_report(rec, check):
                    print(line, file=out)
                if check.get("stopped"):
                    stop = check["stopped"]
                    break
            result["postings"].append(entry)
            if stop:
                break
        result["spent"] = conn.execute("SELECT COALESCE(SUM(cost), 0) FROM llm_call").fetchone()[0]
    finally:
        conn.close()
    if stop:
        result["stopped"] = stop
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    written = folder / f"recheck-{stamp}.json"
    written.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    marks = sum(len(c["marks"]) for p in result["postings"] for c in p["columns"].values())
    print(f"{'stopped: ' + stop + '; ' if stop else ''}{marks} marks in all; spent ${result['spent']:.4f}; {written}",
          file=out)
    return 1 if stop else 0


def _gateway_refusal() -> str | None:
    if llm.REPLAY_DIR is not None:
        return None
    try:
        llm.check_gateway_key()
    except ValueError as e:
        return f"refused: {e}; nothing sent"
    return None


def _recheck_db(folder: Path) -> sqlite3.Connection:
    conn = db.connect(folder / "recheck.db")
    db.migrate(conn)
    return conn


# ---------------------------------------------------------------- bench-read: Test 0 of the whole-text writer (issue 1164)
#
# docs/writer/DESIGN.md §14, Test 0: pass 2 alone, the cold reader (writer.read, read_text.md), reads the seven texts
# drafted for round 4 of Dec 7, as they were drafted and stored in application.form_drafts, and the bench prints what it
# recorded for each and nothing else; Robin compares it with his notes. The estimate prints first, from the llm_call
# history of read_text or, while it has none, of the nearest prompts (READ_NEAREST); nothing is sent without --go and
# --cap, and no call starts that could take the run past the cap (llm.SPEND_CAP reserves each call's most).

# The round 4 items that were drafted (DESIGN.md §14, Test 0's table): the item, the company and the posting's title as
# the database stores them, and the field's label. q01, q07 and q09 were left to him and have no text.
ROUND4 = (
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"
     "left out of the public code: the working candidate's own material"
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
)
# The prompts whose past calls stand in for read_text's output while it has none: read_text itself, then the reads that
# open with his whole material and reply with a record of findings, nearest first.
READ_NEAREST = ("read_text", "form_read", "letter_judgment", "letter_mindset")
READ_RETRY_SHARE = 0.1                               # a tenth more for replies asked once more, as bench-mindset counts


def round4_items(src: sqlite3.Connection, chosen: dict[str, int] | None = None) -> tuple[list[dict], list[str]]:
    """The drafts Test 0 reads from the copy and what refuses the run. Each ROUND4 row is found by its company and title,
    case and spacing aside, among the applications whose stored drafts hold a text under a field of that label; `chosen`
    names an item's application by id where two match. Each item: {item, application_id, posting_id, company, title, jd,
    notes, draft {key, kind, label, help, limit, text}, others [{key, text}]}."""
    chosen = chosen or {}
    if unknown := sorted(set(chosen) - {row[0] for row in ROUND4}):
        return [], [f"no item {', '.join(unknown)}: the items are {', '.join(row[0] for row in ROUND4)}"]
    found, refused = [], []
    for item, company, title, label in ROUND4:
        rows = src.execute("""SELECT a.id, a.form, a.form_drafts, p.id AS posting_id, p.title, p.jd_text, c.name AS company,
                              c.research FROM application a JOIN posting p ON p.id = a.posting_id
                              JOIN company c ON c.id = p.company_id WHERE lower(trim(c.name)) = ?""",
                           (company.strip().lower(),)).fetchall()
        hits = []
        for r in rows:
            if _key(r["title"]) != _key(title) or (item in chosen and r["id"] != chosen[item]):
                continue
            drafts = (json.loads(r["form_drafts"] or "{}") or {}).get("fields") or {}
            keys = [k for k, d in drafts.items() if _key(d.get("label")) == _key(label) and (d.get("text") or "").strip()]
            if len(keys) == 1:
                hits.append((r, drafts, keys[0]))
        if len(hits) != 1:
            ids = ", ".join(str(r["id"]) for r, _, _ in hits) or "none"
            refused.append(f"{item}, {company}, {label[:60]}: {'no drafted text' if not hits else f'{len(hits)} applications'}"
                           f" in the copy ({ids}); name one with --item {item}=<application id>")
            continue
        r, drafts, key = hits[0]
        form = {f["name"]: f for f in (json.loads(r["form"] or "{}") or {}).get("fields") or []}
        field = form.get(key) or {}
        d = drafts[key]
        group = field.get("group") or d.get("group")
        research = json.loads(r["research"] or "{}") or {}
        found.append({"item": item, "application_id": r["id"], "posting_id": r["posting_id"], "company": r["company"],
                      "title": r["title"] or "", "jd": r["jd_text"] or "",
                      "notes": list(research.get("notes") or []) if research.get("state") == "ok" else [],
                      "draft": {"key": key, "kind": "cover letter" if group == "cover_letter" else "question",
                                "label": field.get("label") or d.get("label") or label,
                                "help": field.get("description") or "", "limit": field.get("limit"), "text": d["text"]},
                      "others": [{"key": k, "text": o["text"]} for k, o in drafts.items()
                                 if k != key and (o.get("text") or "").strip()]})
    return found, refused


def read_history(src: sqlite3.Connection) -> dict | None:
    """What past calls say of read_text's output: {prompt, calls, tokens_out}, the mean of the latest HISTORY_ROWS
    calls of the first prompt of READ_NEAREST that has any, or None when none has."""
    for prompt in READ_NEAREST:
        rows = src.execute("""SELECT tokens_out FROM llm_call WHERE prompt = ? AND tokens_out IS NOT NULL
                              ORDER BY id DESC LIMIT ?""", (prompt, HISTORY_ROWS)).fetchall()
        if rows:
            return {"prompt": prompt, "calls": len(rows), "tokens_out": sum(r[0] for r in rows) / len(rows)}
    return None


def estimate_read(items: list[dict], pol: dict, material: dict, seen: dict | None) -> dict:
    """What Test 0 costs on the reviewer's model, policy.models.read_outside (issue 1273). Expected: each text read once,
    its whole request at the input price (the gateway's request has no cache control), each reply's output the
    history's mean (`seen`) or, with no history, its max_tokens. At most: every reply at its max_tokens. The reviewer's
    call is never retried (rule 8)."""
    model = llm.knob(pol, "models", llm.REVIEW_LINE)
    rates, most = llm.price(pol, model), llm.knob(pol, "max_tokens", llm.REVIEW_LINE)
    out = seen["tokens_out"] if seen else most
    body = llm.load(writer.READ_PROMPT)[1]
    expected, worst = 0.0, 0.0
    for it in items:
        size = sum(_tokens(part) for part in llm.fill(body, writer.read_fields(
            it["draft"], material=material, company=it["company"], title=it["title"], posting=it["jd"], notes=it["notes"],
            others=it["others"])))
        expected += (size * rates["input"] + out * rates["output"]) / 1_000_000
        worst += (size * rates["input"] + most * rates["output"]) / 1_000_000
    n = len(items)
    return {"model": model, "effort": llm.OUTSIDE_EFFORT, "max_tokens": most, "seen": seen,
            "expected": {"calls": n, "output": n * out, "dollars": expected},
            "worst": {"calls": n, "output": n * most, "dollars": worst}}


def read_report(it: dict, record: dict) -> list[str]:
    """What the reviewer recorded for one draft, and nothing else: no answer key, no verdict (DESIGN.md §14, Test 0; the
    reviewer's notes since issue 1273)."""
    d = it["draft"]
    head = f"{it['item']} {it['company']}, {d['kind']} {d['key']} ({json.dumps(d['label'][:80], ensure_ascii=False)})"
    if record.get("failure"):
        return [f"{head}: not read, {record['failure']['reason']}"]
    r = record["reply"]
    lines = [f"{head}:", f"  says: {r['says']}", f"  answers: {r['answers']}", f"  redo: {r['redo'] or 'none'}"]
    lines += note_lines(record.get("notes") or [], indent="  ")
    return lines


def note_lines(notes: list[dict], indent: str = "") -> list[str]:
    """The reviewer's notes, one a line with its level and kind, then why and what to do (issue 1273)."""
    if not notes:
        return [f"{indent}notes: none"]
    lines = [f"{indent}notes:"]
    for x in notes:
        lines.append(f"{indent}  - [{writer.level_of(x['kind'])}: {x['kind']}] {json.dumps(x['sentence'], ensure_ascii=False)}")
        lines.append(f"{indent}    why: {x['why']}; do: {x['do']}")
    return lines


@keeps_replies
def bench_read(*, path: str | Path, label: str | None = None, go: bool = False, cap: float | None = None,
               chosen: dict[str, int] | None = None, root: str | Path = BENCH_DIR, out: TextIO,
               first_run_all: bool = False) -> int:
    """cli bench-read (issue 1164; docs/writer/DESIGN.md §14, Test 0; §2.6, The whole-text writer): the cold reader on the
    seven round 4 drafts (ROUND4), read from a sqlite3 .backup copy. The estimate prints first, from the llm_call history
    of read_text or of its nearest prompts (READ_NEAREST), saying so when there is none; without `go` it stops there and
    sends nothing. With `go` it runs only under `cap`: refused without one, refused when the expected cost is above it or
    past the day's room, and no call starts that could take the run's spend past it. Prints what the reader recorded for
    each draft and nothing else; writes read.json and run.json under out/bench/<label>/, the calls' rows in its
    scratch.db. While read_text has never answered, the run reads the first draft alone unless `first_run_all` (issue
    890; §2.6, The first paid run of a new prompt). Robin runs it; tests replay recordings."""
    from jobagent import refresh
    from jobagent import topics as topics_file
    root, pol = Path(root), llm.policy()
    label = label or f"read-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if missing := llm.writer_entry_errors(pol, (writer.READ_PROMPT,)):
        print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (DESIGN.md §18); nothing "
              "read or sent", file=out)
        return 1
    model, effort = pol["models"][llm.REVIEW_LINE], llm.OUTSIDE_EFFORT   # the reviewer on the outside model (issue 1273)
    if refused := _refusal(pol, label, root, [(model, None)], path) or _gateway_refusal():
        print(refused, file=out)
        return 1
    try:
        topics = topics_file.load()
    except (OSError, ValueError) as e:
        print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
        return 1
    material = writer.material(mindset.load_ledger(), topics)
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        items, refused_rows = round4_items(src, chosen)
        if refused_rows:
            print("refused, nothing sent:", file=out)
            for line in refused_rows:
                print(f"  {line}", file=out)
            return 1
        items, first = first_run(items, [writer.READ_PROMPT], path=path, root=root, everything=first_run_all, out=out,
                                 unit="draft", name=lambda it: it["item"])
        seen = read_history(src)
        guess = estimate_read(items, pol, material, seen)
        no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects")
    finally:
        src.close()
    e, w = guess["expected"], guess["worst"]
    print(f"bench-read {label}: Test 0, the reviewer on {len(items)} round 4 drafts "
          f"({', '.join(it['item'] for it in items)}); read_text on {model}, through the gateway", file=out)
    if seen is None:
        print(f"  no llm_call history for read_text or its nearest prompts ({', '.join(READ_NEAREST[1:])}): each reply "
              f"is taken at its max_tokens, {guess['max_tokens']:,}", file=out)
    elif seen["prompt"] == writer.READ_PROMPT:
        print(f"  output: about {seen['tokens_out']:,.0f} tokens a reply, the mean of read_text's last {seen['calls']} "
              "calls", file=out)
    else:
        print(f"  output: about {seen['tokens_out']:,.0f} tokens a reply, the mean of the last {seen['calls']} calls of "
              f"{seen['prompt']}, the nearest prompt with history (read_text has none)", file=out)
    print(f"  about {e['calls']:,.1f} calls and {e['output']:,.0f} output tokens, about ${e['dollars']:.2f}; at most "
          f"{w['calls']:,.0f} calls, {w['output']:,.0f} output, ${at_most(guess):.2f} (every reply at its max_tokens; "
          "the reviewer is never asked twice)", file=out)
    print_first(first, out)
    if not go:
        print("nothing sent: run again with --go --cap <dollars> to spend it", file=out)
        return 0
    if cap is None:
        print("refused: --go runs only with --cap <dollars>; nothing sent", file=out)
        return 1
    if e["dollars"] > cap:
        print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    if no_room:
        print(f"refused: {no_room}. Nothing sent.", file=out)
        return 1
    print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "read", "label": label, "source": str(path), "source_user_version": version, "model": model,
           "effort": effort, "prompt_hashes": _prompt_hashes(writer.READ_PROMPT),
           "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "seen": seen},
           "items": [it["item"] for it in items], "results": [], "first_run": first}
    entries, stop = [], None
    scratch = scratch_db(folder)
    llm.connection_failures, llm.rate_limited = 0, False
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        _write_run(folder, run)
        with llm.overlaid({llm.SPEND_CAP: cap}):
            for it in items:
                record = writer.read(scratch, it["draft"], material=material, company=it["company"], title=it["title"],
                                     posting=it["jd"], notes=it["notes"], others=it["others"])
                record["calls"] = _calls_of(scratch, record["calls"])
                record["cost"] = round(sum(c["cost"] or 0 for c in record["calls"]), 6)
                entries.append({**{k: it[k] for k in ("item", "application_id", "posting_id", "company", "title",
                                                      "draft", "others")}, "read": record})
                run["results"].append({"item": it["item"], "cost": record["cost"],
                                       "failed": (record.get("failure") or {}).get("reason")})
                for line in read_report(it, record):
                    print(line, file=out)
                (folder / "read.json").write_text(json.dumps({"items": entries}, ensure_ascii=False, indent=1) + "\n",
                                                  encoding="utf-8")
                _write_run(folder, run)
                if stop := _stop_reason((record.get("failure") or {}).get("reason")):
                    left = [x["item"] for x in items[len(entries):]]
                    print(f"stopped: {stop}; spent ${_run_spent(scratch):.2f}; not sent: {', '.join(left) or 'nothing'}; "
                          f"what ran is in {folder}", file=out)
                    run["stopped"], run["not_sent"] = stop, left
                    break
        run["spent"] = _run_spent(scratch)
    finally:
        scratch.close()
        _write_run(folder, run, final=True)
    failed = sum(1 for x in entries if x["read"].get("failure"))
    print(f"{len(entries)} drafts read, {failed} not read; spent ${run.get('spent', 0):.2f}. The records: "
          f"{folder / 'read.json'}", file=out)
    return 1 if stop else 0


# ---------------------------------------------------------------- bench-whole: Test 0b and round 5 of the whole-text writer (issue 1168)
#
# docs/writer/DESIGN.md §14 and §13; LETTER-DESIGN-REVISED.md §3.7 and §8; DEC10-CHANGES.md. Three tests, one a run, each
# able to stop the ones after it, so each runs alone: Test 0b, pass 1 twice on the twenty items of round 5, once as the
# prompt is printed and once with its lean blocks (the lines code and Jev can check taken out), each first draft held to
# Python's checks, the two counts of the letter's limits and Jev's voice rules, counted rule by rule, nothing for him to
# read; round 5a, the ten items of round 4 through every pass, the cold reader's after beside the writer's before where
# it changed the text; round 5b, ten new items written once by Sonnet and once by Opus, Sonnet reading both. A round's
# blind page is one JSON file with each item's versions in shuffled columns, its key in a file of its own. The estimate
# prints first, from the llm_call history; nothing is sent without --go and --cap, no call starts past the cap, and with
# --batch the Claude calls go through the bench's own batches at the Batches API's price (llm.bench_batched).

WHOLE_TESTS = ("0b", "5a", "5b", "5c", "5d", "5e", "5f")   # 5d: issue 1329; 5e: issue 1342; 5f: issue 1350
AS_5A = ("5a", "5c")                                 # run as 5a runs: one writer column, before and after (issue 1294)
WHOLE_PROMPTS = (writer.WRITE_PROMPT, writer.READ_PROMPT, writer.MEND_PROMPT)
SET_PROMPTS = (writer.WRITE_PROMPT, writer.MEND_PROMPT)   # what a prompt set lays: the reviewer is always the live one
BATCHED = SET_PROMPTS                                # the Claude calls --batch holds for a batch; the name reader, Jev and
#                                                     the reviewer, a gateway call (issue 1273), go at once
LETTER_LABEL = None                                  # a row's label for the form's cover letter, whatever its label says
# Round 5a (§14): the ten items of round 4, as the database stores them: the item, the company as sent, its name in the
# copy, the posting's title and the field's label. q01, q07 and q09 were left to him in round 4 (§14, A6's items).
ROUND5A = (
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"
     "left out of the public code: the working candidate's own material"
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
)
# Round 5b (§14, its ten items in its order): the company as the design names it, which is the {company} sent, then its
# name in the copy, the title and the label.
ROUND5B = (
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material",
     "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
)
# Round 5c (issue 1294, Robin, Dec 15): the writer's last test, five companies' cover letters he has seen no letter for,
# each an unsent application in the live database of Dec 16; the company as sent, its name in the copy, the title, the
# label. Run as round 5a runs.
ROUND5C = (
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
)


def whole_rows(test: str) -> tuple:
    """Each test's rows, read when asked, so a test's own rows stand in for a round's."""
    return {"0b": ROUND5A + ROUND5B, "5a": ROUND5A, "5b": ROUND5B, "5c": ROUND5C, "5d": ROUND5D,
            "5e": ROUND5E, "5f": ROUND5F}.get(test, ())


# The routing the design expects (§14, round 5a; §1.5, A6): printed beside what came back, never a verdict.
ROUTING = {"q01": "draft", "q07": "gap", "q09": "his", "b10": "his"}
WHOLE_WRITERS = {"sonnet": SONNET, "opus": OPUS}     # round 5b's two writers of pass 1; Sonnet reads both (§14)
WHOLE_ARMS = ("full", "lean")                        # Test 0b: the prompt as printed, and with its lean blocks
# --prompts (issue 1213, Fable's addition 1 of Dec 13; issues 1233 and 1273): the research brief's wording of Dec 13 and
# the wording of Dec 12 that stood until Dec 15, kept unchanged in llm.PREVIOUS and read by nothing live, and the current
# ones, Fable's of Dec 15 on Robin's rules. A round writes a column of Dec 15's and of the current unless --prompts names
# one set; Test 0b runs one set, the current unless named. With one set a column keeps its name. A kept set lays its
# writer and its mend pass; the reviewer is always the live read_text.md on the outside model, since Claude never
# reviews (Robin, Dec 15), and the kept read_text_*.md files are read by nothing.
WHOLE_PROMPT_SETS = ("dec13", "dec15", "current")
ROUND_SETS = ("dec15", "current")                    # a round's columns with no --prompts (issue 1273)
CURRENT = "current"


def prompt_set_files(name: str) -> dict:
    """The files `llm.prompt_files` reads a set's writer and mend pass from: a kept set's copies, none for the current."""
    return {p: llm.PREVIOUS / f"{p}_{name}.md" for p in SET_PROMPTS} if name != CURRENT else {}


def whole_sets(test: str, prompts: str | None) -> tuple[str, ...]:
    """The prompt sets a run writes with: the one --prompts names, else the current for Test 0b and ROUND_SETS for a
    round."""
    return (prompts,) if prompts else (CURRENT,) if test == "0b" else ROUND_SETS


def _columns(test: str, sets: tuple[str, ...]) -> list[str]:
    """Every column of a run: Test 0b's arms; a round's writer, or 5b's two, each with its prompt set after a space when
    the run writes with more than one."""
    if test == "0b":
        return list(WHOLE_ARMS)
    bases = tuple(WHOLE_WRITERS) if test == "5b" else ("writer",)
    return [f"{b} {s}" if len(sets) > 1 else b for b in bases for s in sets]


def _base(column: str) -> str:
    return column.partition(" ")[0]


def _set_of(column: str, sets: tuple[str, ...]) -> str:
    return column.partition(" ")[2] or sets[0]
TEXT_GROUPS = ("written", "cover_letter")            # the form's texts, as {form} lists them (§4)
# The cost's figures from §13 where no call says better: the mend's input, Jev's tokens a sentence of jev_rules.md, and
# the sentences of an answer and of a letter.
MEND_IN, JEV_SENTENCE_TOKENS, ANSWER_SENTENCES, LETTER_SENTENCES = 2_500, 3_100, 8, 16
WHOLE_RETRY_SHARE = 0.1                              # a tenth more of pass 1 and pass 2 for a reply asked again (§13)
WHOLE_NEAREST = {writer.WRITE_PROMPT: (writer.WRITE_PROMPT, "letter_write", "tailor_answer"),
                 writer.READ_PROMPT: READ_NEAREST, writer.MEND_PROMPT: (writer.MEND_PROMPT, "voice_edit")}
LETTER_TOOLS, LETTER_FIGURES = 2, 3                  # the letter's limits Test 0b counts (LETTER-DESIGN-REVISED.md §4)
YEARS = re.compile(r"\b(\w+) years?\b", re.I)        # "his years of work are not counted as a figure"
SHARE_KINDS = ("who", "story", "why", "tie", "brings", "other")   # LETTER-DESIGN-REVISED.md §3.7, and what fits none
BATCH_LOOK = 60                                      # seconds between two looks at a bench's batch in flight
SAME_POINT = ("same_point (A13): not read; it is a block of jev_text.md, which Fable writes and which has not landed, "
              "so nothing stands beside your verdicts yet")


def _letter_field() -> dict:
    """The letter of a posting whose application has no form read (Aritzia's): one text, the cover letter."""
    return {"name": "cover_letter", "label": "left out of the public code: the working candidate's own material", "group": "cover_letter", "required": False, "limit": None,
            "description": ""}


def whole_items(src: sqlite3.Connection, rows, chosen: dict[str, int] | None = None) -> tuple[list[dict], list[str]]:
    """Each row's item from the copy, and what refuses the run. A row is found by its company's name and the posting's
    title, case and spacing aside, among the applications whose form holds one field of its label, or with LETTER_LABEL
    its cover letter, or with no form read, or a form holding no cover letter field (issue 1329), the letter alone, the
    form it is told of the letter and nothing else; `chosen` names an item's application where two match.
    Each item: {item, name, application_id, posting_id, company, title, jd, notes, field, text, form, at}: `text` what
    both passes are told of it, `form` every text of its form as {form} lists them, `at` its place on the form."""
    chosen = chosen or {}
    if unknown := sorted(set(chosen) - {row[0] for row in rows}):
        return [], [f"no item {', '.join(unknown)}: the items are {', '.join(row[0] for row in rows)}"]
    found, refused = [], []
    for item, name, company, title, label in rows:
        apps = src.execute("""SELECT a.id, a.form, p.id AS posting_id, p.title, p.jd_text, c.research
                              FROM application a JOIN posting p ON p.id = a.posting_id
                              JOIN company c ON c.id = p.company_id WHERE lower(trim(c.name)) = ?""",
                           (company.strip().lower(),)).fetchall()
        hits = []
        for r in apps:
            if _key(r["title"]) != _key(title) or (item in chosen and r["id"] != chosen[item]):
                continue
            fields = [f for f in (json.loads(r["form"] or "{}") or {}).get("fields") or [] if f.get("name")]
            if label is LETTER_LABEL:                # no letter field, or no form: the letter alone (issue 1329)
                match = [f for f in fields if f.get("group") == "cover_letter"] or [_letter_field()]
            else:
                match = [f for f in fields if _key(f.get("label")) == _key(label)]
            if len(match) == 1:
                hits.append((r, fields, match[0]))
        said = "the cover letter" if label is LETTER_LABEL else label[:60]
        if len(hits) != 1:
            ids = ", ".join(f"{r['id']}" for r, _, _ in hits) or "none"
            refused.append(f"{item}, {name}, {said}: {'no application with it' if not hits else f'{len(hits)} applications'}"
                           f" in the copy ({ids}); name one with --item {item}=<application id>")
            continue
        r, fields, f = hits[0]
        group = "cover_letter" if f.get("group") == "cover_letter" else "written"
        field = {"name": f["name"], "label": f.get("label") or "left out of the public code: the working candidate's own material", "group": group,
                 "required": bool(f.get("required")), "limit": f.get("limit"), "description": f.get("description") or ""}
        texts = [x for x in fields if x.get("group") in TEXT_GROUPS] or [f]
        if f["name"] not in {x["name"] for x in fields}:   # the letter of a form with none: written alone
            texts = [f]
        if f["name"] not in {x["name"] for x in texts}:
            texts.append(f)
        kind = lambda x: writer.LETTER_KIND if x.get("group") == "cover_letter" else "question"   # noqa: E731
        research = json.loads(r["research"] or "{}") or {}
        found.append({"item": item, "name": name, "application_id": r["id"], "posting_id": r["posting_id"],
                      "company": name, "title": r["title"] or "", "jd": r["jd_text"] or "",
                      "notes": list(research.get("notes") or []) if research.get("state") == "ok" else [],
                      "field": field,
                      "text": {"key": field["name"], "kind": kind(field), "label": field["label"],
                               "help": field["description"], "limit": field["limit"], "group": group},
                      "form": [{"key": x["name"], "kind": kind(x), "label": x.get("label") or "left out of the public code: the working candidate's own material"}
                               for x in texts],
                      "at": [x["name"] for x in texts].index(f["name"])})
    return found, refused


def form_groups(items: list[dict]) -> list[list[dict]]:
    """The items of one application together, each form in the order its first item comes, and inside a form the order
    pass 1 writes in (§4, The order on a form): the cover letter first, then the questions in the form's order."""
    groups: dict[int, list[dict]] = {}
    for it in items:
        groups.setdefault(it["application_id"], []).append(it)
    return [sorted(g, key=lambda it: (writer.wording_of(it["text"]) != writer.LETTER, it["at"])) for g in groups.values()]


def whole_history(src: sqlite3.Connection, *, records: str | Path | None = None, broken: list | None = None) -> dict:
    """What past calls say of each prompt's output, {prompt: {prompt, calls, tokens_out, thought, source} or None}: the
    mean of the latest HISTORY_ROWS calls of the first of its WHOLE_NEAREST that has any, `source` "llm_call", or, where
    the copy has no call of that exact prompt, its calls kept in the bench's own records (issue 1338), `source` the
    record's folder: the newest folder by its whole.json's modification time that holds any, read before the next
    nearest prompt. Every bench run's calls land in its copy, which is deleted, so live has no history of a prompt only
    the bench has run. `thought` is true when every call counted carries thinking_tokens above 0; tokens_out already
    holds them. `records` is the bench's folder, BENCH_DIR by default, never its rehearsals/, whose replies are built; a
    record that can't be read is skipped and its folder's name added to `broken`."""
    out, kept = {}, None
    for name, nearest in WHOLE_NEAREST.items():
        out[name] = None
        for prompt in nearest:
            rows = src.execute("""SELECT tokens_out, thinking_tokens FROM llm_call WHERE prompt = ?
                                  AND tokens_out IS NOT NULL ORDER BY id DESC LIMIT ?""",
                               (prompt, HISTORY_ROWS)).fetchall()
            source = "llm_call"
            if not rows:
                if kept is None:
                    kept = recorded_calls(BENCH_DIR if records is None else records, broken)
                source, rows = next(((folder, calls[prompt][:HISTORY_ROWS]) for folder, calls in kept
                                     if calls.get(prompt)), (None, []))
            if rows:
                out[name] = {"prompt": prompt, "calls": len(rows), "tokens_out": sum(r[0] for r in rows) / len(rows),
                             "thought": all((r[1] or 0) > 0 for r in rows), "source": source}
                break
    return out


def recorded_calls(records: str | Path, broken: list | None = None) -> list[tuple[str, dict]]:
    """[(folder, {prompt: [(tokens_out, thinking_tokens)], latest call first})] of every <records>/*/whole.json, the
    newest file first by modification time; rehearsals/ never read (its replies are built, not real). Every dict under
    a record's `calls` list that names a prompt and its tokens_out counts once, by its id where it has one, so a call
    kept both on an item and on its write, read or revise step is one call. A file that can't be read or parsed is
    skipped and its folder's name appended to `broken`."""
    root = Path(records)
    files = []
    for f in root.glob("*/whole.json"):
        if f.parent.name == REHEARSALS_DIR:
            continue
        with contextlib.suppress(OSError):
            files.append((f.stat().st_mtime, f))
    found = []
    for _, f in sorted(files, key=lambda x: x[0], reverse=True):
        try:
            record = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            if broken is not None:
                broken.append(f.parent.name)
            continue
        seen_ids, calls = set(), {}

        def walk(node, under_calls=False):
            if isinstance(node, dict):
                prompt, tokens = node.get("prompt"), node.get("tokens_out")
                if under_calls and isinstance(prompt, str) and isinstance(tokens, (int, float)) \
                        and not isinstance(tokens, bool):
                    key = node.get("id") if node.get("id") is not None else id(node)
                    if key not in seen_ids:
                        seen_ids.add(key)
                        think = node.get("thinking_tokens")
                        calls.setdefault(prompt, []).append((node.get("id"), tokens,
                                                             think if isinstance(think, (int, float)) else None))
                    return
                for k, v in node.items():
                    walk(v, k == "calls" and isinstance(v, list))
            elif isinstance(node, list):
                for v in node:
                    walk(v, under_calls)

        walk(record)
        latest = lambda c: -c[0] if isinstance(c[0], int) else 0   # noqa: E731  the latest call first, by its id
        found.append((f.parent.name, {p: [(t, k) for _, t, k in sorted(c, key=latest)] for p, c in calls.items()}))
    return found


def records_of(root: str | Path) -> Path:
    """The folder whose records whole_history reads for a bench run at `root`: `root` itself, or for a rehearsal's own
    root, out/bench/rehearsals/<stamp>/, the bench's folder above it, so a rehearsal estimates as its paid run will."""
    root = Path(root)
    return root.parent.parent if root.parent.name == REHEARSALS_DIR else root


def print_broken(broken: list[str], out: TextIO) -> None:
    for name in dict.fromkeys(broken):
        print(f"  the bench's record {name}/whole.json can't be read: skipped in the history", file=out)


def thinking_out(entry: dict | None) -> int:
    """THINKING_OUT where a call thinks and its history's calls did not; nothing where they did, their tokens_out
    already holding their thinking (issue 1338)."""
    return 0 if (entry or {}).get("thought") else THINKING_OUT


def history_line(prompt: str, entry: dict | None) -> str:
    """Where a prompt's expected output comes from, for the estimate's report (issue 1338)."""
    if entry is None:
        return f"{prompt}: no history in llm_call or the bench's records, its max_tokens taken"
    where = "llm_call" if entry.get("source") == "llm_call" else entry.get("source")
    of = "" if entry["prompt"] == prompt else f" of {entry['prompt']}, the nearest prompt with history"
    return (f"{prompt}'s history: {entry['calls']} call{'' if entry['calls'] == 1 else 's'}{of} in {where}, about "
            f"{entry['tokens_out']:,.0f} out" + (", thinking included" if entry.get("thought") else ""))


def _units(test: str, items: list[dict], sets: tuple[str, ...] = ("current",)) -> list[tuple[dict, str]]:
    """(item, column) of every text a test writes: Test 0b each item in both arms, round 5a each item once on the
    policy's writer, round 5b each item by both writers, a round's in each prompt set (`_columns`)."""
    return [(it, column) for column in _columns(test, sets) for it in items]


def _write_model(pol: dict, column: str) -> str:
    return WHOLE_WRITERS.get(_base(column)) or llm.knob(pol, "models", writer.WRITE_PROMPT)


def estimate_whole(test: str, items: list[dict], pol: dict, material: dict, seen: dict, *, batch: bool,
                   sets: tuple[str, ...] = ("current",), units: list[tuple[dict, str]] | None = None,
                   kept: dict | None = None) -> dict:
    """What a test costs (§13's arithmetic on the prices and the token counts). Expected: pass 1 for every text and a
    tenth more for a reply asked again, the reviewer once on the outside model at its price with nothing cached and one
    mend pass for every text of round 5, each reply's output the history's mean (`seen`), THINKING_OUT more for a prompt
    the policy has think whose history did not, never past its max_tokens, or its max_tokens, the writer's material block written to the cache once for each model and prompt and read after, a
    mend's input §13's 2,500 tokens, and Jev's voice rules on 8 sentences an answer and 16 a letter for every text
    checked. At most: every writer call asked twice (rule 8), a redraft and a second review for a redo, a last review
    after the mends (issue 1273), two mend passes, every reply at its max_tokens, nothing cached. With `batch`, the Claude
    calls at BATCH_PRICE_FACTOR (Jev and the reviewer never batch). `kept`, a resume's steps already answered, {(column,
    item): {step}} (issue 1297): none of them is counted again."""
    kept = kept or {}
    factor = llm.BATCH_PRICE_FACTOR if batch else 1.0
    jev = llm.price(pol, llm.JEV_MODEL)["input"]
    expected = worst = 0.0
    calls = {"expected": 0.0, "worst": 0.0}
    output = {"expected": 0.0, "worst": 0.0}
    written: set = set()

    def expected_out(prompt):                        # thinking more only where the call thinks and its history did not
        most, entry = llm.knob(pol, "max_tokens", prompt), seen.get(prompt)
        if not (entry or {}).get("tokens_out"):
            return most
        thinks = bool((pol.get("thinking") or {}).get(prompt))
        return entry["tokens_out"] + (thinking_out(entry) if thinks else 0)

    def priced(prompt, model, head, below, out, n_exp, n_worst):
        nonlocal expected, worst
        rates, most = llm.price(pol, model), llm.knob(pol, "max_tokens", prompt)
        ttl = (pol.get("cache_ttl") or {}).get(prompt)
        write = llm.CACHE_1H_FACTOR * rates["input"] if ttl == "1h" else rates["cache_write"]
        out = min(expected_out(prompt), most) if out is None else out
        first = (prompt, model) not in written and head > 0
        written.add((prompt, model))
        cached = head * (write + (n_exp - 1) * rates["cache_read"]) if first else head * n_exp * rates["cache_read"]
        expected += factor * (cached + n_exp * below * rates["input"] + n_exp * out * rates["output"]) / 1_000_000
        worst += factor * n_worst * ((head + below) * rates["input"] + most * rates["output"]) / 1_000_000
        calls["expected"] += n_exp
        calls["worst"] += n_worst
        output["expected"] += n_exp * out
        output["worst"] += n_worst * most

    retry = 1 + WHOLE_RETRY_SHARE
    for it, column in (units if units is not None else _units(test, items, sets)):
        done = kept.get((column, it["item"])) or set()
        with llm.prompt_files(prompt_set_files(_set_of(column, sets))):
            write_body, read_body = llm.load(writer.WRITE_PROMPT)[1], llm.load(writer.READ_PROMPT)[1]
        read_body = llm.MARK_LINE.sub("", read_body)
        wording = writer.wording_of(it["text"])
        body = llm.select_lean(llm.select_variant(write_body, wording), column == "lean")
        fields = writer.write_fields(it["text"], material=material, posting={"company": it["company"],
                                     "title": it["title"], "text": it["jd"]}, notes=it["notes"], form=it["form"],
                                     division=None, written=None, note=it.get("note"))
        head, below = (_tokens(part) for part in llm.fill(body, fields))
        if "write" not in done:
            priced(writer.WRITE_PROMPT, _write_model(pol, column), head, below, None, retry, writer.CALLS)
        most_write = llm.knob(pol, "max_tokens", writer.WRITE_PROMPT)
        out_write = min(expected_out(writer.WRITE_PROMPT), most_write)
        sentences = LETTER_SENTENCES if wording == writer.LETTER else ANSWER_SENTENCES
        versions = 1 if test == "0b" else 2
        if test != "0b" and writer.path_of(it["text"], pol) == writer.REVIEWED:   # the reviewer on the outside model,
            #                                         no cache control (issue 1273); a letter's first draft none (1324):
            size = sum(_tokens(part) for part in llm.fill(read_body, writer.read_fields(   # once, and once more with a
                {**it["text"], "text": ""}, material=material, company=it["company"], title=it["title"],   # redo
                posting=it["jd"], notes=it["notes"], others=None))) + out_write
            rates, most_read = llm.price(pol, llm.knob(pol, "models", llm.REVIEW_LINE)), llm.knob(pol, "max_tokens",
                                                                                                  llm.REVIEW_LINE)
            out_read = min((seen.get(writer.READ_PROMPT) or {}).get("tokens_out") or most_read, most_read)
            first_read = 0 if "read" in done else 1
            expected += first_read * (size * rates["input"] + out_read * rates["output"]) / 1_000_000
            reads = 3 - len(done & {"read", "redo_read", "last_read"})   # the draft's, a redraft's and the last review
            worst += reads * (size * rates["input"] + most_read * rates["output"]) / 1_000_000
            calls["expected"] += first_read
            calls["worst"] += reads
            output["expected"] += first_read * out_read
            output["worst"] += reads * most_read
            if "redo" not in done:                   # the one redraft a redo asks: at most, never expected
                w_rates = llm.price(pol, _write_model(pol, column))
                worst += factor * ((head + below) * w_rates["input"] + most_write * w_rates["output"]) / 1_000_000
                calls["worst"] += 1
                output["worst"] += most_write
            mends = writer.MENDS - len(done & {f"mend_{n}" for n in range(1, writer.MENDS + 1)})
            if mends:
                priced(writer.MEND_PROMPT, llm.knob(pol, "models", writer.MEND_PROMPT), 0, MEND_IN, None,
                       0 if "mend_1" in done else 1, mends)
        expected += sentences * JEV_SENTENCE_TOKENS * jev * (1 if test == "0b" else 1.5) / 1_000_000
        worst += sentences * JEV_SENTENCE_TOKENS * jev * versions * CHARS_PER_TOKEN / 1_000_000
    return {"expected": {"calls": calls["expected"], "output": output["expected"], "dollars": expected},
            "worst": {"calls": calls["worst"], "output": output["worst"], "dollars": worst}, "seen": seen,
            "batch": batch}


# ---- running the passes

def _failed(e: BaseException) -> dict:
    return {"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500]}


def _posting(it: dict) -> dict:
    return {"company": it["company"], "title": it["title"], "text": mindset.posting_text(it["jd"])["text"]}


def _replay_mark() -> int:
    """Where the bench's batch replays stand now (llm.bench_batched's `used`), 0 outside a batched run."""
    return len(llm.BENCH_BATCH["used"]) if llm.BENCH_BATCH is not None else 0


def _with_replayed(calls: list, mark: int) -> list:
    """A record's calls with the rows its batch answered and the call replayed since `mark`: a replay writes no row,
    so `id > before` finds none of them (--batch; the rows were written when the batch ended)."""
    used = llm.BENCH_BATCH["used"][mark:] if llm.BENCH_BATCH is not None else []
    return list(dict.fromkeys([*(calls or []), *used]))


ITEMS_DIR = "items"                                  # each item's record, out/bench/<label>/items/<column>/<item>.json
STEP_NAMES = {"write": "the draft", "read": "its review", "redo": "the redraft", "redo_read": "the redraft's review",
              **{f"mend_{n}": f"mend pass {n}" for n in range(1, writer.MENDS + 1)}, "last_read": "the last review",
              "choice": "the choice", "letter_read": "the reader's read", "revise": "the revise",   # these three: 5d
              "facts_read": "the fact check", "style_read": "the reading note"}   # these two: 5e (issue 1342)
STEP_CALLS = {"write": "the writer's call", "read": "the reviewer's call", "redo": "the redraft's call",
              "redo_read": "the reviewer's call on the redraft", "last_read": "the last review's call",
              **{f"mend_{n}": f"mend pass {n}'s call" for n in range(1, writer.MENDS + 1)},
              "choice": "the choice's call", "letter_read": "the reader's call", "revise": "the revise call",
              "facts_read": "the fact check's call", "style_read": "the reading note's call"}


def _slug(column: str) -> str:
    return column.replace(" ", "-")


def _failure_said(failure: dict) -> str:
    """A failure in a few words: its reason and, cut, its detail or its problems."""
    said = failure.get("detail") or "; ".join(failure.get("problems") or [])
    said = " ".join(str(said).split())
    return f"{failure.get('reason')}{' ' + said[:200] if said else ''}"


class Steps:
    """Each item's steps kept as they answer (issue 1297; §2.6, The whole-text writer's bench): an item's record,
    items/<column>/<item>.json under the run's folder, written again after every step that answered and parsed, its
    output, its calls' llm_call rows and their cost; a step that failed keeps its reason alone, and the record
    `clean: false`; an item through every step with every call answered, parsed and reviewed is `clean: true` with its
    entry. A resume (`saved`, the records read back) takes each step kept and runs the rest; a clean item is taken
    whole. `broken` holds the line of each item that broke, the first stopping the run. With no folder, nothing is
    written (a test's round on stubs)."""

    def __init__(self, folder: Path | None = None, scratch=None, saved: dict | None = None, out: TextIO | None = None,
                 named: bool = False):
        self.folder, self.scratch, self.out, self.named = folder, scratch, out, named
        self.records: dict = dict(saved or {})
        self.broken: list[str] = []

    @staticmethod
    def load(folder: Path) -> dict:
        """{(column, item): record} of every record under folder/items/."""
        out = {}
        for f in sorted((folder / ITEMS_DIR).glob("*/*.json")):
            if f.name.endswith(".finals.json"):
                continue
            rec = json.loads(f.read_text(encoding="utf-8"))
            out[(rec["column"], rec["item"])] = rec
        return out

    def _file(self, column: str, item: str, suffix: str = ".json") -> Path:
        return self.folder / ITEMS_DIR / _slug(column) / f"{item}{suffix}"

    def _write(self, column: str, item: str) -> None:
        if self.folder is None:
            return
        f = self._file(column, item)
        f.parent.mkdir(parents=True, exist_ok=True)
        partial = f.with_suffix(".json.partial")
        partial.write_text(json.dumps(self.records[(column, item)], ensure_ascii=False, indent=1, default=str) + "\n",
                           encoding="utf-8")
        partial.replace(f)

    def entry(self, column: str, item: str) -> dict | None:
        """A clean item's entry, taken whole on a resume."""
        rec = self.records.get((column, item))
        return rec["entry"] if rec and rec.get("clean") else None

    def start(self, column: str, item: str, note: str | None = None) -> None:
        rec = self.records.get((column, item))
        if rec is None:
            rec = self.records[(column, item)] = {"item": item, "column": column, "steps": {}, "failed": None,
                                                  "clean": None, "entry": None}
        if note is not None:
            rec["note"] = note
        if rec.get("failed"):                        # the step that broke runs again: its old reason kept apart
            rec.setdefault("failed_before", []).append(rec["failed"])
        rec.update(failed=None, clean=None, entry=None)

    def kept(self, column: str, item: str, step: str) -> dict | None:
        """A step's saved output, None when it has not answered yet."""
        got = ((self.records.get((column, item)) or {}).get("steps") or {}).get(step)
        return None if got is None else {k: v for k, v in got.items() if k not in ("rows", "cost")}

    def _rehearsed(self, column: str, item: str, step: str) -> None:
        """Under a rehearsal (issue 1300), the calls this step made, printed beside it: what the paid run will call."""
        if isinstance(llm.REHEARSAL, Rehearsal) and self.out is not None:
            llm.REHEARSAL.print_step(f"{item}{f' ({column})' if self.named else ''}, {STEP_NAMES.get(step, step)}",
                                     self.out)

    def keep(self, column: str, item: str, step: str, value: dict) -> dict:
        self._rehearsed(column, item, step)
        rows = _calls_of(self.scratch, list(value.get("calls") or [])) if self.scratch is not None else []
        self.records[(column, item)]["steps"][step] = {**value, "rows": rows,
                                                       "cost": round(sum(r.get("cost") or 0 for r in rows), 6)}
        self._write(column, item)
        return value

    def fail(self, column: str, item: str, step: str, failure: dict) -> str:
        """The step that broke, its reason kept and nothing else; the item's line, printed at once."""
        self._rehearsed(column, item, step)
        rec = self.records[(column, item)]
        rec.update(failed={"step": step, **failure}, clean=False)
        self._write(column, item)
        line = f"{item}{f' ({column})' if self.named else ''}: {STEP_CALLS.get(step, step)} failed, {_failure_said(failure)}"
        self.broken.append(line)
        if self.out is not None:
            print(line, file=self.out, flush=True)
        return line

    def done(self, column: str, item: str, entry: dict) -> None:
        rec = self.records[(column, item)]
        rec.update(clean=True, entry=entry)
        self._write(column, item)

    def finals(self, column: str, item: str, sig: str, make: Callable[[], dict]) -> dict:
        """A finished item's finals, `make()`, kept beside its record by `sig`, what they were made from: a resume whose
        item and form-mates are unchanged reads them again and calls nothing (Jev's voice rules)."""
        if self.folder is None:
            return make()
        f = self._file(column, item, ".finals.json")
        try:
            got = json.loads(f.read_text(encoding="utf-8"))
            if got.get("sig") == sig:
                return got["finals"]
        except (OSError, ValueError):
            pass
        made = make()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"sig": sig, "finals": made}, ensure_ascii=False, indent=1, default=str) + "\n",
                     encoding="utf-8")
        return json.loads(f.read_text(encoding="utf-8"))["finals"]


def _sig(*parts) -> str:
    return llm.input_hash(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str))


def _write_one(scratch, it: dict, material: dict, column: str, division: dict | None, written: list[dict],
               redo: str | None = None) -> dict:
    """Pass 1 on one item (§4), in the column's writer or arm: write's record, or {failure} for a call that failed. An
    item rerun with his answer (--answers, issue 1275) carries it as `note`, sent as the writer's {note}. `redo`, the
    reviewer's line: the one redraft, told it, with one try (issue 1273)."""
    lines = {"models": {writer.WRITE_PROMPT: WHOLE_WRITERS[_base(column)]}} if _base(column) in WHOLE_WRITERS else {}
    mark = _replay_mark()
    again = {"second_try": writer.REDO.format(redo=redo), "tries": 1} if redo else {}
    try:
        with llm.overlaid(lines):
            rec = writer.write(scratch, it["text"], material=material, posting={"company": it["company"],
                                "title": it["title"], "text": it["jd"]}, notes=it["notes"], form=it["form"],
                                division=division, written=written, lean=column == "lean", note=it.get("note"),
                                **again)
        return {**rec, "calls": _with_replayed(rec.get("calls"), mark)}
    except llm.BenchPending:
        raise
    except Exception as e:                           # a failed call decides nothing (§3); the run reads its reason
        return {"failure": _failed(e), "reply": None, "calls": []}


def _write_form(scratch, group: list[dict], material: dict, column: str, steps: Steps | None = None) -> dict[str, dict]:
    """Test 0b: pass 1 alone on every item of one form, in its order (§4): the first call divides the material and
    later calls read the division and the texts already written. {item: write's record}. Each draft is kept in its
    item's record as it answers (`steps`, issue 1297); a write that failed breaks the item and ends the form."""
    steps = steps if steps is not None else Steps()
    out, division, written = {}, None, []
    for it in group:
        name = it["item"]
        if (saved := steps.entry(column, name)) is not None:
            rec = out[name] = saved
        else:
            steps.start(column, name)
            rec = steps.kept(column, name, "write")
            if rec is None:
                rec = _write_one(scratch, it, material, column, division, written)
                if rec.get("failure"):
                    out[name] = rec
                    steps.fail(column, name, "write", rec["failure"])
                    break
                steps.keep(column, name, "write", rec)
            out[name] = rec
            steps.done(column, name, rec)
        division = division or rec.get("division")
        if rec.get("text"):
            written.append({"key": it["text"]["key"], "text": rec["text"]})
    return out


def _context(it: dict, material: dict, topics: dict, corpus, reader, plan: dict | None, others: list[dict]) -> dict:
    return writer.context(material=material, topics=topics, corpus=corpus, posting=_posting(it), others=others,
                          plan=plan or {}, reader=reader)


NO_MEND = {"passes": 0, "calls": [], "fallbacks": [], "problems": [], "stopped": None}


class StepBroke(Exception):
    """A step of an item that did not answer or did not parse (issue 1297): its name and failure, already kept."""

    def __init__(self, step: str, failure: dict, record: dict | None = None):
        super().__init__(f"{step}: {failure.get('reason')}")
        self.step, self.failure, self.record = step, failure, record


def _mends(scratch, it: dict, body: str, flags: list[dict], ctx: dict, notes, step) -> dict:
    """At most writer.MENDS mend passes, one call of writer.mend a pass (passes=(n, n)), each kept as it answers
    through `step(name, run)`; the passes joined as one writer.mend would return them. A pass whose reply did not parse
    breaks the item (StepBroke)."""
    mended = None
    for n in range(1, writer.MENDS + 1):
        if mended is not None and (not mended["passes"] or mended.get("stopped")):
            break
        cur_body, cur_flags = (body, flags) if mended is None else (mended["body"], mended["flags"])

        def one(cur_body=cur_body, cur_flags=cur_flags, n=n):
            mark = _replay_mark()
            got = writer.mend(cur_body, cur_flags, conn=scratch, asked=it["text"], ctx=ctx, notes=notes, passes=(n, n))
            got["calls"] = _with_replayed(got["calls"], mark)
            if got["problems"]:
                raise StepBroke(f"mend_{n}", {"reason": writer.NOT_PARSED, "detail": "; ".join(got["problems"])})
            return got

        got = step(f"mend_{n}", one) if [f for f in cur_flags if f["mend"]] else one()
        if mended is None:
            mended = got
            continue
        mended = {**got, "before": body, "passes": mended["passes"] + got["passes"],
                  **{k: mended[k] + got[k] for k in ("calls", "fallbacks", "problems")},
                  **({"trailing": mended.get("trailing", []) + got.get("trailing", [])}
                     if "trailing" in mended or "trailing" in got else {})}
    return mended


def _finish(scratch, it: dict, body: str, ctx: dict, notes: list[dict] | None = None, review=None,
            step=None) -> dict:
    """One version of a text through the checks, the reviewer's notes beside them, and the mend pass (§6, §7.1; issue
    1273): {body, text, flags, mend, checked, projects, drafted, last_read}, `drafted` the code checks' flags on the text
    before the mends, so the records hold the checks on both versions; `last_read`, the last review of the mended text
    when the draft's review gave an `unsupported` note and a mend ran (`review`, a function of the text). `step(name,
    run)` keeps each mend pass and the last review as it answers (issue 1297); with none each runs as it comes."""
    step = step or (lambda name, run: run())
    checked = writer.check(body, it["text"], ctx)
    mended = _mends(scratch, it, body, checked["flags"] + writer.note_flags(notes, checked["runs"]), ctx, notes, step)
    last = None
    if review is not None and writer.needs_last_review(notes, mended):   # the last review (Robin, Dec 16)
        last = step("last_read", lambda: _reviewed("last_read", review(mended["body"])))
        mended = writer.after_last_review(mended, last)
    return {"body": mended["body"], "text": mended["text"], "flags": mended["flags"], "checked": mended["checked"],
            "projects": mended["projects"], "drafted": {"flags": checked["flags"], "runs": checked["runs"]},
            "mend": {k: mended[k] for k in ("passes", "calls", "fallbacks", "problems", "stopped", "trailing") if k in mended},
            "last_read": last}


def _as_drafted(it: dict, body: str, ctx: dict) -> dict:
    """The writer's draft as it was written, through the code checks alone, nothing mended (round 5a's `before`)."""
    checked = writer.check(body, it["text"], ctx)
    return {"body": body, "text": writer.stripped(body) or None, "flags": checked["flags"], "checked": checked,
            "projects": [], "drafted": {"flags": checked["flags"], "runs": checked["runs"]}, "mend": dict(NO_MEND)}


def _first_draft(it: dict, body: str, ctx: dict) -> dict:
    """A cover letter under policy.letter_review off (issue 1324): the writer's first draft through the code checks,
    its flags as writer.first_draft holds them, no review and no mend, the version the live pipeline keeps."""
    checked = writer.check(body, it["text"], ctx)
    got = writer.first_draft(body, checked, ctx)
    return {"body": body, "text": got["text"], "flags": got["flags"], "checked": got["checked"],
            "projects": got["projects"], "drafted": {"flags": got["flags"], "runs": checked["runs"]},
            "mend": dict(NO_MEND), "last_read": None}


def _reviewed(step: str, read: dict) -> dict:
    """The reviewer's record, or StepBroke when its call failed or was refused or its reply did not parse (issue 1297:
    an item unreviewed is not clean)."""
    if read.get("failure"):
        raise StepBroke(step, read["failure"], read)
    return read


def _written(step: str, rec: dict) -> dict:
    """Pass 1's record, or StepBroke when its call failed or its reply did not parse or keep its shape (issue 1297)."""
    if rec.get("failure"):
        raise StepBroke(step, rec["failure"], rec)
    return rec


STAGES = {"write": "pass 1", "read": "the review", "redo": "the redraft", "redo_read": "the redraft's review",
          "last_read": "the last review", **{f"mend_{n}": f"the mend pass {n} of after" for n in range(1, writer.MENDS + 1)}}


def _round_form(scratch, group: list[dict], material: dict, topics: dict, corpus, reader, column: str,
                both: bool, steps: Steps | None = None) -> dict[str, dict]:
    """Every pass on one form's items, one text after another as the live jobs run them (§2, §7.3, §14; issue 1273):
    pass 1, the reviewer on what it wrote, with a `redo` the one redraft and its review, then the final text through the
    checks with the reviewer's notes beside them and at most two mends; with `both` (round 5a) the writer's first draft
    too, as written, through the code checks alone. A cover letter under policy.letter_review off, absent included
    (issue 1324), is its first draft: pass 1, then the code checks alone (`_first_draft`), its one version `after`, no
    review and no mend. A later text's pass 1 reads the earlier texts as they ended. {item: {write, read, redo, versions
    {before?, after}, final, failure, path}}, `path` writer.FIRST_DRAFT or writer.REVIEWED once pass 1 drafted. Each step is kept in the item's record as it
    answers (`steps`, issue 1297), and on a resume a kept step is read back, never sent again, and a clean item taken
    whole; the first step that does not answer or parse breaks its item, which keeps what ran and its failure, and ends
    the form."""
    steps = steps if steps is not None else Steps()
    out, division, written = {}, None, []
    for it in group:
        name = it["item"]
        if (saved := steps.entry(column, name)) is not None:   # clean in an earlier run: taken whole
            out[name] = saved
            division = division or (saved.get("write") or {}).get("division")
            if text := _final_text(saved):
                written.append({"key": it["text"]["key"], "text": text})
            continue
        steps.start(column, name, it.get("note"))

        def step(key, run, name=name):
            if (got := steps.kept(column, name, key)) is not None:
                return got
            return steps.keep(column, name, key, run())

        entry = out[name] = {"write": None, "read": None, "redo": None, "versions": {}, "final": None,
                             "failure": None, **({"note": it["note"]} if it.get("note") else {})}
        stage = "pass 1"
        try:
            rec = entry["write"] = step("write", lambda: _written("write", _write_one(scratch, it, material, column,
                                                                                      division, written)))
            division = division or rec.get("division")
            reply = rec.get("reply") or {}
            if reply.get("outcome") != "his" and writer.path_of(it["text"]) == writer.FIRST_DRAFT:
                body = (reply.get("text") or "").strip()   # policy.letter_review off: the first draft (issue 1324)
                entry["path"], entry["final"] = writer.FIRST_DRAFT, "after"
                stage = "the checks of after"
                entry["versions"]["after"] = _first_draft(it, body, _context(it, material, topics, corpus, reader,
                                                                             reply, written))
            elif reply.get("outcome") != "his":    # his: not reviewed (issue 1273)
                entry["path"] = writer.REVIEWED
                body = (reply.get("text") or "").strip()
                stage = writer.READ_PROMPT
                read = entry["read"] = step("read", lambda: _reviewed("read", _review(scratch, it, material, body,
                                                                                      written)))
                final, plan = body, reply
                if redo := " ".join(str((read.get("reply") or {}).get("redo") or "").split()):
                    stage = "the redraft"
                    entry["redo"] = {"line": redo, "write": None, "read": None}
                    again = entry["redo"]["write"] = step("redo", lambda: _written(
                        "redo", _write_one(scratch, it, material, column, division, written, redo=redo)))
                    got = again.get("reply") or {}
                    if got.get("outcome") != "his":
                        final, plan = (got.get("text") or "").strip(), got
                        stage = "the redraft's review"
                        read = entry["redo"]["read"] = step("redo_read", lambda: _reviewed(
                            "redo_read", _review(scratch, it, material, final, written)))
                ctx = _context(it, material, topics, corpus, reader, plan, written)
                entry["final"] = "after"
                if both:
                    stage = "the checks of before"
                    entry["versions"]["before"] = _as_drafted(it, body, _context(it, material, topics, corpus, reader,
                                                                                  reply, written))
                stage = "the checks and mends of after"
                entry["versions"]["after"] = _finish(scratch, it, final, ctx, read.get("notes"),
                                                     review=lambda t: _review(scratch, it, material, t, written),
                                                     step=step)
        except llm.BenchPending:
            raise
        except StepBroke as e:                       # the step that broke: kept with its reason, the form ends
            lost = e.record or {"failure": e.failure, "reply": None, "calls": []}
            if e.step == "write":                    # pass 1's failure is the write's, as it always was
                entry["write"] = lost
            else:
                if e.step in ("read", "redo", "redo_read"):
                    (entry if e.step == "read" else entry["redo"])["read" if e.step != "redo" else "write"] = lost
                entry["failure"] = {**e.failure, "stage": STAGES.get(e.step, e.step)}
            steps.fail(column, name, e.step, e.failure)
            break
        except Exception as e:                       # a failed call: where the version was lost, shown (issue 1272)
            entry["failure"] = {**_failed(e), "stage": stage}
            steps.fail(column, name, _step_of(stage, steps, column, name), _failed(e))
            break
        steps.done(column, name, entry)
        if text := _final_text(entry):
            written.append({"key": it["text"]["key"], "text": text})
    return out


def _step_of(stage: str, steps: Steps, column: str, item: str) -> str:
    """The step a raised failure broke: the first of the stage's steps not kept."""
    order = {"pass 1": ["write"], writer.READ_PROMPT: ["read"], "the redraft": ["redo"],
             "the redraft's review": ["redo_read"]}.get(stage) or [*(f"mend_{n}" for n in range(1, writer.MENDS + 1)),
                                                                  "last_read"]
    kept = ((steps.records.get((column, item)) or {}).get("steps") or {})
    return next((k for k in order if k not in kept), order[-1])


def _review(scratch, it: dict, material: dict, body: str, written: list[dict]) -> dict:
    """The reviewer on one text (writer.read, the outside model; issue 1273), its calls as the run's rows."""
    read = writer.read(scratch, {**it["text"], "text": body}, material=material, company=it["company"],
                       title=it["title"], posting=it["jd"], notes=it["notes"], others=written)
    return read


def _final_text(entry: dict | None) -> str | None:
    """A round entry's text as it ended, the version the live pipeline keeps, or None."""
    if not entry or not entry.get("final") or entry["final"] not in entry["versions"]:
        return None
    return entry["versions"][entry["final"]]["text"]


def _entry_reason(r: dict) -> str | None:
    """A result's failure reason: Test 0b's write record, or a round's entry, its own failure first."""
    if "write" not in r:
        return (r.get("failure") or {}).get("reason")
    return (r.get("failure") or r["write"].get("failure") or {}).get("reason")


def _forms(test: str, items: list[dict], sets: tuple[str, ...]) -> list[tuple[str, list[dict]]]:
    """(column, form) of every form a test writes, each column's forms in the order `form_groups` gives."""
    return [(column, group) for column in _columns(test, sets) for group in form_groups(items)]


def _run_units(test: str, items: list[dict], scratch, material: dict, topics: dict, corpus, reader,
               done: dict, sets: tuple[str, ...] = ("current",), forms: list | None = None, steps: Steps | None = None,
               whole_pass: bool = False) -> dict:
    """One pass over every form of the test in every column, each form from its start: an answered request replays, so
    a form whose calls are all answered finishes, and one that waits on a batch raises BenchPending and is left for the
    next round. `done` holds the forms finished in an earlier round. Each column's calls send its prompt set's three
    prompts (issue 1213). `forms`, (column, form) pairs, runs those alone (--answers, issue 1275). Each item's steps
    are kept in `steps` (issue 1297), and the first item that breaks stops the pass before the next form's first call,
    unless `whole_pass` (--batch: the round in flight finishes, its answered requests read and kept). {(column,
    application_id): result}."""
    steps = steps if steps is not None else Steps()
    for column, group in (forms if forms is not None else _forms(test, items, sets)):
        key = (column, group[0]["application_id"])
        if key in done:
            continue
        try:
            with llm.prompt_files(prompt_set_files(_set_of(column, sets))):
                done[key] = (_write_form(scratch, group, material, column, steps) if test == "0b"
                             else _round_form(scratch, group, material, topics, corpus, reader, column, test in AS_5A,
                                              steps))
        except llm.BenchPending:
            continue
        if any(_stop_reason(_entry_reason(r)) for r in done[key].values()):
            return done
        if steps.broken and not whole_pass:
            return done
    return done


def _batch_ready(scratch, pol: dict, cap: float, held: dict) -> str | None:
    """Why the held requests can't go as a batch: the run's spend with each request's most at the batch price past
    the cap. Each request's most: a token per byte of its input at the model's highest input rate, and all of its
    max_tokens, at BATCH_PRICE_FACTOR."""
    most = 0.0
    for p in held["pending"].values():
        rates = llm.price(pol, p["row"]["model"])
        size = sum(len(b["text"].encode()) for m in p["params"]["messages"] for b in m["content"])
        most += llm.BATCH_PRICE_FACTOR * (size * max(rates["input"], rates["cache_write"]) / 1_000_000) + p["most"]
    spent = _run_spent(scratch)
    if spent + most > cap:
        return f"{llm.SPEND_CAP}: ${spent:.2f} spent and the next batch's {len(held['pending'])} requests may cost ${most:.2f}"
    return None


def _send_batch(scratch, pol: dict, held: dict, *, api, sleep, out: TextIO) -> str | None:
    """The held requests as one batch, its row in the scratch database, looked at every BATCH_LOOK seconds until it
    ends, and each result's row and answer kept (llm.bench_result); a request the batch never answered kept failed.
    A batch the API refuses sends nothing and stops the run: its reason."""
    keys = list(held["pending"])
    try:
        made = api.messages.batches.create(requests=[{"custom_id": k, "params": held["pending"][k]["params"]}
                                                     for k in keys])
    except Exception as e:                           # nothing went: the run stops, what ran kept
        return f"batch_not_sent ({type(e).__name__})"
    now = dt.datetime.now(dt.timezone.utc)
    with db.transaction(scratch):
        batch_id = db.insert(scratch, "batch", {"api_id": made.id, "night_of": now.strftime("%Y-%m-%d"),
                                                "size": len(keys), "sent_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
    print(f"  batch {made.id} sent: {len(keys)} requests", file=out, flush=True)
    while api.messages.batches.retrieve(made.id).processing_status != "ended":
        sleep(BATCH_LOOK)
    answered = set()
    for entry in api.messages.batches.results(made.id):
        if entry.custom_id in held["pending"]:
            llm.bench_result(scratch, pol, entry.custom_id, batch_id, entry.result)
            answered.add(entry.custom_id)
    for k in keys:
        if k not in answered:
            held["answers"][k] = {"failed": "unanswered"}
    with db.transaction(scratch):
        db.update(scratch, "batch", batch_id, {"state": "ended",
                                               "ended_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    print(f"  batch {made.id} ended: {len(answered)} of {len(keys)} answered", file=out, flush=True)
    return None


def _run_passes(test: str, items: list[dict], scratch, material: dict, topics: dict, corpus, reader, pol: dict, *,
                cap: float, batch: bool, api, sleep, out: TextIO,
                sets: tuple[str, ...] = ("current",), forms: list | None = None,
                steps: Steps | None = None) -> tuple[dict, str | None]:
    """Every form of the test, at once or, with `batch`, in rounds: each round runs every unfinished form from its start
    until each waits on a request, sends what waits as one batch, and goes again once it ended. (results, why it stopped).
    An item that breaks (`steps.broken`, issue 1297) stops the run: at once, or with `batch` once the round in flight
    has finished, no new batch sent."""
    done: dict = {}
    steps = steps if steps is not None else Steps()
    if not batch:
        return _run_units(test, items, scratch, material, topics, corpus, reader, done, sets, forms, steps), None
    with llm.bench_batched(BATCHED) as held:
        while True:
            held["pending"] = {}
            _run_units(test, items, scratch, material, topics, corpus, reader, done, sets, forms, steps, whole_pass=True)
            if not held["pending"] or steps.broken:
                return done, None
            if refused := _batch_ready(scratch, pol, cap, held):
                return done, refused
            if refused := _send_batch(scratch, pol, held, api=api or llm.client(), sleep=sleep, out=out):
                return done, refused


# ---- what is counted and shown

def _plain_runs(body: str) -> list[dict]:
    """The runs of a text as he reads them: {text, cites, paragraph, words}, empty runs left out."""
    out = []
    for r in writer.sentences(body or ""):
        said = writer.plain(r["text"])
        if said:
            out.append({**r, "text": said, "words": writer.words(said)})
    return out


def letter_share(body: str, plan: dict) -> dict:
    """The printed share of a letter (LETTER-DESIGN-REVISED.md §3.7): each sentence whole to one kind by what it cites,
    its words counted. The lead's telling with `job` is the tie; in the last paragraph an id of `brings` is what he
    brings; the lead's telling is the story; an opening or an id of `shows` is who he is; an id of `wants`, or `job`
    alone, is why this job; an id of `brings` anywhere else is what he brings; anything else is other. {words, kinds:
    {kind: {words, share}}, about_you, about_job}, shares in whole percents of the letter's words."""
    ids = lambda k: set((plan.get(k) or {}).get("ids" if k != "lead" else "work") or [])   # noqa: E731
    lead, shows, wants, brings = ids("lead"), ids("shows"), ids("wants"), ids("brings")
    runs = _plain_runs(body)
    last = max((r["paragraph"] for r in runs), default=0)
    words = {k: 0 for k in SHARE_KINDS}
    for r in runs:
        cites = set(r["cites"])
        mine = cites - {writer.JOB}
        if cites & lead and writer.JOB in cites:
            kind = "tie"
        elif r["paragraph"] == last and mine & brings:
            kind = "brings"
        elif mine & lead:
            kind = "story"
        elif any(i.startswith("opening:") for i in mine) or mine & shows:
            kind = "who"
        elif mine & wants or cites == {writer.JOB}:
            kind = "why"
        elif mine & brings:
            kind = "brings"
        else:
            kind = "other"
        words[kind] += r["words"]
    total = sum(words.values())
    pct = lambda n: round(100 * n / total) if total else 0   # noqa: E731
    return {"words": total, "kinds": {k: {"words": n, "share": pct(n)} for k, n in words.items()},
            "about_you": pct(words["who"] + words["story"] + words["brings"]), "about_job": pct(words["why"] + words["tie"])}


def _his_list(body: str, ctx: dict) -> list[str]:
    """The sentences of the text that are his word for word (§7.1, reported)."""
    from jobagent import stories
    his = writer.his_sentences(ctx)
    return [s for r in writer.sentences(body or "") for s in writer.pieces(r["text"]) if stories.flat(s) in his]


def _writer_sentences(body: str, ctx: dict) -> list[str]:
    """The sentences the writer worded itself, as he reads them: his own word for word are not read (§7.2)."""
    from jobagent import stories
    his = writer.his_sentences(ctx)
    return [s for r in writer.sentences(body or "") for s in writer.pieces(r["text"]) if stories.flat(s) not in his]


def voice_flags(scratch, it: dict, body: str, ctx: dict, pol: dict) -> dict:
    """Jev's reading of his voice rules (jev_rules.md, §7.2) on the sentences the writer worded itself, one decide a
    sentence: {flags, sentences, errors}, each flag {sentence, check "voice:<block>", why, p}. A failed call decides
    nothing for its sentence (§3)."""
    from jobagent.verify import voice
    said = _writer_sentences(body, ctx)
    if not said:
        return {"flags": [], "sentences": 0, "errors": 0}
    kind = "cover_letter" if writer.wording_of(it["text"]) == writer.LETTER else "answer"
    team = "team" in ((ctx.get("plan") or {}).get("asks_for") or [])
    try:
        got = voice.read_rules(scratch, None, "\n".join(said), kind, it["text"]["label"], team_asked=team, pol=pol)
    except jobs.NeedsInput as e:                     # the run's cap reached: Jev reads nothing more, and nothing is decided
        if e.reason != llm.SPEND_CAP:
            raise
        return {"flags": [], "sentences": len(said), "errors": len(said)}
    flags = [{"sentence": s["text"], "check": f"voice:{x['rule']}", "why": x["says"], "p": x["p"], "kind": "fails"}
             for s in got["sentences"] for x in s["failed"]]
    return {"flags": flags, "sentences": len(got["sentences"]),
            "errors": sum(1 for s in got["sentences"] if s.get("error"))}


def letter_counts(text: str, corpus) -> dict:
    """The letter's two limits Test 0b counts (LETTER-DESIGN-REVISED.md §4): the tools it names and the figures it gives,
    his years of work not counted as a figure."""
    from jobagent.agents import tailor
    from jobagent.verify import ledger
    tools = tailor.tech_in(text, tailor.every_tech(corpus))
    years = {m[1] for m in YEARS.finditer(text)}
    figures = [f for f in ledger.figures(text) if f not in years]
    return {"tools": tools, "figures": figures}


def _flag_rows(flags: list[dict], runs: list[dict]) -> list[dict]:
    """Flags as the page shows them: the sentence a flag is on, the rule that raised it, why, and its kind; a reviewer's
    note labelled `review:<its kind>` with its level and what to do (issue 1273)."""
    out = []
    for f in flags:
        n = f.get("n")
        note = f.get("check") == writer.REVIEW
        out.append({"sentence": runs[n - 1]["text"] if n and n <= len(runs) else f.get("sentence"),
                    "check": f"{writer.REVIEW}:{f['note']}" if note else f["check"], "why": f["why"],
                    "kind": f.get("kind"), **({"level": f["level"], "do": f.get("do")} if note else {}),
                    **({"words": f["words"]} if "words" in f else {})})
    return out


def _version(scratch, it: dict, v: dict, plan: dict, ctx: dict, pol: dict, *, voice: bool) -> dict:
    """One final version as the page and the bench report hold it: its text as he reads it, words, the share of a
    letter, his sentences word for word, every flag left with the rule that raised it, the long sentences left, and the
    sentences that cite outside the plan's sources (A3)."""
    runs = [{**r, "text": writer.plain(r["text"])} for r in v["checked"]["runs"]]
    read_voice = voice_flags(scratch, it, v["body"], ctx, pol) if voice else {"flags": [], "sentences": 0, "errors": 0}
    flags = _flag_rows(v["flags"], runs) + read_voice["flags"]
    chosen = set((plan.get("rests_on") or {}).get("ids") or [])
    outside = [n for n, r in enumerate(runs, 1) if chosen and set(r["cites"]) - chosen - {writer.JOB}]
    flagged = {f["n"] for f in v["flags"] if f.get("n")} | {n for n, r in enumerate(runs, 1)
                                                            if any(f["sentence"] == r["text"] for f in read_voice["flags"])}
    drafted = v.get("drafted") or {"flags": [], "runs": []}
    first_runs = [{**r, "text": writer.plain(r["text"])} for r in drafted["runs"]]
    code = lambda fs: [f for f in fs if f.get("check") != writer.REVIEW]   # noqa: E731
    out = {"text": v["text"], "words": writer.words(writer.plain(v["body"])), "his": _his_list(v["body"], ctx),
           "sentences": len(runs), "flags": flags, "long": [f for f in flags if f["check"] == "long"],
           "checks": {"draft": _flag_rows(code(drafted["flags"]), first_runs), "mended": _flag_rows(code(v["flags"]), runs)},
           "notes_left": _flag_rows([f for f in v["flags"] if f.get("check") == writer.REVIEW], runs),
           "outside": {"sentences": len(outside), "flagged": sum(1 for n in outside if n in flagged),
                       "others": len(runs) - len(outside),
                       "others_flagged": sum(1 for n in range(1, len(runs) + 1) if n not in outside and n in flagged)},
           "voice": {k: read_voice[k] for k in ("sentences", "errors")}, "mend": v["mend"]}
    if writer.wording_of(it["text"]) == writer.LETTER:
        out["share"] = letter_share(v["body"], plan)
        out["for_him"] = for_him(plan)
    return out


def for_him(reply: dict | None) -> list[dict]:
    """A letter's questions for him (LETTER-DESIGN.md §5.4), as its plan holds them: {missing, why, where} each, at most
    writer.FOR_HIM_MOST, shown beside the draft (issue 1275). [] when the plan asks none."""
    return [{k: " ".join(str(q.get(k) or "").split()) for k in ("missing", "why", "where")}
            for q in (reply or {}).get("for_him") or [] if isinstance(q, dict)]


def for_him_said(q: dict) -> str:
    """One question for him as the report prints it."""
    return f"{q['missing']} (the posting: {json.dumps(q['why'], ensure_ascii=False)}; it would go {q['where']})"


FOLD_PLAN = ("job", "lead", "also", "not_leading", "point", "rests_on", "choice", "tie", "end")   # §14: the plan under
#                                                     the fold, with what it kept and dropped and why (issue 1213)


def _beside(entry: dict, it: dict) -> dict:
    """What a page's column carries beside its text: the fold, and a letter's questions for him (issue 1275)."""
    asks = {"for_him": for_him(entry["write"].get("reply"))} if writer.wording_of(it["text"]) == writer.LETTER else {}
    return {**asks, "fold": _fold(entry)}


def _fold(entry: dict) -> dict:
    """What the page shows under the fold, opened after he chooses (§14): the plan of the text kept, what the reviewer
    said of the draft, its notes on the draft with their levels, and a redo's line and the redraft's review (issue
    1273)."""
    redo = entry.get("redo") or {}
    kept = redo.get("write") if (redo.get("read") or {}).get("reply") is not None else entry["write"]
    reply = (kept or {}).get("reply") or {}
    read = entry.get("read") or {}
    view = lambda r: ({k: v for k, v in (r.get("reply") or {}).items() if k != "notes"}   # noqa: E731
                      | {"notes": r.get("notes") or []}) if r and r.get("reply") is not None else None
    return {"plan": {k: reply.get(k) for k in FOLD_PLAN if k in reply}, "reader": view(read),
            **({"redo": {"line": redo.get("line"), "reader": view(redo.get("read") or {})}} if redo else {})}


def lost_said(failure: dict) -> str:
    """A lost version's reason as the page and the report give it: where it was lost, why, and the error's words."""
    where = f" in {failure['stage']}" if failure.get("stage") else ""
    detail = f": {failure['detail']}" if failure.get("detail") else ""
    return f"lost{where}, {failure['reason']}{detail}"


def _his_column(entry: dict) -> dict:
    """A column with no version: a text pass 1 left to him, no text and why; or a version pass 1 wrote and a later
    step lost, shown as lost with its reason, never as his (issue 1272)."""
    rec, reply = entry["write"], entry["write"].get("reply") or {}
    lost = entry.get("failure") if not rec.get("failure") and reply.get("outcome") != "his" else None
    if lost:
        return {"text": None, "outcome": None, "his_why": None, "his_quote": None, "lost": lost_said(lost),
                "words": 0, "his": [], "sentences": 0, "flags": [], "long": []}
    why = (reply.get("his_why") or None) if not rec.get("failure") else f"not written: {rec['failure']['reason']}"
    return {"text": None, "outcome": "his" if not rec.get("failure") else None, "his_why": why,
            "his_quote": reply.get("his_quote") or None, "words": 0, "his": [], "sentences": 0, "flags": [], "long": []}


def _which(version: str, column: str) -> str:
    """Round 5a's and 5c's key for a version: before or after, with the column's prompt set ahead of it when it has
    one."""
    s = column.partition(" ")[2]
    return f"{s} {version}" if s else version


def blind_round(test: str, items: list[dict], results: dict, finals: dict, rng: random.Random) -> tuple[dict, dict]:
    """The round's blind page and its key (§14): each item with its versions in shuffled columns A, B, ..., each
    column its text, words, the share of a letter, his sentences word for word, the flags and long sentences left, and
    the fold; the key, apart, says which column is which version (5a and 5c: before or after) or writer (5b), each
    after its prompt set when the round wrote with both (issue 1213), as "dec13 after" or "sonnet current"."""
    page, key = {"round": test, "items": []}, {"round": test, "items": {}}
    for it in items:
        columns = []
        for column, entry in ((c, results[c][it["item"]]) for c in results if it["item"] in results[c]):
            if entry["versions"]:
                for name in entry["versions"]:
                    v = finals[(column, it["item"], name)]
                    columns.append(((_which(name, column) if test in AS_5A else column), {
                        **{k: v[k] for k in ("text", "words", "his", "sentences", "flags", "long") if k in v},
                        **({"share": v["share"]} if "share" in v else {}),
                        "outcome": (entry["write"].get("reply") or {}).get("outcome"), **_beside(entry, it)}))
                wanted = [n for n in ("before", "after")
                          if n == entry.get("final") or (test in AS_5A and n == "before")]
                for name in [n for n in wanted if entry.get("failure") and n not in entry["versions"]]:
                    columns.append((_which(name, column) if test in AS_5A else column,   # lost, never a gap (issue 1272)
                                    {**_his_column(entry), **_beside(entry, it)}))
            else:
                columns.append((_which("before", column) if test in AS_5A else column,
                                {**_his_column(entry), **_beside(entry, it)}))
        rng.shuffle(columns)
        names = [string.ascii_uppercase[n] for n in range(len(columns))]
        page["items"].append({"item": it["item"], "company": it["company"], "title": it["title"],
                              "question": it["text"]["label"], "help": it["text"]["help"], "kind": it["text"]["kind"],
                              "limit": writer.limit_said(it["text"]["limit"]),
                              "columns": [{"column": n, **c} for n, (_, c) in zip(names, columns)]})
        key["items"][it["item"]] = {n: which for n, (which, _) in zip(names, columns)}
    return page, key


# ---- the report

def _call_lines(calls: list[dict]) -> list[str]:
    return [f"      {c['prompt']} {c['model']}{' ' + c['effort'] if c.get('effort') else ''}: in {c['tokens_in'] or 0:,}, "
            f"cache read {c['cache_read_tokens'] or 0:,}, cache write {c['cache_write_tokens'] or 0:,}, out "
            f"{c['tokens_out'] or 0:,}, ${(c['cost'] or 0):.4f}" for c in calls]


def _flag_said(f: dict) -> str:
    where = json.dumps((f.get("sentence") or "the whole text")[:90], ensure_ascii=False)
    return f"{f['check']} ({f['kind']}): {f['why']} on {where}"


def _rule_tally(rows: list[dict]) -> dict:
    """Per rule: in how many first drafts it was broken, and how many times in all."""
    tally: dict[str, dict] = {}
    for row in rows:
        seen = set()
        for f in row["flags"]:
            t = tally.setdefault(f["check"], {"drafts": 0, "times": 0})
            t["times"] += 1
            if f["check"] not in seen:
                t["drafts"] += 1
                seen.add(f["check"])
    return tally


def test0b_rows(scratch, items: list[dict], results: dict, material: dict, topics: dict, corpus, reader,
                pol: dict) -> list[dict]:
    """Each first draft of Test 0b held to what checks it: Python's checks (§7.1), the letter's two limits counted, and
    Jev's voice rules (§7.2), {item, arm, outcome, failure, text, flags, counts, voice}; nothing is mended."""
    rows = []
    for arm in WHOLE_ARMS:
        for it in items:
            rec = (results.get((arm, it["application_id"])) or {}).get(it["item"])
            if rec is None:
                continue
            reply = rec.get("reply") or {}
            body = reply.get("text") or "" if not rec.get("failure") else ""
            row = {"item": it["item"], "arm": arm, "outcome": reply.get("outcome") if not rec.get("failure") else None,
                   "failure": rec.get("failure"), "text": rec.get("text"), "flags": [], "counts": None, "voice": None,
                   "calls": rec.get("calls") or []}
            rows.append(row)
            if not body.strip():
                continue
            ctx = _context(it, material, topics, corpus, reader, reply, [])
            checked = writer.check(body, it["text"], ctx)
            runs = [{**r, "text": writer.plain(r["text"])} for r in checked["runs"]]
            row["flags"] = _flag_rows(checked["flags"], runs)
            if writer.wording_of(it["text"]) == writer.LETTER:
                counts = letter_counts(writer.plain(body), corpus)
                row["counts"] = counts
                if len(counts["tools"]) > LETTER_TOOLS:
                    row["flags"].append({"sentence": None, "check": "letter_tools", "kind": "counted",
                                         "why": f"names {len(counts['tools'])} tools, over {LETTER_TOOLS}"})
                if len(counts["figures"]) > LETTER_FIGURES:
                    row["flags"].append({"sentence": None, "check": "letter_figures", "kind": "counted",
                                         "why": f"gives {len(counts['figures'])} figures, over {LETTER_FIGURES}"})
            read = voice_flags(scratch, it, body, ctx, pol)
            row["flags"] += read["flags"]
            row["voice"] = {k: read[k] for k in ("sentences", "errors")}
    return rows


def report_0b(rows: list[dict], out: TextIO) -> dict:
    """§14, Test 0b: for each rule, how often the first draft broke it in each run."""
    tallies = {arm: _rule_tally([r for r in rows if r["arm"] == arm]) for arm in WHOLE_ARMS}
    drafted = {arm: sum(1 for r in rows if r["arm"] == arm and (r["text"] or "").strip()) for arm in WHOLE_ARMS}
    print(f"Test 0b, each rule broken in the first drafts: drafts with it and times in all, the prompt as printed "
          f"({drafted['full']} drafts) and with its lean blocks ({drafted['lean']} drafts)", file=out)
    for rule in sorted(set(tallies["full"]) | set(tallies["lean"])):
        f, l = (tallies[a].get(rule, {"drafts": 0, "times": 0}) for a in WHOLE_ARMS)
        print(f"  {rule}: full {f['drafts']} drafts, {f['times']} times; lean {l['drafts']} drafts, {l['times']} times",
              file=out)
    if not tallies["full"] and not tallies["lean"]:
        print("  no rule broken in either run", file=out)
    print("  the new blocks of jev_text.md: not read; Fable writes the file, and it has not landed", file=out)
    return tallies


def report_round(test: str, items: list[dict], results: dict, finals: dict, out: TextIO) -> dict:
    """§14, What the bench prints for Fable and the architect: each text's calls with their tokens and cost, its words,
    each flag and the rule that raised it, what the reader changed, how many sentences are his word for word, how many
    cite outside the plan's sources and how often those are flagged against the others (A3), the routing of A6's items,
    and same_point (A13). Returns the round's totals."""
    totals = {"texts": 0, "changed": 0, "his": 0, "sentences": 0, "outside": 0, "outside_flagged": 0, "others": 0,
              "others_flagged": 0, "lost": 0, "routing": {}}
    for column, by_item in results.items():
        for it in items:
            entry = by_item.get(it["item"])
            if entry is None:
                continue
            rec, read = entry["write"], entry.get("read") or {}
            reply = rec.get("reply") or {}
            outcome = reply.get("outcome") if not rec.get("failure") else None
            head = (f"{it['item']} {it['company']}, {it['text']['kind']} "
                    f"({json.dumps(it['text']['label'][:70], ensure_ascii=False)})" + (f", {column}" if column != "writer" else ""))
            print(f"{head}: outcome {outcome or 'none'}" + (f"; pass 1 failed, {rec['failure']['reason']}"
                                                            if rec.get("failure") else ""), file=out)
            for label, r in (("pass 1", rec), ("the redraft", (entry.get("redo") or {}).get("write") or {})):
                for d in r.get("dropped_ids") or []:     # a plan list's unknown id, dropped (issue 1314)
                    print(f"  {label} dropped {d['id']!r} from {d['list']}: {d['reason']}", file=out)
            if writer.wording_of(it["text"]) == writer.LETTER:    # the letter's questions for him (issue 1275)
                asks = for_him(reply)
                print(f"  for him: {len(asks) or 'no'} question{'' if len(asks) == 1 else 's'}", file=out)
                for q in asks:
                    print(f"    {for_him_said(q)}", file=out)
            if entry.get("path") == writer.FIRST_DRAFT:   # policy.letter_review off (issue 1324)
                print("  path: the first draft, policy.letter_review off: no review, no redraft, no mend", file=out)
            if entry.get("note"):                     # --answers: what he answered, sent as {note} (issue 1275)
                print(f"  his answer, sent as the note: {json.dumps(entry['note'], ensure_ascii=False)}", file=out)
            if it["item"] in ROUTING:
                totals["routing"][f"{it['item']}{'/' + column if column != 'writer' else ''}"] = outcome
                print(f"  routing (A6): {outcome or 'none'}; the design expects {ROUTING[it['item']]}", file=out)
            print("  calls:", file=out)
            for line in _call_lines(entry.get("calls") or []):
                print(line, file=out)
            if (r := read.get("reply")) is not None:
                print(f"  the reviewer, on the draft: says {r.get('says')}; answers {r.get('answers')}", file=out)
                for line in note_lines(read.get("notes") or [], indent="    "):
                    print(line, file=out)
            elif read.get("failure"):
                print(f"  the reviewer: not read, {read['failure']['reason']}", file=out)
            if redo := entry.get("redo"):
                totals["changed"] += 1
                again = (redo.get("read") or {})
                print(f"  redo: {redo['line']}; the redraft "
                      + ("was reviewed again" if again.get("reply") is not None else "kept the first draft"), file=out)
                if again.get("reply") is not None:
                    for line in note_lines(again.get("notes") or [], indent="    "):
                        print(line, file=out)
            if entry.get("failure"):                   # a version lost after pass 1, shown with its reason (issue 1272)
                totals["lost"] += 1
                print(f"  {entry.get('final') or 'the version'}: {lost_said(entry['failure'])}", file=out)
            for name in entry["versions"]:
                v = finals[(column, it["item"], name)]
                totals["texts"] += 1
                totals["his"] += len(v["his"])
                totals["sentences"] += v["sentences"]
                o = v["outside"]
                totals["outside"] += o["sentences"]
                totals["outside_flagged"] += o["flagged"]
                totals["others"] += o["others"]
                totals["others_flagged"] += o["others_flagged"]
                share = ""
                if "share" in v:
                    k = v["share"]["kinds"]
                    share = (f"; share: who {k['who']['share']}%, story {k['story']['share']}%, why {k['why']['share']}%, "
                             f"tie {k['tie']['share']}%, brings {k['brings']['share']}%, other {k['other']['share']}%")
                print(f"  {name}: {v['words']} words, {len(v['his'])} of {v['sentences']} sentences his word for word, "
                      f"{o['sentences']} citing outside the plan; {v['mend']['passes']} mend passes{share}", file=out)
                for label, rows in (("code checks on the draft", v["checks"]["draft"]),
                                    ("code checks after the mends", v["checks"]["mended"]),
                                    ("the reviewer's notes left", v["notes_left"])):
                    print(f"    {label}: {'none' if not rows else ''}".rstrip(), file=out)
                    for f in rows:
                        print(f"      {_flag_said(f)}", file=out)
    rate = lambda a, b: f"{a} of {b}" if b else "none"   # noqa: E731
    print(f"{test}: {totals['texts']} texts; {totals['lost']} lost; the reviewer asked {totals['changed']} redrafts; "
          f"{totals['his']} of "
          f"{totals['sentences']} sentences his word for word; sentences citing outside the plan's sources (A3): "
          f"{totals['outside']}, flagged {rate(totals['outside_flagged'], totals['outside'])}, the others flagged "
          f"{rate(totals['others_flagged'], totals['others'])}", file=out)
    print(f"  {SAME_POINT}", file=out)
    return totals


# ---- his answers (issue 1275)

ANSWERS_PAGE = "answers.json"                        # the rerun's page: each letter's questions, his answer, before and after


def answers_plan(file: str | Path, saved: str | None, root: Path) -> tuple[dict | None, str | None]:
    """--answers: his answers file read against the saved run it answers (issue 1275). The file is a YAML map from an
    item, or `<item>/<column>` for one column of it, to his answer; an item with no answer, empty or null, is not rerun.
    The saved run is out/bench/<saved>/, or with no --from the folder the file is in. Only a round is rerun, 5a, 5b or
    5c, each answered item in every column the saved run wrote it in unless its key names one. Returns ({folder, run,
    record, reruns {(column, item): answer}}, None), or (None, why it refuses)."""
    from jobagent.yamlio import load_yaml
    file = Path(file)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as e:
        return None, f"--answers {file} can't be read: {e}"
    try:
        given = load_yaml(text)
    except Exception as e:                           # yaml.YAMLError, a file that is not YAML
        return None, f"--answers {file} does not parse: {type(e).__name__}"
    if not isinstance(given, dict) or not all(isinstance(k, str) and (v is None or isinstance(v, str))
                                              for k, v in given.items()):
        return None, f"--answers {file} is not a map from an item to his answer's text"
    folder = root / saved if saved else file.resolve().parent
    try:
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        record = json.loads((folder / "whole.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, f"no saved bench-whole run in {folder}: name it with --from <label>"
    if run.get("kind") != "whole" or run.get("test") not in ("5a", "5b", "5c") or "items" not in record:
        return None, f"{folder} is not a saved round of bench-whole, 5a, 5b or 5c: only a round's letters are rerun"
    reruns, refused = {}, []
    for key, answer in given.items():
        if not (answer or "").strip():
            continue
        item, _, column = key.partition("/")
        held = [c for c, by in record["items"].items() if item in by]
        if column and column not in held:
            refused.append(f"{key}: the saved run wrote no {item} in a column {column}" + (
                f" (its columns: {', '.join(held)})" if held else ""))
        elif not held:
            refused.append(f"{key}: no item {item} in the saved run")
        for c in [column] if column else held:
            if c in held:
                reruns[(c, item)] = answer.strip()
    if refused:
        return None, "; ".join(refused)
    return {"folder": folder, "run": run, "record": record, "reruns": reruns}, None


def answers_page(test: str, items: list[dict], by_column: dict, finals: dict, plan: dict) -> dict:
    """The rerun's page, read by him, not blind: for each letter rerun, in each column, the questions the saved draft
    asked, his answer, the saved draft as it ended, and the rewrite's versions with the questions it asks now."""
    saved, out = plan["record"], []
    for (column, item), answer in plan["reruns"].items():
        it = next(i for i in items if i["item"] == item)
        before = saved["items"][column][item]
        was = saved.get("finals", {}).get(f"{column}/{item}/{before.get('final')}") or {}
        entry = by_column.get(column, {}).get(item)
        versions = {} if entry is None else {
            name: {k: v[k] for k in ("text", "words", "his", "sentences", "flags", "long", "share", "for_him") if k in v}
            for name in entry["versions"] for v in [finals[(column, item, name)]]}
        lost = lost_said(entry["failure"]) if entry and entry.get("failure") else None
        out.append({"item": item, "column": column, "company": it["company"], "title": it["title"],
                    "question": it["text"]["label"], "asked": for_him((before.get("write") or {}).get("reply")),
                    "answer": answer, "before": was.get("text"), "final": entry.get("final") if entry else None,
                    "after": versions, "lost": lost,
                    "outcome": (((entry or {}).get("write") or {}).get("reply") or {}).get("outcome")})
    return {"round": test, "from": plan["folder"].name, "items": out}


# ---- the command

def _set_hashes(name: str, prompts) -> dict:
    """Each prompt's hash as the set sends it (§3): the kept file's for Dec 12, the live one's for the current."""
    with llm.prompt_files(prompt_set_files(name)):
        return {p: llm.variant_hash(llm.load(p)[0], None) for p in prompts}


@keeps_replies
def _bench_whole(*, path: str | Path, test: str | None, label: str | None = None, go: bool = False,
                cap: float | None = None, batch: bool = False, chosen: dict[str, int] | None = None,
                root: str | Path = BENCH_DIR, out: TextIO, first_run_all: bool = False, seed: int | None = None, api=None,
                sleep=time.sleep, prompts: str | None = None, only: tuple[str, ...] = (), writers: tuple[str, ...] = (),
                answers: str | Path | None = None, saved: str | None = None, resume: str | None = None,
                choice_only: bool = False, topics_path: str | Path | None = None, from_5d: str | None = None,
                from_5e: str | None = None, baseline: bool = False, _plan: dict | None = None,
                _resumed: dict | None = None, _gate: dict | None = None) -> int:
    """cli bench-whole (issue 1168; docs/writer/DESIGN.md §14, Test 0b, rounds 5a and 5b; round 5c, issue 1294;
    §2.6, The whole-text writer):
    one test on a sqlite3 .backup copy. The estimate prints first, from the llm_call history of each prompt or its
    nearest (WHOLE_NEAREST), at the batch price with `batch`; without `go` it stops there and sends nothing. With `go`
    it runs only under `cap`: refused without one, refused when the expected cost is above it or past the day's room, and
    no call or batch starts that could take the run's spend past it. Test 0b prints, rule by rule, how often the first
    drafts broke it in each run; a round prints what §14 names for Fable and the architect and writes its blind page,
    round-<test>.json, and its key apart, round-<test>-key.json; every record goes to whole.json, run.json beside them
    and the calls' rows in scratch.db under out/bench/<label>/. While a prompt it sends has never answered, the run takes
    the first form alone unless `first_run_all` (issue 890). `prompts` (issues 1213, 1233 and 1273), dec13, dec15 or
    current, is the one set of prompts the run sends; with none, Test 0b sends the current ones and a round writes a
    column of dec15's and of the current, so he reads the same items by the prompts that stood until Dec 15 and by
    Fable's of Dec 15, blind. The reviewer is the live read_text.md on the outside model in every column. Every letter's
    questions for him, its plan's `for_him`, are in its records, its page and the report beside the draft (issue 1275).
    `answers`, his answers file (`answers_plan`), reruns each answered letter of the saved round `saved` once, in its
    column's writer and prompt set, with his answer as the writer's {note}, then the reviewer, the checks and the mends as
    the round ran them;
    the estimate and the cap hold as for every run, and its page, answers.json, shows each letter's questions, his answer,
    the saved draft and the rewrite. Each item's steps are kept as they answer in items/<column>/<item>.json, the first
    item that breaks stops the run, and `resume`, a run's label, continues that run in its folder from each item's first
    unfinished step, the steps kept never sent again (issue 1297, `resume_plan`). Robin runs it; tests replay
    recordings."""
    if resume is not None and _resumed is None:      # --resume (issue 1297): the saved run's own test, sets and items
        got, refused = resume_plan(resume, Path(root), test=test, label_given=label, answers=answers)
        if refused:
            print(f"{refused}; nothing read or sent", file=out)
            return 1
        run_ = got["run"]
        if run_["test"] == "5f":                     # round 5f (issue 1350): --only and --item add what stage 1 left
            return _bench_5f(path=path, label=resume, go=go, cap=cap, chosen={**(run_.get("chosen") or {}),
                                                                              **(chosen or {})},
                             root=Path(root), out=out, first_run_all=True, seed=seed, only=only,
                             topics_path=(run_.get("topics") or {}).get("given"), from_5d=run_.get("from_5d"),
                             from_5e=run_.get("from_5e"), baseline=bool(run_.get("baseline") or baseline),
                             batch=bool(batch or run_.get("batch")), api=api, sleep=sleep,   # in batch (issue 1385)
                             _resumed=got, _gate=_gate)
        kept = dict(WHOLE_WRITERS)
        if run_["test"] == "5b":
            WHOLE_WRITERS.clear()
            WHOLE_WRITERS.update(run_.get("writers") or kept)
        sets_ = tuple(run_.get("prompt_sets") or ("current",))
        try:
            return _bench_whole(path=path, test=run_["test"], label=resume, go=go, cap=cap, batch=batch,
                               chosen={**(run_.get("chosen") or {}), **(chosen or {})}, root=root, out=out,
                               first_run_all=True, seed=seed, api=api, sleep=sleep,
                               prompts=sets_[0] if len(sets_) == 1 and run_["test"] not in ("5d", "5e") else None,
                               only=tuple(run_.get("items") or ()), choice_only=bool(run_.get("choice_only")),
                               answers=got["answers"], saved=run_.get("from") if run_["test"] == "5e" else None,
                               _plan=got["plan"], _resumed=got, _gate=_gate)
        finally:
            WHOLE_WRITERS.clear()
            WHOLE_WRITERS.update(kept)
    if answers is not None and _plan is None:        # --answers (issue 1275): the saved round's test, sets and writers
        plan, refused = answers_plan(answers, saved, Path(root))
        if refused:
            print(f"{refused}; nothing read or sent", file=out)
            return 1
        run_ = plan["run"]
        if test is not None and test != run_["test"]:
            print(f"--test {test}, but the saved run {plan['folder'].name} is round {run_['test']}; nothing read or sent",
                  file=out)
            return 1
        if not plan["reruns"]:
            print(f"{answers} answers no item; nothing read or sent", file=out)
            return 0
        sets = tuple(run_.get("prompt_sets") or ("current",))
        if not (len(sets) == 1 and sets[0] in WHOLE_PROMPT_SETS) and sets != whole_sets(run_["test"], None):
            print(f"the saved run's prompt sets, {', '.join(sets)}, are not this code's; nothing read or sent", file=out)
            return 1
        kept = dict(WHOLE_WRITERS)
        if run_["test"] == "5b":
            WHOLE_WRITERS.clear()
            WHOLE_WRITERS.update(run_.get("writers") or kept)
        try:
            return _bench_whole(path=path, test=run_["test"], label=label, go=go, cap=cap, batch=batch, chosen=chosen,
                               root=root, out=out, first_run_all=first_run_all, seed=seed, api=api, sleep=sleep,
                               prompts=sets[0] if len(sets) == 1 else None,
                               only=tuple(dict.fromkeys(i for _, i in plan["reruns"])), answers=answers, _plan=plan,
                               _gate=_gate)
        finally:
            WHOLE_WRITERS.clear()
            WHOLE_WRITERS.update(kept)
    if test is None:
        print("--test names the test to run, unless --answers reruns a saved round or --resume continues a run", file=out)
        return 1
    if choice_only and test != "5d":
        print("--choice-only runs with --test 5d alone; nothing read or sent", file=out)
        return 1
    if test != "5f" and (topics_path or from_5d or from_5e or baseline):
        print("--topics, --from-5d, --from-5e and --baseline run with --test 5f alone; nothing read or sent", file=out)
        return 1
    if test == "5f":                                 # the reframed stories test (issue 1350): its own column and checks
        if prompts or writers or answers or saved:
            print("round 5f runs its own column: --prompts, --writers, --answers and --from are not for it; nothing read "
                  "or sent", file=out)
            return 1
        return _bench_5f(path=path, label=label, go=go, cap=cap, chosen=chosen, root=root, out=out,
                         first_run_all=first_run_all, seed=seed, only=only, topics_path=topics_path, from_5d=from_5d,
                         from_5e=from_5e, baseline=baseline, batch=batch, api=api, sleep=sleep, _resumed=_resumed,
                         _gate=_gate)
    if only and (unknown := sorted(set(only) - {r[0] for r in (rows_5d(choice_only) if test == "5d"
                                                                  else whole_rows(test))})):
        print(f"--only names {', '.join(unknown)}, not items of round {test}; nothing read or sent", file=out)
        return 1
    if test == "5d":                                 # the three-way blind test (issue 1329): its own columns and lines
        if batch or prompts or writers or answers:
            print("round 5d runs its own three columns, at once: --batch, --prompts, --writers and --answers are not "
                  "for it; nothing read or sent", file=out)
            return 1
        return _bench_5d(path=path, label=label, go=go, cap=cap, chosen=chosen, root=root, out=out,
                         first_run_all=first_run_all, seed=seed, choice_only=choice_only, only=only,
                         _resumed=_resumed, _gate=_gate)
    if test == "5e":                                 # A2 and B with the fact check and the reading note (issue 1342)
        if batch or prompts or writers or answers:
            print("round 5e runs its own two columns, at once: --batch, --prompts, --writers and --answers are not "
                  "for it; nothing read or sent", file=out)
            return 1
        return _bench_5e(path=path, label=label, go=go, cap=cap, chosen=chosen, root=root, out=out,
                         first_run_all=first_run_all, seed=seed, saved=saved, only=only, _resumed=_resumed,
                         _gate=_gate)
    if writers:                                      # --writers (Dec 13): round 5b's writers of pass 1 named, the rest left out
        if test != "5b" or (bad := sorted(set(writers) - set(WHOLE_WRITERS))):
            print(f"--writers takes {', '.join(WHOLE_WRITERS)} with --test 5b; nothing read or sent", file=out)
            return 1
        kept = dict(WHOLE_WRITERS)
        WHOLE_WRITERS.clear()
        WHOLE_WRITERS.update({k: kept[k] for k in kept if k in writers})
        try:
            return _bench_whole(path=path, test=test, label=label, go=go, cap=cap, batch=batch, chosen=chosen, root=root,
                               out=out, first_run_all=first_run_all, seed=seed, api=api, sleep=sleep, prompts=prompts,
                               only=only, _gate=_gate)
        finally:
            WHOLE_WRITERS.clear()
            WHOLE_WRITERS.update(kept)
    from jobagent import refresh
    from jobagent import topics as topics_file
    from jobagent.agents import tailor
    root, pol = Path(root), llm.policy()
    if test not in WHOLE_TESTS:
        print(f"no test {test}: the tests are {', '.join(WHOLE_TESTS)}", file=out)
        return 1
    label = label or f"whole-{test}{'-answers' if _plan else ''}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if prompts is not None and prompts not in WHOLE_PROMPT_SETS:
        print(f"no prompts {prompts}: the sets are {', '.join(WHOLE_PROMPT_SETS)}", file=out)
        return 1
    sets = whole_sets(test, prompts)
    prompts = (writer.WRITE_PROMPT,) if test == "0b" else WHOLE_PROMPTS
    if missing := llm.writer_entry_errors(pol, prompts):
        print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (DESIGN.md §18); nothing "
              "read or sent", file=out)
        return 1
    pairs = [(pol["models"][p], pol["effort"][p]) for p in prompts if p not in llm.OUTSIDE_PROMPTS]
    pairs += [(pol["models"][llm.REVIEW_LINE], None)] if writer.READ_PROMPT in prompts else []   # the reviewer (issue 1273)
    pairs += [(m, pol["effort"][writer.WRITE_PROMPT]) for m in WHOLE_WRITERS.values()] if test == "5b" else []
    if refused := _refusal(pol, label, root, pairs, path, existing=_resumed is not None):
        print(refused, file=out)
        return 1
    try:                                             # Jev reads his voice rules on every text checked (§7.2)
        llm.price(pol, llm.JEV_MODEL)
    except Exception as e:
        print(f"{e}: Jev reads his voice rules on each text; nothing read or sent", file=out)
        return 1
    if refused := _gateway_refusal():
        print(f"{refused}: Jev reads his voice rules on each text", file=out)
        return 1
    try:
        topics = topics_file.load()
    except (OSError, ValueError) as e:
        print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
        return 1
    material = writer.material(mindset.load_ledger(), topics)
    rows = whole_rows(test)
    if only:                                         # --only (Dec 13): the round's items named, in its order
        rows = tuple(r for r in rows if r[0] in only)
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        items, refused_rows = whole_items(src, rows, chosen)
        if refused_rows:
            print("refused, nothing sent:", file=out)
            for line in refused_rows:
                print(f"  {line}", file=out)
            return 1
        if _plan and (not_letters := [it["item"] for it in items if writer.wording_of(it["text"]) != writer.LETTER]):
            print(f"refused, nothing sent: {', '.join(not_letters)} {'is' if len(not_letters) == 1 else 'are'} not a "
                  "letter; only a letter asks him questions and is rerun with his answer", file=out)
            return 1
        items, first = first_run(items, prompts, path=path, root=root, everything=first_run_all, out=out, unit="form",
                                 name=lambda it: ", ".join(x["item"] for x in items if x["application_id"] == it["application_id"])
                                 + f" ({it['company']})", key=lambda it: it["application_id"])
        forms = None
        if _plan:                                    # each answered letter alone, its answer its note, once a column
            by_name = {it["item"]: it for it in items}
            forms = [(column, [{**by_name[item], "note": answer}]) for (column, item), answer in _plan["reruns"].items()
                     if item in by_name]
        broken: list[str] = []
        seen = whole_history(src, records=records_of(root), broken=broken)
        units = _units(test, items, sets) if forms is None else [(g[0], c) for c, g in forms]
        kept_steps = None
        if _resumed is not None:                     # only the steps not kept are estimated, and run (issue 1297)
            units, kept_steps = resume_units(_resumed["records"], units, len(_columns(test, sets)) > 1, out)
            if not units:
                print(f"bench-whole --resume {label}: every item is clean; nothing to run, nothing sent", file=out)
                return 0
        guess = estimate_whole(test, items, pol, material, seen, batch=batch, sets=sets, units=units, kept=kept_steps)
        no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects to spend", bound="about")
    finally:
        src.close()
    e, w = guess["expected"], guess["worst"]
    what = {"0b": "Test 0b, pass 1 twice (the prompt as printed, and lean)", "5a": "round 5a, every pass",
            "5b": "round 5b, every pass, pass 1 by Sonnet and by Opus",
            "5c": "round 5c, five new companies' cover letters, every pass"}[test]
    if forms is not None:
        what = (f"round {test}'s letters of {_plan['folder'].name} rewritten with his answers, every pass, "
                f"{len(forms)} letter{'' if len(forms) == 1 else 's'} ({', '.join(f'{i} {c}' for c, i in _plan['reruns'])})")
    batched = "; at the batch price, through the bench's own batches" if batch else ""
    batched = f"; the prompts of {' and '.join(sets)}{batched}"
    if _resumed is not None:
        what = f"{what}, resumed: {len(units)} of its texts to finish"
    print(f"bench-whole {label}: {what} on {len(items)} items ({', '.join(it['item'] for it in items)}){batched}", file=out)
    for p in prompts:
        s, most = seen.get(p), llm.knob(pol, "max_tokens", p)
        held = f", held to its max_tokens, {most:,}" if s is not None and s["tokens_out"] > most else ""
        if s is None:
            print(f"  {p}: no llm_call history for it or its nearest prompts ({', '.join(WHOLE_NEAREST[p][1:])}), nor "
                  f"any in the bench's records: each reply is taken at its max_tokens, {most:,}", file=out)
        elif s.get("source", "llm_call") != "llm_call":
            print(f"  {history_line(p, s)}{held}", file=out)
        elif s["prompt"] == p:
            print(f"  {p}: about {s['tokens_out']:,.0f} tokens a reply, the mean of its last {s['calls']} calls{held}",
                  file=out)
        else:
            print(f"  {p}: about {s['tokens_out']:,.0f} tokens a reply, the mean of the last {s['calls']} calls of "
                  f"{s['prompt']}, the nearest prompt with history ({p} has none){held}", file=out)
    print_broken(broken, out)
    print(f"  about {e['calls']:,.1f} Claude calls and {e['output']:,.0f} output tokens, Jev's voice rules beside them, "
          f"about ${e['dollars']:.2f}; at most {w['calls']:,.0f} calls, {w['output']:,.0f} output, ${at_most(guess):.2f} "
          "(every call asked twice, two mends on two versions, every reply at its max_tokens, nothing cached); the name "
          "reader's calls are not counted, and the cap holds them too", file=out)
    print_first(first, out)
    if not go:
        print("nothing sent: run again with --go --cap <dollars> to spend it", file=out)
        return 0
    if cap is None:
        print("refused: --go runs only with --cap <dollars>; nothing sent", file=out)
        return 1
    if e["dollars"] > cap:
        print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    if no_room:
        print(f"refused: {no_room}. Nothing sent.", file=out)
        return 1
    fingerprint = _sig(items)                        # what the run reads of its items: a rehearsal holds for these (issue 1300)
    rehearsal = llm.REHEARSAL if isinstance(llm.REHEARSAL, Rehearsal) else None
    if rehearsal is not None:
        rehearsal.fingerprint = fingerprint
        rehearsal.estimate = {"expected": e["dollars"], "at_most": at_most(guess), "cap": cap}
    if _gate is not None and (refused := rehearsal_refusal(root, _gate, fingerprint)):
        print(refused, file=out)
        return 1
    if rehearsal is not None:                        # the cap checked as above, the built replies no spend (issue 1320)
        print(f"  --cap ${cap:.2f}: checked as --go checks it at its start, the expected ${e['dollars']:.2f} against it; "
              f"the paid run stops a call that could take its spend past it, and the rehearsal's built replies count "
              f"nothing toward it", file=out)
    else:
        print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
    folder = root / label
    steps_saved, spent_before = {}, 0.0
    if _resumed is not None:                         # the same folder, its records and scratch.db read on (issue 1297)
        run, steps_saved = _resumed["run"], _resumed["records"]
        _drop_records(folder, _resumed.get("dropped") or [])
        seed = _resumed["seed"] if seed is None else seed
        run.pop("stopped", None)
        run.setdefault("resumes", []).append({
            "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "batch": batch,
            "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap},
            "texts": [f"{c}/{it['item']}" for it, c in units], "spent_before": run.get("spent", 0)})
    else:
        folder.mkdir(parents=True)
        seed = random.SystemRandom().randrange(2 ** 32) if seed is None else seed
        run = {"kind": "whole", "test": test, "label": label, "source": str(path), "source_user_version": version,
               "batch": batch, "models": {p: pol["models"][p] for p in prompts},
               "efforts": {p: pol["effort"][p] for p in prompts},
               "writers": dict(WHOLE_WRITERS) if test == "5b" else None,
               "prompt_hashes": {p: llm.variant_hash(llm.load(p)[0], None) for p in prompts}, "prompt_sets": list(sets),
               "prompt_set_hashes": {s: _set_hashes(s, prompts) for s in sets},
               "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "seen": seen},
               "items": [it["item"] for it in items], "first_run": first, "chosen": dict(chosen or {})}
        if _plan:
            run["answers"] = {"from": _plan["folder"].name, "file": str(answers),
                              "reruns": [{"item": i, "column": c, "answer": a} for (c, i), a in _plan["reruns"].items()]}
    scratch = scratch_db(folder)
    llm.connection_failures, llm.rate_limited = 0, False
    stop = None
    try:
        db.migrate(scratch)
        if _resumed is None:
            run["created_at"] = db.now(scratch)
        spent_before = _run_spent(scratch)           # a resume's cap is on what it spends itself
        _write_run(folder, run)
        corpus, reader = tailor.Corpus(), tailor.names_reader(scratch, None)
        steps = Steps(folder, scratch, steps_saved, out, named=len(_columns(test, sets)) > 1)
        run_cap = math.inf if rehearsal is not None else spent_before + cap   # a rehearsal spends nothing (issue 1320)
        with llm.overlaid({llm.SPEND_CAP: run_cap}):
            results, stop = _run_passes(test, items, scratch, material, topics, corpus, reader, pol,
                                        cap=run_cap, batch=batch, api=api, sleep=sleep, out=out, sets=sets,
                                        forms=forms, steps=steps)
            if stop is None:
                reasons = [_entry_reason(r) for g in results.values() for r in g.values()]
                stop = next((s for s in map(_stop_reason, reasons) if s), None)
            stop = stop or (steps.broken[0] if steps.broken else None)
            if test == "0b":
                rows_0b = []
                for (arm, app), got in results.items():
                    for name, rec in got.items():
                        rows = steps.finals(arm, name, _sig(rec), lambda arm=arm, app=app, name=name, rec=rec: {
                            "rows": test0b_rows(scratch, [it for it in items if it["item"] == name],
                                                {(arm, app): {name: rec}}, material, topics, corpus, reader, pol)})
                        rows_0b += rows["rows"]
                order = {(a, it["item"]): n for n, (a, it) in enumerate((a, it) for a in WHOLE_ARMS for it in items)}
                rows_0b.sort(key=lambda r: order.get((r["arm"], r["item"]), len(order)))
                for row in rows_0b:
                    row["calls"] = _calls_of(scratch, row["calls"])
                (folder / "whole.json").write_text(json.dumps({"test": test, "rows": rows_0b}, ensure_ascii=False,
                                                              indent=1) + "\n", encoding="utf-8")
                run["tally"] = report_0b(rows_0b, out)
            else:
                by_column: dict[str, dict] = {}
                finals: dict = {}
                for (column, _), forms_done in results.items():
                    by_column.setdefault(column, {}).update(forms_done)
                for column, forms_done in by_column.items():
                    for it in items:
                        entry = forms_done.get(it["item"])
                        if entry is None:
                            continue
                        redo = entry.get("redo") or {}
                        ids = [*(entry["write"].get("calls") or []), *((entry.get("read") or {}).get("calls") or []),
                               *((redo.get("write") or {}).get("calls") or []), *((redo.get("read") or {}).get("calls") or [])]
                        others = [{"key": o["text"]["key"], "text": t} for o in items
                                  if o["application_id"] == it["application_id"] and o is not it
                                  and (t := _final_text(forms_done.get(o["item"])))]
                        ctx = _context(it, material, topics, corpus, reader, entry["write"].get("reply"), others)
                        for v in entry["versions"].values():
                            ids += v["mend"]["calls"] + list((v.get("last_read") or {}).get("calls") or [])
                        made = steps.finals(column, it["item"], _sig(entry["versions"], entry["write"].get("reply"),
                                                                     others),
                                            lambda it=it, entry=entry, ctx=ctx: {
                                                name: _version(scratch, it, v, entry["write"].get("reply") or {}, ctx,
                                                               pol, voice=True)
                                                for name, v in entry["versions"].items()})
                        for name, v in made.items():
                            finals[(column, it["item"], name)] = v
                        entry["calls"] = _calls_of(scratch, ids)
                if _plan:                            # his answers: read by him beside the saved draft, not blind
                    (folder / ANSWERS_PAGE).write_text(json.dumps(answers_page(test, items, by_column, finals, _plan),
                                                                  ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                else:
                    page, key = blind_round(test, items, by_column, finals, random.Random(seed))
                    (folder / f"round-{test}.json").write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n",
                                                              encoding="utf-8")
                    (folder / f"round-{test}-key.json").write_text(json.dumps({**key, "seed": seed}, ensure_ascii=False,
                                                                              indent=1) + "\n", encoding="utf-8")
                record = {"test": test, "items": {c: f for c, f in by_column.items()},
                          "finals": {f"{c}/{i}/{n}": v for (c, i, n), v in finals.items()}}
                (folder / "whole.json").write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str) + "\n",
                                                   encoding="utf-8")
                run["totals"] = report_round(test, items, by_column, finals, out)
        run["spent"] = _run_spent(scratch)
        run["seed"] = seed
        if stop:
            run["stopped"] = stop
            print(f"stopped: {stop}; spent ${run['spent'] - spent_before:.2f}; what ran is in {folder}"
                  + (f"; continue it with --resume {label}" if steps.broken else ""), file=out)
    finally:
        scratch.close()
        _write_run(folder, run, final=True)
    print(f"spent ${run.get('spent', 0) - spent_before:.2f}. The records: {folder}", file=out)
    return 1 if stop else 0


# ---------------------------------------------------------------- round 5d: the writer's three-way blind test (issue 1329)
#
# docs/writer/dec17/ (SPLIT.md, TEST.md, TEST-ADDITION.md, REVIEW.md; Robin, Dec 16 and 17): the same five cover letters
# written three ways, first drafts only, as policy.letter_review off keeps them: column A, the live write_text.md; A2,
# write_text_onecall.md, the new wording in one call; B, select_text.md's choice and then write_text_split.md. Every
# writing, choice and revise call with thinking adaptive at effort high and 16,000 max_tokens, laid over write_text's lines
# for the run, never in live settings. After each first draft, the new review: read_letter.md on the outside model reads
# the posting and the letter once, and where it left a comment, or the letter is over the form's stated limit,
# revise_letter.md runs once, Python keeping the draft when the revision fails a check. The page shows the first drafts
# under neutral labels, then each changed letter beside its draft as a blind pair, then the comments; the key is apart.
# --choice-only runs select_text.md alone on round 5d's five and round 5c's five (TEST.md, Step 0).

ROUND5D = (                                          # the item, the company as sent, its name in the copy, the title, the label
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", LETTER_LABEL),
)
ROUND5D_APPS = {"d01": 316, "d02": 312, "d03": 248, "d04": 244, "d05": 245}   # the issue's applications (Dec 17, 2:05 AM)
COLUMNS_5D = {"A": writer.WRITE_PROMPT, "A2": writer.ONECALL_PROMPT, "B": writer.SPLIT_PROMPT}
CHOICE_COLUMN = "choice"                             # --choice-only's records, items/choice/<item>.json
PROMPTS_5D = (writer.WRITE_PROMPT, writer.ONECALL_PROMPT, writer.SELECT_PROMPT, writer.SPLIT_PROMPT,
              writer.READ_LETTER_PROMPT, writer.REVISE_PROMPT)
THINKING_5D = {"thinking": {writer.WRITE_PROMPT: "adaptive"}, "effort": {writer.WRITE_PROMPT: "high"},
               "max_tokens": {writer.WRITE_PROMPT: 16_000}}   # the run's own lines; the new prompts run on write_text's
THINKING_OUT = 4_000                                 # an expected call's thinking tokens, where its history did not think
LETTER_TOKENS = 450                                  # a letter of about 260 words with its brackets, sent to the reader and the revise
LABELS_5D = ("X", "Y", "Z")                          # the page's neutral names for a role's three letters
SIDES = ("left", "right")
CHOICE_FILE = "choices.json"


def rows_5d(choice_only: bool) -> tuple:
    """Round 5d's rows, and with --choice-only round 5c's five after them (TEST.md, Step 0: ten postings)."""
    return ROUND5D + ROUND5C if choice_only else ROUND5D


def units_5d(items: list[dict], choice_only: bool) -> list[tuple[dict, str]]:
    """(item, column) of every letter round 5d writes, a column's five together; --choice-only, one choice an item."""
    if choice_only:
        return [(it, CHOICE_COLUMN) for it in items]
    return [(it, column) for column in COLUMNS_5D for it in items]


def estimate_5d(items: list[dict], pol: dict, material: dict, seen: dict, *, units: list[tuple[dict, str]],
                kept: dict | None = None, choice_only: bool = False, batch: bool = False) -> dict:
    """What round 5d costs, laid over by THINKING_5D (§13's arithmetic, as estimate_whole): expected, each Claude call
    once and a tenth more for a reply asked again, its output the history's mean of write_text (whole_history: the
    copy's llm_call, else the bench's records), THINKING_OUT more only where those calls did not think, never past its
    max_tokens; the material block written to the cache once for each block and read after; the reader
    once a letter on the outside model, nothing cached; the revise once a letter; Jev's voice rules on both versions.
    At most: the choice and the writer asked twice (rule 8), the revise once, every reply at its max_tokens, nothing
    cached. `kept`, a resume's steps already answered, {(column, item): {step}}: none is counted again. With `batch`
    (round 5f's --batch, issue 1385), the Claude calls at BATCH_PRICE_FACTOR; the reader and Jev never batch."""
    kept = kept or {}
    factor = llm.BATCH_PRICE_FACTOR if batch else 1.0
    model, most = llm.knob(pol, "models", writer.WRITE_PROMPT), llm.knob(pol, "max_tokens", writer.WRITE_PROMPT)
    rates = llm.price(pol, model)
    ttl = (pol.get("cache_ttl") or {}).get(writer.WRITE_PROMPT)
    write_rate = llm.CACHE_1H_FACTOR * rates["input"] if ttl == "1h" else rates["cache_write"]
    entry = seen.get(writer.WRITE_PROMPT)
    out = min(((entry or {}).get("tokens_out") or most) + thinking_out(entry), most)
    jev = llm.price(pol, llm.JEV_MODEL)["input"]
    expected = worst = 0.0
    calls = {"expected": 0.0, "worst": 0.0}
    output = {"expected": 0.0, "worst": 0.0}
    written: set = set()

    def claude(prompt: str, fields: dict, wording: str | None, n_exp: float, n_worst: int, extra: int = 0):
        nonlocal expected, worst
        body = llm.load(prompt)[1]
        parts = llm.fill(llm.select_variant(body, wording) if llm.VARIANT.search(body) else body, fields)
        head, below = (_tokens(parts[0]), _tokens(parts[1]) + extra) if len(parts) == 2 else (0, _tokens(parts[0]) + extra)
        first = parts[0] not in written and head > 0
        written.add(parts[0])
        cached = head * (write_rate + (n_exp - 1) * rates["cache_read"]) if first else head * n_exp * rates["cache_read"]
        expected += factor * (cached + n_exp * below * rates["input"] + n_exp * out * rates["output"]) / 1_000_000
        worst += factor * n_worst * ((head + below) * rates["input"] + most * rates["output"]) / 1_000_000
        calls["expected"] += n_exp
        calls["worst"] += n_worst
        output["expected"] += n_exp * out
        output["worst"] += n_worst * most

    retry = 1 + WHOLE_RETRY_SHARE
    read_model = None if choice_only else llm.knob(pol, "models", llm.REVIEW_LINE)
    for it, column in units:
        done = kept.get((column, it["item"])) or set()
        posting = {"company": it["company"], "title": it["title"], "text": it["jd"]}
        wording = writer.wording_of(it["text"])
        if column in (CHOICE_COLUMN, "B") and "choice" not in done:
            claude(writer.SELECT_PROMPT, writer.select_fields(material=material, posting=posting, notes=it["notes"],
                                                              form=it["form"]), None, retry, writer.CALLS)
        if column == CHOICE_COLUMN:
            continue
        prompt = COLUMNS_5D[column]
        if "write" not in done:
            fields = writer.write_fields(it["text"], material=material, posting=posting, notes=it["notes"],
                                         form=it["form"], division=None, written=None, prompt=prompt, choice={})
            claude(prompt, fields, wording, retry, writer.CALLS, extra=LETTER_TOKENS if prompt == writer.SPLIT_PROMPT else 0)
        if "revise" not in done:
            claude(writer.REVISE_PROMPT, {**{k: material[k] for k in writer.FIELDS}, "company": it["company"],
                                          "title": it["title"], "posting": it["jd"], "notes": writer.notes_field(it["notes"]),
                                          "draft": "", "comments": "", "must": ""}, None, 1, 1, extra=2 * LETTER_TOKENS)
        if "letter_read" not in done:                # the reader on the outside model, nothing cached
            r_rates, r_most = llm.price(pol, read_model), llm.knob(pol, "max_tokens", llm.REVIEW_LINE)
            size = _tokens(llm.load(writer.READ_LETTER_PROMPT)[1] + it["jd"]) + LETTER_TOKENS
            r_out = min((seen.get(writer.READ_PROMPT) or {}).get("tokens_out") or r_most, r_most)
            expected += (size * r_rates["input"] + r_out * r_rates["output"]) / 1_000_000
            worst += (size * r_rates["input"] + r_most * r_rates["output"]) / 1_000_000
            calls["expected"] += 1
            calls["worst"] += 1
            output["expected"] += r_out
            output["worst"] += r_most
        expected += LETTER_SENTENCES * JEV_SENTENCE_TOKENS * jev * 1.5 / 1_000_000   # the draft's, and a revised one's
        worst += LETTER_SENTENCES * JEV_SENTENCE_TOKENS * jev * 2 * CHARS_PER_TOKEN / 1_000_000
    return {"expected": {"calls": calls["expected"], "output": output["expected"], "dollars": expected},
            "worst": {"calls": calls["worst"], "output": output["worst"], "dollars": worst}, "seen": seen, "batch": batch}


def _chose(record: dict) -> dict:
    """select's record, or StepBroke when its reply did not parse or keep its checks twice."""
    if record.get("failure"):
        raise StepBroke("choice", record["failure"], record)
    return record


def _write_5d(scratch, it: dict, material: dict, column: str, choice: dict | None) -> dict:
    """One letter in the column's writer (writer.write, its prompt), or {failure} for a call that failed."""
    try:
        return writer.write(scratch, it["text"], material=material, posting=_posting_of(it), notes=it["notes"],
                            form=it["form"], division=None, written=[], prompt=COLUMNS_5D[column], choice=choice)
    except llm.BenchPending:
        raise
    except Exception as e:                           # a failed call decides nothing (§3); the run reads its reason
        return {"failure": _failed(e), "reply": None, "calls": []}


def _posting_of(it: dict) -> dict:
    return {"company": it["company"], "title": it["title"], "text": it["jd"]}


def _plan_5d(entry: dict) -> dict:
    """What the checks and the page read as a letter's plan: its reply, over the choice for column B."""
    choice = (entry.get("choice") or {}).get("choice") or {}
    return {**{k: choice.get(k) for k in writer.CHOICE_KEYS if k in choice}, **((entry.get("write") or {}).get("reply") or {})}


def _letter_5d(scratch, it: dict, material: dict, topics: dict, corpus, reader, column: str, steps: Steps) -> dict:
    """One letter of round 5d: the choice for column B, the draft in the column's writer, its first draft through the
    code checks (`_first_draft`, as policy.letter_review off keeps it), the reader's one read, and the revise when the
    reader left a comment or the letter is over the form's stated limit, the revised letter through the same checks
    where it stands. Each step kept as it answers (issue 1297); the first that fails breaks the letter. {column, prompt,
    choice, write, read, revise, versions {draft, reviewed?}, parks, failure}."""
    name = it["item"]
    if (saved := steps.entry(column, name)) is not None:
        return saved
    steps.start(column, name)

    def step(key, run):
        if (got := steps.kept(column, name, key)) is not None:
            return got
        return steps.keep(column, name, key, run())

    entry = {"column": column, "prompt": COLUMNS_5D[column], "choice": None, "write": None, "read": None,
             "revise": None, "versions": {}, "parks": False, "failure": None}
    stage = "write"
    try:
        choice = None
        if column == "B":
            stage = "choice"
            entry["choice"] = step("choice", lambda: _chose(writer.select(
                scratch, material=material, posting=_posting_of(it), notes=it["notes"], form=it["form"])))
            choice = entry["choice"]["choice"]
        stage = "write"
        entry["write"] = step("write", lambda: _written("write", _write_5d(scratch, it, material, column, choice)))
        body = ((entry["write"].get("reply") or {}).get("text") or "").strip()
        ctx = _context(it, material, topics, corpus, reader, _plan_5d(entry), [])
        entry["versions"]["draft"] = _first_draft(it, body, ctx)
        stage = "letter_read"
        entry["read"] = step("letter_read", lambda: _reviewed("letter_read", writer.read_letter(
            scratch, body, company=it["company"], title=it["title"], posting=it["jd"])))
        stage = "revise"
        entry["revise"] = step("revise", lambda: writer.revise(
            scratch, body, entry["read"]["comments"], asked=it["text"], ctx=ctx, material=material,
            posting=_posting_of(it), notes=it["notes"]))
        if not entry["revise"]["kept"]:
            entry["versions"]["reviewed"] = _first_draft(it, entry["revise"]["body"], ctx)
        entry["parks"] = bool(entry["revise"]["parks"])
    except llm.BenchPending:
        raise
    except StepBroke as e:
        entry[{"choice": "choice", "write": "write", "letter_read": "read"}.get(e.step, e.step)] = \
            e.record or {"failure": e.failure, "reply": None, "calls": []}
        entry["failure"] = {**e.failure, "stage": STEP_NAMES.get(e.step, e.step)}
        steps.fail(column, name, e.step, e.failure)
        return entry
    except Exception as e:                           # a failed call: where the letter was lost, shown (issue 1272)
        entry["failure"] = {**_failed(e), "stage": STEP_NAMES.get(stage, stage)}
        steps.fail(column, name, stage, _failed(e))
        return entry
    steps.done(column, name, entry)
    return entry


def _choice_5d(scratch, it: dict, material: dict, steps: Steps) -> dict:
    """--choice-only: select_text.md on one item, kept as it answers; its record, or its failure."""
    name = it["item"]
    if (saved := steps.entry(CHOICE_COLUMN, name)) is not None:
        return saved
    steps.start(CHOICE_COLUMN, name)
    try:
        got = steps.kept(CHOICE_COLUMN, name, "choice") or steps.keep(CHOICE_COLUMN, name, "choice", _chose(writer.select(
            scratch, material=material, posting=_posting_of(it), notes=it["notes"], form=it["form"])))
    except StepBroke as e:
        steps.fail(CHOICE_COLUMN, name, "choice", e.failure)
        return {"choice": e.record, "failure": e.failure}
    except llm.BenchPending:
        raise
    except Exception as e:
        steps.fail(CHOICE_COLUMN, name, "choice", _failed(e))
        return {"choice": None, "failure": _failed(e)}
    entry = {"choice": got, "failure": None}
    steps.done(CHOICE_COLUMN, name, entry)
    return entry


def _run_5d(scratch, items: list[dict], material: dict, topics: dict, corpus, reader, units, steps: Steps,
            choice_only: bool) -> dict:
    """Every unit of the run in order, {(column, item): entry}; the first that breaks, or a stop's reason, ends it."""
    done = {}
    for it, column in units:
        if choice_only:
            done[(column, it["item"])] = _choice_5d(scratch, it, material, steps)
        else:
            done[(column, it["item"])] = _letter_5d(scratch, it, material, topics, corpus, reader, column, steps)
        if steps.broken or _stop_reason((done[(column, it["item"])].get("failure") or {}).get("reason")):
            break
    return done


def lead_said(choice: dict | None) -> str:
    """A choice's lead and its reason, as --choice-only prints it and the key shows it."""
    lead = (choice or {}).get("lead") or {}
    return f"{', '.join(lead.get('work') or []) or 'none'}: {' '.join(str(lead.get('why') or '').split()) or 'no reason'}"


def _letter_view(v: dict) -> dict:
    return {k: v[k] for k in ("text", "words", "his", "sentences", "flags", "long", "share") if k in v}


def blind_5d(items: list[dict], results: dict, finals: dict, rng: random.Random) -> tuple[dict, dict]:
    """Round 5d's page and its key (TEST.md, The page; TEST-ADDITION.md, What you read). The page: each role, its
    posting and its three first drafts in a random order under X, Y and Z, nothing of the plan, the choice or the
    column; then each letter the review changed beside its draft as a pair, the pairs in a random order and the two
    sides drawn; then the comments, each letter's under its role and label with whether the writer took each and why.
    The key, apart: which label is which column, which side of a pair is the draft, and each B letter's choice and
    whether its writer left it (`changed`)."""
    page = {"round": "5d", "items": [], "pairs": [], "comments": []}
    key = {"round": "5d", "columns": {c: f"{p}.md" + (" after select_text.md" if c == "B" else "")
                                      for c, p in COLUMNS_5D.items()}, "items": {}, "pairs": {}, "choices": {}}
    labels: dict = {}
    for it in items:
        columns = []
        for column in COLUMNS_5D:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            v = finals.get((column, it["item"], "draft"))
            view = _letter_view(v) if v else {"text": None, "lost": lost_said(entry["failure"]) if entry.get("failure")
                                              else "not written"}
            columns.append((column, view))
        rng.shuffle(columns)
        page["items"].append({"item": it["item"], "company": it["company"], "title": it["title"],
                              "question": it["text"]["label"], "limit": writer.limit_said(it["text"]["limit"]),
                              "posting": mindset.posting_text(it["jd"])["text"],
                              "columns": [{"column": n, **c} for n, (_, c) in zip(LABELS_5D, columns)]})
        key["items"][it["item"]] = {n: column for n, (column, _) in zip(LABELS_5D, columns)}
        labels.update({(column, it["item"]): n for n, (column, _) in zip(LABELS_5D, columns)})
        if (b := results.get(("B", it["item"]))) is not None:
            key["choices"][it["item"]] = {"choice": (b.get("choice") or {}).get("choice"),
                                          "changed": ((b.get("write") or {}).get("reply") or {}).get("changed") or ""}
    pairs = [(column, it) for it in items for column in COLUMNS_5D
             if (column, it["item"], "reviewed") in finals and (column, it["item"], "draft") in finals]
    rng.shuffle(pairs)
    names = {}
    for n, (column, it) in enumerate(pairs, 1):
        sides = ["draft", "reviewed"]
        rng.shuffle(sides)
        pid = f"p{n}"
        names[(column, it["item"])] = pid
        page["pairs"].append({"pair": pid, "item": it["item"], "company": it["company"], "title": it["title"],
                              **{side: _letter_view(finals[(column, it["item"], version)])
                                 for side, version in zip(SIDES, sides)}})
        key["pairs"][pid] = {"item": it["item"], "column": column, **dict(zip(SIDES, sides))}
    for it in items:
        for column in COLUMNS_5D:
            entry = results.get((column, it["item"])) or {}
            read, rev = entry.get("read") or {}, entry.get("revise") or {}
            if not read.get("comments") and not rev.get("must"):
                continue
            took = rev.get("took") or []
            page["comments"].append({
                "item": it["item"], "company": it["company"], "letter": labels.get((column, it["item"])),
                "pair": names.get((column, it["item"])), "cut_for_limit": bool(rev.get("must")),
                "comments": [{**c, "took": (took[n] if n < len(took) else {}).get("took"),
                              "why": (took[n] if n < len(took) else {}).get("why")}
                             for n, c in enumerate(read.get("comments") or [])],
                "draft_stands": bool(rev.get("kept", True)), "dropped": list(rev.get("dropped") or []),
                "parks": bool(entry.get("parks"))})
    return page, key


def report_5d(items: list[dict], results: dict, finals: dict, scratch, out: TextIO) -> dict:
    """What round 5d prints for Fable and the architect (TEST.md, Also recorded; TEST-ADDITION.md, Also recorded): each
    letter's words and failing checks, B's lead and whether its writer left it, the reader's comments and what the
    writer did with them, every revision dropped and why, a letter that parks, and the cost by call."""
    totals = {"letters": 0, "no_comment": 0, "comments": 0, "taken": 0, "revised": 0, "dropped": 0, "parks": 0}
    by_column = {c: dict(totals) for c in COLUMNS_5D}
    for it in items:
        print(f"{it['item']} {it['company']}, {it['title']}:", file=out)
        for column in COLUMNS_5D:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            if entry.get("failure"):
                print(f"  {column}: {lost_said(entry['failure'])}", file=out)
                continue
            v = finals[(column, it["item"], "draft")]
            fails = [f for f in v["flags"] if f.get("kind") == "fails"]
            read, rev = entry["read"], entry["revise"]
            taken = sum(1 for t in rev.get("took") or [] if t.get("took"))
            line = (f"  {column}: {v['words']} words, {len(fails)} failing check{'' if len(fails) == 1 else 's'}; "
                    f"{len(read['comments'])} comment{'' if len(read['comments']) == 1 else 's'}, {taken} taken; ")
            line += ("revised" if not rev["kept"] else f"revision dropped ({'; '.join(rev['dropped'])})" if rev["dropped"]
                     else "draft kept" if rev["called"] else "no revise")
            print(line + ("; parks, needs_input: over the limit by " + "; ".join(rev["over"]) if entry["parks"] else ""),
                  file=out)
            if column == "B":
                print(f"     lead {lead_said(entry['choice']['choice'])}", file=out)
                if changed := ((entry["write"].get("reply") or {}).get("changed") or "").strip():
                    print(f"     the writer left the choice: {changed}", file=out)
            for d in (by_column[column], totals):
                d["letters"] += 1
                d["no_comment"] += not read["comments"]
                d["comments"] += len(read["comments"])
                d["taken"] += taken
                d["revised"] += not rev["kept"]
                d["dropped"] += bool(rev["dropped"])
                d["parks"] += bool(entry["parks"])
    print(f"letters with no comment: {totals['no_comment']} of {totals['letters']}; comments taken: {totals['taken']} "
          f"of {totals['comments']}; revised: {totals['revised']}; revisions dropped by a check: {totals['dropped']}; "
          f"parking: {totals['parks']}", file=out)
    for column, t in by_column.items():
        print(f"  {column}: {t['no_comment']} of {t['letters']} with no comment, {t['taken']} of {t['comments']} "
              f"comments taken, {t['revised']} revised, {t['dropped']} dropped", file=out)
    rows = scratch.execute("SELECT prompt, COUNT(*), COALESCE(SUM(cost), 0) FROM llm_call GROUP BY prompt ORDER BY prompt")
    for prompt, n, cost in rows:
        print(f"  {prompt}: {n} call{'' if n == 1 else 's'}, ${cost:.4f}", file=out)
    return {"all": totals, "columns": by_column}


def _bench_5d(*, path, label, go, cap, chosen, root, out, first_run_all, seed, choice_only, only, _resumed, _gate) -> int:
    """cli bench-whole --test 5d (issue 1329; §2.6, The whole-text writer's bench, round 5d): see the section's head.
    The estimate prints first; nothing is sent without --go and --cap, refused above it or past the day's room, no call
    starts that could take the run past it, a paid --go needs a passed rehearsal of the same command, and --resume
    continues a run from each letter's first unfinished step, as for every bench-whole run."""
    from jobagent import refresh
    from jobagent import topics as topics_file
    from jobagent.agents import tailor
    root = Path(root)
    label = label or f"whole-5d{'-choice' if choice_only else ''}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    with llm.overlaid(THINKING_5D):
        pol = llm.policy()
        missing = llm.writer_entry_errors(pol, (writer.WRITE_PROMPT,) if choice_only
                                          else (writer.WRITE_PROMPT, writer.READ_PROMPT))
        if missing:
            print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (DESIGN.md §18); "
                  "nothing read or sent", file=out)
            return 1
        pairs = [(pol["models"][writer.WRITE_PROMPT], pol["effort"][writer.WRITE_PROMPT])]
        pairs += [] if choice_only else [(pol["models"][llm.REVIEW_LINE], None)]
        if refused := _refusal(pol, label, root, pairs, path, existing=_resumed is not None):
            print(refused, file=out)
            return 1
        if not choice_only:
            try:                                     # Jev reads his voice rules on every letter
                llm.price(pol, llm.JEV_MODEL)
            except Exception as e:
                print(f"{e}: Jev reads his voice rules on each letter; nothing read or sent", file=out)
                return 1
            if refused := _gateway_refusal():
                print(f"{refused}: the reader and Jev are gateway calls", file=out)
                return 1
        try:
            topics = topics_file.load()
        except (OSError, ValueError) as e:
            print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
            return 1
        material = writer.material(mindset.load_ledger(), topics)
        rows = rows_5d(choice_only)
        if only:
            rows = tuple(r for r in rows if r[0] in only)
        chosen = {**{k: v for k, v in ROUND5D_APPS.items() if k in {r[0] for r in rows}}, **(chosen or {})}
        prompts = (writer.SELECT_PROMPT,) if choice_only else PROMPTS_5D
        if (src := _source(path, out)) is None:
            return 1
        try:
            version = src.execute("PRAGMA user_version").fetchone()[0]
            items, refused_rows = whole_items(src, rows, chosen)
            if refused_rows:
                print("refused, nothing sent:", file=out)
                for line in refused_rows:
                    print(f"  {line}", file=out)
                return 1
            items, first = first_run(items, prompts, path=path, root=root, everything=first_run_all, out=out,
                                     unit="letter", name=lambda it: f"{it['item']} ({it['company']})")
            broken: list[str] = []
            seen = whole_history(src, records=records_of(root), broken=broken)
            units = units_5d(items, choice_only)
            kept_steps = None
            if _resumed is not None:
                units, kept_steps = resume_units(_resumed["records"], units, True, out, STEP_ORDER_5D)
                if not units:
                    print(f"bench-whole --resume {label}: every item is clean; nothing to run, nothing sent", file=out)
                    return 0
            guess = estimate_5d(items, pol, material, seen, units=units, kept=kept_steps, choice_only=choice_only)
            no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects to spend", bound="about")
        finally:
            src.close()
        e, w = guess["expected"], guess["worst"]
        what = ("round 5d's choice alone, select_text.md, no letter" if choice_only else
                "round 5d, five cover letters three ways (A write_text, A2 write_text_onecall, B select_text then "
                "write_text_split), first drafts, then the reader and one revise")
        if _resumed is not None:
            what = f"{what}, resumed: {len(units)} of its units to finish"
        print(f"bench-whole {label}: {what} on {len(items)} items ({', '.join(it['item'] for it in items)}); thinking "
              f"adaptive, effort high, max_tokens {pol['max_tokens'][writer.WRITE_PROMPT]:,}, on "
              f"{pol['models'][writer.WRITE_PROMPT]}", file=out)
        if not choice_only:                          # where the writer's expected output comes from (issue 1338)
            s = seen.get(writer.WRITE_PROMPT)
            more = f", and {THINKING_OUT:,} thinking more a call" if thinking_out(s) else ""
            print(f"  {history_line(writer.WRITE_PROMPT, s)}{more}", file=out)
        print_broken(broken, out)
        print(f"  about {e['calls']:,.1f} calls and {e['output']:,.0f} output tokens"
              + ("" if choice_only else ", Jev's voice rules beside them") + f", about ${e['dollars']:.2f}; at most "
              f"{w['calls']:,.0f} calls, {w['output']:,.0f} output, ${at_most(guess):.2f} (the choice and the writer "
              f"asked twice, every reply at its max_tokens, nothing cached)", file=out)
        print_first(first, out)
        if not go:
            print("nothing sent: run again with --go --cap <dollars> to spend it", file=out)
            return 0
        if cap is None:
            print("refused: --go runs only with --cap <dollars>; nothing sent", file=out)
            return 1
        if e["dollars"] > cap:
            print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
            return 1
        if no_room:
            print(f"refused: {no_room}. Nothing sent.", file=out)
            return 1
        fingerprint = _sig(items)
        rehearsal = llm.REHEARSAL if isinstance(llm.REHEARSAL, Rehearsal) else None
        if rehearsal is not None:
            rehearsal.fingerprint = fingerprint
            rehearsal.estimate = {"expected": e["dollars"], "at_most": at_most(guess), "cap": cap}
        if _gate is not None and (refused := rehearsal_refusal(root, _gate, fingerprint)):
            print(refused, file=out)
            return 1
        print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
        folder = root / label
        steps_saved, spent_before = {}, 0.0
        if _resumed is not None:
            run, steps_saved = _resumed["run"], _resumed["records"]
            seed = _resumed["seed"] if seed is None else seed
            run.pop("stopped", None)
            run.setdefault("resumes", []).append({
                "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap},
                "texts": [f"{c}/{it['item']}" for it, c in units], "spent_before": run.get("spent", 0)})
        else:
            folder.mkdir(parents=True)
            seed = random.SystemRandom().randrange(2 ** 32) if seed is None else seed
            run = {"kind": "whole", "test": "5d", "label": label, "source": str(path), "source_user_version": version,
                   "batch": False, "choice_only": choice_only, "lines": THINKING_5D,
                   "models": {p: pol["models"][llm.RUNS_AS.get(p, p)] for p in prompts
                              if p not in llm.OUTSIDE_PROMPTS} | ({} if choice_only else
                                                                  {writer.READ_LETTER_PROMPT: pol["models"][llm.REVIEW_LINE]}),
                   "columns": {} if choice_only else dict(COLUMNS_5D),
                   "prompt_hashes": {p: llm.prompt_hash(llm.load(p)[0]) for p in prompts},
                   "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "seen": seen},
                   "items": [it["item"] for it in items], "first_run": first, "chosen": dict(chosen)}
        scratch = scratch_db(folder)
        llm.connection_failures, llm.rate_limited = 0, False
        stop = None
        try:
            db.migrate(scratch)
            if _resumed is None:
                run["created_at"] = db.now(scratch)
            spent_before = _run_spent(scratch)
            _write_run(folder, run)
            corpus, reader = tailor.Corpus(), tailor.names_reader(scratch, None)
            steps = Steps(folder, scratch, steps_saved, out, named=True)
            run_cap = math.inf if rehearsal is not None else spent_before + cap
            with llm.overlaid({llm.SPEND_CAP: run_cap}):
                results = _run_5d(scratch, items, material, topics, corpus, reader, units, steps, choice_only)
                for (column, item), entry in list(results.items()):
                    if (saved := steps.entry(column, item)) is not None:
                        results[(column, item)] = saved
                for (column, item), rec in steps.records.items():   # a resume's clean letters, from their records
                    if rec.get("clean") and (column, item) not in results:
                        results[(column, item)] = rec["entry"]
                stop = refused or next((s for s in (_stop_reason((r.get("failure") or {}).get("reason"))
                                                    for r in results.values()) if s), None) \
                    or (steps.broken[0] if steps.broken else None)
                if choice_only:
                    choices = {}
                    for it in items:
                        got = results.get((CHOICE_COLUMN, it["item"]))
                        if got is None:
                            continue
                        choice = (got.get("choice") or {}).get("choice")
                        choices[it["item"]] = {"company": it["company"], "title": it["title"], "choice": choice,
                                               "failure": got.get("failure")}
                        if choice:
                            print(f"{it['item']} {it['company']}, {it['title']}: lead {lead_said(choice)}", file=out)
                            print(f"  the job: {' '.join(str(choice.get('job') or '').split())}", file=out)
                        else:
                            print(f"{it['item']} {it['company']}: no choice, {_failure_said(got['failure'])}", file=out)
                    (folder / CHOICE_FILE).write_text(json.dumps(choices, ensure_ascii=False, indent=1) + "\n",
                                                      encoding="utf-8")
                else:
                    finals = {}
                    for (column, item), entry in results.items():
                        it = next(x for x in items if x["item"] == item)
                        if not entry.get("versions"):
                            continue
                        ctx = _context(it, material, topics, corpus, reader, _plan_5d(entry), [])
                        made = steps.finals(column, item, _sig(entry["versions"], _plan_5d(entry)),
                                            lambda it=it, entry=entry, ctx=ctx: {
                                                n: _version(scratch, it, v, _plan_5d(entry), ctx, pol, voice=True)
                                                for n, v in entry["versions"].items()})
                        for n, v in made.items():
                            finals[(column, item, n)] = v
                    page, key = blind_5d(items, results, finals, random.Random(seed))
                    (folder / "round-5d.json").write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n",
                                                          encoding="utf-8")
                    (folder / "round-5d-key.json").write_text(json.dumps({**key, "seed": seed}, ensure_ascii=False,
                                                                         indent=1) + "\n", encoding="utf-8")
                    (folder / "whole.json").write_text(json.dumps({
                        "test": "5d", "items": {f"{c}/{i}": e for (c, i), e in results.items()},
                        "finals": {f"{c}/{i}/{n}": v for (c, i, n), v in finals.items()}}, ensure_ascii=False, indent=1,
                        default=str) + "\n", encoding="utf-8")
                    run["totals"] = report_5d(items, results, finals, scratch, out)
            run["spent"] = _run_spent(scratch)
            run["seed"] = seed
            if stop:
                run["stopped"] = stop
                print(f"stopped: {stop}; spent ${run['spent'] - spent_before:.2f}; what ran is in {folder}"
                      + (f"; continue it with --resume {label}" if steps.broken else ""), file=out)
        finally:
            scratch.close()
            _write_run(folder, run, final=True)
        print(f"spent ${run.get('spent', 0) - spent_before:.2f}. The records: {folder}", file=out)
        return 1 if stop else 0


# ---------------------------------------------------------------- round 5e: A2 and B with the fact check (issue 1342)
#
# docs/writer/dec17/facts/ (DESIGN.md, TEST.md; Robin, Dec 17, 8:29 PM): round 5c's five roles, e01 to e05, written by
# round 5d's columns A2 (write_text_onecall.md) and B (select_text.md, then write_text_split.md), as round 5d writes them
# (THINKING_5D), and round 5d's five, e06 to e10, whose A2 and B first drafts are read back from the saved 5d run that
# --from names, never written again. Then for every one of the twenty letters: read_facts.md and read_style.md on the
# outside model, once each, and where either left a finding or a note, revise_letter.md once with them as its comments,
# Python keeping the draft when the revision fails a check (writer.revise_problems). No read_letter.md call. The page
# shows each role's two final letters under X and Y, each revised letter beside its draft as a blind pair, then each
# letter's findings and notes and what the revise did with them; the key is apart.

ROUND5E = (*((f"e0{n}", *row[1:]) for n, row in enumerate(ROUND5C, 1)),
           *((f"e{n:02d}", *row[1:]) for n, row in enumerate(ROUND5D, 6)))
ROUND5E_APPS = {"e01": 207, "e02": 204, "e03": 143, "e04": 191, "e05": 170,   # the issue's applications on live
                **{f"e{n:02d}": ROUND5D_APPS[f"d0{n - 5}"] for n in range(6, 11)}}
ROUND5E_FROM = {f"e{n:02d}": f"d0{n - 5}" for n in range(6, 11)}   # the round 5d item whose drafts an item reads back
COLUMNS_5E = {"A2": writer.ONECALL_PROMPT, "B": writer.SPLIT_PROMPT}
PROMPTS_5E = (writer.ONECALL_PROMPT, writer.SELECT_PROMPT, writer.SPLIT_PROMPT, writer.READ_FACTS_PROMPT,
              writer.READ_STYLE_PROMPT, writer.REVISE_PROMPT)
READS_5E = (writer.READ_FACTS_PROMPT, writer.READ_STYLE_PROMPT)
LABELS_5E = ("X", "Y")                               # the page's neutral names for a role's two letters
STYLE_OUT = 300                                      # a reading note's expected reply, where no call has answered
FACTS_OUT = 400                                      # a fact check's expected reply, where no call has answered


def drafts_5d(root: Path, saved: str | None, items: list[dict]) -> tuple[dict, list[str]]:
    """The A2 and B first drafts of the saved round 5d run `saved` (out/bench/<saved>/items/<column>/<d item>.json) for
    every item of ROUND5E_FROM in `items`: {(column, item): {step: its kept output}}, `write` and for B `choice`, each
    with no calls of this run and `kept_from` its record. What refuses the run: no --from, a folder that is no round 5d
    run, or a record missing, broken or without a draft."""
    wanted = [it for it in items if it["item"] in ROUND5E_FROM]
    if not wanted:
        return {}, []
    if not saved:
        return {}, [f"{', '.join(it['item'] for it in wanted)} read round 5d's drafts: name its run with --from <label>"]
    folder = Path(root) / saved
    try:
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, [f"--from {saved}: no saved run in {folder}"]
    if run.get("kind") != "whole" or run.get("test") != "5d" or run.get("choice_only"):
        return {}, [f"--from {saved}: not a round 5d run of letters"]
    out, refused = {}, []
    for it in wanted:
        old = ROUND5E_FROM[it["item"]]
        for column in COLUMNS_5E:
            f = folder / ITEMS_DIR / _slug(column) / f"{old}.json"
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                refused.append(f"{it['item']} ({column}): no record {f}")
                continue
            steps = rec.get("steps") or {}
            need = ("choice", "write") if column == "B" else ("write",)
            if lacking := [s for s in need if not isinstance(steps.get(s), dict) or steps[s].get("failure")]:
                refused.append(f"{it['item']} ({column}): {f} holds no {', no '.join(STEP_NAMES[s] for s in lacking)}")
                continue
            if not ((steps["write"].get("reply") or {}).get("text") or "").strip():
                refused.append(f"{it['item']} ({column}): {f} holds no letter")
                continue
            where = f"{saved}/{column}/{old}"
            out[(column, it["item"])] = {
                s: {**{k: v for k, v in steps[s].items() if k not in ("rows", "cost", "calls")}, "calls": [],
                    "kept_from": where, "calls_then": list(steps[s].get("calls") or [])} for s in need}
    return out, refused


def estimate_5e(items: list[dict], pol: dict, material: dict, seen: dict, *, units: list[tuple[dict, str]],
                kept: dict | None = None) -> dict:
    """What round 5e costs (§13's arithmetic, as estimate_5d, under THINKING_5D): the choice and the writer for e01 to
    e05 alone, the drafts read back costing nothing and counted as kept steps; for every letter the fact check and the
    reading note on the outside model once each, nothing cached, and the revise once; Jev's voice rules on both
    versions. `kept`, a resume's steps already answered and the drafts read back, {(column, item): {step}}."""
    kept = kept or {}
    guess = estimate_5d(items, pol, material, seen, units=units,
                        kept={(c, it["item"]): set(kept.get((c, it["item"])) or ()) | {"letter_read"} for it, c in units})
    e, w = guess["expected"], guess["worst"]
    r_model = llm.knob(pol, "models", llm.REVIEW_LINE)
    r_rates, r_most = llm.price(pol, r_model), llm.knob(pol, "max_tokens", llm.REVIEW_LINE)
    pages = _tokens("".join(material[k] for k in writer.READ_FIELDS))
    for it, column in units:
        done = kept.get((column, it["item"])) or set()
        for prompt, size, typical in ((writer.READ_FACTS_PROMPT, pages + _tokens(it["jd"] + writer.notes_field(it["notes"]))
                                       + LETTER_TOKENS, FACTS_OUT),
                                      (writer.READ_STYLE_PROMPT, LETTER_TOKENS, STYLE_OUT)):
            if ("facts_read" if prompt == writer.READ_FACTS_PROMPT else "style_read") in done:
                continue
            size += _tokens(llm.load(prompt)[1])
            out = min((seen.get(prompt) or {}).get("tokens_out") or typical, r_most)
            e["dollars"] += (size * r_rates["input"] + out * r_rates["output"]) / 1_000_000
            w["dollars"] += (size * r_rates["input"] + r_most * r_rates["output"]) / 1_000_000
            e["calls"] += 1
            w["calls"] += 1
            e["output"] += out
            w["output"] += r_most
    return guess


def _letter_5e(scratch, it: dict, material: dict, topics: dict, corpus, reader, column: str, steps: Steps,
               old: dict | None) -> dict:
    """One letter of round 5e: for e01 to e05 the choice for column B and the draft in the column's writer, as round 5d
    writes them; for e06 to e10 both read back from round 5d's records (`old`), kept as steps with no call. Then its
    first draft through the code checks, the fact check and the reading note once each, and where either left a finding
    or a note, the revise once with them as its comments, the revised letter through the same checks where it stands.
    Each step kept as it answers; the first that fails breaks the letter. {column, prompt, kept_from, choice, write,
    facts, style, comments, revise, versions {draft, reviewed?}, parks, failure}."""
    name = it["item"]
    if (saved := steps.entry(column, name)) is not None:
        return saved
    steps.start(column, name)

    def step(key, run):
        if (got := steps.kept(column, name, key)) is not None:
            return got
        return steps.keep(column, name, key, run())

    entry = {"column": column, "prompt": COLUMNS_5E[column], "kept_from": (old or {}).get("write", {}).get("kept_from"),
             "choice": None, "write": None, "facts": None, "style": None, "comments": [], "revise": None,
             "versions": {}, "parks": False, "failure": None}
    stage = "write"
    try:
        choice = None
        if column == "B":
            stage = "choice"
            entry["choice"] = step("choice", lambda: old["choice"] if old else _chose(writer.select(
                scratch, material=material, posting=_posting_of(it), notes=it["notes"], form=it["form"])))
            choice = entry["choice"]["choice"]
        stage = "write"
        entry["write"] = step("write", lambda: old["write"] if old else
                              _written("write", _write_5d(scratch, it, material, column, choice)))
        body = ((entry["write"].get("reply") or {}).get("text") or "").strip()
        ctx = _context(it, material, topics, corpus, reader, _plan_5d(entry), [])
        entry["versions"]["draft"] = _first_draft(it, body, ctx)
        stage = "facts_read"
        entry["facts"] = step("facts_read", lambda: _reviewed("facts_read", writer.read_facts(
            scratch, body, material=material, company=it["company"], title=it["title"], posting=it["jd"],
            notes=it["notes"])))
        stage = "style_read"
        entry["style"] = step("style_read", lambda: _reviewed("style_read", writer.read_style(
            scratch, body, company=it["company"], title=it["title"])))
        entry["comments"] = writer.read_comments(entry["facts"], entry["style"])
        stage = "revise"
        if entry["comments"]:
            entry["revise"] = step("revise", lambda: writer.revise(
                scratch, body, entry["comments"], asked=it["text"], ctx=ctx, material=material,
                posting=_posting_of(it), notes=it["notes"]))
        else:                                        # no finding and no note: no revise (issue 1342)
            over = writer.over_by(body, it["text"])
            entry["revise"] = {"prompt": writer.REVISE_PROMPT, "called": False, "must": "", "reply": None,
                               "calls": [], "failure": None, "took": [], "kept": True, "dropped": [], "body": body,
                               "text": writer.stripped(body) or None, "over": over, "parks": bool(over)}
        if not entry["revise"]["kept"]:
            entry["versions"]["reviewed"] = _first_draft(it, entry["revise"]["body"], ctx)
        entry["parks"] = bool(entry["revise"]["parks"])
    except llm.BenchPending:
        raise
    except StepBroke as e:
        entry[{"facts_read": "facts", "style_read": "style"}.get(e.step, e.step)] = \
            e.record or {"failure": e.failure, "reply": None, "calls": []}
        entry["failure"] = {**e.failure, "stage": STEP_NAMES.get(e.step, e.step)}
        steps.fail(column, name, e.step, e.failure)
        return entry
    except Exception as e:                           # a failed call: where the letter was lost, shown (issue 1272)
        entry["failure"] = {**_failed(e), "stage": STEP_NAMES.get(stage, stage)}
        steps.fail(column, name, stage, _failed(e))
        return entry
    steps.done(column, name, entry)
    return entry


def blind_5e(items: list[dict], results: dict, finals: dict, rng: random.Random) -> tuple[dict, dict]:
    """Round 5e's page and its key (issue 1342, item 4). The page: each role, its posting and its two final letters, the
    revised one where the revise was kept, in a random order under X and Y; then each revised letter beside its draft as
    a blind pair, the pairs in a random order and the two sides drawn; then each letter's findings and notes under its
    role and label, with whether the revise took each and why, and whether the draft stands. The key, apart: which label
    is which column, which side of a pair is the draft, and where each letter's draft was read back from."""
    page = {"round": "5e", "items": [], "pairs": [], "findings": []}
    key = {"round": "5e", "columns": {c: f"{p}.md" + (" after select_text.md" if c == "B" else "")
                                      for c, p in COLUMNS_5E.items()}, "items": {}, "pairs": {}, "kept_from": {}}
    labels: dict = {}
    for it in items:
        columns = []
        for column in COLUMNS_5E:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            v = finals.get((column, it["item"], "reviewed")) or finals.get((column, it["item"], "draft"))
            view = _letter_view(v) if v else {"text": None, "lost": lost_said(entry["failure"]) if entry.get("failure")
                                              else "not written"}
            columns.append((column, view))
            if entry.get("kept_from"):
                key["kept_from"][f"{column}/{it['item']}"] = entry["kept_from"]
        rng.shuffle(columns)
        page["items"].append({"item": it["item"], "company": it["company"], "title": it["title"],
                              "question": it["text"]["label"], "limit": writer.limit_said(it["text"]["limit"]),
                              "posting": mindset.posting_text(it["jd"])["text"],
                              "columns": [{"column": n, **c} for n, (_, c) in zip(LABELS_5E, columns)]})
        key["items"][it["item"]] = {n: column for n, (column, _) in zip(LABELS_5E, columns)}
        labels.update({(column, it["item"]): n for n, (column, _) in zip(LABELS_5E, columns)})
    pairs = [(column, it) for it in items for column in COLUMNS_5E
             if (column, it["item"], "reviewed") in finals and (column, it["item"], "draft") in finals]
    rng.shuffle(pairs)
    names = {}
    for n, (column, it) in enumerate(pairs, 1):
        sides = ["draft", "reviewed"]
        rng.shuffle(sides)
        pid = f"p{n}"
        names[(column, it["item"])] = pid
        page["pairs"].append({"pair": pid, "item": it["item"], "company": it["company"], "title": it["title"],
                              **{side: _letter_view(finals[(column, it["item"], version)])
                                 for side, version in zip(SIDES, sides)}})
        key["pairs"][pid] = {"item": it["item"], "column": column, **dict(zip(SIDES, sides))}
    for it in items:
        for column in COLUMNS_5E:
            entry = results.get((column, it["item"])) or {}
            if entry.get("failure") or entry.get("revise") is None:
                continue
            rev = entry["revise"]
            took = rev.get("took") or []
            said = lambda n: (took[n] if n < len(took) else {})   # noqa: E731
            facts = (entry.get("facts") or {}).get("findings") or []
            page["findings"].append({
                "item": it["item"], "company": it["company"], "letter": labels.get((column, it["item"])),
                "pair": names.get((column, it["item"])),
                "facts": [{**f, "took": said(n).get("took"), "why": said(n).get("why")} for n, f in enumerate(facts)],
                "notes": [{**s, "took": said(len(facts) + n).get("took"), "why": said(len(facts) + n).get("why")}
                          for n, s in enumerate((entry.get("style") or {}).get("notes") or [])],
                "revised": bool(rev.get("called")), "draft_stands": bool(rev.get("kept", True)),
                "dropped": list(rev.get("dropped") or []), "parks": bool(entry.get("parks"))})
    return page, key


def report_5e(items: list[dict], results: dict, finals: dict, scratch, out: TextIO) -> dict:
    """What round 5e prints (issue 1342, item 4): each letter's words and failing checks, its findings and notes, revised
    or kept and why, where its draft was read back from, and the cost by prompt."""
    totals = {"letters": 0, "quiet": 0, "findings": 0, "notes": 0, "revised": 0, "dropped": 0, "parks": 0}
    by_column = {c: dict(totals) for c in COLUMNS_5E}
    for it in items:
        print(f"{it['item']} {it['company']}, {it['title']}:", file=out)
        for column in COLUMNS_5E:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            if entry.get("failure"):
                print(f"  {column}: {lost_said(entry['failure'])}", file=out)
                continue
            v = finals[(column, it["item"], "draft")]
            fails = [f for f in v["flags"] if f.get("kind") == "fails"]
            facts, notes, rev = entry["facts"]["findings"], entry["style"]["notes"], entry["revise"]
            line = (f"  {column}: {v['words']} words, {len(fails)} failing check{'' if len(fails) == 1 else 's'}; "
                    f"{len(facts)} finding{'' if len(facts) == 1 else 's'}, {len(notes)} note{'' if len(notes) == 1 else 's'}; ")
            line += ("revised" if not rev["kept"] else f"revision dropped ({'; '.join(rev['dropped'])})" if rev["dropped"]
                     else "draft kept" if rev["called"] else "no revise")
            if entry.get("kept_from"):
                line += f"; the draft read back from {entry['kept_from']}"
            print(line + ("; parks, needs_input: over the limit by " + "; ".join(rev["over"]) if entry["parks"] else ""),
                  file=out)
            for f in facts:
                print(f"     fact ({f['against']}): {f['claim']}: {f['problem']}", file=out)
            for n in notes:
                print(f"     note on {n['about'][:80]}: {n['note']}", file=out)
            for d in (by_column[column], totals):
                d["letters"] += 1
                d["quiet"] += not facts and not notes
                d["findings"] += len(facts)
                d["notes"] += len(notes)
                d["revised"] += not rev["kept"]
                d["dropped"] += bool(rev["dropped"])
                d["parks"] += bool(entry["parks"])
    print(f"letters with no finding and no note: {totals['quiet']} of {totals['letters']}; findings: "
          f"{totals['findings']}; notes: {totals['notes']}; revised: {totals['revised']}; revisions dropped by a "
          f"check: {totals['dropped']}; parking: {totals['parks']}", file=out)
    for column, t in by_column.items():
        print(f"  {column}: {t['quiet']} of {t['letters']} quiet, {t['findings']} findings, {t['notes']} notes, "
              f"{t['revised']} revised, {t['dropped']} dropped", file=out)
    rows = scratch.execute("SELECT prompt, COUNT(*), COALESCE(SUM(cost), 0) FROM llm_call GROUP BY prompt ORDER BY prompt")
    for prompt, n, cost in rows:
        print(f"  {prompt}: {n} call{'' if n == 1 else 's'}, ${cost:.4f}", file=out)
    return {"all": totals, "columns": by_column}


def _bench_5e(*, path, label, go, cap, chosen, root, out, first_run_all, seed, saved, only, _resumed, _gate) -> int:
    """cli bench-whole --test 5e (issue 1342; §2.6, The whole-text writer's bench, round 5e): see the section's head.
    The estimate prints first; nothing is sent without --go and --cap, refused above it or past the day's room, no call
    starts that could take the run past it, a paid --go needs a passed rehearsal of the same command, and --resume
    continues a run from each letter's first unfinished step, as for every bench-whole run. A draft of round 5d that
    --from does not hold refuses the run before anything is sent."""
    from jobagent import refresh
    from jobagent import topics as topics_file
    from jobagent.agents import tailor
    root = Path(root)
    label = label or f"whole-5e-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    with llm.overlaid(THINKING_5D):
        pol = llm.policy()
        missing = llm.writer_entry_errors(pol, (writer.WRITE_PROMPT, writer.READ_PROMPT))
        if missing:
            print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (DESIGN.md §18); "
                  "nothing read or sent", file=out)
            return 1
        pairs = [(pol["models"][writer.WRITE_PROMPT], pol["effort"][writer.WRITE_PROMPT]), (pol["models"][llm.REVIEW_LINE], None)]
        if refused := _refusal(pol, label, root, pairs, path, existing=_resumed is not None):
            print(refused, file=out)
            return 1
        try:                                         # Jev reads his voice rules on every letter
            llm.price(pol, llm.JEV_MODEL)
        except Exception as e:
            print(f"{e}: Jev reads his voice rules on each letter; nothing read or sent", file=out)
            return 1
        if refused := _gateway_refusal():
            print(f"{refused}: the two reads and Jev are gateway calls", file=out)
            return 1
        try:
            topics = topics_file.load()
        except (OSError, ValueError) as e:
            print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
            return 1
        material = writer.material(mindset.load_ledger(), topics)
        rows = ROUND5E
        if only:
            rows = tuple(r for r in rows if r[0] in only)
        chosen = {**{k: v for k, v in ROUND5E_APPS.items() if k in {r[0] for r in rows}}, **(chosen or {})}
        if (src := _source(path, out)) is None:
            return 1
        try:
            version = src.execute("PRAGMA user_version").fetchone()[0]
            items, refused_rows = whole_items(src, rows, chosen)
            old = {}
            if not refused_rows:
                old, refused_rows = drafts_5d(root, saved, items)
            if refused_rows:
                print("refused, nothing sent:", file=out)
                for line in refused_rows:
                    print(f"  {line}", file=out)
                return 1
            items, first = first_run(items, PROMPTS_5E, path=path, root=root, everything=first_run_all, out=out,
                                     unit="letter", name=lambda it: f"{it['item']} ({it['company']})")
            broken: list[str] = []
            seen = whole_history(src, records=records_of(root), broken=broken)
            for prompt in READS_5E:                  # the reads' own history, where the copy has any
                got = src.execute("SELECT AVG(tokens_out), COUNT(*) FROM llm_call WHERE prompt = ? AND tokens_out IS NOT "
                                  "NULL", (prompt,)).fetchone()
                seen[prompt] = {"prompt": prompt, "calls": got[1], "tokens_out": got[0], "source": "llm_call"} \
                    if got[1] else None
            units = [(it, column) for column in COLUMNS_5E for it in items]
            kept_steps = {k: set(v) for k, v in old.items()}
            if _resumed is not None:
                units, resumed_steps = resume_units(_resumed["records"], units, True, out, STEP_ORDER_5E)
                if not units:
                    print(f"bench-whole --resume {label}: every item is clean; nothing to run, nothing sent", file=out)
                    return 0
                kept_steps = {k: kept_steps.get(k, set()) | v for k, v in resumed_steps.items()}
            guess = estimate_5e(items, pol, material, seen, units=units, kept=kept_steps)
            no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects to spend", bound="about")
        finally:
            src.close()
        e, w = guess["expected"], guess["worst"]
        what = ("round 5e, ten cover letters two ways (A2 write_text_onecall, B select_text then write_text_split), "
                f"e06 to e10's drafts read back from {saved or 'no run'}, then the fact check, the reading note and one "
                "revise")
        if _resumed is not None:
            what = f"{what}, resumed: {len(units)} of its units to finish"
        print(f"bench-whole {label}: {what} on {len(items)} items ({', '.join(it['item'] for it in items)}); thinking "
              f"adaptive, effort high, max_tokens {pol['max_tokens'][writer.WRITE_PROMPT]:,}, on "
              f"{pol['models'][writer.WRITE_PROMPT]}", file=out)
        s = seen.get(writer.WRITE_PROMPT)
        more = f", and {THINKING_OUT:,} thinking more a call" if thinking_out(s) else ""
        print(f"  {history_line(writer.WRITE_PROMPT, s)}{more}", file=out)
        if old:
            print(f"  {len(old)} drafts of round 5d read back, kept steps that cost nothing", file=out)
        print_broken(broken, out)
        print(f"  about {e['calls']:,.1f} calls and {e['output']:,.0f} output tokens, Jev's voice rules beside them, "
              f"about ${e['dollars']:.2f}; at most {w['calls']:,.0f} calls, {w['output']:,.0f} output, "
              f"${at_most(guess):.2f} (the choice and the writer asked twice, every reply at its max_tokens, nothing "
              f"cached)", file=out)
        print_first(first, out)
        if not go:
            print("nothing sent: run again with --go --cap <dollars> to spend it", file=out)
            return 0
        if cap is None:
            print("refused: --go runs only with --cap <dollars>; nothing sent", file=out)
            return 1
        if e["dollars"] > cap:
            print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
            return 1
        if no_room:
            print(f"refused: {no_room}. Nothing sent.", file=out)
            return 1
        fingerprint = _sig(items, {f"{c}/{i}": v for (c, i), v in old.items()})   # the drafts read back too
        rehearsal = llm.REHEARSAL if isinstance(llm.REHEARSAL, Rehearsal) else None
        if rehearsal is not None:
            rehearsal.fingerprint = fingerprint
            rehearsal.estimate = {"expected": e["dollars"], "at_most": at_most(guess), "cap": cap}
        if _gate is not None and (refused := rehearsal_refusal(root, _gate, fingerprint)):
            print(refused, file=out)
            return 1
        print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
        folder = root / label
        steps_saved, spent_before = {}, 0.0
        if _resumed is not None:
            run, steps_saved = _resumed["run"], _resumed["records"]
            seed = _resumed["seed"] if seed is None else seed
            run.pop("stopped", None)
            run.setdefault("resumes", []).append({
                "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap},
                "texts": [f"{c}/{it['item']}" for it, c in units], "spent_before": run.get("spent", 0)})
        else:
            folder.mkdir(parents=True)
            seed = random.SystemRandom().randrange(2 ** 32) if seed is None else seed
            run = {"kind": "whole", "test": "5e", "label": label, "source": str(path), "source_user_version": version,
                   "batch": False, "lines": THINKING_5D, "from": saved,
                   "models": {p: pol["models"][llm.RUNS_AS.get(p, p)] for p in PROMPTS_5E
                              if p not in llm.OUTSIDE_PROMPTS} | {p: pol["models"][llm.REVIEW_LINE] for p in READS_5E},
                   "columns": dict(COLUMNS_5E),
                   "prompt_hashes": {p: llm.prompt_hash(llm.load(p)[0]) for p in PROMPTS_5E},
                   "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "seen": seen},
                   "items": [it["item"] for it in items], "first_run": first, "chosen": dict(chosen)}
        scratch = scratch_db(folder)
        llm.connection_failures, llm.rate_limited = 0, False
        stop = None
        try:
            db.migrate(scratch)
            if _resumed is None:
                run["created_at"] = db.now(scratch)
            spent_before = _run_spent(scratch)
            _write_run(folder, run)
            corpus, reader = tailor.Corpus(), tailor.names_reader(scratch, None)
            steps = Steps(folder, scratch, steps_saved, out, named=True)
            run_cap = math.inf if rehearsal is not None else spent_before + cap
            with llm.overlaid({llm.SPEND_CAP: run_cap}):
                results = {}
                for it, column in units:
                    results[(column, it["item"])] = _letter_5e(scratch, it, material, topics, corpus, reader, column,
                                                               steps, old.get((column, it["item"])))
                    if steps.broken or _stop_reason((results[(column, it["item"])].get("failure") or {}).get("reason")):
                        break
                for (column, item), entry in list(results.items()):
                    if (got := steps.entry(column, item)) is not None:
                        results[(column, item)] = got
                for (column, item), rec in steps.records.items():   # a resume's clean letters, from their records
                    if rec.get("clean") and (column, item) not in results:
                        results[(column, item)] = rec["entry"]
                stop = refused or next((s for s in (_stop_reason((r.get("failure") or {}).get("reason"))
                                                    for r in results.values()) if s), None) \
                    or (steps.broken[0] if steps.broken else None)
                finals = {}
                for (column, item), entry in results.items():
                    it = next((x for x in items if x["item"] == item), None)
                    if it is None or not entry.get("versions"):
                        continue
                    ctx = _context(it, material, topics, corpus, reader, _plan_5d(entry), [])
                    made = steps.finals(column, item, _sig(entry["versions"], _plan_5d(entry)),
                                        lambda it=it, entry=entry, ctx=ctx: {
                                            n: _version(scratch, it, v, _plan_5d(entry), ctx, pol, voice=True)
                                            for n, v in entry["versions"].items()})
                    for n, v in made.items():
                        finals[(column, item, n)] = v
                page, key = blind_5e(items, results, finals, random.Random(seed))
                (folder / "round-5e.json").write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n",
                                                      encoding="utf-8")
                (folder / "round-5e-key.json").write_text(json.dumps({**key, "seed": seed}, ensure_ascii=False,
                                                                     indent=1) + "\n", encoding="utf-8")
                (folder / "whole.json").write_text(json.dumps({
                    "test": "5e", "items": {f"{c}/{i}": e for (c, i), e in results.items()},
                    "finals": {f"{c}/{i}/{n}": v for (c, i, n), v in finals.items()}}, ensure_ascii=False, indent=1,
                    default=str) + "\n", encoding="utf-8")
                run["totals"] = report_5e(items, results, finals, scratch, out)
            run["spent"] = _run_spent(scratch)
            run["seed"] = seed
            if stop:
                run["stopped"] = stop
                print(f"stopped: {stop}; spent ${run['spent'] - spent_before:.2f}; what ran is in {folder}"
                      + (f"; continue it with --resume {label}" if steps.broken else ""), file=out)
        finally:
            scratch.close()
            _write_run(folder, run, final=True)
        print(f"spent ${run.get('spent', 0) - spent_before:.2f}. The records: {folder}", file=out)
        return 1 if stop else 0


# ---------------------------------------------------------------- round 5f: the reframed stories test (issue 1350)
#
# Fable's test of Dec 17 (jobagent/frame-fable-dec17/TEST.md in the Project; Robin, Dec 17, 9:35 PM): one prompt,
# write_text_onecall.md (A2), first drafts only, no reader and no revise, on two materials, today's config/topics.yaml and
# the framed file --topics names, loaded and checked by topics.load as the live file is. Thirteen roles: round 5c's five,
# f01 to f05, round 5d's five, f06 to f10, and up to three research postings, f11 to f13, each named by --item
# f11=<application id>. Column F is every role's letter on the --topics material, thinking as round 5d (THINKING_5D).
# The baseline, column A2, is read back, never rewritten: f01 to f05's A2 first drafts from round 5e's run --from-5e
# names (e01 to e05, the draft before the review), f06 to f10's from round 5d's run --from-5d names (d01 to d05); for
# f11 to f13 --baseline writes an A2 letter on today's material. --only runs a subset, and a later --resume of the same
# label adds the rest, its kept letters never sent again. The page shows each role's posting and its letters under
# neutral labels in a random order; the key apart holds each letter's column, lead and `weighed`. The report prints the
# evenness counts, in Python.

ROUND5F = (*((f"f0{n}", *row[1:]) for n, row in enumerate(ROUND5C, 1)),
           *((f"f{n:02d}", *row[1:]) for n, row in enumerate(ROUND5D, 6)))
ROUND5F_APPS = {f"f0{n}": ROUND5E_APPS[f"e0{n}"] for n in range(1, 6)} | \
               {f"f{n:02d}": ROUND5D_APPS[f"d0{n - 5}"] for n in range(6, 11)}
RESEARCH_5F = ("f11", "f12", "f13")                  # the research postings he picks, each by --item f11=<application id>
FROM_5F = {**{f"f0{n}": ("5e", f"e0{n}") for n in range(1, 6)},   # the saved round and item a baseline reads back
           **{f"f{n:02d}": ("5d", f"d0{n - 5}") for n in range(6, 11)}}
F_COLUMN, BASE_COLUMN = "F", "A2"                    # the framed material's letters, and the baseline's
COLUMNS_5F = {BASE_COLUMN: writer.ONECALL_PROMPT, F_COLUMN: writer.ONECALL_PROMPT}
LABELS_5F = ("X", "Y")
STEP_ORDER_5F = ("write",)
PAPER_PROJECTS = ("publications", "Marlpit", "Gannet", "project-13", "project-12",   # his papers and
                  "project-16")                   # the thesis (Robin, Dec 18)
FRONT_ITEMS = ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material")                         # left out of the public code: the working candidate's own material
PANELS = "topic:panels"
PANELS_PROJECT = "project-8"
CHECKOUT = db.ROOT                                   # --topics names a file under it
FIRST_PERSON = re.compile(r"\b(I|I'm|I've|I'd|my|me|myself)\b")


def rows_5f(chosen: dict | None) -> tuple:
    """Round 5f's ids: f01 to f10, and each research id --item names."""
    return (*(r[0] for r in ROUND5F), *(i for i in RESEARCH_5F if i in (chosen or {})))


def topics_5f(given: str | Path | None) -> tuple[Path | None, str | None]:
    """--topics: the file's path, resolved, and why it refuses: a path outside the checkout, or no file there."""
    if given is None:
        return None, None
    path = (Path(given) if Path(given).is_absolute() else CHECKOUT / given).resolve()
    if not path.is_relative_to(Path(CHECKOUT).resolve()):
        return None, f"--topics {given}: the file must be under the checkout, {CHECKOUT}"
    if not path.is_file():
        return None, f"--topics {given}: no file at {path}"
    return path, None


def research_rows_5f(src: sqlite3.Connection, chosen: dict) -> tuple[list[tuple], list[str]]:
    """f11 to f13's rows from the applications --item names: the company and the title of each, the letter its text;
    an application the copy doesn't hold refuses."""
    rows, refused = [], []
    for item in RESEARCH_5F:
        if item not in chosen:
            continue
        got = src.execute("""SELECT c.name, p.title FROM application a JOIN posting p ON p.id = a.posting_id
                             JOIN company c ON c.id = p.company_id WHERE a.id = ?""", (chosen[item],)).fetchone()
        if got is None:
            refused.append(f"{item}: no application {chosen[item]} in the copy")
            continue
        rows.append((item, got[0], got[0], got[1] or "", LETTER_LABEL))
    return rows, refused


def baselines_5f(root: Path, saved: dict, items: list[dict]) -> tuple[dict, list[str]]:
    """The A2 first drafts f01 to f10 read back: {item: {write, kept_from, prompt_hash}} from round 5e's run
    (saved["5e"], its items e01 to e05) and round 5d's (saved["5d"], d01 to d05), each the record's `write` step with no
    calls of this run, and the saved run's hash of write_text_onecall. What refuses: no run named, a folder that is not
    that round's run of letters, or a record missing, broken or without a letter."""
    wanted = [it for it in items if it["item"] in FROM_5F]
    out, refused, runs = {}, [], {}
    for test in ("5e", "5d"):
        need = [it["item"] for it in wanted if FROM_5F[it["item"]][0] == test]
        if not need:
            continue
        label = saved.get(test)
        if not label:
            refused.append(f"{', '.join(need)} read round {test}'s A2 drafts: name its run with --from-{test} <label>")
            continue
        try:
            run = json.loads((root / label / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            refused.append(f"--from-{test} {label}: no saved run in {root / label}")
            continue
        if run.get("kind") != "whole" or run.get("test") != test or run.get("choice_only"):
            refused.append(f"--from-{test} {label}: not a round {test} run of letters")
            continue
        runs[test] = (label, run)
    for it in wanted:
        test, old = FROM_5F[it["item"]]
        if test not in runs:
            continue
        label, run = runs[test]
        f = root / label / ITEMS_DIR / _slug(BASE_COLUMN) / f"{old}.json"
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            refused.append(f"{it['item']}: no record {f}")
            continue
        write = (rec.get("steps") or {}).get("write")
        if not isinstance(write, dict) or write.get("failure"):
            refused.append(f"{it['item']}: {f} holds no draft")
            continue
        if not ((write.get("reply") or {}).get("text") or "").strip():
            refused.append(f"{it['item']}: {f} holds no letter")
            continue
        where = f"{label}/{BASE_COLUMN}/{old}"
        out[it["item"]] = {"write": {**{k: v for k, v in write.items() if k not in ("rows", "cost", "calls")},
                                     "calls": [], "kept_from": where, "calls_then": list(write.get("calls") or [])},
                           "kept_from": where,
                           "prompt_hash": (run.get("prompt_hashes") or {}).get(writer.ONECALL_PROMPT)}
    return out, refused


def units_5f(items: list[dict], old: dict, baseline: bool) -> list[tuple[dict, str]]:
    """(item, column) of every letter: the baseline where it is read back or --baseline writes it, then F."""
    base = [(it, BASE_COLUMN) for it in items if it["item"] in old or (baseline and it["item"] in RESEARCH_5F)]
    return base + [(it, F_COLUMN) for it in items]


def estimate_5f(items: list[dict], pol: dict, materials: dict, seen: dict, *, units: list[tuple[dict, str]],
                kept: dict | None = None, batch: bool = False) -> dict:
    """What round 5f costs (§13's arithmetic, as estimate_5d, under THINKING_5D): write_text_onecall once a letter
    written, on its column's material, the baselines read back costing nothing; no reader and no revise; Jev's voice
    rules on each letter. `kept`, the steps already answered and the drafts read back, {(column, item): {step}}. With
    `batch` (issue 1385), write_text_onecall at BATCH_PRICE_FACTOR; Jev's calls go over the gateway at their price."""
    kept = kept or {}
    total = None
    for column in COLUMNS_5F:
        mine = [(it, "A2") for it, c in units if c == column]
        if not mine:
            continue
        guess = estimate_5d(items, pol, materials[column], seen, units=mine,
                            kept={("A2", it["item"]): set(kept.get((column, it["item"])) or ())
                                  | {"letter_read", "revise"} for it, _ in mine}, batch=batch)
        if total is None:
            total = guess
            continue
        for k in ("expected", "worst"):
            for f in ("calls", "output", "dollars"):
                total[k][f] += guess[k][f]
    return total or {"expected": {"calls": 0.0, "output": 0.0, "dollars": 0.0},
                     "worst": {"calls": 0.0, "output": 0.0, "dollars": 0.0}, "seen": seen, "batch": batch}


def _write_5f(scratch, it: dict, material: dict) -> dict:
    """write_text_onecall on one letter (`_write_5d`, column A2's writer), its calls with the rows a batch answered
    (--batch, issue 1385: a replayed request writes no row of its own, so the step's cost is counted from them)."""
    mark = _replay_mark()
    rec = _write_5d(scratch, it, material, "A2", None)
    return rec if rec.get("failure") else {**rec, "calls": _with_replayed(rec.get("calls"), mark)}


def _letter_5f(scratch, it: dict, material: dict, topics: dict, corpus, reader, column: str, steps: Steps,
               old: dict | None, prompt_hash: str) -> dict:
    """One letter of round 5f: write_text_onecall on the column's material, or a baseline's draft read back (`old`) and
    kept as a step with no call; then its first draft through the code checks. No reader, no revise. {column, prompt,
    material, kept_from, prompt_hash, write, versions {draft}, failure}."""
    name = it["item"]
    if (saved := steps.entry(column, name)) is not None:
        return saved
    steps.start(column, name)
    entry = {"column": column, "prompt": writer.ONECALL_PROMPT,
             "material": "--topics" if column == F_COLUMN else "config/topics.yaml",
             "kept_from": (old or {}).get("kept_from"),
             "prompt_hash": (old or {}).get("prompt_hash") if old else prompt_hash,
             "write": None, "versions": {}, "failure": None}
    try:
        entry["write"] = steps.kept(column, name, "write") or steps.keep(
            column, name, "write", old["write"] if old else _written("write", _write_5f(scratch, it, material)))
        body = ((entry["write"].get("reply") or {}).get("text") or "").strip()
        ctx = _context(it, material, topics, corpus, reader, _plan_5d(entry), [])
        entry["versions"]["draft"] = _first_draft(it, body, ctx)
    except llm.BenchPending:
        raise
    except StepBroke as e:
        entry["write"] = e.record or {"failure": e.failure, "reply": None, "calls": []}
        entry["failure"] = {**e.failure, "stage": STEP_NAMES.get(e.step, e.step)}
        steps.fail(column, name, e.step, e.failure)
        return entry
    except Exception as e:                           # a failed call: where the letter was lost, shown (issue 1272)
        entry["failure"] = {**_failed(e), "stage": STEP_NAMES["write"]}
        steps.fail(column, name, "write", _failed(e))
        return entry
    steps.done(column, name, entry)
    return entry


def _reply_5f(entry: dict | None) -> dict:
    return (((entry or {}).get("write") or {}).get("reply") or {})


def lead_5f(entry: dict | None) -> list[str]:
    """A letter's lead ids, as its reply holds them."""
    lead = _reply_5f(entry).get("lead") or {}
    return [str(w) for w in (lead.get("work") or []) if w] if isinstance(lead, dict) else []


def weighed_5f(entry: dict | None) -> list[str]:
    """The ids a letter's reply weighed, in its order, once each."""
    got = _reply_5f(entry).get("weighed") or []
    return list(dict.fromkeys(str(w.get("work")) for w in got if isinstance(w, dict) and w.get("work")))


def rests_5f(entry: dict | None) -> list[str]:
    """The ids a letter rests on: its lead and its `also`."""
    also = _reply_5f(entry).get("also") or {}
    return list(dict.fromkeys(lead_5f(entry) + ([str(w) for w in also.get("work") or [] if w]
                                               if isinstance(also, dict) else [])))


def before_own_work(text: str | None) -> int:
    """The sentences on what Northwind was before his own work: in each paragraph that names Northwind, the sentences from
    the first that names it up to the first that speaks of him (I, my, me), counted in Python."""
    n = 0
    for para in re.split(r"\n\s*\n", text or ""):
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(para.split())) if s]
        start = next((i for i, s in enumerate(sentences) if "northwind" in s.lower()), None)
        if start is None:
            continue
        for s in sentences[start:]:
            if FIRST_PERSON.search(s):
                break
            n += 1
    return n


def evenness_5f(items: list[dict], results: dict, finals: dict, ids: dict) -> dict:
    """The evenness counts of TEST.md, in Python, for each column: the leads across its letters, the tellings of its
    material weighed at least once and those never weighed, the lead of each research role and whether it rests on a
    paper, the sentences on what Northwind was before his own work, and for each front-end role what it rests on and
    whether that is topic:panels. `ids`, each column's {id: the projects it rests on}."""
    out = {}
    for column in COLUMNS_5F:
        letters = [(it, results[(column, it["item"])]) for it in items
                   if (column, it["item"]) in results and not results[(column, it["item"])].get("failure")]
        if not letters:
            continue
        known = ids[column]
        leads: dict = {}
        for _, e in letters:
            for w in lead_5f(e) or ["none"]:
                leads[w] = leads.get(w, 0) + 1
        tellings = [i for i in known if i.startswith("topic:")]
        weighed = {w for _, e in letters for w in weighed_5f(e)}
        research = {}
        for it, e in letters:
            if it["item"] not in RESEARCH_5F:
                continue
            lead = lead_5f(e)
            research[it["item"]] = {"lead": lead, "paper": any(p in PAPER_PROJECTS for w in lead
                                                               for p in known.get(w) or [])}
        northwind = {it["item"]: before_own_work((finals.get((column, it["item"], "draft")) or {}).get("text"))
                   for it, _ in letters}
        front = {}
        for it, e in letters:
            if it["item"] not in FRONT_ITEMS:
                continue
            rests = rests_5f(e)
            front[it["item"]] = {"rests_on": rests, "panels": PANELS in rests,
                                 "on_panels_project": [w for w in rests if PANELS_PROJECT in (known.get(w) or [])]}
        out[column] = {"letters": len(letters), "leads": dict(sorted(leads.items(), key=lambda kv: (-kv[1], kv[0]))),
                       "tellings": len(tellings), "weighed": sorted(w for w in weighed if w in tellings),
                       "never_weighed": [t for t in tellings if t not in weighed], "research": research,
                       "northwind_before": northwind, "northwind_total": sum(northwind.values()), "front_end": front}
    return out


def blind_5f(items: list[dict], results: dict, finals: dict, rng: random.Random) -> tuple[dict, dict]:
    """Round 5f's page and its key (issue 1350, item 6). The page: one role at a time, its posting on top, then its
    baseline and F letters, the first drafts, in a random order under X and Y, nothing of the plan, the material or the
    column. The key, apart: which label is which column, and each letter's lead and `weighed` where its reply holds
    them, its prompt hash and where a baseline was read back from."""
    page = {"round": "5f", "items": []}
    key = {"round": "5f", "columns": {BASE_COLUMN: "write_text_onecall.md on config/topics.yaml",
                                      F_COLUMN: "write_text_onecall.md on the --topics file"}, "items": {}}
    for it in items:
        columns = []
        for column in COLUMNS_5F:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            v = finals.get((column, it["item"], "draft"))
            view = _letter_view(v) if v else {"text": None, "lost": lost_said(entry["failure"]) if entry.get("failure")
                                              else "not written"}
            columns.append((column, view, entry))
        rng.shuffle(columns)
        page["items"].append({"item": it["item"], "company": it["company"], "title": it["title"],
                              "posting": mindset.posting_text(it["jd"])["text"],
                              "question": it["text"]["label"], "limit": writer.limit_said(it["text"]["limit"]),
                              "letters": [{"letter": n, **view} for n, (_, view, _) in zip(LABELS_5F, columns)]})
        key["items"][it["item"]] = {
            n: {"column": column, "lead": _reply_5f(entry).get("lead"), "weighed": _reply_5f(entry).get("weighed"),
                "prompt_hash": entry.get("prompt_hash"), **({"kept_from": entry["kept_from"]}
                                                            if entry.get("kept_from") else {})}
            for n, (column, _, entry) in zip(LABELS_5F, columns)}
    return page, key


def report_5f(items: list[dict], results: dict, finals: dict, even: dict, f_hash: str, scratch, out: TextIO) -> dict:
    """What round 5f prints (issue 1350, item 6): each letter's words, failing checks, lead and prompt hash, a baseline
    whose prompt hash differs from F's named; the evenness counts for each column; the cost by prompt."""
    differs = []
    for it in items:
        print(f"{it['item']} {it['company']}, {it['title']}:", file=out)
        for column in COLUMNS_5F:
            entry = results.get((column, it["item"]))
            if entry is None:
                continue
            if entry.get("failure"):
                print(f"  {column}: {lost_said(entry['failure'])}", file=out)
                continue
            v = finals[(column, it["item"], "draft")]
            fails = [f for f in v["flags"] if f.get("kind") == "fails"]
            line = (f"  {column}: {v['words']} words, {len(fails)} failing check{'' if len(fails) == 1 else 's'}; "
                    f"lead {', '.join(lead_5f(entry)) or 'none'}; prompt {entry.get('prompt_hash') or 'unknown'}")
            if entry.get("kept_from"):
                line += f"; read back from {entry['kept_from']}"
            if column == BASE_COLUMN and entry.get("prompt_hash") != f_hash:
                differs.append(f"{it['item']} ({entry.get('kept_from') or 'written'})")
                line += f"; not F's prompt ({f_hash})"
            print(line, file=out)
    if differs:
        print(f"baselines whose prompt hash differs from F's ({f_hash}): {', '.join(differs)}", file=out)
    for column, e in even.items():
        print(f"evenness, {column} ({e['letters']} letters):", file=out)
        print(f"  leads: {', '.join(f'{w} {n}' for w, n in e['leads'].items())}", file=out)
        print(f"  tellings weighed at least once: {len(e['weighed'])} of {e['tellings']}; never weighed: "
              f"{', '.join(e['never_weighed']) or 'none'}", file=out)
        for item, r in e["research"].items():
            print(f"  {item}, research: lead {', '.join(r['lead']) or 'none'}; the paper leads: "
                  f"{'yes' if r['paper'] else 'no'}", file=out)
        print(f"  sentences on what Northwind was before his own work: {e['northwind_total']} "
              f"({', '.join(f'{i} {n}' for i, n in e['northwind_before'].items() if n) or 'none in any letter'})", file=out)
        for item, r in e["front_end"].items():
            print(f"  {item}, front end: rests on {', '.join(r['rests_on']) or 'nothing'}; topic:panels: "
                  f"{'yes' if r['panels'] else 'no'}", file=out)
    rows = scratch.execute("SELECT prompt, COUNT(*), COALESCE(SUM(cost), 0) FROM llm_call GROUP BY prompt ORDER BY prompt")
    for prompt, n, cost in rows:
        print(f"  {prompt}: {n} call{'' if n == 1 else 's'}, ${cost:.4f}", file=out)
    return {"evenness": even, "prompt_differs": differs}


def _run_5f(units: list[tuple[dict, str]], one: Callable[[dict, str], dict], steps: Steps, scratch, pol: dict, *,
            cap: float, batch: bool, resumed: bool, api, sleep, out: TextIO) -> tuple[dict, str | None]:
    """Every letter of round 5f, `one(item, column)` each: at once, the first that breaks or stops the run ending it;
    or, with `batch` (issue 1385), in rounds as _run_passes runs them, write_text_onecall's requests held for the bench's
    own batches, each round every unfinished letter from its start until it waits on a request, what waits sent as one
    batch, and again once it ended. A letter that breaks lets the round in flight finish, its answered requests read and
    kept, and sends no new batch. On a resume, a batch an earlier run sent and never read (`_finish_in_flight`) is read
    first, so its answered requests are not sent again. ({(column, item): entry}, why it stopped)."""
    results: dict = {}
    if not batch:
        for it, column in units:
            results[(column, it["item"])] = got = one(it, column)
            if steps.broken or _stop_reason((got.get("failure") or {}).get("reason")):
                break
        return results, None
    looked = not resumed
    with llm.bench_batched((writer.ONECALL_PROMPT,)) as held:
        while True:
            held["pending"] = {}
            for it, column in units:
                if (column, it["item"]) in results:
                    continue
                try:
                    results[(column, it["item"])] = got = one(it, column)
                except llm.BenchPending:
                    continue
                if _stop_reason((got.get("failure") or {}).get("reason")):
                    return results, None
            if not held["pending"] or steps.broken:
                return results, None
            if not looked:                           # a resume: the batch in flight read before a new one is sent
                looked = True
                if _finish_in_flight(scratch, pol, held, api=api or llm.client(), sleep=sleep, out=out):
                    continue
            if refused := _batch_ready(scratch, pol, cap, held):
                return results, refused
            if refused := _send_batch(scratch, pol, held, api=api or llm.client(), sleep=sleep, out=out):
                return results, refused


def _finish_in_flight(scratch, pol: dict, held: dict, *, api, sleep, out: TextIO) -> int:
    """A resumed batched run's batches still `sent` in its scratch.db (a run stopped while one was out, issue 1385):
    each looked at until it ends, and each of its results whose request the run holds now kept as `_send_batch` keeps
    it (llm.bench_result), its row written at the batch price, so the request replays and is never sent or paid again.
    A result the run no longer asks is left; a batch the API can't find is marked canceled. How many it answered."""
    answered = 0
    for row in scratch.execute("SELECT id, api_id FROM batch WHERE state = 'sent' ORDER BY id").fetchall():
        state = "ended"
        try:
            while api.messages.batches.retrieve(row["api_id"]).processing_status != "ended":
                sleep(BATCH_LOOK)
            got = 0
            for entry in api.messages.batches.results(row["api_id"]):
                if entry.custom_id in held["pending"] and entry.custom_id not in held["answers"]:
                    llm.bench_result(scratch, pol, entry.custom_id, row["id"], entry.result)
                    got += 1
            answered += got
            print(f"  batch {row['api_id']}, in flight when the run stopped, read: {got} of the requests it holds now "
                  "answered", file=out, flush=True)
        except Exception as e:                       # gone, or not this API's: nothing of it is read
            state = "canceled"
            print(f"  batch {row['api_id']}, in flight when the run stopped, can't be read ({type(e).__name__}); its "
                  "requests go in a new batch", file=out, flush=True)
        with db.transaction(scratch):
            db.update(scratch, "batch", row["id"], {"state": state, "ended_at": dt.datetime.now(dt.timezone.utc)
                                                    .strftime("%Y-%m-%dT%H:%M:%SZ")})
    return answered


def _bench_5f(*, path, label, go, cap, chosen, root, out, first_run_all, seed, only, topics_path, from_5d, from_5e,
              baseline, _resumed, _gate, batch: bool = False, api=None, sleep=time.sleep) -> int:
    """cli bench-whole --test 5f (issue 1350; §2.6, The whole-text writer's bench, round 5f): see the section's head.
    The estimate prints first; nothing is sent without --go and --cap, refused above it or past the day's room, no call
    starts that could take the run past it, a paid --go needs a passed rehearsal of the same command, and --resume
    continues a run, adding the items it did not run, as for every bench-whole run. A --topics file that fails to load,
    an application the copy doesn't hold and a baseline record missing each refuse before anything is sent. With `batch`
    (issue 1385), write_text_onecall's calls go through the bench's own batches at the batch price (`_run_5f`), and a
    resume of a batched run continues in batch."""
    from jobagent import refresh
    from jobagent import topics as topics_file
    from jobagent.agents import tailor
    root = Path(root)
    label = label or f"whole-5f-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if cap is not None and cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    chosen = dict(chosen or {})
    if unknown := sorted(set(chosen) - set(ROUND5F_APPS) - set(RESEARCH_5F)):
        print(f"--item names {', '.join(unknown)}, not items of round 5f; nothing read or sent", file=out)
        return 1
    if only and (unknown := sorted(set(only) - set(rows_5f(chosen)))):
        print(f"--only names {', '.join(unknown)}, not items of round 5f (a research item needs --item "
              f"<item>=<application id>); nothing read or sent", file=out)
        return 1
    framed_path, refused = topics_5f(topics_path)
    if refused:
        print(f"{refused}; nothing read or sent", file=out)
        return 1
    with llm.overlaid(THINKING_5D):
        pol = llm.policy()
        if missing := llm.writer_entry_errors(pol, (writer.WRITE_PROMPT,)):
            print(f"policy lacks {', '.join(missing)}: add each under policy: in config/profile.yaml (DESIGN.md §18); "
                  "nothing read or sent", file=out)
            return 1
        pairs = [(pol["models"][writer.WRITE_PROMPT], pol["effort"][writer.WRITE_PROMPT])]
        if refused := _refusal(pol, label, root, pairs, path, existing=_resumed is not None):
            print(refused, file=out)
            return 1
        try:                                         # Jev reads his voice rules on every letter
            llm.price(pol, llm.JEV_MODEL)
        except Exception as e:
            print(f"{e}: Jev reads his voice rules on each letter; nothing read or sent", file=out)
            return 1
        if refused := _gateway_refusal():
            print(f"{refused}: Jev's voice rules are gateway calls", file=out)
            return 1
        try:
            today = topics_file.load()
        except (OSError, ValueError) as e:
            print(f"config/topics.yaml can't be read: {e}; nothing read or sent", file=out)
            return 1
        try:                                         # the framed file, loaded and checked as the live file is
            framed = topics_file.load(framed_path) if framed_path else today
        except Exception as e:                       # a refusal, or a file that is no YAML map at all
            print(f"--topics {topics_path} can't be read: {e}; nothing read or sent", file=out)
            return 1
        sha = hashlib.sha256((framed_path or topics_file.TOPICS).read_bytes()).hexdigest()
        if _resumed is not None and (was := (_resumed["run"].get("topics") or {}).get("sha256")) and was != sha:
            print(f"--resume {label}: its topics file was {was[:12]}, and {framed_path or topics_file.TOPICS} is "
                  f"{sha[:12]} now: the run's letters would rest on two materials; nothing read or sent", file=out)
            return 1
        ledger_ = mindset.load_ledger()
        materials = {BASE_COLUMN: writer.material(ledger_, today), F_COLUMN: writer.material(ledger_, framed)}
        topics_of = {BASE_COLUMN: today, F_COLUMN: framed}
        f_hash = llm.prompt_hash(llm.load(writer.ONECALL_PROMPT)[0])
        if (src := _source(path, out)) is None:
            return 1
        try:
            version = src.execute("PRAGMA user_version").fetchone()[0]
            research, refused_rows = research_rows_5f(src, chosen)
            rows = tuple(r for r in (*ROUND5F, *research) if not only or r[0] in only)
            found = {k: v for k, v in chosen.items() if k in {r[0] for r in rows}}
            items, more = ([], []) if refused_rows else whole_items(
                src, rows, {**{k: v for k, v in ROUND5F_APPS.items() if k in {r[0] for r in rows}}, **found})
            refused_rows += more
            old = {}
            if not refused_rows:
                old, refused_rows = baselines_5f(root, {"5d": from_5d, "5e": from_5e}, items)
            if refused_rows:
                print("refused, nothing sent:", file=out)
                for line in refused_rows:
                    print(f"  {line}", file=out)
                return 1
            items, first = first_run(items, (writer.ONECALL_PROMPT,), path=path, root=root, everything=first_run_all,
                                     out=out, unit="letter", name=lambda it: f"{it['item']} ({it['company']})")
            broken: list[str] = []
            seen = whole_history(src, records=records_of(root), broken=broken)
            units = units_5f(items, old, baseline)
            kept_steps = {(BASE_COLUMN, i): {"write"} for i in old}
            if _resumed is not None:
                units, resumed_steps = resume_units(_resumed["records"], units, True, out, STEP_ORDER_5F)
                if not units:
                    print(f"bench-whole --resume {label}: every item is clean; nothing to run, nothing sent", file=out)
                    return 0
                kept_steps = {k: kept_steps.get(k, set()) | v for k, v in resumed_steps.items()}
            guess = estimate_5f(items, pol, materials, seen, units=units, kept=kept_steps, batch=batch)
            no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects to spend", bound="about")
        finally:
            src.close()
        e, w = guess["expected"], guess["worst"]
        what = (f"round 5f, cover letters by write_text_onecall, first drafts only, column F on "
                f"{framed_path or topics_file.TOPICS} (sha256 {sha[:12]}), the baseline read back"
                + (" or written on config/topics.yaml" if baseline else ""))
        if _resumed is not None:
            what = f"{what}, resumed: {len(units)} of its letters to finish"
        print(f"bench-whole {label}: {what} on {len(items)} items ({', '.join(it['item'] for it in items)}); thinking "
              f"adaptive, effort high, max_tokens {pol['max_tokens'][writer.WRITE_PROMPT]:,}, on "
              f"{pol['models'][writer.WRITE_PROMPT]}", file=out)
        s = seen.get(writer.WRITE_PROMPT)
        more = f", and {THINKING_OUT:,} thinking more a call" if thinking_out(s) else ""
        print(f"  {history_line(writer.WRITE_PROMPT, s)}{more}", file=out)
        if old:
            print(f"  {len(old)} baseline drafts read back, kept steps that cost nothing", file=out)
        if not baseline and (bare := [it["item"] for it in items if it["item"] in RESEARCH_5F]):
            print(f"  {', '.join(bare)}: no baseline without --baseline", file=out)
        print_broken(broken, out)
        batched = (", write_text_onecall's at the batch price, through the bench's own batches; Jev's at once over the "
                   "gateway" if batch else "")
        print(f"  about {e['calls']:,.1f} calls and {e['output']:,.0f} output tokens, Jev's voice rules beside them, "
              f"about ${e['dollars']:.2f}; at most {w['calls']:,.0f} calls, {w['output']:,.0f} output, "
              f"${at_most(guess):.2f} (the writer asked twice, every reply at its max_tokens, nothing cached){batched}",
              file=out)
        print_first(first, out)
        if not go:
            print("nothing sent: run again with --go --cap <dollars> to spend it", file=out)
            return 0
        if cap is None:
            print("refused: --go runs only with --cap <dollars>; nothing sent", file=out)
            return 1
        if e["dollars"] > cap:
            print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
            return 1
        if no_room:
            print(f"refused: {no_room}. Nothing sent.", file=out)
            return 1
        fingerprint = _sig(items, old, sha)          # the baselines read back and the material too
        rehearsal = llm.REHEARSAL if isinstance(llm.REHEARSAL, Rehearsal) else None
        if rehearsal is not None:
            rehearsal.fingerprint = fingerprint
            rehearsal.estimate = {"expected": e["dollars"], "at_most": at_most(guess), "cap": cap}
        if _gate is not None and (refused := rehearsal_refusal(root, _gate, fingerprint)):
            print(refused, file=out)
            return 1
        print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
        folder = root / label
        steps_saved, spent_before = {}, 0.0
        if _resumed is not None:
            run, steps_saved = _resumed["run"], _resumed["records"]
            seed = _resumed["seed"] if seed is None else seed
            run.pop("stopped", None)
            run["items"] = list(dict.fromkeys([*run.get("items", []), *(it["item"] for it in items)]))
            run["chosen"] = {**(run.get("chosen") or {}), **chosen}
            run["baseline"] = bool(run.get("baseline") or baseline)
            run.setdefault("resumes", []).append({
                "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "batch": batch,
                "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap},
                "texts": [f"{c}/{it['item']}" for it, c in units], "spent_before": run.get("spent", 0)})
            run["batch"] = bool(run.get("batch") or batch)
        else:
            folder.mkdir(parents=True)
            seed = random.SystemRandom().randrange(2 ** 32) if seed is None else seed
            run = {"kind": "whole", "test": "5f", "label": label, "source": str(path), "source_user_version": version,
                   "batch": batch, "lines": THINKING_5D, "from_5d": from_5d, "from_5e": from_5e, "baseline": baseline,
                   "topics": {"path": str(framed_path or topics_file.TOPICS), "given": topics_path, "sha256": sha},
                   "models": {writer.ONECALL_PROMPT: pol["models"][writer.WRITE_PROMPT]},
                   "columns": {BASE_COLUMN: "write_text_onecall on config/topics.yaml",
                               F_COLUMN: "write_text_onecall on the --topics file"},
                   "prompt_hashes": {writer.ONECALL_PROMPT: f_hash},
                   "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap, "seen": seen},
                   "items": [it["item"] for it in items], "first_run": first, "chosen": dict(chosen)}
        scratch = scratch_db(folder)
        llm.connection_failures, llm.rate_limited = 0, False
        stop = None
        try:
            db.migrate(scratch)
            if _resumed is None:
                run["created_at"] = db.now(scratch)
            spent_before = _run_spent(scratch)
            _write_run(folder, run)
            corpus, reader = tailor.Corpus(), tailor.names_reader(scratch, None)
            steps = Steps(folder, scratch, steps_saved, out, named=True)
            run_cap = math.inf if rehearsal is not None else spent_before + cap
            with llm.overlaid({llm.SPEND_CAP: run_cap}):
                results, refused = _run_5f(
                    units, lambda it, column: _letter_5f(scratch, it, materials[column], topics_of[column], corpus,
                                                         reader, column, steps, old.get(it["item"])
                                                         if column == BASE_COLUMN else None, f_hash),
                    steps, scratch, pol, cap=run_cap, batch=batch, resumed=_resumed is not None,
                    api=api if api is not None else RehearsedBatches() if rehearsal is not None else None, sleep=sleep,
                    out=out)
                for (column, item), entry in list(results.items()):
                    if (got := steps.entry(column, item)) is not None:
                        results[(column, item)] = got
                for (column, item), rec in steps.records.items():   # a resume's clean letters, from their records
                    if rec.get("clean") and (column, item) not in results:
                        results[(column, item)] = rec["entry"]
                stop = refused or next((s for s in (_stop_reason((r.get("failure") or {}).get("reason"))
                                                    for r in results.values()) if s), None) \
                    or (steps.broken[0] if steps.broken else None)
                every = {it["item"]: it for it in items}
                if _resumed is not None:             # the items an earlier stage ran, read again for the page
                    earlier = [i for i in run["items"] if i not in every]
                    if earlier:
                        src = db.read_only(path)
                        try:
                            research, _ = research_rows_5f(src, run["chosen"])
                            back, _ = whole_items(src, tuple(r for r in (*ROUND5F, *research) if r[0] in earlier),
                                                  {**{k: v for k, v in ROUND5F_APPS.items() if k in earlier},
                                                   **{k: v for k, v in run["chosen"].items() if k in earlier}})
                        finally:
                            src.close()
                        every.update({it["item"]: it for it in back})
                order = [every[i] for i in rows_5f(run["chosen"]) if i in every]
                finals = {}
                for (column, item), entry in results.items():
                    it = every.get(item)
                    if it is None or not entry.get("versions"):
                        continue
                    ctx = _context(it, materials[column], topics_of[column], corpus, reader, _plan_5d(entry), [])
                    made = steps.finals(column, item, _sig(entry["versions"], _plan_5d(entry)),
                                        lambda it=it, entry=entry, ctx=ctx: {
                                            n: _version(scratch, it, v, _plan_5d(entry), ctx, pol, voice=True)
                                            for n, v in entry["versions"].items()})
                    for n, v in made.items():
                        finals[(column, item, n)] = v
                page, key = blind_5f(order, results, finals, random.Random(seed))
                (folder / "round-5f.json").write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n",
                                                      encoding="utf-8")
                (folder / "round-5f-key.json").write_text(json.dumps({**key, "seed": seed}, ensure_ascii=False,
                                                                     indent=1) + "\n", encoding="utf-8")
                (folder / "whole.json").write_text(json.dumps({
                    "test": "5f", "items": {f"{c}/{i}": e for (c, i), e in results.items()},
                    "finals": {f"{c}/{i}/{n}": v for (c, i, n), v in finals.items()}}, ensure_ascii=False, indent=1,
                    default=str) + "\n", encoding="utf-8")
                even = evenness_5f(order, results, finals, {c: materials[c]["ids"] for c in COLUMNS_5F})
                run["totals"] = report_5f(order, results, finals, even, f_hash, scratch, out)
            run["spent"] = _run_spent(scratch)
            run["seed"] = seed
            if stop:
                run["stopped"] = stop
                print(f"stopped: {stop}; spent ${run['spent'] - spent_before:.2f}; what ran is in {folder}"
                      + (f"; continue it with --resume {label}" if steps.broken else ""), file=out)
        finally:
            scratch.close()
            _write_run(folder, run, final=True)
        print(f"spent ${run.get('spent', 0) - spent_before:.2f}. The records: {folder}", file=out)
        return 1 if stop else 0


# ---------------------------------------------------------------- bench-whole --rehearse: a free rehearsal (issue 1300)
#
# docs/architecture.md §2.6, The whole-text writer's bench, A free rehearsal: the whole command run on the real copy with
# every model's reply built from its schema (llm.REHEARSAL), nothing sent, no key's call made and no row priced, through
# the same parsing, checks, mends, records, pages and resume bookkeeping as the paid run, in a folder of its own under
# out/bench/rehearsals/. It refuses where the paid run would. Each step prints what the paid run will call there, its
# input and its max_tokens beside the most tokens a reply of that prompt has taken in the copy's history. A rehearsal
# that passes is kept in out/bench/rehearsals.json, by the command, the commit and the copy; --go refuses unless one of
# the same command passed on the same commit and copy within REHEARSAL_HOURS.

REHEARSALS_DIR = "rehearsals"                        # out/bench/rehearsals/<stamp>/: a rehearsal's own root
REHEARSALS_FILE = "rehearsals.json"                  # out/bench/rehearsals.json: each rehearsal that passed
REHEARSAL_HOURS = 24                                 # how long a passed rehearsal lets the same --go run
REHEARSED_TEXT = "Rehearsal sentence for {key}, which no model wrote."
REHEARSED_AGAIN = "Rehearsal redraft for {key}, written again as the reviewer asked."
REHEARSED_REDO = "rehearsal: the reviewer asks one redraft, so the redraft and its review run too"


def _most_seen(path: str | Path) -> dict:
    """{prompt: (the most output tokens any call of it or its nearest prompt took in the copy, that prompt)}, for each
    prompt of WHOLE_NEAREST that has history."""
    out = {}
    if not Path(path).is_file():
        return out
    with contextlib.closing(db.read_only(path)) as src:
        for name, nearest in WHOLE_NEAREST.items():
            for prompt in nearest:
                most = src.execute("SELECT MAX(tokens_out) FROM llm_call WHERE prompt = ?", (prompt,)).fetchone()[0]
                if most is not None:
                    out[name] = (int(most), prompt)
                    break
    return out


class Rehearsal:
    """The stand-in llm.rehearsing takes (issue 1300): each reply built from its reply model's schema, the plainest
    valid values (llm.sample_of), with what each prompt's own checks need: pass 1 answers the key it is asked, `draft`,
    a division of the form on its first call and one sentence that cites the job; the reviewer asks one redraft of a
    first draft and gives an `unsupported` note on its first sentence, so the redraft, its review, the mends and the
    last review all run; Jev answers no to every question. Each reply is built at its prompt's expected tokens, the
    history's mean, never past its max_tokens, or its max_tokens, as estimate_whole takes it. `would` is what the calls
    would cost at those tokens and `worst` at their max_tokens, both printed and neither counted toward the cap: the cap
    is checked as the paid run's start checks it (issue 1320); `calls` the calls not yet printed beside a step."""

    def __init__(self, pol: dict, expected: dict, most_seen: dict):
        self.pol, self.expected, self.most_seen = pol, expected, most_seen
        self.would, self.worst, self.calls, self.made, self.risks = 0.0, 0.0, [], 0, []
        self.fingerprint = None                      # the items the run read, set by _bench_whole once it found them
        self.estimate = None                         # the paid run's start check, {expected, at_most, cap}, set there too

    def _price(self, model: str, tokens_in: int, tokens_out: int, batch: bool) -> float | None:
        try:
            return llm.cost(self.pol, model, tokens_in=tokens_in, tokens_out=tokens_out) \
                * (llm.BATCH_PRICE_FACTOR if batch else 1)
        except Exception:                            # a model with no price: the run's own check refuses it
            return None

    def _note(self, prompt: str, model: str, tokens_in: int, max_tokens: int | None, batch: bool = False) -> int:
        tokens_out = int(self.expected.get(prompt) or max_tokens or 0)
        if max_tokens:
            tokens_out = min(tokens_out, max_tokens)
        cost = self._price(model, tokens_in, tokens_out, batch)
        most = self._price(model, tokens_in, max_tokens or tokens_out, batch)
        self.would += cost or 0.0
        self.worst += most or 0.0
        self.made += 1
        self.calls.append({"prompt": prompt, "model": model, "tokens_in": tokens_in, "max_tokens": max_tokens,
                           "tokens_out": tokens_out, "cost": cost, "most": most})
        return tokens_out

    def claude(self, prompt, *, model, reply, fields, filled, max_tokens):
        value = llm.sample_of(llm.output_schema(reply))
        if prompt in (writer.WRITE_PROMPT, writer.ONECALL_PROMPT, writer.SPLIT_PROMPT):
            value = self._write(value, fields)
        if prompt in (writer.SELECT_PROMPT, writer.ONECALL_PROMPT):   # the choice (issue 1329): a piece he has, every text
            value = self._choose(value, fields)
        if prompt == writer.REVISE_PROMPT:          # the revise keeps the draft: nothing of the letter is built
            value.update(keep=True, body="", comments=[{"took": False, "why": "a rehearsal keeps the draft"}])
        tokens_out = self._note(prompt, model, len(filled.encode()) // 4, max_tokens, batch=llm.BENCH_BATCH is not None)
        return {"model": model, "text": json.dumps(value, ensure_ascii=False), "stop_reason": "end_turn",
                "tokens_in": len(filled.encode()) // 4, "tokens_out": tokens_out}

    @staticmethod
    def _write(value: dict, fields: dict) -> dict:
        key = re.search(r"^key: (\S+)", fields["asked"], re.M)[1]
        again = (fields.get("revision") or writer.NONE).strip() != writer.NONE
        value.update(key=key, outcome="draft", asks="what the question asks", point="the rehearsal's one point",
                     choice={"keeps": "the one sentence", "drops": ""},
                     text=f"{(REHEARSED_AGAIN if again else REHEARSED_TEXT).format(key=key)} [{writer.JOB}]")
        if (fields.get("division") or "").strip() == writer.NONE_YET:
            value["division"] = [{"key": k, "takes": "its own part"}
                                 for k in re.findall(r"^- key: (\S+?), kind:", fields.get("form") or "", re.M)]
        return value

    @staticmethod
    def _choose(value: dict, fields: dict) -> dict:
        """A choice that passes its checks (issue 1329): the first telling of the material as the lead, a line for
        every text of the form, on a form's first call; later calls of the one-call writer make none."""
        if (fields.get("division") or writer.NONE_YET).strip() != writer.NONE_YET:
            return value
        first = re.search(r"^id: (\S+)", fields.get("tellings") or "", re.M)
        lead = [f"topic:{first[1]}"] if first else []
        value.update(job="the rehearsal's job", lead={"work": lead, "why": "the rehearsal's reason"},
                     division=[{"key": k, "work": lead, "takes": "its own part"}
                               for k in re.findall(r"^- key: (\S+?), kind:", fields.get("form") or "", re.M)])
        return value

    def outside(self, prompt, *, model, reply, body, max_tokens):
        value = llm.sample_of(llm.output_schema(reply))
        user = body["messages"][-1]["content"]
        if prompt == writer.READ_LETTER_PROMPT:      # one comment on the letter, so the revise runs (issue 1329)
            value.update(comments=[{"about": writer.WHOLE_LETTER, "comment": "a rehearsal's comment"}])
        if prompt == writer.READ_PROMPT:
            key = re.search(r"key: (\S+)", user.split("## The draft", 1)[-1])
            draft = user.split("## The draft", 1)[-1].split("\ntext:\n\n", 1)
            text = draft[1].split("\n## ", 1)[0] if len(draft) == 2 else ""
            runs = writer.sentences(text)
            first = writer.plain(runs[0]["text"]) if runs else ""
            value.update(key=key[1] if key else "", says="the rehearsal's point", answers="yes",
                         redo="" if "Rehearsal redraft" in text else REHEARSED_REDO,
                         notes=[{"sentence": first, "kind": "unsupported", "why": "a rehearsal's note",
                                 "do": "say only what his material holds"}] if first else [])
        size = len(json.dumps(body).encode())
        tokens_out = self._note(prompt, model, size // 4, max_tokens)
        return {"model": model, "status": 200, "body": {
            "model": model, "choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)},
                                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": size // 4, "completion_tokens": tokens_out}}}

    def decide(self, prompt, *, model, body):
        answers = {}
        for name, q in body["questions"].items():
            if q["type"] == "noul":
                answers[name] = {"type": "noul", "noul": 0.0}
            else:
                criteria = list(q["criteria"])
                answers[name] = {"type": "choice", "choice": criteria[-1], "confidence": 1.0,
                                 "probabilities": {c: 1.0 if c == criteria[-1] else 0.0 for c in criteria}}
        size = len(json.dumps(body).encode())
        self._note(prompt, model, size // 4, None)
        return {"model": model, "status": 200, "body": {"answers": answers,
                                                        "usage": {"input_tokens": size // 4, "output_tokens": 0}}}

    def print_step(self, said: str, out: TextIO) -> None:
        """The calls since the last step, each with its input and max_tokens beside the most its prompt has taken, the
        prompt's own history where it has one, a different prompt's named as such (issue 1320); then the step's cost at
        the expected tokens and its worst case, every reply at its max_tokens."""
        calls, self.calls = self.calls, []
        if not calls:
            return
        for c in calls:
            if c["prompt"].startswith("jev_") or c["max_tokens"] is None:
                continue
            seen = self.most_seen.get(c["prompt"])
            line = (f"  {said}: {c['prompt']} on {c['model']}, about {c['tokens_in']:,} tokens in, max_tokens "
                    f"{c['max_tokens']:,}; ")
            if seen is None:
                line += "no reply of it or its nearest prompts in the copy's history"
            else:
                other = seen[1] != c["prompt"]
                whose = (f"{seen[1]}, a different prompt ({c['prompt']} has no history in the copy)," if other
                         else f"{seen[1]}")
                line += f"the most a reply of {whose} took in the copy, {seen[0]:,} tokens"
                if seen[0] >= c["max_tokens"]:
                    line += " -- at or past its max_tokens: a reply may be cut"
                    self.risks.append(f"{said}: {c['prompt']} on {c['model']}"
                                      + (f", from {seen[1]}'s history, a different prompt's" if other else ""))
            print(line, file=out)
        cost = sum(c["cost"] or 0.0 for c in calls)
        most = sum(c["most"] or 0.0 for c in calls)
        print(f"  {said}: about ${cost:.4f} at the expected tokens, at most ${most:.4f} with every reply at its "
              "max_tokens", file=out)


class RehearsedBatches:
    """The Batches API under a rehearsal (issue 1300): each held request answered at once by the reply the rehearsal
    built for it when it was held, so --batch's rounds, rows and replays run as a paid run's, nothing sent."""

    def __init__(self):
        self.batches: dict[str, list[str]] = {}

    def create(self, requests):
        api_id = f"rehearsal_{len(self.batches) + 1}"
        self.batches[api_id] = [r["custom_id"] for r in requests]
        return SimpleNamespace(id=api_id)

    def retrieve(self, api_id):
        return SimpleNamespace(processing_status="ended")

    def results(self, api_id):
        out = []
        for key in self.batches[api_id]:
            got = llm.BENCH_BATCH["pending"][key]["rehearsed"]
            message = SimpleNamespace(
                content=[SimpleNamespace(type="text", text=got["text"])], stop_reason=got["stop_reason"],
                usage=SimpleNamespace(input_tokens=got["tokens_in"], output_tokens=got["tokens_out"],
                                      cache_read_input_tokens=0, cache_creation_input_tokens=0, cache_creation=None))
            out.append(SimpleNamespace(custom_id=key, result=SimpleNamespace(type="succeeded", message=message)))
        return out


def commit_now() -> str | None:
    """The checkout's commit, HEAD, or None outside a git checkout."""
    try:
        return subprocess.run(["git", "-C", str(db.ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True, timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def whole_command(*, test=None, prompts=None, only=(), writers=(), chosen=None, batch=False, answers=None, saved=None,
                  resume=None, cap=None, first_run_all=False, choice_only=False, topics_path=None, from_5d=None,
                  from_5e=None, baseline=False, **_) -> dict:
    """What makes two bench-whole commands the same for a rehearsal: every choice but the label of a new run, the seed,
    --go and --rehearse; his answers file by its content."""
    try:
        answers = hashlib.sha256(Path(answers).read_bytes()).hexdigest() if answers else None
    except OSError:
        answers = f"unreadable {answers}"
    return {"test": test, "prompt_set": prompts, "only": sorted(only or ()), "writers": sorted(writers or ()),
            "chosen": dict(sorted((chosen or {}).items())), "batch": bool(batch), "answers": answers, "saved": saved,
            "resume": resume, "cap": cap, "first_run_all": bool(first_run_all), "choice_only": bool(choice_only),
            **({"topics": str(topics_path), "from_5d": from_5d, "from_5e": from_5e, "baseline": bool(baseline)}
               if test == "5f" or topics_path or from_5d or from_5e or baseline else {})}


def _rehearsals(root: Path) -> list[dict]:
    try:
        got = json.loads((root / REHEARSALS_FILE).read_text(encoding="utf-8"))
        return got if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def rehearsal_refusal(root: Path, command: dict, items: str) -> str | None:
    """Why a paid --go can't start (issue 1300): no rehearsal of the same command passed on this commit, on a copy that
    gives the same items (`items`, the fingerprint of what the run reads of them), within the last REHEARSAL_HOURS.
    None when one did. The copy is matched by its items, not its bytes: the ops runner makes a new .backup for each run."""
    commit = commit_now()
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=REHEARSAL_HOURS)
    for r in reversed(_rehearsals(root)):
        try:
            at = dt.datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        if r.get("command") == command and r.get("commit") == commit and r.get("items") == items and at >= since:
            return None
    return (f"refused: no rehearsal of this command passed on this commit ({(commit or 'no commit')[:12]}) and a copy "
            f"with these items in the last {REHEARSAL_HOURS} hours; run the same command with --rehearse in place of "
            "--go first. Nothing sent.")


def rehearse_whole(**kw) -> int:
    """bench-whole --rehearse (issue 1300): the command run free, as `_bench_whole` with --go would run it, every reply
    built by a Rehearsal, in out/bench/rehearsals/<stamp>/, the saved runs it reads copied there first so nothing of
    theirs changes. A pass is kept in rehearsals.json for the paid --go of the same command."""
    out, root = kw["out"], Path(kw.get("root") or BENCH_DIR)
    if kw.get("go"):
        print("--rehearse runs nothing paid: run it, then the same command with --go; nothing sent", file=out)
        return 1
    if kw.get("cap") is None:                        # before anything is built (issue 1320)
        print("refused: --rehearse needs --cap <dollars>, the same --cap the paid --go will use, since a rehearsal "
              "opens only the same command; nothing rehearsed", file=out)
        return 1
    resume, label = kw.get("resume"), kw.get("label")
    if label and not resume and (root / label).exists():
        print(f"{root / label} already exists: choose another label; nothing rehearsed", file=out)
        return 1
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    place = root / REHEARSALS_DIR / stamp
    place.mkdir(parents=True)
    copied = [resume, kw.get("saved"), kw.get("from_5d"), kw.get("from_5e")]
    if resume and (root / resume / "run.json").is_file():
        with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
            run_ = json.loads((root / resume / "run.json").read_text(encoding="utf-8"))
            copied += [(run_.get("answers") or {}).get("from"), run_.get("from"),   # 5e's --from (issue 1342)
                       run_.get("from_5d"), run_.get("from_5e")]                 # 5f's baselines (issue 1350)
    for name in dict.fromkeys(c for c in copied if c):
        if (root / name).is_dir() and not (place / name).exists():
            shutil.copytree(root / name, place / name)
    pol = llm.policy()
    expected = {}
    if Path(kw["path"]).is_file():
        with contextlib.closing(db.read_only(kw["path"])) as src:
            expected = {p: (s or {}).get("tokens_out") for p, s in whole_history(src, records=records_of(root)).items()}
    stand_in = Rehearsal(pol, expected, _most_seen(kw["path"]))
    print(f"bench-whole --rehearse: every reply built from its schema, nothing sent, nothing spent; its records in "
          f"{place}", file=out)
    with llm.rehearsing(stand_in):
        code = _bench_whole(**{**kw, "root": place, "go": True,
                               "api": SimpleNamespace(messages=SimpleNamespace(batches=RehearsedBatches()))
                               if kw.get("batch") else kw.get("api")})
    print(f"rehearsal: {stand_in.made} calls built, none sent; at the expected tokens they would cost about "
          f"${stand_in.would:.2f}, at most ${stand_in.worst:.2f} with every reply at its max_tokens", file=out)
    if stand_in.estimate is not None:                # the cap as --go's start checks it (issue 1320)
        est = stand_in.estimate
        print(f"  --cap ${est['cap']:.2f} holds the expected ${est['expected']:.2f}; the worst case, "
              f"${est['at_most']:.2f}"
              + (", is above it: the paid run stops before a call that could pass it" if est["at_most"] > est["cap"]
                 else ", fits under it"), file=out)
    for risk in stand_in.risks:
        print(f"  may be cut at its max_tokens: {risk}", file=out)
    if code != 0:
        print("rehearsal failed: the paid run would stop where it stopped above; nothing spent, and --go stays refused",
              file=out)
        return code
    entry = {"command": whole_command(**kw), "commit": commit_now(), "items": stand_in.fingerprint,
             "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "folder": str(place)}
    ledger = [*_rehearsals(root), entry]
    root.mkdir(parents=True, exist_ok=True)
    (root / REHEARSALS_FILE).write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"rehearsal passed: the same command with --go may run on commit {(entry['commit'] or 'none')[:12]} and this "
          f"copy for {REHEARSAL_HOURS} hours", file=out)
    return 0


def bench_whole(*, rehearse: bool = False, **kw) -> int:
    """cli bench-whole (`_bench_whole`), with issue 1300's rehearsal: `rehearse` runs the command free
    (`rehearse_whole`), and a paid --go refuses to start unless a rehearsal of the same command passed on the same commit
    and a copy with the same items within REHEARSAL_HOURS (`rehearsal_refusal`)."""
    if rehearse:
        return rehearse_whole(**kw)
    return _bench_whole(**kw, _gate=whole_command(**kw) if kw.get("go") else None)


STEP_ORDER = ("write", "read", "redo", "redo_read", *(f"mend_{n}" for n in range(1, writer.MENDS + 1)), "last_read")
STEP_ORDER_5D = ("choice", "write", "letter_read", "revise")   # round 5d's letter (issue 1329)
STEP_ORDER_5E = ("choice", "write", "facts_read", "style_read", "revise")   # round 5e's letter (issue 1342)


def resume_plan(label: str, root: Path, *, test: str | None, label_given: str | None = None,
                answers: str | Path | None = None) -> tuple[dict | None, str | None]:
    """--resume <label> (issue 1297): the saved run out/bench/<label>/ read back, its run.json and each item's record.
    Returns ({run, records, seed, plan, answers}, None), or (None, why it refuses). An --answers run resumed takes its
    answers file from its run.json, or the one --answers names now, and a letter whose answer changed starts again."""
    folder = root / label
    try:
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, f"no saved bench-whole run in {folder} to resume"
    if run.get("kind") != "whole":
        return None, f"{folder} is not a bench-whole run"
    if test is not None and test != run.get("test"):
        return None, f"--test {test}, but the run {label} is {run.get('test')}"
    if label_given is not None and label_given != label:
        return None, f"--label {label_given} with --resume {label}: a resume runs in the run's own folder"
    if not (folder / "scratch.db").is_file():
        return None, f"{folder} holds no scratch.db: nothing to resume"
    records = Steps.load(folder)
    seed = run.get("seed")
    if seed is None and (key := folder / f"round-{run.get('test')}-key.json").is_file():
        seed = json.loads(key.read_text(encoding="utf-8")).get("seed")
    plan, file, dropped = None, None, []
    if run.get("answers"):
        file = answers or run["answers"]["file"]
        plan, refused = answers_plan(file, run["answers"]["from"], root)
        if refused:
            return None, refused
        for (column, item), rec in list(records.items()):   # an answer changed: that letter starts again, its files
            if (column, item) not in plan["reruns"] or rec.get("note") != plan["reruns"][(column, item)]:
                del records[(column, item)]              # removed only once the run goes (_drop_records)
                dropped.append((column, item))
    elif answers is not None:
        return None, f"--answers with --resume {label}, which is no --answers run"
    return {"run": run, "records": records, "seed": seed, "plan": plan, "answers": file, "dropped": dropped}, None


def _drop_records(folder: Path, dropped: list[tuple[str, str]]) -> None:
    """The records of the letters whose answer changed, removed as the resume starts with --go, never by an estimate
    (issue 1297's review): until then the steps they paid for stay on disk."""
    for column, item in dropped:
        for f in (folder / ITEMS_DIR / _slug(column)).glob(f"{item}.*json"):
            f.unlink()


def resume_units(records: dict, units: list[tuple[dict, str]], named: bool, out: TextIO,
                 order: tuple = STEP_ORDER) -> tuple[list, dict]:
    """The texts a resume runs, each item printed with the steps it keeps and the step it runs from: a clean item is
    kept whole and runs nothing. (units to run, {(column, item): steps kept})."""
    todo, kept = [], {}
    print("resumed, item by item:", file=out)
    for it, column in units:
        rec, name = records.get((column, it["item"])), it["item"]
        said = f"  {name}{f' ({column})' if named else ''}: "
        if rec and rec.get("clean"):
            print(f"{said}clean, kept whole; nothing runs", file=out)
            continue
        have = [k for k in order if k in ((rec or {}).get("steps") or {})]
        failed = (rec or {}).get("failed") or {}
        if failed:
            runs = f"runs {STEP_NAMES.get(failed['step'], failed['step'])} again, where it broke ({_failure_said(failed)}), and what follows"
        elif have:
            runs = f"runs what follows {STEP_NAMES[have[-1]]}"
        else:
            runs = "runs every step"
        print(f"{said}keeps {', '.join(STEP_NAMES[k] for k in have) if have else 'nothing'}; {runs}", file=out)
        todo.append((it, column))
        kept[(column, name)] = set(have)
    return todo, kept


# ---------------------------------------------------------------- bench-outside: the outside reader measured (issue 1197)
#
# docs/writer/judge/DESIGN.md §5: each text of the answer key (tests/fixtures/outside_read_key.yaml, Robin's own comments)
# read by each model of --models, --repeat times, through writer.outside and llm.outside; nothing else is called. A round 4
# item's text is its stored draft, read from the copy as bench-read reads it; an inline item's text is the key's, its
# posting found in the copy by company. The estimate prints first; nothing is sent without --go, and no call starts that
# could take the run past --cap. Each of his comments is printed found, near or missed by model and by reading, as the
# key's header defines them, the cold reader's record beside it when --read-file names bench-read's read.json; the bar's
# first two lines are counted; every comment not in the key is numbered in marks.yaml, which he fills, and --marks reads
# it back for the bar's third and fourth lines, with no model call. Soft and second-hand comments are printed, never
# counted. It needs no policy.outside_reader: the bench is how the knob earns its value.

OUTSIDE_KEY = writer.FIXTURES / "outside_read_key.yaml"
OUTSIDE_MODELS = ("openai/gpt-6.1-terra", "openai/gpt-6.2-sol")   # the two columns of judge/DESIGN.md §3
OUTSIDE_REPEAT = 2
OUTSIDE_CAP = 2.0                                    # dollars, --cap's default
OUTSIDE_OUT = 1400                                   # an expected reply's tokens: judge/DESIGN.md §4's most, comments and reasoning
FOUND, NEAR, MISSED = "found", "near", "missed"
# The cold reader's lists (read_text.md) read as the outside reader's kinds (issue 1197, build item 6).
COLD_KINDS = {"untied": "no_tie", "unearned": "unearned", "twice": "twice", "too_much": "too_detailed",
              "any_company": "any_company", "off_question": "off_question", "steps": "too_detailed",
              "thin": "undersells", "forced": "forced"}
COLD = "cold reader"
# An inline item's posting in the copy, by the item's id before its date: the company, and the title where it decides.
INLINE_POSTINGS = {"left out of the public code: the working candidate's own material": ("left out of the public code: the working candidate's own material", None), "left out of the public code: the working candidate's own material": ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"),
                   "left out of the public code: the working candidate's own material": ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material")}
MARKS = ("right", "wrong", "right and new")          # his marks on a comment not in the key
NOT_FOUND_PLACE = "its place is not in the text"


def load_outside_key(path: str | Path = OUTSIDE_KEY) -> dict:
    return llm.load_yaml(Path(path).read_text(encoding="utf-8")) or {}


def firm(comment: dict) -> bool:
    """A comment of his that counts: neither soft nor second hand (the key's header)."""
    return not comment.get("soft") and not comment.get("secondhand")


def outside_items(src: sqlite3.Connection, key: dict, chosen: dict[str, int] | None = None) -> tuple[list[dict], list[str]]:
    """The key's items with their texts, and what refuses the run. A round 4 item: its draft as round4_items finds it
    (`chosen` naming its application where two match). An inline item: the key's text, its posting the one posting of
    INLINE_POSTINGS' company and title in the copy, the ones with an application where several match (`chosen` naming a
    posting id). Each: {item, what, company, title, jd, text, question, limit, others, letter}."""
    chosen = chosen or {}
    ids = [it["id"] for it in key.get("items") or []]
    if unknown := sorted(set(chosen) - set(ids)):
        return [], [f"no item {', '.join(unknown)}: the items are {', '.join(ids)}"]
    round4 = [it["text"]["round4"] for it in key["items"] if "round4" in it["text"]]
    found4, refused = round4_items(src, {k: v for k, v in chosen.items() if k in round4})
    by4 = {f["item"]: f for f in found4}
    out = []
    for it in key["items"]:
        if "round4" in it["text"]:
            got = by4.get(it["text"]["round4"])
            if got is None:
                continue                             # round4_items said why
            d = got["draft"]
            letter = d["kind"] == "cover letter"
            out.append({"item": it["id"], "what": it.get("what"), "company": got["company"], "title": got["title"],
                        "jd": got["jd"], "text": d["text"], "letter": letter,
                        "question": writer.outside_question(d["label"], d.get("help"), letter=letter),
                        "limit": d.get("limit"), "others": got["others"]})
            continue
        company, title = INLINE_POSTINGS.get(it["id"].split("-")[0], (None, None))
        if company is None:
            refused.append(f"{it['id']}: no company for it in bench.INLINE_POSTINGS")
            continue
        rows = src.execute("""SELECT p.id, p.title, p.jd_text, c.name AS company,
                              EXISTS (SELECT 1 FROM application a WHERE a.posting_id = p.id) AS applied
                              FROM posting p JOIN company c ON c.id = p.company_id WHERE lower(trim(c.name)) = ?""",
                           (company.strip().lower(),)).fetchall()
        if it["id"] in chosen:
            rows = [r for r in rows if r["id"] == chosen[it["id"]]]
        elif title is not None:
            rows = [r for r in rows if _key(r["title"]) == _key(title)]
        if len(rows) > 1 and any(r["applied"] for r in rows):
            rows = [r for r in rows if r["applied"]]
        if len(rows) != 1:
            ids_ = ", ".join(str(r["id"]) for r in rows) or "none"
            refused.append(f"{it['id']}, {company}{', ' + title if title else ''}: {len(rows)} postings in the copy "
                           f"({ids_}); name one with --item {it['id']}=<posting id>")
            continue
        r = rows[0]
        letter = (it.get("question") or writer.COVER_LETTER) == writer.COVER_LETTER
        out.append({"item": it["id"], "what": it.get("what"), "company": r["company"], "title": r["title"] or "",
                    "jd": r["jd_text"] or "", "text": it["text"]["inline"], "letter": letter,
                    "question": writer.COVER_LETTER if letter else it["question"], "limit": None, "others": []})
    return out, refused


def outside_estimate(items: list[dict], models: list[str], repeat: int, pol: dict) -> dict:
    """What the run costs: each call's request at four characters a token and OUTSIDE_OUT out, expected; at most, the
    request's bytes at a token a byte and the reply's max_tokens, as llm.outside reserves it."""
    expected = worst = 0.0
    most = (pol.get("max_tokens") or {}).get(writer.OUTSIDE_PROMPT) or llm.OUTSIDE_MAX_TOKENS
    for model in models:
        rates = llm.price(pol, model)
        for it in items:
            fields, _ = writer.outside_fields(it["text"], company=it["company"], title=it["title"], posting=it["jd"],
                                              question=it["question"], limit=it["limit"], others=it["others"])
            _, body = llm.outside_request(writer.OUTSIDE_PROMPT, model, fields, writer.OutsideReply, most)
            size = len(json.dumps(body, ensure_ascii=False, sort_keys=True).encode())
            expected += repeat * (_tokens(json.dumps(body, ensure_ascii=False)) * rates["input"]
                                  + OUTSIDE_OUT * rates["output"]) / 1_000_000
            worst += repeat * (size * rates["input"] + most * rates["output"]) / 1_000_000
    calls = len(items) * len(models) * repeat
    return {"calls": calls, "max_tokens": most, "expected": {"calls": calls, "dollars": expected},
            "worst": {"calls": calls, "dollars": worst}}


def _paragraph(numbered: list[dict], which: str) -> set[int]:
    """The sentences of a paragraph named by its place (first, second, last, any) or by its story: the paragraphs that
    hold every word of the story's name but "the" and "story"."""
    paras = sorted({s["paragraph"] for s in numbered})
    if not paras:
        return set()
    places = {"first": [paras[0]], "second": paras[1:2], "third": paras[2:3], "last": [paras[-1]], "any": paras}
    if which in places:
        chosen = places[which]
    else:
        words = [w for w in re.split(r"[\s-]+", which.casefold()) if w and w not in ("the", "story")]
        chosen = [p for p in paras if all(re.search(rf"\b{re.escape(w)}", " ".join(
            s["text"] for s in numbered if s["paragraph"] == p).casefold()) for w in words)]
    return {s["n"] for s in numbered if s["paragraph"] in chosen}


def place_of(where: dict, numbered: list[dict]) -> set[int]:
    """The sentence numbers a comment of his is about (the key's header): `starts`, the sentence that starts with those
    words; `word`, every sentence holding it; `paragraph`, the paragraph's sentences. Empty when the text has none."""
    if starts := where.get("starts"):
        k = _key(starts)
        return {s["n"] for s in numbered if _key(s["text"]).startswith(k)}
    if word := where.get("word"):
        return {s["n"] for s in numbered if re.search(rf"\b{re.escape(word.casefold())}\b", s["text"].casefold())}
    if para := where.get("paragraph"):
        return _paragraph(numbered, str(para))
    return set()


def verdict(his: dict, place: set[int], comments: list[dict]) -> str:
    """found when a comment of one of his `kinds` is on his place; near when one of another kind is; else missed."""
    there = [c for c in comments if set(c.get("n") or []) & place]
    if any(c["kind"] in his["kinds"] for c in there):
        return FOUND
    return NEAR if there else MISSED


def cold_comments(record: dict | None, numbered: list[dict]) -> list[dict] | None:
    """The cold reader's record of one text as comments: each entry of COLD_KINDS' lists on the sentences it quotes,
    found by their words either way (a pair of `twice` on both). None when there is no record of the text."""
    reply = (record or {}).get("reply")
    if not reply:
        return None
    out = []
    for name, kind in COLD_KINDS.items():
        for entry in reply.get(name) or []:
            quotes = entry if isinstance(entry, list) else [entry]
            n = sorted({s["n"] for q in quotes for s in numbered
                        if (said := writer.GAP.sub("", writer.stripped(str(q))).strip())
                        and (mindset.quote_found(said, s["text"]) or mindset.quote_found(s["text"], said))})
            out.append({"n": n, "quote": " / ".join(str(q) for q in quotes), "kind": kind, "comment": f"cold reader: {name}"})
    return out


def score_item(it: dict, key_item: dict, readings: dict[str, list[dict]], cold: list[dict] | None) -> dict:
    """One item's comments of his, each with its place and its verdict by reader and reading; the kinds of `clean_of`
    found on a clean item; and each reading's comments not in the key (those that find none of his, of any weight)."""
    numbered = it["numbered"]
    his_rows = []
    for c in key_item.get("comments") or []:
        place = place_of(c.get("where") or {}, numbered)
        row = {"his_words": c["his_words"], "kinds": list(c["kinds"]), "where": c.get("where"), "place": sorted(place),
               "firm": firm(c), "soft": bool(c.get("soft")), "secondhand": bool(c.get("secondhand")), "by": {}}
        for model, runs in readings.items():
            row["by"][model] = [verdict(c, place, r["comments"]) if place and r.get("read") else
                                (None if not r.get("read") else MISSED) for r in runs]
        if cold is not None:
            row["by"][COLD] = [verdict(c, place, cold) if place else MISSED]
        if not place:
            row["note"] = NOT_FOUND_PLACE
        his_rows.append(row)
    clean = {}
    for model, runs in {**readings, **({COLD: [{"read": True, "comments": cold}]} if cold is not None else {})}.items():
        if key_item.get("clean_of"):
            clean[model] = [sorted({c["kind"] for c in r["comments"] if c["kind"] in key_item["clean_of"]})
                            if r.get("read") else None for r in runs]
    others = {}
    for model, runs in readings.items():
        others[model] = []
        for i, r in enumerate(runs):
            for c in r["comments"] if r.get("read") else []:
                in_key = any(verdict(k, set(row["place"]), [c]) == FOUND
                             for k, row in zip(key_item.get("comments") or [], his_rows))
                if not in_key:
                    others[model].append({**c, "reading": i + 1})
    return {"comments": his_rows, "clean": clean, "others": others}


def outside_bar(key: dict, scored: dict[str, dict], models: list[str], repeat: int, cold: bool) -> dict:
    """The bar's first two lines (judge/DESIGN.md §5): each reading's firm comments found, against firm_found_at_least
    of of_firm; on each clean item, the forbidden kinds each reading made. And for line 4, the firm comments each model
    found in a reading that the cold reader, which read that text, missed."""
    bar = key.get("bar") or {}
    out = {"firm": sum(1 for s in scored.values() for c in s["comments"] if c["firm"]), "models": {}}
    for model in models:
        found = [sum(1 for s in scored.values() for c in s["comments"] if c["firm"] and c["by"][model][i] == FOUND)
                 for i in range(repeat)]
        forbidden = [sorted({k for item in bar.get("clean_items") or [] if item in scored
                             for k in (scored[item]["clean"].get(model) or [[]] * repeat)[i] or []})
                     for i in range(repeat)]
        beyond = [f"{item}: {c['his_words']}" for item, s in scored.items() for c in s["comments"]
                  if c["firm"] and FOUND in c["by"][model] and COLD in c["by"] and c["by"][COLD][0] != FOUND]
        out["models"][model] = {"found": found, "line1": all(n >= bar.get("firm_found_at_least", 0) for n in found),
                                "forbidden": forbidden, "line2": not any(forbidden), "beyond_cold": beyond}
    if cold:
        out[COLD] = {"found": sum(1 for s in scored.values() for c in s["comments"]
                                  if c["firm"] and (c["by"].get(COLD) or [None])[0] == FOUND)}
    return out


def _outside_lines(it: dict, s: dict, models: list[str]) -> list[str]:
    lines = [f"{it['item']} ({it.get('what') or it['company']}):"]
    for c in s["comments"]:
        weight = "soft, not counted" if c["soft"] else "second hand, not counted" if c["secondhand"] else "firm"
        lines.append(f"  his: {json.dumps(c['his_words'], ensure_ascii=False)} ({weight}; {', '.join(c['kinds'])}; "
                     f"sentences {', '.join(map(str, c['place'])) or 'none: ' + NOT_FOUND_PLACE})")
        for who, said in c["by"].items():
            lines.append(f"    {who}: {', '.join(v or 'not read' for v in said)}"
                         + ("; both readings found it" if len(said) > 1 and all(v == FOUND for v in said) else ""))
    if not s["comments"]:
        lines.append("  no comment of his to find")
    for who, kinds in s["clean"].items():
        lines.append(f"  clean of {', '.join(it.get('clean_of') or [])}: {who}: "
                     + "; ".join("not read" if k is None else ", ".join(k) or "none made" for k in kinds))
    return lines


def _fraction(said) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s+in\s+(\d+)\s*", str(said or "2 in 3"))
    return (int(m[1]), int(m[2])) if m else (2, 3)


def outside_marks(path: str | Path, *, out: TextIO, key_path: str | Path = OUTSIDE_KEY) -> int:
    """cli bench-outside --marks (issue 1197): his marks on the comments not in the key, read from the marks.yaml a run
    wrote, with the run's outside.json beside it; the bar's third and fourth lines printed by model. No model call."""
    path = Path(path)
    try:
        marks = llm.load_yaml(path.read_text(encoding="utf-8")) or {}
        run = json.loads((path.parent / "outside.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"can't read the marks or the run beside them: {e}", file=out)
        return 1
    key = load_outside_key(key_path)
    at_least, of = _fraction((key.get("bar") or {}).get("extras_marked_right_at_least"))
    rows = marks.get("comments") or []
    if bad := [str(r.get("number")) for r in rows if str(r.get("mark") or "").strip() and _key(r["mark"]) not in MARKS]:
        print(f"marks {', '.join(bad)}: each is one of {', '.join(MARKS)}, or left empty", file=out)
        return 1
    print(f"bench-outside {run.get('label')}: his marks, {path}", file=out)
    for model in run["models"]:
        mine = [r for r in rows if r.get("model") == model]
        marked = [r for r in mine if str(r.get("mark") or "").strip()]
        right = [r for r in marked if _key(r["mark"]) in ("right", "right and new")]
        new = [r for r in marked if _key(r["mark"]) == "right and new"]
        line3 = bool(marked) and len(right) * of >= at_least * len(marked)
        beyond = run["bar"]["models"][model]["beyond_cold"]
        cold = COLD in run["bar"]
        line4 = bool(beyond) or len(new) >= 3
        print(f"{model}:", file=out)
        print(f"  3. other comments marked right: {len(right)} of {len(marked)} marked ({len(mine) - len(marked)} "
              f"unmarked); the bar is {at_least} in {of}: {'met' if line3 else 'not met'}", file=out)
        said = (f"{len(beyond)} firm comment{'s' if len(beyond) != 1 else ''} the cold reader missed"
                if cold else "no cold reader record in the run (--read-file)")
        print(f"  4. {said}; {len(new)} marked right and new, of 3 wanted: {'met' if line4 else 'not met'}", file=out)
    return 0


def bench_outside(**kw) -> int:
    """cli bench-outside, with read_outside.md read from its kept copy (writer.OUTSIDE_FILE): issue 1273 made it part of
    read_text.md, the reviewer, and this bench is what still sends it (`_bench_outside`)."""
    with llm.prompt_files({writer.OUTSIDE_PROMPT: writer.OUTSIDE_FILE}):
        return _bench_outside(**kw)


@keeps_replies
def _bench_outside(*, path: str | Path | None = None, label: str | None = None, models: list[str] | None = None,
                  repeat: int = OUTSIDE_REPEAT, go: bool = False, cap: float | None = OUTSIDE_CAP,
                  read_file: str | Path | None = None, marks: str | Path | None = None,
                  chosen: dict[str, int] | None = None, root: str | Path = BENCH_DIR, out: TextIO,
                  key_path: str | Path = OUTSIDE_KEY, first_run_all: bool = False) -> int:
    """cli bench-outside (issue 1197; docs/writer/judge/DESIGN.md §5): the outside reader on the key's thirteen texts,
    each read by each of `models` `repeat` times, on a sqlite3 .backup copy. The estimate prints first and nothing is
    sent without `go`; with it, nothing past `cap`. Writes outside.json and marks.yaml under out/bench/<label>/ and the
    calls' rows in its scratch.db. `marks`: read his marks (outside_marks) and nothing else. Robin runs it; tests replay
    recordings."""
    if marks is not None:
        return outside_marks(marks, out=out, key_path=key_path)
    from jobagent import refresh
    root, pol = Path(root), llm.policy()
    models = list(dict.fromkeys(models or OUTSIDE_MODELS))
    label = label or f"outside-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if path is None:
        print("--db is required unless --marks names a file", file=out)
        return 1
    if repeat < 1:
        print("--repeat must be 1 or more", file=out)
        return 1
    if cap is None or cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if wrong := [f"{m}: {'; '.join(e)}" for m in models if (e := llm.outside_model_errors(m, pol))]:
        print("refused, nothing read or sent: " + " | ".join(wrong) + " (add each price under policy.prices)", file=out)
        return 1
    if refused := _place_refusal(path) or (f"label {label!r}: letters, digits, dots, dashes and underscores only"
                                          if not LABEL.fullmatch(label) else None) \
            or (f"{root / label} already exists: choose another label" if (root / label).exists() else None):
        print(refused, file=out)                     # left out of the public code: the working candidate's own material
        return 1
    key = load_outside_key(key_path)
    cold_records = {}
    if read_file is not None:
        try:
            cold_records = {x["item"]: x.get("read") for x in
                            json.loads(Path(read_file).read_text(encoding="utf-8")).get("items") or []}
        except (OSError, ValueError) as e:
            print(f"--read-file can't be read: {e}; nothing read or sent", file=out)
            return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = src.execute("PRAGMA user_version").fetchone()[0]
        items, refused_rows = outside_items(src, key, chosen)
        if refused_rows:
            print("refused, nothing sent:", file=out)
            for line in refused_rows:
                print(f"  {line}", file=out)
            return 1
        items, first = first_run(items, [writer.OUTSIDE_PROMPT], path=path, root=root, everything=first_run_all,
                                 out=out, unit="text", name=lambda it: it["item"])
        guess = outside_estimate(items, models, repeat, pol)
        no_room = refresh.budget_refusal(src, guess["expected"]["dollars"], "the run expects")
    finally:
        src.close()
    e, w = guess["expected"], guess["worst"]
    print(f"bench-outside {label}: the outside reader on {len(items)} texts of the key "
          f"({', '.join(it['item'] for it in items)}), each read by {', '.join(models)}, {repeat} time"
          f"{'s' if repeat != 1 else ''}", file=out)
    print(f"  {e['calls']} calls, about ${e['dollars']:.2f} (each reply at about {OUTSIDE_OUT:,} tokens); at most "
          f"${at_most(guess):.2f} (every request's bytes as tokens, every reply at {guess['max_tokens']:,})", file=out)
    print_first(first, out)
    if not go:
        print("nothing sent: run again with --go to spend it, under --cap (default $2)", file=out)
        return 0
    if e["dollars"] > cap:
        print(f"refused: about ${e['dollars']:.2f} expected is above --cap ${cap:.2f}; nothing sent", file=out)
        return 1
    if no_room:
        print(f"refused: {no_room}. Nothing sent.", file=out)
        return 1
    if refusal := _gateway_refusal():
        print(refusal, file=out)
        return 1
    print(f"  --cap ${cap:.2f}: no call starts that could take the run's spend past it", file=out)
    folder = root / label
    folder.mkdir(parents=True)
    run = {"kind": "outside", "label": label, "source": str(path), "source_user_version": version, "models": models,
           "repeat": repeat, "prompt_hashes": _prompt_hashes(writer.OUTSIDE_PROMPT),
           "estimate": {"expected": round(e["dollars"], 4), "at_most": at_most(guess), "cap": cap},
           "items": [it["item"] for it in items], "read_file": str(read_file) if read_file else None, "first_run": first}
    scratch = scratch_db(folder)
    llm.connection_failures, llm.rate_limited = 0, False
    by_id = {k["id"]: k for k in key.get("items") or []}
    texts, scored, stop = [], {}, None
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        _write_run(folder, run)
        with llm.overlaid({llm.SPEND_CAP: cap}):
            for it in items:
                _, numbered = writer.outside_draft(it["text"])
                it = {**it, "numbered": numbered, "clean_of": by_id[it["item"]].get("clean_of")}
                readings: dict[str, list[dict]] = {}
                for model in models:
                    readings[model] = []
                    for _ in range(repeat):
                        if stop:
                            readings[model].append({"read": False, "comments": [], "failure": {"reason": "not sent"}})
                            continue
                        rec = writer.outside(it["text"], company=it["company"], title=it["title"], posting=it["jd"],
                                             question=it["question"], limit=it["limit"], others=it["others"],
                                             conn=scratch, model=model)
                        rec["read"] = rec["failure"] is None
                        readings[model].append(rec)
                        stop = stop or _stop_reason((rec.get("failure") or {}).get("reason"))
                cold = cold_comments(cold_records.get(it["item"]), numbered) if read_file else None
                scored[it["item"]] = score_item(it, by_id[it["item"]], readings, cold)
                texts.append({"item": it["item"], "company": it["company"], "title": it["title"],
                              "question": it["question"], "numbered": numbered, "readings": readings,
                              "cold": cold})
                for line in _outside_lines(it, scored[it["item"]], models):
                    print(line, file=out)
        run["spent"] = _run_spent(scratch)
    finally:
        scratch.close()
    bar = outside_bar(key, scored, models, repeat, bool(read_file))
    others, n = [], 0
    for it in texts:
        for model in models:
            for c in scored[it["item"]]["others"][model]:
                n += 1
                others.append({"number": n, "item": it["item"], "model": model, "reading": c["reading"], "n": c["n"],
                               "kind": c["kind"], "quote": c["quote"], "comment": c["comment"]})
    result = {**run, "texts": texts, "scored": scored, "bar": bar, "others": others, "stopped": stop}
    (folder / "outside.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (folder / "marks.yaml").write_text(_yaml_marks(label, others), encoding="utf-8")
    run.update(stopped=stop, spent=run.get("spent", 0))
    _write_run(folder, run, final=True)
    k = key.get("bar") or {}
    print(f"the bar, {bar['firm']} firm comments (soft and second-hand ones printed, not counted):", file=out)
    for model, b in bar["models"].items():
        print(f"  {model}: 1. found {' and '.join(map(str, b['found']))} of {bar['firm']} by reading, at least "
              f"{k.get('firm_found_at_least')} wanted: {'met' if b['line1'] else 'not met'}; 2. on "
              f"{', '.join(k.get('clean_items') or [])}, "
              f"{'none of the forbidden kinds' if b['line2'] else ', '.join(f'reading {i} made ' + (', '.join(f) or 'none') for i, f in enumerate(b['forbidden'], 1))}: "
              f"{'met' if b['line2'] else 'not met'}", file=out)
    if COLD in bar:
        print(f"  {COLD}: found {bar[COLD]['found']} of {bar['firm']}", file=out)
    print(f"{len(others)} comments not in the key, numbered for you to mark in {folder / 'marks.yaml'}; then "
          f"bench-outside --marks {folder / 'marks.yaml'} prints the bar's lines 3 and 4", file=out)
    for o in others:
        print(f"  {o['number']}. {o['item']} {o['model']} reading {o['reading']}, {o['kind']} on "
              f"{', '.join(map(str, o['n']))}: {o['comment']}", file=out)
    if stop:
        print(f"stopped: {stop}; spent ${run['spent']:.2f}; what ran is in {folder}", file=out)
    print(f"spent ${run['spent']:.2f}; {folder / 'outside.json'}", file=out)
    return 1 if stop else 0


def _yaml_marks(label: str, others: list[dict]) -> str:
    import yaml
    head = (f"# bench-outside {label}: every comment not in the answer key, numbered. Mark each one right, wrong or\n"
            "# right and new (right, and new to you), then run: python -m jobagent.cli bench-outside --marks <this file>\n")
    return head + yaml.safe_dump({"run": label, "comments": [{**o, "mark": ""} for o in others]}, sort_keys=False,
                                 allow_unicode=True, width=120)
