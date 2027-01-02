"""The user's topics file, config/topics.yaml, loaded and checked (issue 706, the answer writer's second build). Implements
docs/architecture.md §2.6 (The form questions: the user's topics file) and §7.

your own text goes here
"""

import re
from pathlib import Path

from jobagent import llm
from jobagent.verify import ledger as lg
from jobagent.yamlio import load_yaml

ROOT = Path(__file__).resolve().parents[2]
TOPICS = ROOT / "config" / "topics.yaml"
WRITING = ROOT / "config" / "writing"
CLAIMS = ROOT / "config" / "claims.yaml"
CHECKS = ROOT / "config" / "resume-checks.yaml"
CANDIDATE = ROOT / "config" / "candidate.md"
DOCUMENTS = ("writing-1", "writing-2")               # the user's own writing, config/writing/<name>.md, unchanged
TOPIC_PROMPT, INTEREST_PROMPT = "jev_topic", "jev_interest"

BEATS = ("what", "why", "challenge", "how", "result")
TOPIC_KEYS = {"id", "name", "projects", "hard", "suits", "beats", "figures", "names", "names_when_asked", "leave_out"}
TOPIC_OPTIONAL = {"proud", "enabled", "waits_on", "his_words", "only_for"}
INTEREST_KEYS = {"id", "text", "suits", "speaks_to"}
INTEREST_OPTIONAL = {"enabled", "waits_on", "his_words"}
SPEAKS_TO = ("company", "working_there")              # an interest speaks to the company, working there, or both
ONLY_FOR = ("early_career",)                          # the one value of a topic's only_for (jev-additions, part 1)
HELD_BACK = ("hold", "interview")                     # a project audience no topic that is on may rest on
NUMBER_NAMES = ("B2B",)                               # a name with digits that is no project's, let through the number check
DASHES = ("—", "–")                                   # rule 4: a long dash, em or en, in no text
PROSE_COLON = re.compile(r"(?<!\d):|:(?!\d)")         # a colon in prose; 9:30 is no colon in prose
PHD = re.compile(r"\bPh\.?\s?D\b", re.I)                 # the user's rule of Dec 5: no PhD anywhere (issue 966)

# your own text goes here
BLOCKS = ("answer", "jobigent", "form_answers")
WITHDRAWN = "withdrawn"                               # what the user's review of Dec 14 deleted, its facts held back (issue 1271)
WITHDRAWN_KEYS = {"telling", "facts"}
WITHDRAWN_OPTIONAL = {"projects", "still_told"}
RECORD_ONLY = "the record only:"                      # a still_told place saying no telling tells the fact, then why it is kept
OPENING_FOR = ("research", "backend", "applied-ai", "applied-ai-research", "research-engineering", "llm-research",
               "startup")
FORM_ANSWERS = ("failure", "learned_fast", "feedback", "team", "strength_weakness")
JOBIGENT_KEYS = ("why", "part", "proud", "ordinary", "letters", "hard_problems", "mistakes", "taught", "start_again",
                 "link")
LINK = re.compile(r"https://[^\s/]+\.[^\s/]+(/\S*)?")   # issue 1212: the link a form asking for Jobigent's gets
JOBIGENT_PROJECT = "job-agent"


class Refused(ValueError):
    """The topics file is refused: `problems` lists every refusal, in the file's order."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def _read_yaml(path) -> dict:
    return load_yaml(Path(path).read_text(encoding="utf-8")) or {}


def option(entry_id: str) -> str:
    """An id as the Jev prompts name its option: hyphens as underscores (jev_topic.md, jev_interest.md)."""
    return entry_id.replace("-", "_")


def on(entry: dict) -> bool:
    """An entry is on unless it says `enabled: false`."""
    return entry.get("enabled", True) is not False


def _shape(kind: str, entry, keys: set, optional: set) -> list[str]:
    """An entry's keys and their types, as the grammar gives them (design 5.1)."""
    where = f"{kind} {entry.get('id')!r}" if isinstance(entry, dict) else kind
    if not isinstance(entry, dict):
        return [f"{kind}: an entry is a mapping, not {entry!r}"]
    out = []
    if missing := sorted(keys - set(entry)):
        out.append(f"{where}: lacks {', '.join(missing)}")
    if extra := sorted(set(entry) - keys - optional):
        out.append(f"{where}: holds {', '.join(extra)}, outside the grammar")
    for key in ("id", "name", "suits", "leave_out", "text"):
        if key in entry and (type(entry[key]) is not str or not entry[key].strip()):
            out.append(f"{where}: {key} is a non-empty string")
    for key in ("projects", "figures", "names", "names_when_asked"):
        if key in entry and not (isinstance(entry[key], list) and all(type(x) is str and x for x in entry[key])):
            out.append(f"{where}: {key} is a list of strings")
    if "projects" in entry and entry["projects"] == []:
        out.append(f"{where}: projects names at least one ledger project")
    if "hard" in entry and not isinstance(entry["hard"], bool):
        out.append(f"{where}: hard is true or false")
    if "proud" in entry and (type(entry["proud"]) is not int or entry["proud"] < 1):
        out.append(f"{where}: proud is his order, a whole number from 1")
    if "only_for" in entry and entry["only_for"] not in ONLY_FOR:
        out.append(f"{where}: only_for is {', '.join(ONLY_FOR)}, not {entry['only_for']!r}")
    if "beats" in entry and not (isinstance(entry["beats"], dict) and entry["beats"]                # some may go (Dec 14)
                                 and list(entry["beats"]) == [b for b in BEATS if b in entry["beats"]]
                                 and all(type(v) is str and v.strip() for v in entry["beats"].values())):
        out.append(f"{where}: beats are some of {', '.join(BEATS)}, in that order, each a non-empty string")
    if "speaks_to" in entry and not (isinstance(entry["speaks_to"], list) and entry["speaks_to"]
                                     and len(set(entry["speaks_to"])) == len(entry["speaks_to"])
                                     and set(entry["speaks_to"]) <= set(SPEAKS_TO)):
        out.append(f"{where}: speaks_to holds company, working_there or both")
    if "enabled" in entry and not isinstance(entry["enabled"], bool):
        out.append(f"{where}: enabled is true or false")
    if entry.get("enabled") is False and not (type(entry.get("waits_on")) is str and entry["waits_on"].strip()):
        out.append(f"{where}: is off, so waits_on says what it waits on")
    if "waits_on" in entry and entry.get("enabled") is not False:
        out.append(f"{where}: waits_on, but it is on")
    return out


