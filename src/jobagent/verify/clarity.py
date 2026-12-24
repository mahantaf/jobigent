"""
Would a busy reader from another industry get this bullet in one read? The
deterministic half of the tailor's clarity layer. Implements
docs/architecture.md §2.6 (layer 3).

left out of the public code: the working candidate's own material
"""

import functools
import os
import re

from jobagent.verify import ledger as ledger_checks
from jobagent.verify.ledger import BULLET_ID, plain

MAX_WORDS, MAX_TECH, MAX_VERBS, MAX_QTY = 40, 4, 2, 3   # past 40 words fails (rule R7, 2026-11-06)
WARN_WORDS = 32                                      # past 32 words is a warning only (rule R7)
# A trailing "so ...", "so that ..." or "since ..." explanation clause, comma or none (rule R2). A "since" that names a
# starting point is no clause: day one, inception, its launch, founding, joining, then, a date or a year (2026-11-06; a
# number only as a year or a date, build 7.4);
# nor are the fixed phrases "and so on", "so far" and "so-called".
MONTHS = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)")
# A number after "since" is a starting point only as a year, a day of a month or an ISO date, never a share or a count
# left out of the public code: the working candidate's own material
TIME_SINCE = (r"(?:then\b|(?:19|20)\d\d\b|\d{1,2}(?:st|nd|rd|th)?\s+" + MONTHS + r"\b|\d{4}-\d{2}(?:-\d{2})?\b|"
              r"day\s+one\b|inception\b|(?:(?:its|the|their|our)\s+)?(?:(?:19|20)\d\d\s+)?(?:launch\w*|founding|release\w*)\b|joining\b|"
              rf"{MONTHS}\b|(?:a|an|one|two|three|four|five|six|several|many)\s+(?:years?|months?|weeks?|days?)\b)")
EXPLAINS = re.compile(rf"\b(?:so\s+that|(?<!\band\s)so(?!\s+far\b)|since(?!\s+{TIME_SINCE}))\s+\w", re.I)
NUMERIC_RANGE = re.compile(r"(?<![\w.])(\d[\d,.]*)\s?[-–]\s?\d[\d,.]*(?![\w.])")   # 0-10 is one number (rule R7)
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
    cache of 512 patterns, so re.sub compiled each again on every call (issue 108)."""
    return re.compile(rf"(?<![\w.]){re.escape(t)}(?![\w+#])")


def quantities(body, tech=()):
    """left out of the public code: the working candidate's own material"""
    for t in sorted(tech, key=len, reverse=True):
        body = _tech_name(t).sub(" ", body)
    body = re.sub(r"\b(19|20)\d\d\b", " ", body)
    body = NUMERIC_RANGE.sub(r"\1", body)       # a numeric range, 0-10, is one quantity (rule R7)
    collapsed = RANGE.sub(r"\1", body)          # a before/after pair is one quantity
    return QTY.findall(collapsed)


# left out of the public code: the working candidate's own material
# clarity read it (build 7.6).
TRAVEL = re.compile(r"\b(?:hotels?|hospitality|lodging|airlines?|travel (?:industry|platform|booking|agency|agencies|tech))\b",
                    re.I)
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
    """The summary's sentences that copy a bullet (the tailor's summary rule, build 7.6, §2.6): [(sentence index from 1,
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


# What a core item may ask for in other words (the first A/B run, Nov 9): a summary term in one of these families is
# asked for when a core item names the family in any of its words. A term in none needs its own name in a core item.
CONCEPTS = {"llm": r"\bllms?\b|large language models?|\bai\b|\bgpt|\bclaude\b|model output",
            "agent": r"\bagent(?:s|ic)?\b",
            "evaluation": r"\bevals?\b|\bevaluat\w*|\bjudge"}


def concepts_of(term):
    """left out of the public code: the working candidate's own material"""
    return {name for name, pattern in CONCEPTS.items() if re.search(pattern, term.lower())}


