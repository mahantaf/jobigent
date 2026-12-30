"""
Is every résumé bullet still backed by claims.yaml? The deterministic layer
of the tailor's verifier, and the candidate block's checks. Implements
docs/architecture.md §2.6 (layer 1) and §2.4.

left out of the public code: the working candidate's own material
"""

import os
import re


GLOBAL_TERMS = {"LLM", "API", "ML", "AST", "UI"}       # generic, always allowed
BULLET_ID = r"[A-Z]\d+[a-z]?"                         # a capital letter, then a number: G, L, J, T, U today (§2.6)
# The mark after a bank comment's IDs: the long dash, or "--" (the public release's bank, issue 747).
BANK_MARK = r"(?:\u2014|--)"
# Bank macros that are page lines, not bullets, read from their one-line \cvsub block: the thesis as its Education
# line, which T1's and T2's version groups name (§2.6; issue 747 moved its special case here from load_bank's loop).
PAGE_LINE_MACROS = ("eduLanternfishMSthesis",)


def load_bank(path):
    """bullet ID -> (macro, plain text), from the '% ID \u2014 ...' or '% ID -- ...' comment above each macro, and each
    PAGE_LINE_MACROS line under its macro's name."""
    src = open(path).read()
    out, pending = {}, []
    for ln in src.splitlines():
        m = re.match(rf"%\s*((?:{BULLET_ID})(?:,\s*{BULLET_ID})*)\s+{BANK_MARK}", ln)
        if m:
            pending = [x.strip() for x in m.group(1).split(",")]
            continue
        m = re.match(r"\\newcommand\{\\(\w+)\}\{(.*)\}\s*$", ln)
        if m and pending:
            out[pending.pop(0)] = (m.group(1), plain(m.group(2)))
    for name in PAGE_LINE_MACROS:                       # a shared block used as an exemplar
        m = re.search(rf"\\newcommand\{{\\{name}\}}\{{%\s*\n\s*\\cvsub\{{(.*)\}}\s*\n\}}", src)
        if m:
            out[name] = (name, plain(m.group(1)))
    return out


def plain(tex):
    t = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", tex)
    t = re.sub(r"(?<!\\)~", " ", t)                  # a tie is a space to a reader, read before $\sim$ becomes "~" (§2.6)
    t = re.sub(r"\\text(bf|it)\{([^}]*)\}", r"\2", t)
    t = t.replace(r"$\times$", "x").replace(r"\%", "%").replace(r"$\sim$", "~").replace(r"$<$", "<").replace(r"$>$", ">")
    return re.sub(r"\s+", " ", t).strip()


def read_candidate(path):
    """candidate.md's text. A missing file raises FileNotFoundError: it is never skipped."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"{path}: not found; the candidate check needs it (docs/architecture.md 2.4)")
    return open(path, encoding="utf-8").read()


def not_in_inventory(path):
    """The terms on candidate.md's "Not in the inventory" line: split on commas
    and slashes, a trailing "depth" dropped ("PyTorch/TensorFlow depth" is
    PyTorch and TensorFlow). A missing file or line raises: it is never skipped."""
    m = re.search(r"\*\*Not in the inventory:\*\*(.*?)(?:\n\s*\n|\Z)", read_candidate(path), re.S)
    if not m:
        raise ValueError(f"{path}: no '**Not in the inventory:**' line")
    items = re.split(r"[,/]", " ".join(m.group(1).split()).rstrip("."))
    return [re.sub(r"\s+depth$", "", t.strip(), flags=re.I) for t in items if t.strip()]


def working_familiarity(path):
    """The terms on candidate.md's "Working familiarity" line, split on commas:
    never a skills row (§2.6). A missing file or line raises: it is never skipped."""
    m = re.search(r"\*\*Working familiarity:\*\*(.*?)(?:\n\s*\n|\Z)", read_candidate(path), re.S)
    if not m:
        raise ValueError(f"{path}: no '**Working familiarity:**' line")
    return [t.strip() for t in " ".join(m.group(1).split()).rstrip(".").split(",") if t.strip()]


# left out of the public code: the working candidate's own material
NUM = re.compile(r"(?:(?<![A-Za-z\d])|(?<=\bx))\d+(?:,\d{3})*(?:\.\d+)?(?:[KMBkmb]\b)?")


def _numbers(text):
    return {n.upper() for n in NUM.findall(text)}


# A full date in a fact's text is when Robin said it ("Robin's wording, 2026-11-12, for L3"), never a number the fact
# states: read as no number, so "twelve engineers" is never backed by a stamp's 12 (Robin's bullet review, Nov 12).
STAMP = re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b")


def unstamped(text):
    """A fact's text with its date stamps blanked: what its numbers are read from."""
    return STAMP.sub(" ", str(text))


def names(term, text):
    """left out of the public code: the working candidate's own material"""
    return re.search(rf"(?<![\w.]){re.escape(term)}(?![\w+#])", text, re.I) is not None


def contains(phrase, text):
    """Does `text` hold `phrase` as whole words, in any case? 15 isn't inside 2015,
    but it is inside 15+: + and # extend only technology names."""
    return re.search(rf"(?<![\w.]){re.escape(phrase)}(?!\w)", text, re.I) is not None


APPROX = re.compile(r"^(?:~|≈|about\s+|approximately\s+|around\s+|roughly\s+)\s*", re.I)


# What never reaches a page: answer facts back answers and letters only (issue 705, §1).
OFF_PAGE = ("hold", "interview", "answer")


def fact_audience(fact, project):
    """The audience in force for a fact: its own, else its project's, else page (§1)."""
    return fact.get("audience") or project.get("audience") or "page"


def held_values(projects, audiences=("hold",)):
    """The value of every held fact (its own audience, or its project's, is hold,
    or one of `audiences`), each part of a "5x; 500" value on its own, an
    approximation mark dropped first, so "~40%" is "40%" and catches "about 40%"
    (docs/architecture.md 2.4)."""
    return sorted({APPROX.sub("", v.strip()) for p in projects for f in p.get("facts", [])
                   if (f.get("audience") or p.get("audience")) in audiences and f.get("value")
                   for v in str(f["value"]).split(";") if v.strip()})


BLOCK_FIELDS = ("id", "employer", "period", "role", "tech")   # what triage.candidate_block prints

