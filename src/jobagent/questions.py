"""The form questions before the writer (issue 709, the answer writer's fifth build): the question classifier, the
can-he-answer gate, the level read, and the choice of topic and interest by the user's order of precedence. Implements
docs/architecture.md §2.6 (The form questions: the classifier, the gate and the choices) and §3 (Decisions:
`jev_question.md`, `jev_answerable.md` and `jev_level.md`, prompts of blocks; `jev_topic.md` and `jev_interest.md`,
prompts of choices; `answer_lacks.md`, the one extraction call).

The prompts, their thresholds (each block's `at`), the combination rules, the order of precedence, the reason codes and
their sentences, and the regression sets are Fable's design (Nov 27, sections 3.1 and 3.3 to 3.7; Nov 28, sections
10.3 to 10.5 and the final notes' jev-additions), used as given. Every Jev call goes through `llm.decide`; the one
extraction call, `answer_lacks`, through `llm.call`, and it decides nothing.

This build decides and reports; nothing drafts from it yet: the writer's own build reads what `classify`, `gate`,
`level` and `choose` return. `material` reads config/topics.yaml as its grammar gives it; its loader, refusals and all,
is the topics build's (issue 706). `cli questions` runs the classifier, and the gate where the user's material is there, over
the stored forms on report, or the regression sets, the estimate first and nothing sent without --yes.

The role's work (issue 742, the cover letters' first build; Fable's design of Nov 29, sections 4.1, 4.2, 4.10 and 6.1,
used as given) implements §2.6 (The form questions: the role's work, and evidence for each line) and §3 (`jev_work.md`,
`jev_evidence.md` and `jev_domain.md`, prompts of choices) too: `work_lines` cuts the posting's Responsibilities into
lines with no call, `read_work` asks Jev which lines are the work the job exists for, `read_evidence` which of the user's topics
shows each of the eight highest-ranked lines, and `domain` which of the user's fields the company's product is in, each kept on
`posting.work` and reused while its prompt is today's. Nothing drafts from them yet: the letter's plan is the next
build's; `cli questions --work` prints them, and `--regression work` sends their regression set.

The letter's plan (issue 743, the cover letters' second build; Fable's design of Nov 29, sections 4.2, 4.3 and 4.10,
used as given) implements §2.6 (The form questions: the letter's plan) and §3 (`jev_answerable.md`'s
`interest_meets_work` and `closing_meets_work`) and §7 (`policy.letter_plan`, `policy.letter_claim_place`) too:
`letter_plan` chooses the lead, the second, the background and the domain lines in Python over the stored reads,
`interest_for` and `closing_for` ask Jev's two blocks, and `plan_for_letter` joins them for one letter, which the topics
writer stores on the letter's draft under report.

The form read (issue 971, the form answers in one shape; Fable's CHANGES of Dec 6, sections 1 and 2.1, and
`form_read.md`, used as given) implements §2.6 (The form questions: the form read and wording m) and §3 (`form_read.md`)
too: `form_read_fields` assembles what the one call a form reads, `form_read_problems` holds its reply to Python's twelve
checks, and `read_form` makes the call and its one retry (rule 8)."""

import re
import sqlite3

from pydantic import BaseModel, ConfigDict, Field

from jobagent import ats, db, gate as jev_gate, llm
from jobagent.posting_sections import cut
from jobagent.verify.ledger import employer_short

QUESTION, ANSWERABLE, LEVEL = "jev_question", "jev_answerable", "jev_level"   # prompts of blocks
TOPIC, INTEREST = "jev_topic", "jev_interest"                                  # prompts of choices
LACKS = "answer_lacks"                                                        # the one extraction call (llm.call)
WORK, EVIDENCE, DOMAIN = "jev_work", "jev_evidence", "jev_domain"            # the role's work, prompts of choices
PROMPTS = (QUESTION, ANSWERABLE, TOPIC, INTEREST, LEVEL, WORK, EVIDENCE, DOMAIN)

ANSWERS_OPTIONAL = ("answer", "skip")                # policy.answers_optional: absent is answer (Fable 3.7)
ANSWERS_EXTRA = ("left", "starting_point")           # policy.answers_extra: absent is left (Fable 3.1, rule 1)

OPEN_EXTRA_LEFT = 0.90                               # rule 1: open_extra at or above, with no kind, is left to the user
LINKS_LEFT = 0.90                                    # rule 2: asks_links at or above, with no kind, is the user's
LINK_FROM = 0.50                                     # rule 5: asks_links at or above on a drafted question, the link line
PERSONAL_FROM = 0.50                                 # rule 3: open_extra from here to under 0.90 reads as personal
KINDS_MOST = 2                                       # rule 4: at most two kinds, company_interest and working_there one
SIDES = ("company_interest", "working_there")        # rule 7: the two reasons for a company, asked side by side
SPEAKS = {"company_interest": "company", "working_there": "working_there"}   # an interest's speaks_to word for a side
WORK_KINDS = ("fit", "proud_work", "hard_problem", "experience_summary", "asks_ai")   # what work_holds_it answers

# Fable's precedence (section 3.3): the posting's sections in the user's order, each read as the state names it.
ORDER = (("responsibilities", "responsibilities"), ("about_role", "about_role"), ("requirements", "qualifications"))
SECTION_LEAST = 200                                  # a section under it is skipped
WHOLE_READ = 3000                                    # a posting with no readable section: one read of its first characters
TEXT_MOST = 2500                                     # each section's text in the state
WIN_AT, LEAD, KEEP_AT = 0.50, 0.15, 0.15             # a section decides at 0.50 with a 0.15 lead; a further topic at 0.15
FIT_TOPICS, LETTER_TOPICS = 3, 2                     # rule 8: a fit answer takes up to three topics, a letter two
ROLE_MOST = 1500                                     # the gate's `role`: Responsibilities, then About the role
LEVEL_TEXT = 2500                                    # jev_level's `requirements`
LEVEL_AT = 0.60

# The marks and the cards (Fable, step 4 and sections 3.1, 10.4; jev-additions 4 and 5).
LEFT_OPTIONAL = "Left to you (optional)"
YOURS = "Yours to answer"
STARTING_POINT = "Yours: a starting point"
NOT_CLASSIFIED = "Not classified"
NOT_CHECKED = "Not checked"
LINK_LINE = "It asks for a link: add yours."
COMPANY_ONLY = "About the company only"
COMPANY_ONLY_SENTENCE = "I found nothing on what working at this company is like, so this draft is about the company only."
PART_YOURS = "Part of this is yours"
PART_YOURS_SENTENCE = "I answered the first part. This part is yours."
REASONS = {
    "own_view": "It asks for your own view, and nothing you gave me answers it.",
    "not_in_material": "It asks for something nothing you gave me covers:",
    "no_work": "None of your topics is what it asks for.",
    "no_company_reason": "I found no reason of yours that fits what this company does.",
    "no_company_source": "I could not read what this company does, so I wrote nothing about why you want it.",
    "no_role_reason": "I found nothing of yours that fits what this role does.",
    "unclear": "I could not tell what it needs from you.",
    "links_or_fact": "It asks for a link or a fact about you.",
    "draft_did_not_answer": "The draft did not answer the question, so I withdrew it.",
    "opening_missed_the_work": "The opening did not reach the work of the role.",
    "writer_declined": "The writer found nothing to say from your material.",
    "company_too_thin": "I know too little about what this company builds to say why it interests you.",
    "no_working_source": ("I found nothing on what working at this company is like, so I wrote nothing about why you "
                          "want to work there."),
    "no_working_reason": "I found no reason of yours that fits how this company works.",
}
HOLDS_REASON = {"work_holds_it": "no_work", "interest_meets_company": "no_company_reason",
                "interest_or_work_meets_role": "no_role_reason", "interest_meets_working": "no_working_reason"}
NONE = "none"
FAILED = (llm.DecideError, llm.InvalidReply)         # a failed call decides nothing; a refused budget is the job's


# ------------------------------------------------------------------------- the prompts' blocks

def blocks(prompt: str) -> dict:
    """A prompt of blocks by id, in the file's order (llm.decision_blocks)."""
    return {b["id"]: b for b in llm.decision_blocks(prompt)}


def at(prompt: str, block: str) -> float:
    """A block's threshold, its `- at:` line: Python holds it, from Fable's file."""
    return float(blocks(prompt)[block]["meta"]["at"])


def kinds_of(prompt: str = QUESTION) -> list[str]:
    """jev_question.md's kind blocks, in the file's order."""
    return [b for b, v in blocks(prompt).items() if v["meta"].get("group") == "kind"]


def options(prompt: str) -> list[str]:
    """A prompt of choices' options, in its order."""
    return list(llm.decision_parts(prompt)[2])


def option(entry_id: str) -> str:
    """A topic's or an interest's option in its prompt: its id with underscores."""
    return entry_id.replace("-", "_")


# ------------------------------------------------------------------------- the user's material (config/topics.yaml)

TOPICS_PATH = db.ROOT / "config" / "topics.yaml"


class NoMaterial(Exception):
    """The user's topics file is missing or holds no topics and interests: missing data fails loudly (rule 6)."""


def material(path=None) -> dict:
    """{topics, interests} from config/topics.yaml as its grammar gives it (design 5.1), each a list of entries in the
    file's order. The topics build's loader (issue 706) refuses what is wrong with the file; this reads it only."""
    path = path or TOPICS_PATH
    try:
        data = llm.load_yaml(path.read_text(encoding="utf-8")) or {}
    except OSError as e:
        raise NoMaterial(f"{path.name} can't be read ({type(e).__name__})") from None
    topics, interests = data.get("topics"), data.get("interests")
    if not isinstance(topics, list) or not isinstance(interests, list) or not topics or not interests:
        raise NoMaterial(f"{path.name} holds no topics or no interests")
    return {"topics": topics, "interests": interests}


def on(entry: dict) -> bool:
    """An entry is on unless it says `enabled: false`."""
    return entry.get("enabled", True) is not False


def topic_on(topic: dict, early_career: bool) -> bool:
    """A topic that is on, and a topic with `only_for: early_career` only for an early career posting (jev-additions 1)."""
    return on(topic) and (topic.get("only_for") != "early_career" or early_career)


def his_order(topics: list[dict]) -> list[str]:
    """The user's own order, the tie-break of the precedence rule: the `proud` topics by their number, then the file's order."""
    proud = sorted((t for t in topics if isinstance(t.get("proud"), int)), key=lambda t: t["proud"])
    return [t["id"] for t in proud] + [t["id"] for t in topics if not isinstance(t.get("proud"), int)]


def topic_candidates(kind: str, topics: list[dict], *, asks_ai: bool = False, early_career: bool = False) -> list[str]:
    """The topics a question's kind may tell, in the user's order (Fable 3.3 and 10.5; jev-additions 2): proud work the `proud`
    topics; a hard problem the `hard: true` ones; fit, why this role and the cover letter every topic, `ai-tools` only
    when the question asks about AI; company_interest and working_there every topic but `ai-tools`; an experience
    summary none. Only topics that are on, and the early career ones only for an early career posting."""
    if kind == "experience_summary":
        return []
    keep = {"proud_work": lambda t: isinstance(t.get("proud"), int), "hard_problem": lambda t: t.get("hard") is True,
            "company_interest": lambda t: t["id"] != "ai-tools", "working_there": lambda t: t["id"] != "ai-tools"
            }.get(kind, lambda t: t["id"] != "ai-tools" or asks_ai)
    picked = {t["id"] for t in topics if topic_on(t, early_career) and keep(t)}
    return [i for i in his_order(topics) if i in picked]


def interest_candidates(side: str | None, interests: list[dict], passed: list[str] | None = None) -> list[str]:
    """The interests that may open an answer, in the file's order (Fable 10.5): for company_interest or working_there,
    those whose `speaks_to` holds the side and the gate passed (`passed`); for why this role and the cover letter every
    interest that is on."""
    out = [i["id"] for i in interests if on(i)]
    if side in SIDES:
        word = SPEAKS[side]
        out = [i for i in out if word in (next(e for e in interests if e["id"] == i).get("speaks_to") or [])]
        if passed is not None:
            out = [i for i in out if i in passed]
    return out


def needs_level(kinds: list[str], topics: list[dict], *, asks_ai: bool = False) -> bool:
    """Whether a topic with `only_for` would otherwise be a candidate for a question of these kinds, in the gate's
    `work` or among its topics, so the level is worth reading (jev-additions 1: it is asked only then)."""
    early = [t for t in topics if t.get("only_for") and on(t)]
    listed = {t["id"] for t in work_topics(kinds, topics, True)}
    listed |= {c for k in (kinds or ["fit"]) for c in topic_candidates(k, topics, asks_ai=asks_ai, early_career=True)}
    return any(t["id"] in listed for t in early)


# ------------------------------------------------------------------------- step 3, the classifier

def question_state(question: dict, company: str | None, title: str | None) -> dict:
    """One question as Jev reads it: {company, title, label, description}, each cleaned as the gate cleans."""
    return {"company": jev_gate.clean(company), "title": jev_gate.clean(title),
            "label": jev_gate.clean(question.get("label")), "description": jev_gate.clean(question.get("description"))}


