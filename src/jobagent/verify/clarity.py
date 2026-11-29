"""
Would a busy reader from another industry get this bullet in one read? The
deterministic half of the tailor's clarity layer. Implements
the design document, §2.6 (layer 3).

tools/check_clarity.py wraps this module. A bullet is flagged when it:

  long     runs past 40 words, not counting a trailing venue tag, words split on
           spaces as a reader counts them; past 32 is a warning only
  explains carries a trailing "so ..." or "since ..." clause: a bullet is a
           verb, the result, then by, through, with, using or to
  dense    names more than 4 technologies (a name and its short form one, standards none)
  numbers  carries more than 3 quantities. A reader holds about three numbers
           per sentence; past that the bullet becomes a table. "from 45% to
           under 10%", "3x to 900", "4 of 120" and a range, "0-10", each count once.
  ideas    carries more than one achievement: three or more main verbs,
           or two achievements chained with ", then"
  list     packs an inline list of 4+ items into parentheses
  jargon   uses a domain term that has a plain alternative in claims.yaml
           (plain_terms), unless the reader shares the domain
  figures  holds a digit or a number word above two while a project marked
           no_figures backs it or it names one, in check_bank, which knows its projects

A standard compound keeps its hyphen in a bullet and a summary sentence. The ban
on long dashes is verify/ai_tells.py's.

A summary sentence is flagged (summary_issues) when it is about the record
rather than the work: it starts with "The record", "His record", "This record", "His background",
"Together" or "This combination", or links two themes with "joins" or
"bridges".

The helpers a page's layout is held to are here too, each over plain lists of
bullet IDs: pairs (a bullet that only makes sense directly after another),
selections (being chosen isn't work, so it prints last in its role), the cap of
6 bullets a role, the bullets pinned to a layout, and versions (a page prints
at most one version of a piece of work). The checks that read the LaTeX
layouts themselves ship with the tailor and are not in this release.

What this cannot catch: a bullet that is short, plain and still assumes the
reader knows why the thing existed. That needs a reader: the LLM outsider read
(the outsider_read prompt, §3), whose restatement then goes to the entailment
judge, which catches the misreads.
"""

import functools
import re

from jobagent.verify import ledger as ledger_checks
from jobagent.verify.ledger import plain

MAX_WORDS, MAX_TECH, MAX_VERBS, MAX_QTY = 40, 4, 2, 3   # past 40 words fails
WARN_WORDS = 32                                      # past 32 words is a warning only
# A trailing "so ...", "so that ..." or "since ..." explanation clause, comma or none. A "since" that names a
# starting point is no clause: day one, inception, its launch, founding, joining, then, a date or a year (a
# number only as a year or a date);
# nor are the fixed phrases "and so on", "so far" and "so-called".
MONTHS = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)")
# A number after "since" is a starting point only as a year, a day of a month or an ISO date, never a share or a count
# ("since 90% of requests..." explains); a year before a launch, founding or release is one ("since the 2019 launch").
TIME_SINCE = (r"(?:then\b|(?:19|20)\d\d\b|\d{1,2}(?:st|nd|rd|th)?\s+" + MONTHS + r"\b|\d{4}-\d{2}(?:-\d{2})?\b|"
              r"day\s+one\b|inception\b|(?:(?:its|the|their|our)\s+)?(?:(?:19|20)\d\d\s+)?(?:launch\w*|founding|release\w*)\b|joining\b|"
              rf"{MONTHS}\b|(?:a|an|one|two|three|four|five|six|several|many)\s+(?:years?|months?|weeks?|days?)\b)")
EXPLAINS = re.compile(rf"\b(?:so\s+that|(?<!\band\s)so(?!\s+far\b)|since(?!\s+{TIME_SINCE}))\s+\w", re.I)
# Standards are named, never counted as technologies in the density check: the ledger lists its own (meta.standards).
STANDARDS = frozenset()
NUMERIC_RANGE = re.compile("(?<![\\w.])(\\d[\\d,.]*)\\s?[-\u2013]\\s?\\d[\\d,.]*(?![\\w.])")   # 0-10 is one number
MAX_PER_ROLE = 6                                     # bullets under any one role, on every page and variant (§2.6)
VERBS = r"(built|led|designed|implemented|secured|containerized|moved|introduced|trained|unified|integrated|split|merged|consolidated|cut|scaled|increased|showed|ran|architected|created|found|kept|co-developed|(?<!co-)developed|replaced|prioritized|automated)"
NUMBER_WORDS = r"two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
QTY = re.compile(rf"(?<![A-Za-z\d])\d+(?:,\d{{3}})*(?:\.\d+)?|\b(?:{NUMBER_WORDS})\b", re.I)
RANGE = re.compile(
    r"(?:\bfrom\s+)?((?<![A-Za-z\d])\d[\d,.]*\s?(?:%|x|×|K\+?|\+)?)"
    r"\s+(?:to|of)\s+(?:under\s+|over\s+|about\s+)?(\d[\d,.]*)", re.I)