# Units a held bare number may stand before in a printed fact: none of them
# can be a headcount, a team or any other held fact. Anything else fails, and
# so does nothing at all (docs/architecture.md 2.4).
UNRELATED_UNITS = ("%", "percent", "ms", "second", "minute", "hour", "day", "week", "month", "year", "x", "×")
BARE = re.compile(r"\d+(?:\.\d+)?")
PERCENT_TAIL = r"(?:\s?%|\s?per\s?cent\b)"        # 40%, 40 %, 40percent, 40 percent, 40 per cent
IN_VALUE = re.compile(r"(\d+(?:\.\d+)?)(\s?%|\s?per\s?cent\b)?", re.I)   # each number of a held value, and its percent
PER_CENT = re.compile(r"[ -]?per\s?cent\b", re.I)    # the one unrelated unit of two words
PROJECTS_HEADER = "**Projects, from the claims ledger:**"   # what triage.candidate_block prints before the projects


def _decimal(value):
    """A number in any decimal form: 15 is also 15.0 and 15.00, never 15.5."""
    whole, _, frac = value.partition(".")
    frac = frac.rstrip("0")
    return re.escape(whole) + (rf"\.{frac}0*" if frac else r"(?:\.0+)?")


def number(value):
    """A held number in any decimal form, a whole word: 15 is also 15.0 and
    15.00, never 15.5 or 2015 (docs/architecture.md 2.4)."""
    return rf"(?<![\w.]){_decimal(value)}(?![\w.]\d|\d)"


def held_pattern(value):
    """A held value as whole words, in any case, each number in it in any
    decimal form and each percent as %, percent or per cent, with or without
    a space (docs/architecture.md 2.4)."""
    parts, at = [], 0
    for m in IN_VALUE.finditer(value):
        parts += ["\\s+".join(map(re.escape, re.split(r"\s+", value[at:m.start()]))),
                  _decimal(m[1]) + (PERCENT_TAIL if m[2] else "")]
        at = m.end()
    parts.append("\\s+".join(map(re.escape, re.split(r"\s+", value[at:]))))
    end = r"(?!\w|\.\d)" if value[-1].isdigit() else r"(?!\w)"    # 15 is not inside 15.5, 2015 or 15th
    return rf"(?<![\w.]){''.join(parts)}{end}"


def holds(value, text):
    """Does the text hold the held value, as held_pattern() reads it?"""
    return re.search(held_pattern(value), text, re.I) is not None


FACT_AUDIENCES = ("page", "interview", "hold", "founding", "answer")   # founding: backs only meta.founding_bullets (§1);
                                                                       # answer: answers and letters only (issue 705)


def check_audience(fact):
    """A fact audience other than page, interview, hold, founding or answer raises ValueError, as
    the block does, in any project (docs/architecture.md 1, 2.4)."""
    if "audience" in fact and fact["audience"] not in FACT_AUDIENCES:
        raise ValueError(f"fact {fact.get('id')!r} has audience {fact['audience']!r},"
                         " not page, interview, hold, founding or answer")


def founding_bullets(ledger):
    """left out of the public code: the working candidate's own material"""
    return set((ledger.get("meta") or {}).get("founding_bullets") or [])


def founding_excluded(ledger):
    """left out of the public code: the working candidate's own material"""
    return set((ledger.get("meta") or {}).get("founding_excludes") or [])


def credential_lines(ledger, bank=None):
    """meta.credential_lines: lines that list credentials, with no result to measure (G10, the publications line), which
    the v2 review leaves out of impact's count and keeps in clarity's (§2.6, build 7.3). Given the bank, a line it
    doesn't hold raises ValueError."""
    lines = set((ledger.get("meta") or {}).get("credential_lines") or [])
    if bank is not None and (unknown := sorted(lines - set(bank))):
        raise ValueError(f"meta.credential_lines names bullets the bank doesn't hold: {unknown}")
    return lines


def two_achievements(ledger, bank=None):
    """meta.two_achievements: the bullet pairs Robin ruled two achievements, each widened to every version of each bullet
    (a bullet sharing a `versions` group with it), so [L1b, L10] covers L1 with L10 too (issue 221, Robin, 2026-11-19).
    A set of frozensets of two bank IDs; the typed review never counts a repeat on one (§2.6, The review, typed). Given
    the bank, a pair naming a bullet it doesn't hold, or a pair of other than two bullets, raises ValueError."""
    listed = [list(pair) for pair in (ledger.get("meta") or {}).get("two_achievements") or []]
    if bad := [pair for pair in listed if len(set(pair)) != 2]:
        raise ValueError(f"meta.two_achievements: each pair names two bullets, not {bad}")
    if bank is not None and (unknown := sorted({b for pair in listed for b in pair} - set(bank))):
        raise ValueError(f"meta.two_achievements names bullets the bank doesn't hold: {unknown}")
    groups = [set(g.get("bullets") or []) for p in ledger.get("projects") or [] for g in p.get("versions") or []]
    versions = lambda bid: {bid}.union(*(g for g in groups if bid in g))
    return {frozenset((x, y)) for a, b in listed for x in versions(a) for y in versions(b) if x != y}


def entry_asked(items, phrases):
    """Rule R2 (Robin, Nov 12): the first of a posting's requirement items (each {text, ...}, the one list triage stored

left out of the public code: the working candidate's own material
"""
    patterns = [re.compile(str(p), re.I) for p in phrases or [] if str(p).strip()]
    for item in items or []:
        text = item.get("text") if isinstance(item, dict) else str(item)
        if text and any(p.search(text) for p in patterns):
            return item
    return None


def printed(fact, project):
    """Does triage's candidate block print this fact? Only a page project's,
    and only one whose own audience is absent or page (docs/architecture.md 1, 2.4)."""
    check_audience(fact)
    return (project.get("audience") == "page" and fact.get("audience", "page") == "page"
            and project.get("candidate_block", True) is not False   # a tailored-pages-only project never prints (§1),
            and fact.get("candidate_block", True) is not False)     # nor a fact for pages only (JA23, batch screening)


def fact_holds(value, text):
    """Does a printed fact's text hold the held value? A bare number, in any
    decimal form, counts unless the token right after it, past one space or
    hyphen, is an unrelated unit, compared ignoring case and a trailing s,
    or "per cent": "15 minutes", "15%" and "15 per cent" pass, "15 developers", "15.0 developers",
    "15-person team" and "team of 15" fail. Any other value as holds() reads it."""
    if not BARE.fullmatch(value):
        return holds(value, text)
    for m in re.finditer(number(value), text):
        if PER_CENT.match(text, m.end()):
            continue
        nxt = re.match(r"[ -]?(%|×|[A-Za-z]+)", text[m.end():])
        unit = nxt[1].lower() if nxt else ""
        if unit not in UNRELATED_UNITS and unit.removesuffix("s") not in UNRELATED_UNITS:
            return True
    return False