def combine(probs: dict, *, required: bool = True, pol: dict | None = None) -> dict:
    """jev_question.md's combination rule (Fable 3.1 and 10.3), in Python and in its order, over each block's
    probability of yes: {state, route, kinds, reason, mark, link_line, names, who_did_what}. `state` is `ask` (the gate
    reads it next), `left` (not drafted, left to the user) or `manual` (the user's, with `reason`)."""
    pol = llm.policy() if pol is None else pol
    p = lambda b: probs.get(b, 0.0)
    kinds = [k for k in kinds_of() if p(k) >= at(QUESTION, k)]
    out = {"state": "ask", "route": "job", "kinds": [], "reason": None, "mark": None,
           "link_line": False, "names": p("asks_ai") >= at(QUESTION, "asks_ai"),
           "who_did_what": p("asks_who_did_what") >= at(QUESTION, "asks_who_did_what")}
    extra = answers_extra(pol)
    if not kinds and p("open_extra") >= OPEN_EXTRA_LEFT and extra == "left":            # rule 1
        return {**out, "state": "left", "route": None, "mark": LEFT_OPTIONAL}
    if not kinds and p("asks_links") >= LINKS_LEFT:                                     # rule 2
        return {**out, "state": "manual", "route": None, "reason": "links_or_fact", "mark": YOURS}
    personal = (p("personal_view") >= at(QUESTION, "personal_view")
                or p("personal_circumstance") >= at(QUESTION, "personal_circumstance")
                or PERSONAL_FROM <= p("open_extra") < OPEN_EXTRA_LEFT
                or (not kinds and p("open_extra") >= OPEN_EXTRA_LEFT))                  # rule 3, and rule 1's knob
    if personal:
        out["route"] = "personal"
    else:                                                                                # rule 4
        slots: list[list[str]] = []
        for k in sorted(kinds, key=lambda k: -p(k)):
            side = next((s for s in slots if k in SIDES and s[0] in SIDES), None)
            if side is not None:
                side.append(k)
            elif len(slots) < KINDS_MOST:
                slots.append([k])
        out["kinds"] = [k for s in slots for k in s]
    if not required and answers_optional(pol) == "skip":
        return {**out, "state": "left", "mark": LEFT_OPTIONAL}
    out["link_line"] = p("asks_links") >= LINK_FROM                                     # rule 5
    return out


def classify(conn: sqlite3.Connection, job_id: int | None, question: dict, *, company: str | None,
             title: str | None, pol: dict | None = None) -> dict:
    """One written question classified: one llm.decide call with every block of jev_question.md, then `combine`.
    With the call's model, prompt_hash, llm_call_id and every block's probability. A failed call decides nothing: an
    ordinary job question marked "Not classified" (`classified` false)."""
    try:
        got = llm.decide(QUESTION, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                         state=question_state(question, company, title), questions=None)
    except FAILED as e:
        return {"state": "ask", "route": "job", "kinds": [], "reason": None, "mark": NOT_CLASSIFIED, "link_line": False,
                "names": False, "who_did_what": False, "classified": False, "error": f"{type(e).__name__}: {e}"}
    found = combine(got.answers, required=bool(question.get("required")), pol=pol)
    return {**found, "classified": True, "probabilities": got.answers, "model": got.model,
            "prompt_hash": got.prompt_hash, "llm_call_id": got.llm_call_id}


def answers_optional(pol: dict | None = None) -> str:
    """policy.answers_optional: answer, an optional question that asks something specific is answered when the gate
    passes it, or skip, every optional one is left to the user; absent is answer (Fable 3.7)."""
    pol = llm.policy() if pol is None else pol
    return pol.get("answers_optional", "answer")


def answers_extra(pol: dict | None = None) -> str:
    """policy.answers_extra: left, an optional "anything else" is not drafted, or starting_point, it goes to the gate
    as a personal question; absent is left (Fable 3.1, rule 1)."""
    pol = llm.policy() if pol is None else pol
    return pol.get("answers_extra", "left")


def policy_errors(pol: dict) -> list[str]:
    """policy.answers_optional's and policy.answers_extra's errors in the start check's words (§7); the type is
    knob_errors'."""
    out = []
    for key, allowed in (("answers_optional", ANSWERS_OPTIONAL), ("answers_extra", ANSWERS_EXTRA)):
        value = pol.get(key)
        if isinstance(value, str) and value not in allowed:
            out.append(f"{key} ({value!r}, not one of {', '.join(allowed)})")
    return out


# ------------------------------------------------------------------------- step 4, the index the gate reads

def _lines(items) -> str:
    return "\n".join(f"- {jev_gate.clean(i)}" for i in items if jev_gate.clean(i))


def work_topics(kinds: list[str], topics: list[dict], early_career: bool = False) -> list[dict]:
    """The topics the gate's `work` lists (Fable 3.5): a hard-problem question only the user's hard list, a proud-work question
    only the user's proud topics, both for a question of both, any other question every topic that is on; never an early
    career topic for a posting that is not one (jev-additions 1)."""
    hard, proud = "hard_problem" in kinds, "proud_work" in kinds
    return [t for t in topics if topic_on(t, early_career)
            and (not (hard or proud) or (hard and t.get("hard") is True) or (proud and isinstance(t.get("proud"), int)))]


def work_line(topic: dict) -> str:
    """One topic as `work` lists it: its name and its `suits` line."""
    return f"{topic.get('name') or topic['id']}: {topic.get('suits') or ''}".strip()


def company_facts(notes: list[dict] | None, sections: dict | None, yc: str | None = None,
                  work: dict | None = None) -> str:
    """`company_facts` (Fable 3.5 and 10.4): the `says` lines of the notes not of kind working_there, else the About
    the company section; YC's description after them where there is one; under policy.letter_plan on, the sentences of
    About the role that jev_work.md labelled core after those (`work`, the posting's stored read; Fable 4.5, step 1;
    issue 745); else "none"."""
    says = [n.get("says") for n in notes or [] if n.get("kind") != "working_there" and n.get("says")]
    text = _lines(says) if says else jev_gate.clean((sections or {}).get("about_company"))
    text = "\n".join(t for t in (text, jev_gate.clean(yc), _lines(core_role_lines(work))) if t)
    return text or NONE


def core_role_lines(work: dict | None) -> list[str]:
    """The lines of About the role that jev_work.md labelled core, in the posting's order (Fable 4.5, step 1): what this
    team builds, for company_topic's facts. A posting whose lines came from Responsibilities has none."""
    lines = (work or {}).get("lines") or [] if (work or {}).get("work") else []
    keyed = sorted(lines, key=lambda line: int(str(line.get("key", "w0"))[1:] or 0))
    return [line["text"] for line in keyed if line.get("section") == "about_role" and line.get("label") == CORE]


def working_facts(notes: list[dict] | None, sections: dict | None) -> str:
    """`working_facts` (Fable 10.4): the `says` lines of working_there notes and the Working there section, or "none"."""
    says = [n.get("says") for n in notes or [] if n.get("kind") == "working_there" and n.get("says")]
    text = "\n".join(t for t in (_lines(says), jev_gate.clean((sections or {}).get("working_there"))) if t)
    return text or NONE


def role_text(sections: dict | None) -> str:
    """`role`: Responsibilities, then About the role, cut to 1,500 characters."""
    s = sections or {}
    return cut("\n\n".join(t for t in (s.get("responsibilities"), s.get("about_role")) if t), ROLE_MOST)


def gate_state(question: dict, ctx: dict, kinds: list[str], mat: dict) -> dict:
    """jev_answerable.md's state for one question: {company, title, label, description, work, interests,
    company_facts, working_facts, role}."""
    early = bool((ctx.get("level") or {}).get("early_career"))
    return {**question_state(question, ctx.get("company"), ctx.get("title")),
            "work": _lines(work_line(t) for t in work_topics(kinds, mat["topics"], early)),
            "interests": _lines(i.get("text") for i in mat["interests"] if on(i)),
            "company_facts": company_facts(ctx.get("notes"), ctx.get("sections"), ctx.get("yc")),
            "working_facts": working_facts(ctx.get("notes"), ctx.get("sections")),
            "role": jev_gate.clean(role_text(ctx.get("sections")))}


# ------------------------------------------------------------------------- step 4, the gate

class _Asker:
    """jev_answerable.md's calls for one question: each asks only the blocks the rule needs, every answer kept."""

    def __init__(self, conn, job_id):
        self.conn, self.job_id, self.calls, self.answers, self.per_interest = conn, job_id, [], {}, {}
        self.prompt_hash = self.model = None

    def ask(self, state: dict, names: list[str]) -> dict:
        got = llm.decide(ANSWERABLE, conn=self.conn, job_id=self.job_id, model=llm.JEV_MODEL, state=state,
                         questions=names)
        self.calls.append(got.llm_call_id)
        self.prompt_hash, self.model = got.prompt_hash, got.model
        return got.answers

    def yes(self, answers: dict, block: str) -> bool:
        return answers.get(block, 0.0) >= at(ANSWERABLE, block)


def _side_company(a: _Asker, state: dict, interests: list[dict]) -> tuple[bool, str | None, list[str]]:
    """The company_interest lines of the rule (Fable 10.4): no source, then company_is_described, then
    interest_meets_company once per interest whose speaks_to holds company. (passed, reason, interests passed)."""
    if state["company_facts"] == NONE:
        return False, "no_company_source", []
    got = a.ask(state, ["company_is_described"])
    a.answers.update(got)
    if not a.yes(got, "company_is_described"):
        return False, "company_too_thin", []
    passed = _per_interest(a, state, interests, "company", "interest_meets_company")
    return (True, None, passed) if passed else (False, "no_company_reason", [])


def _per_interest(a: _Asker, state: dict, interests: list[dict], side: str, block: str) -> list[str]:
    passed = []
    for i in interests:
        if not on(i) or side not in (i.get("speaks_to") or []):
            continue
        got = a.ask({**state, "interests": _lines([i.get("text")])}, [block])
        a.per_interest.setdefault(block, {})[i["id"]] = got[block]
        if a.yes(got, block):
            passed.append(i["id"])
    return passed


def _holds(a: _Asker, state: dict, question_kinds: list[str], interests: list[dict]) -> dict:
    """Rule 3's holds blocks for a job question's kinds, and rule 4's reason: {passed, reason, kinds, interests,
    company_only}."""
    general = []
    if any(k in WORK_KINDS for k in question_kinds) or not question_kinds:
        general.append("work_holds_it")
    if not question_kinds:
        general.append("asks_about_work")
    if "why_role" in question_kinds:
        general.append("interest_or_work_meets_role")
    got = a.ask(state, general) if general else {}
    a.answers.update(got)
    if not question_kinds:
        if not a.yes(got, "asks_about_work"):
            return {"passed": False, "reason": "unclear"}
        if not a.yes(got, "work_holds_it"):
            return {"passed": False, "reason": "no_work"}
        return {"passed": True, "kinds": [], "interests": {}}
    kept, chosen, company_only = [], {}, False
    sides = [k for k in question_kinds if k in SIDES]
    if sides:
        ok_c, reason_c, int_c = False, None, []
        ok_w, int_w = False, []
        company_needed = "company_interest" in sides or state["working_facts"] == NONE
        if company_needed:
            ok_c, reason_c, int_c = _side_company(a, state, interests)
        if "working_there" in sides and state["working_facts"] != NONE:
            int_w = _per_interest(a, state, interests, "working_there", "interest_meets_working")
            ok_w = bool(int_w)
        if "working_there" in sides and state["working_facts"] == NONE and "company_interest" not in sides:
            if not ok_c:                                     # jev-additions 4: put through the company lines
                return {"passed": False, "reason": reason_c}
            company_only = True
            kept.append("company_interest")
            chosen["company_interest"] = int_c
        else:
            if ok_c and "company_interest" in sides:
                kept.append("company_interest")
                chosen["company_interest"] = int_c
            if ok_w:
                kept.append("working_there")
                chosen["working_there"] = int_w
            if not kept:                                     # neither side: the company side's reason
                return {"passed": False, "reason": reason_c if "company_interest" in sides else "no_working_reason"}
    for k in question_kinds:
        if k in SIDES:
            continue
        block = "interest_or_work_meets_role" if k == "why_role" else "work_holds_it"
        if not a.yes(got, block):
            return {"passed": False, "reason": HOLDS_REASON[block]}
        kept.append(k)
    kinds = []
    for k in question_kinds:                         # the question's order; the sides that passed, company_interest first
        if k not in SIDES:
            kinds.append(k)
        elif not any(s in kinds for s in SIDES):
            kinds += [s for s in SIDES if s in kept]
    return {"passed": True, "kinds": kinds, "interests": chosen, "company_only": company_only}


def held_kinds(classified: dict) -> list[str]:
    """The kinds rule 3 holds a job question to: jev_question.md's kinds, and asks_ai when it read as a yes, which the
    rule holds to work_holds_it as it does fit (Fable 3.5)."""
    return list(classified["kinds"]) + (["asks_ai"] if classified.get("names") and "asks_ai" not in classified["kinds"] else [])


def _job(a: _Asker, question: dict, ctx: dict, kinds: list[str], mat: dict) -> dict:
    state = gate_state(question, ctx, kinds, mat)
    beyond = a.ask(state, ["asks_beyond_material"])
    a.answers.update(beyond)
    if a.yes(beyond, "asks_beyond_material"):
        return {"state": "manual", "reason": "not_in_material", "index": state}
    held = _holds(a, state, kinds, mat["interests"])
    if not held["passed"]:
        return {"state": "manual", "reason": held["reason"], "index": state}
    out = {"state": "draft", "reason": None, "kinds": held["kinds"], "interests": held["interests"], "index": state}
    if held.get("company_only"):
        out.update(mark=COMPANY_ONLY, sentence=COMPANY_ONLY_SENTENCE, cause="no_working_source")
    return out


