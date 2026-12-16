"""
The recruiter review: one call that reads the compiled page against the posting,
a score from Python, and what the tailor loop does with it. Implements
docs/architecture.md §2.6 ("After the layers"), with the job from §2.1 and the
storage from §1.

`review_page` is the one function: the tailor loop runs it in-process as its last
evaluator, and `review_resume` runs it as its own job. The reader is given the
page as printed and never the tailor's reasoning, the revision history, the pass
number or the variant's letter. The model never scores; verify/review_score.py does.
Every review that scores writes its review_item rows, one per item it answered with
its quote (§1, build 7.1). Before it scores, verify/review_checks.py checks the page in
code and corrects the reply: a quote not on the page counts as missing, a requirement's
place is the printed item's, and title, level and errors come from code (build 7.2).

With policy.review_engine v2, review_page runs review_v2 instead (§2.6, The review, v2;
build 7.3): closed questions, one call per factor, three votes each corrected by code,
bullet verdicts cached by their text's hash, the score from review_score.score_v2, the
fixes in v1's shape, at most REVIEW_V2_CALLS calls a review.

With policy.review_engine typed, review_page runs review_typed (§2.6, The review, typed; build 7.6): the extracted
list's types decide each item's check, the score is 100 minus deductions from verify/review_typed.py, and years and
education come from the record in code. With policy.review_votes adaptive (issue 135), its voted questions,
review_requirements, review_consistency and item_clear, are asked twice, and a third time only where the two differ, a
vote went unanswered or a quote failed code's check (§2.6, The review, typed: Votes that stop early). It asks
review_fixes only when the fixes can change the verdict, and review_resume with `fixes_only` asks them on request from
Revise (issue #153).
"""

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from jobagent import db, jobs, llm
from jobagent.agents import extract, triage
from jobagent.verify import clarity, plain, record, review_checks, review_inputs, review_score, review_typed as typed
from jobagent.verify import ledger as ledger_mod

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config"                             # tests point this at a tiny bank of their own
TOP_FIXES = 5                                        # the prompt's own limit on what a review proposes, a split swap being one (§2.6)
NOT_WORDS = re.compile(r"\.{2,}|…|[\"'`‘’“”]")          # what a target's words are compared without (§2.6)
ACTIONS = ("move", "swap", "drop", "add")             # what a tailor pass can do: bank only, and "gap" says nothing true covers it (§2.6)
REWORDING = ("rewrite", "trim")                       # what it can do too with policy.rewrites on, through a rewrite's checks (§2.6)
NEVER_ON_A_SELECTION = ("move", *REWORDING)           # a selection stays last in its role, as the bank has it (§2.6)
NEVER_ON_A_PIN = ("drop", "swap", *REWORDING)        # a pinned bullet always prints on its variant, as the bank has it (§2.6)
STRICT = ConfigDict(extra="allow", strict=True)      # score() reads these fields as written; a key beyond them is kept
Text = str | None                                    # a field the prompt says may be empty


class Skim(BaseModel):
    model_config = STRICT
    pitch: str
    title_read: str
    title_match: Literal["exact", "adjacent", "mismatch"]
    title_evidence: Text = ""
    relevant_years: float | str | None = None        # shown only; "5+" must not cost a job retry
    missed: list[str]


class PostingRequirement(BaseModel):
    model_config = STRICT
    text: str
    section: Literal["required", "preferred"]
    kind: triage.Kind


class PostingRequirementsReply(BaseModel):
    """The posting_requirements prompt's reply: a posting's items, quoted (§2.6). None read is invalid, the retry rule."""
    model_config = STRICT
    items: list[PostingRequirement] = Field(min_length=1)


class ReviewRequirement(BaseModel):
    """Where one listed item is proven. It carries the item's ID, never its words (§2.6)."""
    model_config = STRICT
    id: str
    evidence: Text = ""
    where: Literal["bullet", "summary", "skills", "missing"]
    bank_id: Text = ""


class Knockout(BaseModel):
    """A screening filter: whether the page meets it, the page's quote when it does, and always why (§2.6)."""
    model_config = STRICT
    text: str
    on_page: bool
    evidence: Text
    note: str = Field(min_length=1)


class UnknownName(BaseModel):
    model_config = STRICT
    name: str
    context: Text = ""


Grade = Literal["junior", "mid", "senior", "staff"]


class Level(BaseModel):
    model_config = STRICT
    posting: Grade
    page_reads_as: Grade
    raises: list[str]
    lowers: list[str]


class BulletRead(BaseModel):
    """One read of one printed bullet, by its key in the page's bullets (§2.6)."""
    model_config = STRICT
    id: str
    result: Literal["measured", "stated", "none"]
    number_context: Literal["clear", "unclear", "none"]
    relevance: Literal["high", "medium", "low"]
    clear: bool
    unclear_because: Text = ""


class Order(BaseModel):
    model_config = STRICT
    role: str
    most_relevant: str
    position: int


class Progression(BaseModel):
    model_config = STRICT
    read: str
    evidence: list[str]


class Ownership(BaseModel):
    model_config = STRICT
    evidence: list[str]
    missing: list[str]


class Doubt(BaseModel):
    model_config = STRICT
    quote: str
    concern: str


class TraitRead(BaseModel):
    model_config = STRICT
    trait: str
    evidence: Text = ""


class ErrorRead(BaseModel):
    model_config = STRICT
    quote: str
    problem: str


# "with" is a Python keyword and llm.call dumps without aliases, so the field has to carry the name itself.
# requirements: the listed IDs a fix would prove, a gap's the one nothing proves; factors: what else it improves (§2.6).
FACTORS = ("impact", "clarity", "ownership", "traits", "context", "errors", "doubts")
# Field order kept (Nov 8): a revision writes each fix's keys in this order (tailor.fix_lines, db.to_json), so the
# tailor's revision prompts, and every recorded reply keyed by them, depend on it.
Fix = create_model("Fix", __config__=STRICT, rank=(int, ...), action=(Literal["move", "swap", "drop", "add", "trim", "rewrite", "gap"], ...),
                   target=(str, ...), **{"with": (Text, "")}, requirements=(list[str], ...),
                   factors=(list[Literal[FACTORS]], ...), serves=(str, ...))


class Proof(BaseModel):
    """One listed requirement a candidate bullet proves, met or partial, with its quote from that bullet (build 7.7)."""
    model_config = STRICT
    id: str
    how: Literal["met", "partial"]
    quote: str


class Reading(BaseModel):
    """One candidate bullet read before the fixes are written (build 7.7, §2.6 The projected score): a printed bullet by
    its key (B1..), a spare by its bank ID. No number and no effect: the model never returns a score; Python projects
    one from these (verify/scorecard.py, Projector)."""
    model_config = STRICT
    bullet: str
    proves: list[Proof]
    measured: bool
    explained: bool


class GutCall(BaseModel):
    model_config = STRICT
    interview: Literal["yes", "maybe", "no"]
    reason: str


class ReviewReply(BaseModel):
    """The recruiter_review prompt's reply (§2.6). It holds no score."""
    model_config = STRICT
    skim: Skim
    requirements: list[ReviewRequirement] = Field(min_length=1)   # none read means nothing to score: invalid, the retry rule (§2.6)
    knockouts: list[Knockout]
    unknown_names: list[UnknownName]
    level: Level
    bullets: list[BulletRead] = Field(min_length=1)
    order: list[Order]
    progression: Progression
    ownership: Ownership
    credibility: list[Doubt]
    traits: list[TraitRead]
    errors: list[ErrorRead]
    readings: list[Reading] = Field(default_factory=list)   # every candidate bullet, read before the fixes (build 7.7)
    fixes: list[Fix]
    gut_call: GutCall


NO_REVIEW = {"review": {}, "review_score": None, "review_verdict": None, "review_model": None, "review_prompt_hash": None}   # a page no one reviewed (§1, §2.6)


@dataclass(frozen=True)
class Review:
    """One review: the application's columns, the IDs it was offered for swaps, and the llm_call
    its review_item rows name, None for a review read back from a row (§1, §2.6)."""
    columns: dict
    spare: frozenset
    call_id: int | None = None

    @property
    def score(self) -> float:
        return self.columns["review_score"]

    @property
    def verdict(self) -> str:
        return self.columns["review_verdict"]

    @property
    def stored(self) -> dict:
        return self.columns["review"]


def quoted_requirements(jd: str, *, conn: sqlite3.Connection, job_id: int | None) -> llm.Reply:
    """One call for a posting no triage gave a list: its items, text and section, each verbatim from the
    posting, with no eligibility item, which Python drops as triage.requirement_items does (§2.6)."""
    got = llm.call("posting_requirements", conn=conn, job_id=job_id, reply=PostingRequirementsReply, jd=jd)
    items = triage.requirement_items({"requirements": got.fields["items"]})
    if not items:
        raise llm.InvalidReply("no item but eligibility, so nothing a page can prove")
    strays = [item["text"] for item in items if not triage.within(item["text"], jd)]
    if strays:
        raise llm.InvalidReply(f"not verbatim from the posting: {strays}")
    return replace(got, fields={**got.fields, "items": items})


def requirement_list(conn: sqlite3.Connection, posting_id: int, jd: str, job_id: int | None) -> list[dict]:
    """The posting's one list as the review reads it: every item but a logistics or mission one, each keyed by its stored
    ID (§1, §2.6). With requirement extraction's lines in policy, a posting whose list isn't the extractor's is extracted
    once and stored (agents/extract.py, build 7.5); without them, triage's, or once the prompt's, as before."""
    return extract.scored(posting_list(conn, posting_id, jd, job_id))


def posting_list(conn: sqlite3.Connection, posting_id: int, jd: str, job_id: int | None) -> list[dict]:
    """The posting's whole stored list, logistics and mission included: the extractor's, extracting it first where policy
    asks; else triage's or the prompt's (§2.6)."""
    row = db.get(conn, "posting", posting_id)
    if llm.extraction_on():
        if row["requirement_list_source"] != "extractor":
            return extract.extract_posting(conn, posting_id, job_id)
        return extract.reverify(row["requirement_list"])   # its closed fields checked again by today's rules
    if row["requirement_list"]:
        return row["requirement_list"]
    got = quoted_requirements(jd, conn=conn, job_id=job_id)
    with db.transaction(conn):
        fresh = db.get(conn, "posting", posting_id)["requirement_list"]    # a re-triage may have landed during the call
        if fresh:
            return fresh
        db.update(conn, "posting", posting_id, {"requirement_list": got.fields["items"], "requirement_list_model": got.model,
                                                "requirement_list_prompt_hash": got.prompt_hash, "requirement_list_source": "prompt"})
    return got.fields["items"]


def not_scored(conn: sqlite3.Connection, posting_id: int) -> list[dict]:
    """The posting's stored logistics and mission items, which the review lists as not scored (Robin, Nov 7)."""
    return [{k: it.get(k) for k in ("id", "text", "type")} for it in extract.not_scored(db.get(conn, "posting", posting_id)["requirement_list"])]


class Unjoined(llm.InvalidReply):
    """A review reply whose requirements or bullets don't answer the page's keys exactly once (§2.6)."""


# A v1 reply, unconstrained since recruiter_review left structured outputs (2026-11-07), may not parse or validate: asked
# again once, as a reply that won't join is (§2.6).
UNPARSED = (llm.InvalidReply, ValidationError)
REVIEW_ATTEMPTS = 2                                  # calls per review in one job: the first, and one ask again on a reply that won't join (§2.6)
KEYED_TRIES = REVIEW_ATTEMPTS + 1                     # a keyed v2 vote's most calls: asked, asked again, its missing keys alone


def joined_reply(reply: llm.Reply, items: list[dict], page: list[dict] | None = None) -> dict:
    """The review's fields with the list's words and the page's bullets joined back. A reply that adds, drops or
    repeats an item or a bullet is invalid (Unjoined), asked again within the job (§2.6)."""
    try:
        whole = review_score.join_requirements(reply.fields, items)
        return review_score.join_bullets(whole, page) if page is not None else whole
    except ValueError as e:
        raise Unjoined(str(e)) from None


def review_page(*, posting_id: int, letter: str, tex_path: Path, pdf_path: Path, jd: str, latex: Path,
                conn: sqlite3.Connection, job_id: int | None, plan: bool = False, fixes_mode: str = "auto") -> Review:
    """Read the page as printed against the posting's list, and score the reply (§2.6). `plan`: a requirement-first
    page, whose pins the review is given are the entry pins only (review_inputs.fields). `fixes_mode`, the typed
    engine's: auto asks review_fixes where fixes_matter, as the in-loop review always does; ask never does (issue 300),
    which review_resume passes under policy.fixes_mode ask."""
    if not jd.strip():
        raise ValueError("the recruiter review needs the posting's text; this one has none (§2.6)")
    review_checks.ready(Path(latex))                # the checks' lists and word list, before anything is paid for (§2.6)
    if llm.review_engine() == "typed":               # build 7.6: the typed engine, its entries checked before any call (§7)
        if missing := llm.typed_entry_errors(llm.policy()):
            raise ValueError(f"policy lacks what the typed review needs: {', '.join(missing)} (§7)")
        items = requirement_list(conn, posting_id, jd, job_id)
        fields = review_inputs.fields(letter, tex_path, pdf_path, jd, latex, requirements=items, plan=plan)
        stored_ = review_typed(conn, job_id, fields=fields, page=review_inputs.page_bullets_at(tex_path, latex), items=items,
                               latex=Path(latex), title=db.get(conn, "posting", posting_id)["title"], posting_id=posting_id, letter=letter,
                               keep_view=True, fixes_mode=fixes_mode)   # the view and items kept, so a stored review rescores with no call (0163)
        stored_["not_scored"] = not_scored(conn, posting_id)
        return v2_review(stored_, fields["bank"])
    if llm.review_engine() == "v2":                  # build 7.3: the v2 engine, its entries checked before any call (§7)
        if missing := llm.v2_entry_errors(llm.policy()):
            raise ValueError(f"policy lacks what the v2 review needs: {', '.join(missing)} (§7)")
        items = requirement_list(conn, posting_id, jd, job_id)
        fields = review_inputs.fields(letter, tex_path, pdf_path, jd, latex, requirements=items, plan=plan)
        stored_ = review_v2(conn, job_id, fields=fields, page=review_inputs.page_bullets_at(tex_path, latex), items=items, latex=Path(latex),
                            title=db.get(conn, "posting", posting_id)["title"], posting_id=posting_id,
                            keep_view=True)  # the view kept, so the projected score reads it (build 7.7)
        stored_["not_scored"] = not_scored(conn, posting_id)   # logistics and mission, listed, never scored (build 7.5)
        return v2_review(stored_, fields["bank"])
    items = requirement_list(conn, posting_id, jd, job_id)
    fields = review_inputs.fields(letter, tex_path, pdf_path, jd, latex, requirements=items, plan=plan)
    printed = review_inputs.page_bullets_at(tex_path, latex)
    for attempt in range(1, REVIEW_ATTEMPTS + 1):    # a reply that won't parse, validate or join is asked again here, once (§2.6)
        try:
            reply = llm.call("recruiter_review", conn=conn, job_id=job_id, reply=ReviewReply, jd=fields["jd"], requirements=fields["requirements"],
                             skim_view=fields["skim_view"], page_bullets=fields["page_bullets"], resume_text=fields["resume_text"], bank=fields["bank"],
                             selections=fields["selections"], pinned=fields["pinned"], target_traits=fields["target_traits"])
            whole = joined_reply(reply, items, printed)
            break
        except (Unjoined, *UNPARSED) as e:
            if attempt == REVIEW_ATTEMPTS:
                if not isinstance(e, Unjoined):      # a reply that won't parse or validate stops as it always has
                    raise
                raise Unjoined(f"after {REVIEW_ATTEMPTS} replies, {e}") from None
    log_items(conn, reply, whole, printed, fields, posting_id=posting_id)
    fixed, checks = checked(whole, fields, printed, items, latex, db.get(conn, "posting", posting_id)["title"])
    computed = review_score.score(fixed)
    return Review({"review": {"reply": whole, "corrected": fixed, "computed": computed, "llm_call_id": reply.llm_call_id, "checks": checks,
                              "not_scored": not_scored(conn, posting_id)},
                   "review_score": computed["score"],
                   "review_verdict": computed["verdict"], "review_model": reply.model, "review_prompt_hash": reply.prompt_hash},
                  spare_ids(fields["bank"]), reply.llm_call_id)