def _quotes(where: str, quotes, docs: dict) -> list[str]:
    """Each quote {from, quote} is in the user's document word for word (design 5.1)."""
    if not isinstance(quotes, list):
        return [f"{where}: a list of {{from, quote}}"]
    out = []
    for q in quotes:
        if not isinstance(q, dict) or set(q) != {"from", "quote"} or type(q["quote"]) is not str:
            out.append(f"{where}: {q!r} is not {{from, quote}}")
        elif q["from"] not in docs:
            out.append(f"{where}: quotes from {q['from']!r}, not one of {', '.join(DOCUMENTS)}")
        elif q["quote"] not in docs[q["from"]]:
            out.append(f"{where}: quote not in {q['from']}.md word for word: {q['quote'][:60]!r}")
    return out


def _punctuation(where: str, text) -> list[str]:
    """A long dash, a semicolon or a colon in prose (design 5.1, rule 4)."""
    if type(text) is not str:
        return []
    out = [f"{where}: holds a long dash" for d in DASHES if d in text][:1]
    if ";" in text:
        out.append(f"{where}: holds a semicolon")
    if PROSE_COLON.search(text):
        out.append(f"{where}: holds a colon in prose")
    return out


def _numbers(text: str, known: str) -> list[str]:
    """The numbers of `text` as the number check reads them: each digit run and each number word above two (ledger.figures),
    a number word as its digits, with a name's own digits (Marlpit, Z3, B2B) masked first."""
    masked = text
    for m in lg.NAME.finditer(text):
        token = m[0].rstrip(".")
        if any(c.isdigit() for c in token) and (token in NUMBER_NAMES or lg._resolves(token, known)):
            masked = masked.replace(token, " ")
    norm = lambda f: str(lg.NUMBER_WORD_VALUES.get(f.lower(), f.lower().replace(",", "")))
    return [norm(f) for f in lg.figures(masked)]


def _known(backers: list, ledger: dict, topic: dict) -> str:
    return f"{lg.known_names(backers, ledger, answer=True)} {' '.join(topic.get('names') or []).lower()}"


def _topic_ledger(t: dict, backers: list, ledger: dict, inventory: list, waivable: tuple) -> list[str]:
    """The ledger's checks of a topic that is on: no project held back, every figure a value or derivation of its
    projects' facts, every beat within them (numbers, never_say, tech, held values, the inventory), every name known."""
    tid, out = t["id"], []
    for p in backers:
        if p.get("audience", "page") in HELD_BACK:
            out.append(f"topic {tid!r}: rests on {p['id']}, which the ledger holds back (audience: {p['audience']})")
    for fig in t.get("figures") or []:
        out += [f"topic {tid!r}: figure {fig!r}: {f.split(': ', 1)[-1]}" for f in
                lg.check_generated(tid, fig, backers, ledger=ledger, inventory=inventory, waivable=waivable,
                                   name_check=False, answer=True)]
    standards = _standards(backers, ledger)
    for beat, text in (t.get("beats") or {}).items():
        out += [f"topic {tid!r}: beat {beat}: {f.split(': ', 1)[-1]}" for f in
                lg.check_generated(tid, text, backers, ledger=ledger, inventory=inventory, waivable=waivable,
                                   name_check=False, answer=True)
                if not any(f.startswith(f"{tid}: names '{n}', outside ") for n in standards)]
    known = lg.known_names(backers, ledger, answer=True)
    for name in [*(t.get("names") or []), *(t.get("names_when_asked") or [])]:
        if not lg._holds_word(name.lower(), known):
            out.append(f"topic {tid!r}: names {name!r}, outside {', '.join(p['id'] for p in backers)} tech and known names")
    return out