def block_leaks(ledger, candidate_text):
    """Everything triage's candidate block prints that holds a held fact's value
    or a roles[] never_say phrase: candidate.md's whole text, each field of a
    page or interview project, and the text of every page fact the block
    prints, where its project's own never_say is checked too. Another
    project's never_say is not: "first author" is true of one paper and not of
    another (docs/architecture.md 1, 2.4). Every fact's audience is checked
    first, a hold project's included, so a misspelt one raises before any
    project is skipped."""
    projects = ledger.get("projects") or []
    for p in projects:
        for f in p.get("facts") or []:
            check_audience(f)
    held = held_values(projects, ("hold", "answer"))
    person = sorted({n for r in ledger.get("roles") or [] for n in r.get("never_say", [])})

    def leaks(where, text, never, found=holds):
        return ([f"{where} contains held value '{v}'" for v in held if found(v, text)]
                + [f"{where} contains never_say phrase '{n}'" for n in never if contains(n, text)])

    out = leaks("candidate.md", " ".join(candidate_text.split()), person)   # a phrase may break across lines
    for p in projects:
        if p.get("audience") not in ("page", "interview") or p.get("candidate_block", True) is False:
            continue
        never = person + list(p.get("never_say", []))
        for key in BLOCK_FIELDS:
            values = p.get(key) or []
            for text in (values if key == "tech" else [values]):
                out += leaks(f"{p['id']}: {key}", str(text), never)
        for f in p.get("facts") or []:
            if printed(f, p):
                out += leaks(f"{p['id']}: fact {f.get('id')}", str(f.get("text", "")), never, fact_holds)
    return out


def unmentioned_tech(projects):
    """(project id, tech entry) for every entry none of its project's facts names."""
    return [(p["id"], t) for p in projects for t in p.get("tech", [])
            if not any(names(t, f.get("text", "")) for f in p.get("facts", []))]


def all_tech(projects):
    """Every project's tech, and the generic terms."""
    out = set(GLOBAL_TERMS)
    for p in projects:
        out |= set(p.get("tech", []))
    return out


def flat(text):
    """`text` for a never_say comparison: any run of whitespace or hyphens one
    space, in any case, so "first-author" is "first author" (§2.6)."""
    return re.sub(r"[\s-]+", " ", text).casefold()


ACRONYM = re.compile(r"[A-Z]{2,}")                   # a never_say phrase that is an acronym only (CTO, PCI, AIMD)


def said(phrase, text):
    """Does `text` say the never_say `phrase`, as flat() reads both? An acronym is a whole word only, its
    plural included, so "CTO" is never inside "detector" and "CTOs" is said (§2.6)."""
    if ACRONYM.fullmatch(phrase):
        return re.search(rf"(?<![A-Za-z0-9]){phrase}s?(?![A-Za-z0-9])", text, re.I) is not None   # CTOs too
    return flat(phrase) in flat(text)


def said_as_written(phrase, text):
    """Is `phrase` in `text` in its own case, as a whole word: what waives a roles[] never_say phrase for an answer
    fact. FO3's "co-founded" is waived; the title "Co-Founder" is not by FO4's "co-founder" (issue 846)."""
    return re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", str(text)) is not None


def check_bullet(bid, text, backers, *, all_tech, held_bullet, waived=(), generated=False, founding_bullet=False,
                 answer=False):
    """Checks 3, 4 and 5 for one bullet backed by `backers` (projects): its
    failures, empty when it is backed. held_bullet: the bullet is in
    meta.held_bullets, so hold and interview facts count for it. founding_bullet: the
    bullet is in meta.founding_bullets, so founding facts count for it. waived:
    never_say phrases not to hold against it. generated: text the model wrote
    (check_generated), whose numbers a period never backs and whose technologies
    match in any case. answer: text of an answer or a letter, so answer facts count
    too (issue 705). A fact's derived figures count as its values (§2.6)."""
    on_page = lambda f, p: in_force(f) and (fact_audience(f, p) == "page" or (
        founding_bullet and f.get("audience") == "founding") or (answer and fact_audience(f, p) == "answer"))
    corpus = " ".join(
        " ".join(str(x) for x in (p.get("paper", ""), "" if generated else p.get("period", "")))
        + " " + " ".join(f"{unstamped(f.get('text', ''))} {f.get('value','')} {said_derived(f)}" for f in p.get("facts", [])
                         if held_bullet or on_page(f, p))
        for p in backers)
    never = [n for p in backers for n in p.get("never_say", [])]
    tech = set(GLOBAL_TERMS).union(*(set(p.get("tech", [])) for p in backers))
    held = all(p.get("audience") == "hold" for p in backers)

    fails = []
    for n in never:
        if said(n, text) and not held and n not in waived:
            fails.append(f"{bid}: contains forbidden phrase '{n}'")
    known = _numbers(corpus)                   # whole numbers: 15 can't hide inside 2015
    for num in NUM.findall(text):
        if num.upper() not in known:
            fails.append(f"{bid}: number {num} not found in {[p['id'] for p in backers]} facts")
    # Blank out this project's own terms first, longest first, so an
    # left out of the public code: the working candidate's own material
    masked = text
    for t in sorted(tech, key=len, reverse=True):
        masked = tech_pattern(t).sub(" ", masked) if generated else re.sub(rf"(?<![\w.]){re.escape(t)}(?![\w])", " ", masked)
    for term in sorted(all_tech - tech):
        if tech_pattern(term).search(masked) if generated else re.search(rf"(?<![\w.]){re.escape(term)}(?![\w])", masked):
            fails.append(f"{bid}: names '{term}', outside {[p['id'] for p in backers]} tech")
    return fails


# Tech names that are English words too, matched only as written (§2.6).
ENGLISH_TECH = {"REST", "WAVE", "axe", "black", "SOAP", "ReAct", "C"}
# "Not in the inventory" terms that are English words too, matched only with their capital (§2.6).
CAPITAL_ONLY = {"Go", "Rust", "Swift", "Spark"}
# Inventory terms whose plural is an ordinary verb: "the tool uses" isn't "tool use" (§2.6).
NO_PLURAL = {"tool use"}


def term_pattern(term, *, any_case=True, plural=True):
    """A named term as whole words: whitespace or hyphens between its words, its
    dots optional (Next.js is nextjs), singular and plural the same unless
    `plural` is False (§2.6)."""
    words = re.split(r"[\s-]+", term.removesuffix("s") if plural and len(term) > 3 else term)
    body = r"[\s-]+".join(re.escape(w).replace(r"\.", r"\.?") for w in words)
    return re.compile(rf"(?<![\w.]){body}{'s?' if plural else ''}(?![\w+#])", re.I if any_case else 0)