def v2_review(stored_: dict, bank: str) -> Review:
    """A v2 review as the application's columns hold it: the point score and v2's verdict, the requirement question's
    model, and one hash over every v2 prompt's, so a change to any of them is a new review_prompt_hash (§1, §2.6)."""
    phash = hashlib.sha256(json.dumps(stored_["prompt_hashes"], sort_keys=True).encode()).hexdigest()[:12]
    return Review({"review": stored_, "review_score": stored_["computed"]["score"], "review_verdict": stored_["computed"]["verdict"],
                   "review_model": stored_["model"], "review_prompt_hash": phash}, spare_ids(bank), stored_["llm_call_id"])


def checked(whole: dict, fields: dict, page: list[dict], items: list[dict], latex: Path, title: str | None,
            strict: bool = True, also: tuple = ()) -> tuple[dict, dict]:
    """(the joined reply as code corrects it, the check report with its `corrections`): what v1 scores, and
    what the page's checks found, with no call (§2.6, Checks in code). The stored review keeps the model's own
    reply as `reply` and this one beside it as `corrected`. `strict` False and `also` today's bank for a page of a
    frozen bank (review_checks.context_names, own_words)."""
    report = review_checks.report(fields, page, latex=Path(latex), items=items, title=title, reply=whole, strict=strict, also=also)
    fixed, corrections = review_checks.corrected(whole, report, fields["resume_text"])
    return fixed, {**report, "corrections": corrections}


def logged(conn: sqlite3.Connection, got: llm.Reply, call_ids) -> set:
    """The calls among `call_ids` whose review_item rows already exist, asked only of a reply a batch run replayed: an
    earlier run wrote them when it was first given the reply, and one row per answer stays one (§1, §2.1)."""
    ids = sorted({i for i in call_ids if i is not None})
    if not got.replayed or not ids:
        return set()
    return {r[0] for r in conn.execute(f"SELECT DISTINCT llm_call_id FROM review_item WHERE llm_call_id IN ({', '.join('?' * len(ids))})", ids)}


def log_items(conn: sqlite3.Connection, reply: llm.Reply, whole: dict, page: list[dict], fields: dict, *,
              posting_id: int | None, scope: str = "page", vote: int = 1) -> int:
    """One review_item row per item the joined reply answered, each naming its llm_call, model and
    prompt hash, its quote checked against the page as printed, the PDF's text in `resume_text` and
    none of the text the review's other fields add; returns how many. A replayed reply whose rows exist
    writes none again (§1, §2.1, §2.6)."""
    printed = fields["resume_text"]
    stamp = {"llm_call_id": reply.llm_call_id, "scope": scope, "posting_id": posting_id, "vote": vote,
             "page_hash": review_score.page_hash(printed), "model": reply.model, "prompt_hash": reply.prompt_hash}
    rows = review_score.item_rows(whole, page, review_score.printed_blocks(printed))
    if logged(conn, reply, [reply.llm_call_id]):
        return len(rows)
    with db.transaction(conn):
        for row in rows:
            db.insert(conn, "review_item", {**stamp, **row})
    return len(rows)


def spare_ids(bank: str) -> frozenset:
    """The bullet IDs the review's bank field offers for a swap or an add, not its role lines (§2.6)."""
    return frozenset(line.split(":", 1)[0].split()[0] for line in bank.splitlines() if not line.startswith("== "))


def stored(application: dict, bank: str) -> Review:
    """An application's review as review_page returned it, its spare IDs from the
    bank field of the same page, which the row never keeps (§2.6)."""
    return Review({k: application[k] for k in NO_REVIEW}, spare_ids(bank))


def after_revise(earlier, revised):
    """Of the page a revise kept and the page the revise made, the one to land: the higher score, a tie going to
    the revised page (§2.6). Two reviews not scored the same way (review_score.scored_alike) never credit the
    revise: the kept page lands."""
    if not review_score.scored_alike(stored_of(earlier), stored_of(revised)):
        return earlier
    if stored_of(revised).get("engine") == "typed":  # the rollback: the revised page only when no worse and no new block (build 7.6)
        why = typed.rollback(stored_of(earlier)["computed"], stored_of(revised)["computed"])
        if why is None:
            return revised
        stored_of(earlier)["rollback"] = why          # what triggered it, said on the Scorecard
        return earlier
    if stored_of(revised).get("engine") == "v2":     # the better verdict, then the higher pessimistic score (build 7.3)
        rank = lambda page: (VERDICT_RANK.get(page.verdict, 0), stored_of(page)["computed"]["pessimistic"])
        return revised if rank(revised) >= rank(earlier) else earlier
    return revised if revised.score >= earlier.score else earlier


VERDICT_RANK = {"send": 2, "revise": 1, "park": 0}    # v2's verdicts, best first, for after_revise


def stored_of(page) -> dict:
    """The stored review of a Review, or of a tailor pass's page holding one in `review`."""
    if hasattr(page, "stored"):
        return page.stored or {}
    held = getattr(page, "review", None)
    return held.stored if held is not None else {}


def stored_list(stored_: dict) -> list[dict] | None:
    """The requirement list stored with a review, read back from its joined reply: each item's text and section,
    or None when the reply doesn't carry one whole."""
    rows = (stored_.get("reply") or {}).get("requirements") or []
    if rows and all(r.get("text") and r.get("kind") in ("required", "preferred") for r in rows):
        return [{"text": r["text"], "section": r["kind"]} for r in rows]
    return None


def rescored(stored_: dict, *, posting: dict, pdf_path: Path, latex: Path, day: str) -> dict:
    """A review stored before the checks in code, scored as a review is today, with no model call (§1 migration 21,
    §2.6): the checks run over its own page with the bank as it stands `day`, and the requirement list stored with
    the review where there is one, else the posting's current list. Beside the original it adds `corrected`,
    `computed`, `checks`, `rescored` true, `computed_before` (the score it had), `rescored_on` and `rescored_list`
    (review or posting). A page that can't be read or checked gives `unscored` with why and `rescored_on`, and the
    score it had stands. Pure: the stored review is not changed."""
    items, source = stored_list(stored_), "review"
    if items is None:
        items, source = posting.get("requirement_list") or [], "posting"
    try:
        tex_path = pdf_path.with_suffix(".tex")
        fields = review_inputs.fields(posting["variant"], tex_path, pdf_path, posting["jd_text"] or "", latex, requirements=items)
        fixed, checks = checked(stored_["reply"], fields, review_inputs.page_bullets_at(tex_path, latex), items, latex, posting.get("title"))
    except Exception as e:                           # any page that can't be read or checked: stored as unscored, never a failed migration
        return {**stored_, "unscored": f"{type(e).__name__}: {e}", "rescored_on": day}
    computed = review_score.score(fixed)
    return {**stored_, "corrected": fixed, "computed": computed, "checks": checks, "rescored": True,
            "computed_before": stored_.get("computed"), "rescored_on": day, "rescored_list": source}


# ---------------------------------------------------------------- migration 21: every older review rescored once (§1)

# Every place a job's result keeps a review, and the copies of its score and verdict that follow it: (where the review
# is, when it applies, [(where a score is, where its verdict is)]), each copy set only where the result holds it. The
# step walks this one registry, so Use revised lands the rescored landing (§1, §2.6).
SCORE_COPIES = (
    (("review",), lambda r: True, [(("review_score",), ("review_verdict",))]),
    (("detail", "columns", "review"), lambda r: True,
     [(("detail", "columns", "review_score"), ("detail", "columns", "review_verdict")),
      (("detail", "landing", "review_score"), ("detail", "landing", "review_verdict")), (("detail", "revised_score"), None)]),
    (("detail", "revised_review"), lambda r: True, [(("detail", "revised_score"), None)]),   # its landing sits with the columns' review
    (("detail", "earlier_review"), lambda r: True, [(("detail", "earlier_score"), None)]),
    (("revised_review",), lambda r: True, [(("revised_score",), None), (("review_score",), ("review_verdict",))]),   # the result's own only when it landed revised
    (("earlier_review",), lambda r: True, [(("earlier_score",), None)]),
)


def older(stored_) -> bool:
    """A review stored before the checks in code: a reply, and neither a corrected one nor an unscored mark."""
    return isinstance(stored_, dict) and bool(stored_.get("reply")) and "corrected" not in stored_ and "unscored" not in stored_


def dig(value, path):
    for key in path:
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and isinstance(key, int) and 0 <= key < len(value):
            value = value[key]
        else:
            return None
    return value


def job_places(result: dict) -> list[tuple[tuple, list]]:
    """Every (review path, score copies) a job's result holds: the registry's places, and each pass's review in
    `layers` or the detail's `passes`, a landed pass's copied to the result's own score."""
    out = [(path, copies) for path, applies, copies in SCORE_COPIES if applies(result)]
    for top in (("layers",), ("detail", "passes")):
        passes = dig(result, top)
        if isinstance(passes, list):
            for k, entry in enumerate(passes):
                landed = isinstance(entry, dict) and entry.get("pass") == result.get("landed_pass") and top == ("layers",)
                out.append(((*top, k, "review"), [(("review_score",), ("review_verdict",))] if landed else []))
    return out


def review_key(stored_: dict) -> str:
    """One review wherever it is kept: its llm_call, else its reply's hash."""
    if stored_.get("llm_call_id") is not None:
        return f"call:{stored_['llm_call_id']}"
    return "reply:" + hashlib.sha256(json.dumps(stored_.get("reply"), sort_keys=True, default=str).encode()).hexdigest()


def sent_postings(conn: sqlite3.Connection) -> set:
    return {r["posting_id"] for r in conn.execute("SELECT posting_id FROM application WHERE submitted_at IS NOT NULL")}


def rescore_read(conn: sqlite3.Connection, *, pages: Path, latex: Path, day: str, checks: dict | None = None) -> dict:
    """Migration 21's read, with no write lock held (§1): every older review, on an application not yet sent and in
    the result of a job of a posting with no sent application (job_places), each scored once over its own page
    (`rescored`), found under `pages` as the live service would find it: an application's at its resume_path, a job
    review's at the page its result names, any other review of the same call at that call's page, else unscored. One
    bad review (a job with no posting, a missing posting, an unreadable page) is stored as unscored and the step goes
    on. {targets, sent, rescored, unscored, ready, why}: `ready` False, with no target, when review_checks.ready
    refused, and why."""
    sent_to = sent_postings(conn)
    targets, page_of, sent = [], {}, 0
    for row in conn.execute("SELECT id, posting_id, resume_path, submitted_at, review FROM application"):
        try:
            stored_ = json.loads(row["review"] or "{}")
        except ValueError:
            continue
        if not older(stored_):
            continue
        if row["submitted_at"] is not None:
            sent += 1                                # sent with its score and verdict: left as it was
            continue
        targets.append({"table": "application", "id": row["id"], "path": ("review",), "copies": [], "review": stored_, "posting_id": row["posting_id"]})
        if row["resume_path"]:
            page_of.setdefault(review_key(stored_), row["resume_path"])
    for row in conn.execute("""SELECT id, payload, result FROM job WHERE result LIKE '%"reply"%'"""):
        try:
            payload, result = json.loads(row["payload"] or "{}"), json.loads(row["result"] or "{}")
        except ValueError:
            continue
        posting_id = payload.get("posting_id") if isinstance(payload, dict) else None
        detail = result.get("detail") or {}
        natural = {("review",): result.get("resume_path"), ("detail", "columns", "review"): detail.get("pdf"),
                   ("detail", "revised_review"): detail.get("pdf"), ("detail", "earlier_review"): detail.get("resume_path"),
                   ("revised_review",): result.get("resume_path") if result.get("landed") == "revised" else None}
        for path, copies in job_places(result):
            stored_ = dig(result, path)
            if not older(stored_):
                continue
            if posting_id in sent_to:
                sent += 1
                continue
            if natural.get(path):
                page_of.setdefault(review_key(stored_), natural[path])
            if path == ("revised_review",) and result.get("landed") != "revised":
                copies = [(s, v) for s, v in copies if s != ("review_score",)]
            targets.append({"table": "job", "id": row["id"], "path": path, "copies": copies, "review": stored_, "posting_id": posting_id})
    plan = {"targets": [], "sent": sent, "rescored": 0, "unscored": 0, "ready": True, "why": None}
    if not targets:
        return plan                                  # no older review: no bank, no ledger, no page read
    try:
        review_checks.ready(latex, checks)
    except Exception as e:
        print(f"migration 21: the checks in code can't run, so no review is rescored: {type(e).__name__}: {e}", flush=True)
        return {**plan, "ready": False, "why": f"{type(e).__name__}: {e}"}
    done, postings = {}, {}
    for t in targets:
        key, page = review_key(t["review"]), page_of.get(review_key(t["review"]))
        if (key, page, t["posting_id"]) not in done:
            done[(key, page, t["posting_id"])] = one_rescore(conn, t, page, postings, pages=pages, latex=latex, day=day)
        t["new"] = done[(key, page, t["posting_id"])]
        plan["targets"].append(t)
    plan["rescored"] = sum("corrected" in t["new"] for t in plan["targets"])
    plan["unscored"] = sum("unscored" in t["new"] for t in plan["targets"])
    return plan


def one_rescore(conn, target: dict, page: str | None, postings: dict, *, pages: Path, latex: Path, day: str) -> dict:
    """One review rescored, or stored as unscored with why when it can't be: no posting, a missing posting, no page
    kept, or any error reading or checking it. Never raises: one bad review never fails the migration (§1)."""
    try:
        if target["posting_id"] is None:
            raise LookupError("its job names no posting")
        if target["posting_id"] not in postings:
            postings[target["posting_id"]] = db.get(conn, "posting", target["posting_id"])
        if page is None:
            raise LookupError("its page is no longer kept")
        return rescored(target["review"], posting=postings[target["posting_id"]], pdf_path=Path(pages) / page, latex=latex, day=day)
    except Exception as e:
        return {**target["review"], "unscored": f"{type(e).__name__}: {e}", "rescored_on": day}


def put(result: dict, path: tuple, copies: list, new: dict) -> None:
    """Set the review at `path` in a job's result, and each copy of its score and verdict the result holds."""
    dig(result, path[:-1])[path[-1]] = new
    if "corrected" not in new:
        return                                       # unscored: the score it had stands, everywhere
    for score_at, verdict_at in copies:
        for at, value in ((score_at, new["computed"]["score"]), (verdict_at, new["computed"]["verdict"])):
            if at and isinstance(dig(result, at[:-1]), dict) and at[-1] in dig(result, at[:-1]):
                dig(result, at[:-1])[at[-1]] = value


def rescore_write(conn: sqlite3.Connection, plan: dict) -> int:
    """Migration 21's write, inside the migration's one short transaction (§1): each rescore written beside its
    original only where the row still holds the review it read and its posting has no sent application, sent status
    re-read here for every row, job rows included; an application's score and verdict columns, and each copy the
    registry names, follow. How many places it wrote."""
    wrote, sent_to = 0, sent_postings(conn)
    for t in plan["targets"]:
        if t["posting_id"] in sent_to:
            continue                                 # sent since the read: its old score stands everywhere
        if t["table"] == "application":
            row = conn.execute("SELECT review, submitted_at FROM application WHERE id = ?", (t["id"],)).fetchone()
            if row is None or row["submitted_at"] is not None or json.loads(row["review"] or "{}") != t["review"]:
                continue                             # replaced or sent since it was read: left as it is
            columns = {"review": t["new"]}
            if "corrected" in t["new"]:
                columns |= {"review_score": t["new"]["computed"]["score"], "review_verdict": t["new"]["computed"]["verdict"]}
            db.update(conn, "application", t["id"], columns)
        else:
            row = conn.execute("SELECT result FROM job WHERE id = ?", (t["id"],)).fetchone()
            result = json.loads(row["result"] or "{}") if row else {}
            if dig(result, t["path"]) != t["review"]:
                continue
            put(result, t["path"], t["copies"], t["new"])
            db.update(conn, "job", t["id"], {"result": result})
        wrote += 1
    return wrote


