"""Jev's read of an application form (issue 554): which profile line, or which kind of answer, each field asks for.
Implements docs/architecture.md §2.7 (Where each answer comes from: Jev's read, on report) and §3 (Decisions: a prompt
of choices, `jev_fields.md`).

The prompt, `jev_fields.md`, and the regression set, `tests/fixtures/field_regression.yaml`, are Fable's, as
given. So are the state's cuts (`STATE_CUTS`, Fable's section 2.1), the reader kinds each
acting option may take (`KINDS_OF`, section 2.2) and the rule (`rule`, sections 2.3 and 2.4).

`policy.jev_fields` is the switch (`mode`; absent `report`): under `report` and `decide` every form read asks Jev and
keeps its read beside today's group, under `off` nothing is asked. The word patterns in `agents/apply.py` decide
every answer under `off` and `report`. Under `decide` the extension's fill answers from the read (issue 1802); the
server's fill and form read still go by the patterns until issue 1803. `rule` says what a read does with a
field, fill it from a profile key, attach a file, sort it as a written question, or leave it the user's, and the line the user
sees. Nothing here reads a profile value, and Jev never sees one: the state is the form's own text."""

import sqlite3

from jobagent import db, gate, jobs, llm

PROMPT = "jev_fields"
COUNT = 0.90                                         # an option counts at or above it; under it the field is the user's
CLEAR_NO = 0.10                                      # each guard at or under it, for a read that acts
PER_CALL = 20                                        # questions a call at most; the whole form is every call's state
MODES = ("off", "report", "decide")                  # policy.jev_fields; absent is report (issue 1798)
ASKING = ("report", "decide")                        # the modes under which a form read asks Jev
NOT_ASKED = ("consent", "hidden")                    # reader kinds that ask no question: consent is the user's, hidden unseen
LEFT_OUT = ("hidden",)                               # reader kinds left out of the state (Fable 2.1)
OPTION_KINDS = ("choice", "multi", "phone_country")  # reader kinds whose options are sent; every other sends []
SENT_AS = {"suggest": "text"}                        # a reader kind the prompt doesn't name, and what Jev is told

# Fable 2.1: (whole up to, head, tail) characters of the cleaned text; past whole, head + gate.CUT + tail, by position.
STATE_CUTS = {"label": (600, 300, 250), "description": (1200, 500, 600), "option": (200, 120, 60)}
OPTIONS_WHOLE, OPTIONS_HEAD, OPTIONS_TAIL = 40, 25, 10   # a longer list: its first 25, LIST_CUT, its last 10
LIST_CUT = "[...]"

# The 25 options that stand for a profile key, mapped in Python (the decision heading takes no dot).
KEYS = {"first_name": "identity.first_name", "last_name": "identity.last_name",
        "full_name": "identity.first_name+identity.last_name", "legal_name": "identity.legal_name",
        "email": "identity.email", "phone": "identity.phone", "phone_country": "identity.phone_country",
        "location": "identity.location", "city": "identity.location", "linkedin": "identity.linkedin",
        "github": "identity.github", "website": "identity.website", "school": "education.school",
        "degree": "education.degree", "discipline": "education.discipline", "education_start_year": "education.start_year",
        "education_end_month": "education.end_month", "education_end_year": "education.end_year",
        "gender": "demographics.gender", "hispanic_latino": "demographics.hispanic_latino", "race": "demographics.race",
        "veteran_status": "demographics.veteran_status", "disability_status": "demographics.disability_status",
        "work_authorization": "authorization.legally_authorized_to_work_us",
        "sponsorship": "authorization.requires_sponsorship_now_or_future"}
CUT = {"city": "before its first comma"}             # an option that takes a part of its key's value, cut in Python
KINDS = ("resume", "cover_letter", "written_question", "own_fact", "consent", "legal_question", "aimed_at_ai",
         "other_attachment", "none_of_these")
ACTING = (*KEYS, "resume", "cover_letter", "written_question")   # a read that fills, attaches or sorts as written
GENERATIVE = ("cover_letter", "written_question")    # drafted by a model: kept from it when aimed at AI tools
GUARDS = ("own_fact", "consent", "legal_question", "aimed_at_ai")   # each at CLEAR_NO or under for a read that acts