def _standards(backers: list, ledger: dict) -> set:
    """The standards of the ledger's `meta.standards` (WCAG) whose versioned form (WCAG 2.1) its projects' tech holds: a
    beat naming the standard names no technology outside their tech (issue 1212, the user's project-13 telling)."""
    tech = [x for p in backers for x in p.get("tech") or []]
    return {s for s in (ledger.get("meta") or {}).get("standards") or []
            if any(x.startswith(f"{s} ") for x in tech)}


# The options of the prompts that name a line the user removed from the file (the user's review of Dec 14; ai-tools-verified, Dec 21),
# let through until Fable rewrites the prompt; the build that removes another line adds it here (issue 2116).
REMOVED = {INTEREST_PROMPT: frozenset({"ai_layer", "whole_system", "planning", "ai_tools_verified", "messy_integrations",
                                       "near_product", "research_tooling", "model_serving", "customer_and_build",
                                       "agent_harness", "data_first"})}


def _options(prompt: str, ids: list[str], which: str) -> list[str]:
    """The prompt's options are the ids, as the prompt names them, in the file's order (design 5.1). An option of a line
    the user removed (REMOVED) is no refusal; any other that is not one of `ids` is, a misspelled one and one of a line the
    file holds but has off among them."""
    try:
        got = list(llm.decision_parts(prompt)[2])
    except (OSError, ValueError) as e:
        return [f"{prompt}.md can't be read for its options ({e})"]
    want = [option(i) for i in ids]
    got = [g for g in got if g in want or g not in REMOVED.get(prompt, ())]
    if got == want:
        return []
    missing, extra = [w for w in want if w not in got], [g for g in got if g not in want]
    detail = (f"lacks {', '.join(missing)}" if missing else "") + ("; " if missing and extra else "") + \
             (f"has {', '.join(extra)}, which the file doesn't" if extra else "")
    return [f"{prompt}.md's options are not {which} in the file's order" + (f": {detail}" if detail else ", but in another order")]


def problems(data: dict, *, ledger: dict, docs: dict, inventory: list, waivable: tuple = (), prompts: bool = True) -> list[str]:
    """Every refusal of the topics file `data` against the ledger and the user's documents, in the file's order (design 5.1)."""
    out = []
    lists = {"interests": data.get("interests"), "topics": data.get("topics"), "closings": data.get("closings"),
             "voice_samples": data.get("voice_samples"), "rewrites": data.get("rewrites")}
    for name, entries in lists.items():
        if not isinstance(entries, list) or not entries:
            out.append(f"no {name} list")
    if out:
        return out
    if extra := sorted(set(data) - set(lists) - set(BLOCKS) - {WITHDRAWN}):
        out.append(f"holds {', '.join(extra)}, outside the grammar")
    projects = {p.get("id"): p for p in ledger.get("projects") or []}
    seen: dict[str, set] = {"interest": set(), "topic": set(), "closing": set()}

    def unique(kind, entry):
        eid = entry.get("id") if isinstance(entry, dict) else None
        if isinstance(eid, str):
            if eid in seen[kind]:
                out.append(f"{kind} {eid!r}: the id is used twice")
            seen[kind].add(eid)

    for i in lists["interests"]:
        out += _shape("interest", i, INTEREST_KEYS, INTEREST_OPTIONAL)
        if not isinstance(i, dict):
            continue
        unique("interest", i)
        out += _punctuation(f"interest {i.get('id')!r}: text", i.get("text"))
        if "his_words" in i:
            out += _quotes(f"interest {i.get('id')!r}: his_words", i["his_words"], docs)

    proud = {}
    for t in lists["topics"]:
        shape = _shape("topic", t, TOPIC_KEYS, TOPIC_OPTIONAL)
        out += shape
        if not isinstance(t, dict):
            continue
        unique("topic", t)
        tid = t.get("id")
        if isinstance(t.get("proud"), int):
            if t["proud"] in proud:
                out.append(f"topic {tid!r}: proud {t['proud']} is {proud[t['proud']]!r}'s too")
            proud.setdefault(t["proud"], tid)
        names = [n for n in t.get("projects") or [] if isinstance(n, str)]
        if unknown := [n for n in names if n not in projects]:
            out.append(f"topic {tid!r}: names projects the ledger doesn't have: {', '.join(unknown)}")
        beats = t.get("beats") if isinstance(t.get("beats"), dict) else {}
        for beat, text in beats.items():
            out += _punctuation(f"topic {tid!r}: beat {beat}", text)
        backers = [projects[n] for n in names if n in projects]
        known = _known(backers, ledger, t)
        allowed = {n for fig in t.get("figures") or [] if isinstance(fig, str) for n in _numbers(fig, known)}
        for beat, text in beats.items():
            if type(text) is str:
                out += [f"topic {tid!r}: beat {beat}: holds {n}, which is not among its figures"
                        for n in dict.fromkeys(_numbers(text, known)) if n not in allowed]
        if "his_words" in t:
            out += _quotes(f"topic {tid!r}: his_words", t["his_words"], docs)
        if on(t) and not unknown and not shape:          # the ledger reads only a well-formed topic
            try:
                out += _topic_ledger(t, backers, ledger, inventory, waivable)
            except ValueError as e:                  # a derived figure of the ledger that doesn't hold
                out.append(f"topic {tid!r}: {e}")

    for c in lists["closings"]:
        out += _shape("closing", c, {"id", "text"}, set())
        if isinstance(c, dict):
            unique("closing", c)
            out += _punctuation(f"closing {c.get('id')!r}: text", c.get("text"))
    out += _quotes("voice_samples", lists["voice_samples"], docs)
    for n, r in enumerate(lists["rewrites"], 1):
        if not isinstance(r, dict) or set(r) != {"before", "after", "why"} or not all(type(v) is str for v in r.values()):
            out.append(f"rewrite {n}: is {{before, after, why}}, each a string")
            continue
        out += _punctuation(f"rewrite {n}: after", r["after"])

    out += withdrawn_problems(data, ledger)
    topic_ids_all = [t["id"] for t in lists["topics"] if isinstance(t, dict) and isinstance(t.get("id"), str)]
    out += material_problems(data, projects=projects, ledger=ledger, inventory=inventory, waivable=waivable,
                             topic_ids=topic_ids_all)

    if prompts:
        topic_ids = [t["id"] for t in lists["topics"] if isinstance(t, dict) and isinstance(t.get("id"), str)]
        interests = [i for i in lists["interests"] if isinstance(i, dict) and isinstance(i.get("id"), str)]
        out += _options(TOPIC_PROMPT, topic_ids, "every topic")
        out += _options(INTEREST_PROMPT, [i["id"] for i in interests if on(i)], "every interest that is on")
    return out


