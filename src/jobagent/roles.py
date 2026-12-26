"""
Role kinds and triage groups, read from a posting's title in Python with no model call. Implements
docs/architecture.md §2.4 (Role kinds and the triage order, issue 193).

Two labels per posting, both from fixed word lists, so the same title always lands in the same place:

- its triage group (ROLE_GROUPS), the order Triage all, a pile sent from Stats and the Nightly queue triages in;
- its kind (ROLE_KINDS), for the Stats view and for picking a pile.

The first row that matches decides; the last row of each table takes anything else. Words match as gate 1's field
table does: whole words, any case, also with a final s, a space matching any run of whitespace and the joining hyphens.

The triage order (TRIAGE_ORDER) puts the postings you added yourself first, whatever their kind (Robin, Nov 19), then
the groups in ROLE_GROUPS' order of triage: other, research, testing and QA, senior. Past yours, a company's postings run
one after another (issue 230), so its places are picked once its last one is triaged (db.pick_places, §2.5): the
companies with one posting in the set first, then those with several (issue 239), each part by the best place in the
order its companies' postings hold, then by their oldest posting.

Imports nothing from jobagent, so db can import it and the worker still loads no agent and no httpx.
"""

import json
import re
from collections import Counter

# The invisible characters stored text drops (ats.INVISIBLE, §2.3, §2.4), read out of a title before it is matched;
# a test holds the two equal. ats itself imports httpx, which the worker never loads.
INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")


def visible(text: str) -> str:
    """The text without its invisible characters, as ats.visible reads it."""
    return INVISIBLE.sub("", text)

# The §2.4 group table, in the order its rules are read: the first that matches decides. §10 checks it.
ROLE_GROUPS = {
    "senior": {"label": "Senior", "words": ("senior", "sr", "snr")},
    "qa": {"label": "Testing and QA", "words": ("QA", "QE", "quality", "test", "testing", "tester", "SDET")},
    "research": {"label": "Research", "words": ("research", "researcher", "scientist")},
    "other": {"label": "Other", "words": ()},
}

# The §2.4 kind table, in the order its rows are read: the first that matches decides. §10 checks it.
ROLE_KINDS = {
    "research": {"label": "Research", "words": ("research", "researcher", "scientist")},
    "ai": {"label": "AI and LLM", "words": ("AI", "LLM", "agent", "agentic", "GenAI", "generative", "applied AI",
                                            "machine learning", "ML", "inference", "model", "eval", "evals",
                                            "post training")},
    "quant": {"label": "Quant and trading", "words": ("quant", "quantitative", "trading", "trader", "HFT")},
    "qa": {"label": "Testing and QA", "words": ("QA", "QE", "quality", "test", "testing", "tester", "SDET")},
    "backend": {"label": "Backend", "words": ("backend", "back end", "API", "distributed", "server", "services")},
    "full_stack": {"label": "Full stack", "words": ("full stack", "fullstack")},
    "frontend": {"label": "Frontend", "words": ("frontend", "front end", "UI", "web", "design engineer")},
    "product": {"label": "Product engineering", "words": ("product engineer", "product")},
    "general": {"label": "Software, unqualified", "words": ("software engineer", "software developer", "engineer",
                                                             "developer", "SWE", "SDE")},
    "other": {"label": "Other", "words": ()},
}

# The order triage runs in (§2.4): what you added yourself first, whatever its kind, then each group in this order.
YOURS = "yours"
TRIAGE_ORDER = (YOURS, "other", "research", "qa", "senior")
ORDER_LABELS = {YOURS: "Added by you", **{g: spec["label"] for g, spec in ROLE_GROUPS.items()}}
MANUAL = "manual"                                    # posting.source for a posting you added (§1)


def _pattern(words) -> re.Pattern | None:
    """Whole words in any case, a final s allowed, a space matching any run of whitespace and the joining hyphens
    (§2.4, as the field table's terms match). None for no words."""
    if not words:
        return None
    body = (r"[\s\-‐‑–]+".join(map(re.escape, w.split())) for w in sorted(words, key=len, reverse=True))
    return re.compile(r"(?<!\w)(?i:" + "|".join(f"{b}s?" for b in body) + r")(?!\w)")