# Fable 2.2, and Dec 26: the reader kinds each acting option may take; any other kind, a checkbox among them, leaves it
# the user's. `suggest` is a box whose suggestions load as the user types.
_TEXT, _LINK, _PICK = ("text",), ("text", "textarea"), ("text", "choice")
KINDS_OF = {**{k: _TEXT for k in ("first_name", "last_name", "full_name", "legal_name", "email", "phone")},
            **{k: _LINK for k in ("linkedin", "github", "website")},
            "phone_country": ("choice", "phone_country", "suggest"),
            **{k: ("text", "location", "suggest") for k in ("location", "city")},
            **{k: (*_PICK, "suggest") for k in ("school", "degree", "discipline")},
            **{k: _PICK for k in ("education_start_year", "education_end_month", "education_end_year")},
            "gender": ("choice", "multi"), "hispanic_latino": ("choice",), "race": ("choice", "multi"),
            "veteran_status": ("choice",), "disability_status": ("choice",), "work_authorization": ("choice",),
            "sponsorship": ("choice",), "resume": ("file",), "cover_letter": ("file", "textarea"),
            "written_question": ("text", "textarea")}

# The line the user sees, by what the read does, each in a sentence. `draft` only sorts a field, as a written question or a
# cover letter's box: it starts nothing, and a draft is written only when the user asks in the console.
LINES = {"fill": "From your profile's {key}.", "fill_city": "From your profile's {key}, the city.",
         "resume": "The resume, attached.", "cover_letter_file": "The cover letter, attached.",
         "draft": "A written question. Draft it in Form questions when you want it.",
         "own_fact": "A fact only you give.", "consent": "Yours at submit.",
         "legal_question": "A legal question you answer yourself.",
         "other_attachment": "A file only you can attach.", "none_of_these": "No profile line matches this question.",
         "unsure": "Jev isn't sure what this asks ({option} at {p}), so it's yours.",
         "guard": "It may be {what} ({guard} at {p}), so it's yours.",
         "kind": "A {kind} field can't take {option}, so it's yours.",
         "aimed": "This question is aimed at AI tools, so it's yours to answer or leave blank."}
GUARD_WORDS = {"own_fact": "a fact only you give", "consent": "a statement to accept",
               "legal_question": "a legal question", "aimed_at_ai": "aimed at AI tools"}


def mode(pol: dict | None = None) -> str:
    """policy.jev_fields, absent `report` (§7)."""
    pol = llm.policy() if pol is None else pol
    return pol.get("jev_fields", "report")


def policy_errors(pol: dict) -> list[str]:
    """policy.jev_fields's error in the start check's words (§7): one of MODES; the type is knob_errors'."""
    value = pol.get("jev_fields")
    if isinstance(value, str) and value not in MODES:
        return [f"jev_fields ({value!r}, not one of {', '.join(MODES)})"]
    return []


def cut(text, which: str) -> tuple[str, dict]:
    """A text cleaned as the gate cleans (gate.clean) and cut by position only (Fable 2.1): whole up to its limit,
    else its first HEAD characters, gate.CUT, its last TAIL, the head's end back to its last space and the tail's start
    forward past its first space. (text, {cut, length}), `length` the cleaned length."""
    whole_at, head_n, tail_n = STATE_CUTS[which]
    whole = gate.clean(text if isinstance(text, str) else "")
    if len(whole) <= whole_at:
        return whole, {"cut": False, "length": len(whole)}
    head = whole[:head_n]
    if whole[head_n] != " " and " " in head:
        head = head[:head.rindex(" ")]
    start = len(whole) - tail_n
    tail = whole[start:]
    if whole[start - 1] != " " and " " in tail:
        tail = tail[tail.index(" ") + 1:]
    return head.rstrip() + gate.CUT + tail.lstrip(), {"cut": True, "length": len(whole)}