def withdrawn_problems(data: dict, ledger: dict) -> list[str]:
    """The refusals of the `withdrawn` list (issue 1271): an entry outside {telling, facts, projects?, still_told?}, a

your own text goes here
"""
    entries = data.get(WITHDRAWN)
    if entries is None:
        return []
    if not isinstance(entries, list):
        return ["withdrawn: is a list"]
    out, seen = [], set()
    facts = {f.get("id") for p in ledger.get("projects") or [] for f in p.get("facts") or []}
    projects = {p.get("id") for p in ledger.get("projects") or []}
    telling = [t for t in data.get("topics") or [] if isinstance(t, dict) and on(t)]   # off tells nothing (hot 6, Dec 21)
    told = {pid for t in telling for pid in t.get("projects") or []}
    try:
        own = own_texts(data)
    except (AttributeError, KeyError, TypeError):    # a block outside its shape: material_problems names it
        own = None
    said = {pid: tid for tid, e in (own or {}).items() for pid in e["projects"]}
    for e in entries:
        if not isinstance(e, dict) or not set(e) >= WITHDRAWN_KEYS or set(e) - WITHDRAWN_KEYS - WITHDRAWN_OPTIONAL \
                or not isinstance(e["telling"], str) or not isinstance(e["facts"], list) \
                or not isinstance(e.get("projects", []), list) or not isinstance(e.get("still_told", {}), dict):
            out.append(f"withdrawn {e.get('telling') if isinstance(e, dict) else e!r}: is {{telling, facts, projects?, "
                       f"still_told?}}, facts and projects lists, still_told a mapping")
            continue
        where = f"withdrawn {e['telling']!r}"
        if e["telling"] in seen:
            out.append(f"{where}: named twice")
        seen.add(e["telling"])
        kept = e.get("still_told") or {}
        if unknown := [f for f in [*e["facts"], *kept] if f not in facts]:
            out.append(f"{where}: names facts the ledger doesn't have: {', '.join(map(str, unknown))}")
        if both := [f for f in e["facts"] if f in kept]:
            out.append(f"{where}: holds back and keeps {', '.join(both)}")
        for pid in e.get("projects") or []:
            if pid not in projects:
                out.append(f"{where}: names a project the ledger doesn't have: {pid}")
            elif pid in told:
                out.append(f"{where}: holds back {pid}, which a topic still tells")
            elif pid in said:
                out.append(f"{where}: holds back {pid}, which his text {said[pid]} rests on")
        if own is not None:
            out += [f"{where}: {fid} is still told by {place!r}, which is no telling of the file"
                    for fid, place in kept.items() if _untold(place, telling, own)]
    return out


def _untold(place, telling: list, own: dict) -> bool:
    """Whether a `still_told` place names no telling still in the file. A place is a topic that is on, with the beats
    that tell the fact ("jobigent-calibration, challenge and how"), an id of `own_texts` ("form:failure"), or
    RECORD_ONLY and why the fact is kept though nothing tells it."""
    if type(place) is not str:
        return True
    if place.startswith(RECORD_ONLY):
        return not place[len(RECORD_ONLY):].strip()
    tid, _, beats = (x.strip() for x in place.partition(","))
    if tid in own:
        return False
    topic = next((t for t in telling if t.get("id") == tid), None)
    return topic is None or bool(beats) and not set(beats.split(" and ")) <= set(topic.get("beats") or {})


