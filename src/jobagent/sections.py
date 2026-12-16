"""
Requirement extraction's bookkeeping. Implements docs/architecture.md §2.6 ("Requirement extraction", build 7.5).

Code does bookkeeping only (Robin, Nov 7: "we are relying too much on code on things that are not deterministic or have
no finite space"): it splits a posting into numbered lines, builds items from the roles the model gave each line, checks
a quote word for word, accounts for every line and keeps item IDs. It never reads what a line means: which line is a
heading, an item or a lead-in, and whether an item is required or preferred, are the model's answers.

  lines        the posting's non-blank lines, numbered L1, L2, ..., a leading bullet marker stripped from `text`
  build        items from each line's final role and section: headings open and close sections, lead-ins gather the
               consecutive sub_item lines after them, item_multi lines wait for the quoted split
  complete     every qualification line placed in exactly one item, or named
  assign_ids   stable IDs: a kept item keeps its ID, a new one takes the next free one, nothing is renumbered
"""

import re

from jobagent.verify import review_score

MARKER = re.compile(r"^\s*(?:[-•*·▪●◦–—]|\d{1,2}[.)])\s+")   # a leading bullet or number, as the ATS's text keeps it
ROLES = ("heading_required", "heading_preferred", "heading_other", "item", "sub_item", "item_multi", "lead_in_each",
         "lead_in_one", "text", "unsure")
HEADING_SECTION = {"heading_required": "required", "heading_preferred": "preferred"}
QUALIFYING = ("item", "sub_item", "item_multi", "lead_in_each", "lead_in_one")   # a line that lands in an item
SECTIONS = ("required", "preferred")
ID = re.compile(r"^R(\d+)$")


def lines(jd: str) -> list[dict]:
    """The posting's non-blank lines, in order: {key: "L1", n, raw, text}, `text` without a leading bullet marker."""
    out = []
    for raw in (jd or "").splitlines():
        if raw.strip():
            out.append({"key": f"L{len(out) + 1}", "n": len(out) + 1, "raw": raw, "text": MARKER.sub("", raw).strip()})
    return out


def verbatim(quote: str, text: str) -> bool:
    """Is `quote` word for word in `text`, spacing, case and typographic marks aside (review_score.strict)?"""
    quote = review_score.strict(quote or "")
    return bool(quote) and quote in review_score.strict(text or "")


CLAUSE_END = re.compile(r";|(?<=[.!?])\s")


def same_clause(a: str, b: str, text: str) -> bool:
    """Do two quotes of `text` overlap or share a clause (clauses split at semicolons and sentence ends), read as
    `verbatim` reads them (the second fix round: a degree floor's quote must sit in its minimum's clause)? Quotes that
    overlap share the clause their common words sit in, so one test covers both."""
    s, qa, qb = (review_score.strict(x or "") for x in (text, a, b))
    ia, ib = s.find(qa), s.find(qb)
    if not qa or not qb or ia < 0 or ib < 0:
        return False
    cuts = [0] + [m.end() for m in CLAUSE_END.finditer(s)] + [len(s) + 1]
    clauses = lambda i, n: {k for k in range(len(cuts) - 1) if cuts[k] <= i + n - 1 and i < cuts[k + 1]}
    return bool(clauses(ia, len(qa)) & clauses(ib, len(qb)))


def section_of(line: dict, final: dict, base: str | None) -> tuple[str | None, list[str]]:
    """A qualification line's section: `base` (its heading's or its lead-in's) unless the line's votes gave the other
    section with a quote of its own words saying so, verified in the line; a line under no qualification heading takes
    its own answer. Returns (section, flags)."""
    own, quote = final.get("section"), final.get("section_quote") or ""
    if base is None:
        return (own, []) if own in SECTIONS else (None, ["no_section"])
    if own in SECTIONS and own != base:
        if verbatim(quote, line["text"]):
            return own, []
        return base, ["section_quote_unverified"]
    return base, []


