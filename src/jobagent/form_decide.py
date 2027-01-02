"""One function that answers a form's field under policy.jev_fields decide: which source, by Jev's read of the field and
Python's exact steps (issue 1800). Implements docs/architecture.md §2.7 (Where each answer comes from: One function that
answers a field).

The order, the legal rule and the tests a suggestion must pass are Fable's, as given (Dec 26). `answer` takes the
field, Jev's read of it (fields.rule's), what its options mean (field_options.read's) and the user's own material, and gives
one source: no word of a label fills anything here; apply.ai_aimed, apply.elsewhere (with apply.legal_key) and, with no
read, apply.is_legal only withhold. It never guesses, calls no model, queues nothing and starts no draft: a written
question takes only the user's answer, a saved one, or a draft the user already asked for. The extension's fill calls it, through
apply.page_answer (issue 1802)."""

import re

from jobagent import field_options, fields
from jobagent.agents import apply
from jobagent.ats import greenhouse_form as gh

RESUME = "résumé"                                    # the résumé's source, as apply.page_answer gives it
YOU = "you"                                          # the user's own answer's
LEGAL = ("work_authorization", "sponsorship", "legal_question")   # reads only the legal rule settles
PLACES = ("location", "city")
SUGGESTS = tuple(o for o, kinds in fields.KINDS_OF.items() if "suggest" in kinds)   # lines a box that suggests may ask
OPTION_OF = {key: option for option, key in reversed(fields.KEYS.items())}   # a form's own id to the option it asks

# The words each line of field_options.LINES_OF takes, told to the user when the profile holds another.
_YES_NO = ("yes", "no", "decline")
_GENDERS = ("male", "female", "non binary")
TAKES = {"demographics.gender": (*_GENDERS, "decline"), "demographics.hispanic_latino": _YES_NO,
         "demographics.race": tuple(w for w in field_options.WORDS if w not in ("yes", "no", *_GENDERS)),
         "demographics.veteran_status": _YES_NO, "demographics.disability_status": _YES_NO,
         "authorization.legally_authorized_to_work_us": ("yes", "no"),
         "authorization.requires_sponsorship_now_or_future": ("yes", "no")}

UNREACHED = "Jev couldn't be reached, so nothing was guessed. Fill again to try once more."
NOT_US = apply.NOT_US                               # the word patterns' path says the same (issue 2524)
ADD = "Add {key} to your profile."
NO_COMMA = "identity.location has no comma to cut the city at."
NO_PLACE = "identity.location names no city and US state, written \"City, ST\"."
NO_OPTION = "No one option is surely your profile's {key}, so it's yours."
OTHER_WORD = "{key} takes one of these words: {words}. Your profile holds another, so it's yours."
ANSWER_NO_OPTION = "The answer matches no one option of this question."
DISAGREES = "Filled by the form's own field id. Jev read it as {option} at {p:.2f}."


def _his(why: str) -> dict:
    return {"source": apply.HIS, "yours": True, "why": why}


# ------------------------------------------------------------- a box whose suggestions load as the user types

def city_of(prof: dict) -> str | None:
    """The city alone: identity.location before its first comma; None when it holds no comma."""
    city, comma, _ = str(apply.value_of(prof, "identity.location") or "").partition(",")
    return city.strip() or None if comma else None


def suggest(option: str, prof: dict) -> dict | None:
    """What to type in a box that suggests, and the rules a suggestion must pass, any one of them: {type, accept}. A
    place types the city; every other line its whole value, the phone's country its name. None when the profile can't say:
    no value, a location with no city and US state, a country code outside the table. A rule is complete in itself, so
    the extension applies it with no table: {whole}, {first, holds} or {country, code}."""
    value = apply.value_of(prof, fields.KEYS[option]) if option in SUGGESTS else None
    if value is None:
        return None
    text = apply.shown(value).strip()
    if option in PLACES:
        where = apply.city_state(text)
        if where is None:
            return None
        city, abbr, state = where
        return {"type": city, "accept": [{"whole": gh.normal(city if option == "city" else text)},
                                         {"first": gh.normal(city), "holds": [abbr, state]}]}
    if option == "phone_country":
        name = apply.COUNTRIES.get(text.upper())
        return {"type": name, "accept": [{"country": name, "code": text.upper()}]} if name else None
    return {"type": text, "accept": [{"whole": gh.normal(text)}]}


def accepts(rule: dict, text: str) -> bool:
    """Whether one suggestion passes one of suggest's rules, exactly. `whole`: its whole text is the value, case, spaces
    and punctuation aside. `first` and `holds`: its first part between commas is the city, and its text holds the state's
    code standing alone or a later part is the state's name, whole, so West Virginia is no Virginia (issue 1852).
    `country`: the country table's entry for the code (apply.country_options)."""
    if "whole" in rule:
        return bool(rule["whole"]) and gh.normal(text) == rule["whole"]
    if "first" in rule:
        first, *rest = (gh.normal(part) for part in text.split(","))
        code, state = rule["holds"]
        return first == rule["first"] and (bool(re.search(rf"\b{code}\b", text)) or gh.normal(state) in rest)
    try:
        return "country" in rule and bool(apply.country_options({}, rule["code"], [text]))
    except apply.Park:                                # it parks on no match
        return False