def withdrawn(data: dict) -> dict:
    """{facts, projects}: the fact ids and project ids every `withdrawn` entry holds back (issue 1271); both empty when
    the file has no such list."""
    entries = [e for e in data.get(WITHDRAWN) or [] if isinstance(e, dict)]
    return {"facts": {f for e in entries for f in e.get("facts") or []},
            "projects": {p for e in entries for p in e.get("projects") or []}}


_FILE_WITHDRAWN: dict = {}


def file_withdrawn(path=TOPICS) -> dict:
    """`withdrawn` of the topics file at `path`, read again only when the file changes: what a caller that holds no
    loaded topics file leaves out (mindset.view_projects)."""
    path = Path(path)
    key = (str(path), path.stat().st_mtime_ns)        # a missing file raises (rule 6)
    if key not in _FILE_WITHDRAWN:
        _FILE_WITHDRAWN.clear()
        _FILE_WITHDRAWN[key] = withdrawn(_read_yaml(path))
    return _FILE_WITHDRAWN[key]


def _material_text(where: str, text, backers: list, *, ledger: dict, inventory: list, waivable: tuple,
                   figures=(), counts=(), said: bool = True) -> list[str]:
    """The checks of one text of the answer material (issue 966): a long dash, a semicolon or a colon in prose when
    the user would say it (`said`); a PhD; each number among `figures`, or none but its `counts` when it rests on job-agent;
    and the ledger's check of what it states against its projects (`backers`): numbers, never_say, tech, held values,
    the inventory and the Jobigent ban."""
    if type(text) is not str or not text.strip():
        return [f"{where}: is a non-empty string"]
    out = _punctuation(where, text) if said else [f"{where}: holds a long dash" for d in DASHES if d in text][:1]
    if m := PHD.search(text):
        out.append(f"{where}: says {m[0]!r}, and no PhD is named anywhere")
    jobigent = any(p.get("id") == JOBIGENT_PROJECT for p in backers)
    for c in counts:
        if c not in text:
            out.append(f"{where}: counts {c!r}, which its text doesn't say")
    plain = text
    for c in counts:
        plain = plain.replace(c, " ".join(w for w in c.split() if not lg.figures(w)))
    known = _known(backers, ledger, {})
    if jobigent:
        out += [f"{where}: holds {n}, and {JOBIGENT_PROJECT} takes no number but its counts"
                for n in dict.fromkeys(_numbers(plain, known))]
        out += [f"{where}: figure {f!r}, and {JOBIGENT_PROJECT} takes no figures" for f in figures]
    else:
        allowed = {n for fig in figures if isinstance(fig, str) for n in _numbers(fig, known)}
        out += [f"{where}: holds {n}, which is not among its figures"
                for n in dict.fromkeys(_numbers(plain, known)) if n not in allowed]
        for fig in figures:
            out += [f"{where}: figure {fig!r}: {f.split(': ', 1)[-1]}" for f in
                    lg.check_generated(where, fig, backers, ledger=ledger, inventory=inventory, waivable=waivable,
                                       name_check=False, answer=True)]
    try:
        found = lg.check_generated(where, plain, backers, ledger=ledger, inventory=inventory, waivable=waivable,
                                   name_check=False, answer=True)
    except ValueError as e:                          # a derived figure of the ledger that doesn't hold
        return out + [f"{where}: {e}"]
    if jobigent:                                     # its numbers are refused above, each by name, once
        found = [f for f in found if "no_figures" not in f and "number word" not in f and ": number " not in f]
    # The never_say held to is the projects' own (issue 966). The roles' list keeps the Co-Founder title off the page,
    # and the user's rule of Dec 5 lets an answer say co-founder, so the user's approved text is not held to it.
    own = {n for p in backers for n in p.get("never_say") or []}
    roles = {n for r in ledger.get("roles") or [] for n in r.get("never_say") or []} - own
    found = [f for f in found if not any(f.endswith(f"contains forbidden phrase '{n}'") for n in roles)]
    return out + [f"{where}: {f.split(': ', 1)[-1]}" for f in found]


def _strings(where: str, value) -> list[str]:
    return [] if isinstance(value, list) and value and all(type(x) is str for x in value) else \
        [f"{where}: is a non-empty list of strings"]


def _entry(kind: str, e, keys: set, optional: set, projects: dict) -> tuple[list[str], list]:
    """An entry of the material that rests on projects: its shape, and its backers when it is well formed."""
    out = _shape(kind, e, keys, optional)
    if not isinstance(e, dict):
        return out, []
    if "counts" in e:
        out += _strings(f"{kind} {e.get('id')!r}: counts", e["counts"])
    names = [n for n in e.get("projects") or [] if isinstance(n, str)]
    if unknown := [n for n in names if n not in projects]:
        out.append(f"{kind} {e.get('id')!r}: names projects the ledger doesn't have: {', '.join(unknown)}")
    return out, ([] if out else [projects[n] for n in names])