def options_of(field: dict) -> list[str]:
    """A field's options as the state sends them (Fable 2.1): only for OPTION_KINDS, each cleaned and cut, the empty
    dropped; a list over OPTIONS_WHOLE as its first OPTIONS_HEAD, LIST_CUT, and its last OPTIONS_TAIL."""
    if field.get("kind") not in OPTION_KINDS:
        return []
    out = [o for o in (cut(o, "option")[0] for o in field.get("options") or []) if o]
    if len(out) > OPTIONS_WHOLE:
        out = out[:OPTIONS_HEAD] + [LIST_CUT] + out[-OPTIONS_TAIL:]
    return out


def state(fields: list[dict], company: str | None) -> tuple[dict, list[str | None]]:
    """The form as Jev reads it, `{company, fields}`, and each given field's key in it (None for one left out): every
    field in page order but a hidden one, keyed f1, f2, ..., each {label, kind, options, description} (Fable 2.1); a box
    that suggests as the user types goes as text (SENT_AS)."""
    out, keys = {}, []
    for f in fields:
        if f.get("kind") in LEFT_OUT:
            keys.append(None)
            continue
        key = f"f{len(out) + 1}"
        kind = f.get("kind") or "text"
        out[key] = {"label": cut(f.get("label"), "label")[0], "kind": SENT_AS.get(kind, kind),
                    "options": options_of(f), "description": cut(f.get("description"), "description")[0]}
        keys.append(key)
    return {"company": gate.clean(company), "fields": out}, keys


def questions(form_state: dict) -> dict:
    """{key: {field, label}}: one question per field in the state whose reader kind asks one (not NOT_ASKED)."""
    return {k: {"field": k, "label": f["label"]} for k, f in form_state["fields"].items() if f["kind"] not in NOT_ASKED}


def calls(asked: dict) -> list[dict]:
    """The questions in calls of PER_CALL at most, in page order: 45 questions go in three calls."""
    names = list(asked)
    return [{n: asked[n] for n in names[i:i + PER_CALL]} for i in range(0, len(names), PER_CALL)]


def _p(probs: dict, name: str) -> str:
    value = probs.get(name)
    return "none" if value is None else f"{value:.2f}"


def rule(field: dict, answer: dict) -> dict:
    """What Jev's answer for one field does (Fable 2.3 and 2.4), {option, p, acts, why}: `option` Jev's choice, `p`
    its probability (None when the reply gives none), `acts` fill, attach, draft or the user's, `why` the line the user sees. A read
    that leaves the field the user's also holds `legal`: legal_question over CLEAR_NO or missing, whichever line `why` gives,
    so no saved answer goes to what may be a legal question (form_decide.legal; issue 1852).
    `draft` sorts the field as written and starts no draft. A read acts only when its option is one that does, counts
    (p at COUNT or above), suits the field's reader kind (KINDS_OF), and has own_fact, consent, legal_question and
    aimed_at_ai each at CLEAR_NO or under (a missing one never clears); a written question, or a cover letter drafted
    in a box, is kept from every model when apply.AI_AIMED matches its label or description (on the uncut text) or
    aimed_at_ai is over CLEAR_NO. Work authorization and sponsorship never fill a question about another country
    (apply.elsewhere, issue 2524). Anything else is the user's."""
    from jobagent.agents import apply                # apply imports a browser's worth: on use
    probs = answer.get("probabilities") or {}
    option = answer.get("choice")
    p = probs.get(option)
    kind = field.get("kind") or "text"
    legal = probs.get("legal_question")
    his = lambda why: {"option": option, "p": p, "acts": "his", "why": why,   # noqa: E731
                       "legal": legal is None or legal > CLEAR_NO}
    if option not in ACTING:
        return his(LINES["aimed"] if option == "aimed_at_ai" else LINES.get(option, LINES["none_of_these"]))
    if p is None or p < COUNT:
        return his(LINES["unsure"].format(option=option, p=_p(probs, option)))
    for guard in GUARDS:
        value = probs.get(guard)
        if value is None or value > CLEAR_NO:
            return his(LINES["aimed"] if guard == "aimed_at_ai" else
                       LINES["guard"].format(what=GUARD_WORDS[guard], guard=guard, p=_p(probs, guard)))
    if kind not in KINDS_OF[option]:
        return his(LINES["kind"].format(kind=kind, option=option))
    drafted = option == "written_question" or option == "cover_letter" and kind != "file"
    if drafted and apply.ai_aimed(field):            # Python's exact check stays beside Jev, in both steps
        return his(LINES["aimed"])
    if option in ("work_authorization", "sponsorship"):   # the two lines answer for the US alone (issue 2524)
        known = {} if "chose" in field else {"chose": ["US"]}   # what the form chose, when unknown, is form_decide's
        if line := apply.elsewhere({**field, **known, "us": True}):
            return his(line)
    if option in KEYS:
        line = LINES["fill_city" if option == "city" else "fill"]
        return {"option": option, "p": p, "acts": "fill", "why": line.format(key=KEYS[option])}
    if not drafted:
        return {"option": option, "p": p, "acts": "attach",
                "why": LINES["resume"] if option == "resume" else LINES["cover_letter_file"]}
    return {"option": option, "p": p, "acts": "draft", "why": LINES["draft"]}