def words(text: str) -> list[str]:
    """A fix's target or a bullet as words to compare, ellipses and quote marks gone (§2.6)."""
    return re.findall(r"[\w%+.-]+", NOT_WORDS.sub(" ", text).casefold())


PAGE_KEY = re.compile(r"B\d+")                       # a review input's key for a printed bullet (review_inputs.page_bullets)


def page_keys(stored: dict | None) -> dict[str, str]:
    """{key: what names its printed bullet}, from a stored review's keyed bullet rows ("B7", the page's seventh): the
    bank ID the review resolved it to, else its first words (§2.6). Empty for a review whose rows carry no keys."""
    rows = [*(review_score.scored_reply(stored).get("bullets") or []), *(review_score.model_reply(stored).get("bullets") or [])]
    return {b["id"]: b.get("bullet_id") or b.get("start") or "" for b in rows
            if isinstance(b.get("id"), str) and PAGE_KEY.fullmatch(b["id"])}


def target_bullet(target: str, printed: list[tuple[str, str]], keys: dict[str, str] | None = None) -> str | None:
    """The one printed bullet a fix's target names, by its bank ID, by the review input key `keys` maps to its bullet,
    or by the words it starts with. None when it matches no bullet or more than one (§2.6)."""
    head = re.match(r"\s*([\w-]+)", NOT_WORDS.sub(" ", target))
    if head and head[1] in dict(printed):
        return head[1]
    if keys and target.strip() in keys:
        return target_bullet(keys[target.strip()], printed) if keys[target.strip()] else None
    wanted = words(target)
    found = [bid for bid, text in printed if wanted and words(text)[:len(wanted)] == wanted]
    return found[0] if len(found) == 1 else None


def fix_sets(review: Review, printed: list[tuple[str, str]], selections, role_of, versions=(), pinned=(), exclusive=(), fixed=()) -> tuple[list[dict], list[dict]]:
    """(the fixes you can tick, the rest), each ranked and as the reviewer wrote it, and every fix listed is in
    one or the other (§2.6, §6). A tickable fix but an add has `target_id`, the one printed bullet its target
    names. A swap across roles, `role_of` telling, becomes a drop and an add for the tailor, both marked `split` with
    one value ("<out>><in>"), so the Scorecard shows them as one row and Revise sends both or neither, counted as the one
    proposal it was: at most TOP_FIXES proposals are tickable. The rest is a gap, a fix whose action no pass can
    take, rewrite and trim while rewrites are off among them, a swap or an add with a bullet the reviewer wasn't
    offered, a move, rewrite or trim of a selection, a target matching no bullet or several, marked `unmatched`,
    a swap or an add bringing in a second version of a bullet (`versions`, the ledger's groups), marked
    `version_of` with the bullet it would repeat, an add or a swap across roles that would put a seventh bullet
    under a role, marked `full_role` with the role, a drop, swap, rewrite or trim of a bullet `pinned` to the
    page's variant, any fix that could leave a bullet `fixed` at its place (an entry pin, J7, rule R6) off it: a move of any bullet in
    its entry, and a drop or a swap out of the entry of a bullet printed ahead of it; and any fix past the limit:
    nothing to tick, and the Scorecard's Gaps row shows it. A drop and an add in one full role are one swap, marked
    `joined` with their ranks."""
    usable, rest = sorted_fixes(review, printed, selections, role_of, versions, pinned, exclusive, fixed)
    return usable, [fix for fix, _ in rest]


GAP_REASONS = ("gap", "rewording_off", "not_offered", "selection", "unmatched", "second_version", "founding_pair", "role_full", "pinned",
               "past_limit", "plan_page", "summary")   # why a fix is on the Gaps row (§6); plan_page: not on a requirement-first page yet
                                                        # (Nov 12); summary: no fix rewrites it, Robin's own words in Revise do (Nov 12)
# A fix naming the summary, by the word or by a summary sentence's review key (S1): the review reads and scores the summary,
# and its notes may name a problem with it, but no fix it proposes rewrites it (Robin, Nov 12, 19:57).
SUMMARY_TARGET = re.compile(r"\s*(?:the\s+)?(?:summary\b|S\d+\b)", re.I)


def rival_of(bid: str, target: str | None, printed: list[str], brought: list[str], exclusive) -> tuple[str, str] | None:
    """(the bullet it may never print beside, "page" or "fix") when bringing `bid` in would put one of an exclusive pair
    (a founding bullet and one meta.founding_excludes names; none since L20 retired, 2026-11-06) on a page that prints the other, other than the swap's own target, or one an earlier usable fix brings
    in (§2.6, build 7.3)."""
    for pair in exclusive:
        if bid in pair:
            for other, source in [*((x, "page") for x in printed if x != target), *((x, "fix") for x in brought)]:
                if other != bid and other in pair:
                    return other, source
    return None


def second_version(bid: str, target: str | None, printed: list[str], brought: list[str], versions) -> tuple[str, str] | None:
    """(the bullet it would repeat, "page" or "fix") when bringing `bid` in would print a second version of a
    bullet the page prints, other than the swap's own `target`, or of one an earlier usable fix brings in (§2.6)."""
    for g in versions:
        if bid in g["bullets"]:
            for other, source in [*((x, "page") for x in printed if x != target), *((x, "fix") for x in brought)]:
                if other != bid and other in g["bullets"]:
                    return other, source
    return None


def joined(drop: dict, add: dict) -> dict:
    """A drop and an add in one full role as one swap: the add's bullet in place of the drop's, at the earlier
    rank, with both fixes' requirements and factors and both reasons, in rank order (§2.6)."""
    first, second = sorted((drop, add), key=lambda f: f["rank"])
    fix = {"rank": first["rank"], "action": "swap", "target": drop["target"], "with": add["with"],
           "serves": " ".join(s for s in (first.get("serves", "").strip(), second.get("serves", "").strip()) if s),
           "joined": [first["rank"], second["rank"]]}
    for key in ("requirements", "factors"):
        if key in drop or key in add:
            fix[key] = list(dict.fromkeys([*(first.get(key) or []), *(second.get(key) or [])]))
    return fix


def pairs_in_full_roles(fixes: list[dict], printed: list[tuple[str, str]], role_of, spare, pinned, keys=None) -> list[tuple[dict, dict]]:
    """(drop, add) for each drop and add in the same role where the page prints MAX_PER_ROLE bullets, paired
    in rank order. Only a drop that matches one printed bullet it may take out, and an add of an offered spare (§2.6)."""
    in_role: dict = {}
    for bid, _ in printed:
        in_role[role_of(bid)] = in_role.get(role_of(bid), 0) + 1
    full = {r for r, n in in_role.items() if n >= clarity.MAX_PER_ROLE}
    drops: dict = {}
    adds: dict = {}
    for fix in fixes:
        if fix["action"] == "drop" and (found := target_bullet(fix["target"], printed, keys)) and role_of(found) in full \
                and found not in pinned:
            drops.setdefault(role_of(found), []).append(fix)
        elif fix["action"] == "add" and fix["with"] in spare and role_of(fix["with"]) in full:
            adds.setdefault(role_of(fix["with"]), []).append(fix)
    return [pr for role in drops for pr in zip(drops[role], adds.get(role, []))]


def sorted_fixes(review: Review, printed: list[tuple[str, str]], selections, role_of, versions=(), pinned=(), exclusive=(), fixed=()
                 ) -> tuple[list[dict], list[tuple[dict, str]]]:
    """fix_sets, with each fix on the Gaps row beside its reason, one of GAP_REASONS, for the sentence the row shows (§6).
    A role's count is the bullets the page prints under it and those earlier usable fixes add, never less a drop,
    which may go unticked. A drop and an add in one full role are one swap (joined), which takes the usual
    checks; one that fails any leaves the two as the review wrote them (§2.6)."""
    usable, rest, brought = [], [], []
    proposals = [0]
    on_page = [bid for bid, _ in printed]
    in_role: dict = {}
    for bid in on_page:
        in_role[role_of(bid)] = in_role.get(role_of(bid), 0) + 1
    actions = (*ACTIONS, *REWORDING) if llm.policy()["rewrites"] else ACTIONS
    keys = page_keys(review.stored)                  # a target given as a review input key ("B7") names its bullet

    def displaces(fix: dict, found: str) -> bool:
        """Whether the fix could leave a printed entry pin (J7) off its place: any move in the pin's role or entry,
        whichever bullet it moves, and a drop, or a swap out to another role, of a bullet printed ahead of the pin (rule R6)."""
        for pin in fixed:
            if pin not in on_page or role_of(found) != role_of(pin):
                continue
            if fix["action"] == "move":
                return True
            ahead = [b for b in on_page[:on_page.index(pin)] if role_of(b) == role_of(pin)]
            leaves = fix["action"] == "drop" or (fix["action"] == "swap" and role_of(fix["with"]) != role_of(pin))
            if leaves and found in ahead:
                return True
        return False

    def judged(fix: dict) -> tuple[dict, str | None, str | None, str | None]:
        """(the fix as marked, why it is on the Gaps row or None, the printed bullet it names, the role it adds to)."""
        if fix["action"] != "add" and SUMMARY_TARGET.match(fix.get("target") or ""):   # never a summary (Robin, Nov 12)
            return fix, "summary", None, None
        if fix["action"] not in actions:
            return fix, "gap" if fix["action"] == "gap" else "rewording_off", None, None
        if fix["action"] in ("swap", "add") and fix["with"] not in review.spare:
            return fix, "not_offered", None, None
        if fix["action"] == "add":                   # its target is the role it goes under, and its bullet is `with`
            found = None
        elif (found := target_bullet(fix["target"], printed, keys)) is None:
            return {**fix, "unmatched": True}, "unmatched", None, None
        if fix["action"] in NEVER_ON_A_SELECTION and found in selections:
            return fix, "selection", found, None
        if fix["action"] in NEVER_ON_A_PIN and found in pinned:
            return fix, "pinned", found, None
        if found is not None and displaces(fix, found):  # an entry pin keeps its place (rule R6)
            return fix, "pinned", found, None
        if fix["action"] in ("swap", "add") and (clash := second_version(fix["with"], found, on_page, brought, versions)):
            return {**fix, "version_of": clash[0], "version_from": clash[1]}, "second_version", found, None
        if fix["action"] in ("swap", "add") and (other := rival_of(fix["with"], found, on_page, brought, exclusive)):
            return {**fix, "founding_with": other[0], "founding_from": other[1]}, "founding_pair", found, None
        adds_to = role_of(fix["with"]) if fix["action"] == "add" or (fix["action"] == "swap" and role_of(found) != role_of(fix["with"])) else None
        if adds_to is not None and in_role.get(adds_to, 0) + 1 > clarity.MAX_PER_ROLE:
            return {**fix, "full_role": adds_to}, "role_full", found, adds_to
        if proposals[0] == TOP_FIXES:
            return fix, "past_limit", found, adds_to
        return fix, None, found, adds_to

    def take(fix: dict, found: str | None, adds_to: str | None) -> None:
        proposals[0] += 1
        if fix["action"] in ("swap", "add"):
            brought.append(fix["with"])
        if adds_to is not None:
            in_role[adds_to] = in_role.get(adds_to, 0) + 1
        identified = {**fix, "target_id": found} if found else fix
        if fix["action"] == "swap" and role_of(found) != role_of(fix["with"]):
            split = f"{found}>{fix['with']}"           # one value on both halves: they pair by it, never by rank (§2.6, §6)
            usable.extend([{**identified, "action": "drop", "with": "", "split": split},
                           {**fix, "action": "add", "target": role_of(fix["with"]) or fix["target"], "split": split}])
        else:
            usable.append(identified)

    def place(fix: dict) -> None:
        marked, reason, found, adds_to = judged(fix)
        if reason is None:
            take(fix, found, adds_to)
        else:
            rest.append((marked, reason))

    fixes = sorted(review_score.model_reply(review.stored).get("fixes", []), key=lambda f: f["rank"])   # v2's in its corrected reply (build 7.3)
    pairs = pairs_in_full_roles(fixes, printed, role_of, review.spare, pinned, keys)
    partner = {id(d): (d, a) for d, a in pairs} | {id(a): (d, a) for d, a in pairs}
    for fix in fixes:
        if id(fix) not in partner:
            place(fix)
            continue
        drop, add = partner[id(fix)]
        if fix is not min((drop, add), key=lambda f: f["rank"]):
            continue                                 # the pair was placed at the earlier rank
        swap = joined(drop, add)
        _, reason, found, adds_to = judged(swap)
        if reason is None:
            take(swap, found, adds_to)
        else:
            for one in sorted((drop, add), key=lambda f: f["rank"]):
                place(one)
    return usable, rest


def usable_fixes(review: Review, printed: list[tuple[str, str]], selections, role_of, versions=(), pinned=(), exclusive=(), fixed=()) -> list[dict]:
    """The fixes a tailor pass can act on (§2.6)."""
    return fix_sets(review, printed, selections, role_of, versions, pinned, exclusive, fixed)[0]


def page_hash(pdf_path: Path) -> str:
    return hashlib.sha256(pdf_path.read_bytes()).hexdigest()


DELETED_ON_PAGE = "This page prints {} the bank no longer has{}. Tailor it again to review it."   # Robin, Nov 14 (issue #65)


def deleted_refusal(conn: sqlite3.Connection, posting: dict) -> str | None:
    """Why the review can't read this posting's unsent page, or None: the page prints a bullet the bank has since deleted

left out of the public code: the working candidate's own material
"""
    application = db.unsent_application(conn, posting["id"])
    tex = (ROOT / application["resume_path"]).with_suffix(".tex") if application and application["resume_path"] else None
    if tex is None or not tex.is_file():
        return None
    bank = ledger_mod.load_bank(str(CONFIG / "latex" / "bullets.tex"))
    gone = [(bid, rewrite) for bid, _, rewrite in review_inputs.page_items(tex.read_text(encoding="utf-8")) if bid not in bank]
    if not gone:
        return None
    read = {b.get("bullet_id"): b.get("start") for b in review_score.model_reply(application["review"]).get("bullets") or []}
    words = [f"'{plain.opening(rewrite or read[bid])}'" for bid, rewrite in gone if rewrite or read.get(bid)]
    return DELETED_ON_PAGE.format("a bullet" if len(gone) == 1 else "bullets", f" ({', '.join(words)})" if words else "")


FIXES_ONLY = "fixes_only"                             # review_resume's flag: Revise's Ask for fixes, review_fixes alone (issue #153)


