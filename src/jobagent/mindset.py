"""The mindset letter writer's two reads: the mindset and the judgment (issue 846, build 1 of Fable's design of Dec 2;
issue 897). Implements docs/architecture.md §2.6, The mindset writer.

What Python does for them, and nothing more: it prepares the posting's whole text (`posting_text`, cut only past
MAX_CHARS at a line end) and the ledger view (`ledger_view`, the roles and every page or answer project of
config/claims.yaml with the facts an application may use, less what the user's review of Dec 14 withdrew, issue 1271), renders what the judgment reads (`render_read`, `render`,
`topics_lines`, `interests_lines`), parses each reply against its schema, and keeps a run's replies (`read`, the record
a bench writes). It judges nothing a reply says: no check of a mindset's numbers, names or quotes is
here; Jev checks the plan against the ledger and marks it (`check`, with jev_plan_check.md), and Python checks the
mindset's quotes against the posting's whole text (`quote_found`, the prompt's rule 3; issue 957). It labels no
section, selects none and ranks nothing. It imports nothing from posting_sections.

Revision 2 (issue 972; Fable's CHANGES of Dec 6, section 3): the judgment reads the user's openings, the user's closing and the user's texts
on Jobigent (`own_fields`), and its plan names an opening, a domain and, on a point, one of the user's texts. The live letter
(tailor.mindset_letter, under policy.letter_writer mindset) holds the plan to section 3.2's checks (`plan_problems`),
asked once more told what failed, and renders it for letter_write.md (`plan_view`, `letter_sources`); `cli
bench-mindset` (bench.py) reads with no check, as before.

A reply that does not parse is asked once more, told the schema's error (`llm.call`'s `followup`), two calls at most
(rule 8); a second reply that does not parse ends the read as `not_parsed`. A failed call (a refusal, a reply cut at
max_tokens, the network, the budget) decides nothing and is not retried here.
"""

import datetime as dt
import hashlib
import re
import unicodedata
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from jobagent import jobs, llm, topics as topics_file
from jobagent.verify import ledger as lg
from jobagent.yamlio import load_yaml

ROOT = Path(__file__).resolve().parents[2]
CLAIMS = ROOT / "config" / "claims.yaml"
MINDSET_PROMPT = "letter_mindset"                    # the first read (design 3.1)
JUDGMENT_PROMPT = "letter_judgment"                  # the step back, the pick and the plan (design 3.2)
ONE_CALL_PROMPT = "letter_mindset_judgment"          # both in one reply, under policy.letter_reads one (design 3.6)
PROMPTS = (MINDSET_PROMPT, JUDGMENT_PROMPT, ONE_CALL_PROMPT)
READS = ("two", "one")                               # policy.letter_reads: absent is two (design 7.2)
MAX_CHARS = 16_000                                   # the posting's text is cut only past this, at a line end (design 2.1)
CALLS = 2                                            # rule 8: one retry, told what failed
VIEW_AUDIENCES = ("page", "answer")                  # the projects and facts the view holds; never hold, interview, founding
PICKS = ("first", "second")                          # the judgment's pick, as the bench reads it
NOT_PARSED = "not_parsed"                            # a reply that came back and was not the schema, twice
PLAN_FAILED = "plan_failed"                          # a judgment whose plan failed Python's checks, twice (revision 2)
ATTRIBUTION = re.compile(r"\s*\(the user[^)]*\)")    # "(<date>)" after a roles line: who said it, not what


# ---------------------------------------------------------------- the replies (design 3.1, 3.2, 3.6)

class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True, serialize_by_alias=True)


class ReadPart(_Reply):
    part: str
    heading: str
    from_: str = Field(alias="from")
    to: str


class Candidate(_Reply):
    project: str
    facts: list[str]
    how: str
    fit: str


class Note(_Reply):
    from_: str = Field(alias="from")
    asks: str
    place: str
    could_point_to: list[Candidate]
    best_here: str
    because: str
    job_so_far: str


class MindsetReply(_Reply):
    """letter_mindset.md's reply: the parts read and left, the notes in order, what the job is, what is still open."""
    read: list[ReadPart]
    not_read: list[str]
    company_does: str
    notes: list[Note]
    job: str
    unanswered: list[str]
    still_open: str


class Spine(_Reply):
    projects: list[str]
    about: str


class Support(_Reply):
    projects: list[str]
    answers: str
    size: str


class Leave(_Reply):
    what: str
    why: str


class Idea(_Reply):
    name: str
    spine: Spine
    opens_on: str
    why: str
    supports: list[Support]
    thread: str
    leaves_out: list[Leave]
    weak: str


class Pick(_Reply):
    idea: str
    why: str
    margin: str


class Point(_Reply):
    job_part: str = ""
    say: str = ""
    facts: list[str] = []
    text: str = ""                                   # one of the user's texts on Jobigent, said as it stands (revision 2)


class Rest(_Reply):
    say: str = ""
    facts: list[str] = []


class Paragraph(_Reply):
    part: str
    size: str = ""
    size_why: str = ""
    points: list[Point]
    rest: Rest = Rest()
    tell_from: str = ""
    figure: str = ""
    names: list[str] = []


class Domain(_Reply):
    words: str = ""
    from_: str = Field("", alias="from")


class Plan(_Reply):
    opening: str = ""                                # the id of the opening of the user's the letter starts with (revision 2)
    domain: Domain = Domain()                        # what fills the user's closing's slot, and where the posting says it
    paragraphs: list[Paragraph]
    close_on: str = ""                               # gone in revision 2; a default so the bench's old records load


class RolePoint(_Reply):
    say: str
    facts: list[str]


class RoleAnswer(_Reply):
    wants: str
    interest: str
    interest_why: str
    points: list[RolePoint]
    figure: str = ""
    names: list[str] = []


class JudgmentReply(_Reply):
    """letter_judgment.md's reply: two ideas, what should and should not lead, the pick, its plan and the role answer."""
    ideas: list[Idea]
    should_lead: str
    should_not_lead: list[Leave]
    pick: Pick
    plan: Plan
    role_answer: RoleAnswer