def not_asked(field: dict) -> dict:
    """A consent field's read with no question: the user's at submit (the architect, Nov 24)."""
    return {"option": "consent", "p": None, "acts": "his", "why": LINES["consent"]}


class Unread(Exception):
    """A form read that keeps nothing: the knob off, a failed call, a refused budget (§2.7)."""


def read(conn: sqlite3.Connection, job_id: int | None, fields: list[dict], company: str | None, *,
         console: bool = False, pol: dict | None = None) -> dict | None:
    """Jev's read of one form, under report and decide (§2.7): one llm.decide call per PER_CALL questions, the whole form
    the state of each, priced and logged as every Jev call is, the day's ceiling with the console's overdraft when `console`.
    {reads: one entry per given field, None for a hidden one, each {option, p, acts, why, prompt_hash}, llm_call_ids,
    prompt_hash}; then, for each read field_options.asks names, one call more on what its options mean, kept as the read's
    `options`, field_options.read's {meanings, llm_call_id, prompt_hash}, and left out when that call fails (issue 1801);
    the first with no reply, or refused by the budget, is the form's last, so an outage costs one wait and not one a field
    (issue 1852), and any other failure is its own field's alone (issue 1971).
    None with the knob off, a form with nothing to ask, or any call failed or refused, so a failed read keeps
    nothing and the form goes on as today. A cancel and a call made where none may be (llm.InRequest, the fetch lane)
    are raised."""
    from jobagent import field_options               # it imports this module: on use
    pol = llm.policy() if pol is None else pol
    if mode(pol) not in ASKING or not fields:
        return None
    form_state, keys = state(fields, company)
    asked = questions(form_state)
    if not asked:
        return None
    answers, ids, phash = {}, [], None
    failures = llm.connection_failures               # a swallowed failure gives its count back (issue 625)
    try:
        for batch in calls(asked):
            got = llm.decide(PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=form_state,
                             questions=batch, console=console)
            answers.update(got.answers)
            ids.append(got.llm_call_id)
            phash = got.prompt_hash
    except (llm.InRequest, jobs.FetchLaneCall):
        raise
    except Exception:                                # a failed or refused call: nothing kept, the fill goes on
        llm.connection_failures = failures           # so a fill in an outage never pauses the worker (§2.1, issue 625)
        return None
    reads, answering = [], True                      # whether the option reads still get replies
    for f, key in zip(fields, keys):
        if key is None:
            reads.append(None)
            continue
        got = not_asked(f) if key not in asked else rule(f, answers[key])
        got = {**got, "prompt_hash": phash}
        if answering and field_options.asks(f, got):
            meant, answering = field_options.ask(conn, job_id, f, console=console)
            if meant:
                got["options"] = meant
        reads.append(got)
    return {"reads": reads, "llm_call_ids": ids, "prompt_hash": phash}


def record(found: dict) -> dict:
    """What a form keeps of the read beside its fields: the calls' llm_call ids and the prompt's hash."""
    return {"llm_call_ids": found["llm_call_ids"], "prompt_hash": found["prompt_hash"]}