@functools.lru_cache(maxsize=None)
def _tech_name(t):
    """One technology's name as quantities() blanks it, compiled once: a ledger's few hundred names overflow re's own
    cache of 512 patterns, so re.sub compiled each again on every call."""
    return re.compile(rf"(?<![\w.]){re.escape(t)}(?![\w+#])")


def quantities(body, tech=()):
    """Numbers a reader has to hold. Versions ("HTTP/2", "GPT-3.5") and
    years are names, not quantities, so they are blanked out first."""
    for t in sorted(tech, key=len, reverse=True):
        body = _tech_name(t).sub(" ", body)
    body = re.sub(r"\b(19|20)\d\d\b", " ", body)
    body = NUMERIC_RANGE.sub(r"\1", body)       # a numeric range, 0-10, is one quantity
    collapsed = RANGE.sub(r"\1", body)          # a before/after pair is one quantity
    return QTY.findall(collapsed)


COPY_RUN = 6                                         # words in a row a summary sentence may share with a bullet, less one
DIGITS = re.compile(r"\d")


def prose_runs(text):
    """Every COPY_RUN words in a row of `text`'s prose, lowercased: a capitalized word or one holding a digit breaks a
    run, and the sentence's first word counts as prose."""
    runs, current = set(), []
    for n, w in enumerate(re.findall(r"[A-Za-z0-9%.+#'-]+", text)):
        if DIGITS.search(w) or (n and w[0].isupper()):
            current = []
            continue
        current.append(w.lower().strip(".'"))
        if len(current) >= COPY_RUN:
            runs.add(tuple(current[-COPY_RUN:]))
    return runs


def summary_copies(summary, bullets, tech=()):
    """The summary's sentences that copy a bullet (the tailor's summary rule, §2.6): [(sentence index from 1,
    bullet key, why)], one per sentence, for a sentence that repeats a bullet's number (a quantity with a digit; a
    year or a version is a name) or COPY_RUN words of it in a row, a run of prose: a word capitalized or holding a digit
    is a name (an award, a venue, a product) and breaks a run. A summary names the theme a bullet proves; it never
    restates the bullet. `bullets` is [(key, text)] in print order."""
    out = []
    for i, sentence in enumerate(summary, 1):
        numbers = {q.replace(",", "") for q in quantities(sentence, tech) if DIGITS.search(q)}
        runs = prose_runs(sentence)
        for key, text in bullets:
            shared = numbers & {q.replace(",", "") for q in quantities(text, tech) if DIGITS.search(q)}
            run = next((r for r in prose_runs(text) if r in runs), None)
            if shared or run:
                why = f"repeats {key}'s number {sorted(shared)[0]}" if shared else f"repeats {key}'s words \"{' '.join(run)}\""
                out.append((i, key, why))
                break
    return out


# What a core item may ask for in other words: a summary term in one of these families is
# asked for when a core item names the family in any of its words. A term in none needs its own name in a core item.
CONCEPTS = {"llm": r"\bllms?\b|large language models?|\bai\b|\bgpt|\bclaude\b|model output",
            "agent": r"\bagent(?:s|ic)?\b",
            "evaluation": r"\bevals?\b|\bevaluat\w*|\bjudge"}


def concepts_of(term):
    """The families a summary term belongs to, by its own words: "LLM agents" is llm and agent, "LLM-as-a-judge" llm and
    evaluation, "context engineering" none."""
    return {name for name, pattern in CONCEPTS.items() if re.search(pattern, term.lower())}


