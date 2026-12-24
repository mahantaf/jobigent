"""
The skills rows carry the posting's own words (issue 364): every skill of claims.yaml's `skills:` block that Robin has at
intermediate or above and that the posting names, added by Python with no model call to the row its `row` names, in the
posting's words, unless the page already prints that exact term. Implements docs/architecture.md §2.6 (The skills rows: the posting's own words; Refreshing

left out of the public code: the working candidate's own material
"""

import re

from jobagent.verify import ledger, record, review_score

MAX_ADDED = 8                                        # at most this many added to one page (issue 364)
ADDED = "Added from the posting"
WHY = "a skill Robin has at intermediate or above that the posting names and the page didn't print (issue 364)"
LONG = 4                                             # posting words this long or longer print as the posting writes them
SMALL = frozenset({"and", "or", "of", "with", "for", "in", "on", "the", "to", "a", "an", "as", "at", "by"})


def names_of(skill: dict) -> list[str]:
    return [skill["name"], *(skill.get("aliases") or [])]


def eligible(claims: dict) -> list[dict]:
    """The skills an addition may come from: listed at expert, advanced or intermediate, with a `row` (§2.6)."""
    return [s for s in record.skills_block(claims) if s["level"] != "beginner" and s.get("row")]


def label_order(corpus) -> list[str]:
    """Every label the five versions' rows use, in one order that keeps each version's: a label before another when some
    version prints it first, ties in the order the labels first appear, version A to E."""
    seqs = [[label for label, _ in corpus.exemplars[v]["skills"]] for v in sorted(corpus.exemplars)]
    seen = list(dict.fromkeys(label for seq in seqs for label in seq))
    after = {label: set() for label in seen}
    for seq in seqs:
        for i, a in enumerate(seq):
            after[a] |= set(seq[i + 1:])
    out, left = [], list(seen)
    while left:
        ready = next((x for x in left if not any(x in after[y] for y in left if y != x)), left[0])
        out.append(ready)
        left.remove(ready)
    return out


def posting_text(posting: dict) -> str:
    """What the additions read: the posting's requirement list, one item a line; with none, nothing, since the
    description's prose ("sign-on payments", "networking events") is no skills list (fix round 2 of #367)."""
    items = posting.get("requirement_list") or []
    return "\n".join(review_score.item_text(item) for item in items)   # none: the description's prose is no skills list


def printed_text(corpus, reply: dict) -> str:
    """The page's bullets as they print, its summary and its rows' terms, one a line."""
    from jobagent.agents import tailor
    bullets = [tailor.printed(corpus, b) for b in reply.get("bullets") or [] if b.get("id") in corpus.bank]
    bullets += [b.get("text") or "" for e in reply.get("entries") or [] for b in e.get("bullets") or []]   # a facts page
    summary = [s["text"] for s in reply.get("summary") or []]
    terms = [t for r in reply.get("skills") or [] for t in r["terms"]]
    return "\n".join(ledger.plain(x) for x in [*bullets, *summary, *terms])


def first_use(text: str, skill: dict) -> tuple[int, str, str] | None:
    """(where, the words, the name or alias they match) of the skill's first use in `text`, whole words, case aside but an
    exact-case name (record.EXACT_CASE); the longest name where two start together. None when the text never names it."""
    hidden = record.EXACT_WORD.sub(lambda m: " " * len(m[0]), text)
    best = None
    for name in names_of(skill):
        pattern = rf"(?<![\w.]){re.escape(name)}(?![\w+#])"
        m = re.search(pattern, text) if name in record.EXACT_CASE else re.search(pattern, hidden, re.I)
        if m and (best is None or (m.start(), -len(m[0])) < (best[0], -len(best[1]))):
            best = (m.start(), text[m.start():m.end()], name)
    return best


def short_caps(words: str) -> bool:
    """left out of the public code: the working candidate's own material"""
    return len(words) < LONG and words.isupper() and any(c.isalpha() for c in words)


def holds(corpus, term: str, skill: dict) -> bool:
    """Does a row term hold the skill: the whole term, or a part of a slash pair or of a head with its examples

left out of the public code: the working candidate's own material
"""
    parts = [term, *re.split(r"\s*[/(),]\s*", term)]
    return any((found := record.skill_years(p.strip(), corpus.ledger)) is not None and found["name"] == skill["name"]
               for p in parts if p.strip())


def prints(text: str, term: str, *, corpus=None, skill: dict | None = None, rows: tuple = (), words: str = "") -> bool:
    """Does the page's text already print the exact term an addition would add, as whole words, case aside (an exact-case
    term as written)? Another name or alias of the same skill doesn't count: it doesn't carry the posting's word (fix
    round 1 of #367). But a short all-capitals alias counts as printed when the page prints its skill's name, or a row
    term holds the skill: "JS/TS" adds nothing beside "JavaScript/TypeScript" (fix round 2 of #367)."""
    if record.mentions(text, term):
        return True
    if skill is None or not short_caps(words):
        return False
    return record.mentions(text, skill["name"]) or any(holds(corpus, t, skill) for t in rows)