class OneCallReply(JudgmentReply, MindsetReply):   # pydantic takes the last base's fields first
    """letter_mindset_judgment.md's reply: every key of the mindset's, then every key of the judgment's."""


MINDSET_KEYS = tuple(MindsetReply.model_fields)
JUDGMENT_KEYS = tuple(JudgmentReply.model_fields)


# ---------------------------------------------------------------- stage 0: what Python prepares (design 2.1)

def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def posting_text(jd: str | None) -> dict:
    """The posting's text as stored, whole, {text, chars, cut, hash}: cut only when it runs past MAX_CHARS, back to the
    last line end before it (or at MAX_CHARS when there is none), and then `cut` true. No block, label or selection."""
    text = jd or ""
    cut = len(text) > MAX_CHARS
    if cut:
        head = text[:MAX_CHARS]
        end = head.rfind("\n")
        text = (head[:end] if end > 0 else head).rstrip()
    return {"text": text, "chars": len(text), "cut": cut, "hash": _hash(text)}


def load_ledger(path: str | Path = CLAIMS) -> dict:
    return load_yaml(Path(path).read_text(encoding="utf-8")) or {}


def _gone(ledger: dict) -> set:
    """The ids of the facts no longer in force: marked `superseded`, or named by another fact's `supersedes`."""
    marked = {f.get("id") for p in ledger.get("projects") or [] for f in p.get("facts") or [] if f.get("superseded")}
    return marked | set(lg.superseded(ledger))


def view_projects(ledger: dict, withdrawn: dict | None = None) -> dict:
    """{project id: the project with only the facts the view holds}, in the ledger's order: every project whose audience
    is page or answer, each with its facts of those audiences, as their audience in force, that are not superseded.
    Held, interview and founding facts are never there, nor what the user's review of Dec 14 withdrew (issue 1271):
    `withdrawn` {facts, projects} as topics.withdrawn gives it, config/topics.yaml's when None. A withdrawn fact is left
    out, and a withdrawn project, whose only telling the user deleted, is not in the view."""
    held = topics_file.file_withdrawn() if withdrawn is None else withdrawn
    gone, out = _gone(ledger) | set(held["facts"]), {}
    for p in ledger.get("projects") or []:
        if p.get("audience", "page") not in VIEW_AUDIENCES or p.get("id") in held["projects"]:
            continue
        facts = [f for f in p.get("facts") or [] if lg.fact_audience(f, p) in VIEW_AUDIENCES and f.get("id") not in gone]
        out[p["id"]] = {**p, "facts": facts}
    return out


def _fact_line(f: dict) -> str:
    extra = []
    if f.get("value"):
        extra.append(f'value "{f["value"]}"')
    if derived := lg.said_derived(f):
        extra.append(f"may also be said as: {derived}")
    tail = f" ({'; '.join(extra)})" if extra else ""
    return f"- {f['id']} ({f.get('kind', 'fact')}): {' '.join(str(f.get('text', '')).split())}{tail}"


def ledger_view(ledger: dict, withdrawn: dict | None = None) -> str:
    """The record both reading prompts open with, word for word the same (design 2.1): the roles (employer, period,
    product, progression; a role kept for interviews left out), then every project of the view with its id, name,
    employer, period, role, tech and facts, each fact by id and kind, a no_figures project marked. `withdrawn` as
    view_projects takes it (issue 1271)."""
    lines = ["### Where he worked", ""]
    for r in ledger.get("roles") or []:
        if r.get("audience") in ("hold", "interview"):
            continue
        line = f"- {r.get('employer')}, {r.get('period')}."
        if r.get("product"):                         # its attribution, "(<date>)", is no part of the product
            product = ATTRIBUTION.sub("", str(r["product"]))
            line += f" Product: {product}."
        lines.append(line)
        for step in r.get("progression") or []:
            note = f", {step['note']}" if step.get("note") else ""
            lines.append(f"  - {step.get('title')}, {step.get('period')}{note}")
    lines += ["", "### His projects"]
    for pid, p in view_projects(ledger, withdrawn).items():
        lines += ["", f"#### {pid}"]
        if p.get("name"):
            lines.append(f"name: {p['name']}")
        lines.append(f"where and when: {p.get('employer')}, {p.get('period')}")
        lines.append(f"role: {p.get('role', '')}")
        lines.append(f"tech: {', '.join(p.get('tech') or []) or 'none'}")
        if p.get("no_figures") is True:
            lines.append("no number may be said about this project")
        lines.append("facts:")
        lines += [_fact_line(f) for f in p["facts"]]
    return "\n".join(lines)


def ledger_hash(view: str) -> str:
    return _hash(view)


def jobigent_alone(topic: dict) -> bool:
    """Whether a topic rests on job-agent alone: Jobigent is told from the user's own texts, so the judgment is not sent it
    (revision 2, CHANGES 3.2)."""
    return list(topic.get("projects") or []) == [topics_file.JOBIGENT_PROJECT]


def topics_lines(material: dict) -> str:
    """One line a topic of config/topics.yaml that is on and does not rest on job-agent alone: its id, its name, the
    project ids it tells (design 3.2; revision 2)."""
    return "\n".join(f"- {t['id']}: {t['name']} (projects: {', '.join(t.get('projects') or [])})"
                     for t in material.get("topics") or [] if topics_file.on(t) and not jobigent_alone(t)) or "none"


def _said(text) -> str:
    return '"' + " ".join(str(text or "").split()) + '"'


def openings_lines(texts: dict) -> str:
    """The user's openings, one line each, `- <id> (for: <for>): "<text>"` (revision 2, as the form read gets them)."""
    return "\n".join(f"- {k} (for: {e['for']}): {_said(e['text'])}" for k, e in texts.items()
                     if e["kind"] == "opening") or "none"


def closing_line(texts: dict) -> str:
    """The user's closing's text, its slot and all (revision 2)."""
    return _said(texts["closing"]["text"]) if "closing" in texts else "none"