def tech_pattern(term):
    return term_pattern(term, any_case=term not in ENGLISH_TECH)


# Words that state a number: each must be backed by a tagged project's facts (§2.6).
NUMBER_WORD_VALUES = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                      "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
                      "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
                      "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000}
SCALE_WORDS = {"double": ("double", "doubled"), "doubled": ("double", "doubled"),   # DT9 says "doubled", G1 "double"
               "triple": ("triple", "tripled"), "tripled": ("triple", "tripled"),
               "quadruple": ("quadruple", "quadrupled"), "quadrupled": ("quadruple", "quadrupled"),
               "half": ("half", "50%"), "halved": ("halved",), "dozens": ("dozens",), "hundreds": ("hundreds",), "thousands": ("thousands",),
               "million": ("million", "millions"), "millions": ("million", "millions"),
               "billion": ("billion", "billions"), "billions": ("billion", "billions")}
_VALUES = "|".join(NUMBER_WORD_VALUES)
NUMBER_WORD = re.compile(rf"\b(?:(?:{_VALUES}|\d+)-?fold|{'|'.join([*NUMBER_WORD_VALUES, *SCALE_WORDS])})\b", re.I)
DURATION = re.compile(rf"(?<![\w.])(\d+|one|{_VALUES})\+?[ -](years?|months?)\b", re.I)   # "one year" too
_TENS_UNITS = re.compile(rf"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[ -](one|two|three|four|five|six|seven|eight|nine)\b", re.I)
_DIGIT_WORD = re.compile(rf"\b(one|{_VALUES})\b", re.I)
_TIMES = re.compile(rf"(?<![\w.])((?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[ -])?(?:{_VALUES})|\d+)[ -]times"
                    r"(?=\s+(?:faster|slower|more|less|fewer|higher|lower|larger|smaller|greater|better|bigger|cheaper|longer|shorter)\b)", re.I)
PERIOD_DATE = re.compile(r"\b((?:19|20)\d\d)(?:-(0[1-9]|1[0-2]))?\b")
VENUE = re.compile(r"\(([^()]*\b(?:19|20)\d\d\b[^()]*)\)")     # the venue in a project's `paper`
SENTENCES = re.compile(r"(?<=[.!?:])\s+")
NAME = re.compile(r"(?<![\w.+#/-])[A-Za-z][\w.+#/-]*")


def employer_short(ledger):
    """A role's employer -> its short form, as projects and pages name it ("Tidewater"), from `meta.employer_short`
    (issue 747); none when the ledger gives none."""
    return dict((ledger.get("meta") or {}).get("employer_short") or {})


def in_force(fact):
    """Is the fact in force? One marked `superseded` in claims.yaml (PL16, PL17, PL23, superseded by PL30) stays for
    what it records and backs no page and no generated sentence (issue 1187, from #722's review)."""
    return not fact.get("superseded")


def page_fact(fact, project):
    return in_force(fact) and (fact.get("audience") or project.get("audience", "page")) == "page"


def counts(fact, project, answer=False):
    """Does the fact back the text? A page fact always; an answer fact in an answer or a letter (issue 705); a
    superseded fact never (issue 1187)."""
    return page_fact(fact, project) or (answer and in_force(fact) and fact_audience(fact, project) == "answer")


def digits(text):
    """`text` with its number words as digits, so a held value can't hide in
    words: "fifteen engineers" is "15 engineers", "twenty-five" is "25" (§2.6)."""
    value = lambda word: {"one": 1, **NUMBER_WORD_VALUES}[word.lower()]
    text = _TENS_UNITS.sub(lambda m: str(value(m[1]) + value(m[2])), text)
    return _DIGIT_WORD.sub(lambda m: str(value(m[1])), text)


def multiples(text):
    """`text` with "N times" before a comparison as Nx: "fifteen times faster" is

left out of the public code: the working candidate's own material
"""
    return _TIMES.sub(lambda m: digits(m[1]) + "x", text)


def _page_text(project, answer=False):
    return " ".join(f"{unstamped(f.get('text', ''))} {f.get('value', '')} {said_derived(f)}" for f in project.get("facts", [])
                    if counts(f, project, answer))


def period_months(period):
    """A period's length in whole months, from its first two dates, a year with
    no month read as January; None with fewer than two (§2.6)."""
    dates = PERIOD_DATE.findall(str(period or ""))[:2]
    if len(dates) < 2:
        return None
    (y1, m1), (y2, m2) = dates
    return (int(y2) - int(y1)) * 12 + int(m2 or 1) - int(m1 or 1)


def _role_periods(backers, ledger):
    """The period of each role at a tagged project's employer."""
    employers, short = {p.get("employer") for p in backers}, employer_short(ledger)
    out = []
    for role in ledger.get("roles") or []:
        if role.get("employer") in employers or short.get(role.get("employer")) in employers:
            out += [role.get("period"), *(r.get("period") for r in role.get("page_roles") or [])]
    return out