def styled(words: str, name: str) -> str:
    """The posting's words as the rows write terms: title case, an acronym or a mixed-case word kept, a small word lower

left out of the public code: the working candidate's own material
"""
    ours, out = name.split(), []
    for i, word in enumerate(words.split()):
        mine = ours[i] if i < len(ours) and ours[i].lower() == word.lower() else ""
        if any(c.isupper() for c in mine[1:]):
            out.append(mine)
        elif any(c.isupper() for c in word[1:]):
            out.append(word)
        elif i and word.lower() in SMALL:
            out.append(word.lower())
        else:
            out.append("/".join(part[:1].upper() + part[1:] for part in word.split("/")))
    return " ".join(out)


def version_term(corpus, skill: dict) -> str | None:
    """The term the five versions' rows print for the skill, or None."""
    for v in sorted(corpus.exemplars):
        for _, terms in corpus.exemplars[v]["skills"]:
            for term in terms:
                found = record.skill_years(term, corpus.ledger)
                if found is not None and found["name"] == skill["name"]:
                    return term
    return None


def words_for(corpus, skill: dict, words: str, name: str) -> str:
    """How an added skill prints: the posting's words when they are LONG characters or more or all capitals, styled as the
    rows write terms; else the versions' term for it ("K8s" prints as "Kubernetes"), else the alias itself styled ("git"
    prints as "Git", never "Git and GitLab"; fix round 2 of #367)."""
    if len(words) >= LONG or (words.isupper() and any(c.isalpha() for c in words)):
        return styled(words, name)
    return version_term(corpus, skill) or styled(words, name)


def posting_skills(corpus, posting: dict, reply: dict) -> list[dict]:
    """[{label, term, skill}]: each eligible skill the posting names whose term the page doesn't print, in the order the posting
    first names them, at most MAX_ADDED (§2.6)."""
    text, page = posting_text(posting), printed_text(corpus, reply)
    labels, never = corpus.skill_labels(), corpus.skill_never()
    found = []
    for skill in eligible(corpus.ledger):
        if skill["row"] not in labels or (use := first_use(text, skill)) is None:
            continue
        term = words_for(corpus, skill, use[1], use[2])
        rows = tuple(t for r in reply.get("skills") or [] for t in r["terms"])
        if prints(page, term, corpus=corpus, skill=skill, rows=rows, words=use[1]):
            continue
        if record.tech_name(term) in never or record.tech_name(skill["name"]) in never:
            continue
        found.append((use[0], {"label": skill["row"], "term": term, "skill": skill["name"]}))
    found.sort(key=lambda x: x[0])
    out, terms = [], set()
    for _, item in found:
        if item["term"].lower() not in terms:
            terms.add(item["term"].lower())
            out.append(item)
    return out[:MAX_ADDED]


def place(corpus, rows: list[dict], label: str) -> int:
    """Where a new row of `label` goes among the page's rows: before the first whose label the versions place after it."""
    order = label_order(corpus)
    rank = order.index(label) if label in order else len(order)
    for i, r in enumerate(rows):
        if r["label"] in order and order.index(r["label"]) > rank:
            return i
    return len(rows)


def add(corpus, reply: dict, posting: dict) -> list[dict]:
    """The posting's skills added to the reply's rows, in place: each at the end of its row, a row the page lacks placed
    as the versions place its label. What was added, [{label, term, skill}], in order (§2.6)."""
    added = posting_skills(corpus, posting, reply)
    for item in added:
        row = next((r for r in reply["skills"] if r["label"] == item["label"]), None)
        if row is None:
            row = {"label": item["label"], "terms": []}
            reply["skills"].insert(place(corpus, reply["skills"], item["label"]), row)
        row["terms"] = [*row["terms"], item["term"]]
    return added


def drop_last(reply: dict, added: list[dict]) -> dict | None:
    """The last added term taken off its row again, wherever it sits there, since the render may have reordered the row
    (`tailor_facts.settle_skills`); the row gone when that leaves it empty. The item, or None."""
    if not added:
        return None
    item = added.pop()
    for row in reply["skills"]:
        if row["label"] == item["label"] and item["term"] in row["terms"]:
            row["terms"] = [t for t in row["terms"] if t != item["term"]]
            if not row["terms"]:
                reply["skills"].remove(row)
            break
    return item


def allows(corpus, label: str, term: str) -> bool:
    """The closed set's extension (§2.6): a term that is the name or an alias of a skill listed at intermediate or above
    whose `row` is this row's label, and never one the closed set rules out."""
    found = record.skill_years(term, corpus.ledger)
    return (found is not None and found["level"] != "beginner" and found.get("row") == label
            and record.tech_name(term) not in corpus.skill_never())


def is_addition(corpus, posting: dict, label: str, term: str) -> bool:
    """Is this term one the additions give this row for this posting? A one-term row of one is no fault (§2.6)."""
    if not allows(corpus, label, term):
        return False
    skill = record.skill_years(term, corpus.ledger)
    return first_use(posting_text(posting), skill) is not None


def said(added: list[dict]) -> str:
    return f"{ADDED}: " + ", ".join(f"{a['term']} ({a['label']})" for a in added) + "."


def applied(added: list[dict]) -> list[dict]:
    """left out of the public code: the working candidate's own material"""
    return [{"what": said(added), "why": WHY, "said": said(added)}] if added else []