def jobigent_lines(material: dict, texts: dict) -> str:
    """What a letter may tell of Jobigent, in revision 2's order: the user's texts on why the user built it and the user's part, the user's proud
    points as notes, the user's line on Jev, what a letter may tell, the user's hard problems in the user's rank order, and the ordinary list."""
    j = material.get("jobigent") or {}
    if not j:
        return "none"
    flat = lambda x: " ".join(str(x).split())   # noqa: E731
    lines = [f"jobigent:{k} {_said(texts[f'jobigent:{k}']['text'])}" for k in ("why", "part") if f"jobigent:{k}" in texts]
    lines += ["What he is proud of, as notes:", *(f"- {flat(x)}" for x in (j.get("proud") or {}).get("points") or [])]
    if "jobigent:jev" in texts:
        lines.append(f"jobigent:jev {_said(texts['jobigent:jev']['text'])}")
    lines.append(f"What a letter may tell: {flat(j.get('letters') or 'nothing')}")
    lines.append("Hard problems, in his order:")
    lines += [f"- {k} {_said(e['text'])}" for k, e in texts.items() if e["kind"] == "hard"]
    lines.append("Ordinary, never what a paragraph is about:")
    lines += [f"- {flat(x)}" for x in j.get("ordinary") or []]
    return "\n".join(lines)


def interests_lines(material: dict) -> str:
    """One entry an interest of config/topics.yaml that is on: its id, the user's text, its suits line (design 3.2)."""
    return "\n".join(f"- {i['id']}: {' '.join(str(i['text']).split())}\n  suits: {i.get('suits', '')}"
                     for i in material.get("interests") or [] if topics_file.on(i)) or "none"


# ---------------------------------------------------------------- rendering the mindset for the judgment (design 3.2)

def render_read(reply: dict) -> str:
    """The mindset's `read` and `not_read` lists as text: the judgment's {read}."""
    lines = ["Read:"]
    for r in reply.get("read") or []:
        lines.append(f'- {r["part"]}, heading "{r["heading"]}": from "{r["from"]}" to "{r["to"]}"')
    lines.append("Left: " + ("; ".join(reply.get("not_read") or []) or "nothing"))
    return "\n".join(lines)


def render(reply: dict) -> str:
    """The rest of the mindset's reply as text: the judgment's {mindset}. Python counts nothing in it."""
    lines = [f"What the company does: {reply.get('company_does') or 'not said'}", ""]
    for n, note in enumerate(reply.get("notes") or [], 1):
        lines.append(f'Note {n}, from "{note["from"]}"')
        lines.append(f"  asks: {note['asks']}")
        lines.append(f"  place: {note['place']}")
        if note.get("could_point_to"):
            lines.append("  could point to:")
            for c in note["could_point_to"]:
                lines.append(f"    - {c['project']} ({', '.join(c['facts'])}; {c['fit']}): {c['how']}")
        else:
            lines.append("  could point to: nothing")
        lines.append(f"  best here: {note.get('best_here') or 'none'}")
        lines.append(f"  because: {note['because']}")
        lines.append(f"  job so far: {note['job_so_far']}")
        lines.append("")
    lines.append(f"The job: {reply.get('job', '')}")
    lines.append("Unanswered: " + ("; ".join(reply.get("unanswered") or []) or "nothing"))
    lines.append(f"Still open: {reply.get('still_open', '')}")
    return "\n".join(lines)


# ---------------------------------------------------------------- the reads' fields (design 3.1, 3.2, 3.6)

def mindset_fields(view: str, company: str, title: str, text: str) -> dict:
    return {"ledger": view, "company": company, "title": title, "posting": text}


def own_fields(material: dict) -> dict:
    """The three fields revision 2 adds below the judgment's mark: the user's openings, the user's closing, and Jobigent."""
    texts = topics_file.own_texts(material)
    return {"openings": openings_lines(texts), "closing": closing_line(texts), "jobigent": jobigent_lines(material, texts)}


def judgment_fields(view: str, material: dict, company: str, title: str, text: str, mindset: dict, note: str = "") -> dict:
    return {"ledger": view, "topics": topics_lines(material), "interests": interests_lines(material), "company": company,
            "title": title, "posting": text, "read": render_read(mindset), "mindset": render(mindset), "note": note,
            **own_fields(material)}


def one_call_fields(view: str, material: dict, company: str, title: str, text: str, note: str = "") -> dict:
    return {"ledger": view, "topics": topics_lines(material), "interests": interests_lines(material), "company": company,
            "title": title, "posting": text, "note": note, **own_fields(material)}


# ---------------------------------------------------------------- the reads: parsed, and asked once more only when not the schema

FOLLOWUP = ("The reply you gave to this request is not the shape asked for:\n{problems}\nWrite the reply again, in the "
            "shape given above.")
CHECK_FOLLOWUP = ("The plan in the reply you gave to this request fails these checks:\n{problems}\nWrite the reply again, "
                  "in the shape given above, keeping every rule.")


def _stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _effort(prompt: str):
    return (llm.policy().get("effort") or {}).get(prompt)


def _call(conn, prompt: str, reply_model, followup: str | None, f: dict, job_id: int | None = None):
    """One read's call, its fields named (no model is passed: a bench lays its own over the policy, §3, §10). `job_id`,
    the live letter's job, so its calls count toward the job's ceiling; the bench's have none."""
    if prompt == MINDSET_PROMPT:
        return llm.call("letter_mindset", conn=conn, job_id=job_id, reply=reply_model, followup=followup,
                        ledger=f["ledger"], company=f["company"], title=f["title"], posting=f["posting"])
    if prompt == JUDGMENT_PROMPT:
        return llm.call("letter_judgment", conn=conn, job_id=job_id, reply=reply_model, followup=followup,
                        ledger=f["ledger"], topics=f["topics"], interests=f["interests"], company=f["company"],
                        title=f["title"], posting=f["posting"], read=f["read"], mindset=f["mindset"], note=f["note"],
                        openings=f["openings"], closing=f["closing"], jobigent=f["jobigent"])
    return llm.call("letter_mindset_judgment", conn=conn, job_id=job_id, reply=reply_model, followup=followup,
                    ledger=f["ledger"], topics=f["topics"], interests=f["interests"], company=f["company"],
                    title=f["title"], posting=f["posting"], note=f["note"], openings=f["openings"],
                    closing=f["closing"], jobigent=f["jobigent"])