def one(rules: list[dict], suggestions: list[str]) -> str | None:
    """The one suggestion that passes a rule; None on none or two."""
    hits = [s for s in suggestions if any(accepts(r, s) for r in rules)]
    return hits[0] if len(hits) == 1 else None


# ------------------------------------------------------------- the legal rule, and the console's group

def beyond_us(field: dict, read: dict | None) -> str | None:
    """apply.elsewhere's line for a question Jev read as work authorization or sponsorship, sure or not, or as a legal
    question whose label is about either; else None (issue 2524). The posting's own location is `legal`'s."""
    option = (read or {}).get("option")
    if option in ("work_authorization", "sponsorship") or option == "legal_question" and apply.legal_key(field["label"]):
        return apply.elsewhere({**field, "us": True})
    return None


def legal(field: dict, read: dict, posting: dict | None) -> str | None:
    """The legal rule: the line when it leaves the field the user's, None when it doesn't. A read of one of LEGAL that doesn't
    fill is the user's, and so is any other read but a consent's that may be a legal question (fields.rule's `legal`), whichever
    line it gives; authorization and sponsorship fill only a choice, on a posting triage read as in the US, and never a
    question about another country (beyond_us). _from_key then needs the one option that means the user's yes or no."""
    option = read["option"]
    if option not in LEGAL:
        may = read["acts"] == "his" and option != "consent" and read["legal"]   # a consent takes no saved answer
        return read["why"] if may else None
    if line := beyond_us(field, read):
        return line
    if read["acts"] != "fill":
        return read["why"]
    if field["kind"] not in fields.KINDS_OF[option]:
        return fields.LINES["kind"].format(kind=field["kind"], option=option)
    return None if apply.in_us(posting) else NOT_US


def group_of(read: dict | None) -> str:
    """Where the console lists a field, from its read (apply.FORM_GROUPS): what it fills or attaches is usual, what it
    sorts is written or cover_letter, a consent yours_at_submit, a legal question flagged, everything else yours."""
    read = read or {}
    if read.get("acts") in ("fill", "attach"):
        return "usual"
    if read.get("acts") == "draft":
        return "cover_letter" if read["option"] == "cover_letter" else "written"
    return {"consent": "yours_at_submit", "legal_question": "flagged"}.get(read.get("option"), "yours")


# ------------------------------------------------------------- one field's answer

def _given(field: dict, value, source: str) -> dict:
    """An answer the user gave, now or saved: never typed with an open mark, and on a choice the options it names exactly."""
    value = apply.typed_text(value)
    if value is None:
        return _his(apply.OPEN_MARK_LINE)
    if field["kind"] in ("choice", "multi") and field["options"]:
        options = field_options.pick(_texts(value), field, None)
        return {"source": source, "options": options} if options else _his(ANSWER_NO_OPTION)
    return {"source": source, "value": _texts(value)}


def _texts(value):
    return [apply.shown(v) for v in value] if isinstance(value, list) else apply.shown(value)


def _saved(field: dict, saved) -> dict | None:
    """The user's saved answer to the same label, or None; a file takes none."""
    got = apply.bank(saved, field["label"]) if saved is not None and field["kind"] != "file" else None
    return _given(field, got["answer"], got["source"]) if got else None


def _from_key(field: dict, prof: dict, option: str, key: str, meanings: dict | None) -> dict:
    """The profile's value at a key, as the field takes it. A legal name, a self-identification or a legal line missing
    from the profile is the user's, required or not, and never read as decline; any other missing line is the user's when the form
    requires it, else the field is left empty, as today."""
    if (key == apply.LEGAL_NAME or key in field_options.LINES_OF) and apply.value_of(prof, key) is None:
        return _his(ADD.format(key=key))
    try:
        got = (apply.education_value if key.startswith("education.") else apply.from_profile)(field, prof, key)
        value, source = got["answer"], got["source"]
        if value is None:
            return {"source": apply.EMPTY}
        if field["kind"] == "suggest":
            what = suggest(option, prof)
            if what is None:
                return _his(apply.PHONE_COUNTRY_LINE if option == "phone_country" else NO_PLACE)
            return {"source": source, "suggest": what}
        if option == "phone_country" and field["options"]:
            return {"source": source, "options": apply.country_options(field, value, field["options"])}
    except apply.Park as p:
        return _his(p.why)
    if option == "city":
        value = city_of(prof)
        if value is None:
            return _his(NO_COMMA)
    if field["kind"] in ("choice", "multi") and field["options"]:
        plain = key in field_options.LINES_OF
        options = field_options.pick(value if plain else _texts(value), field, meanings if plain else None)
        if options:
            return {"source": source, "options": options}
        words = [gh.normal(apply.shown(v)) for v in (value if isinstance(value, list) else [value])]
        if plain and not set(words) <= set(TAKES[key]):
            return _his(OTHER_WORD.format(key=key, words=", ".join(TAKES[key])))
        return _his(NO_OPTION.format(key=key))
    if option in LEGAL:                               # its options were never read: none of them means the user's yes or no
        return _his(NO_OPTION.format(key=key))
    return {"source": source, "value": _texts(value)}


