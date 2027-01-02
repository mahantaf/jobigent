"""
The voice check: one whole written section (a summary the tailor writes, an
answer, a cover letter) scored for how much it reads as a model's and not as
the user's own writing. Implements docs/architecture.md §4 (The voice check).

`check(text, kind)` returns {score, words, hits}, each hit {rule, weight,
sentence}; the score is 100 times the sum of the hits' weights over the
section's words. `calibrate(labels)` scores the texts of
`config/voice-labels.yaml` against the user's own answers, for
`cli calibrate-voice`. Stdlib only: no model, no network, nothing written.
The answer writer records `check` with each draft (issue 347): it fails nothing, and a section above
policy.voice_threshold goes to the edit pass (issue 351). `reader_calibrate(labels, readings)` holds the second
reader's recorded answers against the user's labels, for `cli calibrate-voice` too.
From issue 707 (§4, The user's voice rules) each of the user's voice rules is judged by Jev, the jev_rules prompt, one sentence at a
time: `rules_states` builds its state, `read_rules` asks it and fails a sentence at policy.voice_rules_threshold, and
`report` keeps Python's patterns, round 1's included, as a report that fails nothing, with `notes` (the semicolon
note) and `disagreements` (a pattern against Jev, for `cli calibrate-voice`).
"""

import re

KINDS = ("summary", "answer", "cover_letter")
THRESHOLDS = range(0, 21)                    # the whole thresholds calibrate-voice reports (§4)
LONG_SENTENCE = 35                           # words; a sentence over this is long
SHORT_SENTENCE = 10                          # words; a sentence of this many or fewer is short
SHORT_RUN = 5                                # sentences; a section with this many and no short one hits
DENSITY_WORDS = 40                           # words; number density reads a section this long or longer
DENSITY_LIMIT = 2.5                          # numbers per 100 words; more than this hits
LIST_ITEM_WORDS = 4                          # words; a list's middle item is at most this long


def _phrases(*words: str) -> re.Pattern:
    """Any of `words`, matched in any case, whole words at each end where the phrase begins or ends with one."""
    alts = [(r"\b" if w[0].isalnum() else "") + re.escape(w) + (r"\b" if w[-1].isalnum() else "") for w in words]
    return re.compile("|".join(alts), re.I)


COLON = re.compile(r":\s+\w")                # a colon followed by a word; never 5:40 or https://

# The rules, in §4's order: name -> (weight, where, pattern). `where` is "first" (the opening sentence only),
# "rest" (every sentence but the first), "each" (every sentence) or "section" (the whole section, no pattern).
# A sentence-level rule hits a sentence at most once.
RULES = {
    "colon in the opening sentence": (3, "first", COLON),
    "colon": (1, "rest", COLON),
    "contrast tail": (2, "each", _phrases(", never", "rather than", "without ever", ", not by", ", not with",
                                          ", not just", "instead of")),
    "neat closer": (2, "each", _phrases("before it counts", "before trusting", "than hope", "say so plainly",
                                        "imply otherwise", "whose every")),
    "the prompt's own words": (3, "each", _phrases("my page", "the page", "beyond the page", "the posting", "your posting",
                                                   "career record", "career facts", "candidate facts", "my record")),
    "stock frame": (2, "each", _phrases("what draws me", "lines up with", "the same habit", "that habit", "I'd point to",
                                        "I would point to", "my closest", "the closest work", "both halves")),
    "volunteered disclaimer": (2, "each", _phrases("honestly", "I won't call", "though not with", "was never put",
                                                   "I would rather say", "not yet done")),
    "role wording copied whole": (2, "each", _phrases("alone as its sole", "reviewing every change", "under their accounts",
                                                      "led and did", "where I was second author")),
    "topic frame opener": (1, "each", re.compile(r"^(?:On|For) [^,]{2,30},")),
    "list of exactly three": (1, "each", None),          # _three_list
    "long sentence": (1, "each", None),                  # over LONG_SENTENCE words
    "compound that lost its hyphen": (1, "each", _phrases(
        "fine tuned", "hand labeled", "hand labelled", "AI generated", "hands on", "two model", "retrieval augmented",
        "human written", "top tier", "worst case", "labeled by hand", "labelled by hand")),
    "contraction": (0.5, "each", re.compile(
        r"\b(?:\w+n't|\w+'re|\w+'ve|\w+'ll|\w+'d|I'm|(?:it|that|there|here|what|who|let|he|she)'s)\b", re.I)),
    "third person about himself": (3, "each", re.compile(r"\b(?:His|He) [A-Za-z]")),
    "role noun opener": (1, "first", re.compile(r"\b(?:engineer|researcher|architect|developer|scientist)s? who \w+s\b", re.I)),
    "no short sentence": (2, "section", None),
    "number density": (2, "section", None),
}