def gate(conn: sqlite3.Connection, job_id: int | None, question: dict, classified: dict, ctx: dict, mat: dict,
         pol: dict | None = None) -> dict:
    """Can what the user has given answer one classified question (Fable 3.5, 10.4; jev-additions 4 and 5). `ctx` is
    {company, title, sections, notes, yc, level}: the posting's sections as posting_sections read them, the company's
    notes (the research build's `{kind, says, quote, page}`), YC's description, the level read. `mat` is the user's
    {topics, interests}. Returns {state, reason, sentence, mark, kinds, interests, quote, part, parks, answers,
    per_interest, llm_call_ids, prompt_hash, model}: `state` draft, starting_point, partial, manual or left; `parks`
    true for a required question left to the user or in part the user's (rule 2). A failed call decides nothing: drafted, marked
    "Not checked"."""
    if classified["state"] != "ask":
        out = {"state": classified["state"], "reason": classified.get("reason"), "mark": classified.get("mark")}
        return _finish(out, question, None)
    a = _Asker(conn, job_id)
    try:
        if classified["route"] == "personal":
            state = gate_state(question, ctx, [], mat)
            got = a.ask(state, ["interests_hold_it"])
            a.answers.update(got)
            out = ({"state": "starting_point", "mark": STARTING_POINT, "kinds": classified["kinds"]}
                   if a.yes(got, "interests_hold_it") else {"state": "manual", "reason": "own_view"})
        else:
            out = _job(a, question, ctx, held_kinds(classified), mat)
            if out["reason"] == "not_in_material":
                out = _part(a, conn, job_id, question, ctx, classified, mat, out, pol)
    except FAILED as e:
        out = {"state": "draft", "mark": NOT_CHECKED, "kinds": classified["kinds"], "error": f"{type(e).__name__}: {e}"}
    if out["state"] in ("draft", "partial", "starting_point") and classified.get("link_line"):
        out["link_line"] = LINK_LINE
    return _finish(out, question, a)


def _finish(out: dict, question: dict, a: _Asker | None) -> dict:
    out.pop("index", None)
    reason = out.get("reason")
    if out["state"] == "manual":
        out.setdefault("mark", YOURS)
        sentence = REASONS[reason]
        out["sentence"] = f"{sentence} \"{out['quote']}\"" if reason == "not_in_material" and out.get("quote") else sentence
    out["parks"] = bool(question.get("required")) and out["state"] in ("manual", "partial")
    if a is not None:
        out.update(answers=a.answers, per_interest=a.per_interest, llm_call_ids=a.calls, prompt_hash=a.prompt_hash,
                   model=a.model)
    return out


# ------------------------------------------------------------------------- a question with a part that is the user's

class LacksReply(BaseModel):
    """answer_lacks.md's reply: the exact words of the question that ask for what the user's material lacks."""
    quote: str


QUOTE_WORDS = (3, 25)


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def quote_ok(quote: str, question: dict) -> bool:
    """Fable 3.5: the quote appears in the label or the description word for word, whitespace aside, and runs 3 to 25
    words."""
    q = _flat(quote)
    return bool(q) and QUOTE_WORDS[0] <= len(q.split()) <= QUOTE_WORDS[1] \
        and (q in _flat(question.get("label")) or q in _flat(question.get("description")))


def remainder(quote: str, question: dict) -> dict | None:
    """The question with the quoted part taken out of the label or the help text that holds it, or None when no word
    remains (jev-additions 5: "and other words remain")."""
    q, label, description = _flat(quote), _flat(question.get("label")), _flat(question.get("description"))
    if q in label:
        label = _flat(label.replace(q, " ", 1))
    else:
        description = _flat(description.replace(q, " ", 1))
    if not re.search(r"\w", label):
        return None
    return {**question, "label": label, "description": description}


def lacks(conn: sqlite3.Connection, job_id: int | None, question: dict, index: dict, pol: dict | None = None) -> str | None:
    """The one Haiku call (Fable 3.5): the words of the question the user's material does not hold, checked by quote_ok, or
    None. It changes no decision: with no models.answer_lacks or max_tokens.answer_lacks line it is not made, and a
    failed or unchecked reply is dropped."""
    pol = llm.policy() if pol is None else pol
    if lacks_entry_errors(pol):
        return None
    try:
        got = llm.call(LACKS, conn=conn, job_id=job_id, reply=LacksReply, label=_flat(question.get("label")),
                       description=_flat(question.get("description")) or "(none)", work=index["work"] or NONE,
                       interests=index["interests"] or NONE)
    except llm.InvalidReply:
        return None
    except Exception as e:                           # an API error decides nothing here; a budget refusal is the job's
        if llm.is_api_error(e) or llm.is_connection_error(e):
            return None
        raise
    quote = _flat(got.fields.get("quote"))
    return quote if quote_ok(quote, question) else None


def lacks_entry_errors(pol: dict) -> list[str]:
    """The lines the extraction call needs and the profile lacks: answer_lacks's model and max_tokens (§7)."""
    return [f"{key}.{LACKS}" for key in ("models", "max_tokens")
            if not isinstance(pol.get(key), dict) or LACKS not in pol[key]]


def _part(a: _Asker, conn, job_id, question: dict, ctx: dict, classified: dict, mat: dict, out: dict, pol) -> dict:
    """jev-additions 5: a question the user's material cannot answer in full. With the words Haiku named and other words left,
    the rest goes through the gate as its own question, once; drafted, it is marked "Part of this is yours"."""
    quote = lacks(conn, job_id, question, out["index"], pol)
    if quote is None:
        return out
    rest = remainder(quote, question)
    if rest is None:
        return {**out, "quote": quote}
    again = _job(a, rest, ctx, held_kinds(classified), mat)
    if again["state"] != "draft":
        return {**out, "quote": quote}
    return {**again, "state": "partial", "mark": PART_YOURS, "sentence": PART_YOURS_SENTENCE, "quote": quote,
            "part": rest["label"]}


# ------------------------------------------------------------------------- the level (jev-additions 1)

def level(conn: sqlite3.Connection, job_id: int | None, posting: dict, sections: dict | None = None) -> dict:
    """Is the posting for an engineer early in the user's career: {early_career, by, p}. Triage's seniority_read decides above
    or below target with no call; at target or unread, Jev is asked once, a yes at 0.60 or above; a failed call
    decides nothing, not early career. A read the posting already holds (`level_read`) is reused."""
    stored = posting.get("level_read")
    if isinstance(stored, dict) and "early_career" in stored:
        return stored
    read = (posting.get("triage_fields") or {}).get("seniority_read")
    if read == "above target":
        return {"early_career": False, "by": "triage", "p": None}
    if read == "below target":
        return {"early_career": True, "by": "triage", "p": None}
    req = (sections or {}).get("requirements") or ""
    text = cut(jev_gate.clean(req), LEVEL_TEXT) if req.strip() else cut(jev_gate.clean(posting.get("jd_text")), LEVEL_TEXT)
    try:
        got = llm.decide(LEVEL, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                         state={"title": jev_gate.clean(posting.get("title")), "requirements": text},
                         questions=["early_career"])
    except FAILED:
        return {"early_career": False, "by": "failed", "p": None}
    p = got.answers["early_career"]
    return {"early_career": p >= LEVEL_AT, "by": "jev", "p": p, "llm_call_id": got.llm_call_id,
            "prompt_hash": got.prompt_hash}


# ------------------------------------------------------------------------- step 5, the choices (questions.choose)

class Reader:
    """The posting read one section at a time for one question (Fable 3.3): each (prompt, section) asked once, its
    probabilities kept, so a second pick of the same choice reuses them. A call's own errors are raised: the caller
    decides what a choice it could not make means."""

    def __init__(self, conn, job_id, *, title: str | None, sections: dict | None, text: str | None = None,
                 question: str | None = None):
        self.conn, self.job_id, self.title, self.question = conn, job_id, jev_gate.clean(title), question
        self.sections, self.text, self.cache, self.calls = sections or {}, text or "", {}, []

    def reads(self) -> list[tuple[str, str, str]]:
        """(key, the state's name, text) of each section read, in the user's order; a section the posting lacks or under 200
        characters is skipped; with none, one read of the posting's first 3,000 characters."""
        out = []
        for key, name in ORDER:
            body = jev_gate.clean(self.sections.get(key))
            if len(body) >= SECTION_LEAST:
                out.append((key, name, cut(body, TEXT_MOST)))
        if not out:
            whole = jev_gate.clean(self.sections.get("whole") or self.text)
            out.append(("posting", "posting", whole[:WHOLE_READ]))
        return out

    def probs(self, prompt: str, read: tuple[str, str, str]) -> dict:
        key = (prompt, read[0])
        if key not in self.cache:
            state = {"title": self.title, "section": read[1], "text": read[2]}
            if prompt == TOPIC:
                state["question"] = jev_gate.clean(self.question) or "Cover letter"
            name = "topic" if prompt == TOPIC else "interest"
            got = llm.decide(prompt, conn=self.conn, job_id=self.job_id, model=llm.JEV_MODEL, state=state,
                             questions={name: {}})
            self.calls.append(got.llm_call_id)
            self.cache[key] = got.answers[name]["probabilities"]
        return self.cache[key]


def pick(reader: Reader, prompt: str, candidates: list[str], order: list[str]) -> dict | None:
    """One choice by the user's precedence (Fable 3.3, rules 2 to 6): {id, section, close, runner_up, p, scaled}. A section
    decides when its first standing candidate, scaled among those standing, is at 0.50 or above and leads by 0.15;
    otherwise those within 0.15 of the first go on to the next section; after the last, the first of the last read
    wins, `close` with its runner-up. Ties go to the user's order. One candidate is chosen with no call; none gives None."""
    rank = {c: (order.index(c) if c in order else len(order)) for c in candidates}
    standing = list(candidates)
    if not standing:
        return None
    if len(standing) == 1:
        return {"id": standing[0], "section": None, "close": False, "runner_up": None, "p": None, "scaled": 1.0}
    last = None
    for read in reader.reads():
        probs = reader.probs(prompt, read)
        raw = {c: float(probs.get(option(c), 0.0)) for c in standing}
        total = sum(raw.values())
        scaled = {c: (raw[c] / total if total else 1 / len(standing)) for c in standing}
        ranked = sorted(standing, key=lambda c: (-scaled[c], rank[c]))
        first = ranked[0]
        second = ranked[1] if len(ranked) > 1 else None
        lead = scaled[first] - (scaled[second] if second else 0.0)
        if scaled[first] >= WIN_AT and lead >= LEAD:
            return {"id": first, "section": read[0], "close": False, "runner_up": second, "p": raw[first],
                    "scaled": scaled[first]}
        last = (ranked, read[0], raw, scaled)
        standing = [c for c in ranked if scaled[first] - scaled[c] <= LEAD]
    ranked, section, raw, scaled = last
    return {"id": ranked[0], "section": section, "close": True, "runner_up": ranked[1] if len(ranked) > 1 else None,
            "p": raw[ranked[0]], "scaled": scaled[ranked[0]]}


def choose(reader: Reader, prompt: str, candidates: list[str], order: list[str], *, exclude=(), most: int = 1) -> dict:
    """questions.choose (Fable 3.3): the winner and, for a fit answer (most 3) or a cover letter (most 2), each further
    winner of the rule run again without the earlier ones, kept only while its unscaled probability in the section that
    decided it is 0.15 or above. `exclude` takes out the winners of an earlier question of the same kind on one form
    (rule 7). {picks: [...], winner, section, close, runner_up, llm_call_ids}."""
    left = [c for c in candidates if c not in set(exclude)]
    picks = []
    while len(picks) < most:
        got = pick(reader, prompt, [c for c in left if c not in {p["id"] for p in picks}], order)
        if got is None:
            break
        if picks and (got["p"] is None or got["p"] < KEEP_AT):
            break
        picks.append(got)
    first = picks[0] if picks else {}
    return {"picks": picks, "winner": first.get("id"), "section": first.get("section"), "close": first.get("close", False),
            "runner_up": first.get("runner_up"), "llm_call_ids": list(reader.calls)}


def chose_line(choice: dict) -> str | None:
    """The form section's line for a close choice (Fable 3.3, rule 6): "Chose <topic>, close to <topic>."."""
    if choice.get("close") and choice.get("runner_up"):
        return f"Chose {choice['winner']}, close to {choice['runner_up']}."
    return None


COMPANY_TOPIC_TRIES = 4                              # under policy.letter_plan on, the topics work_meets_company is asked of
COMPANY_TOPIC_BEFORE = 2                             # otherwise: the winner and the runner-up, as before (Fable 10.5)


def company_topic_order(reader: Reader, choice: dict, cands: list[str], order: list[str]) -> list[str]:
    """The candidates in the order work_meets_company tries them (Fable 4.5, step 1): the winner and the runner-up, then
    the rest by their probability in the section that decided the winner, read again from the reader's cache with no
    call, ties in the user's order; one candidate alone, itself."""
    head = [t for t in (choice.get("winner"), choice.get("runner_up")) if t and t in cands]   # not a removed topic
    read = next((r for r in reader.reads() if r[0] == choice.get("section")), None)
    probs = reader.cache.get((TOPIC, read[0]), {}) if read else {}
    rank = {c: (order.index(c) if c in order else len(order)) for c in cands}
    rest = sorted((c for c in cands if c not in head), key=lambda c: (-float(probs.get(option(c), 0.0)), rank[c]))
    return head + (rest if probs else [])


def company_topic(reader: Reader, topics: list[dict], facts: str, *, company: str | None = None,
                  early_career: bool = False, tries: int = COMPANY_TOPIC_BEFORE) -> dict:
    """The topic of a company_interest answer, at most one (Fable 10.5): jev_topic.md's rule over every topic that is
    on but ai-tools, then work_meets_company for the winner and, on a no, the runner-up, and under policy.letter_plan
    on the next two by their probability (`tries`, COMPANY_TOPIC_TRIES; Fable 4.5, step 1; issue 745); {topic, choice,
    allowed}, topic None when none is a yes, or with company facts "none"."""
    cands = topic_candidates("company_interest", topics, early_career=early_career)
    choice = choose(reader, TOPIC, cands, his_order(topics))
    allowed, by_id = {}, {t["id"]: t for t in topics}
    if facts == NONE:
        return {"topic": None, "choice": choice, "allowed": allowed}
    for tid in company_topic_order(reader, choice, cands, his_order(topics))[:tries]:
        if not tid:
            continue
        got = llm.decide(ANSWERABLE, conn=reader.conn, job_id=reader.job_id, model=llm.JEV_MODEL,
                         state={"company": jev_gate.clean(company), "title": reader.title, "label": "", "description": "",
                                "work": _lines([work_line(by_id[tid])]), "interests": NONE, "company_facts": facts,
                                "working_facts": NONE, "role": ""},
                         questions=["work_meets_company"])
        reader.calls.append(got.llm_call_id)
        allowed[tid] = got.answers["work_meets_company"]
        if allowed[tid] >= at(ANSWERABLE, "work_meets_company"):
            return {"topic": tid, "choice": choice, "allowed": allowed}
    return {"topic": None, "choice": choice, "allowed": allowed}