def summary_tools(summary, tech, core_texts, themes=(), standards=()):
    """The summary rule's tool half (Robin, Nov 8): [(sentence index from 1, technology)] for each ledger technology a

left out of the public code: the working candidate's own material
"""
    core = " ".join(core_texts).lower()
    asked = {name for name, pattern in CONCEPTS.items() if re.search(pattern, core)}
    out = []
    for i, sentence in enumerate(summary, 1):
        for t in technologies(sentence, tech, standards):
            if t.lower() in themes:                  # the platform's theme, never a detailed tool (Robin, Nov 10: the plan)
                continue
            if any(re.search(rf"(?<![\w.]){re.escape(n.lower())}(?![\w+#])", core) for n in filter(None, (t, short_form(t)))):
                continue
            if (families := concepts_of(t)) and families <= asked:   # every family it belongs to asked (the check of 7b35b3d)
                continue
            out.append((i, t))
    return out


def vocabulary(ledger):
    """(every project's tech, plain_terms term -> plain alternative, term -> its project's domain)."""
    tech, plain, domain_of = set(), {}, {}
    for p in ledger["projects"]:
        tech |= set(p.get("tech", []))
        for term, alt in (p.get("plain_terms") or {}).items():
            plain[term] = alt
            domain_of[term] = p.get("domain", "")
    return tech, plain, domain_of


def standards_of(ledger):
    """left out of the public code: the working candidate's own material"""
    return frozenset((ledger.get("meta") or {}).get("standards") or [])


def short_form(name):
    """A tech name's short form, which names the same technology: Express for Express.js, Vue for Vue.js (2026-11-06)."""
    return name[:-3] if name.endswith(".js") else None


def technologies(body, tech, standards=()):
    """The technologies a bullet names, each once, `standards` left out (standards_of): a name and its short form are one

left out of the public code: the working candidate's own material
"""
    found = []
    for t in tech:
        for name in filter(None, (t, short_form(t))):
            if name not in body:                     # a cheap test first: most names are absent
                continue
            found += [(m.start(), m.end(), t) for m in re.finditer(rf"(?<![\w.]){re.escape(name)}(?![\w+#])", body)]
    kept = {t for s, e, t in found if not any(s2 <= s and e <= e2 and e2 - s2 > e - s for s2, e2, _ in found)}
    return sorted(kept - set(standards))


# A participle after a noun, before a preposition, describes the noun and is no main verb: "a feedback loop built on ReAct"
# (Robin's G5, Nov 12). A verb after "and", "or" or a comma still counts.
PARTICIPLE = re.compile(r"\s+(?:on|upon|by|with|from|for|in|into|around)\b", re.I)
NOUN_BEFORE = re.compile(r"(?<![,;:])\b(?!(?:and|or|then|but|to)\b)[a-z][\w-]*\s+$")


def main_verbs(body):
    """The main verbs a bullet uses, lowercased: never an adjective after an article ("a unified API"), nor the
    first verb after "to", R2's purpose ("to cut overhead"), nor a participle after a noun and before a preposition
    ("a loop built on ReAct", PARTICIPLE); a later "to" verb counts, since a second purpose marks a second achievement
    (rule R2, §2.6)."""
    found, purpose_seen = set(), False
    for m in re.finditer(rf"(?<!\ba )(?<!\ban )(?<!\bthe )\b{VERBS}\b", body, re.I):
        if re.search(r"\bto\s+$", body[:m.start()]) and not purpose_seen:
            purpose_seen = True
            continue
        if m.start() and NOUN_BEFORE.search(body[:m.start()]) and PARTICIPLE.match(body, m.end()):
            continue
        found.add(m[0].lower())
    return found


# A summary sentence about the record, not the work (Robin, Nov 12, on a live page: "The record joins production services kept
# running at scale with empirical studies..."): its opening, or "joins" or "bridges" linking two themes.
RECORD_OPENINGS = ("The record", "His record", "This record", "His background", "Together", "This combination")
RECORD_OPENING = re.compile(r"^[\s\"'“‘(]*(?:" + "|".join(re.escape(o) for o in RECORD_OPENINGS) + r")\b", re.I)
RECORD_LINK = re.compile(r"\b(?:joins|bridges)\b.*\b(?:with|and|to)\b", re.I)