def _written(field: dict, read: dict, saved, drafts: dict) -> dict:
    """A field sorted as written, or a cover letter's box: the user's saved answer, else the draft the user asked for when it passed
    its checks and holds no open mark, for the user's review; else the user's when the form requires it, or empty."""
    if got := _saved(field, saved):
        return got
    if apply.ai_aimed(field):
        return _his(fields.LINES["aimed"])
    draft = drafts.get(field["name"]) or {}
    if draft.get("text") and draft.get("passed"):
        value = apply.typed_text(draft["text"])
        return _his(apply.OPEN_MARK_LINE) if value is None else {"source": apply.DRAFT, "value": value, "review": True}
    if not field["required"]:
        return {"source": apply.EMPTY}
    if draft.get("text"):
        return _his(apply.WRITTEN_FAILED.format(failures="; ".join(draft.get("failures") or []) or "it failed a check"))
    return _his(read["why"])


def _beside(got: dict, read: dict | None, option: str) -> dict:
    """The answer by the form's own id, with a sure read that names another line told to the user beside it, which never
    changes it. Only what is filled says so: a field left empty or the user's keeps its own words (issue 1852)."""
    p = (read or {}).get("p")
    if (p is None or p < fields.COUNT or not {"value", "options", "suggest", "file"} & set(got)
            or fields.KEYS.get(read["option"], read["option"]) == fields.KEYS.get(option, option)):
        return got
    return {**got, "why": DISAGREES.format(option=read["option"], p=p)}


def answer(field: dict, read: dict | None, meanings: dict | None, prof: dict, posting: dict | None, mine: dict, saved,
           drafts: dict) -> dict:
    """One field's answer (§2.7), {source} with `value` (a text, or a multi's list), `options` (exact option texts),
    `file` "resume" or `suggest` ({type, accept}); `review` true on a draft; `yours` true with `why` on what is the user's. In
    order: a hidden field is skipped; the user's own answer; a consent or a choice of one option is the user's at submit; the form's own
    field id; Jev's read, and for what it leaves the user's, the user's saved answer, never on a legal question,
    and with no read never on one apply.is_legal matches (issue 2067).

    `read` is fields.rule's for this field, None when Jev couldn't be reached; `meanings` field_options.read's, or None;
    `posting` the row with its `triage_fields`; `mine` and `drafts` the user's answers and drafts by the field's name, as
    apply.resolve takes them; `saved` the connection apply.bank reads the user's saved answers from."""
    kind, name = field["kind"], field["name"]
    if kind == "hidden":
        return {"source": apply.EMPTY}
    if kind != "file" and mine.get(name) is not None:
        return _given(field, mine[name], YOU)
    if kind == "consent" or (kind in ("choice", "multi") and len(field["options"]) == 1):
        return {"source": apply.YOURS, "yours": True, "why": fields.LINES["consent"]}
    if name == "resume":
        return _beside({"source": RESUME, "file": "resume"}, read, "resume")
    if field["group"] != "form" and field.get("dom") in apply.STANDARD:   # a page's own ids are no Greenhouse id
        key = apply.STANDARD[field["dom"]]
        return _beside(_from_key(field, prof, OPTION_OF[key], key, meanings), read, OPTION_OF[key])
    if read is None:
        got = None if apply.is_legal(field) else _saved(field, saved)   # the pattern only withholds (issue 2067)
        return got or _his(UNREACHED)
    if line := legal(field, read, posting):
        return _his(line)
    option = read["option"]
    if read["acts"] == "fill":
        return _from_key(field, prof, option, fields.KEYS[option], meanings)
    if read["acts"] == "draft":
        return _written(field, read, saved, drafts)
    if read["acts"] == "attach":
        if option == "resume":
            return {"source": RESUME, "file": "resume"}
        return _his(fields.LINES["other_attachment"]) if field["required"] else {"source": apply.EMPTY}   # no letter file exists
    if option == "consent":
        return {"source": apply.YOURS, "yours": True, "why": read["why"]}
    if got := _saved(field, saved):
        return got
    if option == "none_of_these" and not field["required"]:
        return {"source": apply.EMPTY}
    return _his(read["why"])