# ------------------------------------------------------------------------- the regression sets

FIXTURES = db.ROOT / "tests" / "fixtures"
REGRESSIONS = {"question": FIXTURES / "question_regression.yaml", "answerable": FIXTURES / "answerable_regression.yaml",
               "topic": FIXTURES / "topic_regression.yaml", "interest": FIXTURES / "interest_regression.yaml",
               "level": FIXTURES / "level_regression.yaml"}
ROUTES = ("job", "personal", "left", "his")          # a question row's route: what the classifier's rule must give


def load_regression(name: str, path=None) -> list[dict]:
    """One regression file's rows."""
    data = llm.load_yaml((path or REGRESSIONS[name]).read_text(encoding="utf-8")) or {}
    return list(data.get("rows") or [])


def route_of(found: dict) -> str:
    """A classified question's route as a row names it: job, personal, left (left to the user) or the user's."""
    if found["state"] == "left" and found["route"] is None:
        return "left"
    if found["state"] == "manual":
        return "his"
    return found["route"]


def check_question_row(row: dict, probs: dict, pol: dict | None = None) -> list[str]:
    """What a question row misses against Jev's probabilities, one line each; [] when met: each `yes` block at or above
    its `at`, each `no` block under it ("every kind" names each kind block), the route the rule gives, and the link line
    where the row asks for it."""
    names = lambda bs: [k for b in bs or [] for k in (kinds_of() if b == "every kind" else [b])]
    out = [f"{b} {probs.get(b, 0):.2f}, under {at(QUESTION, b):.2f}" for b in names(row.get("yes"))
           if probs.get(b, 0) < at(QUESTION, b)]
    out += [f"{b} {probs.get(b, 0):.2f}, at or above {at(QUESTION, b):.2f}" for b in names(row.get("no"))
            if probs.get(b, 0) >= at(QUESTION, b)]
    found = combine(probs, required=row.get("required", True), pol=pol)
    if row.get("route") and route_of(found) != row["route"]:
        out.append(f"route {route_of(found)}, not {row['route']}")
    if row.get("link_line") and not found["link_line"]:
        out.append("no link line")
    return out


def question_problems(rows: list[dict]) -> list[str]:
    """Every way question_regression.yaml breaks its shape; [] when sound."""
    known = set(blocks(QUESTION)) | {"every kind"}
    out = []
    keys = {"label", "description", "company", "required", "yes", "no", "route", "link_line", "note", "source"}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("label"), str) or not r["label"].strip():
            out.append(f"a row {r!r:.60} has no label")
            continue
        out += [f"{r['label'][:40]!r}: unknown key {k!r}" for k in r if k not in keys]
        out += [f"{r['label'][:40]!r}: {b!r} is no block of {QUESTION}.md" for b in (r.get("yes") or []) + (r.get("no") or [])
                if b not in known]
        if r.get("route") is not None and r["route"] not in ROUTES:
            out.append(f"{r['label'][:40]!r}: route {r['route']!r} is none of {', '.join(ROUTES)}")
    return out


# ------------------------------------------------------------------------- the role's work (issue 742; Fable, Nov 29, 4.1)

WORK_LINES_MOST = 14                                 # lines a posting at most, kept in the posting's order
WORK_LINE_CUT = 300                                  # each line's characters, in the state and as kept
WORK_ABOUT_ROLE = 1000                               # jev_work's `about_role`
EVIDENCE_LINES = 8                                   # the highest-ranked core or supporting lines matched to the user's topics
EVIDENCE_AT = 0.45                                   # a line is answered: its strength, scaled with none, at or above it
                                                     # (fixed on the regression rows of Nov 30, Fable 3)
PART_AT = 0.20                                       # a whole project's line takes its highest part at or above it (Fable 2.2)
PEOPLE = "people"                                    # the topic that leads only when no other line is answered (Fable 2.2)
DOMAIN_AT = 0.70                                     # a field of jev_domain.md at or above it is the company's
DOMAIN_ABOUT_COMPANY = 1500                          # jev_domain's `about_company`, before the product notes' lines
CLOSING_ORDER = ("bridge", "bring", "both-sides")    # the order the user's closings are tried in (4.3, step 8; the next build)
DOMAIN_TOPIC = {"payments_finance": "payments", "hotels_travel": "northwind", "bookings_appointments": "northwind",
                "autonomous_vehicles": "thesis", "accessibility": "research"}   # a field of jev_domain.md, the user's topic
CORE, SUPPORTING, GENERAL = "core", "supporting", "general"
WORK_SECTIONS = ("responsibilities", "about_role")   # where the lines come from: Responsibilities, else About the role
NO_MATCH = "No part of the job matched his work"     # the draft's mark with no plan (4.3, step 1; 4.10, failure rules)
NO_WORK_LINES = "no_lines"                           # read_work's reason: the posting has no readable work lines

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[\"“(\[]?[A-Z0-9])")
ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "vs.", "inc.", "ltd.", "co.", "corp.", "jr.", "sr.", "dr.", "mr.", "ms.",
                 "u.s.", "no.", "approx.")           # a full stop that ends no sentence


def _sentences(text: str) -> list[str]:
    """Prose cut into sentences at a full stop, a question or an exclamation mark followed by a capital or a digit, never
    after an abbreviation or an initial."""
    out: list[str] = []
    for piece in SENTENCE_BREAK.split(text):
        last = out[-1].rsplit(None, 1)[-1].lower() if out else ""
        if out and (last in ABBREVIATIONS or re.fullmatch(r"(?:[a-z]\.)+", last)):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def _section_lines(text: str | None) -> list[str]:
    """One section's text as lines of work (Fable 4.1, no call): each list item one line, the plain lines after it in its
    paragraph joined to it; each paragraph of prose cut into sentences. A heading is dropped, as posting_sections.split
    reads one (a short line with no full stop and no list mark, with text after it), and so is a line that ends in a
    colon, which introduces the work and names none."""
    from jobagent import posting_sections as ps
    raw = ats.visible(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    later = [any(r.strip() for r in raw[i + 1:]) for i in range(len(raw))]
    kept = ["" if later[i] and ps._heading_like(line) else line for i, line in enumerate(raw)]
    out: list[str] = []
    for para in ps._paragraphs(kept):
        items: list[str] = []
        prose: list[str] = []
        for line in para:
            if ps.is_list(line):
                items.append(line[ps.LIST_LINE.match(line).end():])
            elif items:
                items[-1] = f"{items[-1]} {line}"
            else:
                prose.append(line)
        out += _sentences(jev_gate.clean(" ".join(prose))) if prose else []
        out += [jev_gate.clean(i) for i in items]
    return [cut(line, WORK_LINE_CUT) for line in out if re.search(r"\w", line) and not line.rstrip().endswith(":")]


def work_lines(sections: dict | None) -> list[dict]:
    """The role's work as lines (Fable 4.1, no call): the Responsibilities section as jev_sections.md labelled it, cut into
    lines, or, with none, the sentences of About the role; each line cut to 300 characters; at most 14, in the posting's
    order, each {key, text, section}, keyed w1, w2 and so on. A posting with no readable sections has none."""
    s = sections or {}
    if not s.get("readable"):
        return []
    for name in WORK_SECTIONS:
        if lines := _section_lines(s.get(name)):
            return [{"key": f"w{n}", "text": t, "section": name} for n, t in enumerate(lines[:WORK_LINES_MOST], 1)]
    return []


def work_state(title: str | None, sections: dict | None, lines: list[dict]) -> dict:
    """jev_work.md's state, {title, about_role, lines}: the About the role section cut to 1,000 characters, or an empty
    string, and the lines keyed by their keys."""
    return {"title": jev_gate.clean(title), "about_role": cut(jev_gate.clean((sections or {}).get("about_role")),
                                                              WORK_ABOUT_ROLE),
            "lines": {line["key"]: line["text"] for line in lines}}


def work_questions(lines: list[dict]) -> dict:
    """One question per line, named by its key, the key filling the instructions' {line}."""
    return {line["key"]: {"line": line["key"]} for line in lines}


def label_line(probs: dict) -> tuple[str, float]:
    """A line's label and its probability (Fable, Nov 30, 2.2 rule 1): the option with the highest probability, a tie
    going to core, then to supporting."""
    got = {name: float(probs.get(name, 0.0)) for name in (CORE, SUPPORTING, GENERAL)}
    name = max((CORE, SUPPORTING, GENERAL), key=lambda n: got[n])   # max keeps the first of a tie: core, then supporting
    return name, got[name]


def rank(lines: list[dict]) -> list[dict]:
    """The lines ranked (Fable 4.1): the core lines by their probability, then the posting's order; the supporting lines
    after them, ranked the same way; the general lines last, in the posting's order. Each gains `rank`, from 1."""
    order = {line["key"]: n for n, line in enumerate(lines)}
    tier = {CORE: 0, SUPPORTING: 1, GENERAL: 2}
    ranked = sorted(lines, key=lambda line: (tier[line["label"]], -line["p"] if line["label"] != GENERAL else 0,
                                             order[line["key"]]))
    return [{**line, "rank": n} for n, line in enumerate(ranked, 1)]


def work_current(stored: dict | None, lines: list[dict]) -> bool:
    """Whether a posting's stored read of its work is today's: made with today's jev_work.md, of the same lines."""
    s = stored or {}
    return bool(s.get("work")) and s["work"].get("prompt_hash") == llm.prompt_hash(llm.load(WORK)[0]) \
        and {line["key"]: line["text"] for line in s.get("lines") or []} == {line["key"]: line["text"] for line in lines}


def keep_work(conn: sqlite3.Connection, posting_id: int, work: dict) -> None:
    """The role's work kept on `posting.work`; a run's own `failed` lines are never kept."""
    with db.transaction(conn):
        db.update(conn, "posting", posting_id, {"work": {k: v for k, v in work.items() if k != "failed"}})


def read_work(conn: sqlite3.Connection, job_id: int | None, posting: dict, *, store: bool = True) -> dict:
    """Jev's read of the role's work (Fable 4.1): one llm.decide call with one question per line of `work_lines`, kept on
    the posting with its prompt hash and reused by every draft while that hash is today's and the lines are the same; a
    read made again keeps the stored domain and drops the evidence, which was of the old lines. `posting` holds `id`,
    `title`, `sections` (posting_sections' read) and `work` (the stored read, or {}). Returns {lines: [{key, text,
    section, label, p, probabilities, rank}], work: {model, prompt_hash, llm_call_id, at}, ...}; a posting with no lines
    {lines: [], reason: no_lines}, with no call; a failed call {lines, error}, unranked and kept nowhere (Fable 4.10:
    no plan, the letter as today). A refused budget is the job's."""
    lines = work_lines(posting.get("sections"))
    stored = posting.get("work") or {}
    if work_current(stored, lines):
        return stored
    if not lines:
        return {"lines": [], "reason": NO_WORK_LINES}
    try:
        got = llm.decide(WORK, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                         state=work_state(posting.get("title"), posting.get("sections"), lines),
                         questions=work_questions(lines))
    except FAILED as e:
        return {"lines": lines, "error": f"{type(e).__name__}: {e}"}
    read = []
    for line in lines:
        probs = got.answers[line["key"]]["probabilities"]
        label, p = label_line(probs)
        read.append({**line, "label": label, "p": p, "probabilities": probs})
    found = {"lines": rank(read), "work": {"model": got.model, "prompt_hash": got.prompt_hash,
                                           "llm_call_id": got.llm_call_id, "at": db.now(conn)}}
    if stored.get("domain"):
        found["domain"] = stored["domain"]
    if store and posting.get("id") is not None:
        keep_work(conn, posting["id"], found)
    return found


# ------------------------------------------------------------------------- evidence for each line (Fable 4.2)

def evidence_candidates(topics: list[dict], early_career: bool = False) -> list[str]:
    """The topics a line may be answered by: every topic that is on, an early career one only for an early career
    posting, in the user's order."""
    on_ids = {t["id"] for t in topics if topic_on(t, early_career)}
    return [i for i in his_order(topics) if i in on_ids]


def evidence_hash(topics: list[dict], early_career: bool = False) -> str:
    """What a stored evidence read is of: today's jev_evidence.md and the topics that are on. A change of either makes
    every line's read old."""
    import hashlib
    import json
    key = [llm.prompt_hash(llm.load(EVIDENCE)[0]), sorted(evidence_candidates(topics, early_career))]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16]


def evidence_state(title: str | None, line: dict) -> dict:
    """jev_evidence.md's state, {title, line}: the line cut to 300 characters. About the role is not sent (Fable,
    Nov 30: with it, a general line took the topic of the posting around it)."""
    return {"title": jev_gate.clean(title), "line": cut(jev_gate.clean(line["text"]), WORK_LINE_CUT)}


def project_parts(topics: list[dict]) -> dict:
    """Each whole project among the user's topics and its parts (Fable, Nov 30, 2.2 rule 2): a topic is a whole project when
    other topics' ids begin with its id and a hyphen and hold the same projects. {whole id: [part ids, the user's order]}."""
    order = his_order(topics)
    out = {}
    for t in topics:
        mine = set(t.get("projects") or [])
        parts = [o["id"] for o in topics if o["id"].startswith(t["id"] + "-") and mine
                 and set(o.get("projects") or []) == mine]
        if parts:
            out[t["id"]] = sorted(parts, key=lambda i: order.index(i) if i in order else len(order))
    return out