def _ask(conn, prompt: str, reply_model, fields: dict, *, check=None, job_id: int | None = None,
         raises: bool = False) -> dict:
    """One stage: a call whose reply Python parses against its schema (issue 897) and, given `check`, holds to the
    plan's checks (revision 2, CHANGES 3.2). A reply that parses and passes is kept; one that does not is asked once
    more, told the schema's error or the checks' failures (rule 8: two calls at most). Returns the stage's record,
    {reply, model, effort, prompt_hash, llm_call_id, at, tries, calls, problems, first_problems, checked}; `problems`
    holds what failed on the last try (empty when it passed), `checked` true when that was the plan's checks and not
    the schema, `error` a failed call (network, refusal, max_tokens, budget), which decides nothing and is not retried;
    with `raises` (the live letter) it is raised instead: the job's failure, as today."""
    record = {"prompt": prompt, "effort": _effort(prompt), "tries": 0, "calls": [], "problems": [], "first_problems": []}
    followup = None
    for _ in range(CALLS):
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        record["tries"] += 1
        checked = False
        try:
            got = _call(conn, prompt, reply_model, followup, fields, job_id)
        except ValueError as e:                      # the reply is not the schema: the one failure of a reply
            problems, got = [f"the reply is not the schema: {str(e).splitlines()[0][:300]}"], None
        except Exception as e:                       # a failed call decides nothing and is not retried
            if raises:
                raise
            record["calls"] += [r[0] for r in conn.execute("SELECT id FROM llm_call WHERE id > ?", (before,))]
            record["error"] = {"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500],
                               **_said_by(e), **_spent_call(e)}
            return record
        record["calls"] += [r[0] for r in conn.execute("SELECT id FROM llm_call WHERE id > ?", (before,))]
        if got is not None:
            record.update(reply=got.fields, model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id,
                          at=_stamp())
            problems = list(check(got.fields)) if check else []
            checked = bool(problems)
        if record["tries"] == 1:
            record["first_problems"] = problems
        record["problems"], record["checked"] = problems, checked
        if not problems:
            return record
        followup = (CHECK_FOLLOWUP if checked else FOLLOWUP).format(problems="\n".join(f"- {p}" for p in problems))
    return record


SAID = ("text", "stop_details", "thinking_blocks")   # what a stopped reply said and why, from llm.call's detail (issue 872)


def _said_by(error: Exception) -> dict:
    """What a call that stopped for a reason step 4 has no use for (a refusal) said: the reply's text so far, the API's
    stop_details and its thinking blocks' kinds and lengths, as llm.call raised them (issue 872); nothing for any
    other failure."""
    detail = getattr(error, "detail", None)
    return {k: detail[k] for k in SAID if k in detail} if isinstance(error, jobs.NeedsInput) and isinstance(detail, dict) else {}


def _spent_call(error: Exception) -> dict:
    """The call a stopped reply was billed for, as llm.call names it: its llm_call id, and the limit it stopped at when
    that was max_tokens (issue 896), so the bench can find its row and say what it used; nothing for any other failure."""
    detail = getattr(error, "detail", None)
    if not (isinstance(error, jobs.NeedsInput) and isinstance(detail, dict)):
        return {}
    return {k: detail[k] for k in ("llm_call_id", "max_tokens") if detail.get(k) is not None}


def _failure(stage: dict) -> dict | None:
    """A stage's failure, or None: a failed call (refusal, max_tokens, network, budget) with its reason, or a reply that
    did not parse twice (NOT_PARSED). Nothing the model wrote, once parsed, is a failure (issue 897)."""
    if "error" in stage:
        return {"stage": stage["prompt"], "reason": stage["error"]["reason"], "detail": stage["error"]["detail"],
                **{k: stage["error"][k] for k in (*SAID, "llm_call_id", "max_tokens") if k in stage["error"]}}
    if stage["problems"]:
        return {"stage": stage["prompt"], "reason": PLAN_FAILED if stage.get("checked") else NOT_PARSED,
                "problems": stage["problems"]}
    return None


def read(conn, *, company: str, title: str, jd: str | None, ledger: dict, material: dict, reads: str = "two",
         mindset: dict | None = None, note: str = "", check=None, job_id: int | None = None, raises: bool = False) -> dict:
    """The two reads of one posting, or the one call under reads `one`, each reply parsed and kept: the record
    `{text: {chars, cut, hash}, ledger_hash, reads, mindset, judgment, failure}`. `mindset`, a stage record another read
    made (the bench's sonnet-then-opus column), is reused and not asked again. The model and effort of each call are
    the policy's, which only a bench overlays (§3, §10). Jev's check of the plan is apart (`check`), run on the
    kept replies. Nothing is stored on a posting. The live letter (tailor.mindset_letter) passes `check`, the plan's
    checks on the judgment's reply (plan_problems, bound to its material and posting), its `job_id`, and `raises`."""
    if reads not in READS:
        raise ValueError(f"reads {reads!r} is none of {', '.join(READS)}")
    sent = posting_text(jd)
    view = ledger_view(ledger)
    record = {"text": {k: sent[k] for k in ("chars", "cut", "hash")}, "ledger_hash": ledger_hash(view), "reads": reads,
              "mindset": None, "judgment": None, "failure": None}
    if reads == "one":
        stage = _ask(conn, ONE_CALL_PROMPT, OneCallReply, one_call_fields(view, material, company, title, sent["text"], note),
                     check=check, job_id=job_id, raises=raises)
        shared = {k: stage.get(k) for k in ("model", "effort", "prompt_hash", "llm_call_id", "at", "tries", "calls")}
        if stage.get("reply") is not None:
            record["mindset"] = {**shared, "prompt": ONE_CALL_PROMPT, "problems": [],
                                 "reply": {k: stage["reply"][k] for k in MINDSET_KEYS}}
            record["judgment"] = {**shared, "prompt": ONE_CALL_PROMPT, "note": note, "problems": [],
                                  "reply": {k: stage["reply"][k] for k in JUDGMENT_KEYS}}
        record["one_call"] = {k: stage[k] for k in ("problems", "first_problems", "calls")} | (
            {"error": stage["error"]} if "error" in stage else {})
        record["failure"] = _failure(stage)
        return record
    if mindset is None:
        mindset = _ask(conn, MINDSET_PROMPT, MindsetReply, mindset_fields(view, company, title, sent["text"]),
                       job_id=job_id, raises=raises)
    record["mindset"] = mindset
    if failure := _failure(mindset):
        record["failure"] = failure
        return record
    judgment = _ask(conn, JUDGMENT_PROMPT, JudgmentReply,
                    judgment_fields(view, material, company, title, sent["text"], mindset["reply"], note),
                    check=check, job_id=job_id, raises=raises)
    record["judgment"] = {**judgment, "note": note}
    record["failure"] = _failure(judgment)
    return record