SPLIT = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])|\s*\n+\s*")
# A dot that ends one of these ends no sentence (issue 358): a single capital letter ("U.S."), a lower-case
# abbreviation with inner dots ("e.g.", "i.e."), a title ("Dr.", "Mr.", "Mrs.", "Ms.") or a month's short form.
ABBREVIATION = re.compile(r"(?:^|(?<=[^\w]))(?:[A-Z]|[a-z](?:\.[a-z])+|Dr|Mr|Mrs|Ms"
                          r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.$")
# The fifty states, for the list rule's near miss "Boston, Massachusetts, and ..." (issue 358).
STATES = frozenset((
    "Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho Illinois "
    "Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota Mississippi Missouri "
    "Montana Nebraska Nevada Ohio Oklahoma Oregon Pennsylvania Tennessee Texas Utah Vermont Virginia Washington "
    "Wisconsin Wyoming").split()) | {"New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina",
                                     "North Dakota", "Rhode Island", "South Carolina", "South Dakota", "West Virginia"}
CLAUSE_OPENER = re.compile(r"(?:which|who|where|that)\b", re.I)
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*")


def sentences(text: str) -> list[str]:
    """`text`'s sentences, as written: a new one after . ! or ? and a space before a capital or a digit, and at a line
    break; never after a dot that ends an abbreviation (ABBREVIATION: "U.S.", "e.g.", "Dr.", "Sept.")."""
    text = text.replace("’", "'")
    out, start = [], 0
    for m in SPLIT.finditer(text):
        if "\n" not in m[0] and ABBREVIATION.search(text[start:m.start()]):
            continue                                 # "Dr. Smith", "a U.S. Person": the same sentence goes on
        out.append(text[start:m.start()])
        start = m.end()
    out.append(text[start:])
    return [s.strip() for s in out if s and s.strip()]


def words(text: str) -> int:
    """The words in `text`: whitespace-separated tokens holding a letter or a digit."""
    return sum(1 for t in text.split() if any(c.isalnum() for c in t))


def numbers(text: str) -> int:
    """The numbers written in digits in `text`; 1,262 and 3.5 are one each."""
    return len(NUMBER.findall(text))


def _three_list(sentence: str, item_words: int = LIST_ITEM_WORDS) -> bool:
    """Whether `sentence` holds a list of exactly three, "a, b, and c" or "a, b and c": split at commas, the part with
    the "and" closes the list, the one before it (with an Oxford comma, the two before) opens it, a middle item is at
    most `item_words` words (LIST_ITEM_WORDS; the report's list of three, six), and the list runs on backwards through any short part before its opener. A middle item
    that opens a clause ("which", "who", "where", "that") is no item, nor a state's name after a capitalized word that
    isn't one ("Boston, Massachusetts"): those near misses are no list (issue 358)."""
    parts = [p.strip() for p in sentence.split(",")]
    short = lambda p: 0 < words(p) <= item_words
    bare = lambda p: p.strip().strip(".!?;:\"'()").strip()

    def near_miss(opener: str, item: str) -> bool:
        if CLAUSE_OPENER.match(item):
            return True
        if bare(item) not in STATES:
            return False
        before = bare(opener)
        last = before.split()[-1] if before.split() else ""
        return last[:1].isupper() and not any(before == st or before.endswith(" " + st) for st in STATES)
    for k, part in enumerate(parts):
        if re.match(r"and \S", part) and k >= 2:                          # a, b, and c
            first, middle = k - 2, [parts[k - 1]]
        elif (m := re.match(r"(.+?) and \S", part)) and k >= 1:           # a, b and c
            first, middle = k - 1, [m[1]]
        else:
            continue
        if any(near_miss(parts[first], p) for p in middle):
            continue
        if all(short(p) for p in middle) and parts[first] and not (first >= 1 and short(parts[first])):
            return True
    return False


def _sentence_hit(name: str, sentence: str) -> bool:
    if name == "list of exactly three":
        return _three_list(sentence)
    if name == "long sentence":
        return words(sentence) > LONG_SENTENCE
    return bool(RULES[name][2].search(sentence))


def check(text: str, kind: str) -> dict:
    """One whole section, `kind` one of KINDS, read by every rule of §4's voice check: {score, words, hits}, each hit
    {rule, weight, sentence}, sentence None for a whole-section rule. The score is 100 times the hits' weights over
    the section's words, 0 for a section of no words."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    said, n = sentences(text), words(text)
    hits = []
    for name, (weight, where, _) in RULES.items():
        if where == "section":
            continue
        chosen = said[:1] if where == "first" else said[1:] if where == "rest" else said
        hits += [{"rule": name, "weight": weight, "sentence": s} for s in chosen if _sentence_hit(name, s)]
    if len(said) >= SHORT_RUN and not any(words(s) <= SHORT_SENTENCE for s in said):
        hits.append({"rule": "no short sentence", "weight": RULES["no short sentence"][0], "sentence": None})
    if n >= DENSITY_WORDS and 100 * numbers(text) / n > DENSITY_LIMIT:
        hits.append({"rule": "number density", "weight": RULES["number density"][0], "sentence": None})
    score = 100 * sum(h["weight"] for h in hits) / n if n else 0.0
    return {"score": score, "words": n, "hits": hits}


# ---------------------------------------------------------------- calibration


def flat(text: str) -> str:
    """`text` cased down with its spacing and apostrophes made one, so a marked phrase is found where it was quoted."""
    return " ".join(text.replace("’", "'").casefold().split())


def calibrate(labels: list[dict]) -> dict:
    """Every labelled text scored, for `cli calibrate-voice` (§4). A text is flagged at a threshold when its score is
    above it. Returns {thresholds, best, rules, marked, unflagged}: per whole threshold 0 to 20 its {threshold,
    flags_send, passes_hold, agree}; best, the thresholds that agree with the user most often, ties going to the fewer of
    the user's send: true texts flagged (a run of equal ones, which flag and pass the same texts); per rule its
    {rule, send_hits, send_texts, hold_hits, hold_texts, marked}, marked None for a whole-section rule; and how many
    marked phrases fall in no flagged sentence."""
    scored = [(entry, check(entry["text"], entry["kind"])) for entry in labels]
    rows = []
    for t in THRESHOLDS:
        flags_send = sum(1 for e, r in scored if e["send"] and r["score"] > t)
        passes_hold = sum(1 for e, r in scored if not e["send"] and r["score"] <= t)
        rows.append({"threshold": t, "flags_send": flags_send, "passes_hold": passes_hold,
                     "agree": len(scored) - flags_send - passes_hold})
    top = max((r["agree"], -r["flags_send"]) for r in rows)
    best = [r["threshold"] for r in rows if (r["agree"], -r["flags_send"]) == top]
    marks = [(entry, phrase) for entry, _ in scored for phrase in entry.get("marked") or []]
    flagged = {}                                                 # rule -> {(text id, sentence)}
    for entry, result in scored:
        for h in result["hits"]:
            if h["sentence"] is not None:
                flagged.setdefault(h["rule"], set()).add((entry["id"], flat(h["sentence"])))
    within = lambda rule, entry, phrase: any(i == entry["id"] and flat(phrase) in s for i, s in flagged.get(rule, ()))
    rules = []
    for name, (_, where, _) in RULES.items():
        per = lambda send, f: sum(f(r) for e, r in scored if e["send"] is send)
        count = lambda r: sum(h["rule"] == name for h in r["hits"])
        rules.append({"rule": name, "send_hits": per(True, count), "send_texts": per(True, lambda r: count(r) > 0),
                      "hold_hits": per(False, count), "hold_texts": per(False, lambda r: count(r) > 0),
                      "marked": None if where == "section" else sum(within(name, e, p) for e, p in marks)})
    unflagged = sum(1 for e, p in marks if not any(within(name, e, p) for name in flagged))
    return {"texts": len(scored), "send": sum(e["send"] for e, _ in scored), "thresholds": rows, "best": best,
            "rules": rules, "marked_total": len(marks), "unflagged": unflagged}


# ---------------------------------------------------------------- the second reader against the user's labels (issue 351)

READER_THRESHOLDS = tuple(round(0.5 + 0.05 * i, 2) for i in range(10))   # Jev's thresholds calibrate-voice reports


def reader_calibrate(labels: list[dict], readings: list[tuple[str, dict]], extra: float | None = None) -> dict:
    """The second reader's recorded answers against the user's labels, for `cli calibrate-voice` (§4, issue 351). `readings`
    is each (text, reading) recorded with a draft; a labelled text takes the first reading of the same text, whitespace
    and case aside. A free sentence counts as marked when one of the user's marked phrases falls in it. Per threshold of
    READER_THRESHOLDS, and `extra` too: how many marked and unmarked free sentences Jev gives "an AI assistant" at or
    above it. Returns {texts, read, missing, marked, unmarked, thresholds}."""
    index: dict[str, dict] = {}
    for text, reading in readings:
        if text and reading:
            index.setdefault(flat(text), reading)
    judged, missing = [], 0
    for entry in labels:
        reading = index.get(flat(entry["text"]))
        if reading is None:
            missing += 1
            continue
        for s in reading.get("sentences") or []:
            judged.append((any(flat(m) in flat(s["text"]) for m in entry.get("marked") or []), s["ai"]))
    every = sorted({*READER_THRESHOLDS, *(() if extra is None else (extra,))})
    rows = [{"threshold": t, "sends_marked": sum(1 for m, ai in judged if m and ai >= t),
             "sends_unmarked": sum(1 for m, ai in judged if not m and ai >= t)} for t in every]
    marked = sum(1 for m, _ in judged if m)
    return {"texts": len(labels), "read": len(labels) - missing, "missing": missing, "marked": marked,
            "unmarked": len(judged) - marked, "thresholds": rows}


# ---------------------------------------------------------------- the user's voice rules, judged by Jev (issue 707)
#
# §4, The user's voice rules: each of the user's voice rules is a block of the jev_rules prompt, asked of one sentence at a time,
# and a yes at policy.voice_rules_threshold or above is a failure of that sentence. Python's patterns below judge
# nothing: they are a report stored beside Jev's reading, for calibrate-voice's disagreement list, and for the one note
# a draft shows, a semicolon Python sees where Jev read the sentence as clean.

RULES_PROMPT = "jev_rules"
RULES_KINDS = {"answer": "answer", "cover_letter": "cover letter"}    # the sections the rules reader reads, as its state says
LETTER_QUESTION = "Cover letter"                     # a letter's `question`, as jev_rules.md's state names it
TEAM_ASKED, TEAM_NOT_ASKED = "asked", "not asked"
# A block's `applies` line -> the `team` it asks under, None for every sentence. A block with any other line is refused.
APPLIES = {"every sentence": None, 'sentences of a section whose `team` is "not asked"': TEAM_NOT_ASKED}
STOCK_BLOCK = "stock_phrase"                         # never asked of a sentence of ai_tells.load_exempt()
SEMICOLON_BLOCK = "semicolon_or_colon"
REWRITE_AT = 3                                       # failed sentences that send a section to the rewrite pass
LONG_REPORT, LONG_SOFT = 30, 24                      # words: the report's long sentence, and its softer mark
REPORT_LIST_ITEM_WORDS = 6                           # the report's list of three: a middle item of six words at most
ECHO_WORDS = 4                                       # words in a row from the question's label in the first sentence


def rule_blocks() -> list[dict]:
    """jev_rules.md's blocks, in the file's order (llm.decision_blocks)."""
    from jobagent import llm
    return llm.decision_blocks(RULES_PROMPT)


def rules_problems(blocks: list[dict] | None = None) -> list[str]:
    """What in jev_rules.md Python can't act on: a block with no `says` line, or an `applies` line APPLIES lacks."""
    blocks = rule_blocks() if blocks is None else blocks
    out = []
    for b in blocks:
        if b["meta"].get("applies") not in APPLIES:
            out.append(f"{b['id']}: applies {b['meta'].get('applies')!r} is none of {', '.join(map(repr, APPLIES))}")
        if not b["meta"].get("says"):
            out.append(f"{b['id']}: no says line")
    return out


def rules_states(text: str, kind: str, question: str, *, team_asked: bool) -> list[dict]:
    """One state per sentence of a drafted section, as jev_rules.md reads it: {question, kind, sentence, before, after,
    words, first, team}. `kind` is answer or cover_letter; a letter's question is "Cover letter"; `words` is
    Python's count (words()), a count and never a judgment; `team` reads "asked" when the question asks who did what."""
    if kind not in RULES_KINDS:
        raise ValueError(f"the rules reader reads {' or '.join(RULES_KINDS)}, not {kind!r}")
    said = sentences(text)
    label = LETTER_QUESTION if kind == "cover_letter" else question
    return [{"question": label, "kind": RULES_KINDS[kind], "sentence": s,
             "before": said[i - 1] if i else "", "after": said[i + 1] if i + 1 < len(said) else "",
             "words": words(s), "first": i == 0, "team": TEAM_ASKED if team_asked else TEAM_NOT_ASKED}
            for i, s in enumerate(said)]


def rules_asked(state: dict, blocks: list[dict] | None = None) -> list[str]:
    """The blocks asked of one sentence's state, in the file's order: each whose `applies` takes its team, and never
    stock_phrase of a sentence of resume-checks.yaml's exempt_sentences (ai_tells.load_exempt) word for word."""
    from jobagent.verify import ai_tells
    blocks = rule_blocks() if blocks is None else blocks
    out = []
    for b in blocks:
        team = APPLIES.get(b["meta"].get("applies"), "")
        if team is not None and team != state["team"]:
            continue
        if b["id"] == STOCK_BLOCK and ai_tells.exempt(state["sentence"], ai_tells.load_exempt()):
            continue
        out.append(b["id"])
    return out


def rules_failed(answers: dict, threshold: float, blocks: list[dict] | None = None) -> list[dict]:
    """The rules one sentence fails, {rule, says, p}, in the file's order: each asked block whose yes is at
    `threshold` or above."""
    blocks = rule_blocks() if blocks is None else blocks
    return [{"rule": b["id"], "says": b["meta"].get("says", ""), "p": answers[b["id"]]}
            for b in blocks if b["id"] in answers and answers[b["id"]] >= threshold]


def rules_route(sentence_readings: list[dict]) -> str | None:
    """Where a read section goes (jev_rules.md): "rewrite" when its first sentence failed or REWRITE_AT sentences did,
    "edit" when any other did, None when none failed. A sentence whose call failed decided nothing."""
    failed = [s for s in sentence_readings if s.get("failed")]
    if not failed:
        return None
    if any(s["n"] == 1 for s in failed) or len(failed) >= REWRITE_AT:
        return "rewrite"
    return "edit"


def read_rules(conn, job_id: int | None, text: str, kind: str, question: str, *, team_asked: bool,
               pol: dict | None = None) -> dict:
    """Jev reads one drafted answer or cover letter against the user's voice rules (§4, The user's voice rules; issue 707): one
    llm.decide call per sentence, the blocks rules_asked names, each a noul whose yes at policy.voice_rules_threshold
    or above fails the sentence. A call the gateway refuses or answers wrongly decides nothing for its sentence, which
    keeps its error. Returns {model, prompt_hash, threshold, sentences, route, patterns}: per sentence {n, text, words,
    answers, failed, error}; `route` rules_route's; `patterns`, report()'s, stored beside it and failing nothing."""
    from jobagent import llm
    pol = llm.policy() if pol is None else pol
    threshold = llm.voice_rules_threshold(pol)
    blocks = rule_blocks()
    out, model, phash = [], llm.JEV_MODEL, None
    for n, state in enumerate(rules_states(text, kind, question, team_asked=team_asked), 1):
        asked = rules_asked(state, blocks)
        row = {"n": n, "text": state["sentence"], "words": state["words"], "answers": {}, "failed": [], "error": None}
        try:
            got = llm.decide(RULES_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state, questions=asked)
        except (llm.DecideError, llm.InvalidReply) as e:
            row["error"] = str(e)
        else:
            model, phash = got.model, got.prompt_hash
            row["answers"] = {k: round(v, 4) for k, v in got.answers.items()}
            row["failed"] = rules_failed(row["answers"], threshold, blocks)
        out.append(row)
    return {"model": model, "prompt_hash": phash, "threshold": threshold, "sentences": out, "route": rules_route(out),
            "patterns": report(text, kind, question)}


# The report's patterns (§4, The user's voice rules: the patterns Python keeps): name -> (the jev_rules.md block it stands
# beside, or None where the rule is the draft reader's, a whole-section judgment; where it reads: "first" or "each").
_TAILS = RULES["contrast tail"][2].pattern
REPORT_PATTERNS = {
    "semicolon": (SEMICOLON_BLOCK, "each", re.compile(";")),
    "colon": (SEMICOLON_BLOCK, "each", COLON),
    "list of exactly three": ("list_of_three", "each", None),
    "long sentence": ("long_or_tangled", "each", None),          # over LONG_REPORT words
    "longish sentence": (None, "each", None),                    # over LONG_SOFT words, a softer mark only
    "opener": (None, "first", re.compile(
        r"^(?:I'm applying|I am applying|I am writing|As a\b|What draws me|What excites me|What interests me"
        r"|The project I am most proud of|My recent side project)", re.I)),
    "question echo": (None, "first", None),
    "intensifier": ("intensifier", "each", re.compile(
        _phrases("highly", "deeply", "truly", "incredibly", "extremely", "genuinely", "rigorous", "rigorously",
                 "proudest").pattern + r"|\b\w+ly passionate\b", re.I)),
    "redundant tail": ("redundant_tail", "each", re.compile(
        _phrases("instead of one", "by that same", "same horizon", "is part of doing the job").pattern + "|" + _TAILS,
        re.I)),
    "forced match": (None, "each", _phrases("that same problem", "the same job in", "exactly that kind",
                                            "exactly the kind", "the kind of system I")),
    "input words": ("input_words", "each", re.compile(
        RULES["the prompt's own words"][2].pattern + "|" + _phrases("what the page", "ledger").pattern, re.I)),
    "detail words": ("resume_detail", "each", re.compile(
        _phrases("commit", "lines of", "spec of").pattern + r"|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,}\b",
        re.I)),
    "stock phrase": (STOCK_BLOCK, "each", None),                 # ai_tells.stock_phrases, the user's exempt sentence aside
}


def _echo(sentence: str, question: str) -> bool:
    """Whether `sentence` holds ECHO_WORDS or more words in a row from `question`, in any case."""
    said = re.findall(r"[\w']+", question.casefold())
    if len(said) < ECHO_WORDS:
        return False
    runs = {" ".join(said[i:i + ECHO_WORDS]) for i in range(len(said) - ECHO_WORDS + 1)}
    mine = re.findall(r"[\w']+", sentence.casefold())
    return any(" ".join(mine[i:i + ECHO_WORDS]) in runs for i in range(len(mine) - ECHO_WORDS + 1))


def sentence_patterns(sentence: str, *, first: bool, question: str = "") -> list[str]:
    """The report's patterns one sentence holds, in REPORT_PATTERNS's order. A report, never a failure."""
    from jobagent.verify import ai_tells
    out = []
    for name, (_, where, pattern) in REPORT_PATTERNS.items():
        if where == "first" and not first:
            continue
        if name == "list of exactly three":
            hit = _three_list(sentence, REPORT_LIST_ITEM_WORDS)
        elif name == "long sentence":
            hit = words(sentence) > LONG_REPORT
        elif name == "longish sentence":
            hit = LONG_SOFT < words(sentence) <= LONG_REPORT
        elif name == "question echo":
            hit = bool(question) and _echo(sentence, question)
        elif name == "stock phrase":
            hit = bool(ai_tells.stock_phrases(sentence, ai_tells.load_exempt()))
        else:
            hit = bool(pattern.search(sentence))
        if hit:
            out.append(name)
    return out


def report(text: str, kind: str, question: str = "") -> list[dict]:
    """Python's patterns on every sentence of a section, {n, text, words, patterns}: stored on the draft, failing
    nothing (§4, The user's voice rules). A letter's question is "Cover letter", as the rules reader's state says."""
    label = LETTER_QUESTION if kind == "cover_letter" else question
    return [{"n": n, "text": s, "words": words(s), "patterns": sentence_patterns(s, first=n == 1, question=label)}
            for n, s in enumerate(sentences(text), 1)]


def _blocks_seen(patterns: list[str]) -> set[str]:
    return {REPORT_PATTERNS[p][0] for p in patterns if REPORT_PATTERNS[p][0]}


def notes(reading: dict) -> list[str]:
    """The draft's safety notes (§4, The user's voice rules): "Python sees a semicolon in sentence <n>" for each sentence
    where the semicolon pattern hit and Jev answered semicolon_or_colon under the threshold. A note, never a failure."""
    at = reading["threshold"]
    by_n = {p["n"]: p for p in reading.get("patterns") or []}
    return [f"Python sees a semicolon in sentence {s['n']}" for s in reading["sentences"]
            if "semicolon" in (by_n.get(s["n"]) or {}).get("patterns", ())
            and SEMICOLON_BLOCK in s["answers"] and s["answers"][SEMICOLON_BLOCK] < at]


def disagreements(reading: dict) -> list[dict]:
    """Every sentence and block where a pattern and Jev disagree (§4, The user's voice rules: the cheapest cases for the user to
    label): {n, text, block, patterns, jev}, `patterns` the report's names that stand beside the block, empty where
    Jev read a yes no pattern saw. Only blocks some pattern stands beside, and only those Jev answered."""
    at = reading["threshold"]
    by_n = {p["n"]: p["patterns"] for p in reading.get("patterns") or []}
    paired = {b for b, _, _ in REPORT_PATTERNS.values() if b}
    out = []
    for s in reading["sentences"]:
        mine = by_n.get(s["n"], [])
        for block, p in s["answers"].items():
            if block not in paired:
                continue
            hits = [name for name in mine if REPORT_PATTERNS[name][0] == block]
            if bool(hits) != (p >= at):
                out.append({"n": s["n"], "text": s["text"], "block": block, "patterns": hits, "jev": p})
    return out