def weigh(probs: dict, candidates: list[str], parts: dict | None = None) -> dict:
    """One line's evidence from Jev's probabilities (Fable 4.2; Nov 30, 2.2 rule 2): the candidates' probabilities and
    none's, scaled to sum to 1; the first candidate, ties in the user's order (`candidates` is in it). Its strength is its own
    probability, except when it is a whole project (`parts`, from project_parts): then its own and its parts' together,
    and its topic is its highest part when that part is at PART_AT or above, else the whole. The line is answered when
    the strength is at 0.45 or above and above none. {topic (None when unanswered), best, p (the first candidate's
    own), strength, none, answered, ranked (the first three)}."""
    raw = {c: float(probs.get(option(c), 0.0)) for c in candidates}
    nothing = float(probs.get(NONE, 0.0))
    total = sum(raw.values()) + nothing
    scaled = {c: (v / total if total else 0.0) for c, v in raw.items()}
    none_scaled = nothing / total if total else 1.0
    ranked = sorted(candidates, key=lambda c: (-scaled[c], candidates.index(c)))
    best = ranked[0] if ranked else None
    p = scaled[best] if best else 0.0
    strength, topic = p, best
    mine = [c for c in (parts or {}).get(best) or [] if c in scaled]
    if mine:                                         # a whole project first: its parts' mass is its own
        strength = p + sum(scaled[c] for c in mine)
        top = sorted(mine, key=lambda c: (-scaled[c], candidates.index(c)))[0]
        topic = top if scaled[top] >= PART_AT else best
    answered = best is not None and strength >= EVIDENCE_AT and strength > none_scaled
    return {"topic": topic if answered else None, "best": best, "p": round(p, 4), "strength": round(strength, 4),
            "none": round(none_scaled, 4), "answered": answered, "ranked": [[c, round(scaled[c], 4)] for c in ranked[:3]]}


def evidence(reader: "Reader", line: dict, topics: list[dict], *, early_career: bool = False) -> dict:
    """Which of the user's topics shows that the user has done one line of the role's work (Fable 4.2): one llm.decide call of
    jev_evidence.md, then `weigh`. {topic, best, p, none, answered, ranked, probabilities, llm_call_id, prompt_hash}.
    The call's own errors are raised: the caller decides what a line it could not match means."""
    got = llm.decide(EVIDENCE, conn=reader.conn, job_id=reader.job_id, model=llm.JEV_MODEL,
                     state=evidence_state(reader.title, line), questions={"evidence": {}})
    reader.calls.append(got.llm_call_id)
    probs = got.answers["evidence"]["probabilities"]
    return {**weigh(probs, evidence_candidates(topics, early_career), project_parts(topics)), "probabilities": probs,
            "llm_call_id": got.llm_call_id, "prompt_hash": got.prompt_hash}


def evidence_lines(work: dict) -> list[dict]:
    """The lines matched to the user's topics: the eight highest-ranked that are core or supporting. A general line is never
    matched, so it can never lead a letter."""
    return [line for line in sorted(work.get("lines") or [], key=lambda line: line.get("rank") or 0)
            if line.get("label") in (CORE, SUPPORTING)][:EVIDENCE_LINES]


def read_evidence(conn: sqlite3.Connection, job_id: int | None, posting: dict, work: dict, topics: list[dict], *,
                  early_career: bool = False, store: bool = True) -> dict:
    """Each of the eight highest-ranked core or supporting lines matched to the user's topics (Fable 4.2), one call a line,
    each kept under `evidence` on the posting's work and reused while `evidence_hash` is today's. A failed call leaves
    its line unanswered (under `failed`, kept nowhere) and asks the rest. Returns the work with `evidence` and
    `evidence_hash`, kept on the posting when anything new was read."""
    h = evidence_hash(topics, early_career)
    have = dict(work.get("evidence") or {}) if work.get("evidence_hash") == h else {}
    reader = Reader(conn, job_id, title=posting.get("title"), sections=posting.get("sections"))
    asked = evidence_lines(work)
    failed, new = {}, False
    for line in asked:
        if line["key"] in have:
            continue
        try:
            have[line["key"]] = evidence(reader, line, topics, early_career=early_career)
            new = True
        except FAILED as e:
            failed[line["key"]] = f"{type(e).__name__}: {e}"
    found = {**{k: v for k, v in work.items() if k != "failed"}, "evidence": {line["key"]: have[line["key"]]
                                                                               for line in asked if line["key"] in have},
             "evidence_hash": h}
    if store and new and posting.get("id") is not None and work.get("work"):
        keep_work(conn, posting["id"], found)
    return {**found, "failed": failed} if failed else found


def _posting_order(line: dict) -> int:
    """A line's place in the posting: its key's number (w1, w2, ...), the order work_lines gave it."""
    key = str(line.get("key") or "")
    return int(key[1:]) if key[1:].isdigit() else 10 ** 6


def lead(work: dict) -> dict | None:
    """The lead line and its topic (Fable, Nov 30, 2.2 rule 3): among the answered core lines, the one with the highest
    product of its core probability and its evidence strength, a tie to the posting's order; with none, the same among
    the answered supporting lines with the supporting probability. A line answered by `people` leads only when no other
    line is answered: tried are core lines not answered by people, supporting lines not answered by people, then core,
    then supporting. {key, text, label, rank, topic, score}, or None, no plan."""
    found = work.get("evidence") or {}
    lines = sorted(work.get("lines") or [], key=_posting_order)
    for label, people in ((CORE, False), (SUPPORTING, False), (CORE, True), (SUPPORTING, True)):
        best, score = None, -1.0
        for line in lines:
            got = found.get(line["key"]) or {}
            if line.get("label") != label or not got.get("answered") or (got.get("topic") == PEOPLE) != people:
                continue
            prob = float((line.get("probabilities") or {}).get(label, line.get("p") or 0.0))
            here = prob * float(got.get("strength", got.get("p") or 0.0))
            if here > score:                         # strictly higher: a tie stays with the earlier line
                best, score = line, here
        if best is not None:
            got = found[best["key"]]
            return {"key": best["key"], "text": best["text"], "label": label, "rank": best.get("rank"),
                    "topic": got["topic"], "score": round(score, 4)}
    return None


# ------------------------------------------------------------------------- the company's field (Fable 4.2)

def domain_text(sections: dict | None, notes: list[dict] | None) -> str:
    """jev_domain's `about_company`: the About the company section cut to 1,500 characters, with the `says` lines of the
    company's product notes under it; "" when there is neither."""
    about = cut(jev_gate.clean((sections or {}).get("about_company")), DOMAIN_ABOUT_COMPANY)
    says = _lines(n.get("says") for n in notes or [] if n.get("kind") == "product" and n.get("says"))
    return "\n".join(t for t in (about, says) if t)


def domain_current(stored: dict | None) -> bool:
    """Whether a stored domain read is of today's jev_domain.md."""
    return bool(stored) and stored.get("prompt_hash") == llm.prompt_hash(llm.load(DOMAIN)[0])


def domain(conn: sqlite3.Connection, job_id: int | None, posting: dict, notes: list[dict] | None, *,
           company: str | None = None, store: bool = True) -> dict:
    """Whether the company works in a field the user has worked in (Fable 4.2): one llm.decide call of jev_domain.md over its
    About the company section and its product notes, kept on the posting's work while the prompt is today's. A field at
    0.70 or above is the company's, mapped to the user's topic by DOMAIN_TOPIC; under it, `none`. {option, topic, p,
    probabilities, llm_call_id, prompt_hash}. With nothing to read, no call: `none`, by "no source". A failed call
    decides nothing: `none`, with its error, kept nowhere."""
    work = posting.get("work") or {}
    if domain_current(work.get("domain")):
        return work["domain"]
    text = domain_text(posting.get("sections"), notes)
    if not text:
        return {"option": NONE, "topic": None, "p": None, "by": "no source"}
    try:
        got = llm.decide(DOMAIN, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                         state={"company": jev_gate.clean(company), "about_company": text}, questions={"domain": {}})
    except FAILED as e:
        return {"option": NONE, "topic": None, "p": None, "error": f"{type(e).__name__}: {e}"}
    probs = got.answers["domain"]["probabilities"]
    fields = [o for o in probs if o != NONE]
    top = max(fields, key=lambda o: float(probs[o])) if fields else NONE
    chosen = top if top != NONE and float(probs[top]) >= DOMAIN_AT else NONE
    found = {"option": chosen, "topic": DOMAIN_TOPIC.get(chosen), "p": float(probs.get(chosen, 0.0)),
             "probabilities": probs, "llm_call_id": got.llm_call_id, "prompt_hash": got.prompt_hash}
    if store and posting.get("id") is not None:
        fresh = db.get(conn, "posting", posting["id"])["work"] or {}
        keep_work(conn, posting["id"], {**fresh, "domain": found})
    return found


# ------------------------------------------------------------------------- the role's work's regression set (Fable 6.1)

WORK_REGRESSIONS = {"work": FIXTURES / "work_regression.yaml", "evidence": FIXTURES / "evidence_regression.yaml",
                    "domain": FIXTURES / "domain_regression.yaml"}
LEAD_BAR = 14                                        # the lead line and its topic right on 14 of the 16 rows (6.1)
EVIDENCE_BAR = 23                                    # evidence rows met, every none row among them (Fable, Nov 30, 3)
WORK_POSTING_KEYS = {"id", "posting_id", "company", "title", "question", "sections", "notes", "text"}


def load_work_regression() -> dict:
    """The three files of the role's work's regression set: {postings, work, evidence, domain}, the postings from
    work_regression.yaml, each file's rows."""
    files = {name: llm.load_yaml(path.read_text(encoding="utf-8")) or {} for name, path in WORK_REGRESSIONS.items()}
    return {"postings": list(files["work"].get("postings") or []),
            **{name: list(data.get("rows") or []) for name, data in files.items()}}


def norm_line(text: str | None) -> str:
    """A line as a row names its start: curly quotes straight, spacing collapsed, case folded."""
    return " ".join((text or "").replace("’", "'").replace("‘", "'").split()).casefold()


def row_line(lines: list[dict], begins: str) -> dict | None:
    """The first line that begins with a row's words."""
    want = norm_line(begins)
    return next((line for line in lines if norm_line(line["text"]).startswith(want)), None)


def removed(prompt: str, ids: set[str], name) -> bool:
    """Whether a regression row's topic or interest is one the user removed from the user's file that the Jev prompt still names as
    an option: it counts as the user's until Fable rewrites the set and the prompt (the user's review of Dec 14)."""
    return isinstance(name, str) and name not in ids and option(name) in options(prompt)


def expected_topics(row: dict, on_ids: set[str]) -> list[str]:
    """A row's topics, any of which meets it: `topic`'s, each that is off replaced by its `when_off` topic (the table's
    brackets: a topic expected only once the user's file has it on)."""
    when_off = row.get("when_off") or {}
    return [t if t in on_ids or t not in when_off else when_off[t] for t in row.get("topic") or []]


def work_regression_problems(data: dict, topics: list[dict]) -> list[str]:
    """Every way the set breaks its shape, one line each; [] when sound: each posting an id (unique), its sections and
    only its keys; each row a posting of the file; a work row a `lead` that begins one of the posting's lines, or
    `company: true`, and its lead topic; an evidence row a `topic` list of the user's topics, and a `line` the posting's lines
    hold or `second: true`; a topic in `when_off` stands for one that is off; a domain row an option of jev_domain.md.
    A work row's `also` is a list of {lead, topic}, each lead beginning one of the posting's lines; an evidence row may
    hold `none: true` in place of `topic` (Fable, Nov 30, 2.2 rule 6). A topic the user removed from the user's file that
    jev_topic.md still names counts as the user's until Fable rewrites the set and the prompt, and is read as off (the user's review
    of Dec 14): its `when_off` topic is the one expected."""
    out, postings = [], {}
    ids = {t["id"] for t in topics}
    ids |= {t for r in [*data["work"], *data["evidence"]] if isinstance(r, dict)
            for t in [*(r.get("topic") or []), *(r.get("when_off") or {})] if removed(TOPIC, ids, t)}
    domains = set(options(DOMAIN))
    for p in data["postings"]:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not isinstance(p.get("sections"), dict):
            out.append(f"a posting {p!r:.60} has no id or no sections")
            continue
        if p["id"] in postings:
            out.append(f"posting {p['id']!r} is listed twice")
        out += [f"posting {p['id']!r}: unknown key {k!r}" for k in p if k not in WORK_POSTING_KEYS]
        postings[p["id"]] = p
    for name, keys in (("work", {"posting", "lead", "company", "topic", "when_off", "also", "note"}),
                       ("evidence", {"posting", "line", "topic", "when_off", "second", "none", "note"}),
                       ("domain", {"posting", "domain", "note"})):
        if not data[name]:
            out.append(f"{WORK_REGRESSIONS[name].name} holds no rows")
        for r in data[name]:
            if not isinstance(r, dict) or r.get("posting") not in postings:
                out.append(f"{name} row {r!r:.60}: no posting of the file")
                continue
            said = f"{name} row {r['posting']}"
            out += [f"{said}: unknown key {k!r}" for k in r if k not in keys]
            lines = work_lines(postings[r["posting"]]["sections"])
            if name == "work" and (bool(r.get("lead")) == bool(r.get("company"))):
                out.append(f"{said}: a lead line or company: true")
            elif name == "work" and r.get("lead") and row_line(lines, r["lead"]) is None:
                out.append(f"{said}: no line begins {r['lead']!r}")
            if name == "work" and "also" in r:
                also = r["also"]
                if not isinstance(also, list) or not also or not all(
                        isinstance(x, dict) and set(x) == {"lead", "topic"} and isinstance(x["topic"], list)
                        and x["topic"] and all(t in ids for t in x["topic"]) for x in also):
                    out.append(f"{said}: also is a list of {{lead, topic}}, each topic a list of his topics")
                else:
                    out += [f"{said}: no line begins {x['lead']!r}" for x in also
                            if row_line(lines, str(x["lead"])) is None]
            if name == "evidence" and "none" in r:
                if r["none"] is not True or "topic" in r or "when_off" in r or r.get("second"):
                    out.append(f"{said}: none: true stands in place of topic, on a line")
            elif name in ("work", "evidence"):
                named = list(r.get("topic") or []) + list((r.get("when_off") or {}).values())
                if not r.get("topic") or any(t not in ids for t in named):
                    out.append(f"{said}: topic is a list of his topics")
                if r.get("line") and row_line(lines, r["line"]) is None:
                    out.append(f"{said}: no line begins {r['line']!r}")
            if name == "evidence" and bool(r.get("line")) == bool(r.get("second")):
                out.append(f"{said}: a line or second: true")
            if name == "domain" and r.get("domain") not in domains:
                out.append(f"{said}: {r.get('domain')!r} is no option of {DOMAIN}.md")
    return out