_GROUP_WORDS = {g: _pattern(spec["words"]) for g, spec in ROLE_GROUPS.items()}
_KIND_WORDS = {k: _pattern(spec["words"]) for k, spec in ROLE_KINDS.items()}


def _first(patterns: dict, title: str) -> str:
    text = visible(title or "")
    return next(key for key, pattern in patterns.items() if pattern is None or pattern.search(text))


def group_of(title: str | None) -> str:
    """The title's triage group (§2.4): the first row of ROLE_GROUPS whose words it names, else other."""
    return _first(_GROUP_WORDS, title)


def kind_of(title: str | None) -> str:
    """The title's kind (§2.4): the first row of ROLE_KINDS whose words it names, else other."""
    return _first(_KIND_WORDS, title)


def columns(title: str | None) -> dict:
    """The two posting columns the title sets (§1): {role_group, role_kind}."""
    return {"role_group": group_of(title), "role_kind": kind_of(title)}


def tier(source: str | None, role_group: str | None) -> str:
    """Where a posting stands in TRIAGE_ORDER (§2.4): yours when you added it, else its group (other for none)."""
    return YOURS if source == MANUAL else (role_group or "other")


def rank(source: str | None, role_group: str | None) -> int:
    """Its place in TRIAGE_ORDER, 0 first."""
    return TRIAGE_ORDER.index(tier(source, role_group))


def unsure(p: dict) -> bool:
    """Did Jev's title read leave this posting unsure (`title_read.unsure`, §2.4, Unsure titles; issue 1698)? Read from
    `title_read`, parsed or as the row stores it, or from a row's own `unsure` column where the query took that alone.
    Never one of his own (source manual, or kept_at set), whatever a read from before he brought it back says."""
    if p.get("source") == MANUAL or p.get("kept_at") is not None:
        return False
    if "unsure" in p:
        return p["unsure"] is not None
    read = p.get("title_read")
    return ((json.loads(read) if isinstance(read, str) else read) or {}).get("unsure") is not None


def in_order(postings: list[dict], *, newest: bool = False, best: bool = False) -> list[dict]:
    """Postings, each with source, role_group, company_id and id, in the order triage runs (§2.4, issues 230 and 239):
    yours first, oldest id first; then the rest grouped by company, a company's postings one after another by
    TRIAGE_ORDER, then oldest id first; the companies with one posting in the set first (yours count toward it), then
    those with two or more, and within each part by the best place in TRIAGE_ORDER their postings hold, then by their
    oldest posting. A posting with no company is a company of its own. With `newest`, as the night reads the poller's
    postings (issue 290, §2.1, Overnight), newest first wherever the order reads oldest first: by highest id, and the
    companies by their newest posting. With `best`, as the night's run and a company's room read them (issue 1028, §2.4,
    Spend per company), a company's postings newest first after TRIAGE_ORDER, its best first; the rest as it reads. The
    postings whose title Jev's read left unsure (`unsure`, issue 1698) come last, after every sure one, in this same
    order among themselves; a company's size counts all of its postings in the set, sure or not."""
    def company(p: dict) -> tuple:
        return ("company", p["company_id"]) if p.get("company_id") is not None else ("posting", p["id"])

    age = (lambda i: -i) if newest else (lambda i: i)
    size = Counter(company(p) for p in postings)
    yours = sorted((p for p in postings if p.get("source") == MANUAL), key=lambda p: age(p["id"]))
    companies: dict = {}                             # a company's unsure postings are a group of their own, run last
    for p in postings:
        if p.get("source") != MANUAL:
            companies.setdefault((unsure(p), company(p)), []).append(p)
    within = (lambda i: -i) if best else age
    groups = [sorted(g, key=lambda p: (rank(p.get("source"), p.get("role_group")), within(p["id"])))
              for g in companies.values()]
    groups.sort(key=lambda g: (unsure(g[0]), size[company(g[0])] > 1, rank(g[0].get("source"), g[0].get("role_group")),
                               min(age(p["id"]) for p in g)))
    return yours + [p for g in groups for p in g]