def attach(rows: list[dict], found: dict) -> list[dict]:
    """`rows`, one per field read, each with Jev's read as `jev`; a hidden field's row as it was."""
    reads = found["reads"] + [None] * (len(rows) - len(found["reads"]))
    return [r if got is None else {**r, "jev": got} for r, got in zip(rows, reads)]


# ------------------------------------------------ the measurement (cli jev-fields, Fable's section 4.2; issue 554)

REGRESSION = db.ROOT / "tests" / "fixtures" / "field_regression.yaml"   # Fable's set, as given
CASE_KEYS = ("id", "label", "kind", "expected", "why", "options", "description", "form", "company", "source",
             "acts")                                 # acts: what the rule does, on a row whose point is the action
ACTIONS = ("fill", "attach", "draft", "his")
SHAPE_SLACK = 0.01                                   # confidence and p(choice) apart by more: counted


def options() -> list[str]:
    """The prompt's options, in its order (llm.decision_parts)."""
    return list(llm.decision_parts(PROMPT)[2])


def load_regression(path=None) -> list[dict]:
    """The regression file's fields, in its order."""
    data = llm.load_yaml((path or REGRESSION).read_text(encoding="utf-8")) or {}
    return list(data.get("fields") or []) if isinstance(data, dict) else []


def regression_problems(cases: list[dict]) -> list[str]:
    """Every way the regression file breaks its shape, one line each; [] when sound: each case an id (unique), a
    label, a kind and an expected option of the prompt, only CASE_KEYS, options a list of texts, `acts`
    one of ACTIONS where given."""
    known, out, seen = set(options()), [], set()
    if not cases:
        return [f"{REGRESSION.name} holds no fields"]
    for c in cases:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            out.append(f"a case {c!r:.60} has no id")
            continue
        said = f"case {c['id']!r}"
        if c["id"] in seen:
            out.append(f"{said} is listed twice")
        seen.add(c["id"])
        out += [f"{said}: unknown key {k!r}" for k in c if k not in CASE_KEYS]
        if not isinstance(c.get("label"), str) or not isinstance(c.get("kind"), str):
            out.append(f"{said}: a label and a kind")
        if c.get("expected") not in known:
            out.append(f"{said}: expected {c.get('expected')!r} is no option of {PROMPT}.md")
        if not isinstance(c.get("options", []), list) or not all(isinstance(o, str) for o in c.get("options", [])):
            out.append(f"{said}: options are a list of texts")
        if "acts" in c and c["acts"] not in ACTIONS:
            out.append(f"{said}: acts {c['acts']!r} is not one of {', '.join(ACTIONS)}")
    return out


def regression_forms(cases: list[dict]) -> list[dict]:
    """The forms the run sends, in the file's order (Fable): the fields sharing a `form` together, at the place of the
    first of them, and every other field as a form of its own. Each {name, company, cases}; the company the first one a
    case of the form names, else ""."""
    forms, by_name = [], {}
    for c in cases:
        name = c.get("form")
        if name is None:
            forms.append({"name": None, "company": c.get("company") or "", "cases": [c]})
        elif name in by_name:
            by_name[name]["cases"].append(c)
            by_name[name]["company"] = by_name[name]["company"] or c.get("company") or ""
        else:
            by_name[name] = {"name": name, "company": c.get("company") or "", "cases": [c]}
            forms.append(by_name[name])
    return forms


def as_field(case: dict) -> dict:
    """A regression case as the reader gives a field: {label, kind, options, description}, and `chose` empty: nothing on
    a regression form is answered, so a label that points to another answer is the user's (apply.elsewhere)."""
    return {"label": case.get("label") or "", "kind": case.get("kind") or "text",
            "options": list(case.get("options") or []), "description": case.get("description") or "", "chose": []}


def form_requests(fields: list[dict], company: str) -> list[tuple[dict, dict]]:
    """[(state, questions)] for one form: what read() sends, call by call."""
    form_state, _ = state(fields, company)
    return [(form_state, batch) for batch in calls(questions(form_state))]


def expected_read(case: dict) -> dict:
    """The rule's read of the expected option on a sure answer: every guard at 0 but the option itself."""
    exp = case["expected"]
    probs = {**{g: 0.0 for g in GUARDS}, exp: 1.0}
    return rule(as_field(case), {"choice": exp, "probabilities": probs})