def check_work_rows(data: dict, reads: dict, topics: list[dict]) -> dict:
    """The run's reads against the set (Fable 6.1): each posting's lead line and its topic (a company question's row
    met by its topic alone, on any answered line), each evidence row, each domain row; the bar, the lead and its topic
    right on 14 of 16, 23 evidence rows met with every none row among them, and no domain named where there is none.
    A work row is met by its `lead` or by any of its `also` lines, each with its own topics; a `none: true` evidence row
    is met when its line is unanswered. Each missed evidence row says whether the topic read is the whole project of a
    part it expected (`whole_for_part`), counted beside the bar and no part of it (Fable, Nov 30, 2.2 rule 6). `reads`
    is {posting id: {work, domain, row_evidence}}: `row_evidence`, the lines a row names that the eight did not hold,
    read for the evidence rows only, never the lead."""
    on_ids = {t["id"] for t in topics if on(t)}
    parts = project_parts(topics)
    rows, ev_rows, dom_rows = [], [], []
    for r in data["work"]:
        got = reads.get(r["posting"])
        if got is None:
            continue
        work = got["work"]
        found = lead(work)
        lead_topics = expected_topics(r, on_ids)
        answered = {k: v["topic"] for k, v in (work.get("evidence") or {}).items() if v.get("answered")}
        if r.get("company"):
            line_ok, topic_ok = True, bool(set(answered.values()) & set(lead_topics))
        else:
            answers = [(r["lead"], lead_topics)] + [
                (x["lead"], expected_topics({"topic": x["topic"], "when_off": r.get("when_off")}, on_ids))
                for x in r.get("also") or []]
            begun = [want for begins, want in answers
                     if found is not None and norm_line(found["text"]).startswith(norm_line(begins))]
            line_ok = bool(begun)
            topic_ok = any(found["topic"] in want for want in begun)
        rows.append({"posting": r["posting"], "lead": r.get("lead") or "a company question",
                     "expected_topics": lead_topics, "also": [x["lead"] for x in r.get("also") or []],
                     "read": found, "line_met": line_ok, "topic_met": topic_ok, "met": line_ok and topic_ok})
    for r in data["evidence"]:
        got = reads.get(r["posting"])
        if got is None:
            continue
        work, want = got["work"], expected_topics(r, on_ids)
        ev = {**(got.get("row_evidence") or {}), **(work.get("evidence") or {})}
        if r.get("second"):
            top = lead(work)
            took = {v["topic"] for k, v in ev.items() if v.get("answered") and (top is None or k != top["key"])}
            ev_rows.append({"posting": r["posting"], "row": "second", "expected": want, "read": sorted(took),
                            "met": bool(took & set(want))})
            continue
        if not r.get("line"):
            continue
        line = row_line(work.get("lines") or [], r["line"])
        e = ev.get(line["key"]) if line else None
        if r.get("none"):
            met = bool(e) and not e.get("answered")
        else:
            met = bool(e and e.get("answered") and e["topic"] in want)
        whole = bool(not met and e and e.get("answered") and any(t in parts.get(e["topic"], ()) for t in want))
        ev_rows.append({"posting": r["posting"], "row": r["line"], "expected": [NONE] if r.get("none") else want,
                        "none": bool(r.get("none")),
                        "read": None if e is None else {k: e.get(k) for k in ("topic", "best", "p", "strength", "none",
                                                                              "answered")},
                        "label": line.get("label") if line else None, "met": met, "whole_for_part": whole})
    for r in data["domain"]:
        got = reads.get(r["posting"])
        if got is None:
            continue
        d = got["domain"]
        dom_rows.append({"posting": r["posting"], "expected": r["domain"], "read": d.get("option"), "p": d.get("p"),
                         "met": d.get("option") == r["domain"]})
    leads = sum(1 for r in rows if r["met"])
    evidence_met = sum(1 for r in ev_rows if r["met"])
    none_rows = [r for r in ev_rows if r.get("none")]
    named_wrongly = sum(1 for r in dom_rows if r["expected"] == NONE and r["read"] != NONE)
    return {"lead": rows, "evidence": ev_rows, "domain": dom_rows, "leads_met": leads, "of": len(rows),
            "evidence_met": evidence_met, "evidence_of": len(ev_rows),
            "none_met": sum(1 for r in none_rows if r["met"]), "none_of": len(none_rows),
            "whole_for_part": sum(1 for r in ev_rows if r.get("whole_for_part")),
            "domains_named_wrongly": named_wrongly,
            "bar": {"lead": leads >= LEAD_BAR and len(rows) >= LEAD_BAR,
                    "evidence": evidence_met >= EVIDENCE_BAR and all(r["met"] for r in none_rows),
                    "domain": named_wrongly == 0}}


# ------------------------------------------------------------------------- the letter's plan (issue 743; Fable, Nov 29, 4.3)

LETTER_PLANS = ("off", "report", "on")               # policy.letter_plan: absent is off (Fable 4.10, Knobs)
CLAIM_PLACES = ("second", "last")                    # policy.letter_claim_place: absent is second (Fable 4.3, step 9)
INTEREST_TRIES = 3                                   # the interests jev_interest.md ranks first, tried against the lead line
INTEREST_WORK, CLOSING_WORK = "interest_meets_work", "closing_meets_work"   # jev_answerable.md's two allow blocks
JOBIGENT, RESEARCH, NORTHWIND = "jobigent", "research", "northwind"            # a topic's family, from its projects
JOBIGENT_PROJECT = "job-agent"                       # a topic that tells Jobigent holds it
RESEARCH_KINDS = ("research", "degree")              # the kinds of claims.yaml's roles that hold papers and a thesis
BACKGROUND_TOPIC = "northwind"                         # the background line's topic (4.3, step 5)
CLAIMS_PATH = db.ROOT / "config" / "claims.yaml"
NO_LINES, WORK_FAILED, NO_ANSWERED = "no_lines", "work_failed", "no_answered_line"   # why a letter has no plan


def letter_plan_mode(pol: dict | None = None) -> str:
    """policy.letter_plan: off, no plan; report, the plan made and stored on the draft and the letter written as today;
    on, the writer follows it (wording p of tailor_answer.md, its checks and the draft reader's five blocks, issue 744).
    Absent is off (Fable 4.10)."""
    pol = llm.policy() if pol is None else pol
    return pol.get("letter_plan", "off")


def claim_place(pol: dict | None = None) -> str:
    """policy.letter_claim_place: second, the claim after the opening, or last, as in the user's own letters; absent is
    second (Fable 4.3, step 9)."""
    pol = llm.policy() if pol is None else pol
    return pol.get("letter_claim_place", "second")


def letter_policy_errors(pol: dict) -> list[str]:
    """policy.letter_plan's and policy.letter_claim_place's errors in the start check's words (§7); the type is
    knob_errors'."""
    out = []
    for key, allowed in (("letter_plan", LETTER_PLANS), ("letter_claim_place", CLAIM_PLACES)):
        value = pol.get(key)
        if isinstance(value, str) and value not in allowed:
            out.append(f"{key} ({value!r}, not one of {', '.join(allowed)})")
    return out


def project_employers(path=None) -> dict:
    """Each project of the ledger, config/claims.yaml, by its employer: what tells a paper or the thesis from Northwind."""
    data = llm.load_yaml((path or CLAIMS_PATH).read_text(encoding="utf-8")) or {}
    projects = data.get("projects") or {}
    items = projects.items() if isinstance(projects, dict) else ((p.get("id"), p) for p in projects)
    return {pid: (p or {}).get("employer") for pid, p in items}


def research_employers(path=None) -> frozenset[str]:
    """The employers of the ledger's roles of kind research or degree (RESEARCH_KINDS), each with its short form in
    meta.employer_short, as projects name it: whose projects are papers or a thesis (issue 2573)."""
    data = llm.load_yaml((path or CLAIMS_PATH).read_text(encoding="utf-8")) or {}
    short = employer_short(data)
    held = [r["employer"] for r in data.get("roles") or [] if r.get("kind") in RESEARCH_KINDS]
    return frozenset(held) | {short[e] for e in held if e in short}


def family(topic: dict, employers: dict, research: frozenset[str]) -> str:
    """A topic's family (Fable 4.3), from its projects: Jobigent when they hold job-agent, research when every one is a
    paper or the user's thesis (an employer of `research`, research_employers'), Northwind otherwise."""
    projects = list(topic.get("projects") or [])
    if JOBIGENT_PROJECT in projects:
        return JOBIGENT
    if projects and all(employers.get(p) in research for p in projects):
        return RESEARCH
    return NORTHWIND


def _answered(work: dict) -> list[dict]:
    """The answered lines in rank order, each {key, text, section, label, rank, topic, p}."""
    found = work.get("evidence") or {}
    out = []
    for line in sorted(work.get("lines") or [], key=lambda line: line.get("rank") or 0):
        got = found.get(line["key"]) or {}
        if line.get("label") in (CORE, SUPPORTING) and got.get("answered") and got.get("topic"):
            out.append({"key": line["key"], "text": line["text"], "section": line.get("section"),
                        "label": line["label"], "rank": line.get("rank"), "topic": got["topic"], "p": got.get("p")})
    return out


def letter_plan(work: dict, topics: list[dict], *, domain_read: dict | None = None, claim: str = "second",
                early_career: bool = False, employers: dict | None = None,
                research: frozenset[str] | None = None) -> dict:
    """The letter's plan in Python over the stored reads (Fable 4.3, steps 1 to 6 and 9; never a model's choice):
    the lead line and its topic (`lead`); the second line, of another family where one is answered, never the lead's
    topic nor a whole project and one of its parts beside each other (Fable, Nov 30, 2.2 rule 4), and one Jobigent topic
    at most unless no line is answered by anything else; the background line, northwind, when neither
    topic is a Northwind one; the domain line, the field's topic unless it is the lead's or the second's; the claim's
    place. The interest and the closing (steps 7 and 8) are Jev's reads, added by `plan_for_letter`. With no answered
    line, no plan: {state: none, reason, mark}."""
    employers = project_employers() if employers is None else employers
    research = research_employers() if research is None else research
    by_id = {t["id"]: t for t in topics}
    fam = lambda tid: family(by_id.get(tid) or {"id": tid}, employers, research)   # noqa: E731
    if not work.get("work"):
        reason = NO_LINES if not work.get("lines") or work.get("reason") == NO_WORK_LINES else WORK_FAILED
        return {"state": NONE, "reason": reason, "mark": NO_MATCH, "error": work.get("error"), "claim": claim}
    answered = _answered(work)
    first = lead(work)
    if first is None:
        return {"state": NONE, "reason": NO_ANSWERED, "mark": NO_MATCH, "claim": claim}
    head = next(a for a in answered if a["key"] == first["key"])
    parts = project_parts(topics)
    whole_and_part = lambda x, y: x in parts.get(y, ()) or y in parts.get(x, ())   # noqa: E731
    rest = [a for a in answered if a["key"] != head["key"] and a["topic"] != head["topic"]
            and not whole_and_part(a["topic"], head["topic"])]   # never a whole project and its part (Fable, Nov 30)
    others = [a for a in answered if fam(a["topic"]) != JOBIGENT]
    if fam(head["topic"]) == JOBIGENT and others:    # step 4: one Jobigent topic, unless nothing else answers a line
        rest = [a for a in rest if fam(a["topic"]) != JOBIGENT]
    second = next((a for a in rest if fam(a["topic"]) != fam(head["topic"])), None) or (rest[0] if rest else None)
    told = {head["topic"], *([second["topic"]] if second else [])}
    on_ids = {t["id"] for t in topics if topic_on(t, early_career)}
    background = BACKGROUND_TOPIC if BACKGROUND_TOPIC in on_ids and not any(fam(t) == NORTHWIND for t in told) else None
    d = domain_read or {}
    field = None
    if d.get("option") not in (None, NONE) and d.get("topic") in on_ids and d["topic"] not in told:
        field = {"field": d["option"], "topic": d["topic"], "p": d.get("p")}
    return {"state": "planned", "reason": None, "mark": None,
            "lead": head, "lead_topic": head["topic"], "second": second,
            "second_topic": second["topic"] if second else None, "background": background, "domain": field,
            "families": {t: fam(t) for t in sorted(told)}, "interest": None, "closing": None, "claim": claim}