# ---------------------------------------------------------------- the plan's checks and its view for the writer (revision 2)
#
# Fable's revision 2 of Dec 6 (keys/writer-shape-dec6/CHANGES.md, section 3; issue 972). The letter opens with one of the user's
# openings and ends on the user's closing, its slot filled from the plan's domain, and tells Jobigent in the user's own texts. Python
# checks what section 3.2 lists, and nothing it would have to judge: the opening is one of the user's, each point's text is one
# of the user's texts on Jobigent, a point with a text has no note and no facts, the domain's quote stands in the posting, the
# opening paragraph has one point and the close at most one. It also holds the plan to the shape the writer reads (an
# opening paragraph first, a close last) and refuses a note that says, word for word, a line of the user's ordinary list. It
# then renders the plan for letter_write.md (`plan_view`), looking up the facts, projects and tellings it names.

PARTS = ("opening", "spine", "support", "close")
LETTER_TEXTS = ("jobigent:why", "jobigent:part", "jobigent:jev")   # with each hard:<id>, a point's text (CHANGES 3.2)


def opening_of(plan: dict) -> str:
    """The plan's opening as its id, `opening:<id>`, with or without the prefix the reply gave."""
    oid = " ".join(str(plan.get("opening") or "").split())
    return oid if not oid or oid.startswith("opening:") else f"opening:{oid}"


def letter_text(tid: str, texts: dict) -> bool:
    """Whether a point's text is one a letter may say: one of the user's hard problems, or why the user built Jobigent, the user's part in
    it, the user's line on Jev."""
    return tid in texts and (texts[tid]["kind"] == "hard" or tid in LETTER_TEXTS)


def _ordinary(material: dict) -> list[str]:
    return [" ".join(str(x).split()).rstrip(".") for x in (material.get("jobigent") or {}).get("ordinary") or []]


def plan_problems(reply: dict, *, material: dict, posting: str) -> list[str]:
    """Python's checks of the judgment's plan (revision 2, CHANGES 3.2), each failure in plain words; [] when it
    passes. `reply` is the judgment's reply (or the one call's), `posting` the posting's whole text as the reads had it."""
    texts = topics_file.own_texts(material)
    plan = reply.get("plan") or {}
    out = []
    oid = opening_of(plan)
    if oid not in texts or texts[oid]["kind"] != "opening":
        out.append(f"plan.opening ({plan.get('opening')!r}) is none of his openings")
    paras = plan.get("paragraphs") or []
    parts = [p.get("part") for p in paras]
    if bad := [x for x in parts if x not in PARTS]:
        out.append(f"a paragraph's part is {bad[0]!r}, not one of {', '.join(PARTS)}")
    if not parts or parts[0] != "opening" or parts.count("opening") != 1:
        out.append("the plan starts with its one opening paragraph")
    if not parts or parts[-1] != "close" or parts.count("close") != 1:
        out.append("the plan ends with its one close paragraph")
    ordinary = _ordinary(material)
    for n, para in enumerate(paras):
        where = f"plan.paragraphs[{n}]"
        points = para.get("points") or []
        if para.get("part") == "opening" and len(points) != 1:
            out.append(f"the opening paragraph has one point, not {len(points)}")
        if para.get("part") == "close" and len(points) > 1:
            out.append(f"the close has at most one point, not {len(points)}")
        for m, pt in enumerate(points):
            at = f"{where}.points[{m}]"
            tid = " ".join(str(pt.get("text") or "").split())
            if tid and not letter_text(tid, texts):
                out.append(f"{at}.text ({tid!r}) is none of his texts on Jobigent (hard:<id>, {', '.join(LETTER_TEXTS)})")
            if tid and ((pt.get("say") or "").strip() or pt.get("facts")):
                out.append(f"{at} gives his text {tid}, so its say and its facts are empty")
            out += [f"{at} says an ordinary thing ({x}), which is never what a point is about"
                    for x in ordinary if x and quote_found(x, pt.get("say") or "")]
        rest = (para.get("rest") or {}).get("say") or ""
        out += [f"{where}.rest says an ordinary thing ({x}), which is never what a point is about"
                for x in ordinary if x and quote_found(x, rest)]
    domain = plan.get("domain") or {}
    if (domain.get("from") or "").strip() and not quote_found(domain["from"], posting):
        out.append(f"plan.domain's from ({_said(domain['from'])}) is not words of the posting as they stand")
    return list(dict.fromkeys(out))


def picked(reply: dict) -> dict:
    """The idea the judgment picked, {} with none."""
    ideas = reply.get("ideas") or []
    n = 1 if (reply.get("pick") or {}).get("idea") == "second" else 0
    return ideas[n] if n < len(ideas) else {}


def closing_said(plan: dict, texts: dict) -> str | None:
    """The user's closing as the letter says it, its slot filled with the plan's domain; None when the posting names no field,
    the closing then left out, as a form answer's is (issue 971, Fable's open question 8)."""
    words = " ".join(str((plan.get("domain") or {}).get("words") or "").split())
    if "closing" not in texts or not words:
        return None
    return topics_file.filled(texts["closing"], words)