def record_sentence(sentence):
    """Why a summary sentence is about the record rather than his work, or None (Robin, Nov 12): every sentence states his

left out of the public code: the working candidate's own material
"""
    if m := RECORD_OPENING.match(sentence):
        opening = m[0].strip(" \"'“‘(")           # stripped first: Python 3.11 takes no backslash in a replacement field
        return f'starts with "{opening}"'
    if m := RECORD_LINK.search(sentence):
        return f"links two themes with \"{m[0].split()[0].lower()}\""
    return None


def summary_issues(sentences):
    """[(sentence index from 1, issue)] for a summary's sentences: the record sentence (Robin, Nov 12). Rule R1's hyphen
    check is retired (Robin, Nov 21, issue 341)."""
    out = []
    for i, sentence in enumerate(sentences, 1):
        if why := record_sentence(sentence):
            out.append((i, "left out of the public code: the working candidate's own material"))
    return out


def bullet_issues(text, *, tech, plain, domain_of, domain="", standards=()):
    """The rules one bullet breaks, each as "rule (detail)"; empty when it is clear.
    domain: the reader's, e.g. travel, whose own terms are not jargon. A standard compound keeps its hyphen (rule R1
    retired, Robin, Nov 21, issue 341)."""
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
    """What one bullet earns a warning for and never fails: past 32 words, up to 40 (rule R7)."""
    body = re.sub(r"\s*\([^()]*\b(19|20)\d\d\b[^()]*\)\.?\s*$", "", text)
    words = len(body.split())
    return [f"long ({words} words, past {WARN_WORDS}; {MAX_WORDS} fails)"] if WARN_WORDS < words <= MAX_WORDS else []


def check_bank(ledger, bank, domain=""):
    """([(bullet ID, issues)] for every flagged page bullet in bank order,
    the number of page bullets). Held bullets never reach a page and are skipped, as are an answer project's (issue
    705). A bullet a no_figures project backs, or that names one, is flagged for every figure it holds (figures), but
    for the derived figures its project's figures_in allows it (J6's "about a third", issue 984)."""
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
            rest = ledger_checks.without_allowed(bid, text, ledger_checks.no_figures_projects(ledger))
            issues.append(f"figures ({', '.join(ledger_checks.figures(rest))}: no figure in a no_figures project's bullet)")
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


ROLE_HEADERS = {"senior": "northwindSeniorHeader", "engineer": "northwindEngHeader", None: "graHeader"}   # by a project's page_role


def entry_pins_of(ledger):
    """bullet ID -> (the header of the entry it prints in, the place it prints at, 1 first), from meta.entry_pins: a
    Projects entry's header for J7 (rule R6), else the role its first backing project's page_role names, L21 first under
    Software Engineer (issue 76, Robin, 2026-11-13) (§2.6). A pin no project backs raises ValueError."""
    entries = {bid: p["entry"]["header"] for p in ledger.get("projects") or [] if p.get("entry") for bid in p["entry"].get("bullets") or []}
    roles = {}
    for p in ledger.get("projects") or []:
        for bid in p.get("exemplars") or []:
            roles.setdefault(bid, ROLE_HEADERS.get(p.get("page_role"), "graHeader"))
    out = {}
    for bid, at in ((ledger.get("meta") or {}).get("entry_pins") or {}).items():
        if bid not in entries and bid not in roles:
            raise ValueError(f"meta.entry_pins names {bid}, which no project backs")
        out[bid] = (entries.get(bid) or roles[bid], int(at))
    return out


def entry_pin_breaks(blocks, pins):
    """(bullet, its entry's header, its place) for each entry pin whose entry prints, in `blocks` ({header: [IDs]}),
    without the bullet at its place (rule R6, §2.6)."""
    return [(bid, header, at) for bid, (header, at) in pins.items()
            if blocks.get(header) and (len(blocks[header]) < at or blocks[header][at - 1] != bid)]


def over_cap(ids):
    """How many bullets one role prints past MAX_PER_ROLE: 0 when it is within the cap (§2.6)."""
    return max(len(ids) - MAX_PER_ROLE, 0)


def missing_pins(ids, variant, pinned):
    """The bullets pinned to `variant` that `ids`, the page's bullets, leave out, in the ledger's order (§2.6)."""
    return [bid for bid in pinned.get(variant, []) if bid not in ids]