def interest_for(a: _Asker, reader: Reader, line: dict, interests: list[dict]) -> dict:
    """The letter's interest (Fable 4.2 and 4.3, step 7): jev_interest.md asked once with `text` the lead line alone,
    every interest that is on its candidate; the first three it ranks (ties in the user's file's order) asked
    interest_meets_work one at a time, the lead line beside each, and the first that passes at the block's 0.70 is the
    interest. {interest (None for none), ranked, tried: [[id, p]], error}. A failed call decides nothing: none."""
    cands = interest_candidates(None, interests)
    by_id = {i["id"]: i for i in interests}
    out = {"interest": None, "ranked": [], "tried": [], "error": None}
    if not cands:
        return out
    try:
        got = llm.decide(INTEREST, conn=reader.conn, job_id=reader.job_id, model=llm.JEV_MODEL,
                         state={"title": reader.title, "section": line.get("section") or "responsibilities",
                                "text": cut(jev_gate.clean(line["text"]), WORK_LINE_CUT)}, questions={"interest": {}})
        reader.calls.append(got.llm_call_id)
        probs = got.answers["interest"]["probabilities"]
        ranked = sorted(cands, key=lambda c: (-float(probs.get(option(c), 0.0)), cands.index(c)))
        out["ranked"] = [[c, round(float(probs.get(option(c), 0.0)), 4)] for c in ranked[:INTEREST_TRIES]]
        for c in ranked[:INTEREST_TRIES]:
            state = {"company": getattr(reader, "company", ""), "title": reader.title, "interests": _lines([by_id[c].get("text")]),
                     "line": cut(jev_gate.clean(line["text"]), WORK_LINE_CUT)}
            p = a.ask(state, [INTEREST_WORK])[INTEREST_WORK]
            out["tried"].append([c, p])
            if a.yes({INTEREST_WORK: p}, INTEREST_WORK):
                out["interest"] = c
                break
    except FAILED as e:
        out.update(interest=None, error=f"{type(e).__name__}: {e}")
    return out


def topic_option_text(topic_id: str) -> str:
    """A topic's option in jev_topic.md, its criteria: what closing_meets_work's `work` reads."""
    return llm.decision_parts(TOPIC)[2].get(option(topic_id), "")


def closing_for(a: _Asker, plan: dict, closings: list[dict]) -> dict:
    """The letter's closing (Fable 4.2 and 4.3, step 8): each of the user's closings in CLOSING_ORDER asked
    closing_meets_work with {closing, work, line}, the closing's text, the lead topic's option of jev_topic.md and
    the lead line; the first that passes at the block's 0.70 is the closing. {closing (None for none), read: {id: p},
    error}. A failed call decides nothing: none."""
    by_id = {c["id"]: c for c in closings or []}
    out = {"closing": None, "read": {}, "error": None}
    work = topic_option_text(plan["lead_topic"])
    try:
        for cid in CLOSING_ORDER:
            if cid not in by_id:
                continue
            state = {"closing": jev_gate.clean(by_id[cid].get("text")), "work": jev_gate.clean(work),
                     "line": cut(jev_gate.clean(plan["lead"]["text"]), WORK_LINE_CUT)}
            p = a.ask(state, [CLOSING_WORK])[CLOSING_WORK]
            out["read"][cid] = p
            if a.yes({CLOSING_WORK: p}, CLOSING_WORK):
                out["closing"] = cid
                break
    except FAILED as e:
        out.update(closing=None, error=f"{type(e).__name__}: {e}")
    return out


def plan_for_letter(conn: sqlite3.Connection, job_id: int | None, posting: dict, mat: dict, *, notes=None,
                    company: str | None = None, early_career: bool = False, claim: str = "second",
                    employers: dict | None = None, research: frozenset[str] | None = None) -> dict:
    """A cover letter's whole plan (Fable 4.3): the role's work read or reused (read_work, read_evidence, domain, each
    kept on posting.work), then letter_plan, then the interest and the closing for the lead. `posting` holds id, title,
    sections and work; `mat` the user's {topics, interests, closings}. Returns the plan with `interest_read`,
    `closing_read` and `llm_call_ids`; a plan of state none makes no interest, closing or domain call. A refused budget
    is the job's."""
    work = read_work(conn, job_id, posting)
    if work.get("work"):
        work = read_evidence(conn, job_id, posting, work, mat["topics"], early_career=early_career)
    if work.get("work") and lead(work) is not None:
        d = domain(conn, job_id, {**posting, "work": work}, notes, company=company)
    else:
        d = None
    plan = letter_plan(work, mat["topics"], domain_read=d, claim=claim, early_career=early_career,
                       employers=employers, research=research)
    plan["failed"] = dict(work.get("failed") or {})
    if plan["state"] != "planned":
        return plan
    reader = Reader(conn, job_id, title=posting.get("title"), sections=posting.get("sections"))
    reader.company = jev_gate.clean(company)
    a = _Asker(conn, job_id)
    got = interest_for(a, reader, plan["lead"], mat["interests"])
    plan["interest"], plan["interest_read"] = got["interest"], got
    shut = closing_for(a, plan, mat.get("closings") or [])
    plan["closing"], plan["closing_read"] = shut["closing"], shut
    plan["llm_call_ids"] = reader.calls + a.calls
    return plan


# ------------------------------------------------------------------------- the why answers' lead (Fable 4.5; issue 745)

WHY_LEAD_KINDS = ("working_there", "why_role")       # the kinds that take a lead line from the letter's plan (Fable 4.5)


def why_line(lp: dict | None, has_letter: bool) -> dict | None:
    """The line of the role's work a working_there or why_role answer opens on (Fable 4.5, step 3): the letter's plan's
    lead line and its topic, or, when the form has a cover letter too, its second line and topic, so the two tell
    different stories. {key, text, section, rank, topic, of: lead or second}, or None: no plan, or a letter on the form
    and no second line (the answer is then chosen as before)."""
    if not lp or lp.get("state") != "planned":
        return None
    of = "second" if has_letter else "lead"
    line = lp.get(of)
    if not line:
        return None
    return {"key": line["key"], "text": line["text"], "section": line.get("section"), "rank": line.get("rank"),
            "topic": lp.get(f"{of}_topic"), "of": of}


# ------------------------------------------------------------------------- the plan's regression sets (Fable 4.10, 6.1)

PLAN_REGRESSIONS = {"interest": FIXTURES / "interest_work_regression.yaml",
                    "closing": FIXTURES / "closing_regression.yaml"}


def load_plan_regression() -> dict:
    """The interest's and the closing's regression rows, {interest: [...], closing: [...]}, each the file's rows."""
    return {name: list((llm.load_yaml(path.read_text(encoding="utf-8")) or {}).get("rows") or [])
            for name, path in PLAN_REGRESSIONS.items()}


def plan_regression_problems(data: dict, postings: dict, mat: dict) -> list[str]:
    """Every way the two sets break their shape, one line each; [] when sound: each row a posting of
    work_regression.yaml (`postings`, by id) whose lines hold one that begins the row's `line`; an interest row an
    interest of the user's file or none; a closing row a topic of the user's file (its `when_off` one too) and a closing of
    CLOSING_ORDER or none. An interest or a topic the user removed that the Jev prompt still names counts as the user's file's
    until Fable rewrites the set (the user's review of Dec 14)."""
    out = []
    interests = {i["id"] for i in mat["interests"]}
    topic_ids = {t["id"] for t in mat["topics"]}
    rows = [r for name in ("interest", "closing") for r in data[name] if isinstance(r, dict)]
    interests |= {r.get("interest") for r in rows if removed(INTEREST, interests, r.get("interest"))}   # Dec 14
    topic_ids |= {t for r in rows for t in [r.get("topic"), *(r.get("when_off") or {}).values()]
                  if removed(TOPIC, topic_ids, t)}
    for name, keys in (("interest", {"posting", "line", "interest", "note"}),
                       ("closing", {"posting", "line", "topic", "when_off", "closing", "note"})):
        if not data[name]:
            out.append(f"{PLAN_REGRESSIONS[name].name} holds no rows")
        for r in data[name]:
            if not isinstance(r, dict) or r.get("posting") not in postings:
                out.append(f"{name} row {r!r:.60}: no posting of the file")
                continue
            said = f"{name} row {r['posting']}"
            out += [f"{said}: unknown key {k!r}" for k in r if k not in keys]
            if row_line(work_lines(postings[r["posting"]].get("sections")), r.get("line") or "") is None:
                out.append(f"{said}: no line begins {r.get('line')!r}")
            if name == "interest" and r.get("interest") not in interests | {NONE}:
                out.append(f"{said}: {r.get('interest')!r} is no interest of his file")
            if name == "closing":
                named = [r.get("topic"), *(r.get("when_off") or {}).values()]
                if any(t not in topic_ids for t in named):
                    out.append(f"{said}: topic is a topic of his file")
                if r.get("closing") not in (*CLOSING_ORDER, NONE):
                    out.append(f"{said}: {r.get('closing')!r} is no closing of {', '.join(CLOSING_ORDER)} or none")
    return out


# ------------------------------------------------------------------------- the form read (issue 971)
#
# §2.6, The form questions: the form read and wording m (issue 971; Fable's CHANGES of Dec 6, sections 1 and 2.1, and
# form_read.md, used as given). Under policy.answer_writer
# mindset, one llm.call a form reads the job once and plans every written question routed job that is not
# company_interest alone; the reply states findings, and Python checks it, ranking and picking nothing. A reply that fails
# a check, or does not parse, is asked once more through llm.call's `followup`, told what failed: two calls at most
# (rule 8), both on the tailor_answer job, so both count toward token_ceiling.tailor_answer. After the second, a failure of
# the reply as a whole leaves every planned question the user's (choice 2); a failure of some plans leaves only those the user's and keeps
# the rest (Fable's open question 9, taken at its recommended answer). The form read runs on letter_mindset's model and
# effort (choice 5: llm.RUNS_AS).

FORM_READ = "form_read"
FORM_READ_CALLS = 2                                  # rule 8: the read and one retry told what failed
PLACES = ("center", "regular", "side")
ABOUTS = ("work", "team")
CLOSINGS = ("closing", "wants_next", "none")         # choice 3: an interest never closes, so the schema has no place for one
STORY_KINDS = ("topic", "hard", "form", "jobigent", "text")
OWN_STORY_KINDS = ("form", "hard", "jobigent", "text")   # the user's own texts: all a question the gate did not pass may tell
GATE_PASSED, GATE_NOT = "passed", "not in his topics"
EARLY, NOT_EARLY = "early career", "not early career"
DOMAIN_WORDS = 4                                     # domain.words: one to four plain words
MENTIONS, SUMMARY_MENTIONS = 1, 2                    # a plan's mentions; two only where it asks experience_summary
FORM_READ_FOLLOWUP = ("The reply you gave to this request fails these checks:\n{problems}\nWrite the whole reply again, "
                      "in the shape given above, with each of them put right.")


class _Read(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True, serialize_by_alias=True)


class ReadPart(_Read):
    key: str
    part: str
    from_: str = Field(alias="from")
    place: str
    about: str


class ReadStory(_Read):
    id: str
    grounds: str = ""


class ReadMatch(_Read):
    part: str
    stories: list[ReadStory] = []
    best: str = ""


class ReadDomain(_Read):
    words: str = ""
    from_: str = Field("", alias="from")


class PlanOpening(_Read):
    id: str = "none"
    say: str = ""


class PlanStory(_Read):
    id: str = "none"
    point: str = ""
    why_this: str = ""
    adds: str = ""
    near: list[str] = []
    figure: str = ""


class ReadPlan(_Read):
    key: str
    wants: str = ""
    his: bool = False
    his_why: str = ""
    job_part: str = "none"
    opening: PlanOpening = PlanOpening()
    interest: str = "none"
    story: PlanStory = PlanStory()
    mention: list[str] = []
    closing: str = "none"


class FormReadReply(_Read):
    """form_read.md's reply (§3; Fable's CHANGES of Dec 6, 2.1): findings about the posting, the questions and the user's
    material, each with its grounds; no field asks for the model's own train of thought, and none is a score."""
    job: str
    kinds: list[str]
    parts: list[ReadPart]
    matches: list[ReadMatch] = []
    domain: ReadDomain = ReadDomain()
    plans: list[ReadPlan]


def _none(value) -> bool:
    return value in (None, "", NONE)


def _q(text) -> str:
    return '"' + " ".join(str(text or "").split()) + '"'


def form_topics(material: dict) -> list[dict]:
    """The topics the form read is sent (Fable 2.1): every topic that is on and does not rest on job-agent alone, an
    early career one too, marked, so the block stays cacheable; {level} below the mark says whether it may be used."""
    return [t for t in material.get("topics") or [] if on(t) and list(t.get("projects") or []) != [JOBIGENT_PROJECT]]


def opening_id(value: str) -> str:
    """An opening's id as section 1 names it, `opening:<id>`, from the plan's id with or without its prefix."""
    return value if _none(value) or value.startswith("opening:") else f"opening:{value}"