def _backed_duration(count, unit, periods):
    """Is `count` `unit` the floor of one of `periods`, or a duration its text
    states ("about nine months")?"""
    for period in periods:
        months = period_months(period)
        if months is not None and count == (months // 12 if unit == "year" else months):
            return True
        for stated in DURATION.finditer(str(period or "")):
            if _count(stated[1]) == count and stated[2].lower().startswith(unit):
                return True
    return False


def _stated_duration(count, unit, texts):
    """Does one of `texts`, a project's page facts, state `count` `unit` in words ("six months", "two to
    three months")? Never a date range in them read as a length (§2.6)."""
    return any(_count(m[1]) == count and m[2].lower().startswith(unit) for text in texts for m in DURATION.finditer(str(text)))


INDUSTRY_YEARS = re.compile(r"\s+of\s+(industry|professional)\s+experience\b", re.I)


def industry_years(ledger) -> int | None:
    """His whole years of industry experience over every `kind: work` role, each month once (verify/record.py)."""
    try:
        from jobagent.verify import record            # record reads the same ledger; imported on use, None without it
    except ImportError:
        return None
    try:
        return record.record_months(ledger, "industry")["months"] // 12
    except Exception:
        return None


def _count(number):
    return {"one": 1, **NUMBER_WORD_VALUES}.get(number.lower()) or int(number)


def _durations(bid, text, backers, ledger, *, summary, answer=False):
    """(`text` with every number before "years" or "months" blanked, the failures).
    Each must equal the floor of a tagged project's period or a duration that
    period's text or one of its page facts states ("six months", "two to three
    months"); a summary sentence may also use the employer's role period, and state his whole years of industry
    experience ("six years of industry experience"), counted over every work role, Saltmarsh's included (Robin, Nov 9).
    One that doesn't fails here and never reaches the plain number check. Whether it is attributed right is the
    judge's (§2.6)."""
    periods = [p.get("period") for p in backers] + (_role_periods(backers, ledger) if summary else [])
    stated = [_page_text(p, answer) for p in backers]  # a duration a fact states in words; never a date range in it
    fails = []

    def blank(m):
        unit = "year" if m[2].lower().startswith("year") else "month"
        if summary and unit == "year" and INDUSTRY_YEARS.match(text, m.end()) and _count(m[1]) == industry_years(ledger):
            return " " + m[2]                         # his whole industry years, from the ledger's work roles
        if not (_backed_duration(_count(m[1]), unit, periods) or _stated_duration(_count(m[1]), unit, stated)):
            fails.append(f"{bid}: duration '{m[0]}' is not a period of {[p['id'] for p in backers]}")
        return " " + m[2]
    return DURATION.sub(blank, text), fails


PRONOUN = re.compile(r"(?<![\w.])I(?![\w])")   # the first person in a fact's text (issue 705)


def known_names(backers, ledger, answer=False):
    """Lowercased text a name in generated text may come from: the tagged
    projects' name (`name`, the one its résumé entry prints, #142), tech, page
    facts, employer and paper, every role's employer with its short form, and
    every paper's venue (§2.6)."""
    parts = [" ".join(GLOBAL_TERMS)]
    for p in backers:                                # the first-person facts' "I" is no name they hold (issue 705)
        parts += [str(p.get("name", "")), " ".join(p.get("tech") or []), PRONOUN.sub(" ", _page_text(p, answer)), str(p.get("employer", "")),
                  str(p.get("paper", ""))]
    short = employer_short(ledger)
    for role in ledger.get("roles") or []:
        parts += [str(role.get("employer", "")), short.get(role.get("employer"), "")]
    for p in ledger.get("projects") or []:
        parts += VENUE.findall(str(p.get("paper", "")))
    return " ".join(parts).lower()


def _holds_word(word, known):
    """`known` holds the word, singular and plural being the same term (§2.6)."""
    return contains(word, known) or contains(word.removesuffix("s"), known) or contains(word + "s", known)


SUMMARY_GENERIC = {"ai"}                             # in a summary, a field, never a tool, company or product (the first A/B run)
SYMBOLS = ".+#/-"                                    # left out of the public code: the working candidate's own material


def name_tokens(sentence):
    """Every token of one written sentence with a capital letter, a digit or a symbol inside it, at any position

left out of the public code: the working candidate's own material
"""
    out = []
    for m in NAME.finditer(sentence):
        token = m[0].rstrip(".,/-")
        if token and (any(c.isupper() or c.isdigit() for c in token) or any(c in SYMBOLS for c in token)):
            out.append(token)
    return list(dict.fromkeys(out))


def _resolves(token, known, capital_parts=False):
    """A token already resolves to a known name: `known` holds it whole, or every hyphen part of it (in a summary, every
    capitalized part: "AI-native", "LLM-powered"; the first A/B run, Nov 9); a one-letter token only as itself."""
    if len(token) == 1:                              # "I" is never held as the plural "Is" (the word "is")
        return contains(token, known)
    parts = [part for part in token.split("-") if part]
    if capital_parts:
        parts = [part for part in parts if any(c.isupper() for c in part)]
    return _holds_word(token, known) or bool(parts) and all(_holds_word(part, known) for part in parts)


class Reading:
    """The name reader's answers for one draft (#72, fix round 4): what each written sentence names, as the reader read
    its tokens, keyed by the sentence and the tokens code left. `fetch` takes {(sentence, tokens): None} and returns the
    names in each, the tokens labelled `name` with any other name the sentence holds; a Reading with no fetch is the one
    a caller with no reader gets, and FALLBACK_FETCH answers it (None outside the tests: every token left counts as a
    name, failing closed). `collect()` returns a Reading that only records what the checks ask, so a caller runs its
    checks once to gather every sentence, reads them in one call (`read`), and runs them again (`batched`)."""

    def __init__(self, fetch=None, *, collecting=False):
        self.fetch, self.collecting, self.answers, self.asked = fetch, collecting, {}, {}

    def collect(self):
        return Reading(collecting=True)

    def read(self, asked):
        """Read every key not read yet in one fetch."""
        todo = {k: None for k in asked if k not in self.answers}
        if todo:
            fetch = self.fetch or FALLBACK_FETCH
            self.answers.update(fetch(todo) if fetch else {k: list(k[1]) for k in todo})

    def names(self, sentence, tokens):
        key = (sentence, tuple(tokens))
        if self.collecting:
            self.asked[key] = None
            return []
        if key not in self.answers:
            self.read({key: None})
        return self.answers[key]


class Deferred(Reading):
    """A Reading that reads nothing and finds no name, for a caller that leaves the names to a job: the console's Revise
    route, which makes no model call (#72, fix round 5; Robin, Nov 15). The job reads them and decides."""

    def collect(self):
        return self

    def read(self, asked):
        return None

    def names(self, sentence, tokens):
        return []


def batched(reader, checks):
    """`checks(reader)`'s result with every sentence it reads read in one call: once collecting, then for real (#72)."""
    gather = reader.collect()
    checks(gather)
    reader.read(gather.asked)
    return checks(reader)


FALLBACK_FETCH = None                                # what a Reading with no fetch asks; tests answer it (tests/conftest.py)


def _unknown_names(text, known, reader, summary=False, capital_parts=False):
    """Each name in `text` that `known` doesn't hold (§2.6, #72 fix round 4: a model reads, code decides). Code finds,
    in each sentence, every token with a capital letter, a digit or a symbol inside it (name_tokens); one `known`
    already holds needs nothing more, and a sentence with none left asks nothing. The reader labels the tokens left,
    `name` or `word` as used there, and returns any other name the sentence holds (a lowercase library such as pandas);
    every name it returns that `known` doesn't hold is found. Sentence position never matters. In a summary "AI" is a
    field, not a name; in a summary, or with `capital_parts`, a hyphenated token is held by its capitalized parts."""
    if reader is None:
        reader = Reading()
    if summary:
        known = f"{known} {' '.join(SUMMARY_GENERIC)}"
    parts = summary or capital_parts
    found = []
    for sentence in SENTENCES.split(text):
        left = [t for t in name_tokens(sentence) if not _resolves(t, known, parts)]
        if left:
            found += [n for n in reader.names(sentence, left) if not _resolves(n, known, parts)]
    return found


def _inventory_named(term, text):
    """In any case, with whitespace or hyphens between its words and an optional
    plural s; a term that is also an English word only with its capital ("Go"
    isn't "go") (§2.6)."""
    return term_pattern(term, any_case=term not in CAPITAL_ONLY, plural=term not in NO_PLURAL).search(text) is not None


def waived_phrases(backers, waivable):
    """The waivable never_say phrases of one tagged project that another tagged
    project's page facts hold (§2.6)."""
    return {n for p in backers for n in p.get("never_say", []) if n in waivable
            and any(o is not p and said(n, _page_text(o)) for o in backers)}


def used_waiver(text, backers, waivable):
    """Did this text pass only through the waiver? It then gets its own judge call (§2.6)."""
    return any(said(n, text) for n in waived_phrases(backers, waivable))


def check_generated(bid, text, backers, *, ledger, inventory, waivable=(), summary=False, name_check=True,
                    known_extra="", reader=None, answer=False):
    """Layer 1 on text the model wrote, tagged with `backers` (projects): its
    failures, empty when it is backed (§2.6). check_bullet, with a project's
    waivable never_say phrase waived when another tagged project's page facts hold
    it, and with no number backed by a period, plus: any held or interview value
    anywhere in the ledger, durations (a summary sentence, `summary`, may also use
    the employer's role period), roles[] never_say, number words, `inventory`
    (candidate.md's not-in-the-inventory terms) and any name the tagged projects
    can't account for, as the name reader reads them (`reader`, a Reading; #72). name_check False leaves the names to
    the caller; known_extra is text whose names count as known besides the tagged projects' (a form answer's company and
    title, §2.6, The form questions).

    Since issue 705: a ledger whose derived figures don't hold raises ValueError (check_derived); a derived figure counts
    as a number of its fact; text citing a `no_figures` project, and any sentence naming one, holds no figure (figures).
    answer: the text is an answer or a cover letter, never a page, so answer facts back it too, their values aren't
    kept off it, and a roles[] never_say phrase an answer fact of the tagged projects says, in its own case, is waived
    (FO3's "co-founded"; the Co-Founder title stays banned, FO4's "co-founder" aside: said_as_written, issue 846)."""
    check_derived(ledger)
    waived = waived_phrases(backers, waivable)
    read = multiples(text)
    checked, fails = _durations(bid, read, backers, ledger, summary=summary, answer=answer)
    ids = [p["id"] for p in backers]
    fails += check_bullet(bid, checked, backers, all_tech=all_tech(ledger["projects"]), held_bullet=False, waived=waived,
                          generated=True, answer=answer)
    fails += figure_failures(bid, text, backers, ledger)
    written = digits(read)
    off = ("hold", "interview") if answer else OFF_PAGE
    fails += [f"{bid}: states '{v}', which is kept off the page" for v in held_values(ledger["projects"], off)
              if fact_holds(v, written)]
    answered = " ".join(str(f.get("text", "")) for p in backers for f in p.get("facts") or []
                        if answer and fact_audience(f, p) == "answer")
    for role in ledger.get("roles") or []:
        fails += [f"{bid}: contains forbidden phrase '{n}'" for n in role.get("never_say", [])
                  if said(n, text) and not (answered and said_as_written(n, answered))]
    corpus = " ".join(f"{p.get('paper', '')} {_page_text(p, answer)}" for p in backers)
    for word in sorted({m[0].lower() for m in NUMBER_WORD.finditer(checked)}):
        forms = [*SCALE_WORDS.get(word, (word,)), *([str(NUMBER_WORD_VALUES[word])] if word in NUMBER_WORD_VALUES else [])]
        if not any(contains(form, corpus) for form in forms):
            fails.append(f"{bid}: number word '{word}' not found in {ids} facts")
    fails += [f"{bid}: names '{term}', which is not in the inventory" for term in inventory if _inventory_named(term, text)]
    if name_check:
        known = f"{known_names(backers, ledger, answer)} {known_extra.lower()}"
        fails += [f"{bid}: names '{name}', not found in {ids}"
                  for name in dict.fromkeys(_unknown_names(text, known, reader, summary))]
    return fails


# ── Issue 705: derived figures, projects with no figures, the answer audience, superseded facts (§1, §2.6) ──

PROJECT_AUDIENCES = ("page", "interview", "hold", "answer")   # a project's; a fact's adds founding (FACT_AUDIENCES)
DERIVED_HOW = ("ratio", "percent_change", "point_change", "share", "remaining")
# How a derived figure is said: an optional about, over or nearly, the number, and the unit its `how` takes.
DERIVED_SAY = re.compile(r"(?:(about|over|nearly)\s+)?(\d+(?:\.\d+)?)\s*(x|×|%|percentage points?|points?)", re.I)
DERIVED_UNITS = {"ratio": ("x", "×"), "percent_change": ("%",), "share": ("%",), "remaining": ("%",),
                 "point_change": ("point", "points", "percentage point", "percentage points")}
# left out of the public code: the working candidate's own material
DERIVED_FRACTION = re.compile(r"(?:(about|over|nearly)\s+)?a\s+(half|third|quarter|fifth)", re.I)
FRACTION_PERCENT = {"half": 50, "third": 100 / 3, "quarter": 25, "fifth": 20}
FIGURE_VALUE = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*([KMB])?", re.I)
SCALE = {"K": 1e3, "M": 1e6, "B": 1e9}


def said_derived(fact):
    """The derived figures of a fact as text may state them, joined: what counts as its values beside `value`."""
    return " ".join(str(d.get("say", "")) for d in fact.get("derived") or [] if isinstance(d, dict))


def figure_value(text):
    """left out of the public code: the working candidate's own material"""
    m = FIGURE_VALUE.search(str(text))
    if not m:
        return None
    return float(m[1].replace(",", "")) * SCALE.get((m[2] or "").upper(), 1)


def derive(how, a, b):
    """The figure `how` makes of the two values, from a to b: b/a, the change in percent of a, the change in

left out of the public code: the working candidate's own material
"""
    return {"ratio": lambda: b / a, "percent_change": lambda: (b - a) / a * 100,
            "point_change": lambda: b - a, "share": lambda: a / b * 100,
            "remaining": lambda: (100 - a) * (100 - b) / 100}[how]()


def derived_holds(qualifier, n, value, how, fraction=False):
    """Does a figure said as `qualifier` `n` hold for the computed `value`? Fixed tolerances (§2.6, issue 705): over N
    needs the value at or above N, nearly N within a tenth of N below it, about N or a bare N a ratio rounded to the
    nearest whole number and anything else within two points (about) or rounded (bare). A fraction word (issue 984),
    `fraction`: about or a bare one within a tenth of it either side, so 31% and 32% are about a third."""
    q = (qualifier or "").lower()
    if q == "over":
        return value >= n
    if q == "nearly":
        return n - n / 10 <= value <= n
    if fraction:
        return abs(value - n) <= n / 10
    if how == "ratio" or not q:
        return round(value) == n
    return abs(value - n) <= 2


def derived_problems(ledger):
    """Every derived figure of the ledger that doesn't hold, in ledger order, as a line each: a malformed entry, a
    `how` outside ratio, percent_change, point_change, share and remaining, a `from` that isn't two of the fact's own values (its
    `value` or its text), a `say` not in the form its `how` takes, or arithmetic that doesn't give it (§2.6)."""
    out = []
    for p in ledger.get("projects") or []:
        for f in p.get("facts") or []:
            derived = f.get("derived")
            if derived is None:
                continue
            where = f"{p.get('id')}: fact {f.get('id')}"
            if not isinstance(derived, list):
                out.append(f"{where}: derived is a list of {{say, from, how}}")
                continue
            own = f"{f.get('value', '')} {f.get('text', '')}"
            for d in derived:
                if not isinstance(d, dict) or set(d) != {"say", "from", "how"}:
                    out.append(f"{where}: derived entry {d!r} is not {{say, from, how}}")
                    continue
                say, src, how = str(d["say"]), d["from"], d["how"]
                if how not in DERIVED_HOW:
                    out.append(f"{where}: derived '{say}' has how {how!r}, not one of {', '.join(DERIVED_HOW)}")
                    continue
                if not isinstance(src, list) or len(src) != 2:
                    out.append(f"{where}: derived '{say}' needs from: the two values it comes from")
                    continue
                if missing := [str(v) for v in src if str(v) not in own]:
                    out.append(f"{where}: derived '{say}' comes from {missing}, which the fact doesn't hold")
                    continue
                m = DERIVED_SAY.fullmatch(say.strip())
                word = DERIVED_FRACTION.fullmatch(say.strip()) if DERIVED_UNITS[how] == ("%",) else None
                if word:
                    m = (None, word[1], FRACTION_PERCENT[word[2].lower()], "%")
                if not m or m[3].lower() not in DERIVED_UNITS[how]:
                    out.append(f"{where}: derived '{say}' isn't said as a {how} is"
                               f" ([about|over|nearly] N{DERIVED_UNITS[how][0] if how == 'ratio' else ' ' + DERIVED_UNITS[how][0]})")
                    continue
                a, b = (figure_value(v) for v in src)
                if a is None or b is None or (how in ("ratio", "percent_change") and a == 0) or (how == "share" and b == 0):
                    out.append(f"{where}: derived '{say}': {src} can't be computed as a {how}")
                    continue
                value = derive(how, a, b)
                if not derived_holds(m[1], float(m[2]), value, how, fraction=bool(word)):
                    out.append(f"{where}: derived '{say}' doesn't hold: {how} of {src[0]} to {src[1]} is {value:.4g}")
    return out


def check_derived(ledger):
    """Refuse a ledger whose derived figures don't hold: ValueError naming each (§2.6, issue 705)."""
    if problems := derived_problems(ledger):
        raise ValueError("claims.yaml: " + "; ".join(problems))


def derived_figures(ledger):
    """[(project id, fact id, say, how)] for every derived figure, in ledger order (tools/check_ledger.py's report)."""
    return [(p.get("id"), f.get("id"), d.get("say"), d.get("how")) for p in ledger.get("projects") or []
            for f in p.get("facts") or [] for d in f.get("derived") or [] if isinstance(d, dict)]


# A number word above two, a multiple, a fraction above a half or a scale word: a figure (§2.6, The Jobigent ban).
# "one", "two", "a second", "twice", "double" and "half" count nothing, nor does "end-to-end" or "third-party".
_ABOVE_TWO = [w for w, v in NUMBER_WORD_VALUES.items() if v > 2]
_FRACTIONS = ["thirds?", "quarters?", "fourths?", "fifths?", "sixths?", "sevenths?", "eighths?", "ninths?", "tenths?"]
_SCALES = ["dozens?", "hundreds", "thousands", "millions?", "billions?", "triple", "tripled", "quadruple", "quadrupled"]
FIGURE_WORD = re.compile(rf"\b(?:(?:{'|'.join(_ABOVE_TWO)}|\d+)-?fold|{'|'.join([*_ABOVE_TWO, *_FRACTIONS, *_SCALES])})\b"
                         r"(?![ -]part(?:y|ies)\b)", re.I)
DIGIT = re.compile(r"\d+(?:[.,]\d+)*")


def figures(text):
    """Every figure in `text` as a `no_figures` project reads one: each digit run, and each number word above two
    (three and up, hundreds, a third, tripled, fivefold), in order (§2.6, issue 705)."""
    found = [(m.start(), m[0]) for m in DIGIT.finditer(text)] + [(m.start(), m[0]) for m in FIGURE_WORD.finditer(text)]
    return [t for _, t in sorted(found)]


def no_figures_projects(ledger):
    """The projects marked `no_figures: true` (job-agent, Robin, Nov 27)."""
    return [p for p in ledger.get("projects") or [] if p.get("no_figures") is True]


def allowed_figures(bid, project):
    """The derived figures bullet `bid` may say though `project` is `no_figures`: the `say` of every derived figure of

left out of the public code: the working candidate's own material
"""
    facts = set(((project.get("figures_in") or {}).get(bid)) or [])
    return [str(d["say"]) for f in project.get("facts") or [] if f.get("id") in facts
            for d in f.get("derived") or [] if isinstance(d, dict) and d.get("say")]


def without_allowed(bid, text, projects):
    """`text` with each figure `bid` may say for `projects` taken out, so figures() reads only the rest (issue 984)."""
    for say in sorted({s for p in projects for s in allowed_figures(bid, p)}, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(say)}(?!\w)", " ", text, flags=re.I)
    return text


def figure_failures(bid, text, backers, ledger):
    """The Jobigent ban (§2.6, issue 705): text citing a `no_figures` project holds no figure, and neither does any

left out of the public code: the working candidate's own material
"""
    banned = no_figures_projects(ledger)
    if not banned:
        return []
    cited = [p for p in backers if p.get("no_figures") is True]
    text = without_allowed(bid, text, banned)
    if cited:
        found = figures(text)
        return [f"{bid}: holds the figure '{found[0]}', and {cited[0]['id']} takes no figures (no_figures)"] if found else []
    fails = []
    for sentence in SENTENCES.split(text):
        for p in banned:
            if p.get("name") and contains(str(p["name"]), sentence) and (found := figures(sentence)):
                fails.append(f"{bid}: holds the figure '{found[0]}' in a sentence naming {p['name']},"
                             f" and {p['id']} takes no figures (no_figures)")
    return fails


def answer_facts(ledger):
    """[(project id, fact id)] for every fact whose audience in force is answer, in ledger order (issue 705)."""
    return [(p.get("id"), f.get("id")) for p in ledger.get("projects") or [] for f in p.get("facts") or []
            if fact_audience(f, p) == "answer"]


def superseded(ledger):
    """{fact id: the fact that supersedes it}, from each fact's `supersedes` (PL30 over PL16, PL17, PL23; issue 705)."""
    return {old: f.get("id") for p in ledger.get("projects") or [] for f in p.get("facts") or []
            for old in f.get("supersedes") or []}


def supersede_problems(ledger):
    """A `supersedes` naming a fact its own project doesn't hold, or the fact itself (issue 705), or one not marked
    `superseded`: the mark is what in_force reads, so without it the fact would still back a page (issue 2173)."""
    out = []
    for p in ledger.get("projects") or []:
        ids = {f.get("id"): f for f in p.get("facts") or []}
        for f in p.get("facts") or []:
            for old in f.get("supersedes") or []:
                if old == f.get("id") or old not in ids:
                    out.append(f"{p.get('id')}: fact {f.get('id')} supersedes {old}, which isn't another fact of {p.get('id')}")
                elif in_force(ids[old]):
                    out.append(f"{p.get('id')}: fact {f.get('id')} supersedes {old}, which isn't marked superseded")
    return out


def figures_in_problems(project):
    """A `figures_in` on a project that isn't `no_figures`, or naming a bullet that isn't its exemplar, or a fact of
    its own with no derived figure (issue 984)."""
    allowed = project.get("figures_in")
    if allowed is None:
        return []
    pid = project.get("id")
    if not isinstance(allowed, dict):
        return [f"{pid}: figures_in maps a bullet to the facts whose derived figures it may say"]
    if project.get("no_figures") is not True:
        return [f"{pid}: figures_in is only for a no_figures project"]
    derived = {f.get("id") for f in project.get("facts") or [] if f.get("derived")}
    out = [f"{pid}: figures_in names {bid}, which isn't its exemplar" for bid in allowed
           if bid not in (project.get("exemplars") or [])]
    out += [f"{pid}: figures_in gives {bid} fact {fid}, which isn't one of its facts with a derived figure"
            for bid, fids in allowed.items() for fid in (fids if isinstance(fids, list) else [fids]) if fid not in derived]
    return out


def audience_problems(ledger):
    """A project audience outside page, interview, hold and answer, a fact's outside those and founding, a
    `no_figures` that isn't true or false (issue 705), and a `figures_in` that doesn't hold (issue 984)."""
    out = []
    for p in ledger.get("projects") or []:
        if p.get("audience") not in PROJECT_AUDIENCES:
            out.append(f"{p.get('id')}: audience {p.get('audience')!r}, not {', '.join(PROJECT_AUDIENCES)}")
        if "no_figures" in p and not isinstance(p["no_figures"], bool):
            out.append(f"{p.get('id')}: no_figures is true or false, not {p['no_figures']!r}")
        out += figures_in_problems(p)
        for f in p.get("facts") or []:
            if "audience" in f and f["audience"] not in FACT_AUDIENCES:
                out.append(f"{p.get('id')}: fact {f.get('id')} has audience {f['audience']!r}, not {', '.join(FACT_AUDIENCES)}")
    return out


def check_bank(ledger, bank, bank_label):
    """Checks 1 to 6 for the whole bank (load_bank's dict); bank_label names
    the bank file in a failure."""
    projects = ledger["projects"]
    held_bullets = set((ledger.get("meta") or {}).get("held_bullets") or [])
    founding = founding_bullets(ledger)
    every_tech = all_tech(projects)

    backers = {}                                   # bullet -> [projects]
    fails = []
    try:
        credential_lines(ledger, bank)             # every credential line is a bank bullet (build 7.3)
    except ValueError as e:
        fails.append(str(e))
    try:
        two_achievements(ledger, bank)             # every pair ruled two achievements names bank bullets (issue 221)
    except ValueError as e:
        fails.append(str(e))
    for p in projects:
        for ex in p.get("exemplars", []):
            backers.setdefault(ex, []).append(p)
            if ex not in bank:
                fails.append(f"{p['id']}: exemplar {ex} is not in {bank_label}")

    for bid, (macro, text) in sorted(bank.items()):
        ps = backers.get(bid)
        if not ps:
            fails.append(f"{bid} (\\{macro}): no project backs this bullet")
            continue
        held_bullet = bid in held_bullets
        if not held_bullet and not any(p.get("audience", "page") == "page" for p in ps):
            fails.append(f"{bid}: backed only by projects kept off the page")
        fails += check_bullet(bid, text, ps, all_tech=every_tech, held_bullet=held_bullet, founding_bullet=bid in founding)
        fails += figure_failures(bid, text, ps, ledger)
    return fails + derived_problems(ledger) + supersede_problems(ledger) + audience_problems(ledger)


def check_candidate(ledger, candidate_path):
    """Checks 7 and 8: candidate.md against the ledger. A missing file raises.
    candidate.md may not hold the projects header: triage reads facts only
    from after it (docs/architecture.md 2.4)."""
    fails = []
    text = read_candidate(candidate_path)
    if PROJECTS_HEADER in text:
        fails.append(f"{candidate_path} contains '{PROJECTS_HEADER}', the line triage's block prints before"
                     " the projects, so its lines could pass for printed facts")
    for term in not_in_inventory(candidate_path):
        for p in ledger["projects"]:
            if any(term.lower() == t.lower() for t in p.get("tech", [])):
                fails.append(f"{p['id']}: tech lists '{term}', which {candidate_path} says is not in the inventory")
    return fails + block_leaks(ledger, text)