def build(ls: list[dict], final: dict) -> list[dict]:
    """Items from each line's final answer ({key: {role, section, section_quote}}), in posting order (§2.6):
    - a heading_required or heading_preferred line opens a qualification section, heading_other closes it;
    - an item line is one item; an item_multi line is one placeholder (`multi`) the quoted split replaces;
    - lead_in_each gives one item per consecutive sub_item line after it, its text the sub-item's, `lead_in` the
      lead-in's; lead_in_one gives one item, the lead-in's line, its sub-items as `alternatives`;
    - a sub_item with no lead-in above it, and a lead-in with no sub_item after it, are items, flagged;
    - text and unsure lines are no item.
    Each item: {text, section, heading, lead_in, kind (item, each or one), alternatives, keys (the lines it places),
    flags, source}."""
    items: list[dict] = []
    heading = None                                   # (text, section) of the open qualification section
    i = 0
    while i < len(ls):
        line = ls[i]
        f = final.get(line["key"]) or {}
        role = f.get("role")
        if role in HEADING_SECTION:
            heading = (line["text"], HEADING_SECTION[role])
            i += 1
            continue
        if role == "heading_other":
            heading = None
            i += 1
            continue
        if role not in QUALIFYING:
            i += 1
            continue
        base = heading[1] if heading else None
        head = heading[0] if heading else None
        section, flags = section_of(line, f, base)
        if role in ("lead_in_each", "lead_in_one"):
            subs = []
            while i + 1 + len(subs) < len(ls) and (final.get(ls[i + 1 + len(subs)]["key"]) or {}).get("role") == "sub_item":
                subs.append(ls[i + 1 + len(subs)])
            if not subs:
                items.append(item(line["text"], section, head, None, "item", [], [line["key"]], flags + ["lead_in_without_sub_items"]))
            elif role == "lead_in_one":
                items.append(item(line["text"], section, head, None, "one", [s["text"] for s in subs],
                                  [line["key"]] + [s["key"] for s in subs], flags))
            else:
                for k, s in enumerate(subs):
                    sub_section, sub_flags = section_of(s, final.get(s["key"]) or {}, section)
                    items.append(item(s["text"], sub_section, head, line["text"], "each", [],
                                      ([line["key"]] if k == 0 else []) + [s["key"]], flags + sub_flags))
            i += 1 + len(subs)
            continue
        if role == "sub_item":
            flags = flags + ["sub_item_without_lead_in"]
        entry = item(line["text"], section, head, None, "item", [], [line["key"]], flags)
        if role == "item_multi":
            entry["multi"] = True
        items.append(entry)
        i += 1
    return items


def item(text, section, heading, lead_in, kind, alternatives, keys, flags) -> dict:
    return {"text": text, "section": section, "heading": heading, "lead_in": lead_in, "kind": kind,
            "alternatives": alternatives, "keys": keys, "flags": list(flags), "source": "line"}


def complete(ls: list[dict], final: dict, items: list[dict]) -> dict:
    """The bookkeeping check (§2.6): every line whose final role is a qualification role, under a qualification heading
    or stray, placed in exactly one item. Returns {missing: [keys], twice: [keys]}."""
    want = [line["key"] for line in ls if (final.get(line["key"]) or {}).get("role") in QUALIFYING]
    placed: dict = {}
    for it in items:
        for k in it.get("keys", []):
            placed[k] = placed.get(k, 0) + 1
    return {"missing": [k for k in want if not placed.get(k)], "twice": sorted(k for k, n in placed.items() if n > 1)}


def sentences(text: str) -> list[str]:
    """A line cut at each sentence end (. ; ! ?) followed by a space: what a quoted split must cover."""
    return [s.strip() for s in re.split(r"(?<=[.;!?])\s+", text or "") if s.strip()]


def covered(sentence: str, pieces: list[str]) -> bool:
    """Does any quoted piece lie inside the sentence, or the sentence inside a piece?"""
    s = review_score.strict(sentence)
    return any((p := review_score.strict(piece)) and (p in s or s in p) for piece in pieces)


def id_number(item_id: str | None) -> int | None:
    m = ID.match(item_id or "")
    return int(m[1]) if m else None


def assign_ids(items: list[dict], previous: list[dict], used: set = frozenset()) -> list[dict]:
    """left out of the public code: the working candidate's own material"""
    key = lambda it: (review_score.strict(it.get("text") or ""), review_score.strict(it.get("lead_in") or ""))
    old = {}
    for it in previous:
        if it.get("id") and key(it) not in old:
            old[key(it)] = it["id"]
    used = {n for it in previous if (n := id_number(it.get("id"))) is not None} | {n for x in used if (n := id_number(x)) is not None}
    taken: set = set()
    out = []
    nxt = max(used, default=0) + 1
    for it in items:
        kept = old.get(key(it))
        if kept and kept not in taken:
            out.append({**it, "id": kept})
            taken.add(kept)
        else:
            out.append({**it, "id": f"R{nxt}"})
            nxt += 1
    return out