def form_read_fields(material: dict, texts: dict, *, company: str, title: str, level: str, posting: str, bullets: str,
                     letter: str, questions: str) -> dict:
    """form_read.md's fields, and nothing else (Fable 2.1): above the mark the user's openings, the user's two closings, the user's interests,
    the user's topics, the user's own texts and the ordinary list; below it the job, the printed bullets, the letter and the questions.
    Never the ledger, a topic that is off, a his_words line, candidate.md or a profile value."""
    from jobagent import mindset
    openings = "\n".join(f"- {k} (for: {e['for']}): {_q(e['text'])}" for k, e in texts.items() if e["kind"] == "opening")
    closings = "\n".join(f"- {k}: {_q(texts[k]['text'])}" for k in ("closing", "wants_next") if k in texts)
    topic_lines = []
    for t in form_topics(material):
        beats = t.get("beats") or {}
        lines = [f"- topic:{t['id']}", f"  name: {t.get('name') or t['id']}",
                 f"  proud: {t['proud'] if 'proud' in t else 'not ranked'}", f"  hard: {'true' if t.get('hard') else 'false'}"]
        if t.get("only_for") == "early_career":
            lines.append("  for an early-career job only")
        lines += [f"  {b}: {' '.join(str(beats[b]).split())}" for b in ("challenge", "how", "result") if beats.get(b)]
        lines.append(f"  figures: {', '.join(_q(g) for g in t.get('figures') or []) or 'none'}")
        topic_lines.append("\n".join(lines))
    groups: dict[str, list[str]] = {}
    for k, e in texts.items():
        if e["kind"] in ("opening", "closing", "wants_next"):
            continue
        line = f"- {k}: {_q(e['text'])}"
        if e["kind"] == "hard" and e.get("topic"):
            line += f" (the same story as topic:{e['topic']})"
        groups.setdefault(e["kind"], []).append(line)
    ordinary = "\n".join(f"- {' '.join(str(x).split())}" for x in (material.get("jobigent") or {}).get("ordinary") or [])
    return {"openings": openings or NONE, "closings": closings or NONE, "interests": mindset.interests_lines(material),
            "topics": "\n\n".join(topic_lines) or NONE, "texts": "\n\n".join("\n".join(g) for g in groups.values()) or NONE,
            "ordinary": ordinary or NONE, "company": company or "the company", "title": title or "", "level": level,
            "posting": posting or NONE, "bullets": bullets or NONE, "letter": letter or NONE, "questions": questions}


def form_question_lines(q: dict) -> str:
    """One question as the form read reads it (Fable 2.1): its key, label and help text in quotation marks, its length,
    the kinds it asks, the gate's answer, and the lines jev_question.md unlocked."""
    lines = [f"key: {q['key']}", f"question: {_q(q['label'])}"]
    if (q.get("description") or "").strip():
        lines.append(f"help: {_q(q['description'][:1500])}")
    lines += [f"length: {q['length']}", f"asks: {', '.join(q['kinds']) or 'nothing in particular'}",
              f"gate: {GATE_PASSED if q['gate_passed'] else GATE_NOT}"]
    if q.get("names"):
        lines.append("names: tools and models may be named")
    if q.get("team"):
        lines.append("team: the answer may say what teammates did")
    return "\n".join(lines)


def story_key(story_id: str, texts: dict) -> str:
    """The story a plan tells, as the across-the-form checks count it: a hard problem and the topic it names are one."""
    if story_id.startswith("hard:") and (texts.get(story_id) or {}).get("topic"):
        return f"topic:{texts[story_id]['topic']}"
    return story_id


def _story_ok(sid: str, texts: dict, topic_ids: set) -> bool:
    kind = sid.split(":", 1)[0]
    if kind == "topic":
        return sid[6:] in topic_ids
    return kind in OWN_STORY_KINDS and sid in texts and texts[sid]["kind"] == kind


def form_read_problems(reply: dict, *, questions: list[dict], material: dict, texts: dict, posting: str, early: bool,
                       bullet_ids: set, letter: dict | None = None, used: dict | None = None) -> tuple[list[str], dict]:
    """Python's checks of one form read (Fable 2.1, checks 1 to 12), each failure in plain words: (failures of the reply
    as a whole, {question key: its plan's failures}). It ranks and picks nothing. `questions` are those sent, each
    {key, kinds, gate_passed}; `letter` what the form's cover letter uses, {story, opening, closing}; `used`, the
    stories, openings and closings of drafts kept from before on this form, which count as used."""
    from jobagent import mindset
    general: list[str] = []
    by: dict[str, list[str]] = {}
    topics = {t["id"]: t for t in form_topics(material)}
    interests = {i["id"] for i in material.get("interests") or [] if on(i)}
    fors = {e["for"] for e in texts.values() if e["kind"] == "opening"}
    found = lambda q: mindset.quote_found(q, posting)   # noqa: E731
    # 1. the shape: one plan a question, in the form's order
    keys = [q["key"] for q in questions]
    got = [p["key"] for p in reply.get("plans") or []]
    if got != keys:
        general.append(f"plans are for {', '.join(got) or 'no question'}; there must be one a question, in this order: "
                       f"{', '.join(keys)}")
    if bad := [k for k in reply.get("kinds") or [] if k not in fors]:
        general.append(f"kinds holds {', '.join(bad)}, none of his openings' for words ({', '.join(sorted(fors))})")
    if not reply.get("kinds") or len(reply.get("kinds") or []) > 2:
        general.append("kinds holds one for word of his openings, or two")
    parts = {}
    for part in reply.get("parts") or []:
        fails = []
        if part["key"] in parts:
            general.append(f"two parts have the key {part['key']}")
        if part["place"] not in PLACES:
            fails.append(f"part {part['key']}'s place is {part['place']!r}, not one of {', '.join(PLACES)}")
        if part["about"] not in ABOUTS:
            fails.append(f"part {part['key']}'s about is {part['about']!r}, not one of {', '.join(ABOUTS)}")
        if not (part.get("from") or "").strip() or not found(part["from"]):   # 3. every `from` stands in the posting
            fails.append(f"part {part['key']}'s from ({_q(part.get('from'))}) is not words of the posting as they stand")
        parts[part["key"]] = fails
    if not 3 <= len(parts) <= 5:
        general.append("parts holds three to five parts of the job")
    for m in reply.get("matches") or []:
        if m["part"] not in parts:
            general.append(f"a match is for the part {m['part']}, which parts doesn't hold")
        ids = [s["id"] for s in m.get("stories") or []]
        if len(ids) > 2:
            general.append(f"the match for {m['part']} holds {len(ids)} stories, more than two")
        for sid in ids:
            if not (sid.startswith(("topic:", "hard:")) and _story_ok(sid, texts, set(topics))):
                general.append(f"the match for {m['part']} names {sid}, no topic or hard problem of his")
        if m.get("best") and m["best"] not in ids:
            general.append(f"the match for {m['part']} has best {m['best']}, which is none of its stories")
    domain = reply.get("domain") or {}
    domain_fails = []
    if (domain.get("from") or "").strip() and not found(domain["from"]):
        domain_fails.append(f"domain's from ({_q(domain['from'])}) is not words of the posting as they stand")
    if len((domain.get("words") or "").split()) > DOMAIN_WORDS:
        domain_fails.append(f"domain's words ({_q(domain['words'])}) are more than {DOMAIN_WORDS} words")
    stories, openings, closings = {}, {}, {}
    if letter:
        for told in letter.get("stories") or ([letter["story"]] if letter.get("story") else []):
            stories.setdefault(story_key(told, texts), "the cover letter")   # its spine's telling and texts (issue 972)
        if letter.get("opening"):
            openings[letter["opening"]] = "the cover letter"
        if letter.get("closing"):
            closings[letter["closing"]] = "the cover letter"
    for where, u in (used or {}).items():
        for k in u.get("stories") or []:
            stories.setdefault(story_key(k, texts), where)
        for k in u.get("openings") or []:
            openings.setdefault(k, where)
        for k in u.get("closings") or []:
            closings.setdefault(k, where)
    asked = {q["key"]: q for q in questions}
    for plan in reply.get("plans") or []:
        q, f = asked.get(plan["key"]), []
        if q is None:
            continue
        story, opening = plan.get("story") or {}, plan.get("opening") or {}
        sid, oid = story.get("id") or NONE, opening_id(opening.get("id") or NONE)
        if plan.get("his"):                          # 7. a plan that is the user's plans nothing
            if not all(_none(x) for x in (plan.get("job_part"), oid, opening.get("say"), plan.get("interest"), sid,
                                          story.get("point"), story.get("why_this"), story.get("adds"),
                                          story.get("figure"))) or story.get("near") or plan.get("mention") \
                    or plan.get("closing") not in (NONE, "", None):
                f.append("a plan that is his has every other field empty")
            by[plan["key"]] = f
            continue
        if not _none(plan.get("job_part")):
            if plan["job_part"] not in parts:
                f.append(f"job_part {plan['job_part']} is no part's key")
            else:
                f += parts[plan["job_part"]]
        if not _none(oid):                           # 2. every id exists and is on; an opening only for a kind in kinds
            if oid not in texts or texts[oid]["kind"] != "opening":
                f.append(f"the opening {oid} is none of his openings")
            elif texts[oid]["for"] not in (reply.get("kinds") or []):
                f.append(f"the opening {oid} is for {texts[oid]['for']}, which kinds doesn't hold")
            elif oid in openings:                    # 6. no opening twice, the letter's counted
                f.append(f"the opening {oid} is used by {openings[oid]} already")
            else:
                openings[oid] = plan["key"]
        if not _none(plan.get("interest")) and plan["interest"] not in interests:
            f.append(f"the interest {plan['interest']} is none of his interests that are on")
        if _none(sid):
            f.append("a plan that is not his tells one story")
        elif not _story_ok(sid, texts, set(topics)):
            f.append(f"the story {sid} is none of his topics that are sent or his own texts")
        else:
            kind = sid.split(":", 1)[0]
            key = story_key(sid, texts)
            if key in stories:                       # 4 and 5. no story twice; never the cover letter's main story
                f.append(f"the story {sid} is told by {stories[key]} already" + (
                    "" if key == sid else f" ({key} is the same story)"))
            else:
                stories[key] = plan["key"]
            if not q["gate_passed"] and kind not in OWN_STORY_KINDS:   # 8. a question the gate did not pass
                f.append(f"its gate reads {GATE_NOT}, so its story is one of his own texts, or it is his")
            if kind == "topic" and topics[sid[6:]].get("only_for") == "early_career" and not early:   # 9
                f.append(f"the story {sid} is for an early-career job only, and this one is not")
            figure = (story.get("figure") or "").strip()
            if figure and (kind != "topic" or figure not in (topics[sid[6:]].get("figures") or [])):   # 10
                f.append(f"the figure {_q(figure)} is not one of {sid}'s figures" if kind == "topic"
                         else f"the story {sid} takes no figure")
            if kind == "topic" and not (story.get("point") or "").strip():
                f.append("its story has no point")
        if bad := [b for b in story.get("near") or [] if b not in bullet_ids]:
            f.append(f"near names {', '.join(bad)}, no printed bullet")
        closing = plan.get("closing")
        if closing not in CLOSINGS:                  # 11. one of three words: an interest never closes
            f.append(f"closing is {closing!r}, not one of {', '.join(CLOSINGS)}")
        elif closing != NONE:
            if closing in closings:                  # 6. no closing twice, the letter's counted
                f.append(f"the closing {closing} is used by {closings[closing]} already")
            else:
                closings[closing] = plan["key"]
            if closing == "closing":
                f += domain_fails
                if not (domain.get("words") or "").strip() and (domain.get("from") or "").strip():
                    f.append("it closes on his closing, and domain's words are empty though its from is not")
        mention = list(plan.get("mention") or [])
        most = SUMMARY_MENTIONS if "experience_summary" in q["kinds"] else MENTIONS   # 12
        if len(mention) > most:
            f.append(f"mention holds {len(mention)}, more than {most}")
        for m in mention:
            if m != "jobigent" and not (m.startswith("topic:") and m[6:] in topics):
                f.append(f"mention names {m}, neither a topic that is sent nor jobigent")
            elif m.startswith("topic:") and topics[m[6:]].get("only_for") == "early_career" and not early:
                f.append(f"mention names {m}, for an early-career job only, and this one is not")
            elif not q["gate_passed"] and m != "jobigent":
                f.append(f"its gate reads {GATE_NOT}, so it mentions no topic")
        by[plan["key"]] = f
    return list(dict.fromkeys(general)), {k: list(dict.fromkeys(v)) for k, v in by.items()}


def read_form(conn: sqlite3.Connection, job_id: int | None, fields: dict, check) -> dict:
    """The form read (Fable 2.1): one call, and once more told what failed, through llm.call's `followup` (rule 8: two
    calls at most). `check(reply)` is form_read_problems bound to this form. Returns {reply, model, prompt_hash,
    llm_call_ids, tries, problems, by_plan, first_problems, his_all}: `his_all` true when after the second call the reply
    as a whole failed or did not parse (choice 2); `by_plan` each failing plan's failures, those questions the user's. A failed
    call (network, refusal, budget) is raised: it is the job's failure, as today."""
    out = {"reply": None, "model": None, "prompt_hash": None, "llm_call_ids": [], "tries": 0, "problems": [],
           "by_plan": {}, "first_problems": [], "his_all": False}
    followup = None
    for _ in range(FORM_READ_CALLS):
        out["tries"] += 1
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        try:
            got = llm.call(FORM_READ, conn=conn, job_id=job_id, reply=FormReadReply, followup=followup,
                           openings=fields["openings"], closings=fields["closings"], interests=fields["interests"],
                           topics=fields["topics"], texts=fields["texts"], ordinary=fields["ordinary"],
                           company=fields["company"], title=fields["title"], level=fields["level"],
                           posting=fields["posting"], bullets=fields["bullets"], letter=fields["letter"],
                           questions=fields["questions"])
        except ValueError as e:                      # the reply holds no JSON, or not the schema (pydantic's is a ValueError)
            general, by = [f"the reply is not the shape asked for: {(str(e).splitlines() or [''])[0][:300]}"], {}
            out["llm_call_ids"] += [r[0] for r in conn.execute("SELECT id FROM llm_call WHERE id > ? AND prompt = ?",
                                                               (before, FORM_READ))]
            out["reply"] = None
        else:
            out.update(reply=got.fields, model=got.model, prompt_hash=got.prompt_hash)
            out["llm_call_ids"].append(got.llm_call_id)
            general, by = check(got.fields)
        failing = general + [f"plan {k}: {x}" for k, xs in by.items() for x in xs]
        if out["tries"] == 1:
            out["first_problems"] = failing
        out["problems"], out["by_plan"] = general, {k: v for k, v in by.items() if v}
        if not failing:
            return out
        followup = FORM_READ_FOLLOWUP.format(problems="\n".join(f"- {p}" for p in failing))
    out["his_all"] = bool(out["problems"]) or out["reply"] is None
    return out