def material_problems(data: dict, *, projects: dict, ledger: dict, inventory: list, waivable: tuple = (),
                      topic_ids: list = ()) -> list[str]:
    """Every refusal of the answer material of Dec 5, the blocks `answer`, `jobigent` and `form_answers` (issue 966),
    in the file's order. A block the file doesn't hold is no refusal; the real file holds all three."""
    out, kw = [], {"ledger": ledger, "inventory": inventory, "waivable": waivable}

    def checked(where, e, backers, text_keys=("text",)):
        res = []
        for key in text_keys:
            res += _material_text(f"{where}: {key}" if key != "text" else where, e.get(key), backers,
                                  figures=e.get("figures") or [], counts=e.get("counts") or [], **kw)
        return res

    if "answer" in data:
        a = data["answer"]
        if not isinstance(a, dict) or set(a) != {"openings", "brings", "wants_next", "closing"}:
            out.append("answer: holds openings, brings, wants_next and closing, and nothing else")
            a = a if isinstance(a, dict) else {}
        openings = a.get("openings")
        if not isinstance(openings, list) or [o.get("for") if isinstance(o, dict) else None for o in openings] != list(OPENING_FOR):
            out.append(f"answer: openings are one a kind of job, in this order: {', '.join(OPENING_FOR)}")
        seen = set()
        for o in openings if isinstance(openings, list) else []:
            shape, backers = _entry("opening", o, {"id", "for", "text", "projects", "figures"}, set(), projects)
            out += shape
            if isinstance(o, dict) and o.get("id") in seen:
                out.append(f"opening {o.get('id')!r}: the id is used twice")
            if isinstance(o, dict):
                seen.add(o.get("id"))
                if o.get("for") not in OPENING_FOR:
                    out.append(f"opening {o.get('id')!r}: for is one of {', '.join(OPENING_FOR)}, not {o.get('for')!r}")
                if not shape:
                    out += checked(f"opening {o['id']!r}", o, backers)
        for name, extra in (("brings", {"also_usable"}), ("wants_next", {"why_industry"}), ("closing", {"slot"})):
            if name not in a:
                continue
            e = a[name]
            shape, backers = _entry(name, {"id": name, **e} if isinstance(e, dict) else e,
                                    {"id", "text", "projects", "figures", *extra}, set(), projects)
            out += [line.replace(f"{name} {name!r}", f"answer {name}") for line in shape]
            if shape:
                continue
            out += checked(f"answer {name}", e, backers)
            if name == "brings":
                out += _strings("answer brings: also_usable", e["also_usable"])
                for n, line in enumerate(e["also_usable"] if isinstance(e["also_usable"], list) else [], 1):
                    out += _material_text(f"answer brings: also_usable {n}", line, backers, figures=e["figures"], **kw)
            elif name == "wants_next":
                out += _material_text("answer wants_next: why_industry", e["why_industry"], backers,
                                      figures=e["figures"], **kw)
            elif type(e["slot"]) is not str or e["slot"] not in e["text"]:
                out.append("answer closing: slot is the named slot its text holds, as [your domain]")

    if "jobigent" in data:
        j = data["jobigent"] if isinstance(data["jobigent"], dict) else {}
        if not isinstance(data["jobigent"], dict) or list(j) != [k for k in JOBIGENT_KEYS if k in j]:   # some may go (Dec 14)
            out.append(f"jobigent: holds some of {', '.join(JOBIGENT_KEYS)}, in that order, and nothing else")
        ja = [projects[JOBIGENT_PROJECT]] if JOBIGENT_PROJECT in projects else []
        if not ja:
            out.append(f"jobigent: the ledger has no {JOBIGENT_PROJECT}")
        else:
            if "link" in j and not (type(j["link"]) is str and LINK.fullmatch(j["link"])):
                out.append(f"jobigent link: is one https link, not {j['link']!r}")
            for key in ("why", "part", "letters", "start_again"):
                if key in j:
                    out += _material_text(f"jobigent {key}", j[key], ja, said=key != "letters", **kw)
            if "proud" in j:
                p = j["proud"]
                if not isinstance(p, dict) or set(p) != {"points", "jev"}:
                    out.append("jobigent proud: holds points and jev, his line")
                else:
                    out += _strings("jobigent proud: points", p["points"])
                    for n, line in enumerate(p["points"] if isinstance(p["points"], list) else [], 1):
                        out += _material_text(f"jobigent proud: point {n}", line, ja, said=False, **kw)
                    out += _material_text("jobigent proud: jev", p["jev"], ja, **kw)
            for key, said in (("ordinary", False), ("mistakes", True)):
                if key in j:
                    out += _strings(f"jobigent {key}", j[key])
                    for n, line in enumerate(j[key] if isinstance(j[key], list) else [], 1):
                        out += _material_text(f"jobigent {key} {n}", line, ja, said=said, **kw)
            if "taught" in j:
                t = j["taught"]
                if not isinstance(t, dict) or set(t) - {"text", "counts"} or "text" not in t:
                    out.append("jobigent taught: holds text and counts?")
                else:
                    if "counts" in t:
                        out += _strings("jobigent taught: counts", t["counts"])
                    out += _material_text("jobigent taught", t["text"], ja, counts=t.get("counts") or [], **kw)
            hard = j.get("hard_problems")
            if "hard_problems" in j:
                if not isinstance(hard, list) or not hard:
                    out.append("jobigent hard_problems: a list of {id, rank, text, topic}")
                    hard = []
                for n, h in enumerate(hard, 1):
                    shape = _shape("hard problem", h, {"id", "rank", "text", "topic"}, {"counts"})
                    if isinstance(h, dict):
                        if h.get("rank") != n:
                            shape.append(f"hard problem {h.get('id')!r}: rank is {h.get('rank')!r}, not {n}, its place in his order")
                        if h.get("topic") is not None and h.get("topic") not in topic_ids:
                            shape.append(f"hard problem {h.get('id')!r}: topic {h.get('topic')!r} is no topic of the file")
                        if "counts" in h:
                            shape += _strings(f"hard problem {h.get('id')!r}: counts", h["counts"])
                    out += shape
                    if not shape:
                        out += _material_text(f"hard problem {h['id']!r}", h["text"], ja,
                                              counts=h.get("counts") or [], **kw)

    if "form_answers" in data:
        fa = data["form_answers"]
        got = [f.get("id") if isinstance(f, dict) else None for f in fa] if isinstance(fa, list) else None
        if got is None or got != [i for i in FORM_ANSWERS if i in got]:                       # some may go (Dec 14)
            out.append(f"form_answers: at most one each, in this order: {', '.join(FORM_ANSWERS)}")
        for f in fa if isinstance(fa, list) else []:
            shape, backers = _entry("form answer", f, {"id", "text", "projects", "figures"}, set(), projects)
            out += shape
            if not shape:
                out += checked(f"form answer {f['id']!r}", f, backers)
    return out