def letter_sources(reply: dict, material: dict) -> dict:
    """{id: the user's text as the letter says it}: the plan's opening, each point's text, and the user's closing with its slot filled
    when the plan has one. A sentence of the letter whose source is one of these is the user's, word for word."""
    texts = topics_file.own_texts(material)
    plan = reply.get("plan") or {}
    out = {}
    oid = opening_of(plan)
    if oid in texts:
        out[oid] = texts[oid]["text"]
    for para in plan.get("paragraphs") or []:
        for pt in para.get("points") or []:
            tid = " ".join(str(pt.get("text") or "").split())
            if letter_text(tid, texts):
                out[tid] = texts[tid]["text"]
    if (said := closing_said(plan, texts)) is not None:
        out["closing"] = said
    return out


def _topic_id(value: str) -> str:
    v = " ".join(str(value or "").split())
    return v[6:] if v.startswith("topic:") else v


def plan_view(reply: dict, *, material: dict, ledger: dict) -> dict:
    """letter_write.md's {plan}, {record} and {tellings} (Dec 2 design 3.3; revision 2): each paragraph in order with
    its points, each point's job part, its note with the facts it cites written out beneath it, or the user's text in
    quotation marks; the opening's text at the top of the opening paragraph; beside a paragraph that tells Jobigent
    without the user's text on why the user built it, that text; each body paragraph's size, the support's thread, the spine's rest,
    the telling, the figure and the names; the user's closing, its slot filled, at the end of the close. A lookup, not a
    choice: a close with no point and no closing is left out."""
    texts = topics_file.own_texts(material)
    plan = reply.get("plan") or {}
    idea = picked(reply)
    projects = {p["id"]: p for p in ledger.get("projects") or []}
    index = {f["id"]: (pid, f) for pid, p in view_projects(ledger).items() for f in p["facts"]}
    oid, closing = opening_of(plan), closing_said(plan, texts)
    cited: list[str] = []

    def facts(ids, indent):
        lines = [f"{indent}facts:"] if ids else []
        for fid in ids or []:
            if fid in index:
                pid, f = index[fid]
                cited.append(pid)
                lines.append(f"{indent}  - {fid} ({pid}): {' '.join(str(f.get('text', '')).split())}")
            else:
                lines.append(f"{indent}  - {fid}: not in his record")
        return lines

    lines: list[str] = []
    for n, para in enumerate(plan.get("paragraphs") or [], 1):
        part, points = para.get("part"), para.get("points") or []
        if part == "close" and not points and closing is None:
            continue
        lines.append(f"Paragraph {n}: {part}")
        if part == "opening" and oid in texts:
            lines.append(f"opening: {oid} {_said(texts[oid]['text'])}")
        if para.get("size"):
            lines.append(f"size: {para['size']}")
        if part == "support" and (idea.get("thread") or "").strip():
            lines.append(f"thread: {idea['thread']}")
        ids = [" ".join(str(pt.get("text") or "").split()) for pt in points]
        if any(letter_text(t, texts) for t in ids) and "jobigent:why" not in ids and "jobigent:why" in texts:
            lines.append(f"what Jobigent is: jobigent:why {_said(texts['jobigent:why']['text'])}")
        for m, (pt, tid) in enumerate(zip(points, ids), 1):
            lines.append(f"- point {m}")
            if (pt.get("job_part") or "").strip():
                lines.append(f"  job_part: {pt['job_part']}")
            if letter_text(tid, texts):
                lines.append(f"  his text: {tid} {_said(texts[tid]['text'])}")
                continue
            lines.append(f"  say: {pt.get('say') or ''}")
            lines += facts(pt.get("facts"), "  ")
        rest = para.get("rest") or {}
        if (rest.get("say") or "").strip():
            lines.append(f"rest: {rest['say']}")
            lines += facts(rest.get("facts"), "  ")
        if (para.get("tell_from") or "").strip():
            lines.append(f"telling: {_topic_id(para['tell_from'])}")
        if part in ("spine", "support", "close") or (para.get("figure") or "").strip():
            lines.append(f"figure: {para.get('figure') or 'none'}")
        if part in ("spine", "support") or para.get("names"):
            lines.append(f"names: {', '.join(para.get('names') or []) or 'none'}")
        if part == "close" and closing is not None:
            lines.append(f"closing {_said(closing)}")
        lines.append("")
    record = []
    for pid in dict.fromkeys(cited):
        p = projects.get(pid) or {}
        named = f", named {p['name']}" if p.get("name") else ""
        record.append(f"- {pid}{named}: {p.get('employer')}, {p.get('period')}. His role: {p.get('role', '')}")
        if p.get("never_say"):
            record.append(f"  never_say: {'; '.join(str(x) for x in p['never_say'])}")
        if p.get("no_figures") is True:
            record.append("  no number may be said about this project")
    by_topic = {t["id"]: t for t in material.get("topics") or [] if topics_file.on(t)}
    tellings = []
    for tid in dict.fromkeys(_topic_id(para.get("tell_from")) for para in plan.get("paragraphs") or []):
        if tid in by_topic:
            t = by_topic[tid]
            tellings.append(f"- {tid}: {t.get('name') or tid}")
            tellings += [f"  {b}: {' '.join(str(v).split())}" for b, v in (t.get("beats") or {}).items() if v]
            tellings.append(f"  leave_out: {t.get('leave_out') or 'nothing'}")
    return {"plan": "\n".join(lines).rstrip() or "none", "record": "\n".join(record) or "none",
            "tellings": "\n".join(tellings) or "none", "opening": oid if oid in texts else None, "closing": closing}


# ---------------------------------------------------------------- Jev's check of the plan (issue 897; Fable, Dec 3)
#
# jev_plan_check.md, a prompt of blocks, holds each block's threshold (`at`) and its mark's words (`mark`);
# Python reads them from there and keeps no copy. Python walks the reply, looks ids up in the view, builds each unit's
# state, and applies the thresholds and the combination rule of the prompt's notes. It matches no number and no name; a
# quote it matches itself (quote_found, rule 3).