def review_resume(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """Review the posting's unsent application as it stands and rewrite its review
    columns. A verdict never parks this job: it only reports (§2.1, §2.6). A posting
    that moved while this waited is left alone, with no call. With `fixes_only`, it asks
    the review's fixes alone for a review that skipped them (issue #153; fixes_for_page)."""
    posting = db.get(conn, "posting", payload["posting_id"])
    posting_id = posting["id"]
    refused = db.review_refusal(conn, posting)
    if refused:
        return {"posting_id": posting_id, "skipped": refused}
    if line := deleted_refusal(conn, posting):       # no call: a page from today's bank is a tailor away (issue #65)
        return {"posting_id": posting_id, "skipped": "deleted_bullet", "refused": line, "way_out": "tailor_again"}
    application = db.unsent_application(conn, posting_id)
    if payload.get(FIXES_ONLY):
        return fixes_for_page(conn, job_id, posting, application)
    if (page := payload.get("page")) is not None:   # a structurally revised page's overnight review (issue #96)
        if application["resume_path"] != page:
            return {"posting_id": posting_id, "skipped": "resume_changed"}
        if application["review_score"] is not None:  # a review of that page ran first: none again
            return {"posting_id": posting_id, "skipped": "reviewed"}
    pdf_path = ROOT / application["resume_path"]
    before = page_hash(pdf_path)
    from jobagent.agents import tailor           # the reply behind the page says whether it is a plan page (issue #26)
    reply = tailor.page_reply(conn, posting_id, application["resume_path"])
    version = tailor.version_built(conn, posting_id, application["resume_path"])   # a version page asks its fixes (issue 383)
    review = review_page(posting_id=posting_id, letter=posting["variant"], tex_path=pdf_path.with_suffix(".tex"), pdf_path=pdf_path,
                         jd=posting["jd_text"] or "", latex=CONFIG / "latex", conn=conn, job_id=job_id,
                         plan=bool(reply and "plan" in reply),
                         fixes_mode=llm.fixes_mode() if not version else VERSION_FIXES)   # issue 300: ask, by default
    with db.transaction(conn):
        fresh = db.get(conn, "application", application["id"])
        if fresh["submitted_at"] is not None or fresh["resume_path"] != application["resume_path"] or page_hash(pdf_path) != before:
            return {"posting_id": posting_id, "skipped": "sent_application" if fresh["submitted_at"] else "resume_changed"}
        db.update(conn, "application", application["id"], review.columns)
        db.review_items_on(conn, application["id"], review.columns["review"])
        db.waiting_page_rescored(conn, posting_id, review.score, review.stored)
    result = {"posting_id": posting_id, "application_id": application["id"], "review_score": review.score,
              "review_verdict": review.verdict, "review": review.stored,
              "models": {"review_v2" if review.stored.get("engine") == "v2" else "recruiter_review":
                         {"model": review.columns["review_model"], "prompt_hash": review.columns["review_prompt_hash"]}}}
    return {**result, **version_revise(conn, posting_id)} if version else result


VERSION_FIXES = "auto"                               # a version page's review asks its fixes whatever policy.fixes_mode says (issue 383)


def version_revise(conn: sqlite3.Connection, posting_id: int) -> dict:
    """After a version page's review (issue 383; Robin, Nov 22): the revise in code that follows it with no click, as
    this job's successor, `revise_resume` with `auto`, when the review offers a fix code builds (a move, a swap, a drop
    or an add); none for a page the review reads as send, or while a revise of the page is pending. {version_page,
    enqueue} or {version_page, revise: why none follows}."""
    from jobagent.agents import tailor
    said = {"version_page": True}
    posting = db.get(conn, "posting", posting_id)
    if db.pending_revise(conn, posting_id):
        return {**said, "revise": "revise_pending"}
    refused, start = tailor.revise_start_point(conn, posting)
    if refused:
        return {**said, "revise": refused}
    application, _, earlier, _, usable, _ = start
    if earlier is None:
        return {**said, "revise": tailor.ticks_refused(application)}
    if earlier.verdict == "send":
        return {**said, "revise": "send"}
    if not any(f["action"] in tailor.STRUCTURAL for f in usable):
        return {**said, "revise": "no_usable_fix"}
    return {**said, "enqueue": [{"kind": "revise_resume", "payload": {"posting_id": posting_id, tailor.AUTO: True}}]}


def fixes_for_page(conn: sqlite3.Connection, job_id: int, posting: dict, application: dict) -> dict:
    """Revise's Ask for fixes (issue #153, §2.6): `review_fixes` asked once for the page's stored typed review, which
    skipped them since they couldn't change its verdict, and its fixes and readings stored on that review; its score
    stays. Skipped with no call, as `fixes_asked`, when the review isn't one that skipped them (a new review landed, or
    it asked them already); and with nothing written when the page or its review changed during the call."""
    posting_id = posting["id"]
    stored_ = application["review"] if application["review_score"] is not None else None
    if not fixes_unasked(stored_):
        return {"posting_id": posting_id, "skipped": "fixes_asked"}
    pdf_path = ROOT / application["resume_path"]
    before = page_hash(pdf_path)
    from jobagent.agents import tailor           # the reply behind the page says whether it is a plan page (issue #26)
    reply = tailor.page_reply(conn, posting_id, application["resume_path"])
    latex = CONFIG / "latex"
    tex_path = pdf_path.with_suffix(".tex")
    fields = review_inputs.fields(posting["variant"], tex_path, pdf_path, posting["jd_text"] or "", latex,
                                  requirements=stored_["items"], plan=bool(reply and "plan" in reply))
    got = asked_fixes(conn, job_id, stored_, fields=fields, page=review_inputs.page_bullets_at(tex_path, latex), latex=latex,
                      title=posting["title"])
    review = v2_review(got, fields["bank"])
    with db.transaction(conn):
        fresh = db.get(conn, "application", application["id"])
        if fresh["submitted_at"] is not None:
            return {"posting_id": posting_id, "skipped": "sent_application"}
        if fresh["resume_path"] != application["resume_path"] or page_hash(pdf_path) != before:
            return {"posting_id": posting_id, "skipped": "resume_changed"}
        if (fresh["review"] or {}).get("llm_call_ids") != stored_.get("llm_call_ids"):   # a new review landed meanwhile
            return {"posting_id": posting_id, "skipped": "review_changed"}
        db.update(conn, "application", application["id"], review.columns)
    return {"posting_id": posting_id, "application_id": application["id"], FIXES_ONLY: True,
            "fixes": len(got["view"]["fixes"]), "review_verdict": review.verdict}


# ---------------------------------------------------------------- calibration, for cli eval (§2.6, §3)


def case_line(number: int, expect: dict, computed: dict) -> str:
    return (f"case {number} ({expect['name']}): score {computed['score']}, verdict {computed['verdict']},"
            f" coverage {computed['parts']['coverage']:.2f}")


def calibration_lines(expects: list[dict], scored: dict[str, dict]) -> tuple[list[str], int]:
    """Each case's gap and condition, with how many conditions missed. A case with
    no score misses whatever needed it. A miss is the model's reading, never a failed
    run (§3)."""
    lines, missed = [], 0

    def condition(text: str, holds: bool | None):
        nonlocal missed
        missed += holds is not True
        lines.append(f"{text}: {'holds' if holds else 'MISSES'}" if holds is not None else f"{text}: MISSES, no score")

    for expect in expects:
        name, own = expect["name"], scored.get(expect["name"])
        if "gap_from" in expect:
            other = scored.get(expect["gap_from"])
            lines.append(f"{name} minus {expect['gap_from']}: {own['score'] - other['score']:+.1f} (noise, no condition)"
                         if own and other else f"{name} minus {expect['gap_from']}: no score")
        if "below" in expect:
            other, by = scored.get(expect["below"]), expect.get("by")
            if by:
                condition(f"{name} at least {by} below {expect['below']}", own["score"] <= other["score"] - by if own and other else None)
            else:
                condition(f"{name} below {expect['below']}", own["score"] < other["score"] if own and other else None)
        if "score_below" in expect:
            limit = expect["score_below"]
            condition(f"{name} score below {limit}", own["score"] < limit if own else None)
        if "verdict_in" in expect:
            condition(f"{name} verdict in {' or '.join(expect['verdict_in'])}", own["verdict"] in expect["verdict_in"] if own else None)
    return lines, missed


# ---------------------------------------------------------------- the v2 engine (§2.6, The review, v2; build 7.3)
#
# Closed questions, one call per factor, each asked VOTES times with its items in an order seeded per vote; every answer
# corrected by code before the votes are counted; bullet verdicts cached by their text's hash; never asked more than
# VOTES times, near a line or not (Robin, Nov 7: "Do not re-ask it costs model"); at most REVIEW_V2_CALLS calls per review
# (rule 8). Nothing from an earlier review, score, fix or revision reaches a call.

VOTES = 3
ADAPTIVE_VOTES = 2                                   # policy.review_votes adaptive: two votes, a third only where needed (issue 135)
REVIEW_V2_CALLS = 60                                 # rule 8: the v2 review's call cap, the bank's first fill included
REVIEW_CAP = "review_cap"                            # the reason a review that reached it parks with
PAGE_PROMPTS = ("review_requirements", "review_traits", "review_consistency")
ITEM_PROMPTS = {"item_outcome": "outcome", "item_clear": "clear", "item_ownership": "ownership", "item_doubt": "doubt"}
SUMMARY_FACTORS = ("clear", "doubt")                 # what a summary sentence is asked: it is no bullet's impact or ownership


class StatusAnswer(BaseModel):
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)              # left out of the brief wording: written after its answer (#133)
    key: str
    status: Literal["shown", "named", "elsewhere", "missing"]
    quote: Text = ""
    reason: str


class StatusReply(BaseModel):
    """review_requirements' reply: one status per listed requirement (§2.6, The review, v2)."""
    model_config = STRICT
    items: list[StatusAnswer] = Field(min_length=1)


class YesNoAnswer(BaseModel):
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)              # left out of the brief wording: written after its answer (#133)
    key: str
    answer: Literal["yes", "no"]
    quote: Text = ""
    reason: str


class YesNoReply(BaseModel):
    """review_traits' and each item prompt's reply: yes or no per asked key, with a quote (§2.6, The review, v2)."""
    model_config = STRICT
    items: list[YesNoAnswer] = Field(min_length=1)


class QuotedAnswer(BaseModel):
    """An outcome or ownership vote: its quote is a string the schema requires, never null, and code counts a "yes"
    whose quote is empty or not in the bullet as "no" (§2.6, The review, v2)."""
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)              # left out of the brief wording: written after its answer (#133)
    key: str
    answer: Literal["yes", "no"]
    quote: str
    reason: str


class QuotedReply(BaseModel):
    """item_outcome's and item_ownership's reply (§2.6, The review, v2)."""
    model_config = STRICT
    items: list[QuotedAnswer] = Field(min_length=1)


class PairAnswer(BaseModel):
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)              # left out of the brief wording: written after its answer (#133)
    keys: list[str]
    kind: Literal["contradict", "repeat"]
    quote: Text = ""
    reason: str


class PairsReply(BaseModel):
    """review_consistency's reply: the pairs of items that contradict or repeat, possibly none (§2.6, The review, v2)."""
    model_config = STRICT
    pairs: list[PairAnswer]


class FixesReply(BaseModel):
    """review_fixes' reply: every candidate bullet's reading, then v1's fixes, so the Scorecard and Revise read them as
    v1's (§2.6, The review, v2; The projected score, build 7.7). A reply recorded before 7.7 has no readings."""
    model_config = STRICT
    readings: list[Reading] = Field(default_factory=list)
    fixes: list[Fix]


class TypedYesNoAnswer(BaseModel):
    """item_clear's answer in the typed review: reason before answer (0151); v2 keeps YesNoAnswer."""
    model_config = STRICT
    key: str
    quote: Text = ""
    reason: str
    answer: Literal["yes", "no"]


class TypedYesNoReply(BaseModel):
    model_config = STRICT
    items: list[TypedYesNoAnswer] = Field(min_length=1)


class TypedPairAnswer(BaseModel):
    """review_consistency's pair in the typed review: reason before the kind (0151); v2 keeps PairAnswer."""
    model_config = STRICT
    keys: list[str]
    quote: Text = ""
    reason: str
    kind: Literal["contradict", "repeat"]


class TypedPairsReply(BaseModel):
    model_config = STRICT
    pairs: list[TypedPairAnswer]


class TypedAnswer(BaseModel):
    """Reason before answer (Robin, Nov 8): the quote and the reason come first, the status last, agreeing with them."""
    model_config = STRICT
    key: str
    quote: Text = ""
    reason: str
    status: Literal["shown", "named", "missing"]


class TypedReply(BaseModel):
    """review_requirements' reply under the typed engine: shown, named or missing per asked item (§2.6, The review, typed)."""
    model_config = STRICT
    items: list[TypedAnswer] = Field(min_length=1)


class SoftAnswer(BaseModel):
    """Reason before answer (Robin, Nov 8): the quote and the reason first, the answer last."""
    model_config = STRICT
    key: str
    quote: Text = ""
    reason: str
    answer: Literal["present", "missing"]


class SoftReply(BaseModel):
    """review_soft's reply: present or missing per soft or mixed item, with a quote (§2.6, The review, typed)."""
    model_config = STRICT
    items: list[SoftAnswer] = Field(min_length=1)


CODEBOOK = ROOT / "config" / "review-codebook.md"   # Robin's added rules for the requirement question (build 7.6)


def codebook() -> str:
    """The codebook's rules (Robin's approved text, Nov 8), any comment left out; a missing file fails loudly (rule 6)."""
    if not CODEBOOK.is_file():
        raise ValueError("config/review-codebook.md is missing: the requirement question reads it (§2.6, rule 6)")
    return re.sub(r"<!--.*?-->", "", CODEBOOK.read_text(encoding="utf-8"), flags=re.S).strip()


def codebook_hash() -> str:
    """The codebook's rules' hash, kept beside the prompt hashes: an empty codebook has one too (build 7.6)."""
    return hashlib.sha256(codebook().encode("utf-8")).hexdigest()[:12]


def seeded(keys: list[str], seed: str, vote: int) -> list[str]:
    """The keys in this vote's order: shuffled by the SHA-256 of the input and the vote, so each vote's filled prompt,
    and its replay key, differs and is reproducible (§2.6, The review, v2)."""
    import random
    rng = random.Random(int.from_bytes(hashlib.sha256(f"{seed}|{vote}".encode()).digest()[:8], "big"))
    out = list(keys)
    rng.shuffle(out)
    return out


