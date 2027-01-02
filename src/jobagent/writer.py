"""The whole-text writer for form answers and cover letters. Implements docs/architecture.md §2.6, the whole-text writer
(docs/writer/DESIGN.md; since issue 1273, docs/writer/dec15/).

Fable's design of Dec 7 (docs/writer/DESIGN.md, LETTER-DESIGN.md) and Dec 9 (LETTER-DESIGN-REVISED.md), with the user's
rulings of Dec 10 (DEC10-CHANGES.md, which wins where they disagree), built in five steps (DESIGN.md §18, Order). The
first (issue 1164): the material block every prompt opens with (`material`, DESIGN.md §3) and the reader, pass 2
(`read`), with Test 0's bench (`cli bench-read`, bench.bench_read). The second (issue 1165): pass 1, the writer (`write`,
write_text.md, DESIGN.md §4), its reply's shape checked (`shape_problems`) and its draft stored in today's keys (`draft`,
`store`). The third (issue 1166): Python's checks of DESIGN.md §7.1 (`check`) and the mend pass (`mend`, mend_text.md,
§6), at most two a text, a text still failing a check parking the form (`settle`, §7.3). The fourth (issue 1183): Jev's
checks of DESIGN.md §7.2 (`jev_read`, with Fable's jev_text.md beside jev_rules.md and jev_supported.md). And (issue
1167): the routing, one text end to end (`run_text`), which tailor.whole_route runs one tailor_answer job a text under
policy.answer_writer whole, and what the filler may type of a text (`typed`: never an open [[YOURS: ...]] mark).

Issue 1273 (docs/writer/dec15/): the reviewer
is a model of another maker, read_text.md sent through llm.outside on policy.models.read_outside, and Claude never
reviews. It returns notes and rewrites nothing (`ReadReply`): each on a sentence copied from the draft, with its kind,
why and what to do; a note's level comes from its kind in code (`level_of`: `unsupported` facts, `style` style, the
rest quality). Its notes go to the mend pass beside the code checks' flags (`note_flags`); after two mends an
`unsupported` note still on its sentence fails the text, which is never typed and is shown to the user marked, and a note of
quality or style is shown and blocks nothing. When it gives `redo`, the writer drafts the text once more told it, and
the redraft is reviewed once more. A sentence breaking one of the user's style rules is a note, and no long sentence is flagged
by its count of words; only a long dash among the style rules fails a text (rule 4's tells stand as they were). The
outside reader of issue 1197 (`outside`) is part of read_text.md now and runs only from its kept copy, for
`cli bench-outside`.

Issue 1324: under policy.letter_review off, absent included, a cover letter is the writer's
first draft (`path_of`, `first_draft`): no review, no redraft, no mend pass; Python's checks run on it, the facts checks
and rule 4's tells, the long dash among them, and a limit the form stated failing it as before, every other check shown. Form answers keep the path above.

What Python does here, and nothing more: it builds the material block from config/claims.yaml and config/topics.yaml,
selecting nothing by the posting and leaving out what the user's review of Dec 14 withdrew (issue 1271), so the block above
the prompt's cache mark, the system message of a call on the outside model, is the same bytes for every call of a form;
it renders the one text to read, its form's other texts and the company's notes; it parses the replies; and it checks and stores. Pass 1's plan is never sent to the
reviewer: `draft_field` renders only the text's key, kind, label, help text, limit and text. A failed call (a refusal,
a reply cut at max_tokens, the network, the budget) decides nothing and is not retried.

Pass 1 writes one text a call (§4): the cover letter first, or with none the first written question, that call also
dividing the user's material among the form's texts; later calls receive the division and the texts already written. Its reply,
the plan before the text, is parsed by `WriteReply` (`LetterWriteReply` for a letter) and held to its shape alone: every
id it names exists and is on, its quotes stand in the posting or the question, its outcome is one its wording allows, a
`his` outcome has no text, and the first call's division has one line for every text. A reply that fails is asked once
more, told what failed in `{revision}`; a second failure leaves the text the user's, as today (rule 8). A failed call raises to
the job and is not retried. The text is stored with today's draft keys plus `plan`, `first_text` and
`drafted_by.writer: "whole"`, right after pass 1 (§7.3).

The checks flag; they choose nothing. Each flag is a sentence's or the text's, with its reason in plain words, and goes
to the mend pass, but those only reported (a bracket outside the plan, an open [[YOURS: ...]] mark). After two mends a
flag of FAILS still standing fails the text and parks the form, `drafts_failed`, the texts that passed kept; a length
outside its span is shown with its count and fails nothing. No sentence is compared with the user's text word for word to pass
or fail it; how many are the user's word for word is only counted.
"""

import copy
import datetime as dt
import functools
import json
import re
from pathlib import Path

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from jobagent import llm, mindset, topics as topics_file

READ_PROMPT = "read_text"                            # pass 2, the reviewer on the outside model (issue 1273)
CALLS = 2                                            # rule 8: one call, and one more only for a reply not the shape
NOT_PARSED = "not_parsed"                            # a reply that came back and was not the shape, twice
FIELDS = ("record", "tellings", "own", "jobigent", "interests", "rewrites", "voice")   # above the mark (DESIGN.md §3)
READ_FIELDS = ("record", "tellings", "own", "jobigent", "interests")   # the reviewer's: no rewrites, no voice (issue 1273)
PLAN_KEYS = ("job", "lead", "also", "not_leading", "division", "point", "rests_on", "choice", "tie", "end")   # never sent (§5)
JUNIOR = "for a junior posting only"                 # the line a topic for early-career jobs carries (§3)
NONE = "none"


# ---------------------------------------------------------------- the material block (DESIGN.md §3)

def _said(text) -> str:
    return '"' + " ".join(str(text or "").split()) + '"'


def _quoted(items) -> str:
    return ", ".join(json.dumps(" ".join(str(i).split()), ensure_ascii=False) for i in items or []) or NONE


def record_field(ledger: dict, topics: dict) -> str:
    """{record}: the ledger view both reading prompts open with (mindset.ledger_view), the facts of job-agent left out:
    Jobigent is told only from the user's own words (§3, assumption A7). Its project stays, with its role and tech. What the
    topics file's `withdrawn` list holds back is left out too, and a project whose only telling the user deleted is not there
    (issue 1271)."""
    trimmed = copy.deepcopy(ledger)
    for p in trimmed.get("projects") or []:
        if p.get("id") == topics_file.JOBIGENT_PROJECT:
            p["facts"] = []
    return mindset.ledger_view(trimmed, topics_file.withdrawn(topics))


def tellings_field(material: dict) -> str:
    """{tellings}: every topic that is on and does not rest on job-agent alone, in the file's order, with its id, name,
    projects, five beats, figures, names, names_when_asked and leave_out; a topic for early-career jobs with the line
    JUNIOR. Never its his_words. Nothing is chosen by the posting (§3)."""
    from jobagent.agents import tailor
    out = []
    for t in material.get("topics") or []:
        if not topics_file.on(t) or mindset.jobigent_alone(t):
            continue
        lines = [f"id: {t['id']}", f"name: {t.get('name') or t['id']}",
                 f"projects: {', '.join(t.get('projects') or []) or NONE}"]
        if t.get("only_for") == "early_career":
            lines.append(JUNIOR)
        lines.append("beats:")
        lines += [f"  {b}: {' '.join(str(t['beats'][b]).split())}" for b in tailor.BEATS if (t.get("beats") or {}).get(b)]
        lines += [f"figures: {_quoted(t.get('figures'))}", f"names: {_quoted(t.get('names'))}",
                  f"names_when_asked: {_quoted(t.get('names_when_asked'))}",
                  f"leave_out: {' '.join(str(t.get('leave_out') or 'nothing').split())}"]
        out.append("\n".join(lines))
    return "\n\n".join(out) or NONE


def own_field(material: dict) -> str:
    """{own}: the user's openings with the kind of job each is for, what the user brings, what the user wants next, why industry, the user's
    closing and the user's form answers, each under its id from topics.own_texts (§3)."""
    texts = topics_file.own_texts(material)
    order = [k for k, e in texts.items() if e["kind"] == "opening"]
    order += ["text:brings", "wants_next", "text:why_industry", "closing"]
    order += [k for k, e in texts.items() if e["kind"] == "form"]
    lines = []
    for tid in (k for k in order if k in texts):
        e = texts[tid]
        extra = f" (for: {e['for']})" if e.get("for") else ""
        slot = f" (its slot, filled for each job: {_said(e['slot'])})" if e.get("slot") else ""
        lines.append(f"- {tid}{extra}{slot}: {_said(e['text'])}")
    return "\n".join(lines) or NONE


def jobigent_field(material: dict) -> str:
    """{jobigent}: why the user built it, the user's part, the user's line on Jev, the hard problems in the user's order, the mistakes, what it
    taught the user, what the user would do again, each under its id; then two notes, what the user is proud of and the ordinary list (§3)."""
    j = material.get("jobigent") or {}
    if not j:
        return NONE
    texts = topics_file.own_texts(material)
    flat = lambda x: " ".join(str(x).split())   # noqa: E731
    order = ["jobigent:why", "jobigent:part", "jobigent:jev"]
    order += [k for k, e in texts.items() if e["kind"] == "hard"]
    order += [k for k in texts if k.startswith("jobigent:mistake-")]
    order += ["jobigent:taught", "jobigent:start_again"]
    lines = [f"- {k}: {_said(texts[k]['text'])}" for k in order if k in texts]
    lines.append("What he is proud of, a note for you, never said:")
    lines += [f"- {flat(x)}" for x in (j.get("proud") or {}).get("points") or []]
    lines.append("What he counts ordinary and never presents as an achievement, a note for you, never said:")
    lines += [f"- {flat(x)}" for x in j.get("ordinary") or []]
    return "\n".join(lines)


def material(ledger: dict, topics: dict) -> dict:
    """The fields above the cache mark of every whole-text prompt (DESIGN.md §3), the system message where the prompt goes
    to the outside model (read_text.md without the last two), {record, tellings, own, jobigent,
    interests, rewrites, voice}: built from the ledger and the loaded topics file alone, so they are the same bytes for
    every call of a form and select nothing by the posting. {interests} as the mindset writer renders them, {rewrites}
    and {voice} as the topics writer's are today. Beside them, never above the mark: `ids`, every id pass 1 may cite
    with the projects it rests on (`ids`), and `sheet`, the letter's {sheet} (`sheet_field`)."""
    from jobagent.agents import tailor
    return {"record": record_field(ledger, topics), "tellings": tellings_field(topics), "own": own_field(topics),
            "jobigent": jobigent_field(topics), "interests": mindset.interests_lines(topics),
            "rewrites": tailor.rewrites_field(topics) or NONE, "voice": tailor.voice_field(topics) or NONE,
            "ids": ids(ledger, topics), "sheet": sheet_field(topics)}


# ---------------------------------------------------------------- what the reader reads below the mark (DESIGN.md §5)

def limit_said(limit: dict | None) -> str:
    """A stated limit in words, "2000 characters", "150 to 300 words", or "none stated"."""
    if not isinstance(limit, dict) or not limit.get("max"):
        return "none stated"
    unit = limit.get("unit") or "words"
    return f"{limit['min']} to {limit['max']} {unit}" if limit.get("min") else f"{limit['max']} {unit}"


def asked_lines(text: dict) -> list[str]:
    """A text's key, kind, label and help text in quotation marks, and its stated limit: what both passes are told of
    the one text they work on (§4's {asked}, §5's {draft})."""
    return [f"key: {text['key']}", f"kind: {text.get('kind') or 'question'}", f"label: {_said(text.get('label'))}",
            f"help text: {_said(text['help']) if (text.get('help') or '').strip() else NONE}",
            f"limit: {limit_said(text.get('limit'))}"]


def draft_field(text: dict) -> str:
    """{draft}: the one text to read, its key, kind, label and help text in quotation marks, its limit, and the text as
    pass 1 wrote it, brackets and all; a text left to the user with its one-line reason and no text. Only these keys are
    read from `text`: nothing of pass 1's plan reaches the reader (§5, Never sent)."""
    lines = asked_lines(text)
    if (text.get("text") or "").strip():
        lines += ["text:", "", str(text["text"]).strip()]
    else:
        lines.append(f"left to him: {' '.join(str(text.get('reason') or 'no reason given').split())}")
    return "\n".join(lines)


def others_field(others: list[dict] | None) -> str:
    """{others}: the form's other texts as they stand, each under its key, or "none" when the form has no other."""
    shown = [f"### {o['key']}\n\n{str(o['text']).strip()}" for o in others or [] if (o.get("text") or "").strip()]
    return "\n\n".join(shown) or NONE


def notes_field(notes: list[dict] | None) -> str:
    """{notes}: the company's notes from its own site, each with its quote, or "none"."""
    lines = []
    for n in notes or []:
        lines.append(f"- {' '.join(str(n.get('says') or '').split())}")
        if n.get("quote"):
            lines.append(f"  quote: {_said(n['quote'])}")
    return "\n".join(lines) or NONE


def read_fields(text: dict, *, material: dict, company: str, title: str, posting: str | None, notes, others) -> dict:
    """Every field of read_text.md: the material block above the mark but the user's rewrites and voice passages, which a
    reviewer that does not write has no use for (READ_FIELDS; FABLE-REVIEW.md §4), the job and the text below it."""
    return {**{k: material[k] for k in READ_FIELDS}, "company": company or "the company", "title": title or "",
            "posting": mindset.posting_text(posting)["text"], "notes": notes_field(notes), "others": others_field(others),
            "draft": draft_field(text)}


# ---------------------------------------------------------------- the reviewer's reply (docs/writer/dec15/, issue 1273)

class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")


NOTE_KINDS = ("unsupported", "jump", "not_relevant", "repeat", "too_much", "thin", "off_question", "style")
FACTS, QUALITY, STYLE = "facts", "quality", "style"   # a note's level, from its kind in code (FABLE-REVIEW.md §4)


def level_of(kind: str) -> str:
    """A note's level: `unsupported` is facts, `style` is style, every other kind quality. The model gives none."""
    return FACTS if kind == "unsupported" else STYLE if kind == "style" else QUALITY


class ReviewNote(_Reply):
    sentence: str
    kind: Literal[NOTE_KINDS]                        # sent as the schema's enum of the eight
    why: str
    do: str


class ReadReply(_Reply):
    """The reviewer's reply, in read_text.md's order of keys: the text's key, the one point it makes, whether it answers
    the question, `redo` (one line, or empty) and the notes, each on one sentence copied from the draft."""
    key: str
    says: str
    answers: str
    redo: str
    notes: list[ReviewNote]


# The cold reader's fault lists, as a draft stored before issue 1273 holds them under `read.record`: the card reads them
# for those drafts (api.whole_read); nothing writes them since the reviewer gives notes.
FAULTS = ("untied", "unearned", "twice", "any_company", "off_question", "repeats", "too_much", "steps", "thin",
          "forced")
REVIEW = "review"                                    # a flag's `check` when the reviewer's note raised it


NOT_FOUND = "its sentence is not in the draft"      # a note whose copied sentence matches no sentence: reported only


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[\"'“”‘’]", "", str(text or "")).split()).strip(" .!?").casefold()


def note_at(note: dict, runs: list[dict]) -> int | None:
    """The number, from 1, of the run whose words hold the note's copied sentence (the brackets of both, quotation
    marks, spacing, case and the full stop aside), or, where none does, of the longest run the note holds whole, when the
    runs it holds are together more than half of its words: a note may copy several sentences at once (issue 2167), and
    a short sentence inside a longer copy is not taken for it. None when none is. A note the reviewer's reading placed
    (`placed`) is only where the words it was put on, its `on`, still stand (issue 2179)."""
    want = _norm(plain(note.get("on") or note.get("sentence") or ""))
    if not want:
        return None
    said = [_norm(plain(r["text"])) for r in runs]
    for n, r in enumerate(said, 1):
        if r and want in r:
            return n
    if note.get("on"):                               # its sentence changed or cut: never another it copied
        return None
    held = sorted({r for r in said if r and r in want}, key=lambda r: (-len(r.split()), said.index(r)))
    left = want
    for r in held:                                   # each run's words counted once, the longest first
        left = left.replace(r, " ", 1)
    count = lambda text: sum(any(c.isalnum() for c in w) for w in text.split())
    return said.index(held[0]) + 1 if held and 2 * count(left) < count(want) else None


def placed(note: dict, runs: list[dict]) -> dict:
    """The note with its sentence's number in the draft, `n` (`note_at`), and, where there is one, `on`: the words it is
    held to from then on, its own copied sentence, or the run it was put on when it copies several (issue 2179)."""
    n = note_at(note, runs)
    if n is None:
        return {**note, "n": None}
    copied, run = plain(note["sentence"]), plain(runs[n - 1]["text"])
    return {**note, "n": n, "on": copied if _norm(copied) in _norm(run) else run}


def note_flags(notes: list[dict], runs: list[dict], *, unplaced: bool = False) -> list[dict]:
    """The reviewer's notes as flags on the text's runs (issue 1273): each {n, check "review", note (its kind), level,
    why, do, sentence, kind, mend}, `kind` fails for a note of facts, which after two mends keeps the text from being
    typed (FABLE-REVIEW.md question 5a), and shown for quality and style, which block nothing. A note whose sentence the
    text no longer holds word for word is cleared and gives none. A note of facts whose sentence the text it was made on
    did not hold either (its `n`, as `read` gave it, is None) is not dropped (issue 2116): it is a flag on the whole
    text, `n` None, which fails it and is not sent to the mend pass, there being no sentence to mend. `unplaced` holds
    every note of facts the text no longer holds that way (`after_last_review`)."""
    out = []
    for note in notes or []:
        n = note_at(note, runs)
        level = level_of(note.get("kind"))
        why = " ".join(str(note.get("why") or "").split())
        if n is None:
            if level != FACTS or not (unplaced or ("n" in note and note["n"] is None)):
                continue
            why = f"{why} (the reviewer's note on {_said(note.get('sentence'))}, which the text does not hold in those words)"
        out.append({"n": n, "check": REVIEW, "note": note.get("kind"), "level": level, "why": why,
                    "do": " ".join(str(note.get("do") or "").split()), "sentence": note.get("sentence"),
                    "kind": "fails" if level == FACTS else "shown", "mend": n is not None})
    return out


def needs_last_review(notes: list[dict] | None, mended: dict) -> bool:
    """Whether a mended text is reviewed once more (issue 1273's fix round): the draft's review gave an
    `unsupported` note and the mends changed the text since. A pass that ran and changed nothing leaves the text that
    review read, and no second one is paid for (issue 2116)."""
    return any(level_of(n.get("kind")) == FACTS for n in notes or []) \
        and sentences(mended["body"]) != sentences(mended["before"])


def after_last_review(mended: dict, last: dict, notes: list[dict] | None = None) -> dict:
    """The mended text's flags once the last review has read it:
    an `unsupported` note stands only where the last review still names one in
    the text, a reworded sentence that keeps the claim included; every note of facts from the draft's review gives way
    to the last review's, and quality and style notes stand as before. After a last review that failed, nothing has read
    the mended sentences, so every note of facts of the draft's review, `notes`, stands: on its sentence where the text
    still holds it, else on the whole text (issue 2116)."""
    runs = mended["checked"]["runs"]
    kept = [f for f in mended["flags"] if not (f.get("check") == REVIEW and f.get("level") == FACTS)]
    failed = bool(last.get("failure")) or last.get("reply") is None
    facts = [n for n in (notes if failed else last.get("notes")) or [] if level_of(n.get("kind")) == FACTS]
    return {**mended, "flags": kept + note_flags(facts, runs, unplaced=failed)}


def _stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def calls_since(conn, before: int, job_id: int | None) -> list[int]:
    """The llm_call rows this job wrote past `before`, the last row there was before its call: the other lanes' and
    slots' processes write rows of their own meanwhile (issue 2116). With no job, the rows of no job."""
    return [r[0] for r in conn.execute("SELECT id FROM llm_call WHERE id > ? AND job_id IS ? ORDER BY id", (before, job_id))]


def _reply_fault(e: BaseException) -> bool:
    """A reply Python could not read, not a call that failed: the call was made whether or not a new llm_call row says
    so, since a bench's batch replays a reply whose row its batch already wrote (issue 1272)."""
    from pydantic import ValidationError
    return isinstance(e, (llm.InvalidReply, ValidationError))


def _keep_trailing(record: dict, got, **where) -> None:
    """A reply's words after its JSON object, kept in the record beside the call that sent them (issue 1272)."""
    if text := getattr(got, "trailing", ""):
        record.setdefault("trailing", []).append({**where, "llm_call_id": got.llm_call_id, "text": text})