CHECK_PROMPT = "jev_plan_check"
LEDGER_BLOCKS = ("cites_missing_fact", "says_beyond_facts", "number_not_in_facts", "number_on_no_number_project",
                 "tech_not_in_record", "role_claim_beyond_facts")
NUMBER_BLOCKS = ("number_not_in_facts", "number_on_no_number_project")
BROAD = "says_beyond_facts"                          # marks only when no narrower ledger block marked the unit
NONE = "none"
QUOTE_MARK = "its words are not in the posting"      # the mark's words, Python's: no block holds them (rule 3)

_QUOTE_DROP = "\u2122\u00ae\u00a9\u2120\u200b\u200c\u200d\u2060\ufeff\u00ad"   # trademark signs, zero-width, soft hyphen
_QUOTE_SAME = {"'": "\u2018\u2019\u201a\u201b\u2032`\u00b4",
               '"': "\u201c\u201d\u201e\u201f\u2033\u00ab\u00bb",
               "-": "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"}
_QUOTE_TABLE = {**dict.fromkeys(map(ord, _QUOTE_DROP)),
                **{ord(c): to for to, chars in _QUOTE_SAME.items() for c in chars}}


def quote_key(s: str) -> str:
    """A quote or a text in the one form two copies of the same words share."""
    s = unicodedata.normalize("NFKC", s.translate(_QUOTE_TABLE)).translate(_QUOTE_TABLE)
    s = re.sub(r"\s*-+\s*", "-", s)                  # a dash of any length, with or without spaces round it
    return " ".join(s.casefold().split())


def quote_found(quote: str, text: str) -> bool:
    """Whether the quote's words stand in the text, from a word's start to a word's end (rule 3; issue 957)."""
    k = quote_key(quote)
    if not k:
        return False
    pattern = ("(?<!\\w)" if k[0].isalnum() else "") + re.escape(k) + ("(?!\\w)" if k[-1].isalnum() else "")
    return re.search(pattern, quote_key(text)) is not None


def check_blocks() -> dict:
    """{block id: {at, mark}} from jev_plan_check.md's key lines."""
    return {b["id"]: {"at": float(b["meta"]["at"]), "mark": b["meta"]["mark"]}
            for b in llm.decision_blocks(CHECK_PROMPT)}


def _employers(view: str) -> str:
    """The view's lines under "### Where the user worked", blank lines dropped, as they stand."""
    lines = view.split("### Where he worked", 1)[1].split("### His projects", 1)[0].splitlines()
    return "\n".join(line for line in lines if line.strip()) or NONE


def _ids(*lists) -> list[str]:
    return list(dict.fromkeys(fid for ids in lists for fid in ids or []))


def ledger_state(say: str, ids: list[str], projects: dict, view: str, *, name: bool = False) -> dict:
    """A note's, a figure's or a name's state (Fable 3.1 to 3.3): {say, facts, projects, tech, employers, no_number},
    every value text. A name's state carries only its projects and their tech, an id not in the view left out."""
    index = {f["id"]: (pid, f) for pid, p in projects.items() for f in p["facts"]}
    found = [fid for fid in ids if fid in index]
    pids = list(dict.fromkeys(index[fid][0] for fid in found))
    facts = []
    for fid in ids:
        if fid in index:
            pid, f = index[fid]
            line = _fact_line(f)
            facts.append(f"- {fid}, {pid}" + line[len(f"- {fid}"):])
        else:
            facts.append(f"- {fid}: not in the record")

    def named(pid):
        return f"- {pid}, named {projects[pid]['name']}" if projects[pid].get("name") else f"- {pid}"
    project_lines = [f"{named(pid)}: {projects[pid].get('employer')}, {projects[pid].get('period')}. "
                     f"His role: {projects[pid].get('role', '')}" for pid in pids]
    tech = [f"- {pid}: {', '.join(projects[pid].get('tech') or []) or 'none'}" for pid in pids]
    no_number = [named(pid) for pid in pids if projects[pid].get("no_figures") is True]
    if name:
        return {"say": say, "facts": NONE, "projects": "\n".join(project_lines) or NONE, "tech": "\n".join(tech) or NONE,
                "employers": NONE, "no_number": NONE}
    return {"say": say, "facts": "\n".join(facts) or NONE, "projects": "\n".join(project_lines) or NONE,
            "tech": "\n".join(tech) or NONE, "employers": _employers(view) if pids else NONE,
            "no_number": "\n".join(no_number) or NONE}


def _asked(unit: str, state: dict, ids: list[str]) -> list[str]:
    """The blocks a unit is asked, in the prompt's order (Fable 4)."""
    numbered = state["no_number"] != NONE
    if unit in ("point", "rest"):
        if not ids:
            return [BROAD]
        return [b for b in LEDGER_BLOCKS if b != "number_on_no_number_project" or numbered]
    if unit == "figure":
        return [b for b in NUMBER_BLOCKS if b != "number_on_no_number_project" or numbered]
    return ["tech_not_in_record"]


def plan_units(judgment: dict, projects: dict, view: str) -> list[dict]:
    """The plan's units in order (Fable 2): each paragraph's points, rest, figure and names, then the role answer's
    points, figure and names; each {where, unit, state, ask}. Empty is the empty string after strip()."""
    out = []

    def add(where, unit, say, ids, name=False):
        state = ledger_state(say, ids, projects, view, name=name)
        out.append({"where": where, "unit": unit, "state": state, "ask": _asked(unit, state, ids)})

    def walk(base, points, rest, figure, names):
        every = []
        for m, p in enumerate(points or []):
            every.append(p.get("facts") or [])
            if (p.get("say") or "").strip():
                add(f"{base}.points[{m}]", "point", p["say"], _ids(p.get("facts")))
        if rest is not None:
            every.append(rest.get("facts") or [])
            if (rest.get("say") or "").strip():
                add(f"{base}.rest", "rest", rest["say"], _ids(rest.get("facts")))
        if (figure or "").strip():
            add(f"{base}.figure", "figure", figure, _ids(*every))
        for k, n in enumerate(names or []):
            add(f"{base}.names[{k}]", "name", n, _ids(*every), name=True)

    for n, para in enumerate(((judgment.get("plan") or {}).get("paragraphs")) or []):
        walk(f"plan.paragraphs[{n}]", para.get("points"), para.get("rest") or {}, para.get("figure"), para.get("names"))
    role = judgment.get("role_answer") or {}
    if role:
        walk("role_answer", role.get("points"), None, role.get("figure"), role.get("names"))
    return out