class Calls:
    """The v2 review's calls, counted against REVIEW_V2_CALLS: reaching it parks the job (rule 8)."""

    def __init__(self, conn: sqlite3.Connection, job_id: int | None, cap: int = REVIEW_V2_CALLS):
        self.conn, self.job_id, self.cap, self.ids, self.made = conn, job_id, cap, [], 0   # made: every call, a failed one too
        self.unanswered: list[dict] = []             # {prompt, key}: keys no reply answered, recorded and passed over

    def ask(self, prompt: str, reply, **fields) -> llm.Reply:
        if self.made >= self.cap:
            raise jobs.NeedsInput(REVIEW_CAP, detail={"prompt": prompt, "calls": self.made, "cap": self.cap})
        self.made += 1                               # rule 8 counts a call whose reply won't validate, too
        got = self.send(prompt, reply, fields)
        self.ids.append(got.llm_call_id)
        return got

    def send(self, prompt: str, reply, f: dict) -> llm.Reply:
        """Each v2 prompt's call with its fields named, as every agent names them (§3, §10)."""
        conn, job_id = self.conn, self.job_id
        if prompt == "review_traits":
            return llm.call("review_traits", conn=conn, job_id=job_id, reply=reply, page_block=f["page_block"], traits=f["traits"], order=f["order"])
        if prompt == "review_requirements":         # the codebook's rules, Robin's, from build 7.6 (§2.6)
            return llm.call("review_requirements", conn=conn, job_id=job_id, reply=reply, page_block=f["page_block"], codebook=codebook(),
                            order=f["order"])
        if prompt == "review_soft":
            return llm.call("review_soft", conn=conn, job_id=job_id, reply=reply, page_block=f["page_block"], codebook=codebook(),
                            order=f["order"])                       # the codebook's rules, rule 11 and the soft rule (Nov 8)
        if prompt == "review_consistency":
            return llm.call("review_consistency", conn=conn, job_id=job_id, reply=reply, page_block=f["page_block"], order=f["order"],
                            wording=f.get("wording"))       # v2's wording or the typed one (0151)
        if prompt == "review_fixes":
            return llm.call("review_fixes", conn=conn, job_id=job_id, reply=reply, page_block=f["page_block"], failures=f["failures"],
                            bank=f["bank"], selections=f["selections"], pinned=f["pinned"], codebook=codebook())   # Nov 8
        if prompt == "item_outcome":
            return llm.call("item_outcome", conn=conn, job_id=job_id, reply=reply, role_block=f["role_block"], order=f["order"])
        if prompt == "item_clear":
            return llm.call("item_clear", conn=conn, job_id=job_id, reply=reply, role_block=f["role_block"], order=f["order"],
                            wording=f.get("wording"))
        if prompt == "item_ownership":
            return llm.call("item_ownership", conn=conn, job_id=job_id, reply=reply, role_block=f["role_block"], order=f["order"])
        if prompt == "item_doubt":
            return llm.call("item_doubt", conn=conn, job_id=job_id, reply=reply, role_block=f["role_block"], order=f["order"])
        raise ValueError(f"{prompt} is no v2 or typed review prompt")

    def keyed(self, prompt: str, reply, keys: list[str], **fields) -> llm.Reply:
        """A call whose reply answers each asked key once, asked again once when it doesn't (REVIEW_ATTEMPTS). A reply that
        still misses keys never stops a run: its first answer to each asked key is kept, the keys it missed are asked once
        more alone (their `order` only), and any still missing are recorded unanswered (`self.unanswered`) and passed over;
        the reply holds only answered keys, each answer's call in `fields["call_of"]` (2026-11-07). Only the spending
        cap or a lost connection stops a run."""
        got = None
        for attempt in range(1, REVIEW_ATTEMPTS + 1):
            try:
                got = self.ask(prompt, reply, **fields)
            except UNPARSED:                         # a reply that won't parse or validate answers no key
                continue
            answered = [a["key"] for a in got.fields["items"]]
            if sorted(answered) == sorted(keys):
                return got
        by_key: dict = {}
        call_of: dict = {}
        more = None
        for a in got.fields["items"] if got else []:
            if a["key"] in keys and a["key"] not in by_key:
                by_key[a["key"]], call_of[a["key"]] = a, got.llm_call_id
        if missing := [k for k in keys if k not in by_key]:
            try:
                more = self.ask(prompt, reply, **{**fields, "order": ", ".join(missing)})
            except UNPARSED:
                more = None
            for a in more.fields["items"] if more else []:
                if a["key"] in missing and a["key"] not in by_key:
                    by_key[a["key"]], call_of[a["key"]] = a, more.llm_call_id
            got = got or more
        self.unanswered += [{"prompt": prompt, "key": k} for k in keys if k not in by_key]
        if got is None:                              # no reply validated at all: every key unanswered, no row written
            model, phash = prompt_stamp(prompt)
            got = llm.Reply({"items": []}, model, phash, None)
        return replace(got, fields={**got.fields, "items": [by_key[k] for k in keys if k in by_key], "call_of": call_of},
                       replayed=got.replayed or bool(more and more.replayed))   # each call's rows checked apart (logged)


def lost_at(quote: str | None) -> str:
    """What code knows of an unclear vote with no reason, the brief wording's (#133): the words it says lose a reader."""
    return f"loses a reader at '{quote.strip()}'" if quote and quote.strip() else ""


# The prompts v2 and the typed review share, each with a wording per engine (0151): v2's is its text as it was, the
# typed review's reasons before it answers. Every other prompt has one wording.
WORDINGS = {"item_clear": {"v2": "v", "typed": "t"}, "review_consistency": {"v2": "v", "typed": "t"}}


def wording(prompt: str, engine: str = "v2") -> str | None:
    """A shared prompt's wording for an engine, or None for a prompt with one wording."""
    return WORDINGS.get(prompt, {}).get(engine)


def brief(prompt: str, engine: str = "v2") -> bool:
    """Does a call of this prompt send its brief wording under this engine (#133)? Only v2's answers write their reason
    after the answer; the typed review's reason first, so its calls send the full wording whatever policy.brief says."""
    return engine == "v2" and prompt in llm.BRIEF_PROMPTS and llm.brief_wanted(prompt)


def prompt_stamp(prompt: str, engine: str = "v2") -> tuple[str, str]:
    """(the model a call of this prompt runs on, its prompt hash, the engine's wording's, full or brief) (§2.6, #133)."""
    return llm.knob(llm.policy(), "models", prompt), llm.variant_hash(llm.load(prompt)[0], wording(prompt, engine), brief=brief(prompt, engine))


def cache_stamp(prompt: str, context: str, engine: str = "v2") -> dict:
    """What a cached bank verdict must have been given under: the prompt's model, prompt hash, thinking mode and effort,
    each as a call of it would send them now, the policy and any overlay applied, and the hash of the bank block it was
    judged in, which a bank row keeps in `page_hash` (§1, §2.6, The review, v2)."""
    pol = llm.policy()
    model, phash = prompt_stamp(prompt, engine)
    return {"model": model, "prompt_hash": phash, "thinking": (pol.get("thinking") or {}).get(prompt),
            "effort": (pol.get("effort") or {}).get(prompt), "context": review_score.text_hash(context)}


def call_of(got: llm.Reply, row: dict) -> int:
    """The call whose reply gave this row's answer: a key asked again alone was answered by that call (Calls.keyed)."""
    return (got.fields.get("call_of") or {}).get(row.get("item_key"), got.llm_call_id)


def write_rows(conn: sqlite3.Connection, got: llm.Reply, rows: list[dict], stamp: dict) -> None:
    """Each row under the call that answered it, but a replayed call's whose rows exist (logged, §1, §2.1)."""
    done = logged(conn, got, [call_of(got, row) for row in rows])
    with db.transaction(conn):
        for row in rows:
            if call_of(got, row) in done:
                continue
            db.insert(conn, "review_item", {**stamp, "llm_call_id": call_of(got, row), "model": got.model, "prompt_hash": got.prompt_hash, **row})


def cached_votes(conn: sqlite3.Connection, factor: str, item_hash: str, stamp: dict, since: int = 0) -> list[dict]:
    """A bank bullet's verdict on one question: its stored votes given under `stamp` (model, prompt hash, thinking mode,
    effort, the last two read from each vote's llm_call, and the bank block's hash) after llm_call `since`, the first
    stored of each vote number, one to three of them (fill_votes), or [] with none. A verdict with fewer than three
    counts with the votes it has, uncertain, never voided; the next fill asks only its missing votes, and no review adds
    a vote past three (§2.6; 2026-11-07); a suite run's --fresh-bank reads only its own round's (build 7.3)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT r.vote, r.answer, r.quote, r.quote_verified, r.reason, r.llm_call_id FROM review_item r JOIN llm_call c ON c.id = r.llm_call_id"
        " WHERE r.scope = 'bank' AND r.factor = ? AND r.item_hash = ? AND r.model = ? AND r.prompt_hash = ? AND c.thinking IS ?"
        " AND c.effort IS ? AND r.page_hash IS ? AND r.llm_call_id > ? ORDER BY r.id",
        (factor, item_hash, stamp["model"], stamp["prompt_hash"], stamp["thinking"], stamp["effort"], stamp["context"], since))]
    return fill_votes(rows)


def fill_votes(rows: list[dict]) -> list[dict]:
    """One bullet's verdict on one question from its stored rows: the first row of each vote number 1 to 3, in vote order;
    fewer than three when a vote went unanswered (Calls.keyed), [] with none (2026-11-07)."""
    first: dict = {}
    for r in rows:
        if 1 <= r["vote"] <= VOTES:
            first.setdefault(r["vote"], r)
    return [first[v] for v in sorted(first)]


NUMBER_WORDS = re.compile(r"\bzero\b(?![-\u2010-\u2014])|\b(?:halved|doubled|tripled|quadrupled|half|twice|double|triple|quadruple|"
                          + "|".join(ledger_mod.NUMBER_WORD_VALUES) + r")\b", re.I)


def states_number(text: str, ledger: dict) -> bool:
    """Does an item state a number, in digits (review_checks.metrics) or in words (halved, doubled, tripled, quadrupled, a
    number spelled out, zero among them as a word of its own ("to zero", "zero API calls", never "zero-shot" or
    "zero-downtime", with an ASCII hyphen or any of U+2010 to U+2014, build 7.4), a "-fold" word such as threefold or tenfold, as ledger.NUMBER_WORD reads them)? Only such an item
    can state a measured outcome (§2.6)."""
    return bool(review_checks.metrics(text, ledger)) or bool(NUMBER_WORDS.search(text)) or bool(ledger_mod.NUMBER_WORD.search(text))


def item_answer(factor: str, answer: str, quote: str, text: str, ledger: dict) -> str:
    """One vote on an item as code corrects it, before any majority (§2.6, The review, v2): an outcome or ownership "yes",
    or a doubt, whose quote is empty or isn't in that item is "no"; a clarity "yes" needs no quote, since no quote can
    prove clarity; an outcome "yes" on an item that states no number, in digits or words, is "no", since only a measured
    outcome earns impact and code reads the numbers."""
    if answer != "yes" or factor == "clear":
        return answer
    if review_score.quote_verified(quote, [text]) != 1:
        return "no"
    if factor == "outcome" and not states_number(text, ledger):
        return "no"
    return "yes"


def pair_holds(quote: str, pair: tuple, at: dict, printed: list[dict]) -> bool:
    """Does a consistency vote's quote verify as two places, one in each of the two items the pair names (§2.6)?"""
    places = [p for p in (quote or "").split(review_score.QUOTE_PLACES) if review_score.words(p)]
    if len(places) != 2:
        return False
    texts = [printed[at[k]]["text"] for k in pair]
    found = lambda place, text: review_score.place_found(place, [text])
    return (found(places[0], texts[0]) and found(places[1], texts[1])) or (found(places[0], texts[1]) and found(places[1], texts[0]))


def item_entries(keyed: list[dict], page: list[dict], bank: dict, credential: set, in_block: set | None = None) -> list[dict]:
    """Each printed bullet and summary sentence the bullet questions judge: a bullet printing its bank text at scope `bank`,
    asked by its bank ID, read and cached by its bank text's hash, so a page and a fill of the bank alone share one
    verdict; a rewrite, an unmatched bullet, a summary sentence, and a bullet the bank block doesn't hold (`in_block`, the
    IDs the block lists; a bullet a frozen ledger holds back but its page prints) at scope `page`, asked in each review
    with its role's printed items, never blind (§2.6, The review, v2; build 7.4)."""
    entries = []
    for k in keyed:
        if k["kind"] not in ("bullet", "summary"):
            continue
        b = next((x for x in page if x["key"] == k["key"]), None)
        bid = b.get("id") if b else None
        unchanged = bool(bid) and bid != k["key"] and bid in bank and review_score.strict_equal(k["text"], bank[bid])   # build 7.4: strictly
        cached = unchanged and (in_block is None or bid in in_block)
        text = bank[bid] if cached else k["text"]
        entries.append({**k, "text": text, "id": bid if bid != k["key"] else None, "scope": "bank" if cached else "page",
                        "ask_key": bid if cached else k["key"], "hash": review_score.text_hash(text),
                        "credential": bid in credential, "votes": {}})
    return entries


def block_groups(block: str) -> list[set]:
    """The bullet IDs of each role section ("== role ==") of a bank block, in order: what calibration judges in one call,
    so a reply never has to keep every bullet of the bank, near-identical variants among them, apart at once."""
    groups: list[set] = [set()]
    for line in block.splitlines():
        if line.startswith("== "):
            groups.append(set())
        elif m := re.match(r"^(\S+): ", line):
            groups[-1].add(m[1])
    return [g for g in groups if g]


def block_ids(block: str) -> set:
    """The bullet IDs a bank block lists, each on its own 'ID: text' line."""
    return set(re.findall(r"^(\S+): ", block, re.M))


def item_factors(entry: dict) -> list[str]:
    """The bullet questions an entry is asked: a summary sentence clarity and doubt only, a credential line no outcome."""
    if entry["kind"] == "summary":
        return list(SUMMARY_FACTORS)
    return [f for f in ITEM_PROMPTS.values() if not (f == "outcome" and entry["credential"])]


MODEL = "_model"                                     # a review_item factor's suffix for the model's own answer, where code changed it


def ask_items(calls: "Calls", conn: sqlite3.Connection, prompt: str, group: list[dict], context: str, votes: range, scope: str,
              ledger: dict, stamp: dict, engine: str = "v2") -> None:
    """One call per vote for every item in `group`: bank bullets in the bank's fixed context, page items in their roles'
    printed items; each vote corrected by code before it is stored, the model's own answer kept beside it as a
    `<factor>_model` row wherever code changed it (§1, §2.6, build 7.4). A bank fill is all or nothing."""
    factor = ITEM_PROMPTS[prompt]
    keys = [e["ask_key"] for e in group]
    reply = QuotedReply if factor in ("outcome", "ownership") else TypedYesNoReply if engine == "typed" else YesNoReply
    held: list = []                                  # a bank fill's votes, saved together once all three are in
    for vote in votes:
        got = calls.keyed(prompt, reply, keys, role_block=context, order=", ".join(seeded(keys, llm.input_hash(context) + prompt, vote)),
                          wording=wording(prompt, engine))
        by_key = {a["key"]: a for a in got.fields["items"]}
        rows = []
        for e in group:
            if (a := by_key.get(e["ask_key"])) is None:   # unanswered after its re-ask: no vote, recorded (Calls.keyed)
                continue
            answer = item_answer(factor, a["answer"], a["quote"], e["text"], ledger)
            verified = review_score.quote_verified(a["quote"], [e["text"]])
            rows.append({"factor": factor, "item_key": e["ask_key"], "item_hash": e["hash"], "vote": vote, "answer": answer,
                         "quote": a["quote"] or None, "quote_verified": verified, "reason": a.get("reason", "") or None, "bullet_id": e["id"]})
            if answer != a["answer"]:
                rows.append({**rows[-1], "factor": factor + MODEL, "answer": a["answer"]})
            if scope == "page":
                e["votes"].setdefault(factor, []).append({"answer": answer, "raw": a["answer"], "quote": a["quote"], "verified": verified,
                                                          "reason": a.get("reason", ""), "vote": vote})
        if scope == "bank":
            held.append((got, rows))
        else:
            write_rows(conn, got, rows, stamp)
    if held:                                         # all or nothing: a fill stopped short saves none of its votes
        with db.transaction(conn):
            for got, rows in held:
                done = logged(conn, got, [call_of(got, row) for row in rows])
                for row in rows:
                    if call_of(got, row) in done:
                        continue
                    db.insert(conn, "review_item", {"scope": "bank", "posting_id": None, "page_hash": review_score.text_hash(context),
                                                    "llm_call_id": call_of(got, row), "model": got.model, "prompt_hash": got.prompt_hash, **row})


def bank_fill(calls: "Calls", conn: sqlite3.Connection, prompt: str, entries: list[dict], bank_context: str, ledger: dict, since: int = 0,
              engine: str = "v2", adaptive: bool = False) -> int:
    """Judge every bank-scope entry missing any of its three votes on this prompt's question, in the bank's fixed
    context, asking each only for the votes it lacks: an unjudged bullet all three, one a vote went unanswered for that
    vote alone (2026-11-07); returns how many were asked (§2.6). `adaptive` (item_clear under policy.review_votes
    adaptive, issue 135): votes 1 and 2 first, then vote 3 only for a bullet whose stored votes don't settle it at two
    (clear_settled); a bullet already holding three is never asked again."""
    factor = ITEM_PROMPTS[prompt]
    here = cache_stamp(prompt, bank_context, engine)
    asked: set = set()

    def fill(numbers: range, wanted=lambda have: True) -> None:
        lacking = {}
        for e in entries:
            if e["scope"] == "bank" and factor in item_factors(e):
                have = cached_votes(conn, factor, e["hash"], here, since)
                held = {v["vote"] for v in have}
                if wanted(have) and (missing := [v for v in numbers if v not in held]):
                    lacking[e["key"]] = (e, missing)
        for vote in numbers:                         # each vote's call over the bullets that lack it
            if group := [e for e, missing in lacking.values() if vote in missing]:
                ask_items(calls, conn, prompt, group, bank_context, range(vote, vote + 1), "bank", ledger, {}, engine)
        asked.update(lacking)

    fill(range(1, (ADAPTIVE_VOTES if adaptive else VOTES) + 1))
    if adaptive:
        fill(range(VOTES, VOTES + 1), lambda have: not clear_settled(have))
    return len(asked)