def versions_of(ledger):
    """Each version group of every project (claims.yaml `versions`), in ledger order: {project, bullets,

left out of the public code: the working candidate's own material
"""
    return [{"project": p["id"], "bullets": list(g["bullets"]), "lines": list(g.get("lines") or []), "with": list(g.get("with") or []),
             "facts": list(g.get("facts") or []), "states": g.get("states", ""),
             "allowed_on": list(g.get("allowed_on") or [])}
            for p in ledger["projects"] for g in p.get("versions") or []]


def version_problems(ledger):
    """What is wrong with the ledger's version groups: a bullet neither its project nor a project its `with` names backs,
    a `with` project the ledger lacks, a fact its project doesn't have, a group of fewer than two things, or of none when
    it names facts: a written bullet citing them is its second (Marlpit's [G3], Robin, Nov 21, issue 341). Empty when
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
    `allowed_on` this variant (G10 beside the publications list on C and D) (§2.6)."""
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
    """A variant's \\cvsummary as its sentences, plain text (Robin, Nov 12: the version's summary prints word for word)."""
    return [s for s in SUMMARY_SENTENCE.split(plain(tex_summary)) if s.strip()]


def variant_summary(src):
    """The argument of a variant's \\cvsummary, balanced braces read, or None."""
    m = re.search(r"\\cvsummary\{", src)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(src) and depth:
        depth += {"{": 1, "}": -1}.get(src[i], 0) if src[i - 1] != "\\" else 0
        i += 1
    return src[m.end():i - 1]


def check_variants(ledger, bank, paths):
    """Every pairs break, selection out of place, second version, role over the cap, missing pin and unknown
    bullet ID in the variant files at `paths`, in order, and each summary sentence summary_issues flags. A file's
    variant is the letter after `cv-` in its name."""
    pairs, selections, groups, pinned = pairs_of(ledger), selections_of(ledger), versions_of(ledger), pinned_of(ledger)
    problems = []
    for path in paths:
        src = open(path).read()
        if (summary := variant_summary(src)) is not None:
            problems += [f"{path}: summary sentence {i}: {issue}" for i, issue in summary_issues(summary_sentences(summary))]
        printed = [bid for block in re.findall(r"\\begin\{cvbullets\}(.*?)\\end\{cvbullets\}", src, re.S)
                   for bid in re.findall(rf"\\cvitem\{{\\\w+\}}\s*%\s*({BULLET_ID})", block)]
        letter = m[1].upper() if (m := re.match(r"cv-([a-z])-", os.path.basename(path))) else None
        problems += [f"{path}: {bid} is pinned to variant {letter} and isn't on it" for bid in missing_pins(printed, letter, pinned)]
        problems += [f"{path}: {bid} is a version of {other}, which the page already prints"
                     for bid, other in version_clashes(printed, groups, page_lines(src, groups), letter)]
        by_header = {h: re.findall(rf"\\cvitem\{{\\\w+\}}\s*%\s*({BULLET_ID})", body)
                     for h, body in re.findall(r"\\(\w+Header)\s*\n\s*\\begin\{cvbullets\}(.*?)\\end\{cvbullets\}", src, re.S)}
        problems += [f"{path}: {bid} prints at place {at} in {header} whenever that entry prints, and doesn't"
                     for bid, header, at in entry_pin_breaks(by_header, entry_pins_of(ledger))]
        for block in re.findall(r"\\begin\{cvbullets\}(.*?)\\end\{cvbullets\}", src, re.S):
            ids = re.findall(rf"\\cvitem\{{\\\w+\}}\s*%\s*({BULLET_ID})", block)
            if over_cap(ids):
                problems.append(f"{path}: a role prints {len(ids)} bullets ({' '.join(ids)}), over the {MAX_PER_ROLE} a role may print")
            breaks = {bid: (after, before) for bid, after, before in pair_breaks(ids, pairs)}
            for bid in ids:
                if bid not in bank:
                    problems.append(f"{path}: {bid} is not in the bank (retired?)")
                if bid in breaks:
                    after, before = breaks[bid]
                    problems.append(f"{path}: {bid} must sit directly after {after}, follows {before or 'nothing'}")
            problems += [f"{path}: {bid} is a selection and must be last in its role, {after} follows it"
                         for bid, after in selection_breaks(ids, selections)]
    return problems