def summary_tools(summary, tech, core_texts, themes=()):
    """The summary rule's tool half: [(sentence index from 1, technology)] for each ledger technology a
    summary sentence names that no core item of the posting names, in its own words or, for a term in CONCEPTS families,
    in each of those families' words (an LLM, an agent, evaluation): "LLM agents" needs both
    LLMs and agents asked; "AI" in a core item asks for LLMs. The role's core requirements may be
    named."""
    core = " ".join(core_texts).lower()
    asked = {name for name, pattern in CONCEPTS.items() if re.search(pattern, core)}
    out = []
    for i, sentence in enumerate(summary, 1):
        for t in technologies(sentence, tech):
            if t.lower() in themes:                  # the page's theme, never a detailed tool
                continue
            if any(re.search(rf"(?<![\w.]){re.escape(n.lower())}(?![\w+#])", core) for n in filter(None, (t, short_form(t)))):
                continue
            if (families := concepts_of(t)) and families <= asked:   # every family it belongs to asked
                continue
            out.append((i, t))
    return out


def standards_of(ledger):
    """meta.standards: the names in the ledger's tech lists that are standards, named and never counted as technologies
    in the density check; empty when the ledger gives none."""
    return frozenset((ledger.get("meta") or {}).get("standards") or [])


def vocabulary(ledger):
    """(every project's tech, plain_terms term -> plain alternative, term -> its project's domain)."""
    tech, plain, domain_of = set(), {}, {}
    for p in ledger["projects"]:
        tech |= set(p.get("tech", []))
        for term, alt in (p.get("plain_terms") or {}).items():
            plain[term] = alt
            domain_of[term] = p.get("domain", "")
    return tech, plain, domain_of


def short_form(name):
    """A tech name's short form, which names the same technology: Express for Express.js, Vue for Vue.js."""
    return name[:-3] if name.endswith(".js") else None


def technologies(body, tech, standards=STANDARDS):
    """The technologies a bullet names, each once, standards left out (`standards`, the ledger's meta.standards): a name and its short form are one
    (Express and Express.js), and a name inside a longer name it is part of (GPT in GPT-3.5) is that one mention (§2.6)."""
    found = []
    for t in tech:
        for name in filter(None, (t, short_form(t))):
            if name not in body:                     # a cheap test first: most names are absent
                continue
            found += [(m.start(), m.end(), t) for m in re.finditer(rf"(?<![\w.]){re.escape(name)}(?![\w+#])", body)]
    kept = {t for s, e, t in found if not any(s2 <= s and e <= e2 and e2 - s2 > e - s for s2, e2, _ in found)}
    return sorted(kept - set(standards))


# A participle after a noun, before a preposition, describes the noun and is no main verb: "a retry loop built on Kafka".
# A verb after "and", "or" or a comma still counts.
PARTICIPLE = re.compile(r"\s+(?:on|upon|by|with|from|for|in|into|around)\b", re.I)
NOUN_BEFORE = re.compile(r"(?<![,;:])\b(?!(?:and|or|then|but|to)\b)[a-z][\w-]*\s+$")


def main_verbs(body):
    """The main verbs a bullet uses, lowercased: never an adjective after an article ("a unified API"), nor the
    first verb after "to", a purpose ("to cut overhead"), nor a participle after a noun and before a preposition
    ("a loop built on Kafka", PARTICIPLE); a later "to" verb counts, since a second purpose marks a second achievement
    (§2.6)."""
    found, purpose_seen = set(), False
    for m in re.finditer(rf"(?<!\ba )(?<!\ban )(?<!\bthe )\b{VERBS}\b", body, re.I):
        if re.search(r"\bto\s+$", body[:m.start()]) and not purpose_seen:
            purpose_seen = True
            continue
        if m.start() and NOUN_BEFORE.search(body[:m.start()]) and PARTICIPLE.match(body, m.end()):
            continue
        found.add(m[0].lower())
    return found


# A summary sentence about the record, not the work ("The record joins production services with research..."):
# its opening, or "joins" or "bridges" linking two themes.
RECORD_OPENINGS = ("The record", "His record", "This record", "His background", "Together", "This combination")
RECORD_OPENING = re.compile(r"^[\s\"'“‘(]*(?:" + "|".join(re.escape(o) for o in RECORD_OPENINGS) + r")\b", re.I)
RECORD_LINK = re.compile(r"\b(?:joins|bridges)\b.*\b(?:with|and|to)\b", re.I)


def record_sentence(sentence):
    """Why a summary sentence is about the record rather than the work, or None: every sentence states the candidate's
    own work, never the record, the background or how two parts of the work go together."""
    if m := RECORD_OPENING.match(sentence):
        opening = m[0].strip(" \"'“‘(")           # stripped first: Python 3.11 takes no backslash in a replacement field
        return f'starts with "{opening}"'
    if m := RECORD_LINK.search(sentence):
        return f"links two themes with \"{m[0].split()[0].lower()}\""
    return None