def bank_votes(conn: sqlite3.Connection, factor: str, item_hash: str, stamp: dict, since: int = 0) -> list[dict]:
    """A bank bullet's verdict on one question as votes, each corrected answer with the model's own beside it (§2.6)."""
    out = []
    for v in cached_votes(conn, factor, item_hash, stamp, since):
        model = conn.execute("SELECT answer FROM review_item WHERE llm_call_id = ? AND item_hash = ? AND factor = ? AND scope = 'bank'",
                             (v["llm_call_id"], item_hash, factor + MODEL)).fetchone()
        out.append({"answer": v["answer"], "raw": model[0] if model else v["answer"], "quote": v["quote"] or "",
                    "verified": v["quote_verified"], "reason": v["reason"] or "", "vote": v["vote"]})
    return out


def judge_bank(conn: sqlite3.Connection, job_id: int | None, *, latex: Path, ids: list[str], also: tuple = (), cap: int | None = None) -> dict:
    """The four bullet questions on bank bullets by ID, alone, in the bank's fixed context, as a page's fill asks them and
    into the same cache: what calibration asks of the labelled bullets no frozen page prints (§2.6, build 7.4). Returns
    {id: {factor: votes}}, each vote with its corrected and raw answer."""
    latex = Path(latex)
    bank = review_checks.bank_of(latex)
    context = review_inputs.bank_block(latex)
    groups = block_groups(context)                    # by the block's role sections, never every bullet in one call (2026-11-07)
    # rule 8: every group's three votes on every question, each asked at most twice and its missing keys once more
    calls = Calls(conn, job_id, len(groups) * len(ITEM_PROMPTS) * VOTES * (REVIEW_ATTEMPTS + 1) if cap is None else cap)
    listed = block_ids(context)
    if missing := [bid for bid in ids if bid not in bank or bid not in listed]:
        raise ValueError(f"bank bullets the {latex.name} block doesn't list: {missing}")
    credential = set().union(*(ledger_mod.credential_lines(review_inputs.read_claims(d)) for d in (latex, *map(Path, also))))
    ledger = review_checks.inputs(latex)["ledger"]
    entries = [{"key": bid, "ask_key": bid, "id": bid, "text": bank[bid], "hash": review_score.text_hash(bank[bid]), "kind": "bullet",
                "scope": "bank", "role": "", "credential": bid in credential, "votes": {}} for bid in ids]
    for prompt in ITEM_PROMPTS:
        for group in groups:
            if part := [e for e in entries if e["id"] in group]:
                bank_fill(calls, conn, prompt, part, context, ledger)
    return {e["id"]: {f: bank_votes(conn, f, e["hash"], cache_stamp(p, context)) for p, f in ITEM_PROMPTS.items() if f in item_factors(e)}
            for e in entries} | {"_calls": calls.ids, "_unanswered": calls.unanswered}


def consistency_vote(calls: "Calls", conn: sqlite3.Connection, *, block: str, keyed: list[dict], printed: list[dict], seed: str,
                     vote: int, pairs: dict, stamp: dict, engine: str = "v2") -> dict:
    """One vote of review_consistency: the pairs of printed items that contradict or repeat, each kept in `pairs` with the
    votes that listed it only when its quote is in both its items; every pair a review_item row (§2.6). Returns the
    vote's `held` pairs ({(pair, kind)}) and whether any pair's quote `failed` code's check (issue 135)."""
    known = {k["key"] for k in keyed}
    at_of = {k["key"]: k["at"] for k in keyed}
    keys = [k["key"] for k in keyed]
    got = calls.ask("review_consistency", TypedPairsReply if engine == "typed" else PairsReply, page_block=block,
                    order=", ".join(seeded(keys, seed + "C", vote)), wording=wording("review_consistency", engine))
    rows, seen, held, failed = [], set(), set(), False
    for p in got.fields["pairs"]:
        pair = tuple(sorted(set(p["keys"])))
        if len(pair) != 2 or not set(pair) <= known or (pair, p["kind"]) in seen:
            continue                                 # a pair naming no printed item, or itself, is no pair
        seen.add((pair, p["kind"]))
        holds = pair_holds(p["quote"], pair, at_of, printed)
        verified = int(holds)
        failed = failed or not holds
        if holds:                                    # a pair counts in a vote only when its quote is in both its items
            held.add((pair, p["kind"]))
            entry = pairs.setdefault((pair, p["kind"]), {"keys": list(pair), "kind": p["kind"], "listed": {}, "quote": p["quote"],
                                                         "reason": p.get("reason", ""), "verified": True})
            entry["listed"][vote] = True
        rows.append({"factor": "consistency", "item_key": "+".join(pair), "item_hash": None, "vote": vote, "answer": p["kind"],
                     "quote": p["quote"] or None, "quote_verified": verified, "reason": p.get("reason", "") or None, "bullet_id": None})
    if not rows:
        rows.append({"factor": "consistency", "item_key": None, "item_hash": None, "vote": vote, "answer": "none", "quote": None,
                     "quote_verified": None, "reason": None, "bullet_id": None})
    write_rows(conn, got, rows, stamp)
    return {"held": held, "failed": failed}


def requirement_settled(votes: list[dict]) -> bool:
    """Do a typed requirement item's votes settle it at two (policy.review_votes adaptive, issue 135)? Votes 1 and 2 both
    answered, the same status as code corrected it, and neither changed by code, so neither's quote failed its check."""
    return [v.get("vote") for v in votes] == [1, 2] and votes[0]["status"] == votes[1]["status"] \
        and all(v["status"] == v["model"] for v in votes)


def clear_settled(votes: list[dict]) -> bool:
    """Do a bullet's item_clear votes settle it at two (issue 135)? Votes 1 and 2 both answered, the same answer, and no
    "no" whose quote, the words that lose the reader, isn't in the bullet (a "yes" needs no quote). Takes a page entry's
    votes or a bank bullet's stored rows (`quote_verified`)."""
    verified = lambda v: v.get("verified", v.get("quote_verified"))
    return [v.get("vote") for v in votes] == [1, 2] and votes[0]["answer"] == votes[1]["answer"] \
        and not any(v["answer"] == "no" and verified(v) != 1 for v in votes)


def review_v2(conn: sqlite3.Connection, job_id: int | None, *, fields: dict, page: list[dict], items: list[dict], latex: Path,
              title: str | None, posting_id: int | None, strict: bool = True, also: tuple = (), fixes: bool = True,
              cap: int | None = None, since: int = 0, keep_view: bool = False) -> dict:
    """One v2 review of one page against the posting's list: the checks in code, the three page questions and the four
    bullet verdicts, voted and corrected by code, the score from review_score.score_v2, the fixes in v1's shape, every
    answer a review_item row. Returns the stored review: {engine, reply, corrected, computed, checks, llm_call_ids,
    prompt_hashes, model} (§2.6, The review, v2)."""
    latex = Path(latex)
    calls = Calls(conn, job_id, REVIEW_V2_CALLS if cap is None else cap)   # read at the call: rule 8's cap
    checks = review_checks.report(fields, page, latex=latex, items=items, title=title, strict=strict, also=also)
    printed = review_checks.items_of(fields, page)
    blocks = [item["text"] for item in printed]
    keyed = review_inputs.keyed_items(fields, page)
    block = review_inputs.page_block(fields, keyed)
    stamp = {"scope": "page", "posting_id": posting_id, "page_hash": review_score.page_hash(fields["resume_text"])}
    seed = llm.input_hash(block)
    bank = review_checks.bank_of(latex)
    # A frozen bank's older ledger may predate the list: today's, in `also`, names the same IDs (build 7.3).
    credential = set().union(*(ledger_mod.credential_lines(review_inputs.read_claims(d)) for d in (latex, *map(Path, also))))

    # ---- the page questions
    reqs = [{"id": rid, "text": review_score.item_text(q), "kind": q["section"], "votes": []} for rid, q in zip(review_score.item_ids(items), items)]
    traits = [{**t, "votes": []} for t in review_inputs.traits_keyed(fields.get("target_traits", ""))]
    pairs: dict = {}
    consistency_votes = [0]

    def ask_requirements(vote: int) -> None:
        keys = [q["id"] for q in reqs]
        got = calls.keyed("review_requirements", StatusReply, keys, page_block=block, order=", ".join(seeded(keys, seed + "R", vote)))
        by_key = {a["key"]: a for a in got.fields["items"]}
        rows = []
        for q in reqs:
            if (a := by_key.get(q["id"])) is None:
                continue
            fixed = review_checks.requirement_status(a["status"], a["quote"], printed)
            q["votes"].append({**fixed, "quote": a["quote"], "reason": a.get("reason", "")})
            holder = [printed[i]["id"] for i in fixed["bullets"] if printed[i].get("id")]
            rows.append({"factor": "requirement", "item_key": q["id"], "item_hash": review_score.text_hash(q["text"]), "vote": vote,
                         "answer": fixed["status"], "quote": a["quote"] or None, "quote_verified": fixed["verified"],
                         "reason": a.get("reason", "") or None, "bullet_id": holder[0] if len(holder) == 1 else None})
            if fixed["status"] != a["status"]:          # the model's own answer, where code changed it (build 7.4)
                rows.append({**rows[-1], "factor": "requirement_model", "answer": a["status"]})
        write_rows(conn, got, rows, stamp)

    def ask_traits(vote: int) -> None:
        if not traits:
            return
        keys = [t["key"] for t in traits]
        listing = "\n".join(f"{t['key']}: {t['trait']}" for t in traits)
        got = calls.keyed("review_traits", YesNoReply, keys, page_block=block, traits=listing, order=", ".join(seeded(keys, seed + "T", vote)))
        by_key = {a["key"]: a for a in got.fields["items"]}
        rows = []
        for t in traits:
            if (a := by_key.get(t["key"])) is None:
                continue
            verified = review_score.quote_verified(a["quote"], blocks)
            answer = "yes" if a["answer"] == "yes" and verified == 1 else "no"      # a yes whose quote isn't on the page counts as no
            t["votes"].append({"answer": answer, "raw": a["answer"], "quote": a["quote"], "reason": a.get("reason", "")})
            rows.append({"factor": "trait", "item_key": t["key"], "item_hash": review_score.text_hash(t["trait"]), "vote": vote, "answer": answer,
                         "quote": a["quote"] or None, "quote_verified": verified, "reason": a.get("reason", "") or None, "bullet_id": None})
        write_rows(conn, got, rows, stamp)

    def ask_consistency(vote: int) -> None:
        consistency_vote(calls, conn, block=block, keyed=keyed, printed=printed, seed=seed, vote=vote, pairs=pairs, stamp=stamp)
        consistency_votes[0] += 1

    asked_page = {"review_requirements": ask_requirements, "review_traits": ask_traits, "review_consistency": ask_consistency}
    for vote in range(1, VOTES + 1):
        for prompt in PAGE_PROMPTS:
            asked_page[prompt](vote)

    # ---- the bullet and summary verdicts, a bank bullet's cached by its text's hash
    ledger = review_checks.inputs(latex)["ledger"]
    bank_context = review_inputs.bank_block(latex)
    entries = item_entries(keyed, page, bank, credential, block_ids(bank_context))

    factors_of = item_factors

    for prompt, factor in ITEM_PROMPTS.items():
        bank_fill(calls, conn, prompt, entries, bank_context, ledger, since)
        own = [e for e in entries if e["scope"] == "page" and factor in factors_of(e)]
        if own:
            roles = list(dict.fromkeys(e["role"] for e in own))
            context = review_inputs.role_block([(role, [{"key": x["ask_key"], "text": x["text"]} for x in entries if x["role"] == role]) for role in roles])
            ask_items(calls, conn, prompt, own, context, range(1, VOTES + 1), "page", ledger, stamp)

    # ---- tally and score
    def verdicts() -> None:
        for e in entries:
            for prompt, factor in ITEM_PROMPTS.items():
                if factor not in factors_of(e) or e["scope"] != "bank":
                    continue
                e["votes"][factor] = bank_votes(conn, factor, e["hash"], cache_stamp(prompt, bank_context), since)

    def judged() -> dict:
        verdicts()
        out_reqs = []
        for q in reqs:
            t = review_score.tally([v["status"] for v in q["votes"]], review_score.CREDIT_V2)
            pick = next((v for v in q["votes"] if v["status"] == t["answer"]), None) or (q["votes"][0] if q["votes"] else {})
            proof = pick.get("bullets") if t["answer"] == "shown" else None
            out_reqs.append({"id": q["id"], "text": q["text"], "kind": q["kind"], "tally": t, "pick": pick, "proof": proof,
                             "proof_ids": [printed[i].get("id") for i in proof or []],
                             "raw": review_score.tally([v["model"] for v in q["votes"]], review_score.CREDIT_V2),
                             "vote_list": [{"model": v["model"], "quote": v["quote"], "reason": v["reason"]} for v in q["votes"]]})
        out_bullets, out_summary = [], []
        for e in entries:
            row = {"key": e["key"], "id": e["id"], "text": e["text"], "role": e["role"], "kind": e["kind"], "at": e["at"],
                   "credential": e["credential"]}
            for factor in factors_of(e):
                votes = e["votes"].get(factor, [])
                if not votes:
                    continue
                if factor == "doubt":                # each vote corrected already: a doubt whose quote isn't in the item is no
                    row["doubt"] = review_score.tally([v["answer"] for v in votes], review_score.YES_BAD)
                    raised = [v for v in votes if v["answer"] == "yes"]
                    row["doubt_verified"] = bool(raised)
                    row["doubt_quote"] = raised[0]["quote"] if raised else ""
                    row["doubt_reason"] = raised[0]["reason"] if raised else ""
                else:
                    row[factor] = review_score.tally([v["answer"] for v in votes], review_score.YES_GOOD)
                    if factor == "clear":
                        row["clear_reason"] = next((v["reason"] or lost_at(v["quote"]) for v in votes if v["answer"] == "no"), "")
                row[f"{factor}_raw"] = review_score.tally([v.get("raw", v["answer"]) for v in votes],
                                                          review_score.YES_BAD if factor == "doubt" else review_score.YES_GOOD)
                row[f"{factor}_votes"] = [{"answer": v["answer"], "raw": v.get("raw", v["answer"]), "quote": v.get("quote") or "",
                                           "reason": v.get("reason") or ""} for v in votes]   # what --from re-corrects (build 7.4)
            (out_summary if e["kind"] == "summary" else out_bullets).append(row)
        out_traits = [{"key": t["key"], "trait": t["trait"], "tally": review_score.tally([v["answer"] for v in t["votes"]], review_score.YES_GOOD),
                       "pick": next((v for v in t["votes"] if v["answer"] == "yes"), {}),
                       "vote_list": [{"model": v.get("raw", v["answer"]), "quote": v["quote"], "reason": v["reason"]} for v in t["votes"]]}
                      for t in traits]
        out_pairs = [{**p, "tally": review_score.tally(["yes" if p["listed"].get(v) else "no" for v in range(1, consistency_votes[0] + 1)],
                                                         review_score.YES_BAD)} for p in pairs.values()]
        return {"requirements": out_reqs, "bullets": out_bullets, "summary": out_summary, "traits": out_traits, "pairs": out_pairs,
                "checks": checks, "fixes": []}

    page_view = judged()
    computed = review_score.score_v2(page_view)

    # ---- the fixes, one call, not voted
    if fixes:
        page_view["fixes"] = proposed_fixes(calls, block, fields, page_view, items)
        computed = review_score.score_v2(page_view)
    corrected = review_score.as_v1_shape(page_view, computed)
    checks = {**checks, "said": review_checks.summary_line(checks, review_checks.ERRORS_V2), "corrections": []}
    hashes = {p: llm.variant_hash(llm.load(p)[0], None, brief=brief(p)) for p in (*PAGE_PROMPTS, *ITEM_PROMPTS, *(("review_fixes",) if fixes else ()))}
    hashes["review_codebook"] = codebook_hash()   # its rules fill review_requirements (build 7.6)
    return {"engine": "v2", "reply": {"votes": calls_summary(page_view)}, "corrected": corrected, "computed": computed, "checks": checks,
            "llm_call_ids": calls.ids, "llm_call_id": calls.ids[0] if calls.ids else None, "prompt_hashes": hashes,
            "unanswered": calls.unanswered,
            "model": prompt_stamp("review_requirements")[0], "calls": len(calls.ids),
            **({"view": page_view} if keep_view else {})}