def quote_units(mindset_reply: dict) -> list[dict]:
    """The mindset's quotes in order, each {where, unit: quote, quote}: every read[].from and read[].to, then every
    notes[].from, when not empty."""
    out = []
    for n, r in enumerate(mindset_reply.get("read") or []):
        for key in ("from", "to"):
            if (r.get(key) or "").strip():
                out.append({"where": f"read[{n}].{key}", "unit": "quote", "quote": " ".join(r[key].split())})
    for n, note in enumerate(mindset_reply.get("notes") or []):
        if (note.get("from") or "").strip():
            out.append({"where": f"notes[{n}].from", "unit": "quote", "quote": " ".join(note["from"].split())})
    return out


def check_requests(record: dict, *, jd: str | None, ledger: dict) -> list[dict]:
    """Every request a check could send for one read's record, for the estimate: each plan unit's, {state, ask}. A quote
    sends none: Python checks it (rule 3; issue 957)."""
    view, projects = ledger_view(ledger), view_projects(ledger)
    judgment = ((record.get("judgment") or {}).get("reply")) or {}
    return [{"state": u["state"], "ask": u["ask"]} for u in plan_units(judgment, projects, view)]


def _decide(conn, state: dict, ask: list[str], cache: dict, tally: dict) -> tuple[dict | None, list[int], str | None]:
    """One call, or its answer reused from a byte-equal request (Fable 5.4): ({block: p}, call ids, error name)."""
    import json as _json
    key = (_json.dumps(state, sort_keys=True, ensure_ascii=False), tuple(ask))
    if key in cache:
        return cache[key]
    if tally.get("stopped"):
        return None, [], tally["stopped"]
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    try:
        got = llm.decide(CHECK_PROMPT, conn=conn, job_id=None, model=llm.JEV_MODEL, state=state, questions=ask)
        answers, error = {b: float(got.answers[b]) for b in ask}, None
    except Exception as e:                           # a failed call decides nothing and is not retried (Fable 5.5)
        answers, error = None, getattr(e, "reason", None) or type(e).__name__
        if isinstance(e, llm.DecideError) and e.status == 429:
            tally["stopped"] = error = "rate_limited"
    ids = [r[0] for r in conn.execute("SELECT id FROM llm_call WHERE id > ?", (before,))]
    tally["calls"] += 1
    result = (answers, ids, error)
    if answers is not None:
        cache[key] = result
    return result


def _ledger_marks(where: str, answers: dict, blocks: dict) -> list[dict]:
    """The combination rule's steps 1 and 2: each narrow block at its `at` marks; says_beyond_facts only when none did."""
    marks = [{"where": where, "block": b, "p": p, "mark": blocks[b]["mark"]}
             for b, p in answers.items() if b != BROAD and p >= blocks[b]["at"]]
    if not marks and BROAD in answers and answers[BROAD] >= blocks[BROAD]["at"]:
        marks.append({"where": where, "block": BROAD, "p": answers[BROAD], "mark": blocks[BROAD]["mark"]})
    return marks


def check(conn, record: dict, *, jd: str | None, ledger: dict) -> dict | None:
    """Jev's check of one read's record (§2.6, The mindset writer: Jev's check of the plan): the plan's units against the
    ledger, one llm.decide call a unit, and the mindset's quotes against the posting's whole text by Python with no call
    (quote_found, rule 3; issue 957). Returns the
    `plan_check` kept beside the reads, or None when the record holds no reply. It marks and never discards: nothing in
    the record changes, nothing is retried, and under policy.letter_plan_check report a mark stops nothing."""
    judgment = ((record.get("judgment") or {}).get("reply")) or None
    mind = ((record.get("mindset") or {}).get("reply")) or None
    if judgment is None and mind is None:
        return None
    blocks = check_blocks()
    view, projects = ledger_view(ledger), view_projects(ledger)
    raw = llm.load(CHECK_PROMPT)[0]
    out = {"prompt": CHECK_PROMPT, "prompt_hash": llm.prompt_hash(raw), "model": llm.JEV_MODEL,
           "policy": llm.policy().get("letter_plan_check", "report"), "calls": 0,
           "units": [], "marks": [], "not_checked": []}
    cache, tally = {}, {"calls": 0}
    for u in plan_units(judgment or {}, projects, view):
        answers, ids, error = _decide(conn, u["state"], u["ask"], cache, tally)
        unit = {"where": u["where"], "unit": u["unit"], "checked": answers is not None, "asked": answers or {},
                "marks": _ledger_marks(u["where"], answers, blocks) if answers else [], "llm_call_ids": ids}
        if error:
            unit["error"] = error
        out["units"].append(unit)
    text = posting_text(jd)["text"]
    for q in quote_units(mind or {}):                # Python's, both ways, no call; a 429 above does not stop it
        found = quote_found(q["quote"], text)
        out["units"].append({"where": q["where"], "unit": "quote", "checked": True, "by": "python", "found": found,
                             "asked": {}, "llm_call_ids": [],
                             "marks": [] if found else [{"where": q["where"], "by": "python", "mark": QUOTE_MARK}]})
    out["calls"] = tally["calls"]
    out["marks"] = [m for u in out["units"] for m in u["marks"]]
    out["not_checked"] = [u["where"] for u in out["units"] if not u["checked"]]
    if tally.get("stopped"):
        out["stopped"] = tally["stopped"]
    return out