def documents(writing=WRITING) -> dict:
    """{name: text} of the user's two documents in config/writing/. A missing one raises (rule 6: missing data fails loudly)."""
    return {name: (Path(writing) / f"{name}.md").read_text(encoding="utf-8") for name in DOCUMENTS}


def load(path=TOPICS, *, claims=CLAIMS, writing=WRITING, checks=CHECKS, candidate=CANDIDATE, prompts: bool = True) -> dict:
    """The topics file's lists, {interests, topics, closings, voice_samples, rewrites}, each in the file's order, and the
    blocks of issue 966 it holds, {answer, jobigent, form_answers}. Raises
    Refused naming every refusal (design 5.1), and OSError when the file, the ledger or one of the user's documents can't be
    read. `claims` is the ledger or its path. `prompts` False leaves the Jev prompts' options unchecked."""
    data = _read_yaml(path)
    ledger = claims if isinstance(claims, dict) else _read_yaml(claims)
    waivable = tuple(_read_yaml(checks).get("waivable_never_say") or [])
    found = problems(data, ledger=ledger, docs=documents(writing), inventory=lg.not_in_inventory(candidate),
                     waivable=waivable, prompts=prompts)
    if found:
        raise Refused(found)
    return {k: data[k] for k in ("interests", "topics", "closings", "voice_samples", "rewrites", *BLOCKS, WITHDRAWN)
            if k in data}


def report(material: dict) -> list[str]:
    """What `cli topics` prints of a file that loaded: each interest and topic in the file's order, on or what it waits
    on, then the counts."""
    lines = [f"{len(material['interests'])} interests, {sum(map(on, material['interests']))} on:"]
    for i in material["interests"]:
        state = "on" if on(i) else f"off, waits on {i['waits_on']}"
        lines.append(f"  {i['id']}: speaks to {' and '.join(i['speaks_to'])}; {state}")
    lines.append(f"{len(material['topics'])} topics, {sum(map(on, material['topics']))} on:")
    for t in material["topics"]:
        marks = [f"proud {t['proud']}"] if "proud" in t else []
        marks += ["hard"] if t["hard"] else []
        marks += [f"only for {t['only_for'].replace('_', ' ')}"] if "only_for" in t else []
        state = "on" if on(t) else f"off, waits on {t['waits_on']}"
        figures = ", ".join(t["figures"]) or "none"
        lines.append(f"  {t['id']}: {', '.join([*marks, state])}; projects {', '.join(t['projects'])}; figures {figures}")
    quotes = sum(len(e.get("his_words") or []) for e in [*material["interests"], *material["topics"]])
    lines.append(f"{len(material['closings'])} closings, {len(material['voice_samples'])} voice samples, "
                 f"{len(material['rewrites'])} rewrites, {quotes} quotes of his words, each in config/writing/ word for word.")
    if a := material.get("answer"):                  # issue 966: the answer material of Dec 5, read by no writer yet
        lines.append(f"answer: {len(a['openings'])} openings ({', '.join(o['for'] for o in a['openings'])}); "
                     f"brings with {len(a['brings']['also_usable'])} lines also usable; wants_next with why_industry; "
                     f"the closing, its slot {a['closing']['slot']}.")
    if j := material.get("jobigent"):
        hard = ", ".join(f"{h['rank']} {h['id']}" + (f" ({h['topic']})" if h.get("topic") else "")
                         for h in j.get("hard_problems") or [])
        said = {"proud": f"proud ({len((j.get('proud') or {}).get('points') or [])} points and the Jev line)",
                "ordinary": f"{len(j.get('ordinary') or [])} ordinary",
                "mistakes": f"{len(j.get('mistakes') or [])} mistakes"}
        held = [said.get(k, k) for k in j if k not in ("hard_problems", "link")]     # a key the user removed is not named (Dec 14)
        parts = [", ".join(held)] if held else []
        parts += [f"hard problems in his order: {hard or 'none'}"] if "hard_problems" in j else []
        parts += [f"link {j['link']}"] if j.get("link") else []
        lines.append(f"jobigent: {'; '.join(parts)}.")
    if fa := material.get("form_answers"):
        lines.append(f"form_answers: {', '.join(f['id'] for f in fa)}. No writer reads these three blocks yet.")
    return lines


