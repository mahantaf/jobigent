"""What each option of a form question means, read by Jev, and which one gives the user's answer, picked by Python (issue 1791).
Implements docs/architecture.md §2.7 (An option's other words).

The prompt, `jev_options.md`, its regression set, `tests/fixtures/option_regression.yaml`, the two thresholds and the
pick are Fable's, as given (Dec 26). Jev is asked what every option means and never which is the user's: `state` and `read`
take the form's field alone, and this module imports nothing that reads the profile's answers. `pick` is given the user's
value by its caller and makes no call. `fields.read` calls `ask` after its own call, for each field `asks` names
(issue 1801); `form_decide.answer` calls `pick`."""

import sqlite3

from jobagent import fields, jobs, llm
from jobagent.ats import greenhouse_form as gh

PROMPT = "jev_options"
COUNT = 0.90                                         # an option gives a plain answer at or above it
CLEAR_NO = 0.10                                      # and every other option gives it at or under this
PLAIN = tuple(llm.decision_parts(PROMPT)[2])         # the 15 plain answers, in the prompt's order

# The profile lines it serves, on a choice or a multi: the five self-identifications and the two legal lines.
LINES_OF = ("demographics.gender", "demographics.hispanic_latino", "demographics.race", "demographics.veteran_status",
            "demographics.disability_status", "authorization.legally_authorized_to_work_us",
            "authorization.requires_sponsorship_now_or_future")

# The profile's word for each plain answer, as gh.normal reads it (§2.7's plain demographic answers). something_else is
# no answer of the user's, so it has none.
WORDS = {"yes": "yes", "no": "no", "decline": "decline", "male": "male", "female": "female", "non binary": "non_binary",
         "white": "white", "black or african american": "black_or_african_american", "asian": "asian",
         "hispanic or latino": "hispanic_or_latino",
         "american indian or alaska native": "american_indian_or_alaska_native",
         "native hawaiian or other pacific islander": "native_hawaiian_or_pacific_islander",
         "two or more races": "two_or_more_races",
         "middle eastern or north african": "middle_eastern_or_north_african"}


def _word(value) -> str:
    """A profile value as gh.normal reads it, true and false as yes and no; "" for anything but a text or a boolean."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    return gh.normal(value) if isinstance(value, str) else ""


def plain_of(value) -> str | None:
    """The profile's own word as a plain answer (WORDS); None for a word outside it, never a guess."""
    return WORDS.get(_word(value))


def state(field: dict) -> dict:
    """One question as Jev reads it, `{label, description, options: {o1: ...}}`, the form's own text cut as the form
    read cuts it (fields.cut, fields.options_of)."""
    return {"label": fields.cut(field.get("label"), "label")[0],
            "description": fields.cut(field.get("description"), "description")[0],
            "options": {f"o{i}": text for i, text in enumerate(fields.options_of(field), 1)}}


def _offered(field: dict) -> list[str]:
    """The field's options as the form gives them, less those the state drops as empty."""
    return [o for o in field.get("options") or [] if fields.cut(o, "option")[0]]


def _asked(field: dict, sent: dict) -> dict:
    """{key in the state: the option's own text}: every option sent, but LIST_CUT's place in a list Python cut."""
    offered, keys = _offered(field), list(sent)
    if len(offered) > fields.OPTIONS_WHOLE:
        offered = [*offered[:fields.OPTIONS_HEAD], None, *offered[-fields.OPTIONS_TAIL:]]
    return {k: o for k, o in zip(keys, offered) if o is not None}


def asks(field: dict, got: dict) -> bool:
    """Whether a field's options are read (issue 1801): its read (fields.rule's) fills one of LINES_OF, on a choice or a
    multi. The user's value plays no part, or the request would depend on the user's profile."""
    return (got["acts"] == "fill" and fields.KEYS.get(got["option"]) in LINES_OF
            and field.get("kind") in ("choice", "multi"))


def request(field: dict) -> tuple[dict, dict]:
    """(state, questions) of one field's call, one question an option; no questions for a field with no options."""
    sent = state(field)
    return sent, {k: {"option": k, "text": sent["options"][k]} for k in _asked(field, sent["options"])}


def read(conn: sqlite3.Connection, job_id: int | None, field: dict, *, console: bool = False) -> dict | None:
    """What each option of one question means: one llm.decide call, one question an option, `{meanings: {option text:
    {plain answer: p}}, llm_call_id, prompt_hash}`. None for a field with no options, or on any failure, as
    fields.read: a cancel and a call made where none may be (llm.InRequest, the fetch lane) are raised."""
    return ask(conn, job_id, field, console=console)[0]


def ask(conn: sqlite3.Connection, job_id: int | None, field: dict, *, console: bool = False) -> tuple[dict | None, bool]:
    """(read's result, whether the form's next option read is worth asking): False only when the gateway gave no reply (a
    DecideError with no status, or a job's jobs.Defer) or the budget refused the call (jobs.Defer, jobs.NeedsInput), since
    the next one would wait or be refused the same way; a reply that is an error or can't be read is this field's alone
    (issue 1971)."""
    sent, questions = request(field)
    if not questions:
        return None, True
    failures = llm.connection_failures               # a swallowed failure gives its count back (issue 625)
    try:
        got = llm.decide(PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=sent,
                         questions=questions, console=console)
    except (llm.InRequest, jobs.FetchLaneCall):
        raise
    except Exception as e:                           # a failed or refused call: nothing kept, the field is the user's
        llm.connection_failures = failures
        return None, not (isinstance(e, (jobs.Defer, jobs.NeedsInput)) or isinstance(e, llm.DecideError) and e.status is None)
    return {"meanings": {text: got.answers[k]["probabilities"] for k, text in _asked(field, sent["options"]).items()},
            "llm_call_id": got.llm_call_id, "prompt_hash": got.prompt_hash}, True


def _one(value, options: list[str], meanings: dict) -> str | None:
    """The one option a single value takes, or None (pick)."""
    word = _word(value)
    exact = [o for o in options if word and gh.normal(o) == word]
    if exact:
        return exact[0] if len(exact) == 1 else None
    plain = plain_of(value)
    if plain is None:
        return None
    given = [(meanings.get(o) or {}).get(plain) for o in options]
    hits = [o for o, p in zip(options, given) if p is not None and p >= COUNT]
    clear = sum(1 for p in given if p is not None and p <= CLEAR_NO)     # a missing probability never clears
    return hits[0] if len(hits) == 1 and clear == len(options) - 1 else None


def pick(value, field: dict, meanings: dict | None) -> list[str] | None:
    """The option each of the user's values takes, or None, and the field is the user's. An option whose text is the value, case,
    spaces and punctuation aside, comes first and needs no read; else the one option that gives its plain answer at
    COUNT or above with every other at CLEAR_NO or under. `meanings` is read's, None when it failed. A list takes an
    option of its own for each value, and more than one only on a multi."""
    wanted = value if isinstance(value, list) else [value]
    options = _offered(field)
    out = [_one(v, options, meanings or {}) for v in wanted]
    if not out or None in out or len(set(out)) != len(out) or (len(out) > 1 and field.get("kind") != "multi"):
        return None
    return out