def summary_issues(sentences):
    """[(sentence index from 1, issue)] for a summary's sentences: the record sentence."""
    out = []
    for i, sentence in enumerate(sentences, 1):
        if why := record_sentence(sentence):
            out.append((i, f"record ({why}: state the work itself, never the record, the background or how two parts of it go together)"))
    return out


def bullet_issues(text, *, tech, plain, domain_of, domain="", standards=STANDARDS):
    """The rules one bullet breaks, each as "rule (detail)"; empty when it is clear.
    domain: the reader's, e.g. logistics, whose own terms are not jargon. A standard compound keeps its hyphen."""
    body = re.sub(r"\s*\([^()]*\b(19|20)\d\d\b[^()]*\)\.?\s*$", "", text)   # venue tag
    words = len(body.split())                          # as a reader counts them: "4,500", "requests/second" and "program's" are one each
    techs = technologies(body, tech, standards)
    verbs = main_verbs(body)
    qty = quantities(body, tech)
    issues = []
    if words > MAX_WORDS:
        issues.append(f"long ({words} words, over {MAX_WORDS})")
    if EXPLAINS.search(body):
        issues.append("explains (a trailing so or since clause: verb, result, then by, through, with, using or to)")
    if len(techs) > MAX_TECH:
        issues.append(f"dense ({len(techs)} technologies: {', '.join(techs)})")
    if len(qty) > MAX_QTY:
        issues.append(f"numbers ({len(qty)}: {', '.join(qty)})")
    if len(verbs) > MAX_VERBS or ", then " in body:
        issues.append(f"ideas ({', '.join(sorted(verbs))}{' + then' if ', then ' in body else ''})")
    for paren in re.findall(r"\(([^()]*)\)", body):
        if paren.count(",") >= 3:
            issues.append(f"list ({paren.count(',') + 1} items in parentheses)")
    for term, alt in plain.items():
        if domain and domain_of.get(term) == domain:
            continue
        if re.search(rf"\b{re.escape(term)}", body, re.I):
            issues.append(f'jargon ("{term}" -> "{alt}")')
    return issues


def bullet_warnings(text):
    """What one bullet earns a warning for and never fails: past 32 words, up to 40."""
    body = re.sub(r"\s*\([^()]*\b(19|20)\d\d\b[^()]*\)\.?\s*$", "", text)
    words = len(body.split())
    return [f"long ({words} words, past {WARN_WORDS}; {MAX_WORDS} fails)"] if WARN_WORDS < words <= MAX_WORDS else []


def check_bank(ledger, bank, domain=""):
    """([(bullet ID, issues)] for every flagged page bullet in bank order,
    the number of page bullets). Held bullets never reach a page and are skipped, as are an answer project's. A bullet a no_figures project backs, or that names one, is flagged for every figure it holds (figures)."""
    tech, plain, domain_of = vocabulary(ledger)
    standards = standards_of(ledger)
    held = set((ledger.get("meta") or {}).get("held_bullets") or [])
    backers = {}
    for p in ledger["projects"]:
        if p.get("audience") in ("hold", "answer"):
            held |= set(p.get("exemplars", []))
        for bid in p.get("exemplars", []):
            backers.setdefault(bid, []).append(p)

    flagged = []
    order = lambda kv: (kv[0][0], int(re.sub(r"\D", "", kv[0]) or 0), kv[0])
    for bid, (macro, text) in sorted(bank.items(), key=order):
        if bid in held:
            continue
        issues = bullet_issues(text, tech=tech, plain=plain, domain_of=domain_of, domain=domain, standards=standards)
        if ledger_checks.figure_failures(bid, text, backers.get(bid, []), ledger):
            issues.append(f"figures ({', '.join(ledger_checks.figures(text))}: no figure in a no_figures project's bullet)")
        if issues:
            flagged.append((bid, issues))
    return flagged, len(bank) - len(held & set(bank))


def pairs_of(ledger):
    """bullet ID -> the IDs it must sit directly after (claims.yaml `pairs`)."""
    pairs = {}
    for p in ledger["projects"]:
        for rule in p.get("pairs", []) or []:
            pairs[rule["bullet"]] = set(rule["after"])
    return pairs