# ---------------------------------------------------------------- the ids of the user's own text (issue 971; Fable, Dec 6, 1)

OWN_KINDS = ("opening", "closing", "wants_next", "text", "form", "hard", "jobigent")   # an id's kind, before its colon
JOBIGENT_TEXTS = ("why", "part", "start_again")       # jobigent:<key>, each the user's text as it stands


def own_texts(material: dict) -> dict:
    """{id: {kind, text, projects, figures, counts, for?, topic?, slot?}}: every text of the blocks `answer`, `jobigent`
    and `form_answers` under its id (Fable's CHANGES of Dec 6, section 1), in that table's order; `also_usable`, the
    proud points, the ordinary list and the letters' notes are no text of the user's to quote, so they have none. A block the
    material doesn't hold gives nothing."""
    out: dict[str, dict] = {}

    def put(tid, text, entry, **extra):
        out[tid] = {"kind": tid.split(":", 1)[0], "text": " ".join(str(text).split()),
                    "projects": list(entry.get("projects") or []), "figures": list(entry.get("figures") or []),
                    "counts": list(entry.get("counts") or []), **extra}

    a = material.get("answer") or {}
    for o in a.get("openings") or []:
        put(f"opening:{o['id']}", o["text"], o, **{"for": o["for"]})
    if a.get("closing"):
        put("closing", a["closing"]["text"], a["closing"], slot=a["closing"]["slot"])
    if a.get("wants_next"):
        put("wants_next", a["wants_next"]["text"], a["wants_next"])
    if a.get("brings"):
        put("text:brings", a["brings"]["text"], a["brings"])
    if a.get("wants_next"):
        put("text:why_industry", a["wants_next"]["why_industry"], a["wants_next"])
    for f in material.get("form_answers") or []:
        put(f"form:{f['id']}", f["text"], f)
    j = material.get("jobigent") or {}
    ja = {"projects": [JOBIGENT_PROJECT]}
    for h in sorted(j.get("hard_problems") or [], key=lambda h: h["rank"]):
        put(f"hard:{h['id']}", h["text"], {**ja, "counts": h.get("counts") or []}, topic=h.get("topic"), rank=h["rank"])
    for key in JOBIGENT_TEXTS:
        if j.get(key):
            put(f"jobigent:{key}", j[key], ja)
    if (j.get("proud") or {}).get("jev"):
        put("jobigent:jev", j["proud"]["jev"], ja)
    for n, line in enumerate(j.get("mistakes") or [], 1):
        put(f"jobigent:mistake-{n}", line, ja)
    if j.get("taught"):
        put("jobigent:taught", j["taught"]["text"], {**ja, "counts": j["taught"].get("counts") or []})
    return out


def link(material: dict) -> str | None:
    """The link for Jobigent a form asking for one gets, `jobigent.link` (issue 1212), or None."""
    return (material.get("jobigent") or {}).get("link")


def filled(entry: dict, domain: str | None = None) -> str:
    """A text as it is said: the closing with its slot filled by the plan's field, `domain`; every other as it stands."""
    text = entry["text"]
    if entry.get("slot") and domain:
        text = text.replace(entry["slot"], domain)
    return text


def own_sentences(entry: dict, domain: str | None = None) -> list[str]:
    """A text's sentences, in the user's order, as the story bank's are cut (stories.split), whitespace made one."""
    from jobagent import stories
    return [" ".join(x.split()) for x in stories.split(filled(entry, domain))]


def own_problems(where: str, sentence: str, entry: dict, *, ledger: dict, inventory: list,
                 waivable: tuple = ()) -> list[str]:
    """One sentence taken from the user's text, held to rule 5 as the loader holds the whole text (_material_text): its
    projects' facts, numbers, never_say, tech, held values and the inventory, its entry's figures, and on job-agent no
    number but the counting phrases its text keeps, those it says (issue 971, build item 2). Since issue 1037 no check
    calls it: a sentence of the user's in a form answer or a mindset letter is approved text (rule 5)."""
    projects = {p["id"]: p for p in ledger.get("projects") or []}
    backers = [projects[n] for n in entry.get("projects") or [] if n in projects]
    counts = [c for c in entry.get("counts") or [] if c in sentence]
    return _material_text(where, sentence, backers, ledger=ledger, inventory=inventory, waivable=waivable,
                          figures=entry.get("figures") or [], counts=counts)