def tailor_names(calls: "Calls"):
    """The name reader for a review's rewrite fixes, on the review's job (#72)."""
    from jobagent.agents import tailor
    return tailor.names_reader(calls.conn, calls.job_id)


def rewrite_passes(fix: dict, claims: dict, latex: Path, reader=None) -> bool:
    """Does a rewrite fix's new text pass the ledger check (§2.6, rule 5), backed by the projects of the bank bullet it
    rewrites: what the reachable score needs before it counts a rewrite. No backing, no text: it doesn't. Its names are
    read by `reader` (#72, fix round 4)."""
    backers = review_checks.backers_of(claims).get(fix.get("target"))
    if not backers or not (fix.get("with") or "").strip():
        return False
    candidate = Path(latex).parent / "candidate.md"
    inventory = record.skills_lists(ledger_mod.not_in_inventory(str(candidate)), [], claims)[0] if candidate.is_file() else []
    return not ledger_mod.check_generated(fix["target"], fix["with"], backers, ledger=claims, inventory=inventory, reader=reader)


TYPED_FACTORS = ("requirement", "soft")              # the typed review's review_item factors beside consistency and clear


def review_typed(conn: sqlite3.Connection, job_id: int | None, *, fields: dict, page: list[dict], items: list[dict], latex: Path,
                 title: str | None, posting_id: int | None, strict: bool = True, also: tuple = (), fixes: bool = True,
                 cap: int | None = None, since: int = 0, keep_view: bool = False, today=None, letter: str | None = None,
                 fixes_mode: str = "auto") -> dict:
    """One typed review of one page against the posting's extracted list (§2.6, The review, typed; build 7.6): technical,
    domain, scale and track-record items asked three times (shown, named or missing, corrected by code, never raised);
    soft and mixed items read once from the whole page; years and education computed from the record; repeats from
    review_consistency's three votes; each bullet's clarity from item_clear; the score from verify/review_typed.py.
    Impact, ownership, traits and doubt are never asked. With policy.review_votes adaptive (issue 135) each of the three
    voted questions is asked twice, and a third time only for the items (requirements, bullets) or the page (consistency)
    the two leave unsettled. With `fixes_mode` ask (policy.fixes_mode, issue 300) review_fixes is never asked: a repeated
    pair's must-revise fix is still written in code, and a page that isn't send reads revise, never park, until Robin
    asks the fixes (asked_fixes). Returns the stored review, as review_v2's, engine "typed"."""
    if fixes_mode not in llm.FIXES_MODES:
        raise ValueError(f"fixes_mode {fixes_mode!r}: one of {', '.join(llm.FIXES_MODES)}")
    latex = Path(latex)
    adaptive = llm.review_votes() == "adaptive"
    first = ADAPTIVE_VOTES if adaptive else VOTES
    calls = Calls(conn, job_id, REVIEW_V2_CALLS if cap is None else cap)
    checks = review_checks.report(fields, page, latex=latex, items=items, title=title, strict=strict, also=also)
    printed = review_checks.items_of(fields, page)
    blocks = [item["text"] for item in printed]
    keyed = review_inputs.keyed_items(fields, page)
    listed = [{**it, "id": rid, "text": it.get("text")} for rid, it in zip(review_score.item_ids(items), items)]
    kept, _ = typed.scored_items(listed)
    asked = [q for q in kept if q["type"] in typed.ASKED]
    softs = [q for q in kept if q["type"] in typed.SOFT]
    block = typed_block(fields, keyed, kept, title or str(posting_id))
    stamp = {"scope": "page", "posting_id": posting_id, "page_hash": review_score.page_hash(fields["resume_text"])}
    seed = llm.input_hash(block)
    bank = review_checks.bank_of(latex)
    credential = set().union(*(ledger_mod.credential_lines(review_inputs.read_claims(d)) for d in (latex, *map(Path, also))))
    votes: dict = {q["id"]: [] for q in asked}

    def ask_requirements(vote: int, keys: list[str]) -> None:
        got = calls.keyed("review_requirements", TypedReply, keys, page_block=block, order=", ".join(seeded(keys, seed + "R", vote)))
        by_key = {a["key"]: a for a in got.fields["items"]}
        rows = []
        for q in asked:
            if (a := by_key.get(q["id"])) is None:
                continue
            fixed = typed.typed_status(a["status"], a["quote"], printed, q["type"])
            votes[q["id"]].append({**fixed, "quote": a["quote"], "reason": a.get("reason", ""), "vote": vote})
            holder = [printed[i]["id"] for i in fixed["bullets"] if printed[i].get("id")]
            rows.append({"factor": "requirement", "item_key": q["id"], "item_hash": review_score.text_hash(review_score.item_text(q)),
                         "vote": vote, "answer": fixed["status"], "quote": a["quote"] or None,
                         "quote_verified": int(bool(fixed["places"])), "reason": a.get("reason", "") or None,
                         "bullet_id": holder[0] if len(holder) == 1 else None})
            if fixed["status"] != a["status"]:
                rows.append({**rows[-1], "factor": "requirement" + MODEL, "answer": a["status"]})
        write_rows(conn, got, rows, stamp)

    asked_votes = {q["id"]: VOTES for q in asked}  # how many votes each item was asked: adaptive settles some at two
    if asked:
        for vote in range(1, first + 1):
            ask_requirements(vote, [q["id"] for q in asked])
        if adaptive:                                 # a third vote only on the items the two leave unsettled (issue 135)
            settled = [q["id"] for q in asked if requirement_settled(votes[q["id"]])]
            asked_votes.update(dict.fromkeys(settled, ADAPTIVE_VOTES))
            if third := [q["id"] for q in asked if q["id"] not in settled]:
                ask_requirements(VOTES, third)

    soft: dict = {}
    soft_votes: dict = {}
    if softs:                                        # one vote: soft and mixed share a few points (Robin, Nov 8)
        keys = [q["id"] for q in softs]
        got = calls.keyed("review_soft", SoftReply, keys, page_block=block, order=", ".join(seeded(keys, seed + "S", 1)))
        rows = []
        for a in got.fields["items"]:
            verified = review_score.quote_verified(a["quote"], blocks)
            soft[a["key"]] = "present" if a["answer"] == "present" and verified == 1 else "missing"
            soft_votes[a["key"]] = {"answer": soft[a["key"]], "model": a["answer"], "quote": a["quote"], "reason": a.get("reason", "")}
            rows.append({"factor": "soft", "item_key": a["key"], "item_hash": None, "vote": 1, "answer": soft[a["key"]],
                         "quote": a["quote"] or None, "quote_verified": verified, "reason": a.get("reason", "") or None, "bullet_id": None})
            if soft[a["key"]] != a["answer"]:
                rows.append({**rows[-1], "factor": "soft" + MODEL, "answer": a["answer"]})
        write_rows(conn, got, rows, stamp)

    pairs: dict = {}
    consistency = lambda vote: consistency_vote(calls, conn, block=block, keyed=keyed, printed=printed, seed=seed, vote=vote,
                                                pairs=pairs, stamp=stamp, engine="typed")
    held = [consistency(vote) for vote in range(1, first + 1)]
    pair_votes = VOTES
    if adaptive:                                     # a third vote only when the two list different pairs or a quote failed
        if held[0]["held"] == held[1]["held"] and not any(h["failed"] for h in held):
            pair_votes = ADAPTIVE_VOTES
        else:
            consistency(VOTES)

    # ---- each bullet's clarity, read by a hiring manager for the variant's family (build 7.6), a bank bullet's verdict
    # cached by its text's hash and its family, as v2's by its text's
    ledger = review_checks.inputs(latex)["ledger"]
    family = review_inputs.variant_family(letter, latex, *map(Path, also), CONFIG / "latex")
    bank_context = review_inputs.family_block(family, review_inputs.bank_block(latex))
    entries = [e for e in item_entries(keyed, page, bank, credential, block_ids(bank_context)) if e["kind"] == "bullet"]
    bank_fill(calls, conn, "item_clear", entries, bank_context, ledger, since, engine="typed", adaptive=adaptive)
    if own := [e for e in entries if e["scope"] == "page"]:
        roles = list(dict.fromkeys(e["role"] for e in own))
        context = review_inputs.family_block(family, review_inputs.role_block(
            [(role, [{"key": x["ask_key"], "text": x["text"]} for x in entries if x["role"] == role]) for role in roles]))
        ask_items(calls, conn, "item_clear", own, context, range(1, first + 1), "page", ledger, stamp, engine="typed")
        if adaptive and (third := [e for e in own if not clear_settled(e["votes"].get("clear") or [])]):
            ask_items(calls, conn, "item_clear", third, context, range(VOTES, VOTES + 1), "page", ledger, stamp, engine="typed")
    # Travel terms are never explained and never deducted, on every posting (Robin's rule): a bullet unclear only for a
    # term of the ledger's travel vocabulary isn't counted.
    claims = review_inputs.read_claims(latex)
    travel_terms = [t.lower() for t, d in clarity.vocabulary(claims)[2].items() if d == "travel"]
    bullets = []
    for e in entries:
        got_votes = e["votes"].get("clear") if e["scope"] == "page" else bank_votes(conn, "clear", e["hash"], cache_stamp("item_clear", bank_context, "typed"), since)
        full = ADAPTIVE_VOTES if adaptive and clear_settled(got_votes or []) else VOTES
        t = review_score.tally([v["answer"] for v in got_votes or []], review_score.YES_GOOD, full)
        lost = [v for v in got_votes or [] if v["answer"] == "no"]
        travel = bool(travel_terms) and bool(lost) and all(any(term in (v.get("quote") or "").lower() for term in travel_terms) for v in lost)
        bullets.append({"key": e["key"], "id": e["id"], "text": e["text"], "role": e["role"], "credential": e["credential"],
                        "clear": t, "clear_votes": t["votes"], "travel_skip": travel and t["answer"] == "no",
                        "clear_reason": next((v["reason"] for v in lost), "")})

    # ---- repeats: a pair listed by a majority of the votes counts; one every vote lists is the duplicate block. A pair
    # Robin ruled two achievements (meta.two_achievements, issue 221), or one with a credential line on either side
    # (meta.credential_lines, issue 953), never counts: kept in the view, marked `dropped` with why (a ruled pair
    # `ruled_two` too), before the must-revise fixes, the deduction and the duplicate block are made.
    summary_keys = {k["key"] for k in keyed if k["kind"] == "summary"}
    bank_id = {b["key"]: b.get("id") for b in page}
    ruled = ledger_mod.two_achievements(claims)
    out_pairs = []
    for p in pairs.values():
        listed_ = sum(bool(p["listed"].get(v)) for v in range(1, pair_votes + 1))
        why = typed.excused(p["keys"], bank_id, ruled, credential) if p["kind"] == "repeat" else None
        counted = p["kind"] == "repeat" and 2 * listed_ > pair_votes and not why
        out_pairs.append({**p, "listed": listed_, "counted": counted, "tally": {"answer": "yes" if counted else "no"},
                          "unanimous": p["kind"] == "repeat" and listed_ == pair_votes and not why,
                          "summary": any(k in summary_keys for k in p["keys"]),
                          **({"dropped": {"why": why, "said": typed.DROPPED[why]}} if why else {}),
                          **({"ruled_two": True} if why == "ruled_two" else {})})
    repeats = [p for p in out_pairs if p["counted"] and not p["summary"]]
    copies = [p for p in out_pairs if p["counted"] and p["summary"]]
    blocks_ = typed.blocks_of(checks, [p for p in repeats if p["unanimous"]])

    # ---- the score
    ctx = {"claims": claims, "today": today,
           "profile": record.profile_record(llm.PROFILE_PATH) if any(q["type"] == "education" and q.get("degree_floor") in record.DEGREES
                                                                     for q in kept) else None}
    answers = {qid: {s: [v["status"] for v in vs].count(s) for s in {v["status"] for v in vs}} for qid, vs in votes.items()}
    found = lambda keys: [{"key": k, "id": bank_id.get(k), "text": text_of.get(k, "")} for k in keys]
    text_of = {k["key"]: k["text"] for k in keyed}
    computed = typed.typed_score(listed, answers, soft, ctx, repeats=[{"targets": found(p["keys"])} for p in repeats],
                                 summary_copies=[{"targets": found([k for k in p["keys"] if k in summary_keys])} for p in copies],
                                 unclear=[{"targets": found([b["key"]])} for b in bullets if b["clear"]["answer"] == "no" and not b["travel_skip"]],
                                 blocks=blocks_)
    computed["ruled_two"] = [{"ids": [bank_id[k] for k in p["keys"]], "texts": [text_of.get(k, "") for k in p["keys"]]}
                             for p in out_pairs if p.get("ruled_two") and 2 * p["listed"] > pair_votes]
    computed["credential_pairs"] = [{"ids": [bank_id[k] for k in p["keys"]], "texts": [text_of.get(k, "") for k in p["keys"]]}
                                    for p in out_pairs if (p.get("dropped") or {}).get("why") == "credential" and 2 * p["listed"] > pair_votes]
    requirements = []
    for q in kept:
        if q["type"] == "years":
            continue                                 # code's, from the record: nothing on the page changes it
        if q["type"] in typed.ASKED:
            ans = typed.answer_of(answers.get(q["id"]) or {}, "plain")
            t = review_score.tally([v["status"] for v in votes[q["id"]]], review_score.CREDIT_V2, asked_votes[q["id"]])
            pick = next((v for v in votes[q["id"]] if v["status"] == ans), {})
            extra = {"votes": t["votes"], "uncertain": t["uncertain"], "places": pick.get("places") or [], "asked": asked_votes[q["id"]],
                     "vote_list": [{"model": v["model"], "quote": v["quote"], "reason": v["reason"]} for v in votes[q["id"]]]}
        elif q["type"] in typed.SOFT:
            ans, extra = ("named" if soft.get(q["id"]) == "present" else "missing"), {"vote": soft_votes.get(q["id"])}   # Nov 8
        else:
            c = computed["checks"].get(q["id"]) or {}
            ans, extra = ("missing" if c.get("read") and not c.get("met") else "shown"), {"check": c}
        requirements.append({"id": q["id"], "text": review_score.item_text(q), "section": q["section"], "kind": q["section"],
                             "type": q["type"], "core": typed.core_flag(q), "answer": ans, "tally": {"answer": ans}, **extra})
    view = {"requirements": requirements, "bullets": bullets, "summary": [], "pairs": out_pairs, "checks": checks, "fixes": [],
            "sentences": [{"key": k["key"], "text": k["text"]} for k in keyed if k["kind"] == "summary"]}   # S1.. in words (§6)
    # review_fixes only when the fixes can change the verdict (issue #153): a page with no block, no repeated pair, no
    # required core item missing and a score at or above the send line lands send whatever they say. Under fixes_mode
    # ask, never (issue 300). Revise asks for its fixes on request (asked_fixes, below).
    fixes_asked = fixes and fixes_mode == "auto" and typed.fixes_matter(computed, must_revise=bool(repeats))
    if fixes_asked:
        view["fixes"] = proposed_fixes(calls, block, fields, view, items)
    # A repeated pair is a must-revise fix, first; then the verdict on the score the fixes could reach (build 7.6).
    view["fixes"] = typed.repeat_fixes(repeats, {b["key"]: b.get("id") for b in page}, text_of) + view["fixes"]
    settle(calls, computed, view["fixes"], bank=bank, claims=claims, latex=latex, must_revise=bool(repeats))
    if fixes_mode == "ask":                          # no fixes asked: send stays send, anything else revise (issue 300)
        computed.update(typed.unasked(computed))
    # The summary rule's tool half, reported with no points (Robin, Nov 8): a ledger technology a summary sentence names
    # that no core item of the posting names.
    sentences = [k for k in keyed if k["kind"] == "summary"]
    computed["summary_tools"] = [{"key": sentences[i - 1]["key"], "tech": name} for i, name in clarity.summary_tools(
        [k["text"] for k in sentences], clarity.vocabulary(claims)[0], typed.summary_rule_texts(kept),
        standards=clarity.standards_of(claims))]
    corrected = typed.as_v1(view, computed)
    checks = {**checks, "said": review_checks.summary_line(checks, review_checks.ERRORS_V2), "corrections": []}
    called = [p for p in llm.TYPED_CALLS if p != "review_fixes" or fixes_asked]
    hashes = {p: llm.prompt_hash(llm.load(p)[0]) for p in called} | {"review_codebook": codebook_hash()}
    return {"engine": "typed", "reply": {"votes": {"requirements": {q["id"]: q.get("votes") for q in requirements if "votes" in q},
                                                   "soft": soft_votes, "clear": {b["key"]: b["clear_votes"] for b in bullets},
                                                   "pairs": [{"keys": p["keys"], "kind": p["kind"], "listed": p["listed"]} for p in out_pairs],
                                                   "consistency_votes": pair_votes}},
            "corrected": corrected, "computed": computed, "checks": checks, "llm_call_ids": calls.ids,
            "llm_call_id": calls.ids[0] if calls.ids else None, "prompt_hashes": hashes, "unanswered": calls.unanswered,
            "model": prompt_stamp("review_requirements")[0], "calls": len(calls.ids), "review_votes": llm.review_votes(),
            "fixes_asked": fixes_asked, "fixes_mode": fixes_mode,
            **({"view": view, "items": listed} if keep_view else {})}