def pair_breaks(ids, pairs):
    """(bullet ID, what it must follow, what it follows) for every break in one
    role's bullets, in order; what it follows is None for the first."""
    return [(bid, sorted(pairs[bid]), ids[i - 1] if i else None) for i, bid in enumerate(ids)
            if bid in pairs and (i == 0 or ids[i - 1] not in pairs[bid])]


def selections_of(ledger):
    """The bullet IDs that are selections, not work (claims.yaml meta.selection_bullets)."""
    return set((ledger.get("meta") or {}).get("selection_bullets") or [])


def selection_breaks(ids, selections):
    """(selection, the bullet after it) for each selection not last in one role's bullets, in order."""
    return [(bid, ids[i + 1]) for i, bid in enumerate(ids) if bid in selections and i + 1 < len(ids)]


def pinned_of(ledger):
    """variant letter -> the bullet IDs that always print on it (claims.yaml meta.pinned, §2.6)."""
    return {v: list(ids or []) for v, ids in ((ledger.get("meta") or {}).get("pinned") or {}).items()}


def over_cap(ids):
    """How many bullets one role prints past MAX_PER_ROLE: 0 when it is within the cap (§2.6)."""
    return max(len(ids) - MAX_PER_ROLE, 0)


def missing_pins(ids, variant, pinned):
    """The bullets pinned to `variant` that `ids`, the page's bullets, leave out, in the ledger's order (§2.6)."""
    return [bid for bid in pinned.get(variant, []) if bid not in ids]


def versions_of(ledger):
    """Each version group of every project (claims.yaml `versions`), in ledger order: {project, bullets,
    lines, facts, states, allowed_on, with}. A page prints at most one of a group, its `lines` counted, except
    that on a variant `allowed_on` names a bullet may print beside the group's line (§2.6). `with` names the other
    projects whose bullets the group holds, one piece of work two projects record."""
    return [{"project": p["id"], "bullets": list(g["bullets"]), "lines": list(g.get("lines") or []), "with": list(g.get("with") or []),
             "facts": list(g.get("facts") or []), "states": g.get("states", ""),
             "allowed_on": list(g.get("allowed_on") or [])}
            for p in ledger["projects"] for g in p.get("versions") or []]


def version_problems(ledger):
    """What is wrong with the ledger's version groups: a bullet neither its project nor a project its `with` names backs,
    a `with` project the ledger lacks, a fact its project doesn't have, a group of fewer than two things, or of none when
    it names facts: a written bullet citing them is its second. Empty when
    they are sound."""
    projects, out = {p["id"]: p for p in ledger["projects"]}, []
    for g in versions_of(ledger):
        p = projects[g["project"]]
        facts = {f["id"] for f in p.get("facts", [])}
        out += [f"{g['project']}: versions names project {w}, which the ledger doesn't have" for w in g["with"] if w not in projects]
        backed = set(p.get("exemplars", [])) | {b for w in g["with"] if w in projects for b in projects[w].get("exemplars", [])}
        out += [f"{g['project']}: versions names {b}, which it doesn't back" for b in g["bullets"] if b not in backed]
        out += [f"{g['project']}: versions names fact {f}, which it doesn't have" for f in g["facts"] if f not in facts]
        if len(g["bullets"]) + len(g["lines"]) < (1 if g["facts"] else 2):
            out.append(f"{g['project']}: a version group needs {'a bullet' if g['facts'] else 'two things'}, has {g['bullets'] + g['lines']}")
    return out


def page_lines(src, groups):
    """The version groups' `lines` (page macros outside the bank, the publications lines) a page's source prints."""
    return {line for g in groups for line in g["lines"] if re.search(rf"\\{line}(?![A-Za-z])", src)}


def version_clashes(ids, groups, lines=(), variant=None):
    """(bullet, what it repeats) for each bullet that is a second of a version group, in print order: the
    bullet before it from the group, else the group's line the page prints, unless the group is
    `allowed_on` this variant (§2.6)."""
    out, seen = [], []
    for bid in ids:
        for g in groups:
            if bid in g["bullets"]:
                own = [] if variant in g.get("allowed_on", ()) else g["lines"]
                earlier = next((x for x in seen if x in g["bullets"] and x != bid), None) or next((l for l in own if l in lines), None)
                if earlier:
                    out.append((bid, earlier))
                    break
        seen.append(bid)
    return out


SUMMARY_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")   # a summary's sentences: a full stop before a capital


def summary_sentences(tex_summary):
    """A variant's \\cvsummary as its sentences, plain text."""
    return [s for s in SUMMARY_SENTENCE.split(plain(tex_summary)) if s.strip()]