def read(conn, text: dict, *, material: dict, company: str, title: str, posting: str | None, notes=None, others=None,
         job_id: int | None = None, model: str | None = None) -> dict:
    """The reviewer on one drafted text (issue 1273; docs/writer/dec15/): one call of read_text.md on the outside model,
    through llm.outside, never retried (rule 8), its reply parsed by ReadReply and kept whatever it says; Claude never
    reviews. `text` is {key, kind, label, help, limit, text}, the text with its brackets; nothing else of
    it is sent. `model` is policy.models.read_outside where None. A refused call, a failed one or a reply not the shape
    decides nothing: `failure` holds its reason, and the text goes on with no notes. Returns {key, prompt, model,
    prompt_hash, llm_call_id, at, tries, calls, problems, failure, reply, notes}: `notes` the reply's notes, each with
    its level, its sentence's number in the draft, None where none matches, reported in `problems`, and the words it is on
    (`placed`)."""
    record = {"key": text["key"], "prompt": READ_PROMPT, "model": model, "prompt_hash": None, "llm_call_id": None,
              "at": _stamp(), "reply": None, "tries": 0, "calls": [], "problems": [], "failure": None, "notes": []}
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    record["tries"] = 1
    try:
        model = model or llm.knob(llm.policy(), "models", llm.REVIEW_LINE)
        record["model"] = model
        fields = read_fields(text, material=material, company=company, title=title, posting=posting, notes=notes,
                             others=others)
        got = llm.outside(READ_PROMPT, conn=conn, job_id=job_id, model=model, fields=fields, reply=ReadReply)
    except Exception as e:                           # refused, failed or not the shape: decides nothing, never retried
        from jobagent import jobs
        if isinstance(e, (jobs.Defer, jobs.NeedsInput)) and job_id is not None:
            raise                                    # a job's budget or connection: the job's to handle, as any call's
        record["calls"] = calls_since(conn, before, job_id)
        record["llm_call_id"] = record["calls"][-1] if record["calls"] else None
        record["failure"] = {"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500]}
        return record
    record["calls"] = calls_since(conn, before, job_id)
    runs = sentences(text.get("text") or "")
    found = []
    for note in got.fields.get("notes") or []:
        found.append(placed({**note, "level": level_of(note["kind"])}, runs))
        if found[-1]["n"] is None:
            record["problems"].append(f"a {note['kind']} note copies a sentence the draft does not hold: "
                                      f"{note['sentence']!r}")
    record.update(reply=got.fields, model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id,
                  notes=found)
    return record


# ---------------------------------------------------------------- pass 1, the writer (DESIGN.md §4; issue 1165)

WRITE_PROMPT = "write_text"                          # pass 1 (DESIGN.md §4)
WRITER = "whole"                                     # drafted_by.writer of every text it writes (§18)
LETTER = "letter"
ANSWER = "answer"
LETTER_KIND = "cover letter"                         # a text's kind as {form} and {asked} say it (§4)
OUTCOMES = {ANSWER: ("draft", "gap", "his"), LETTER: ("draft",)}   # "A cover letter's outcome is `draft`" (§4)
JOB = "job"                                          # the bracket of a sentence about the job or the company alone
NONE_YET = "none yet"                                # {division} on the first call of a form (§4)
FOR_HIM_MOST = 2                                     # for_him: "At most two questions" (LETTER-DESIGN.md §5.4)
SHAPE_FAILED = "shape_failed"                        # a reply that parsed and failed its shape, twice
NO_SHEET = ("config/topics.yaml holds no sheet of how he tells his path (LETTER-DESIGN-REVISED.md §6): the letter's "
            "{sheet} is sent empty")
REVISION = ("The reply you gave to this request fails these checks:\n{problems}\nWrite the reply again, in the shape "
            "given above.")
CITE = re.compile(r"(?<!\[)\[(?!\[)([^\[\]\n]*)\](?!\])")   # a source bracket, never a [[YOURS: ...]] mark
GAP = re.compile(r"\[\[YOURS(?:, optional)?:[^\[\]]*\]\]")   # the user's part of a gap (§4, Three outcomes)


def ids(ledger: dict, topics: dict) -> dict:
    """{id: the projects it rests on}: every id the writer may cite or choose, as the material block shows it (§3, §4,
    What is true): `topic:<id>` for each telling sent, the user's own texts under their `topics.own_texts` ids, `interest:<id>`
    for each interest that is on, and `project:<id>` for each project of the record. Nothing else is on."""
    out = {f"topic:{t['id']}": list(t.get("projects") or []) for t in topics.get("topics") or []
           if topics_file.on(t) and not mindset.jobigent_alone(t)}
    out.update({tid: list(e["projects"]) for tid, e in topics_file.own_texts(topics).items()})
    out.update({f"interest:{i['id']}": [] for i in topics.get("interests") or [] if topics_file.on(i)})
    out.update({f"project:{pid}": [pid] for pid in mindset.view_projects(ledger, topics_file.withdrawn(topics))})
    return out


def sheet_field(topics: dict) -> str:
    """{sheet}: the claims of how the user tells the user's path, each with the user's own line as evidence (LETTER-DESIGN-REVISED.md §6),
    from the topics file's `sheet`, a list of {claim, evidence}. "" while the file holds none: never a default (rule 6),
    and `write` records NO_SHEET."""
    lines = []
    for e in topics.get("sheet") or []:
        lines.append(f"- {' '.join(str(e['claim']).split())}")
        lines.append(f"  his line: {_said(e['evidence'])}")
    return "\n".join(lines)


def wording_of(text: dict) -> str:
    """`letter` for the cover letter, by its kind or its form group, else `answer`."""
    return LETTER if text.get("kind") == LETTER_KIND or text.get("group") == "cover_letter" else ANSWER


def form_field(form: list[dict]) -> str:
    """{form}: every text the form asks for, one line each: its key, its kind and its label in quotation marks (§4)."""
    return "\n".join(f"- key: {t['key']}, kind: {t.get('kind') or 'question'}, label: {_said(t.get('label'))}"
                     for t in form) or NONE


def division_field(division: dict | None) -> str:
    """{division}: NONE_YET on the first call of a form; on later calls what the first returned: the job, the lead, what
    else, what does not lead, and each text's line (§4)."""
    if not division:
        return NONE_YET
    flat = lambda x: " ".join(str(x or "").split())   # noqa: E731

    def work(w: dict | None) -> str:
        w = w or {}
        return f"{', '.join(w.get('work') or []) or NONE}. {flat(w.get('why'))}".rstrip(". ") + "."

    lines = [f"job: {flat(division.get('job'))}", f"lead: {work(division.get('lead'))}",
             f"also: {work(division.get('also'))}", f"not leading: {flat(division.get('not_leading')) or NONE}",
             "each text:"]
    lines += [f"- {d['key']}: {flat(d.get('takes'))}" for d in division.get("division") or []]
    return "\n".join(lines)


def note_field(note: str | None) -> str:
    """{note}: the user's own instruction for a redraft, in quotation marks, or "none"."""
    return _said(note) if (note or "").strip() else NONE


def write_fields(text: dict, *, material: dict, posting: dict, notes, form, division, written, note=None,
                 revision=None, prompt: str | None = None, choice: dict | None = None) -> dict:
    """Every field of write_text.md's wording for `text`: the material block above the mark, the job, the form, the
    division, the texts already written and the one to write below it; {sheet} only in the letter's wording. `prompt`
    (issue 1329), the one-call writer's or the split writer's fields: neither takes {sheet}; the one-call writer's
    {division} is the choice its form's first call made (`choice_field`), and the split writer takes {choice} and
    {chosen}, the choice call's reply and the user's own text of what it chose (`chosen_field`), in place of {division}."""
    prompt = prompt or WRITE_PROMPT
    out = {**{k: material[k] for k in FIELDS}, "company": posting.get("company") or "the company",
           "title": posting.get("title") or "", "posting": mindset.posting_text(posting_jd(posting))["text"],
           "notes": notes_field(notes), "form": form_field(form), "division": division_field(division),
           "already": others_field(written), "asked": "\n".join(asked_lines(text)), "note": note_field(note),
           "revision": revision or NONE}
    if prompt == ONECALL_PROMPT:
        out["division"] = choice_field(division) if division else NONE_YET
    elif prompt == SPLIT_PROMPT:
        del out["division"]
        out.update(choice=choice_field(choice), chosen=chosen_field(choice, material, text["key"]))
    elif wording_of(text) == LETTER:
        out["sheet"] = material.get("sheet") or ""
    return out


def posting_jd(posting: dict) -> str:
    return posting.get("text") if posting.get("text") is not None else posting.get("jd") or ""


# ---------------------------------------------------------------- pass 1's reply (§4; LETTER-DESIGN-REVISED.md §4)

class _Part(_Reply):
    """A plan part that may come back empty: "" or null read as the part with nothing in it."""

    @model_validator(mode="before")
    @classmethod
    def _empty(cls, value):
        return {} if value in ("", None) else value


class Work(_Part):
    work: list[str] = Field(default_factory=list)
    why: str = ""


class Takes(_Reply):
    key: str
    takes: str


class RestsOn(_Part):
    ids: list[str] = Field(default_factory=list)
    what: str = ""


class Tie(_Part):
    need: str = ""
    quote: str = ""
    how: str = ""


class Choice(_Part):
    """The plan's choice (docs/writer/judgment/, issue 1213): what the text keeps and what it drops or says only at a
    high level, each with its reason."""
    keeps: str = ""
    drops: str = ""


class WriteReply(_Reply):
    """Pass 1's reply in §4's order of keys: the division's fields (filled only on a form's first call), the plan, then
    the text with its source brackets."""
    job: str = ""
    lead: Work = Field(default_factory=Work)
    also: Work = Field(default_factory=Work)
    not_leading: str = ""
    division: list[Takes] = Field(default_factory=list)
    key: str
    asks: str
    outcome: str
    his_why: str = ""
    his_quote: str = ""
    asks_for: list[str] = Field(default_factory=list)
    point: str = ""
    rests_on: RestsOn = Field(default_factory=RestsOn)
    choice: Choice = Field(default_factory=Choice)
    tie: Tie = Field(default_factory=Tie)
    end: str = ""
    text: str = ""


class Ids(_Part):
    ids: list[str] = Field(default_factory=list)
    what: str = ""


class ForHim(_Reply):
    missing: str
    why: str
    where: str


class LetterWriteReply(WriteReply):
    """The letter's reply: §4's, with the letter's plan fields of Dec 7 and Dec 9 (LETTER-DESIGN.md §5.4,
    LETTER-DESIGN-REVISED.md §4)."""
    wants: Ids
    not_his: list[str]
    for_him: list[ForHim]
    shows: Ids = Field(default_factory=Ids)          # may be empty since issue 1273: the second piece of evidence, if any
    brings: Ids = Field(default_factory=Ids)


DIVISION_KEYS = ("job", "lead", "also", "not_leading", "division")
LETTER_PLAN = ("wants", "not_his", "for_him", "shows", "brings")
PLAN = (*DIVISION_KEYS, "asks", "asks_for", "point", "rests_on", "choice", "tie", "end", *LETTER_PLAN)


def cited(text: str) -> list[list[str]]:
    """Each source bracket of the text, in order, as its list of ids. A [[YOURS: ...]] mark is none."""
    return [[i.strip() for i in m.split(",") if i.strip()] for m in CITE.findall(text or "")]


def stripped(text: str) -> str:
    """The text with its source brackets removed, as the user reads it (§4, What is true); [[YOURS: ...]] marks kept."""
    out = CITE.sub("", text or "")
    out = re.sub(r"[ \t]+([.,!?;:])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return "\n".join(line.strip() for line in out.strip().splitlines())


def sentences(text: str) -> list[dict]:
    """Each run of the text up to a source bracket with the ids the bracket names, and a last run with none; the
    paragraph of each (§4, What it stores: "each sentence with what it cites")."""
    out = []
    for n, para in enumerate(p for p in re.split(r"\n\s*\n", text or "") if p.strip()):
        at = 0
        for m in CITE.finditer(para):
            said = para[at:m.start()].strip()
            if said:
                out.append({"text": said, "cites": [i.strip() for i in m[1].split(",") if i.strip()], "paragraph": n})
            elif out and out[-1]["paragraph"] == n:   # two brackets in a row: both name the run before them
                out[-1]["cites"] += [i.strip() for i in m[1].split(",") if i.strip()]
            at = m.end()
        rest = para[at:].strip()
        if rest and not re.search(r"\w", rest) and out and out[-1]["paragraph"] == n:
            out[-1]["text"] += rest                  # "... more [job]." : the full stop ends the run before it
        elif rest:
            out.append({"text": rest, "cites": [], "paragraph": n})
    return out


KIND_ORDER = ("topic", "project", "interest")   # which kind a bare id takes when it names more than one


def own_ids(cites: list[str]) -> dict[str, str]:
    """{the id without its kind: the id} of what a sentence cites, the first where two share it: what a mend's bare id
    names before `id_fixer` picks among kinds, since the mend keeps its sentence's bracket (issue 2116)."""
    out: dict[str, str] = {}
    for i in cites:
        if ":" in i:
            out.setdefault(i.split(":", 1)[1], i)
    return out


def id_fixer(known, changed: list[dict] | None = None):
    """The function that spells one id as `known` spells it: an id written without its kind, as `Marlpit` for
    `project:Marlpit`, becomes the one id of `known` that ends in `:<id>`, or, where it ends more than one, the first of
    KIND_ORDER's kinds among them (Dec 13: `Marlpit` is a telling and a project); an id that names none is left as it is.
    Each id it changes is added once to `changed`, when given, as {from, to}."""
    tails: dict[str, list[str]] = {}
    for k in known:
        if ":" in k:
            tails.setdefault(k.split(":", 1)[1], []).append(k)

    def spelled(i: str) -> str:
        if i in known or i == JOB or not tails.get(i):
            return i
        if len(tails[i]) == 1:
            return tails[i][0]
        for kind in KIND_ORDER:                      # a story and a project share a name: the story, then the project
            if f"{kind}:{i}" in tails[i]:
                return f"{kind}:{i}"
        return i

    def fix(i: str) -> str:
        to = spelled(i)
        if changed is not None and to != i and {"from": i, "to": to} not in changed:
            changed.append({"from": i, "to": to})
        return to
    return fix


def resolve_ids(reply: dict, known: dict, changed: list[dict] | None = None) -> dict:
    """The reply with each id written without its kind given its kind (`id_fixer`, which adds what it changed to
    `changed`), in the plan's id lists and in the text's brackets; an id that names none is left for the shape check to
    name (Dec 13: the first blind run named its work bare, and both replies were thrown out), and a bracket none of whose
    ids change stays as it was written. Only how an id is spelled changes: nothing is chosen, added or dropped."""
    fix = id_fixer(known, changed)

    def bracket(m: re.Match) -> str:
        was = [i.strip() for i in m[1].split(",") if i.strip()]
        now = [fix(i) for i in was]
        return m[0] if now == was else "[" + ", ".join(now) + "]"
    out = dict(reply)
    for k in ("rests_on", "wants", "shows", "brings"):
        if isinstance(out.get(k), dict) and isinstance(out[k].get("ids"), list):
            out[k] = {**out[k], "ids": [fix(i) for i in out[k]["ids"]]}
    for k in ("lead", "also"):
        if isinstance(out.get(k), dict) and isinstance(out[k].get("work"), list):
            out[k] = {**out[k], "work": [fix(i) for i in out[k]["work"]]}
    if isinstance(out.get("weighed"), list):         # the choice's (issue 1329): each weighed piece, each division line
        out["weighed"] = [{**w, "work": fix(w["work"])} if isinstance(w, dict) and isinstance(w.get("work"), str) else w
                          for w in out["weighed"]]
    if isinstance(out.get("division"), list):
        out["division"] = [{**d, "work": [fix(i) for i in d["work"]]} if isinstance(d, dict)
                           and isinstance(d.get("work"), list) else d for d in out["division"]]
    if isinstance(out.get("text"), str):
        out["text"] = CITE.sub(bracket, out["text"])
    return out


PLAN_LISTS = (("rests_on", "ids"), ("lead", "work"), ("also", "work"))   # the plan's id lists (issue 1314)
LETTER_LISTS = (("wants", "ids"), ("shows", "ids"), ("brings", "ids"))  # and a letter's
MUST_HOLD = ("rests_on.ids",)                       # a list the drop may not leave empty: that still fails the reply
UNKNOWN_ID = "no id of his material that is on"


def dropped_ids(reply: dict, known: dict, wording: str) -> list[dict]:
    """The ids a plan list names that are no id of the user's material that is on (`known`), each {list, id, reason}: dropped
    from their list before the reply is used, never a failure (issue 1314; Dec 16, `wants:product` in a letter's
    `rests_on.ids`). Only the text's brackets bind a sentence to the user's material, and they are not read here. A list the
    drop would leave empty where it must hold one (`MUST_HOLD`, a draft's `rests_on.ids`) is left whole, for
    `shape_problems` to fail as before. `job` is an id of `rests_on.ids`, as before."""
    out = []
    for part, key in PLAN_LISTS + (LETTER_LISTS if wording == LETTER else ()):
        holder = reply.get(part)
        named = holder.get(key) if isinstance(holder, dict) else None
        if not isinstance(named, list):
            continue
        where = f"{part}.{key}"
        bad = list(dict.fromkeys(i for i in named if i not in known and not (part == "rests_on" and i == JOB)))
        if not bad or (where in MUST_HOLD and not [i for i in named if i not in bad]):
            continue
        out += [{"list": where, "id": i, "reason": UNKNOWN_ID} for i in bad]
    return out


def without_dropped(reply: dict, dropped: list[dict]) -> dict:
    """The reply with each of `dropped_ids`' ids taken out of its list; nothing else changes."""
    out = dict(reply)
    for where in dict.fromkeys(d["list"] for d in dropped):
        part, key = where.split(".", 1)
        gone = {d["id"] for d in dropped if d["list"] == where}
        out[part] = {**out[part], key: [i for i in out[part][key] if i not in gone]}
    return out


def shape_problems(reply: dict, *, text: dict, known: dict, posting: str, form: list[dict], first: bool,
                   choice: bool = True) -> list[str]:
    """Python's checks of pass 1's reply, its shape alone (issue 1165, build item 3; §4, What Python checks on the reply),
    each in plain words; [] when it passes. `known` is `ids`, `posting` the posting's text as sent, `form` the form's
    texts, `first` whether this call divides the material, `choice` whether the prompt sent asks for the plan's choice
    (issue 1213: a draft or a gap says what it keeps; the wording of Dec 12, kept for the bench, asks for none)."""
    wording = wording_of(text)
    out = []
    if reply.get("key") != text["key"]:
        out.append(f"key is {reply.get('key')!r}, and the text to write is {text['key']!r}")
    outcome = reply.get("outcome")
    if outcome not in OUTCOMES[wording]:
        out.append(f"outcome is {outcome!r}, not one of {', '.join(OUTCOMES[wording])}")
    body = (reply.get("text") or "").strip()
    if outcome == "his":
        if body:
            out.append("a his outcome has no text")
        question = f"{text.get('label') or ''}\n{text.get('help') or ''}"
        if not mindset.quote_found(reply.get("his_quote") or "", question):
            out.append(f"his_quote ({_said(reply.get('his_quote'))}) is not words of the question as they stand")
    elif outcome in OUTCOMES[wording] and not body:
        out.append(f"a {outcome} outcome has a text")
    if choice and outcome in ("draft", "gap") and not str((reply.get("choice") or {}).get("keeps") or "").strip():
        out.append("choice.keeps is empty: say what the text keeps and why")
    if outcome == "gap" and not GAP.search(body):
        out.append("a gap outcome holds a [[YOURS: what is needed]] mark where his part goes")
    chosen = [i for i in (reply.get("rests_on") or {}).get("ids") or [] if i != JOB]
    lists = {"rests_on.ids": chosen, "lead.work": (reply.get("lead") or {}).get("work") or [],
             "also.work": (reply.get("also") or {}).get("work") or []}
    if wording == LETTER:
        lists.update({f"{k}.ids": (reply.get(k) or {}).get("ids") or [] for k in ("wants", "shows", "brings")})
    lists["the text's brackets"] = [i for b in cited(body) for i in b if i != JOB]
    dropped = {(d["list"], d["id"]) for d in dropped_ids(reply, known, wording)}   # dropped, not failed (issue 1314)
    for where, named in lists.items():
        out += [f"{where} names {i!r}, which is {UNKNOWN_ID}: an id is written with its kind, as "
                f"the material shows it (topic:payments, project:Gannet, interest:whole-system, jobigent:why)"
                for i in named if i not in known and (where, i) not in dropped]
    quote = (reply.get("tie") or {}).get("quote") or ""
    if quote.strip() and not mindset.quote_found(quote, posting):
        out.append(f"tie.quote ({_said(quote)}) is not words of the posting as they stand")
    if wording == LETTER:
        asks = reply.get("for_him") or []
        if len(asks) > FOR_HIM_MOST:
            out.append(f"for_him holds {len(asks)} questions, and at most {FOR_HIM_MOST}")
        out += [f"for_him[{n}].why ({_said(a.get('why'))}) is not words of the posting as they stand"
                for n, a in enumerate(asks) if not mindset.quote_found(a.get("why") or "", posting)]
    if first:
        keys = [d.get("key") for d in reply.get("division") or []]
        wanted = [t["key"] for t in form]
        if sorted(keys) != sorted(wanted):
            out.append(f"division gives lines for {', '.join(map(str, keys)) or 'no text'}, and it has one line for "
                       f"every text of the form: {', '.join(wanted)}")
    return list(dict.fromkeys(out))


def asks_choice(wording: str) -> bool:
    """Whether write_text.md as it is loaded asks, in this wording, for the plan's `choice` (issue 1213): the live prompt
    does not since issue 1233, being the wording of Dec 12 again; the brief's of Dec 13, which `cli bench-whole --prompts
    dec13` sends, does."""
    path = llm._FILES.get().get(WRITE_PROMPT) or llm.PROMPTS / f"{WRITE_PROMPT}.md"
    return _asks_choice(path, path.stat().st_mtime_ns, wording)


@functools.lru_cache(maxsize=16)
def _asks_choice(path: Path, changed_at: int, wording: str) -> bool:
    """`asks_choice` of the file at `path`, read once for each version of it and wording (issue 2116)."""
    return '"choice"' in llm.select_variant(llm.load(WRITE_PROMPT)[1], wording)


def outside_ids(reply: dict) -> list[str]:
    """The ids a bracket names outside rests_on.ids: reported, never a failure (§4, What Python reports). Named
    `outside_ids` since issue 1197, whose `outside` is the outside reader."""
    chosen = set((reply.get("rests_on") or {}).get("ids") or [])
    return list(dict.fromkeys(i for b in cited(reply.get("text") or "") for i in b if i != JOB and i not in chosen))


def _send(conn, job_id, reply_model, wording: str, f: dict, lean: bool = False, prompt: str | None = None):
    """One call of write_text.md in `wording`, every field named; {sheet} only in the letter's; `lean`, its lean blocks
    in place of its full ones (Test 0b, issue 1168). `prompt`, the one-call or the split writer (issue 1329), each
    with the fields `write_fields` made for it."""
    if prompt == ONECALL_PROMPT:
        return llm.call("write_text_onecall", conn=conn, job_id=job_id, reply=reply_model, wording=wording,
                        record=f["record"], tellings=f["tellings"], own=f["own"], jobigent=f["jobigent"],
                        interests=f["interests"], rewrites=f["rewrites"], voice=f["voice"], company=f["company"],
                        title=f["title"], posting=f["posting"], notes=f["notes"], form=f["form"], division=f["division"],
                        already=f["already"], asked=f["asked"], note=f["note"], revision=f["revision"])
    if prompt == SPLIT_PROMPT:
        return llm.call("write_text_split", conn=conn, job_id=job_id, reply=reply_model, wording=wording,
                        record=f["record"], tellings=f["tellings"], own=f["own"], jobigent=f["jobigent"],
                        interests=f["interests"], rewrites=f["rewrites"], voice=f["voice"], company=f["company"],
                        title=f["title"], posting=f["posting"], notes=f["notes"], form=f["form"], choice=f["choice"],
                        chosen=f["chosen"], already=f["already"], asked=f["asked"], note=f["note"],
                        revision=f["revision"])
    if wording == LETTER:
        return llm.call("write_text", conn=conn, job_id=job_id, reply=reply_model, wording=wording, lean=lean,
                        record=f["record"], tellings=f["tellings"], own=f["own"], jobigent=f["jobigent"],
                        interests=f["interests"], rewrites=f["rewrites"], voice=f["voice"], company=f["company"],
                        title=f["title"], posting=f["posting"], notes=f["notes"], form=f["form"], division=f["division"],
                        already=f["already"], asked=f["asked"], note=f["note"], revision=f["revision"], sheet=f["sheet"])
    return llm.call("write_text", conn=conn, job_id=job_id, reply=reply_model, wording=wording, lean=lean,
                    record=f["record"], tellings=f["tellings"], own=f["own"], jobigent=f["jobigent"],
                    interests=f["interests"], rewrites=f["rewrites"], voice=f["voice"], company=f["company"],
                    title=f["title"], posting=f["posting"], notes=f["notes"], form=f["form"], division=f["division"],
                    already=f["already"], asked=f["asked"], note=f["note"], revision=f["revision"])


def write(conn, field_or_letter: dict, *, material: dict, posting: dict, notes, form: list[dict], division: dict | None,
          written: list[dict] | None, note: str | None = None, second_try: str | None = None,
          job_id: int | None = None, lean: bool = False, tries: int = CALLS, prompt: str | None = None,
          choice: dict | None = None) -> dict:
    """Pass 1 on one text (DESIGN.md §4): one call of write_text.md in the text's wording, its reply parsed and its shape
    checked (`shape_problems`). `field_or_letter` is {key, kind, label, help, limit}; `material` is `material(...)`;
    `posting` {company, title, text}; `form` every text of the form, in its order, each {key, kind, label}; `division`
    None on the form's first call, which then returns one, and on later calls the first call's; `written` the texts
    already written, {key, text}; `note` the user's note on a redraft; `second_try` what a caller's second try is told. A reply
    not the schema, or one that fails its shape, is asked once more, told what failed in {revision} (rule 8); a second
    leaves `failure` SHAPE_FAILED or NOT_PARSED and the text the user's. A failed call raises and is not retried. `lean`
    sends the prompt's lean blocks, the lines code and Jev can check taken out: Test 0b's second run alone (§14).
    `tries`, the calls it may make: one for the reviewer's redraft, which adds at most one writer call a text (issue
    1273), a reply that fails then keeping the first draft.

    Returns {key, prompt, wording, effort, reply, model, prompt_hash, llm_call_id, at, tries, calls, problems, failure,
    text, sentences, outside_ids, projects, division, missing, dropped_ids, resolved}: `text` with its brackets removed, `division` the one this call made on
    a form's first call, `missing` what the run had to send empty (the sheet, while config/topics.yaml holds none),
    `dropped_ids` the unknown ids taken out of the last reply's plan lists (`dropped_ids`, issue 1314), its `reply`
    without them, and `resolved` the ids the last reply wrote without their kind, each {from, to} (`id_fixer`), its
    `reply` holding them as resolved.

    `prompt` (issue 1329, docs/writer/dec17/; cli bench-whole round 5d alone, nothing live): ONECALL_PROMPT, the new
    wording in one call, whose form's first call makes the choice as the live one divides the material, its reply
    holding the choice's keys (`choice_problems` on it), and later calls reading it in {division}; or SPLIT_PROMPT, the
    writer that takes the choice call's reply, `choice` (`select`), and divides nothing."""
    text = field_or_letter
    prompt = prompt or WRITE_PROMPT
    wording = wording_of(text)
    first = division is None and prompt != SPLIT_PROMPT
    fields = write_fields(text, material=material, posting=posting, notes=notes, form=form, division=division,
                          written=written, note=note, revision=second_try, prompt=prompt, choice=choice)
    reply_model = REPLY_MODELS[(prompt, wording)]
    record = {"key": text["key"], "prompt": prompt, "wording": wording,
              "effort": (llm.policy().get("effort") or {}).get(WRITE_PROMPT), "reply": None, "tries": 0, "calls": [],
              "problems": [], "failure": None, "text": None, "sentences": [], "outside_ids": [], "projects": [],
              "division": None, "missing": [NO_SHEET] if prompt == WRITE_PROMPT and wording == LETTER
                                                         and not fields.get("sheet") else [],
              "dropped_ids": [], "resolved": []}
    known = material.get("ids") or {}
    choice_asked = asks_choice(wording) if prompt == WRITE_PROMPT else False
    for _ in range(tries):
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        record["tries"] += 1
        try:
            got = _send(conn, job_id, reply_model, wording, fields, lean, prompt)
        except ValueError as e:                      # a reply not the schema; one raised before any call is not
            made = calls_since(conn, before, job_id)
            if not made and not _reply_fault(e):   # a bench replay writes no row (issue 1272)
                raise
            record["calls"] += made
            said = "; ".join(line.strip() for line in str(e).splitlines()[:7] if line.strip())
            problems, reason = [f"the reply is not the schema: {said[:600]}"], NOT_PARSED
        else:
            record["calls"] += calls_since(conn, before, job_id)
            resolved: list[dict] = []
            reply = resolve_ids(got.fields, known, resolved)
            dropped = dropped_ids(reply, known, wording)   # a plan list's unknown id: dropped and kept (issue 1314)
            reply = without_dropped(reply, dropped)
            record.update(reply=reply, dropped_ids=dropped, resolved=resolved, model=got.model, prompt_hash=got.prompt_hash,
                          llm_call_id=got.llm_call_id, at=_stamp())
            _keep_trailing(record, got)
            problems, reason = shape_problems(reply, text=text, known=known, posting=fields["posting"], form=form,
                                              first=first, choice=choice_asked), SHAPE_FAILED
            if prompt == ONECALL_PROMPT and first:   # the choice made in this call (issue 1329)
                problems = list(dict.fromkeys(problems + choice_problems(reply, known=known, posting=fields["posting"],
                                                                         form=form)))
            if not problems:
                body = reply.get("text") or ""
                said = {i for s in sentences(body) for i in s["cites"]}
                record.update(problems=[], text=stripped(body) or None, sentences=sentences(body),
                              outside_ids=outside_ids(reply), projects=sorted({p for i in said for p in known.get(i, [])}),
                              division=({k: reply.get(k) for k in CHOICE_KEYS} if prompt == ONECALL_PROMPT
                                        else {k: reply[k] for k in DIVISION_KEYS}) if first else None)
                return record
        record["problems"] = problems
        fields["revision"] = REVISION.format(problems="\n".join(f"- {p}" for p in problems))
    record["failure"] = {"reason": reason, "problems": record["problems"]}
    return record


# ---------------------------------------------------------------- the three-way test's writers (issue 1329)
#
# docs/writer/dec17/ (Fable, Dec 16 and 17): the choice made by its own call, one an application,
# before any text (select_text.md, SPLIT.md), the writer that takes it (write_text_split.md), the same new wording in one
# call (write_text_onecall.md), and the letter's new review (read_letter.md on the outside model, then revise_letter.md,
# REVIEW.md). cli bench-whole round 5d alone calls them; nothing live does.

SELECT_PROMPT = "select_text"                        # the choice, one call an application (SPLIT.md)
SPLIT_PROMPT = "write_text_split"                    # the writer that takes the choice (column B)
ONECALL_PROMPT = "write_text_onecall"                # the new wording in one call (column A2)
READ_LETTER_PROMPT = "read_letter"                   # the letter's reader, on the outside model (REVIEW.md)
REVISE_PROMPT = "revise_letter"                      # the writer's one look at the reader's comments (REVIEW.md)
CHOICE_KEYS = ("job", "passages", "weighed", "lead", "also", "not_leading", "not_his", "division")
COMMENTS_KEPT = 3                                    # "Python keeps the first three" (REVIEW.md)
WHOLE_LETTER = "whole letter"                        # a comment's `about` when it is on no one sentence
NOT_IN_LETTER = "its sentence is not in the letter"  # a comment dropped: its `about` is not in the letter
CUT_LINE = ("The form allows {limit}, and this letter is over it: {over}. Cut whole sentences until it fits. Every "
            "sentence that stays stays word for word.")   # {must}: the one line Python writes (REVIEW.md, the limit)


class Weighed(_Reply):
    model_config = ConfigDict(extra="ignore", populate_by_name=True, serialize_by_alias=True)
    work: str = ""
    proves: str = ""
    not_: str = Field("", alias="not")


class DivisionLine(_Reply):
    key: str
    work: list[str] = Field(default_factory=list)
    takes: str = ""


class SelectReply(_Reply):
    """select_text.md's reply (SPLIT.md, What passes from the choice to the writer): the reasons before the choice."""
    job: str = ""
    passages: list[str] = Field(default_factory=list)
    weighed: list[Weighed] = Field(default_factory=list)
    lead: Work = Field(default_factory=Work)
    also: Work = Field(default_factory=Work)
    not_leading: str = ""
    not_his: list[str] = Field(default_factory=list)
    division: list[DivisionLine] = Field(default_factory=list)


class SplitReply(_Reply):
    """write_text_split.md's answer reply: no choice of its own, `changed` when it left the choice, `missing` a gap's."""
    key: str
    asks: str = ""
    asks_for: list[str] = Field(default_factory=list)
    outcome: str
    missing: list[str] = Field(default_factory=list)
    his_why: str = ""
    his_quote: str = ""
    changed: str = ""
    point: str = ""
    rests_on: RestsOn = Field(default_factory=RestsOn)
    tie: Tie = Field(default_factory=Tie)
    end: str = ""
    text: str = ""


class SplitLetterReply(SplitReply):
    for_him: list[ForHim] = Field(default_factory=list)


class OnecallReply(SplitReply):
    """write_text_onecall.md's answer reply: the choice's keys, filled on a form's first call, then the split's."""
    job: str = ""
    passages: list[str] = Field(default_factory=list)
    weighed: list[Weighed] = Field(default_factory=list)
    lead: Work = Field(default_factory=Work)
    also: Work = Field(default_factory=Work)
    not_leading: str = ""
    not_his: list[str] = Field(default_factory=list)
    division: list[DivisionLine] = Field(default_factory=list)


class OnecallLetterReply(OnecallReply):
    for_him: list[ForHim] = Field(default_factory=list)


REPLY_MODELS = {(WRITE_PROMPT, ANSWER): WriteReply, (WRITE_PROMPT, LETTER): LetterWriteReply,
                (ONECALL_PROMPT, ANSWER): OnecallReply, (ONECALL_PROMPT, LETTER): OnecallLetterReply,
                (SPLIT_PROMPT, ANSWER): SplitReply, (SPLIT_PROMPT, LETTER): SplitLetterReply}


def choice_field(choice: dict | None) -> str:
    """{choice} of the split writer, and the one-call writer's {division} on a form's later texts (issue 1329): the job,
    the passages it rests on, each weighed piece, the lead and what else, what does not lead, what is not the user's, and each
    text's line with its work (SPLIT.md, What passes from the choice to the writer, item 1)."""
    if not choice:
        return NONE
    flat = lambda x: " ".join(str(x or "").split())   # noqa: E731

    def work(w: dict | None) -> str:
        w = w or {}
        return f"{', '.join(w.get('work') or []) or NONE}. {flat(w.get('why'))}".rstrip(". ") + "."

    lines = [f"job: {flat(choice.get('job'))}", "passages of the posting:"]
    lines += [f"- {_said(p)}" for p in choice.get("passages") or []] or [f"- {NONE}"]
    lines.append("weighed:")
    lines += [f"- {w.get('work')}: proves {flat(w.get('proves')) or NONE}; does not prove {flat(w.get('not')) or NONE}"
              for w in choice.get("weighed") or []] or [f"- {NONE}"]
    lines += [f"lead: {work(choice.get('lead'))}", f"also: {work(choice.get('also'))}",
              f"not leading: {flat(choice.get('not_leading')) or NONE}",
              f"not his: {'; '.join(flat(x) for x in choice.get('not_his') or []) or NONE}", "each text:"]
    lines += [f"- {d['key']}: {flat(d.get('takes'))} (work: {', '.join(d.get('work') or []) or NONE})"
              for d in choice.get("division") or []]
    return "\n".join(lines)


def chosen_ids(choice: dict | None, key: str | None = None) -> list[str]:
    """The ids the choice names for a text: the lead, what else, and the work of the text's own division line (of every
    line with no `key`), in that order, each once, never `job`."""
    choice = choice or {}
    ids = [*((choice.get("lead") or {}).get("work") or []), *((choice.get("also") or {}).get("work") or [])]
    ids += [i for d in choice.get("division") or [] if key is None or d.get("key") == key for i in d.get("work") or []]
    return [i for i in dict.fromkeys(ids) if i != JOB]


def piece_text(sid: str, material: dict) -> str | None:
    """One id's text as the material block above the mark gives it, copied from it (SPLIT.md, item 2: "No summary stands
    in for a source"): a telling's block, a project's section of the record, an interest's entry, one of the user's texts'
    line; None for an id the block does not hold."""
    if sid.startswith("topic:"):
        return next((b for b in (material.get("tellings") or "").split("\n\n")
                     if b.splitlines() and b.splitlines()[0] == f"id: {sid[6:]}"), None)
    if sid.startswith("project:"):
        m = re.search(rf"^#### {re.escape(sid[8:])}\n.*?(?=^#### |\Z)", material.get("record") or "", re.S | re.M)
        return m[0].rstrip() if m else None
    if sid.startswith("interest:"):
        m = re.search(rf"^- {re.escape(sid[9:])}: .*?(?=^- |\Z)", material.get("interests") or "", re.S | re.M)
        return m[0].rstrip() if m else None
    for part in ("own", "jobigent"):
        for line in (material.get(part) or "").splitlines():
            if re.match(rf"- {re.escape(sid)}(?=[: (])", line):
                return line
    return None


def chosen_field(choice: dict | None, material: dict, key: str | None = None) -> str:
    """{chosen} of the split writer (issue 1329): the user's own text for each id the choice names for this text
    (`chosen_ids`), copied by Python from the material block under the same id (`piece_text`)."""
    out = [f"### {sid}\n{text}" for sid in chosen_ids(choice, key) if (text := piece_text(sid, material))]
    return "\n\n".join(out) or NONE


def choice_problems(reply: dict, *, known: dict, posting: str, form: list[dict]) -> list[str]:
    """Python's checks of a choice (SPLIT.md, Validation; ACCEPTED.md: "ids exist, passages are copied"), each in plain
    words, [] when it passes: the lead names one piece at least, every id of the lead, what else, the weighed pieces and
    the division lines is one of the user's material that is on, every passage stands in the posting as it is, and the
    division has one line for every text of the form."""
    out = []
    if not [i for i in (reply.get("lead") or {}).get("work") or [] if i != JOB]:
        out.append("lead.work is empty: name the one piece of work this application rests on most")
    lists = {"lead.work": (reply.get("lead") or {}).get("work") or [],
             "also.work": (reply.get("also") or {}).get("work") or [],
             "weighed": [w.get("work") for w in reply.get("weighed") or [] if isinstance(w, dict)],
             "division": [i for d in reply.get("division") or [] if isinstance(d, dict) for i in d.get("work") or []]}
    for where, named in lists.items():
        out += [f"{where} names {i!r}, which is {UNKNOWN_ID}: an id is written with its kind, as the material shows it "
                f"(topic:payments, project:Gannet, interest:whole-system, jobigent:why)"
                for i in dict.fromkeys(named) if i not in known and i != JOB]
    out += [f"passages holds {_said(p)}, which is not words of the posting as they stand"
            for p in reply.get("passages") or [] if not mindset.quote_found(p, posting)]
    keys = [d.get("key") for d in reply.get("division") or [] if isinstance(d, dict)]
    wanted = [t["key"] for t in form]
    if sorted(map(str, keys)) != sorted(wanted):
        out.append(f"division gives lines for {', '.join(map(str, keys)) or 'no text'}, and it has one line for every "
                   f"text of the form: {', '.join(wanted)}")
    return list(dict.fromkeys(out))


def select_fields(*, material: dict, posting: dict, notes, form: list[dict], note: str | None = None) -> dict:
    """Every field of select_text.md: the material block above the mark, the job, the notes, the form and the user's note."""
    return {**{k: material[k] for k in FIELDS}, "company": posting.get("company") or "the company",
            "title": posting.get("title") or "", "posting": mindset.posting_text(posting_jd(posting))["text"],
            "notes": notes_field(notes), "form": form_field(form), "note": note_field(note)}


def select(conn, *, material: dict, posting: dict, notes, form: list[dict], note: str | None = None,
           job_id: int | None = None, tries: int = CALLS) -> dict:
    """The choice (SPLIT.md; issue 1329): one call of select_text.md for an application, before any text of it, its
    reply parsed by SelectReply, its ids spelled as the material spells them (`resolve_ids`) and held to
    `choice_problems`. A reply not the schema, or one that fails them, is asked once more, told what failed after the
    prompt (llm.call's `followup`, since the prompt has no {revision}); a second leaves `failure` and no choice (rule 8).
    A failed call raises. Returns {prompt, reply, model, prompt_hash, llm_call_id, at, tries, calls, problems, failure,
    choice}, `choice` the reply that passed, None when none did."""
    fields = select_fields(material=material, posting=posting, notes=notes, form=form, note=note)
    known = material.get("ids") or {}
    record = {"prompt": SELECT_PROMPT, "reply": None, "model": None, "prompt_hash": None, "llm_call_id": None,
              "at": _stamp(), "tries": 0, "calls": [], "problems": [], "failure": None, "choice": None}
    followup = None
    for _ in range(tries):
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        record["tries"] += 1
        try:
            f = fields
            got = llm.call("select_text", conn=conn, job_id=job_id, reply=SelectReply, followup=followup,
                           record=f["record"], tellings=f["tellings"], own=f["own"], jobigent=f["jobigent"],
                           interests=f["interests"], rewrites=f["rewrites"], voice=f["voice"], company=f["company"],
                           title=f["title"], posting=f["posting"], notes=f["notes"], form=f["form"], note=f["note"])
        except ValueError as e:
            made = calls_since(conn, before, job_id)
            if not made and not _reply_fault(e):
                raise
            record["calls"] += made
            said = "; ".join(line.strip() for line in str(e).splitlines()[:7] if line.strip())
            problems, reason = [f"the reply is not the schema: {said[:600]}"], NOT_PARSED
        else:
            record["calls"] += calls_since(conn, before, job_id)
            reply = resolve_ids(got.fields, known)
            record.update(reply=reply, model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id,
                          at=_stamp())
            _keep_trailing(record, got)
            problems, reason = choice_problems(reply, known=known, posting=fields["posting"], form=form), SHAPE_FAILED
            if not problems:
                record.update(problems=[], choice=reply)
                return record
        record["problems"] = problems
        followup = REVISION.format(problems="\n".join(f"- {p}" for p in problems))
    record["failure"] = {"reason": reason, "problems": record["problems"]}
    return record


# ---- the letter's new review (REVIEW.md, TEST-ADDITION.md)

class LetterComment(_Reply):
    about: str = ""
    comment: str = ""


class ReadLetterReply(_Reply):
    comments: list[LetterComment] = Field(default_factory=list)


class Took(_Reply):
    n: int | None = None                             # the comment it is on, by its number in {comments} (issue 2156)
    took: bool = False
    why: str = ""


class ReviseReply(_Reply):
    comments: list[Took] = Field(default_factory=list)
    keep: bool = True
    body: str = ""


def comments_kept(comments: list[dict], letter: str) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): the reader's comments in order, one whose `about` is neither "whole letter" nor words of the
    letter dropped, and the first COMMENTS_KEPT of the rest kept (read_letter.md's notes)."""
    kept, dropped = [], []
    for c in comments:
        about = " ".join(str(c.get("about") or "").split())
        if _norm(about) != WHOLE_LETTER and not (about and mindset.quote_found(about.rstrip(".!?"), letter)):
            dropped.append({**c, "why": NOT_IN_LETTER})
        elif len(kept) >= COMMENTS_KEPT:
            dropped.append({**c, "why": f"past the first {COMMENTS_KEPT}"})
        else:
            kept.append({"about": about, "comment": " ".join(str(c.get("comment") or "").split())})
    return kept, dropped


def read_letter(conn, body: str, *, company: str, title: str, posting: str | None, model: str | None = None,
                job_id: int | None = None) -> dict:
    """The letter's reader (REVIEW.md; issue 1329): one call of read_letter.md on the outside model through llm.outside,
    never retried and never repeated (rule 8), reading the posting and the letter as the company reads it, its brackets
    removed, and nothing of the user's record. A refused call, a failed one or a reply not the shape leaves `failure` and no
    comment. Returns {prompt, model, prompt_hash, llm_call_id, at, calls, failure, reply, comments, dropped}."""
    record = {"prompt": READ_LETTER_PROMPT, "model": model, "prompt_hash": None, "llm_call_id": None, "at": _stamp(),
              "calls": [], "failure": None, "reply": None, "comments": [], "dropped": []}
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    letter = stripped(body)
    try:
        model = model or llm.knob(llm.policy(), "models", llm.REVIEW_LINE)
        record["model"] = model
        got = llm.outside(READ_LETTER_PROMPT, conn=conn, job_id=job_id, model=model, reply=ReadLetterReply,
                          fields={"company": company or "the company", "title": title or "",
                                  "posting": mindset.posting_text(posting or "")["text"], "letter": letter})
    except Exception as e:                           # refused, failed or not the shape: decides nothing, never retried
        from jobagent import jobs
        if isinstance(e, (jobs.Defer, jobs.NeedsInput)) and job_id is not None:
            raise
        record["calls"] = calls_since(conn, before, job_id)
        record["llm_call_id"] = record["calls"][-1] if record["calls"] else None
        record["failure"] = {"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500]}
        return record
    record["calls"] = calls_since(conn, before, job_id)
    kept, dropped = comments_kept(got.fields.get("comments") or [], letter)
    record.update(model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id, reply=got.fields,
                  comments=kept, dropped=dropped)
    return record


# ---- round 5e's fact check and reading note (docs/writer/dec17/facts/; issue 1342)

READ_FACTS_PROMPT = "read_facts"                     # the fact check, on the outside model (facts/DESIGN.md)
READ_STYLE_PROMPT = "read_style"                     # the reading note, on the outside model (facts/DESIGN.md, 6:36 PM)
FINDINGS_KEPT = 5                                    # "Python ... keeps the first five" (read_facts.md)
STYLE_KEPT = 3                                       # "Python keeps the first three" (read_style.md)
NO_PARAGRAPH = "the letter has no such paragraph"    # a note dropped: its "paragraph N" is past the letter's last
PARAGRAPH = re.compile(r"paragraph (\d+)", re.I)


class FactFinding(_Reply):
    sentence: str = ""
    claim: str = ""
    against: str = ""
    problem: str = ""


class ReadFactsReply(_Reply):
    findings: list[FactFinding] = Field(default_factory=list)


class StyleNote(_Reply):
    about: str = ""
    note: str = ""


class ReadStyleReply(_Reply):
    notes: list[StyleNote] = Field(default_factory=list)


def paragraphs(letter: str) -> list[str]:
    """The letter's paragraphs, as blank lines part them."""
    return [p for p in re.split(r"\n\s*\n", letter or "") if p.strip()]


def _in_letter(sentence: str, letter: str) -> bool:
    return bool(sentence) and mindset.quote_found(sentence.rstrip(".!?"), letter)


def findings_kept(findings: list[dict], letter: str) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): read_facts.md's findings in order, one whose `sentence` does not stand in the letter dropped,
    and the first FINDINGS_KEPT of the rest kept."""
    kept, dropped = [], []
    for f in findings:
        sentence = " ".join(str(f.get("sentence") or "").split())
        if not _in_letter(sentence, letter):
            dropped.append({**f, "why": NOT_IN_LETTER})
        elif len(kept) >= FINDINGS_KEPT:
            dropped.append({**f, "why": f"past the first {FINDINGS_KEPT}"})
        else:
            kept.append({"sentence": sentence, **{k: " ".join(str(f.get(k) or "").split())
                                                  for k in ("claim", "against", "problem")}})
    return kept, dropped


def style_kept(notes: list[dict], letter: str) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): read_style.md's notes in order, one whose `about` is neither a sentence of the letter nor
    "paragraph N" for a paragraph the letter has dropped, and the first STYLE_KEPT of the rest kept."""
    kept, dropped, count = [], [], len(paragraphs(letter))
    for n in notes:
        about = " ".join(str(n.get("about") or "").split())
        para = PARAGRAPH.fullmatch(about.strip(" ."))
        if para and not 1 <= int(para[1]) <= count:
            dropped.append({**n, "why": NO_PARAGRAPH})
        elif not para and not _in_letter(about, letter):
            dropped.append({**n, "why": NOT_IN_LETTER})
        elif len(kept) >= STYLE_KEPT:
            dropped.append({**n, "why": f"past the first {STYLE_KEPT}"})
        else:
            kept.append({"about": f"paragraph {int(para[1])}" if para else about,
                         "note": " ".join(str(n.get("note") or "").split())})
    return kept, dropped


def _read_once(conn, prompt: str, fields: dict, reply, *, model: str | None, job_id: int | None,
               record: dict) -> dict | None:
    """One outside call for a letter's read (issue 1342), never retried: its fields from the reply, or None with
    `failure` on the record when the call was refused, failed or did not parse (a job's Defer and NeedsInput raised)."""
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    try:
        model = model or llm.knob(llm.policy(), "models", llm.REVIEW_LINE)
        record["model"] = model
        got = llm.outside(prompt, conn=conn, job_id=job_id, model=model, reply=reply, fields=fields)
    except Exception as e:                           # refused, failed or not the shape: decides nothing, never retried
        from jobagent import jobs
        if isinstance(e, (jobs.Defer, jobs.NeedsInput)) and job_id is not None:
            raise
        record["calls"] = calls_since(conn, before, job_id)
        record["llm_call_id"] = record["calls"][-1] if record["calls"] else None
        record["failure"] = {"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500]}
        return None
    record["calls"] = calls_since(conn, before, job_id)
    record.update(model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id, reply=got.fields)
    return got.fields


def read_facts(conn, letter: str, *, material: dict, company: str, title: str, posting: str | None, notes,
               model: str | None = None, job_id: int | None = None) -> dict:
    """The fact check (docs/writer/dec17/facts/DESIGN.md; issue 1342): one call of read_facts.md on the outside model
    through llm.outside, never retried and never repeated (rule 8), reading the user's pages (READ_FIELDS), the posting, the
    company's notes and the letter as the company reads it, its brackets removed. A finding is kept only when its
    `sentence` stands in the letter, the first FINDINGS_KEPT. A refused call, a failed one or a reply not the shape
    leaves `failure` and no finding. Returns {prompt, model, prompt_hash, llm_call_id, at, calls, failure, reply,
    findings, dropped}."""
    record = {"prompt": READ_FACTS_PROMPT, "model": model, "prompt_hash": None, "llm_call_id": None, "at": _stamp(),
              "calls": [], "failure": None, "reply": None, "findings": [], "dropped": []}
    text = stripped(letter)
    fields = {**{k: material[k] for k in READ_FIELDS}, "company": company or "the company", "title": title or "",
              "posting": mindset.posting_text(posting or "")["text"], "notes": notes_field(notes), "letter": text}
    got = _read_once(conn, READ_FACTS_PROMPT, fields, ReadFactsReply, model=model, job_id=job_id, record=record)
    if got is not None:
        record["findings"], record["dropped"] = findings_kept(got.get("findings") or [], text)
    return record


def read_style(conn, letter: str, *, company: str, title: str, model: str | None = None,
               job_id: int | None = None) -> dict:
    """The reading note (docs/writer/dec17/facts/DESIGN.md, Added Dec 17, 6:36 PM; issue 1342): one call of
    read_style.md on the outside model, never retried and never repeated (rule 8), reading the company, the title and
    the letter as the company reads it, nothing else. A note is kept only when its `about` is a sentence of the letter
    or "paragraph N" for a paragraph it has, the first STYLE_KEPT. A refused call, a failed one or a reply not the shape
    leaves `failure` and no note. Returns {prompt, model, prompt_hash, llm_call_id, at, calls, failure, reply, notes,
    dropped}."""
    record = {"prompt": READ_STYLE_PROMPT, "model": model, "prompt_hash": None, "llm_call_id": None, "at": _stamp(),
              "calls": [], "failure": None, "reply": None, "notes": [], "dropped": []}
    text = stripped(letter)
    got = _read_once(conn, READ_STYLE_PROMPT, {"company": company or "the company", "title": title or "", "letter": text},
                     ReadStyleReply, model=model, job_id=job_id, record=record)
    if got is not None:
        record["notes"], record["dropped"] = style_kept(got.get("notes") or [], text)
    return record


def read_comments(facts: dict | None, style: dict | None) -> list[dict]:
    """revise_letter.md's comments from round 5e's two reads (issue 1342): each fact finding's `problem` on its
    sentence, then each style note's `note` on its sentence or "paragraph N", as {about, comment}."""
    return ([{"about": f["sentence"], "comment": f["problem"]} for f in (facts or {}).get("findings") or []]
            + [{"about": n["about"], "comment": n["note"]} for n in (style or {}).get("notes") or []])


def over_by(body: str, asked: dict) -> list[str]:
    """How far the text is over the form's stated limit, in plain words (tailor.over_limit); [] within it or with none."""
    return [f["why"].removeprefix("too long: ") for f in limit_flags(body, asked) if f["check"] == "limit"]


def cut_line(body: str, asked: dict) -> str:
    """{must} of revise_letter.md: "" for a letter within the form's stated limit, or with none; else CUT_LINE with the
    limit and how far over (REVIEW.md, The form's length limit)."""
    over = over_by(body, asked)
    return CUT_LINE.format(limit=limit_said(asked.get("limit")), over="; ".join(over)) if over else ""


def comments_field(comments: list[dict]) -> str:
    """{comments}: each kept comment, numbered, with the sentence it is on; "none" when the reader left none."""
    return "\n".join(f"{n}. about: {_said(c['about'])}\n   comment: {c['comment']}"
                     for n, c in enumerate(comments, 1)) or NONE


def revise_problems(draft: str, revised: str, *, asked: dict, ctx: dict, cut: bool) -> list[str]:
    """Why a revised letter is dropped and its draft stands (REVIEW.md, Guards; issue 1329), [] when it is kept: a check
    the draft passed that it fails (`check`, a fitting letter pushed over the limit among them); a number, name, tool or
    role verb the draft did not hold (tailor.added_facts, the mend pass's fact lock); a sentence of the user's own, word for
    word in the draft, reworded or cut; a bracket naming no id of the user's material; and with `cut`, the limit's cut, a
    sentence that is not one of the draft's word for word, or a letter still over the limit."""
    from jobagent import stories
    from jobagent.agents import tailor
    out = []
    was = {f["check"] for f in failing(check(draft, asked, ctx)["flags"])}
    now_failing = failing(check(revised, asked, ctx)["flags"])
    out += [f"it fails {f['check']}, which the draft passed: {f['why']}" for f in now_failing if f["check"] not in was]
    if cut:
        out += [f"the cut leaves it over the limit: {f['why']}" for f in now_failing if f["check"] == "limit"]
    if added := tailor.added_facts(plain(revised), plain(draft), ctx["corpus"]):
        out.append(f"it adds {', '.join(added)}")
    his, now = his_sentences(ctx), {stories.flat(s) for s in stories.split(plain(revised))}
    mine = [s for s in stories.split(plain(draft)) if stories.flat(s) in his]
    out += [f"it rewords or cuts his own line {_said(s)}" for s in mine if stories.flat(s) not in now]
    known = set(ctx["material"].get("ids") or {}) | {JOB}
    out += [f"a bracket names {i!r}, which is no id of his material" for b in cited(revised) for i in b if i not in known]
    if cut:
        before = {stories.flat(s) for s in stories.split(plain(draft))}
        out += [f"the cut changes a sentence: {_said(s)}" for s in stories.split(plain(revised))
                if stories.flat(s) not in before]
    return list(dict.fromkeys(out))


def took_by_comment(entries: list[dict], comments: list[dict]) -> list[dict]:
    """The revise's answer to each comment, in the comments' order: the first entry that names the comment's number, `n`,
    never the one in its place (issue 2156); `took` and `why` None for a comment no entry names."""
    named: dict = {}
    for e in entries:
        named.setdefault(e.get("n"), e)
    return [{"took": e.get("took"), "why": e.get("why"), "comment": c}
            for n, c in enumerate(comments, 1) for e in [named.get(n) or {}]]


def revise(conn, body: str, comments: list[dict], *, asked: dict, ctx: dict, material: dict, posting: dict, notes,
           job_id: int | None = None) -> dict:
    """The writer's one look at the reader's comments (REVIEW.md, option 3; issue 1329): one call of revise_letter.md,
    never a second (rule 8), given the draft with its brackets, the comments kept and, for a letter over the form's
    stated limit, the cut line (`cut_line`). No comment and no cut, no call. The revision is kept only when it holds to
    `revise_problems`; a reply that keeps the draft, one not the shape, or one that fails them leaves the draft standing.
    A failed call raises. The letter `parks` (needs_input, REVIEW.md) when the version that stands is still over the
    limit. Returns {prompt, called, must, reply, model, prompt_hash, llm_call_id, calls, failure, took, kept, dropped,
    body, text, parks, over}: `kept` true when the draft stands, `dropped` why a revision was refused."""
    must = cut_line(body, asked)
    record = {"prompt": REVISE_PROMPT, "called": False, "must": must, "reply": None, "model": None,
              "prompt_hash": None, "llm_call_id": None, "calls": [], "failure": None, "took": [], "kept": True,
              "dropped": [], "body": body, "text": stripped(body) or None}
    if comments or must:
        record["called"] = True
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        try:
            m = material
            got = llm.call("revise_letter", conn=conn, job_id=job_id, reply=ReviseReply, record=m["record"],
                           tellings=m["tellings"], own=m["own"], jobigent=m["jobigent"], interests=m["interests"],
                           rewrites=m["rewrites"], voice=m["voice"], company=posting.get("company") or "the company",
                           title=posting.get("title") or "", posting=mindset.posting_text(posting_jd(posting))["text"],
                           notes=notes_field(notes), draft=body, comments=comments_field(comments), must=must)
        except ValueError as e:                      # a reply not the shape: the draft stands
            made = calls_since(conn, before, job_id)
            if not made and not _reply_fault(e):
                raise
            record.update(calls=made, failure={"reason": NOT_PARSED, "detail": str(e)[:500]})
        else:
            record["calls"] = calls_since(conn, before, job_id)
            reply = got.fields
            record.update(reply=reply, model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id,
                          took=took_by_comment(reply.get("comments") or [], comments))
            revised = resolve_ids({"text": (reply.get("body") or "").strip()}, material.get("ids") or {})["text"]
            if not reply.get("keep") and revised and revised != body.strip():
                if bad := revise_problems(body, revised, asked=asked, ctx=ctx, cut=bool(must)):
                    record["dropped"] = bad
                else:
                    record.update(kept=False, body=revised, text=stripped(revised) or None)
    record["over"] = over_by(record["body"], asked)
    record["parks"] = bool(record["over"])
    return record


# ---------------------------------------------------------------- the one-call letter, live (issue 1349)
#
# The user's rounds 5d and 5e (Dec 17): A2, write_text_onecall.md with thinking on, the only writer to meet the user's bar, then
# the fact check and the reading note on the outside model and one revise held by revise_problems ("Reviewer is good
# and I accepted all the ones after the review"). Under policy.letter_writer onecall a form's cover letter goes this
# way, as round 5e ran it; the form's answers keep policy.answer_writer's writer.

ONECALL = "onecall"                                  # policy.letter_writer's value, the letter's `path` and its writer
ONECALL_LINES = (WRITE_PROMPT, READ_FACTS_PROMPT, READ_STYLE_PROMPT)   # its lines: write_text's, which the one-call
#                                                     writer and revise_letter run on (llm.RUNS_AS), and the reads'
REVIEW_KEPT = ("prompt", "model", "prompt_hash", "llm_call_id", "at", "calls", "failure")
REVISE_KEPT = ("called", "must", "model", "prompt_hash", "llm_call_id", "calls", "failure", "took", "kept", "dropped",
               "over", "parks")


def not_revised(body: str, asked: dict) -> dict:
    """revise's record where no call is made: no finding, no note and no cut, so the draft stands (issue 1342)."""
    over = over_by(body, asked)
    return {"prompt": REVISE_PROMPT, "called": False, "must": "", "reply": None, "model": None, "prompt_hash": None,
            "llm_call_id": None, "calls": [], "failure": None, "took": [], "kept": True, "dropped": [], "body": body,
            "text": stripped(body) or None, "over": over, "parks": bool(over)}


def letter_reads(facts: dict, style: dict, comments: list[dict], revised: dict) -> dict:
    """What is stored beside a onecall letter as `review` (issue 1349): the fact check's record with its findings and
    those it dropped, the reading note's with its notes and those it dropped, the comments the revise was given, and the
    revise's record: whether it was called, what it took of each comment and why, whether the draft stands (`kept`),
    why a revision was dropped (`dropped`), its failure, and how far over the form's limit the letter still is."""
    return {"facts": {**{k: facts.get(k) for k in REVIEW_KEPT}, "findings": list(facts.get("findings") or []),
                      "dropped": list(facts.get("dropped") or [])},
            "style": {**{k: style.get(k) for k in REVIEW_KEPT}, "notes": list(style.get("notes") or []),
                      "dropped": list(style.get("dropped") or [])},
            "comments": list(comments), "revise": {k: revised.get(k) for k in REVISE_KEPT}}


def run_letter_onecall(conn, field: dict, *, form: list[dict], material: dict, topics: dict, corpus, posting: dict,
                       notes, name: str | None = None, note: str | None = None, reader=None, job_id: int | None = None,
                       save=None) -> tuple[dict, dict]:
    """A cover letter under policy.letter_writer onecall (issue 1349), as round 5e ran column A2: pass 1 by
    write_text_onecall.md (`write`, ONECALL_PROMPT), the form's first call, with the same material block and fields as
    round 5d, `form` every text of the form; then the fact check (`read_facts`) and the reading note (`read_style`) on
    the outside model, once each and never retried; then, where either left a finding or a note, or the letter is over
    a limit the form stated (`cut_line`), `revise` once, the revision kept only when `revise_problems` passes it, the
    draft standing with why otherwise. A failed read leaves no finding and the letter goes on; a failed write raises to
    the job. The version that stands goes through the code checks as a first draft does (`first_draft`): the facts
    checks, rule 4's tells and a limit the form stated fail it, so a letter still over the limit parks the form
    (`settle`, `drafts_failed`), the rest shown. `save(entry, record)` stores the entry after pass 1 and at the end.
    Returns (entry, record): the entry with `path` ONECALL and `review` (`letter_reads`), and pass 1's record with every
    call of the letter."""
    from jobagent.verify import ledger
    asked = asked_of(field)
    save = save or (lambda entry, rec: None)
    shape = [{k: t[k] for k in ("key", "kind", "label")} for t in (asked_of(f) for f in form)]
    if asked["key"] not in {t["key"] for t in shape}:
        shape.insert(0, {k: asked[k] for k in ("key", "kind", "label")})
    by_onecall = lambda e: {**e, "drafted_by": {**(e.get("drafted_by") or {}), "writer": ONECALL}}   # noqa: E731
    keep = lambda e: by_onecall(_finish(e, field, name=name, earlier=None, note=None))   # noqa: E731
    rec = write(conn, asked, material=material, posting=posting, notes=notes, form=shape, division=None, written=[],
                note=note, job_id=job_id, prompt=ONECALL_PROMPT)
    rec = {**rec, "division": None}                  # the choice stays the letter's: no answer reads it (issue 1349)
    entry = keep({**draft(field, rec), "path": ONECALL})
    save(entry, rec)
    reply = rec.get("reply") or {}
    if rec.get("failure") or reply.get("outcome") == "his":
        return entry, rec
    body = reply.get("text") or ""
    company, title = posting.get("company") or "", posting.get("title") or ""
    ctx = context(material=material, topics=topics, corpus=corpus,
                  posting={"company": posting.get("company"), "title": posting.get("title"), "text": posting_jd(posting)},
                  others=[], plan=reply, reader=reader)

    def checked(text: str) -> dict:
        if isinstance(reader, ledger.Reading):       # every sentence's names read in one call, then the checks
            return ledger.batched(reader, lambda r: check(text, asked, {**ctx, "reader": r}))
        return check(text, asked, ctx)

    facts = read_facts(conn, body, material=material, company=company, title=title, posting=posting_jd(posting),
                       notes=notes, job_id=job_id)
    style = read_style(conn, body, company=company, title=title, job_id=job_id)
    comments = read_comments(facts, style)
    if comments or cut_line(body, asked):
        revised = revise(conn, body, comments, asked=asked, ctx=ctx, material=material, posting=posting, notes=notes,
                         job_id=job_id)
    else:                                            # no finding, no note, no cut: no revise (issue 1342)
        revised = not_revised(body, asked)
    final = revised["body"] if not revised["kept"] else body
    calls = [*(rec.get("calls") or []), *(c for r in (facts, style, revised) for c in r.get("calls") or [])]
    rec = {**rec, "calls": list(dict.fromkeys(calls))}
    entry = keep({**draft(field, rec, first_draft(final, checked(final), ctx)), "path": ONECALL,
                  "review": letter_reads(facts, style, comments, revised)})
    save(entry, rec)
    return entry, rec


# ---------------------------------------------------------------- what is stored (§7.3, §18)

def draft(field: dict, record: dict, mended: dict | None = None) -> dict:
    """The text's entry in `application.form_drafts.fields` (§18): today's keys, so the console, the filler and Draft
    again read it unchanged, and `plan`, `first_text` and `drafted_by` with `writer: "whole"`. `field` is the form's
    field, {name, label, group, required, limit}. A reply that failed twice, or a `his` outcome, leaves the text the user's:
    no text, `state: manual`, its reason and the question's words the user must answer, parking a required one (rule 2).
    `mended`, what `mend` returned (issue 1166), gives the text as it stands after the checks and the mend pass: its
    failures, the flags still standing that fail the text (§7.3), `passed` when there are none; `flags`, every flag still
    standing with its reason, a long sentence or a length with its count, shown and failing nothing; `his`, how many of
    its sentences are the user's word for word; `waits`, an open mark that is not optional; and `mend`, its passes, calls and
    fallbacks; `jev`, Jev's reading (`jev_record`), whose flags stand on `flags` with the words the card shows.
    `dropped_ids`, the unknown ids pass 1 took out of the plan's lists, each with its list and reason (issue 1314);
    `resolved`, the ids pass 1 wrote without their kind, each {from, to} (`id_fixer`). Without `mended`, only the shape
    has been checked."""
    from jobagent.agents import tailor
    reply = record.get("reply") or {}
    mended_calls = list((mended or {}).get("calls") or [])
    by = {"writer": WRITER, "model": record.get("model"), "prompt_hash": record.get("prompt_hash"), "at": record.get("at"),
          "llm_call_ids": list(record.get("calls") or []) + mended_calls, "passes": record.get("tries", 0),
          "wording": record.get("wording")}
    plan = {k: reply.get(k) for k in PLAN if k in reply} or None
    base = {"label": field["label"], "group": field["group"], "limit": field.get("limit"), "plan": plan,
            "first_text": reply.get("text") or None, "drafted_by": by, "pass": record.get("tries", 0),
            "outcome": reply.get("outcome") if not record.get("failure") else None, "mark": None,
            "missing": list(record.get("missing") or []), "dropped_ids": list(record.get("dropped_ids") or []),
            "resolved": list(record.get("resolved") or []), "voice": None}
    if record.get("failure") or reply.get("outcome") == "his":
        failed = bool(record.get("failure"))
        return {**base, "text": None, "body": "", "words": 0, "characters": 0, "sentences": 0, "projects": [],
                "sources": [], "passed": True, "failures": [], "state": "manual",
                "reason": tailor.DECLINED,
                "sentence": None if failed else " ".join(str(reply.get("his_why") or "").split()) or None,
                "lacks": None if failed else reply.get("his_quote") or None, "gaps": [],
                "shape_problems": list(record.get("problems") or []) if failed else [],
                "parks": bool(field.get("required"))}
    body = record.get("text") or ""
    runs, projects, outside_ = record.get("sentences") or [], list(record.get("projects") or []), record.get("outside_ids")
    extra: dict = {}
    if mended is not None:
        body, runs, checked = mended["text"] or "", mended["checked"]["runs"], mended["checked"]
        projects = list(mended["projects"])
        outside_ = checked["outside_ids"]
        fails = failing(mended["flags"])
        extra = {"failures": list(dict.fromkeys(f"sentence {f['n']}: {f['why']}" if f["n"] else f["why"] for f in fails)),
                 "passed": not fails, "flags": [{k: f[k] for k in ("n", "check", "why", "kind", "words", "rule", "by",
                                                                  "p", "card", "note", "level", "do") if k in f}
                                                for f in mended["flags"]],
                 "jev": jev_record(mended.get("jev")),
                 "his": checked["his"], "waits": checked["waits"],
                 "mend": {k: mended[k] for k in ("passes", "calls", "fallbacks", "problems", "stopped")},
                 "pass": record.get("tries", 0) + mended["passes"]}
    sources = [{"text": stripped(s["text"]), "ids": s["cites"], "paragraph": s["paragraph"]} for s in runs]
    return {**base, "text": body, "body": body, **tailor.length_of(body), "sentences": tailor.sentence_count(body),
            "projects": projects, "sources": sources, "outside_ids": list(outside_ or []), "gaps": GAP.findall(body),
            "passed": True, "failures": [], "state": "drafted", "reason": None, "lacks": None, "shape_problems": [],
            "parks": False, **extra}


def settle(drafts: dict, asked: list[dict]) -> dict:
    """The form after its texts are checked and mended (§7.3): a text still failing a Python check after its two mends
    parks the form as today, `drafts_failed`, the texts that passed already stored and kept; with none failing, the
    counts. `drafts` is {name: entry} as `draft` makes them, `asked` the form's fields {name, label}."""
    from jobagent import jobs
    from jobagent.agents import tailor
    left = [f for f in asked if (drafts.get(f["name"]) or {}).get("state") == "drafted"
            and not drafts[f["name"]].get("passed")]
    result = {"drafted": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("state") == "drafted"),
              "passed": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("passed")
                            and drafts[f["name"]].get("state") == "drafted"), "writer": WRITER}
    if left:                                         # never a third mend: the failing ones wait for the user (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in left]
        why = (f"{len(left)} of {len(asked)} drafts didn't pass after the mend; the drafts that passed are stored. "
               + " ".join(f"{x['label']}: {'; '.join(x['failures'])}." for x in listed))
        raise jobs.NeedsInput(tailor.CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    return result


def store(conn, application_id: int, name: str, entry: dict, record: dict, *, page: str | None,
          fresh: bool = False) -> dict:
    """Write one text's entry into `application.form_drafts` (§7.3: stored after pass 1, so a stop at the ceiling loses
    no draft): the form's other drafts kept as they stand, the calls added to `llm_call_ids`, the division kept at the
    top level once the form's first call has made it. With `fresh`, the first text of a whole form drafted again (issue
    1167), the form's earlier drafts, calls and division go, as a Draft again replaces them today. Returns the stored
    form_drafts."""
    from jobagent import db
    now = db.get(conn, "application", application_id)["form_drafts"] or {}
    if fresh:
        now = {k: v for k, v in now.items() if k not in ("fields", "llm_call_ids", "division")}
    fields = {**(now.get("fields") or {}), name: entry}
    calls = list(dict.fromkeys([*(now.get("llm_call_ids") or []), *(record.get("calls") or [])]))
    out = {**now, "page": page, "writer": WRITER, "model": record.get("model"), "prompt_hash": record.get("prompt_hash"),
           "at": record.get("at") or _stamp(), "llm_call_ids": calls, "passes": record.get("tries", 0), "fields": fields}
    if record.get("division"):
        out["division"] = record["division"]
    with db.transaction(conn):
        db.update(conn, "application", application_id, {"form_drafts": out})
    return out


# ---------------------------------------------------------------- the checks (DESIGN.md §7.1; issue 1166)

# No long sentence is flagged by its count of words since issue 1273: a sentence hard to follow is
# the reviewer's `style` note, judged by how it reads.
ANSWER_MOST = 160                                    # an answer with no stated limit: over this is a length flag (§7.1)
LETTER_SPAN = (180, 260)                             # a letter with no stated limit: outside this is a length flag (§7.1)
DEGREE = re.compile(r"\bPh\.?\s?D\b|\bdoctora(?:l|te)\b", re.I)   # the three degree words: PhD, doctoral, doctorate (Dec 5)
JOBIGENT = re.compile(r"\bJobigent\b", re.I)
SELF = "I me my myself"                              # the first person, never a name in the user's own text
# Each check's class (§7.1, §7.3): FAILS, still there after two mends, fails the text and parks the form (drafts_failed);
# SHOWN is shown on the card with its count and fails nothing; REPORTED is recorded and never mended.
FAILS = ("rule_4", "degree", "limit", "rule_5", "jobigent_figure", "interest", "posting_copy", "shared")
SHOWN = ("length", "long")
REPORTED = ("outside", "open_mark")
SOURCE_CHECKS = ("rule_5", "jobigent_figure", "interest",   # the flags about a sentence's source: a mend may change its bracket
                 "fact_without_source")             # Jev's "Give it its source, or cut it" (jev_text.md; issue 1183)


def words(text: str) -> int:
    """Words as verify/clarity.py counts them, split on whitespace: "co-founded", "4,500" and "program's" are one each."""
    return len(text.split())


def _flag(n: int | None, check_: str, why: str, **extra) -> dict:
    kind = "fails" if check_ in FAILS else "shown" if check_ in SHOWN else "reported"
    return {"n": n, "check": check_, "why": why, "kind": kind, "mend": kind != "reported", **extra}


def plain(text: str) -> str:
    """A run as the user reads it: its brackets removed and its [[YOURS: ...]] marks taken out, which the filler never types."""
    return " ".join(GAP.sub(" ", stripped(text)).split())


def pieces(text: str) -> list[str]:
    """A run's sentences, split as the voice check splits them (stories.split): a run may hold two after a mend."""
    from jobagent import stories
    return stories.split(plain(text))


def context(*, material: dict, topics: dict, corpus, posting: dict, others: list[dict] | None = None,
            plan: dict | None = None, reader=None, notes: list[dict] | None = None) -> dict:
    """What the checks read for one text: the material block's `ids`, the loaded topics file, the tailor's Corpus (the
    ledger, the inventory, the waivable never_say phrases, every technology), the posting {company, title, text}, the
    form's other texts {key, text}, pass 1's plan (its `rests_on`, `asks_for`, `lead` and `not_his`), the name reader
    (a ledger.Reading; None reads with the fallback, as the tests do), and the company's notes, which Jev's support
    reader holds a sentence about the job to (issue 1183)."""
    return {"material": material, "topics": topics, "corpus": corpus, "posting": posting, "others": others or [],
            "plan": plan or {}, "reader": reader, "notes": notes or [], "own": topics_file.own_texts(topics),
            "by_topic": {t["id"]: t for t in topics.get("topics") or []},
            "by_interest": {i["id"]: i for i in topics.get("interests") or []}}


def source_text(sid: str, ctx: dict) -> str:
    """The words of one cited id that are the user's: a telling's beats, one of the user's texts, an interest's text; "" for a
    project, whose facts the ledger holds, and for `job`."""
    if sid.startswith("topic:"):
        t = ctx["by_topic"].get(sid[6:]) or {}
        return " ".join(str(v) for v in (t.get("beats") or {}).values())
    if sid.startswith("interest:"):
        return str((ctx["by_interest"].get(sid[9:]) or {}).get("text") or "")
    return (ctx["own"].get(sid) or {}).get("text") or ""


def his_sentences(ctx: dict) -> set[str]:
    """Every sentence of the user's own words, flat: the user's texts, the tellings' beats and the interests' texts (§7.1, reported)."""
    from jobagent import stories
    texts = [e["text"] for e in ctx["own"].values()]
    texts += [str(v) for t in ctx["by_topic"].values() for v in (t.get("beats") or {}).values()]
    texts += [str(i.get("text") or "") for i in ctx["by_interest"].values()]
    return {stories.flat(s) for x in texts for s in stories.split(" ".join(x.split()))}


def jobigent_counts(ctx: dict) -> list[str]:
    """The counting phrases the user's texts on Jobigent keep (`counts`), let through the number check as today (§7.1)."""
    return list(dict.fromkeys(c for e in ctx["own"].values() if topics_file.JOBIGENT_PROJECT in e["projects"]
                              for c in e.get("counts") or []))


def _uncounted(text: str, counts: list[str]) -> str:
    from jobagent.verify import ledger
    for c in sorted(counts, key=len, reverse=True):
        text = text.replace(c, " ".join(w for w in c.split() if not ledger.figures(w)))
    return text


def limit_flags(body: str, asked: dict) -> list[dict]:
    """The length of the text as the user reads it: a stated limit exactly, a failure (tailor.over_limit's caps: characters,
    words, sentences), mended; with none stated, over ANSWER_MOST words for an answer or outside LETTER_SPAN for a
    letter, a flag shown with its count that fails nothing and is never mended, whether over or under (§7.1;
    the length of a text with no stated limit is judged by the brief, docs/writer/judgment/, issue 1213)."""
    from jobagent.agents import tailor
    said = plain(body)
    limit = asked.get("limit") if isinstance(asked.get("limit"), dict) and asked["limit"].get("max") else None
    if limit:
        size = {**tailor.length_of(said), "sentences": tailor.sentence_count(said)}
        return [_flag(None, "limit", f"too long: {fail}") for fail in tailor.over_limit(size, limit)]
    n = words(said)
    if wording_of(asked) == LETTER:
        low, high = LETTER_SPAN
        if n > high:
            return [{**_flag(None, "length", f"too long: {n} words, over {high}", words=n), "mend": False}]
        if n < low:
            return [{**_flag(None, "length", f"short: {n} words, under {low}", words=n), "mend": False}]
        return []
    if n > ANSWER_MOST:
        return [{**_flag(None, "length", f"too long: {n} words, over {ANSWER_MOST}", words=n), "mend": False}]
    return []


def _source_flags(n: int, said: str, cites: list[str], key: str, ctx: dict) -> list[dict]:
    """Rule 5's deterministic part on one sentence that cites the user's material (§7.1): ledger.check_generated, answer=True,
    against the projects of what it cites, the Jobigent ban among its failures (no figure, the user's counts let through where it cites Jobigent); a
    sentence that cites only interests, which list no projects, held to their own text: each number and each
    technology it holds stands in that text."""
    from jobagent.agents import tailor
    from jobagent.verify import ledger
    corpus, ids = ctx["corpus"], ctx["material"].get("ids") or {}
    pids = list(dict.fromkeys(p for i in cites for p in ids.get(i, [])))
    texts = " ".join(source_text(i, ctx) for i in cites)
    if not pids:                                     # interests alone: held to their own text
        out = []
        held = set(topics_file._numbers(texts, ""))
        out += [_flag(n, "interest", f"it gives the number {x}, which its source does not hold")
                for x in dict.fromkeys(topics_file._numbers(said, "")) if x not in held]
        named = {t.lower() for t in tailor.tech_in(texts, tailor.every_tech(corpus))}
        out += [_flag(n, "interest", f"it names {t}, which its source does not name")
                for t in tailor.tech_in(said, tailor.every_tech(corpus)) if t.lower() not in named]
        return out
    projects = {p["id"]: p for p in corpus.ledger["projects"]}
    backers = [projects[p] for p in pids if p in projects]
    tools = "tools" in (ctx["plan"].get("asks_for") or [])
    told = [ctx["by_topic"][i[6:]] for i in cites if i.startswith("topic:") and i[6:] in ctx["by_topic"]]
    names = [nm for t in told for nm in [*(t.get("names") or []), *((t.get("names_when_asked") or []) if tools else [])]]
    posting = ctx["posting"]
    known = " ".join([posting.get("company") or "", posting.get("title") or "", SELF, *names, texts])
    counts = jobigent_counts(ctx) if topics_file.JOBIGENT_PROJECT in pids else []   # the user's counts on Jobigent, only there
    out = []
    for e in ledger.check_generated(key, _uncounted(said, counts), backers, ledger=corpus.ledger,
                                    inventory=corpus.inventory, waivable=corpus.waivable, known_extra=known,
                                    reader=ctx["reader"], answer=True):
        why = e.split(": ", 1)[-1]
        out.append(_flag(n, "jobigent_figure" if "(no_figures)" in why else "rule_5", why))
    return out


def check(body: str, asked: dict, ctx: dict) -> dict:
    """Every Python check of DESIGN.md §7.1 on one text with its brackets, `body` (issue 1166). `asked` is the text
    {key, kind, label, help, limit, group}; `ctx` is `context(...)`. Returns {flags, runs, the user's, open, waits, outside_ids}:
    each flag {n, check, why, kind, mend}, `n` the run's number from 1 (None for the whole text), `kind` fails, shown or
    reported; `runs` the text's runs as `sentences` gives them; `his` {sentences, of}, how many of its sentences are the user's
    word for word, reported and never a check (§7.1); `open` its [[YOURS: ...]] marks, `waits` whether one is not
    optional; `outside_ids` the ids its brackets name outside the plan's `rests_on`, reported only (assumption A3).

    Per sentence: the long dash and rule 4's tells (verify/ai_tells.py's hard list), the three degree words (no long
    sentence by its count since issue 1273: the reviewer's style note), eight words in a row from the posting, a sentence that stands in
    another text of the form, rule 5's deterministic part on a sentence citing the user's material and the Jobigent ban on any
    sentence naming Jobigent. Per text: its length (`limit_flags`). No sentence is compared with the user's text word for word
    to pass or fail it: that is only counted (§7.1, the three things Python stops doing)."""
    from jobagent import stories
    from jobagent.agents import tailor
    from jobagent.verify import ai_tells, ledger
    key, posting = asked["key"], ctx["posting"]
    runs = sentences(body)
    flags: list[dict] = []
    others = {}
    for o in ctx["others"]:
        if o.get("key") != key and (o.get("text") or "").strip():
            for s in stories.split(plain(o["text"])):
                others.setdefault(stories.flat(s).casefold(), o["key"])
    his = his_sentences(ctx)
    counted = mine = 0
    counts = jobigent_counts(ctx)
    for n, r in enumerate(runs, 1):
        said = plain(r["text"])
        if not said:
            continue
        cites = [i for i in r["cites"] if i != JOB]
        flags += [_flag(n, "rule_4", f"rule 4: {h['rule']} ({h['token']!r})")
                  for h in ai_tells.check_ai_tells([{"where": key, "text": said, "kind": "answer"}], kind="answer")["hard"]]
        if m := DEGREE.search(said):
            flags.append(_flag(n, "degree", f"it says {m[0]}, and no degree word is said (his rule of Dec 5)"))
        for s in stories.split(said):
            counted += 1
            mine += stories.flat(s) in his
            if (other := others.get(stories.flat(s).casefold())) is not None:
                flags.append(_flag(n, "shared", f"it stands word for word in {other} too"))
        if copied := tailor.echoed(said, posting.get("text") or ""):
            flags.append(_flag(n, "posting_copy", f"it copies {tailor.ECHO_WORDS} words in a row from the job "
                                                  f"description ('{copied}')"))
        if cites:
            flags += _source_flags(n, said, cites, key, ctx)
        else:
            flags += [_flag(n, "jobigent_figure", e.split(": ", 1)[-1])
                      for e in ledger.figure_failures(key, _uncounted(said, counts), [], ctx["corpus"].ledger)]
    flags += limit_flags(body, asked)
    marks = GAP.findall(body)
    chosen = set((ctx["plan"].get("rests_on") or {}).get("ids") or [])
    outside_ = list(dict.fromkeys(i for b in cited(body) for i in b if i != JOB and i not in chosen)) if chosen else []
    unique = list({(f["n"], f["check"], f["why"]): f for f in flags}.values())
    return {"flags": unique, "runs": runs, "his": {"sentences": mine, "of": counted}, "open": marks,
            "waits": any(", optional" not in m for m in marks), "outside_ids": outside_}


def failing(flags: list[dict]) -> list[dict]:
    return [f for f in flags if f["kind"] == "fails"]


# ---------------------------------------------------------------- the mend pass (DESIGN.md §6; §7.3)

MEND_PROMPT = "mend_text"
MENDS = 2                                            # rule 8: at most two mend passes a text (§7.3)
CEILING_STOP = "token_ceiling"                       # a mend not started: too little room left under the job's ceiling


class MendLine(_Reply):
    n: int
    after: str


class MendReply(_Reply):
    """The mend pass's reply (DESIGN.md §6): one entry for each sentence it changes."""
    sentences: list[MendLine]


def render(runs: list[dict]) -> str:
    """Runs back into a text with its brackets: each run followed by its bracket, paragraphs by a blank line."""
    paras: dict[int, list[str]] = {}
    for r in runs:
        paras.setdefault(r["paragraph"], []).append(r["text"] + (f" [{', '.join(r['cites'])}]" if r["cites"] else ""))
    return "\n\n".join(" ".join(p) for _, p in sorted(paras.items()))


def kind_said(asked: dict) -> str:
    return "a cover letter" if wording_of(asked) == LETTER else "an answer"


def length_said(asked: dict) -> str:
    """{limit} of mend_text.md: the stated limit, or "none stated": a text with none is never mended for its length
    (issue 1213)."""
    limit = asked.get("limit")
    if isinstance(limit, dict) and limit.get("max"):
        return limit_said(limit)
    return "none stated"


def section_field(runs: list[dict]) -> str:
    """{section}: the text, one numbered sentence a line, each with its brackets (§6)."""
    return "\n".join(f"{n}. {r['text']}" + (f" [{', '.join(r['cites'])}]" if r["cites"] else "")
                     for n, r in enumerate(runs, 1))


def flagged_field(flags: list[dict], runs: list[dict] | None = None) -> str:
    """{flagged}: one line a flag (§6), a length flag on the whole text. Since issue 1273 the reviewer's notes stand
    beside the code checks' flags: each line the sentence's number, the sentence as the user reads it, the note's kind (a
    check's flag: "a check"), the reason, and for a note what to do (FABLE-REVIEW.md §4, mend_text)."""
    out = []
    for f in flags:
        if not f["n"]:
            out.append(f"The whole text: {f['why']}")
            continue
        said = plain(runs[f["n"] - 1]["text"]) if runs and 0 < f["n"] <= len(runs) else ""
        quoted = f' "{said}"' if said else ""
        if f.get("check") == REVIEW:
            out.append(f"{f['n']}.{quoted} ({f['note']}): {f['why']} Do: {f['do']}".rstrip(" :"))
        else:
            out.append(f"{f['n']}.{quoted} (a check): {f['why']}")
    return "\n".join(out)


def sources_field(runs: list[dict], ctx: dict) -> str:
    """{sources}: the text of everything the section's brackets cite (§6): a telling's beats, one of the user's texts, an
    interest's text, a project's role line, its tech and its facts (job-agent's facts left out, as in {record})."""
    from jobagent.agents import tailor
    view = mindset.view_projects(ctx["corpus"].ledger, topics_file.withdrawn(ctx["topics"]))
    out = []
    for sid in dict.fromkeys(i for r in runs for i in r["cites"] if i != JOB):
        if sid.startswith("topic:") and (t := ctx["by_topic"].get(sid[6:])):
            beats = t.get("beats") or {}
            out.append("\n".join([f"### {sid}", *(f"{b}: {' '.join(str(beats[b]).split())}" for b in tailor.BEATS
                                                   if beats.get(b))]))
        elif sid.startswith("project:") and (p := view.get(sid[8:])):
            facts = [] if p["id"] == topics_file.JOBIGENT_PROJECT else p["facts"]
            out.append("\n".join([f"### {sid}", f"role: {p.get('role', '')}",
                                  f"tech: {', '.join(p.get('tech') or []) or NONE}", "facts:",
                                  *(mindset._fact_line(f) for f in facts)]))
        elif text := source_text(sid, ctx):
            out.append(f"### {sid}\n{_said(text)}")
    return "\n\n".join(out) or NONE


def mend_fields(runs: list[dict], flags: list[dict], asked: dict, ctx: dict) -> dict:
    question = asked.get("label") or ""
    if (asked.get("help") or "").strip():
        question += f"\n\n{' '.join(asked['help'].split())}"
    return {"kind": kind_said(asked), "question": question if wording_of(asked) == ANSWER else "Cover letter",
            "limit": length_said(asked), "section": section_field(runs), "flagged": flagged_field(flags, runs),
            "sources": sources_field(runs, ctx), "rewrites": ctx["material"].get("rewrites") or NONE}


def room(conn, job_id: int | None) -> int | None:
    """The tokens left under the job's token_ceiling, counted as llm.check_budget counts them (its kind's ceiling,
    tailor_answer for a text of this writer; the calls off the ceiling left out), or None with no job (§7.3)."""
    from jobagent import db
    if job_id is None:
        return None
    pol = llm.policy()
    job = db.get(conn, "job", job_id)
    if job is None or job["started_at"] is None:
        return None
    outside_ = (llm.PAGE_READ_PROMPTS if pol.get("page_read") == "report" else ()) + llm.OFF_CEILING
    used = (llm.spent(conn, since=job["started_at"], job_id=job_id, leaving_out=outside_)
            + llm.replayed_tokens(conn, job_id, leaving_out=llm.OFF_CEILING))
    return llm.knob(pol, "token_ceiling", job["kind"]) - used


def _replace(runs: list[dict], changes: dict[int, list[dict]]) -> tuple[list[dict], list[int | None]]:
    """The runs with each changed one replaced by its new runs (none: deleted), and for each run the number of the run
    it came from when it is new, else None."""
    out, origin = [], []
    for n, r in enumerate(runs, 1):
        if n in changes:
            out += [{**x, "paragraph": r["paragraph"]} for x in changes[n]]
            origin += [n] * len(changes[n])
        else:
            out.append(r)
            origin.append(None)
    return out, origin


def applied(runs: list[dict], flags: list[dict], reply: dict, asked: dict, ctx: dict, *,
            n_pass: int) -> tuple[list[dict], list[dict]]:
    """One mend pass's reply applied, then held in Python (§6): only a flagged sentence changes, and for a length flag
    a sentence may be cut; a change is one sentence or two; an id its bracket names without its kind is given it, the
    sentence's own cite of that name first, then as in pass 1's reply (`id_fixer`); the fact lock (tailor.added_facts: no number, technology,
    name or role verb the text did not hold); a bracket changes only for a flag about the source, and names only ids
    of the user's material or `job`; then the checks run again with the change in the text, and a change whose new sentences
    fail one keeps its Before. Returns (the runs, each fallback {pass, sentence, check, why})."""
    from jobagent.agents import tailor
    flagged = {f["n"] for f in flags if f["n"] and f["mend"]}
    sourced = {f["n"] for f in flags if f["n"] and f["mend"] and (f["check"] in SOURCE_CHECKS
                                                                  or f.get("level") == FACTS)}
    cut = any(f["n"] is None and f["mend"] for f in flags)
    before = plain(render(runs))
    known = set(ctx["material"].get("ids") or {}) | {JOB}
    fix = id_fixer(ctx["material"].get("ids") or {})
    fell = lambda k, c, why: {"pass": n_pass, "sentence": k, "check": c, "why": why}   # noqa: E731
    changes: dict[int, list[dict]] = {}
    fallbacks = []
    for e in reply.get("sentences") or []:
        k, after = e["n"], (e.get("after") or "").strip()
        if not 1 <= k <= len(runs):
            fallbacks.append(fell(k, "no_such_sentence", f"the text has {len(runs)} sentences"))
            continue
        if k not in flagged and not (cut and not after):
            fallbacks.append(fell(k, "not_flagged", "the mend may change only a flagged sentence, or cut one for length"))
            continue
        if not after:
            changes[k] = []
            continue
        new = sentences(after) or [{"text": after, "cites": [], "paragraph": 0}]
        own = own_ids(runs[k - 1]["cites"])
        new = [{**x, "cites": [i if i in known else own.get(i) or fix(i) for i in x["cites"]] or list(runs[k - 1]["cites"])}
               for x in new]
        if len([s for x in new for s in pieces(x["text"])]) > 2:
            fallbacks.append(fell(k, "two_sentences", "a sentence may become one sentence or two"))
        elif added := tailor.added_facts(plain(after), before, ctx["corpus"]):
            fallbacks.append(fell(k, "fact_lock", f"adds {', '.join(added)}"))
        elif bad := [i for x in new for i in x["cites"] if i not in known]:
            fallbacks.append(fell(k, "bracket", f"names {', '.join(bad)}, which is no id of his material"))
        elif k not in sourced and {i for x in new for i in x["cites"]} != set(runs[k - 1]["cites"]):
            fallbacks.append(fell(k, "bracket", "changes its bracket, and its flag is not about the source"))
        else:
            changes[k] = new
    for k in list(changes):
        candidate, origin = _replace(runs, {k: changes[k]})
        found = check(render(candidate), asked, ctx)["flags"]
        if bad := [f for f in failing(found) if f["n"] and origin[f["n"] - 1] == k]:
            fallbacks.append(fell(k, "checks", "; ".join(f["why"] for f in bad)))
            del changes[k]
    return _replace(runs, changes)[0], fallbacks


def mend(text: str, flags: list[dict], *, conn, asked: dict, ctx: dict, job_id: int | None = None,
         jev: dict | None = None, notes: list[dict] | None = None, passes: tuple[int, int] = (1, MENDS)) -> dict:
    """The mend pass on one text (DESIGN.md §6, §7.3; issue 1166): at most MENDS passes (rule 8), each one call of
    mend_text.md given the flags that go to it, its reply applied as `applied` holds it, then every check of §7.1 run
    again. `text` is the text with its brackets, `flags` its `check` flags. Before each pass the room under the job's
    token ceiling is checked: with less than mend_text's max_tokens left, no call is made and the text keeps its flags
    (`stopped`). A reply that is not the shape ends that pass with no change; a failed call raises to the job, as pass
    1's. `jev`, Jev's reading of the text before the first pass (`jev_read`, issue 1183), its flags already among
    `flags`: after each pass Jev reads the text again, only the changed sentences asked, and its flags join Python's.
    Returns {body, text, flags, checked, jev, passes, calls, fallbacks, problems, stopped, before}: `checked` the last
    `check` of the text, `jev` the last reading, `text` with its brackets removed; and `trailing`, each reply's words
    after its JSON, when one had any (issue 1272). `notes`, the reviewer's notes on the
    draft (`read`, issue 1273), their flags (`note_flags`) already among `flags`: after each pass a note stands while
    its sentence stands word for word, and a sentence the pass changed or cut clears it, one that copies several
    sentences included: it never moves to the next of them (issue 2179). Whether a note of facts still
    stands after the last pass is the last review's (`after_last_review`, run by the caller).
    Every note on a sentence goes to the mend pass, and the pass may leave a style note alone (mend_text.md): a note of
    quality or style whose sentence a pass did not try to change is shown and asks for no second pass (issue 2116), and
    one whose change Python refused goes to it again. `passes`, the numbers of
    the passes this call makes, (first, last), never past MENDS: a bench runs and keeps one pass a call, (n, n), the
    next given the last one's body and flags (issue 1297)."""
    record = {"before": text, "passes": 0, "calls": [], "fallbacks": [], "problems": [], "stopped": None}
    body, checked = text, None
    noted = note_flags(notes, sentences(text))
    for n in range(passes[0], min(passes[1], MENDS) + 1):
        todo = [f for f in flags if f["mend"]]
        if not todo:
            break
        left = room(conn, job_id)
        if left is not None and left < llm.knob(llm.policy(), "max_tokens", MEND_PROMPT):
            record["stopped"] = CEILING_STOP
            break
        runs = sentences(body)
        fields = mend_fields(runs, todo, asked, ctx)
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
        record["passes"] += 1
        try:
            got = llm.call("mend_text", conn=conn, job_id=job_id, reply=MendReply, kind=fields["kind"],
                           question=fields["question"], limit=fields["limit"], section=fields["section"],
                           flagged=fields["flagged"], sources=fields["sources"], rewrites=fields["rewrites"])
        except ValueError as e:                      # a reply not the shape: this pass changes nothing
            made = calls_since(conn, before, job_id)
            if not made and not _reply_fault(e):   # a bench replay writes no row (issue 1272)
                raise
            record["calls"] += made
            record["problems"].append(f"pass {n}: the reply is not the schema: {str(e).splitlines()[0][:300]}")
            continue
        record["calls"] += calls_since(conn, before, job_id)
        _keep_trailing(record, got, **{"pass": n})
        mended, fell = applied(runs, todo, got.fields, asked, ctx, n_pass=n)
        record["fallbacks"] += fell
        body = render(mended)
        checked = check(body, asked, ctx)
        if jev is not None:                          # Jev after Python's checks, only the changed sentences asked (§6)
            jev = jev_read(conn, body, asked, ctx, prior=jev, job_id=job_id)
        tried = {runs[f["sentence"] - 1]["text"] for f in fell if 1 <= f["sentence"] <= len(runs)}
        noted = [{**f, "mend": False} if f["n"] and f["level"] != FACTS and checked["runs"][f["n"] - 1]["text"] not in tried
                 else f for f in note_flags(notes, checked["runs"])]   # left alone: no pass is made for it again
        flags = checked["flags"] + (jev["flags"] if jev is not None else []) + noted
    checked = checked or check(body, asked, ctx)
    ids = ctx["material"].get("ids") or {}
    projects = sorted({p for r in checked["runs"] for i in r["cites"] for p in ids.get(i, [])})
    left = checked["flags"] + (jev["flags"] if jev is not None else []) + noted
    return {**record, "body": body, "text": stripped(body) or None, "flags": left, "checked": checked, "jev": jev,
            "projects": projects}


# ---------------------------------------------------------------- one text, end to end, and the filler (issue 1167)
#
# The routing build (DESIGN.md §18): under policy.answer_writer whole, tailor.draft_answers runs one tailor_answer job a
# text, each through `run_text`. Since issue 1273 (docs/writer/dec15/): pass 1, stored; the reviewer on the outside model
# (`read`), its notes stored under `read`; when it gives `redo`, one redraft told it and reviewed once more; the checks of
# §7.1 with the notes beside them; at most two mends (rule 8); stored again. What the filler types of a text is `typed`:
# never a text that holds an open [[YOURS: ...]] mark, and an optional mark left empty taken out (§7.1, last row); and a
# text holding an `unsupported` note after its mends does not pass, so it is never typed (FABLE-REVIEW.md question 5a).

# policy.letter_review (issue 1324): off, absent included, a cover letter is the
# writer's first draft. No review, no redraft and no mend pass run on it; Python's checks run on the draft and are shown
# beside it, and of them only the facts checks (rule 5) and rule 4's tells, the long dash among them, and a limit the
# form stated fail it (FIRST_DRAFT_FAILS); every other check is shown and changes nothing. on: today's path. Form
# answers take today's path whatever it says.
LETTER_REVIEWS = ("off", "on")
FIRST_DRAFT, REVIEWED = "first_draft", "reviewed"     # a text's `path`: which way it went (issue 1324)
FIRST_DRAFT_FAILS = ("rule_4", "rule_5", "jobigent_figure", "interest", "limit")


def letter_review_errors(pol: dict) -> list[str]:
    """policy.letter_review's error in the start check's words, [] when absent or one of LETTER_REVIEWS (issue 1324)."""
    value = pol.get("letter_review")
    if value is None or value in LETTER_REVIEWS:
        return []
    return [f"letter_review ({value!r}, not one of {', '.join(LETTER_REVIEWS)}; absent is off)"]


def letter_review(pol: dict | None = None) -> str:
    """policy.letter_review, absent being off (issue 1324). A value that is not one is refused where it runs: it raises,
    naming it, and nothing is drafted (rule 6: never a default for a value that is wrong)."""
    pol = llm.policy() if pol is None else pol
    if errors := letter_review_errors(pol):
        raise ValueError(errors[0])
    return pol.get("letter_review") or "off"


def path_of(asked: dict, pol: dict | None = None) -> str:
    """The way a text goes (issue 1324): FIRST_DRAFT for a cover letter while policy.letter_review is off, else REVIEWED,
    today's path, which every form answer takes."""
    if wording_of(asked) != LETTER:
        return REVIEWED
    return FIRST_DRAFT if letter_review(pol) == "off" else REVIEWED


def as_first_draft(checked: dict) -> list[dict]:
    """A first draft's flags (issue 1324): `checked`'s, each check outside FIRST_DRAFT_FAILS that would fail the text
    shown instead, and none sent to a mend, since none runs."""
    return [{**f, "mend": False, **({"kind": "shown"} if f["kind"] == "fails" and f["check"] not in FIRST_DRAFT_FAILS
                                    else {})} for f in checked["flags"]]


def first_draft(body: str, checked: dict, ctx: dict) -> dict:
    """The writer's first draft as `mend` returns a mended text, no pass made (issue 1324): its checks (`check`, made by
    the caller) with their flags as `as_first_draft` gives them, its projects, no call."""
    ids = ctx["material"].get("ids") or {}
    projects = sorted({p for r in checked["runs"] for i in r["cites"] for p in ids.get(i, [])})
    flags = as_first_draft(checked)
    return {"before": body, "passes": 0, "calls": [], "fallbacks": [], "problems": [], "stopped": None, "body": body,
            "text": stripped(body) or None, "flags": flags, "checked": {**checked, "flags": flags}, "jev": None,
            "projects": projects}


NOT_READ = "Not reviewed"                            # the reviewer's call failed or its reply did not parse: no notes
REDO = ("A reviewer who read your draft of this text says it must be written again, and why: {redo}\nWrite the text "
        "again from the start, in the shape given above.")   # {revision} of the one redraft (FABLE-REVIEW.md 5b)
OPTIONAL_GAP = re.compile(r"[ \t]*\[\[YOURS, optional:[^\[\]]*\]\]")
READ_KEPT = ("key", "says", "answers", "redo", "notes")   # the reviewer's reply, stored beside the text


def typed(text: str | None) -> str | None:
    """A text as the filler may type it (DESIGN.md §7.1, last row; rule 2): None while it holds an open [[YOURS: ...]]
    mark that is not optional, which the filler never types; an optional mark left empty taken out, with the space or
    the blank paragraph it leaves. A text with no mark is returned unchanged."""
    if text is None:
        return None
    if not GAP.search(text):
        return text
    out = OPTIONAL_GAP.sub("", text)
    if GAP.search(out):
        return None
    out = "\n".join(line.rstrip() for line in out.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def open_marks(text: str | None) -> list[str]:
    """The [[YOURS: ...]] marks of a text that are not optional: what keeps it from being typed."""
    return [m for m in GAP.findall(text or "") if ", optional" not in m]


def asked_of(field: dict) -> dict:
    """A form field as both passes and the checks are told of it: {key, kind, label, help, limit, group}, `limit` only a
    limit the form stated (§4: otherwise "none stated")."""
    letter_ = field.get("group") == "cover_letter"
    return {"key": field["name"], "kind": LETTER_KIND if letter_ else "question", "label": field.get("label") or "",
            "help": field.get("description") or "", "limit": field.get("limit") or None, "group": field.get("group")}


def body_of(entry: dict | None) -> str:
    """A stored draft's text as the form's other texts are given it: its body, the letter's greeting and name left out."""
    entry = entry or {}
    return str(entry.get("body") or entry.get("text") or "").strip()


def review_view(got: dict) -> dict:
    """What is stored under a draft's `read` of the reviewer's record (issue 1273): its model, hash, time, calls and
    failure, its reply's `says`, `answers`, `redo` and notes as it gave them (`record`), the notes with their level and
    sentence (`notes`), `said`, what the reader took as the point, `mark` NOT_READ when the call failed, and `problems`,
    a note whose sentence the draft does not hold."""
    reply = got.get("reply") or {}
    return {"model": got.get("model"), "prompt_hash": got.get("prompt_hash"), "at": got.get("at"),
            "tries": got.get("tries"), "llm_call_ids": list(got.get("calls") or []), "failure": got.get("failure"),
            "record": {k: reply[k] for k in READ_KEPT if k in reply} or None, "notes": list(got.get("notes") or []),
            "said": reply.get("says") or None, "mark": NOT_READ if got.get("failure") or not reply else None,
            "problems": list(got.get("problems") or [])}


def _finish(entry: dict, field: dict, *, name: str | None, earlier: dict | None, note: str | None) -> dict:
    """A stored text's last touches: the length it was held to, a letter's greeting, sign-off and name (the prompt
    writes neither: "Both are added for you"), a required question whose text waits on the user parking (rule 2), and a
    redraft's earlier draft and note, as `tailor.redrafted` keeps them."""
    from jobagent.agents import tailor
    out = dict(entry)
    letter_ = field.get("group") == "cover_letter"
    out["limit"] = ({**field["limit"], "stated": True} if field.get("limit") else
                    {"min": LETTER_SPAN[0], "max": LETTER_SPAN[1], "unit": "words", "stated": False} if letter_ else
                    {"max": ANSWER_MOST, "unit": "words", "stated": False})
    if letter_ and out.get("text") and name:
        out["text"] = tailor.letter(out["body"], name)
    if out.get("state") == "drafted":
        out["parks"] = bool(field.get("required")) and bool(open_marks(out.get("body")))
    if earlier is not None:
        by = out.get("drafted_by") or {}
        out["redraft"] = {"model": by.get("model"), "prompt_hash": by.get("prompt_hash"), "at": by.get("at"),
                          "llm_call_ids": list(by.get("llm_call_ids") or []), "note": note or None}
        if earlier.get("text"):
            out["earlier"] = {k: v for k, v in earlier.items() if k != "earlier"}
        elif earlier.get("earlier"):
            out["earlier"] = earlier["earlier"]
    return out


def run_text(conn, field: dict, *, application_id: int, form: list[dict], material: dict, topics: dict, corpus,
             posting: dict, notes, division: dict | None, page: str | None, note: str | None = None,
             name: str | None = None, fresh: bool = False, earlier: dict | None = None, reader=None,
             job_id: int | None = None) -> tuple[dict, dict]:
    """One text of a form, end to end (DESIGN.md §2, §7.3; issues 1167 and 1273): pass 1 (`write`), stored; a drafted
    text read by the reviewer on the outside model (`read`), its record stored under `read`; when the reviewer gives
    `redo`, the writer drafts the text once more told it (one more writer call at most, `write` with one try), the
    redraft read once more and kept when it drafted, the first draft, its review and the ids dropped from its plan
    (`first_dropped_ids`) kept under `read.redo`, a second
    `redo` recorded and not acted on; then the checks of §7.1 with the notes beside them and at most two mends (`mend`);
    stored a last time. A text pass 1 left to the user is not reviewed. A cover letter while policy.letter_review is off,
    absent included (issue 1324), is the writer's first draft: pass 1 alone, then the checks, its flags as
    `first_draft` holds them, no review, redraft or mend, stored with `path` FIRST_DRAFT; every other text is stored
    with `path` REVIEWED. `field` is the form's field, `form` every field of
    the form that is drafted, in its order; `posting` {company, title, text}; `division` None on the form's first text,
    which makes it; `fresh` the first text of a whole form drafted again, which replaces the form's earlier drafts;
    `earlier` the draft a redraft replaces, kept as its `earlier`; `name` the user's name, which signs a letter; `reader` the
    name reader (a ledger.Reading), None in the tests' fallback. Returns (entry, record): the stored entry, and pass 1's
    record with every call of the text. A failed writer call raises to the job (rule 8: never retried)."""
    from jobagent import db
    from jobagent.verify import ledger
    asked = asked_of(field)
    key = asked["key"]
    way = path_of(asked)                             # a value that is not one raises here, before anything is paid
    texts = [asked_of(f) for f in form]
    stored = {} if fresh else ((db.get(conn, "application", application_id)["form_drafts"] or {}).get("fields") or {})
    others = [{"key": t["key"], "text": body_of(stored.get(t["key"]))} for t in texts
              if t["key"] != key and body_of(stored.get(t["key"]))]
    keep = lambda e: _finish(e, field, name=name, earlier=earlier, note=note)   # noqa: E731
    shape = [{k: t[k] for k in ("key", "kind", "label")} for t in texts]
    rec = write(conn, asked, material=material, posting=posting, notes=notes, form=shape, division=division,
                written=others, note=note, job_id=job_id)
    store(conn, application_id, key, keep(draft(field, rec)), rec, page=page, fresh=fresh)
    reply1 = rec.get("reply") or {}
    if rec.get("failure") or reply1.get("outcome") == "his":   # the user's: not reviewed, nothing to mend
        return keep(draft(field, rec)), rec

    def checks(body: str, plan: dict) -> tuple[dict, dict]:
        c = context(material=material, topics=topics, corpus=corpus,
                    posting={"company": posting.get("company"), "title": posting.get("title"),
                             "text": posting_jd(posting)}, others=others, plan=plan, reader=reader)
        if isinstance(reader, ledger.Reading):       # every sentence's names read in one call, then the checks
            return c, ledger.batched(reader, lambda r: check(body, asked, {**c, "reader": r}))
        return c, check(body, asked, c)

    if way == FIRST_DRAFT:                           # policy.letter_review off: the first draft, checked (issue 1324)
        body = reply1.get("text") or ""
        c, checked = checks(body, reply1)
        entry = keep({**draft(field, rec, first_draft(body, checked, c)), "path": FIRST_DRAFT})
        store(conn, application_id, key, entry, rec, page=page)
        return entry, rec

    def review(r: dict) -> dict:
        return read(conn, {**asked, "text": (r.get("reply") or {}).get("text") or ""}, material=material,
                    company=posting.get("company") or "", title=posting.get("title") or "",
                    posting=posting_jd(posting), notes=notes, others=others, job_id=job_id)

    def calls(r: dict, *more: dict) -> dict:
        return {**r, "calls": list(dict.fromkeys([*(r.get("calls") or []), *(c for m in more for c in m.get("calls") or [])]))}

    reading = review(rec)
    rec = calls(rec, reading)
    view = review_view(reading)
    redo = " ".join(str((reading.get("reply") or {}).get("redo") or "").split())
    if redo:                                         # the one redraft (FABLE-REVIEW.md question 5b)
        again = write(conn, asked, material=material, posting=posting, notes=notes, form=shape,
                      division=division, written=others, note=note, job_id=job_id,
                      second_try=REDO.format(redo=redo), tries=1)
        redone = {"redo": redo, "first_text": reply1.get("text"), "first_read": view, "failure": again.get("failure"),
                  "outcome": (again.get("reply") or {}).get("outcome"), "llm_call_ids": list(again.get("calls") or [])}
        if not again.get("failure") and (again.get("reply") or {}).get("outcome") != "his":
            if first_division := rec.get("division"):
                again = {**again, "division": again.get("division") or first_division}
            redone["first_dropped_ids"] = list(rec.get("dropped_ids") or [])   # the draft's own are the redraft's now
            second = review(again)
            rec = calls({**again, "calls": [*rec["calls"], *(again.get("calls") or [])]}, second)
            reading, view = second, review_view(second)
        else:                                        # a redraft that failed or left it to the user: the first draft stays
            rec = calls(rec, again)
        view = {**view, "redo": redone}
    reply1 = rec.get("reply") or {}
    body = reply1.get("text") or ""
    store(conn, application_id, key, keep({**draft(field, rec), "read": view}), rec, page=page)
    c, checked = checks(body, reply1)
    found = reading.get("notes") or []
    flags = checked["flags"] + note_flags(found, checked["runs"])
    mended = mend(body, flags, conn=conn, asked=asked, ctx=c, job_id=job_id, notes=found)
    rec = calls(rec, mended)
    if needs_last_review(found, mended):              # the last review: what still blocks typing
        last = review({"reply": {"text": mended["body"]}})
        rec = calls(rec, last)
        mended = after_last_review(mended, last, found)
        view = {**view, "last": review_view(last)}
    entry = keep({**draft(field, rec, mended), "read": view, "path": REVIEWED})
    store(conn, application_id, key, entry, rec, page=page)
    return entry, rec


# ---------------------------------------------------------------- Jev's checks (DESIGN.md §7.2; issue 1183)
#
# jev_text.md, Fable's prompt of blocks (Dec 12), holds each block's `at`, `mode`, `applies`, `says` and `since`; Python
# reads them from there and keeps no copy. Python builds each unit's state, decides from a block's `applies` line, the
# brackets, the sentence's place and the plan which blocks a unit is asked, and applies the combination rule of the
# prompt's notes, and nothing more. It judges nothing. Beside it, jev_rules.md on every sentence the writer worded
# itself and jev_supported.md on a sentence that cites the job alone, each with the state and threshold it has today.

TEXT_PROMPT = "jev_text"
TEXT_KEYS = ("at", "mode", "applies", "says", "since")   # every block's key lines (the prompt's notes)
MODES = ("fail", "show", "report", "test")
FLAGGING = ("fail", "show")                          # the modes whose yes goes to the mend pass (rule 2)
SENTENCE, ENDING, LEAD, PAIR = "sentence", "ending", "lead", "pair"   # the units: a sentence, the ending, the lead, a pair
STATE_KEYS = {SENTENCE: ("question", "say", "before", "after", "facts", "projects", "tech", "employers", "no_number",
                         "not_his"),
              ENDING: ("body", "ending"), LEAD: ("paragraph", "rest"), PAIR: ("a", "b")}
LEDGER_FOUR = ("number_not_in_facts", "number_on_no_number_project", "tech_not_in_record", "role_claim_beyond_facts")
SAYS_BEYOND = "says_beyond_source"                   # flags only where no block of mode fail did (rule 3)
FACT_BLOCKS = (*LEDGER_FOUR, SAYS_BEYOND, "fact_without_source")   # never asked of a sentence of the user's word for word
SHOW_CARD = "Check this sentence against your material"   # a `show` yes that survives the mends, on the card (rule 2)
WANTS = ("wants_next", "text:why_industry")          # "what the user wants next": the user's ids that are no interest's
RULES_CHECK = "jev_rules"                            # a voice rule's flag (DESIGN.md §7.2)
SUPPORTED_CHECK = "jev_supported"                    # a sentence about the job its sources do not hold (§7.2)
SUPPORT_WHY = "says more about the company than its sources do"   # jev_supported's reason, as the older writers give it
NOT_IN = "not in his material"
# A jev_text.md block's `applies` line -> (the unit it asks, whether it asks this one). A line not here refuses the
# prompt before anything is sent (`text_problems`). A sentence's features: `letter`, `first` (the text's first
# sentence), `his` (a bracket names the user's material), `job` (a bracket names the job), `bare` (no bracket), `interest`
# (it cites an interest or what the user wants next), `no_number` and `not_his` (those fields are not "none").
APPLIES = {
    "sentences that cite his material": (SENTENCE, lambda u: u["his"]),
    'sentences that cite his material, when `no_number` is not "none"': (SENTENCE, lambda u: u["his"] and u["no_number"]),
    'sentences that cite his material, when `not_his` is not "none"': (SENTENCE, lambda u: u["his"] and u["not_his"]),
    "sentences with no bracket": (SENTENCE, lambda u: u["bare"]),
    "sentences that cite both his material and the job": (SENTENCE, lambda u: u["his"] and u["job"]),
    "sentences that cite an interest or what he wants next, and sentences with no bracket":
        (SENTENCE, lambda u: u["interest"] or u["bare"]),
    "every sentence of a cover letter or an answer, his own word for word included": (SENTENCE, lambda u: True),
    "every sentence of a cover letter or an answer": (SENTENCE, lambda u: True),
    "every sentence of a cover letter. `before` is the sentence before it": (SENTENCE, lambda u: u["letter"]),
    "the first sentence of an answer": (SENTENCE, lambda u: u["first"] and not u["letter"]),
    "the first sentence of every text": (SENTENCE, lambda u: u["first"]),
    "each text of more than one paragraph, once. `body` is the text without its last paragraph. `ending` is the last "
    "paragraph": (ENDING, lambda u: u["paragraphs"] > 1),
    "the paragraph that cites the plan's lead. `paragraph` is that paragraph. `rest` is the other paragraphs of the "
    "text": (LEAD, lambda u: True),
    "each text, once. In the test only": (PAIR, lambda u: False),
}


def text_problems(blocks: list[dict] | None = None) -> list[str]:
    """What in jev_text.md Python can't act on: a key line missing, a `mode` none of MODES, an `at` outside 0 to 1, or
    an `applies` line APPLIES lacks."""
    blocks = llm.decision_blocks(TEXT_PROMPT) if blocks is None else blocks
    out = []
    for b in blocks:
        meta = b["meta"]
        out += [f"{b['id']}: no {k} line" for k in TEXT_KEYS if not meta.get(k)]
        if meta.get("mode") and meta["mode"] not in MODES:
            out.append(f"{b['id']}: mode {meta['mode']!r} is none of {', '.join(MODES)}")
        try:
            at = float(meta.get("at", ""))
        except ValueError:
            at = None
        if meta.get("at") and (at is None or not 0 <= at <= 1):
            out.append(f"{b['id']}: at {meta['at']!r} is no probability from 0 to 1")
        if meta.get("applies") and meta["applies"] not in APPLIES:
            out.append(f"{b['id']}: applies {meta['applies']!r} is none of the lines Python knows")
    return out


def text_blocks() -> list[dict]:
    """jev_text.md's blocks, in the file's order; ValueError naming every problem before anything is sent."""
    blocks = llm.decision_blocks(TEXT_PROMPT)
    if problems := text_problems(blocks):
        raise ValueError(f"{TEXT_PROMPT}.md can't be asked: " + "; ".join(problems))
    return blocks


def asked_blocks(unit: str, features: dict, blocks: list[dict]) -> list[str]:
    """The blocks a unit is asked, in the file's order: each whose `applies` line asks this unit, never a block of mode
    test (`cli bench-whole`'s alone), and of a sentence of the user's word for word (`own`) none of FACT_BLOCKS."""
    out = []
    for b in blocks:
        kind, asks = APPLIES[b["meta"]["applies"]]
        if kind != unit or b["meta"]["mode"] == "test" or not asks(features):
            continue
        if features.get("own") and b["id"] in FACT_BLOCKS:
            continue
        out.append(b["id"])
    return out


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def own_path(tid: str) -> str:
    """One of the user's texts' id (topics.own_texts) as its place in config/topics.yaml, the name its `facts` line gives it:
    opening:startup is answer.openings.startup, form:failure form_answers.failure, hard:cost jobigent.hard_problems.cost."""
    kind, _, rest = tid.partition(":")
    single = {"closing": "answer.closing", "wants_next": "answer.wants_next", "text:brings": "answer.brings",
              "text:why_industry": "answer.wants_next.why_industry", "jobigent:jev": "jobigent.proud.jev"}
    if tid in single:
        return single[tid]
    if kind == "jobigent" and rest.startswith("mistake-"):
        return f"jobigent.mistakes.{rest[len('mistake-'):]}"
    return {"opening": f"answer.openings.{rest}", "form": f"form_answers.{rest}", "hard": f"jobigent.hard_problems.{rest}",
            "jobigent": f"jobigent.{rest}"}.get(kind, tid)


def _head(name: str, projects) -> str:
    joined = " + ".join(projects or [])
    return f"- {name}, {joined}" if joined else f"- {name}"


def telling_lines(topic: dict) -> list[str]:
    """A telling: its five beats, one a line, "- <telling id>, <its project ids joined by " + "> (<beat>): <the beat>"."""
    from jobagent.agents import tailor
    beats = topic.get("beats") or {}
    return [f"{_head(topic['id'], topic.get('projects'))} ({b}): {_flat(beats[b])}" for b in tailor.BEATS if beats.get(b)]


def own_lines(tid: str, entry: dict) -> list[str]:
    """One of the user's own texts, "- <block>.<id>, <its project ids> (the user's text): <the text>"; what the user wants next as an
    interest, "- <id> (interest): <the text>"."""
    if tid in WANTS:
        return [f"- {own_path(tid)} (interest): {_flat(entry['text'])}"]
    return [f"{_head(own_path(tid), entry.get('projects'))} (his text): {_flat(entry['text'])}"]


def path_lines(path: str, topics: dict) -> list[str]:
    """The `facts` lines of one source named by its place in config/topics.yaml, as text_regression.yaml's `sources`
    name them: a telling or an interest by its id, one of the user's texts by its block and id, a closing as closings.<id>.
    KeyError for a name the file does not hold."""
    own = topics_file.own_texts(topics)
    by_path = {own_path(k): k for k in own}
    if path in by_path:
        return own_lines(by_path[path], own[by_path[path]])
    if path.startswith("closings."):
        for c in topics.get("closings") or []:
            if f"closings.{c['id']}" == path:
                return [f"- {path} (his text): {_flat(c['text'])}"]
    for t in topics.get("topics") or []:
        if t["id"] == path:
            return telling_lines(t)
    for i in topics.get("interests") or []:
        if i["id"] == path:
            return [f"- {path} (interest): {_flat(i['text'])}"]
    raise KeyError(path)


def _view(ctx: dict) -> tuple[dict, str]:
    """(mindset.view_projects, mindset.ledger_view) of the ledger the checks read, made once a context."""
    if "_view" not in ctx:
        ledger = ctx["corpus"].ledger
        held = topics_file.withdrawn(ctx["topics"])
        ctx["_view"] = (mindset.view_projects(ledger, held), mindset.ledger_view(ledger, held))
    return ctx["_view"]


def cite_lines(sid: str, ctx: dict) -> list[str]:
    """The `facts` lines of one id a bracket names, in the four forms of the prompt's notes: a telling's five beats, one
    of the user's texts, an interest or what the user wants next, a project's fact lines as the ledger view writes them."""
    projects, _ = _view(ctx)
    if sid.startswith("topic:") and sid[6:] in ctx["by_topic"]:
        return telling_lines(ctx["by_topic"][sid[6:]])
    if sid.startswith("interest:") and sid[9:] in ctx["by_interest"]:
        return [f"- {sid[9:]} (interest): {_flat(ctx['by_interest'][sid[9:]].get('text'))}"]
    if sid in ctx["own"]:
        return own_lines(sid, ctx["own"][sid])
    if sid.startswith("project:") and sid[8:] in projects:
        pid = sid[8:]
        return [f"- {f['id']}, {pid}" + mindset._fact_line(f)[len(f"- {f['id']}"):] for f in projects[pid]["facts"]]
    return [f"- {sid}: {NOT_IN}"]


def project_fields(pids: list[str], ctx: dict) -> dict:
    """{projects, employers, no_number} for the projects of what is cited, as mindset.ledger_state builds them for
    jev_plan_check.md: each project in the view with its employer, period and role; the view's employers when any is
    cited; each project marked no_figures. "none" for each that is empty."""
    projects, view = _view(ctx)
    pids = [p for p in dict.fromkeys(pids) if p in projects]

    def named(pid):
        return f"- {pid}, named {projects[pid]['name']}" if projects[pid].get("name") else f"- {pid}"
    lines = [f"{named(p)}: {projects[p].get('employer')}, {projects[p].get('period')}. His role: "
             f"{projects[p].get('role', '')}" for p in pids]
    return {"projects": "\n".join(lines) or NONE, "employers": mindset._employers(view) if pids else NONE,
            "no_number": "\n".join(named(p) for p in pids if projects[p].get("no_figures") is True) or NONE}


def tech_field(cites: list[str], ctx: dict) -> str:
    """{tech}: one line per source, the names the sentence may use: a project's tech list; a telling's `names`, and its
    `names_when_asked` too when pass 1 put `tools` in `asks_for`. "none" when nothing cited gives names."""
    projects, _ = _view(ctx)
    tools = "tools" in (ctx["plan"].get("asks_for") or [])
    lines = []
    for sid in cites:
        if sid.startswith("project:") and sid[8:] in projects:
            lines.append(f"- {sid[8:]}: {', '.join(projects[sid[8:]].get('tech') or []) or NONE}")
        elif sid.startswith("topic:") and (t := ctx["by_topic"].get(sid[6:])):
            names = [*(t.get("names") or []), *((t.get("names_when_asked") or []) if tools else [])]
            lines.append(f"- {t['id']}: {', '.join(names) or NONE}")
    return "\n".join(lines) or NONE


def question_of(asked: dict) -> str:
    """`question`: the question's label with its help text, or "Cover letter"."""
    from jobagent.verify import voice
    if wording_of(asked) == LETTER:
        return voice.LETTER_QUESTION
    return (asked.get("label") or "") + (f"\n{_flat(asked['help'])}" if (asked.get("help") or "").strip() else "")


def not_his_field(ctx: dict) -> str:
    """`not_his`: the plan's `not_his` list, its entries joined by "; ", or "none"."""
    return "; ".join(_flat(x) for x in ctx["plan"].get("not_his") or [] if _flat(x)) or NONE


def jev_sentence_state(say: str, cites: list[str], *, before: str, after: str, question: str, ctx: dict) -> dict:
    """One sentence's state (the prompt's notes), {question, say, before, after, facts, projects, tech, employers,
    no_number, not_his}, every value text: `say` with its brackets removed, `facts` the lines of what it cites in the
    order cited, each once, or "none"; `projects`, `employers` and `no_number` from the projects of what is cited."""
    mine = list(dict.fromkeys(i for i in cites if i != JOB))
    facts = [line for sid in mine for line in cite_lines(sid, ctx)]
    ids = ctx["material"].get("ids") or {}
    pids = [p for sid in mine for p in ids.get(sid, [])]
    pf = project_fields(pids, ctx)
    return {"question": question, "say": say, "before": before, "after": after, "facts": "\n".join(facts) or NONE,
            "projects": pf["projects"], "tech": tech_field(mine, ctx), "employers": pf["employers"],
            "no_number": pf["no_number"], "not_his": not_his_field(ctx)}


def his_own(ctx: dict) -> set[str]:
    """Every sentence that is the user's word for word, approved text (CLAUDE.md rule 5): config/stories.yaml's and those of the
    blocks answer, jobigent and form_answers of config/topics.yaml (topics.own_texts), each as stories.split cuts it,
    whitespace made one. Made once a context."""
    from jobagent import stories
    if "_his_own" not in ctx:
        said = {stories.flat(s) for e in ctx["own"].values() for s in stories.split(e["text"])}
        said |= {s for told in ctx["corpus"].story_bank()["sentences"].values() for s in told}
        ctx["_his_own"] = said
    return ctx["_his_own"]


def sentence_features(cites: list[str], state: dict, *, letter: bool, first: bool, own: bool) -> dict:
    mine = [i for i in cites if i != JOB]
    return {"letter": letter, "first": first, "own": own, "his": bool(mine), "job": JOB in cites, "bare": not cites,
            "interest": any(i.startswith("interest:") or i in WANTS for i in mine),
            "no_number": state["no_number"] != NONE, "not_his": state["not_his"] != NONE}


def text_units(body: str, asked: dict, ctx: dict, blocks: list[dict]) -> list[dict]:
    """Every unit of one text with the blocks it is asked: each sentence (each piece of each run, as stories.split cuts
    it), the ending of a text of more than one paragraph, and the paragraph that cites the plan's lead. Each {unit, n,
    cites, own, state, ask}, `n` the run's number from 1 (the first run of the paragraph for a paragraph's unit)."""
    from jobagent import stories
    runs = sentences(body)
    letter = wording_of(asked) == LETTER
    said = [(n, r, s) for n, r in enumerate(runs, 1) for s in pieces(r["text"])]
    plain_said = [s for _, _, s in said]
    question = question_of(asked)
    out = []
    for i, (n, r, s) in enumerate(said):
        state = jev_sentence_state(s, r["cites"], before=plain_said[i - 1] if i else "",
                                   after=plain_said[i + 1] if i + 1 < len(said) else "", question=question, ctx=ctx)
        own = stories.flat(s) in his_own(ctx)
        f = sentence_features(r["cites"], state, letter=letter, first=i == 0, own=own)
        out.append({"unit": SENTENCE, "n": n, "cites": list(r["cites"]), "own": own, "state": state,
                    "ask": asked_blocks(SENTENCE, f, blocks)})
    paras: dict[int, list[int]] = {}
    for n, r in enumerate(runs, 1):
        paras.setdefault(r["paragraph"], []).append(n)
    order = [paras[k] for k in sorted(paras)]
    texts = [plain(" ".join(runs[n - 1]["text"] for n in p)) for p in order]
    if len(order) > 1:
        out.append({"unit": ENDING, "n": order[-1][0], "cites": [], "own": False,
                    "state": {"body": "\n\n".join(texts[:-1]), "ending": texts[-1]},
                    "ask": asked_blocks(ENDING, {"paragraphs": len(order)}, blocks)})
    lead = set((ctx["plan"].get("lead") or {}).get("work") or [])
    for k, p in enumerate(order):
        if lead & {i for n in p for i in runs[n - 1]["cites"]}:
            out.append({"unit": LEAD, "n": p[0], "cites": [], "own": False,
                        "state": {"paragraph": texts[k], "rest": "\n\n".join(t for j, t in enumerate(texts) if j != k)},
                        "ask": asked_blocks(LEAD, {}, blocks)})
            break
    return out


def combine(answers: dict, blocks: dict) -> dict:
    """The combination rule of the prompt's notes on one unit's answers, {block: p}, and nothing more: a yes at the
    block's `at`; `fail` and `show` flag, says_beyond_source only when no block of mode fail did; `report` and `test`
    are kept. Returns {flags, reported, test}, block ids in the order asked."""
    yes = [b for b, p in answers.items() if p is not None and p >= float(blocks[b]["meta"]["at"])]
    mode = {b: blocks[b]["meta"]["mode"] for b in yes}
    failed = [b for b in yes if mode[b] == "fail"]
    flags = [b for b in yes if mode[b] in FLAGGING and not (b == SAYS_BEYOND and failed)]
    return {"flags": flags, "reported": [b for b in yes if mode[b] == "report"],
            "test": [b for b in yes if mode[b] == "test"]}


def _key(*parts) -> str:
    return json.dumps(parts, ensure_ascii=False, sort_keys=True)


def _unit_key(u: dict) -> str:
    """What makes a unit the same one after a mend: a sentence by its words, its bracket and what it is asked (only a
    changed sentence is asked again, DESIGN.md §6); a paragraph's unit by its whole state."""
    if u["unit"] == SENTENCE:
        return _key(SENTENCE, u["state"]["say"], u["cites"], u["ask"])
    return _key(u["unit"], u["state"], u["ask"])


def _decide(conn, prompt: str, state: dict, questions, job_id: int | None):
    """One decision call: (the Decision, or None when it failed, its llm_call ids, the reason it failed). A refusal or
    a reply Python can't read decides nothing and is not retried."""
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    try:
        got, error = llm.decide(prompt, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state,
                                questions=questions), None
    except (llm.DecideError, llm.InvalidReply) as e:
        got, error = None, f"{type(e).__name__}: {' '.join(str(e).split())[:300]}"
    return got, calls_since(conn, before, job_id), error


def _text_flag(n: int, block: dict, p: float) -> dict:
    fail = block["meta"]["mode"] == "fail"
    return {"n": n, "check": block["id"], "why": block["meta"]["says"], "kind": "fails" if fail else "shown",
            "mend": True, "by": TEXT_PROMPT, "p": p, "card": block["meta"]["says"] if fail else SHOW_CARD}


def rules_state(s: str, i: int, said: list[str], asked: dict) -> dict:
    """One sentence's state for jev_rules.md, as voice.rules_states builds it today: {question, kind, sentence, before,
    after, words, first, team}, a letter's question "Cover letter", an answer's its label."""
    from jobagent.verify import voice
    letter = wording_of(asked) == LETTER
    return {"question": voice.LETTER_QUESTION if letter else asked.get("label") or "",
            "kind": voice.RULES_KINDS["cover_letter" if letter else "answer"], "sentence": s,
            "before": said[i - 1] if i else "", "after": said[i + 1] if i + 1 < len(said) else "",
            "words": voice.words(s), "first": i == 0,
            "team": voice.TEAM_ASKED if asked.get("team") else voice.TEAM_NOT_ASKED}


def support_sources(ctx: dict) -> dict:
    """jev_supported.md's sources for a sentence about the job: the posting as sent, and each company note's quote (its
    words where it has none) under the note's id."""
    out = {"posting": mindset.posting_text(ctx["posting"].get("text") or "")["text"]}
    for k, n in enumerate(ctx.get("notes") or [], 1):
        out[str(n.get("id") or f"n{k}")] = _flat(n.get("quote") or n.get("says"))
    return out


def jev_read(conn, body: str, asked: dict, ctx: dict, *, prior: dict | None = None, job_id: int | None = None) -> dict:
    """Jev's checks on one text with its brackets (DESIGN.md §7.2; issue 1183), after Python's: one jev_text.md call a
    unit, every block that applies asked together (`text_units`); jev_rules.md on each sentence the writer worded
    itself, at policy.voice_rules_threshold; jev_supported.md on each sentence that cites the job alone, against the
    posting and the company's notes, under policy.supported_threshold. `prior`, the reading before a mend: a unit,
    rules or support reading it holds for the same sentence is kept and not asked again.

    Returns {prompt, prompt_hash, model, calls, units, rules, supported, flags, reported, not_checked}: per unit its
    blocks asked, each {p, at, mode, hash}, its flags and reported blocks, `checked` false with its error when the call
    failed (it decides nothing); `flags`, each {n, check, why, kind, mend, by, p, card} for the mend pass, `fails` from a
    block of mode fail, a voice rule or the support reader, `shown` from a block of mode show; `reported`, the `report`
    readings, {n, unit, block, p, says}, kept and printed and never mended."""
    from jobagent.verify import voice
    blocks = text_blocks()
    by = {b["id"]: b for b in blocks}
    old = {u["key"]: u for u in (prior or {}).get("units") or [] if u.get("checked")}
    old_rules = {r["key"]: r for r in (prior or {}).get("rules") or [] if r.get("error") is None}
    old_support = {r["key"]: r for r in (prior or {}).get("supported") or [] if r.get("error") is None}
    out = {"prompt": TEXT_PROMPT, "prompt_hash": llm.prompt_hash(llm.load(TEXT_PROMPT)[0]), "model": llm.JEV_MODEL,
           "calls": 0, "units": [], "rules": [], "supported": [], "flags": [], "reported": [], "not_checked": []}
    units = text_units(body, asked, ctx, blocks)
    for u in units:
        if not u["ask"]:
            continue
        key = _unit_key(u)
        if key in old:
            unit = {**old[key], "n": u["n"], "reused": True}
        else:
            got, ids, error = _decide(conn, TEXT_PROMPT, u["state"], u["ask"], job_id)
            out["calls"] += 1
            answers = {b: round(float(got.answers[b]), 4) for b in u["ask"]} if got else {}
            unit = {"key": key, "unit": u["unit"], "n": u["n"], "checked": got is not None, "error": error,
                    "llm_call_ids": ids, "reused": False,
                    "asked": {b: {"p": answers.get(b), "at": float(by[b]["meta"]["at"]), "mode": by[b]["meta"]["mode"],
                                  "hash": by[b]["hash"]} for b in u["ask"]},
                    **combine(answers, by)}
            if u["unit"] == SENTENCE:
                unit.update(say=u["state"]["say"], cites=u["cites"], own=u["own"])
        out["units"].append(unit)
        if not unit["checked"]:
            out["not_checked"].append({"unit": unit["unit"], "n": unit["n"]})
            continue
        out["flags"] += [_text_flag(unit["n"], by[b], unit["asked"][b]["p"]) for b in unit["flags"]]
        out["reported"] += [{"n": unit["n"], "unit": unit["unit"], "block": b, "p": unit["asked"][b]["p"],
                             "says": by[b]["meta"]["says"]} for b in unit["reported"]]
    said = [u for u in units if u["unit"] == SENTENCE]
    plain_said = [u["state"]["say"] for u in said]
    pol = llm.policy()
    rblocks, threshold = voice.rule_blocks(), llm.voice_rules_threshold(pol)
    for i, u in enumerate(said):                     # the user's voice rules, on the sentences the writer worded itself
        if u["own"]:
            continue
        state = rules_state(u["state"]["say"], i, plain_said, asked)
        questions = voice.rules_asked(state, rblocks)
        key = _key(RULES_CHECK, {k: v for k, v in state.items() if k not in ("before", "after")}, questions)
        if key in old_rules:
            row = {**old_rules[key], "n": u["n"], "reused": True}
        else:
            got, ids, error = _decide(conn, voice.RULES_PROMPT, state, questions, job_id)
            out["calls"] += 1
            answers = {k: round(v, 4) for k, v in got.answers.items()} if got else {}
            row = {"key": key, "n": u["n"], "text": state["sentence"], "answers": answers, "threshold": threshold,
                   "failed": voice.rules_failed(answers, threshold, rblocks) if got else [], "error": error,
                   "llm_call_ids": ids, "reused": False}
        out["rules"].append(row)
        if row["error"] is not None:
            out["not_checked"].append({"unit": RULES_CHECK, "n": row["n"]})
        out["flags"] += [{"n": row["n"], "check": RULES_CHECK, "rule": f["rule"], "why": f["says"], "kind": "shown",
                          "level": STYLE,  # a style note since issue 1273: mended only when clearer, failing nothing
                          "mend": True, "by": voice.RULES_PROMPT, "p": f["p"], "card": f["says"]} for f in row["failed"]]
    sources = None
    at = llm.supported_threshold(pol)
    for u in said:                                   # a sentence about the job alone, against the posting and the notes
        if not u["cites"] or any(i != JOB for i in u["cites"]):
            continue
        from jobagent import research
        sources = sources if sources is not None else support_sources(ctx)
        key = _key(SUPPORTED_CHECK, u["state"]["say"], sources)
        if key in old_support:
            row = {**old_support[key], "n": u["n"], "reused": True}
        else:
            before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
            out["calls"] += 1
            try:
                p, error = round(research.supported(conn, job_id, u["state"]["say"], sources), 4), None
            except (llm.DecideError, llm.InvalidReply) as e:
                p, error = None, f"{type(e).__name__}: {' '.join(str(e).split())[:300]}"
            row = {"key": key, "n": u["n"], "text": u["state"]["say"], "p": p, "threshold": at, "error": error,
                   "llm_call_ids": calls_since(conn, before, job_id),
                   "reused": False}
        out["supported"].append(row)
        if row["error"] is not None:
            out["not_checked"].append({"unit": SUPPORTED_CHECK, "n": row["n"]})
        elif row["p"] < at:
            out["flags"].append({"n": row["n"], "check": SUPPORTED_CHECK, "why": SUPPORT_WHY, "kind": "fails",
                                 "mend": True, "by": research.SUPPORTED_PROMPT, "p": row["p"], "card": SUPPORT_WHY})
    return out


def jev_record(reading: dict | None) -> dict | None:
    """What a draft keeps of Jev's reading (issue 1183, build item 6): per unit the blocks asked, each probability, hash
    and mode, and its flags; the `report` readings under `reported`; the voice rules' and the support reader's rows; the
    units not checked. The flags themselves stand with Python's on the draft's `flags`."""
    if reading is None:
        return None
    strip = lambda rows: [{k: v for k, v in r.items() if k != "key"} for r in rows]   # noqa: E731
    return {"prompt": reading["prompt"], "prompt_hash": reading["prompt_hash"], "model": reading["model"],
            "calls": reading["calls"], "units": strip(reading["units"]), "rules": strip(reading["rules"]),
            "supported": strip(reading["supported"]), "reported": list(reading["reported"]),
            "not_checked": list(reading["not_checked"])}


# ---------------------------------------------------------------- jev_text.md's regression set (cli jev-text)

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
REGRESSION = FIXTURES / "text_regression.yaml"      # Fable's regression set of jev_text.md (Dec 12)
PLAN_REGRESSION = FIXTURES / "plan_check_regression.yaml"   # whose states the taken-over rows read
LISTS = ("taken_over", "rows", "texts")             # the fixture's three lists, in its order
TEXT_UNITS = (ENDING, LEAD, PAIR)
BAR_YES, BAR_NO = 0.9, 0.1                           # of the counted rows: 9 in 10 faulty read yes, 1 in 10 sound at most


def load_regression(path=None) -> tuple[dict, dict]:
    """(text_regression.yaml, {id: row} of plan_check_regression.yaml, whose states its taken-over rows read)."""
    fixture = llm.load_yaml(Path(path or REGRESSION).read_text(encoding="utf-8")) or {}
    plan = llm.load_yaml(PLAN_REGRESSION.read_text(encoding="utf-8")) or {}
    return fixture, {r["id"]: r for r in plan.get("rows") or []}


def unit_of(state: dict) -> str:
    """Which unit a state is, by its keys."""
    for unit, keys in STATE_KEYS.items():
        if unit != SENTENCE and set(keys) <= set(state):
            return unit
    return SENTENCE


def regression_requests(fixture: dict, plan_rows: dict) -> list[dict]:
    """Every row's request as the fixture's header builds it: a taken-over row the plan check row `from`'s state with
    `say` replaced and `defaults` under it; a row `defaults` with its `state` laid over, `facts` the lines of `sources`
    under its `cites`, in that order, each once; a text unit's state as it stands. Each {id, list, ask, fails, unsure,
    example, state}."""
    defaults, sources = fixture["defaults"], fixture["sources"]
    out = []
    for name in LISTS:
        for r in fixture.get(name) or []:
            if name == "taken_over":
                state = {**defaults, **{k: v for k, v in plan_rows[r["from"]]["state"].items() if k in defaults},
                         "say": r["say"]}
            elif name == "rows":
                state = {**defaults, **r["state"]}
                if r.get("cites"):
                    state["facts"] = "\n".join(sources[c] for c in dict.fromkeys(r["cites"]))
            else:
                state = dict(r["state"])
            out.append({"id": r["id"], "list": name, "ask": list(r["ask"]), "fails": list(r.get("fails") or []),
                        "unsure": dict(r.get("unsure") or {}), "example": bool(r.get("example")), "state": state})
    return out


def regression_bars(results: list[dict], blocks: dict) -> dict:
    """For each block, of the counted rows (no example, the block not unsure): the faulty rows and how many read yes at
    the block's `at`, the sound rows and how many read yes, and whether the bar is met (a text block has none); the
    unsure and example readings beside, never counted; the rows not read."""
    out: dict = {}
    for r in results:
        for b in r["ask"]:
            at = float(blocks[b]["meta"]["at"])
            row = out.setdefault(b, {"at": at, "faulty": 0, "faulty_yes": 0, "sound": 0, "sound_yes": 0, "unsure": [],
                                     "examples": [], "not_read": [], "misses": []})
            p = (r.get("p") or {}).get(b)
            if p is None:
                row["not_read"].append(r["id"])
                continue
            if r["example"]:
                row["examples"].append((r["id"], p))
            elif b in r["unsure"]:
                row["unsure"].append((r["id"], p))
            elif b in r["fails"]:
                row["faulty"] += 1
                row["faulty_yes"] += p >= at
                if p < at:
                    row["misses"].append((r["id"], "faulty", p))
            else:
                row["sound"] += 1
                row["sound_yes"] += p >= at
                if p >= at:
                    row["misses"].append((r["id"], "sound", p))
    for b, row in out.items():
        text_block = APPLIES[blocks[b]["meta"]["applies"]][0] in TEXT_UNITS
        row["bar"] = None if text_block or row["not_read"] else (
            row["faulty_yes"] >= BAR_YES * row["faulty"] and row["sound_yes"] <= BAR_NO * row["sound"])
    return out


# ---------------------------------------------------------------- the outside reader (docs/writer/judge/DESIGN.md; issue 1197)
#
# A model of another maker than the writer's reads the text as it will be shown, with the company, the title, the
# posting, the question and the form's other texts, and nothing of the user's: not the user's material, the ledger, the plan, the
# cold reader's record, the company notes, the user's name. Its reply, `point` and at most eight comments on numbered
# sentences, is parsed and kept; nothing reads it back: no flag, no mend, no park. One call a text, never retried
# (rule 8). Since issue 1273 its prompt is part of read_text.md, the reviewer, and nothing live runs it: it reads from
# the kept copy, OUTSIDE_FILE, for `cli bench-outside` alone; a draft stored before keeps its `outside` record, which
# the card still shows.

OUTSIDE_PROMPT = "read_outside"
OUTSIDE_FILE = llm.PREVIOUS / "read_outside_dec15.md"   # kept unchanged since issue 1273 made it part of read_text.md
OUTSIDE_KINDS = ("no_tie", "forced", "unearned", "twice", "too_detailed", "undersells", "oversells", "sounds_generated",
                 "any_company", "off_question", "unclear", "other")   # read_outside.md's twelve kinds, in its order
OUTSIDE_MOST = 8                                     # "At most eight comments" (read_outside.md): a ninth is dropped
NOT_READ_OUTSIDE = "Not read by the outside reader"  # the mark a draft keeps when the reader's call failed or did not parse
COVER_LETTER = "Cover letter"                        # {question} of a letter (read_outside.md's notes)


class OutsideComment(_Reply):
    n: list[int]
    quote: str
    kind: Literal[OUTSIDE_KINDS]                     # sent as the schema's enum of the twelve
    comment: str


class OutsideReply(_Reply):
    """The outside reader's reply, in read_outside.md's order of keys."""
    point: str
    comments: list[OutsideComment]


def outside_draft(text: str) -> tuple[str, list[dict]]:
    """The text as the outside reader reads it ({draft}): its source brackets removed (`stripped`) and every [[YOURS:
    ...]] mark taken out, then each sentence numbered from 1, `[1] `, as `stories.split` splits them, its paragraphs
    kept. Returns (the numbered text, [{n, text, paragraph}])."""
    from jobagent import stories
    plain_text = stripped(GAP.sub("", text or ""))
    numbered, paras, n = [], [], 0
    for p, para in enumerate(x for x in re.split(r"\n\s*\n", plain_text) if x.strip()):
        said = []
        for s in stories.split(" ".join(para.split())):
            s = " ".join(s.split())
            if not s:
                continue
            n += 1
            numbered.append({"n": n, "text": s, "paragraph": p})
            said.append(f"[{n}] {s}")
        if said:
            paras.append(" ".join(said))
    return "\n\n".join(paras), numbered


def outside_question(question: str | None, help_text: str | None = None, *, letter: bool = False) -> str:
    """{question}: the question's label with its help text, or "Cover letter"."""
    if letter:
        return COVER_LETTER
    label = " ".join(str(question or "").split())
    extra = " ".join(str(help_text or "").split())
    return f"{label}\n\n{extra}" if extra else label or COVER_LETTER


def outside_others(others: list[dict] | None) -> str:
    """{others}: the form's other texts under their keys, each with its brackets and marks removed, or "none"."""
    shown = [f"### {o['key']}\n\n{stripped(GAP.sub('', str(o['text'])))}".rstrip() for o in others or []
             if (o.get("text") or "").strip()]
    return "\n\n".join(shown) or NONE


def outside_fields(text: str, *, company: str, title: str, posting: str | None, question: str, limit,
                   others) -> tuple[dict, list[dict]]:
    """Every field of read_outside.md, and the numbered sentences: only the job, the question and the texts."""
    draft_text, numbered = outside_draft(text)
    said = limit_said(limit) if isinstance(limit, dict) else (" ".join(str(limit).split()) if limit else "")
    return ({"company": company or "the company", "title": title or "", "posting": mindset.posting_text(posting)["text"],
             "question": question or COVER_LETTER, "limit": NONE if not said or said == "none stated" else said,
             "others": outside_others(others), "draft": draft_text}, numbered)


def outside_kept(reply: dict, numbered: list[dict]) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): a comment is kept only when its `quote` stands in the draft and every one of its numbers is a
    sentence's, the first OUTSIDE_MOST of those; each dropped one with its reason."""
    whole = " ".join(s["text"] for s in numbered)
    known = {s["n"] for s in numbered}
    kept, dropped = [], []
    for c in reply.get("comments") or []:
        if not c.get("n") or not set(c["n"]) <= known:
            dropped.append({**c, "why": "its numbers are no sentence's"})
        elif not mindset.quote_found(c.get("quote") or "", whole):
            dropped.append({**c, "why": "its quote is not in the draft"})
        elif len(kept) >= OUTSIDE_MOST:
            dropped.append({**c, "why": f"past the {OUTSIDE_MOST} comments a reply may make"})
        else:
            kept.append(dict(c))
    return kept, dropped


def outside(text: str, *, company: str, title: str, posting: str | None, question: str, limit=None, others=None,
            conn, model: str | None = None, job_id: int | None = None) -> dict:
    """The outside reader on one text (judge/DESIGN.md §2; issue 1197): one call of read_outside.md through llm.outside,
    never retried (rule 8), on `text` with its brackets removed and its sentences numbered; `question` is the label with
    its help text (`outside_question`), "Cover letter" for a letter. `model` is policy.models.read_outside where None.
    The reply is parsed by OutsideReply and its comments kept by `outside_kept`. A reply that does not parse, a refused
    call or a failed one leaves `mark` NOT_READ_OUTSIDE with its `failure` and stops nothing. Returns {model, prompt,
    prompt_hash, llm_call_id, at, point, comments, dropped, mark, failure}."""
    record = {"prompt": OUTSIDE_PROMPT, "model": model, "prompt_hash": None, "llm_call_id": None, "at": _stamp(),
              "point": None, "comments": [], "dropped": [], "mark": None, "failure": None}
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    try:
        model = model or llm.knob(llm.policy(), "models", OUTSIDE_PROMPT)
        record["model"] = model
        fields, numbered = outside_fields(text, company=company, title=title, posting=posting, question=question,
                                          limit=limit, others=others)
        with llm.prompt_files({OUTSIDE_PROMPT: OUTSIDE_FILE}):
            got = llm.outside(OUTSIDE_PROMPT, conn=conn, job_id=job_id, model=model, fields=fields, reply=OutsideReply)
    except Exception as e:                           # refused, failed or not the shape: decides nothing, never retried
        from jobagent import jobs
        if isinstance(e, (jobs.Defer, jobs.NeedsInput)) and job_id is not None:
            raise                                    # a job's budget or connection: the job's to handle, as any call's
        made = calls_since(conn, before, job_id)
        record.update(mark=NOT_READ_OUTSIDE, llm_call_id=made[-1] if made else None,
                      prompt_hash=llm.prompt_hash(OUTSIDE_FILE.read_text(encoding="utf-8")),
                      failure={"reason": getattr(e, "reason", None) or type(e).__name__, "detail": str(e)[:500]})
        return record
    kept, dropped = outside_kept(got.fields, numbered)
    record.update(model=got.model, prompt_hash=got.prompt_hash, llm_call_id=got.llm_call_id, point=got.fields["point"],
                  comments=kept, dropped=dropped)
    return record