def typed_block(fields: dict, keyed: list[dict], kept: list[dict], page: str) -> str:
    """The page block every typed call reads (§2.6, The review, typed). Its requirement list is exactly the items the
    review asks about, whatever list `fields` was built from (the typed-c1 fault: a frozen page's R list under a stored
    list's IDs); checked before any call (Robin, Nov 8)."""
    on_list = [q for q in kept if q["type"] in typed.ASKED + typed.SOFT]
    block = review_inputs.page_block({**fields, "requirements": review_inputs.requirements_field(on_list)}, keyed)
    typed.check_block(block, on_list, page)
    return block


def settle(calls: "Calls", computed: dict, fixes: list[dict], *, bank, claims: dict, latex: Path, must_revise: bool) -> None:
    """Each rewrite fix's ledger result stored on it (`ledger_ok`, so a rescore reads it back, 0151; their names read in
    one call, #72), then the reachable score and the verdict computed into `computed` from the fixes (build 7.6)."""
    rewrites = [f for f in fixes if f.get("action") == "rewrite"]
    oks = ledger_mod.batched(tailor_names(calls), lambda reader: [rewrite_passes(f, claims, latex, reader) for f in rewrites])
    for f, ok in zip(rewrites, oks):
        f["ledger_ok"] = ok
    stored_ledger = lambda f: f.get("ledger_ok") is True
    reach = typed.reachable(computed, fixes, bank=set(bank), rewrite_ok=stored_ledger)
    computed.update(typed.typed_verdict(computed, reach, must_revise=must_revise, park_rule=typed.PARK_RULE,
                                        uncovered=typed.uncovered_core(computed, fixes, set(bank), stored_ledger)))


def fixes_unasked(stored_: dict | None) -> bool:
    """Is this a typed review that skipped review_fixes, since they couldn't change its verdict (issue #153) or since
    policy.fixes_mode was ask (issue 300), with the view and items an ask for them reads? A review stored before #153
    has no `fixes_asked` and asked them."""
    stored_ = stored_ or {}
    return (stored_.get("engine") == "typed" and stored_.get("fixes_asked") is False
            and bool(stored_.get("view")) and bool(stored_.get("items")))


def asked_fixes(conn: sqlite3.Connection, job_id: int | None, stored_: dict, *, fields: dict, page: list[dict], latex: Path,
                title: str | None) -> dict:
    """The stored review with `review_fixes` asked for it, on request from Revise (issue #153, §2.6): one call over the
    page block the review read, its readings and fixes put on the review's view and its v1-shaped reply, the reachable
    score and the verdict computed again from them, as typed_verdict has it whatever policy.fixes_mode the review ran
    under (send, revise or park; issue 300), the call's ID and prompt hash added, `fixes_asked` true. The score
    and every other read stay the review's own: no other prompt is asked. `stored_` itself is not changed."""
    latex = Path(latex)
    out = json.loads(json.dumps(stored_))
    view, listed = out["view"], out["items"]
    kept, _ = typed.scored_items(listed)
    block = typed_block(fields, review_inputs.keyed_items(fields, page), kept, title or "this page")
    calls = Calls(conn, job_id, REVIEW_V2_CALLS)
    view["fixes"] = [*view.get("fixes", []), *proposed_fixes(calls, block, fields, view, listed)]
    computed = out["computed"]
    settle(calls, computed, view["fixes"], bank=review_checks.bank_of(latex), claims=review_inputs.read_claims(latex),
           latex=latex, must_revise=bool(computed.get("must_revise")))
    computed.pop("reachable_said", None)             # the verdict is today's again, its reachable score known (issue 300)
    out["corrected"] = typed.as_v1(view, computed)
    out["prompt_hashes"] = {**out["prompt_hashes"], "review_fixes": llm.prompt_hash(llm.load("review_fixes")[0])}
    out["llm_call_ids"] = [*out.get("llm_call_ids", []), *calls.ids]
    out["llm_call_id"] = out.get("llm_call_id") or (calls.ids[0] if calls.ids else None)
    out["calls"] = out.get("calls", 0) + len(calls.ids)
    out["unanswered"] = [*out.get("unanswered", []), *calls.unanswered]
    out["fixes_asked"] = True
    return out


def rejudged(view: dict, *, fields: dict, page: list[dict], items: list[dict], latex: Path, title: str | None, also: tuple = ()) -> tuple[dict, list[str]]:
    """A stored page view judged again with no call (§2.6, build 7.4's --from): the checks recomputed by today's code, and
    every requirement, trait and bullet vote corrected again from the model's own answer and quote by today's rules,
    then tallied. Returns (the view, what couldn't be corrected again: a part stored without the model's own answers
    keeps its stored tallies, and consistency pairs keep theirs, since a pair whose quote failed was never kept)."""
    latex = Path(latex)
    printed = review_checks.items_of(fields, page)
    blocks = [item["text"] for item in printed]
    ledger = review_checks.inputs(latex)["ledger"]
    kept: list[str] = []
    out = {**view, "checks": review_checks.report(fields, page, latex=latex, items=items, title=title, strict=False, also=also), "fixes": []}
    reqs = []
    for q in view.get("requirements", []):
        if not q.get("vote_list"):
            kept.append(f"requirement {q['id']}")
            reqs.append(q)
            continue
        votes = [{**review_checks.requirement_status(v["model"], v["quote"], printed), "quote": v["quote"], "reason": v["reason"]}
                 for v in q["vote_list"]]
        t = review_score.tally([v["status"] for v in votes], review_score.CREDIT_V2)
        pick = next((v for v in votes if v["status"] == t["answer"]), None) or votes[0]
        proof = pick.get("bullets") if t["answer"] == "shown" else None
        reqs.append({**q, "tally": t, "pick": pick, "proof": proof, "proof_ids": [printed[i].get("id") for i in proof or []],
                     "raw": review_score.tally([v["model"] for v in votes], review_score.CREDIT_V2)})
    out["requirements"] = reqs
    traits = []
    for t in view.get("traits", []):
        if not t.get("vote_list"):
            kept.append(f"trait {t['key']}")
            traits.append(t)
            continue
        answers = ["yes" if v["model"] == "yes" and review_score.quote_verified(v["quote"], blocks) == 1 else "no" for v in t["vote_list"]]
        traits.append({**t, "tally": review_score.tally(answers, review_score.YES_GOOD),
                       "pick": next(({"answer": "yes", "quote": v["quote"], "reason": v["reason"]} for v, a in zip(t["vote_list"], answers) if a == "yes"), {})})
    out["traits"] = traits
    for part in ("bullets", "summary"):
        rows = []
        for row in view.get(part, []):
            row = dict(row)
            for factor in ITEM_PROMPTS.values():
                if row.get(factor) is None:
                    continue
                stored_votes = row.get(f"{factor}_votes")
                if not stored_votes:
                    kept.append(f"{row['key']} {factor}")
                    continue
                votes = [{**v, "answer": item_answer(factor, v["raw"], v["quote"], row["text"], ledger)} for v in stored_votes]
                row[f"{factor}_votes"] = votes
                if factor == "doubt":
                    row["doubt"] = review_score.tally([v["answer"] for v in votes], review_score.YES_BAD)
                    raised = [v for v in votes if v["answer"] == "yes"]
                    row["doubt_verified"] = bool(raised)
                    row["doubt_quote"] = raised[0]["quote"] if raised else ""
                    row["doubt_reason"] = raised[0]["reason"] if raised else ""
                else:
                    row[factor] = review_score.tally([v["answer"] for v in votes], review_score.YES_GOOD)
            rows.append(row)
        out[part] = rows
    return out, kept


def rejudged_bank(verdicts: dict, *, bank: dict, latex: Path) -> dict:
    """Bank verdicts ({id: {factor: votes}}) corrected again from each vote's own answer and quote by today's rules, no
    call (build 7.4's --from)."""
    ledger = review_checks.inputs(Path(latex))["ledger"]
    return {bid: {f: [{**v, "answer": item_answer(f, v.get("raw", v["answer"]), v.get("quote") or "", bank.get(bid, ""), ledger)} for v in votes]
                  for f, votes in fs.items()} for bid, fs in verdicts.items()}


def calls_summary(page_view: dict) -> dict:
    """What the votes said, per item, as the stored review keeps it beside its corrected reply: each question's majority,
    votes and uncertainty, the model's own answers beside them as `raw_votes` (build 7.4), and a shown requirement's
    proof bullets by bank ID (§2.6, The review, v2)."""
    tallies = lambda t: {k: t[k] for k in ("answer", "votes", "uncertain")}
    with_raw = lambda t, raw: {**tallies(t), "raw_votes": raw["votes"] if raw else t["votes"]}
    return {"requirements": {q["id"]: {**with_raw(q["tally"], q.get("raw")), "proof_ids": q.get("proof_ids") or []}
                             for q in page_view["requirements"]},
            "items": {row["key"]: {f: with_raw(row[f], row.get(f"{f}_raw")) for f in ("outcome", "clear", "ownership", "doubt") if row.get(f) is not None}
                      for row in page_view["bullets"] + page_view["summary"]},
            "traits": {t["key"]: tallies(t["tally"]) for t in page_view["traits"]},
            "pairs": [{"keys": p["keys"], "kind": p["kind"], **tallies(p["tally"])} for p in page_view["pairs"]]}


FAILURE_WORDS = {"missing": "nothing on the page proves it", "named": "the page only names it, with no bullet showing the work",
                 "elsewhere": "only the page as a whole shows it, no single bullet", None: "the readings disagree"}


def failures_text(page_view: dict) -> str:
    """What the reading found, in words, for review_fixes: never a score, a vote count or an earlier review (§2.6)."""
    lines = []
    for q in page_view["requirements"]:
        if q["tally"]["answer"] != "shown":
            lines.append(f"- {q['id']} [{q['kind']}] {q['text']}: {FAILURE_WORDS.get(q['tally']['answer'], FAILURE_WORDS[None])}.")
    for b in page_view["bullets"]:
        why = [w for f, w in (("outcome", "states no measured result"), ("clear", "is hard to follow")) if b.get(f) and b[f]["answer"] == "no"]
        if b.get("doubt") and b["doubt"]["answer"] == "yes":
            why.append("would be questioned")
        if why:
            lines.append(f"- The bullet '{' '.join(b['text'].split()[:10])}...' {' and '.join(why)}.")
    summary = {s["key"] for s in page_view.get("summary", [])}
    for p in page_view["pairs"]:
        if p["tally"]["answer"] == "yes":
            said = 'contradict each other' if p['kind'] == 'contradict' else 'repeat one achievement'
            restated = [k for k in p["keys"] if k in summary] if p["kind"] == "repeat" else []
            fix = (f": the summary sentence {restated[0]} restates the bullet, a note only, since no fix rewrites the summary"
                   if len(restated) == 1 else "")   # a summary restating a bullet is noted; its fix is never the summary (Robin, Nov 12)
            lines.append(f"- {p['keys'][0]} and {p['keys'][1]} {said}{fix}.")
    return "\n".join(lines) or "- Nothing failed."


def named_requirement(name: str, items: list[dict]) -> str | None:
    """The ID of the one listed item a fix's requirement name stands for (0157): the name is that item's ID, its text, or
    words holding its whole text, spacing and case aside; None when it names no item or more than one. A name an item's
    text merely holds never maps (0163): "Kubernetes" doesn't prove "Kubernetes, k6 and AWS", since a fix proves only
    what it names whole."""
    ids = review_score.item_ids(items)
    if name in ids:
        return name
    want = review_score.strict(name or "")
    if not want:
        return None
    texts = {rid: review_score.strict(review_score.item_text(it)) for rid, it in zip(ids, items)}
    exact = [rid for rid, text in texts.items() if text == want]
    found = exact or [rid for rid, text in texts.items()                    # whole words: "Go" is never in "good"
                      if text and re.search(rf"(?<!\w){re.escape(text)}(?!\w)", want)]
    return found[0] if len(found) == 1 else None


def joined_fixes(fixes: list[dict], items: list[dict]) -> tuple[list[dict], list[str]]:
    """(each fix with its requirement names mapped to listed IDs, a name that maps to none dropped and listed on the fix
    as `unmatched_requirements`; every name dropped) (0157: a fix naming a requirement by its words never fails a page)."""
    out, dropped = [], []
    for f in fixes:
        mapped, lost = [], []
        for name in f.get("requirements", []):
            rid = named_requirement(name, items)
            (mapped if rid else lost).append(rid or name)
        fixed = {**f, "requirements": list(dict.fromkeys(mapped))}
        if lost:
            fixed["unmatched_requirements"] = lost
            dropped += lost
        out.append(fixed)
    return out, dropped


def joined_readings(readings: list[dict], items: list[dict]) -> list[dict]:
    """The fix call's readings with each proof's requirement mapped to its listed ID as a fix's is (named_requirement);
    a proof naming no listed item is dropped here, and the projection checks every quote (build 7.7)."""
    out = []
    for r in readings or []:
        proves = [{**p, "id": rid} for p in r.get("proves") or [] if (rid := named_requirement(p.get("id") or "", items))]
        out.append({**r, "proves": proves})
    return out


def proposed_fixes(calls: Calls, block: str, fields: dict, page_view: dict, items: list[dict]) -> list[dict]:
    """review_fixes once: every candidate bullet's reading, then v1's Fix shape (§2.6). The readings are kept on the
    view (`readings`) for the projected score (build 7.7). A requirement a fix names by its words is mapped to its item;
    a reply naming one that maps to none is asked again once, and on the last reply that name is dropped from its fix,
    the fix kept and flagged (`unmatched_requirements`): never a failed page (0157)."""
    for attempt in range(1, REVIEW_ATTEMPTS + 1):
        got = calls.ask("review_fixes", FixesReply, page_block=block, failures=failures_text(page_view), bank=fields["bank"],
                        selections=fields["selections"], pinned=fields["pinned"])
        fixes, dropped = joined_fixes(got.fields["fixes"], items)
        if not dropped or attempt == REVIEW_ATTEMPTS:   # bullet order is never asked or scored, so no move is offered (§2.6)
            page_view["readings"] = joined_readings(got.fields.get("readings") or [], items)
            return [f for f in fixes if f["action"] != "move"]