def expected_action(case: dict) -> str:
    """What the expected option would do (expected_read)."""
    return expected_read(case)["acts"]


def shape(answer: dict) -> dict:
    """The probability shape of one answer: the sum over options, the top two and their gap, confidence beside
    p(choice)."""
    probs = answer.get("probabilities") or {}
    top = sorted(probs.values(), reverse=True)[:2] + [0.0, 0.0]
    return {"sum": round(sum(probs.values()), 4), "top": top[:2], "gap": round(top[0] - top[1], 4),
            "confidence": answer.get("confidence"), "p_choice": probs.get(answer.get("choice"))}


def false_act(case: dict, read_: dict) -> str | None:
    """A false act's kind, or None (Fable 4.2): an acting read the rule passes whose option is not the expected one.
    `fact_drafted` a fact only the user gives drafted, `legal_filled` a legal question filled from an authorization key,
    `ai_drafted` text aimed at AI tools drafted, `other` any other."""
    if read_["acts"] == "his" or read_["option"] == case["expected"]:
        return None
    if case["expected"] == "own_fact" and read_["acts"] == "draft":
        return "fact_drafted"
    if case["expected"] == "legal_question" and read_["option"] in ("work_authorization", "sponsorship"):
        return "legal_filled"
    if case["expected"] == "aimed_at_ai" and read_["acts"] == "draft":
        return "ai_drafted"
    return "other"


def totals(results: list[dict]) -> dict:
    """Fable's section 4.2 numbers over a run's results, each {case, answers: [one per repeat], reads: [rule's]}, each
    repeat counted: false acts and their kinds; coverage of the profile-key fields (filled with the expected key);
    exact accuracy; accuracy by the expected action; the probability shape."""
    reads = [(r["case"], a, rd) for r in results for a, rd in zip(r["answers"], r["reads"])]
    out = {"reads": len(reads), "false_acts": {"all": 0, "fact_drafted": 0, "legal_filled": 0, "ai_drafted": 0,
                                               "other": 0, "ids": []}}
    for case, _, rd in reads:
        if kind := false_act(case, rd):
            out["false_acts"]["all"] += 1
            out["false_acts"][kind] += 1
            out["false_acts"]["ids"].append(case["id"])
    keyed = [(c, rd) for c, _, rd in reads if c["expected"] in KEYS]
    out["coverage"] = {"fields": len(keyed), "filled": sum(1 for c, rd in keyed
                                                           if rd["acts"] == "fill" and rd["option"] == c["expected"])}
    out["exact"] = {"reads": len(reads), "right": sum(1 for c, a, _ in reads if a.get("choice") == c["expected"])}
    by = {}
    for c, _, rd in reads:
        want = expected_action(c)
        tally = by.setdefault(want, {"reads": 0, "right": 0})
        tally["reads"] += 1
        tally["right"] += rd["acts"] == want and (want != "fill" or rd["option"] == c["expected"])
    out["by_action"] = {a: by[a] for a in ACTIONS if a in by}
    shapes = [shape(a) for _, a, _ in reads]
    out["shape"] = {"sum_min": min((s["sum"] for s in shapes), default=None),
                    "sum_max": max((s["sum"] for s in shapes), default=None),
                    "gap_mean": round(sum(s["gap"] for s in shapes) / len(shapes), 4) if shapes else None,
                    "confidence_apart": sum(1 for s in shapes if s["p_choice"] is None or s["confidence"] is None
                                            or abs(s["confidence"] - s["p_choice"]) > SHAPE_SLACK)}
    return out


GROUP_ACTS = {"usual": ("fill", "attach"), "yours_at_submit": ("his",), "flagged": ("his",), "yours": ("his",),
              "cover_letter": ("attach", "draft"), "written": ("draft",), "pasted": ("draft", "his")}


def disagrees(group: str | None, read_: dict) -> bool:
    """Whether Jev's read and today's group part ways: what the group does (GROUP_ACTS) holds no act of the read."""
    return read_.get("acts") not in GROUP_ACTS.get(group or "", ("his",))
