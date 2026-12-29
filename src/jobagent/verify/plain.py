"""
The plain sentences the console shows for a tailor job's layers. Implements
docs/architecture.md §2.6.

left out of the public code: the working candidate's own material
"""

import re

from jobagent.verify import clarity

OPENING_WORDS = 5                                    # a bullet named in a sentence: its first words (§6)
NEXT = "The next pass is told to fix it."
WARNING = "A warning only."
CUT = "cut a bullet or shorten the summary or a skills row"
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth"}
SECTIONS = {"summary": "the summary", "skills": "the skills rows", "phrases": "the claimed phrases",
            "variant": "the variant", "page": "the page", "latex": "the page's LaTeX source"}
APART = re.compile(r"(.+) and (.+) never print on one page: keep one")   # layer 0's founding rule (agents/tailor.py)
VERSION = re.compile(r"(\S+) is a version of (\S+), which the page already prints")   # layer 3's versions rule (§2.6)
PAGE_LINES = {"pubsAll": "the publications list", "eduLanternfishMSthesis": "the Education thesis line"}
ID = re.compile(r"summary\[(\d+)\]|(?<![\w-])([A-Z]{1,3}\d+[a-z]?)(?![\w-])")


def count(n: int, word: str, plural: str | None = None) -> str:
    """'1 line', '2 lines': a count with its noun in the right number."""
    return f"{n} {word if n == 1 else plural or word + 's'}"


def opening(text: str, n: int = OPENING_WORDS) -> str:
    """The first n words, with '...' when there are more."""
    words = (text or "").split()
    return " ".join(words[:n]) + ("..." if len(words) > n else "")


def alike(word: str) -> str:
    """A word as two excerpts are compared: case and punctuation set aside."""
    return re.sub(r"[^\w%+]", "", word.casefold())


def apart(a: str, b: str, n: int = OPENING_WORDS) -> tuple[str, str]:
    """Two bullets' excerpts: each one's first n words, or, when those would read the same, n words of each
    from their first difference, after '...', so a pair never reads as one bullet in place of itself (§6)."""
    first, second = (a or "").split(), (b or "").split()
    if [alike(w) for w in first[:n]] != [alike(w) for w in second[:n]] or a == b:
        return opening(a, n), opening(b, n)
    at = next((i for i, (x, y) in enumerate(zip(first, second)) if alike(x) != alike(y)), min(len(first), len(second)))

    def piece(words: list[str]) -> str:
        start = min(at, len(words) - 1)
        shown = " ".join(words[start:start + n])
        return "..." + (shown + "..." if len(words) > start + n else shown.rstrip("."))   # a text's end loses its full stop
    return piece(first), piece(second)


def capital(text: str) -> str:
    return text[:1].upper() + text[1:] if text and text[0] != "'" else text


def and_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def or_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]


ROLE_DATES = re.compile(r",\s*(?:[A-Z][a-z]{2} )?\d{4}\s*–.*$|,\s*\d{4}$")   # a role line's closing dates (§6)


PAGE_KEY = re.compile(r"[BSX]\d+")                   # a review's key for a printed bullet or summary sentence (review_inputs.keyed_items)


def page_keys(review: dict | None) -> dict[str, str]:
    """A review's keys for the page's bullets and summary sentences, each to its printed text: from its page view, the
    texts its deductions name, and its reply's bullet reads by their first words, the view's text first (§2.6, §6)."""
    review = review or {}
    view, computed = review.get("view") or {}, review.get("computed") or {}
    out: dict[str, str] = {}

    def learn(key, text):
        if key and text and PAGE_KEY.fullmatch(str(key)) and key not in out:
            out[key] = " ".join(str(text).split())
    for row in [*(view.get("bullets") or []), *(view.get("summary") or []), *(view.get("sentences") or [])]:
        learn(row.get("key"), row.get("text"))
    for d in [*(computed.get("deductions") or []), *((computed.get("readings") or {}).get("score", {}).get("deductions") or [])]:
        for t in d.get("targets") or []:
            if isinstance(t, dict):
                learn(t.get("key"), t.get("text"))
    for part in ("corrected", "reply"):
        for b in (review.get(part) or {}).get("bullets") or []:
            if isinstance(b, dict):
                learn(b.get("id"), b.get("start"))
    return out


class Names:
    """What an ID means to a reader: a bank bullet's printed text, a fact's text, a
    listed requirement's words, a skills row's label, a role's line, and a review's
    key for a printed bullet or summary sentence by its words (§6)."""

    def __init__(self, bullets: dict | None = None, facts: dict | None = None, requirements: dict | None = None,
                 skills: list | None = None, roles: dict | None = None, employers: list | None = None, page: dict | None = None):
        self.bullets, self.facts = dict(bullets or {}), dict(facts or {})
        self.requirements, self.skills, self.roles = dict(requirements or {}), list(skills or []), dict(roles or {})
        self.employers = sorted(employers or [], key=len, reverse=True)
        self.page = dict(page or {})

    def with_requirements(self, listed: list[dict]) -> "Names":
        """The same names, with a review's list as R1, R2 and so on (§2.6)."""
        return Names(self.bullets, self.facts, {q.get("id") or f"R{i}": q["text"].rstrip(". ") for i, q in enumerate(listed, 1)},
                     self.skills, self.roles, self.employers, self.page)

    def with_page(self, keys: dict[str, str]) -> "Names":
        """The same names, with a review's keys for the page's bullets and summary sentences (page_keys) (§6)."""
        return Names(self.bullets, self.facts, self.requirements, self.skills, self.roles, self.employers, {**self.page, **keys})

    def with_review(self, review: dict | None, listed: list[dict] | None = None) -> "Names":
        """The names a review's sentences need: its requirement list as R1 and so on, and its page keys (§2.6, §6)."""
        return (self.with_requirements(listed) if listed is not None else self).with_page(page_keys(review))

    def text(self, token: str) -> str | None:
        """A bullet's printed text, by its bank ID or a review's page key; None for neither."""
        return self.bullets.get(token) if token in self.bullets else self.page.get(token)

    def role(self, line: str | None) -> str:
        """A role by its title and employer only, "Senior Software Engineer, Northwind", without the
        location and dates its printed line carries; any other text as given (§6)."""
        first = (line or "").splitlines()[0] if line else ""
        for employer in self.employers:
            if f", {employer}" in first:
                return f"{first.split(f', {employer}')[0]}, {employer}"
        return ROLE_DATES.sub("", first)              # a Projects entry with no employer: its dates go too

    def bullet(self, bid: str) -> str:
        text = self.text(bid)
        return f"'{opening(text)}'" if text is not None else f"'{opening(bid)}'"

    def pair(self, a: str, b: str, n: int = OPENING_WORDS) -> tuple[str, str]:
        """Two bullets named together, each by its excerpt from apart(), quoted (§6)."""
        x, y = apart(self.text(a) or a, self.text(b) or b, n)
        return f"'{x}'", f"'{y}'"

    def where(self, where: str) -> str:
        """A failure's or a finding's place in words: a bullet's first words, a summary sentence,
        a skills row by its label, a role by its line, or a section by its name."""
        if where in self.bullets or where in self.page:
            return self.bullet(where)
        if m := re.fullmatch(r"summary\[(\d+)\]", where or ""):
            return f"the summary's {ORDINALS.get(int(m[1]), m[1] + 'th')} sentence"
        if where in SECTIONS:
            return SECTIONS[where]
        if where in self.roles:
            return self.role(self.roles[where])
        for row in self.skills:                      # a skills row by its label, never its whole text
            terms = ", ".join(row["terms"])
            if where in (row["label"], terms) or where.startswith(row["label"]) or (terms and terms in where):
                return f"the {row['label']} skills row"
        return f"'{opening(where, 8)}'"

    def replace(self, text: str, unknown_key: str | None = None) -> str:
        """Text with every ID it knows in words: a bullet's first words, by its bank ID or a review's page key, a
        fact's, a requirement's words, a summary sentence by its place. Two bullets in it whose first words would read the same
        are named by apart(). An ID it doesn't know stays as written, or, given `unknown_key`, a page key reads as it (§6)."""
        named = list(dict.fromkeys(m[2] for m in ID.finditer(text or "") if m[2] in self.bullets
                                   or (m[2] in self.page and m[2] not in self.requirements)))
        paired: dict[str, str] = {}
        for i, a in enumerate(named):
            for b in named[i + 1:]:
                x, y = self.pair(a, b)
                if (x, y) != (self.bullet(a), self.bullet(b)):
                    paired.setdefault(a, x)
                    paired.setdefault(b, y)

        def word(m):
            if m[1]:
                return self.where(m[0])
            token = m[2]
            if token in self.requirements:
                return f"'{self.requirements[token]}'"
            if token in self.bullets or token in self.page:
                return paired.get(token) or self.bullet(token)
            if token in self.facts:
                return f"the fact '{opening(self.facts[token])}'"
            if unknown_key and PAGE_KEY.fullmatch(token):   # a review's key nothing names: never shown (Robin, Nov 12)
                return unknown_key
            return token
        return ID.sub(word, text or "")


# ---------------------------------------------------------------- refusals


# Why the Scorecard has no Revise button, in place of it: the classic console's REVISE_REFUSED word for word (§5, §6;
# issue 407), and REFUSED_WORDS, every refusal of a Revise or a review, those and two more: never a code (Robin, Nov 12).
REVISE_REFUSED = {
    "revise_running": "a revise of this page is running",
    "revise_parked": "this page's revise job is parked; run it again",
    "tailor_pending": "this posting's tailor job is still to finish",
    "no_review": "this page has no review",
    "page_missing": "this page's files are gone",
    "no_reply_kept": "the tailor's reply behind this page wasn't kept",
    "facts_page": "this page was written from facts; tailor it again instead",
    "no_usable_fix": "no fix here can be acted on",
    "sent_application": "this page has been sent",
    "no_posting_text": "this posting has no text",
    "no_application": "this posting has no page",
    "half_swap": "a swap across headings was sent as one half; tick it again and send both",
    "review_outdated": "this page's review is from before the review read every bullet; run Review again first",
    "no_fix_ticked": "no fix is ticked and no change is written",
    "repeated_fix": "one fix was sent twice; open Revise again and send it once",
    "fixes_changed": "the review's fixes changed since Revise opened; open it again",
}
REVISE_UNKNOWN = "this page can't be revised right now"   # the console's line for a code it has no words for
REFUSED_WORDS = {
    **REVISE_REFUSED,
    "resume_changed": "the current page changed after the revise started; keep the current page or revise it again",
    "superseded": "the posting was tailored again or moved on after the revise started; keep the current page",
}


CODE = re.compile(r"[a-z][a-z_]*(?::.*)?", re.S)       # a refusal code, bare or with its detail after a colon


def refused_said(code: str) -> str | None:
    """A refusal code in words; None for a code it has no words for, which never shows raw; a refusal already worded as
    sentences (plan_refusal) as written (Robin, Nov 12)."""
    head = (code or "").partition(":")[0]
    if head in REFUSED_WORDS:
        return REFUSED_WORDS[head]
    return None if CODE.fullmatch(code or "") else code


JOB_STATES = {"needs_input": "parked in Needs you", "held": "held overnight", "waiting": "waiting for the night's batch"}   # a job's state as a refusal says it


def job_state(state: str) -> str:
    return JOB_STATES.get(state, state)


def refusal(lead: str, code: str) -> str:
    """A refusal as the console prints it: "<lead>: <why>." for a code, "<lead>. <sentence>" for a refusal already
    worded as sentences (plan_refusal), never a code or a number (Robin, Nov 12)."""
    said = (refused_said(code) or "").rstrip()
    if not said:                                     # a code with no words: the console's own fallback (Robin, Nov 12)
        return f"{lead} right now."
    return f"{lead}: {said.rstrip('.')}." if said[:1].islower() else f"{lead}. {said}"


# Why a job waits in Needs you, or why a pass stopped, by its reason code (§2.1, §2.6, §2.7): never the code itself.
REASONS = {
    "review_park": "The review parked this page: it scored under the park line.",
    "revise_waiting": "A revised page is waiting: compare the pages, then use it or keep the current one.",
    "tailor_passes": "No tailor pass got through every check, and no pass was left.",
    "token_ceiling": "It reached its token limit.",
    "max_tokens": "A model reply ran past its length limit.",
    "refusal": "The model declined to answer.",
    "review_cap": "The review reached its limit of calls.",
    "extract_cap": "Reading the posting's requirements reached its limit of calls.",
    "spend_cap": "It reached its spending limit.",
    "drafts_failed": "Some drafted answers still failed their checks after a rewrite.",
    "daily_cost_ceiling": "It reached the day's spending limit, so it waits for tomorrow.",
    "nightly_budget": "It waits for tonight's budget.",
    "connection_error": "The model couldn't be reached, so it waits to try again.",
    "not_on_board": "The link isn't a posting on the company's board.",
    "unsupported_url": "The link isn't on a job board the pipeline reads.",
    "unparseable": "The page couldn't be read as a posting.",
    "no_description": "The page gave no job description.",   # issue 1705
    "company_unnamed": "The career site doesn't say which company it is, and a link is never a company's name.",   # issue 1002
    "yc_stopped": "YC refused this server, so no YC page is read until the next poll.",   # issue 180, §2.3
    "yc_limited": "YC asked for a pause, so it waits to read YC again.",
    "yc_page_unread": "The job's YC page couldn't be read, so it wasn't triaged on an empty description.",
    "eightfold_details_unread": "The job's details couldn't be read from its career site, so it wasn't triaged on an"
                                " empty description.",   # issue 373
    "no_company": "No company matches this posting.",
    "no_form": "The posting's page has no application form.",
    "no_display": "Filled on the server before the live view existed. Dismiss this, then submit it again.",   # parked before #40 only
    "refused": "The filler refused to go on with this form.",
    "missing_profile_key": "Your profile is missing an answer this form needs.",
    "unresolved_field": "A form field needs your answer.",
    "needs_you": "A form field needs your answer.",
    "legal": "A legal question on the form needs your answer.",
    "no_option": "The form's menu doesn't offer the option your answer takes.",
    "several_options": "The form's menu offers more than one option your answer could take.",
    "captcha": "The page shows a challenge only you can solve.",
    "action_cap": "The fill reached its limit of actions.",
    "not_on_page": "A field the fill expected isn't on the page.",
    "readback": "The page didn't keep what the fill entered.",
    "failed": "It failed.",
    "crashed": "It was left running when the worker stopped.",
}
UNKNOWN_REASON = "It stopped and waits for you."


# How a link he added stands while its posting has no text (issue 1705, §5): db.link_reads builds `link_read` with these.
READING = "Reading the page"
LINK_FAILED = {
    "unanswered": "The site didn't answer, or its answer couldn't be read, on every try.",
    "crashed": "The read stopped partway each time it ran.",
    "cancelled": "You stopped the read.",
    "dismissed": "You dismissed the read.",
    "archived": "The read stopped when the posting was archived.",
    "lost": "The read ended without the page's text.",
}


def link_failed_said(job: dict | None) -> tuple[str, str]:
    """Why a saved link's page isn't read, (code, sentence), from its newest ingest_url job, None with none (issue 1705,
    §5): a parked job's own reason; one failed past its retries, unanswered or crashed; one stopped, dismissed or ended
    by the archive; and `lost` for no job, or one that ended with the page still unread."""
    result = (job or {}).get("result")
    result = result if isinstance(result, dict) else {}
    state = (job or {}).get("state")
    if state == "needs_input" and result.get("reason"):
        return result["reason"], reason_said(result["reason"])
    if state == "failed":
        code = "crashed" if (job.get("error") or "").startswith("crashed") else "unanswered"
    elif state == "dismissed":
        code = "archived" if result.get("archived") or result.get("reason") == "archived" else \
            "cancelled" if result.get("reason") == "cancelled" else "dismissed"
    else:
        code = "lost"
    return code, LINK_FAILED[code]


def reason_said(reason: str | None) -> str | None:
    """A reason code as its sentence, UNKNOWN_REASON for one it has no words for, None for none (Robin, Nov 12)."""
    return REASONS.get(reason, UNKNOWN_REASON) if reason else None


# Why tonight's jobs are put off, for the night's progress (llm.night_deferred, issue 1503): a group of jobs, where
# REASONS says one.
DEFERRED = {
    "nightly_budget": "What is left of the night's budget can't cover the next call.",
    "connection_error": "The model couldn't be reached.",
    "yc_limited": "YC asked for a pause in reading its pages.",
}
DEFERRED_HELD = ("Requests still to read hold the rest of the night's budget. Their answers free it, and the night goes on "
                 "as far as the budget allows.")


def deferred_said(reason: str, *, held: bool = False) -> str:
    """Why a night's jobs are put off, as a sentence; `held`, by the reserves of requests still out (issue 1014)."""
    return DEFERRED_HELD if held else DEFERRED.get(reason) or reason_said(reason)


STOPPED_ON_ERROR = "it stopped on an error; its log says why"


def stop_said(why: str | None) -> str:
    """Why a pass stopped, in words: a reason code's sentence, lowered after "stopped: "; anything else, an exception's
    message among them, "it stopped on an error; its log says why", as modalLayers says a job's error (Robin, Nov 12)."""
    if (why or "") in REASONS:
        said = REASONS[why]
        return said[0].lower() + said[1:]
    if CODE.fullmatch(why or ""):
        return "it stopped on a limit or an error the console has no words for"
    return STOPPED_ON_ERROR


# ---------------------------------------------------------------- the console's words (issue 407)
# The sentence beside each code the API sends, `<field>_said`, so the new console holds no word table (§6, Proof). Each
# table is the classic console's of the same name, word for word; tests/test_console_words_407.py runs the console's in
# node and fails on any code whose words differ. A code a table has no words for reads with its underscores as spaces,
# never as the raw code (spaced), unless the console has a line of its own for it, which Python keeps.

SPACED = re.compile(r"[a-z][a-z0-9_]*")              # a code; anything else, a model's flag among them, is already words


def spaced(code) -> str:
    """A code with no words: its underscores as spaces; text that is no code, a sentence, as it is."""
    text = "" if code is None else str(code)
    return text.replace("_", " ") if SPACED.fullmatch(text) else text


# A job's kind: a noun in a sentence, a title, a past tense for Updated's hover, and a count's two numbers (§6).
JOB_NAMES = {"poll_all": "poll", "discover_company": "company search", "ingest_url": "link fetch",
             "research_company": "company research", "check_open": "open check",
             "triage_posting": "triage", "check_evidence": "evidence check", "tailor_resume": "tailor",
             "review_resume": "review", "revise_resume": "revision", "tailor_answer": "form questions",
             "tailor_cover_letter": "cover letter", "fill_application": "form fill"}
JOB_TITLES = {"poll_all": "Poll", "discover_company": "Company search", "ingest_url": "Link fetch",
              "research_company": "Company research", "check_open": "Open check",
              "triage_posting": "Triage", "check_evidence": "Evidence check", "tailor_resume": "Tailor",
              "review_resume": "Review", "revise_resume": "Revise", "tailor_answer": "Form questions",
              "tailor_cover_letter": "Cover letter", "fill_application": "Form fill"}
JOB_TITLE_UNKNOWN = "A job"
# left out of the public code: the working candidate's own material
JOB_DOING = {"poll_all": "reading the boards", "discover_company": "running a company search", "ingest_url": "fetching a link",
             "research_company": "doing company research", "check_open": "checking which postings are open",
             "triage_posting": "triaging", "check_evidence": "checking the evidence", "tailor_resume": "tailoring",
             "review_resume": "reviewing", "revise_resume": "revising", "tailor_answer": "working on the form questions",
             "tailor_cover_letter": "writing the cover letter", "fill_application": "filling the form"}
JOB_WORDS = {"triage_posting": "triaged", "check_evidence": "evidence checked", "tailor_resume": "tailored",
             "review_resume": "reviewed", "revise_resume": "revised"}
ESTIMATE_NOUNS = {"triage_posting": ("triage", "triages"), "tailor_resume": ("tailor", "tailors"),
                  "review_resume": ("review", "reviews"), "revise_resume": ("revision", "revisions"),
                  "fill_application": ("form fill", "form fills"), "check_evidence": ("evidence check", "evidence checks"),
                  "tailor_answer": ("answer", "answers"), "tailor_cover_letter": ("cover letter", "cover letters"),
                  "review_fixes": ("fixes call", "fixes calls")}   # Ask for fixes' estimate (#153)
UNFINISHED = {"running": "running", "needs_input": "parked", "failed": "failed", "dismissed": "dismissed"}
ACTIVITY_WORDS = {"added": "added", "triaged": "triaged", "checked": "evidence checked", "applied": "applied"}


def job_name(kind) -> str:
    return JOB_NAMES.get(kind) or spaced(kind)


def job_title(kind) -> str:
    return JOB_TITLES.get(kind) or JOB_TITLE_UNKNOWN


def job_doing(kind) -> str:
    """What a worker running a job of this kind is doing (§6): "tailoring"."""
    return JOB_DOING.get(kind) or f"running a {job_name(kind)} job"


def job_word(kind) -> str:
    """A kind's past tense; a kind with none reads as its name (§6)."""
    return JOB_WORDS.get(kind) or job_name(kind)


def estimate_nouns(kind) -> tuple[str, str]:
    """A count of a kind's jobs: (one, many)."""
    return ESTIMATE_NOUNS.get(kind) or (job_name(kind), f"{job_name(kind)}s")


def kind_said(kind) -> dict:
    """A job's `kind_said` and `kind_title_said`, beside its kind (§5)."""
    return {"kind_said": job_name(kind), "kind_title_said": job_title(kind)}


def activity_said(activity, job_state=None, state=None) -> str | None:
    """A posting's last_activity in words, Updated's hover: a job's past tense, with "(parked)" and the like while it is
    unfinished; "state set to <state>" for a state change (§5, §6)."""
    if activity is None:
        return None
    if activity == "state":
        return f"state set to {state}"
    if activity in ACTIVITY_WORDS:
        return ACTIVITY_WORDS[activity]
    word, how = job_word(activity), UNFINISHED.get(job_state)
    return f"{word} ({how})" if how else word


# An untriaged posting's pending triage, by that job's state (§6).
PENDING_TRIAGE_LINES = {"queued": "Triage queued: it runs when the worker reaches it.",
                        "held": "Triage held in the backlog: it runs once the backlog is released.",
                        "running": "Being triaged now.",
                        "needs_input": "Triage parked: its card is in Needs you.",
                        "waiting": "Being triaged: it waits for the night's batch."}


def pending_triage_said(pending) -> str | None:
    return None if not pending else PENDING_TRIAGE_LINES.get(pending) or f"Triage {spaced(pending)}."


# Where the fit lost points, as score_account gives it (§5, §6): a loss's or a part's reason, some worded from the row.
LOSS_WORDS = {"partial": lambda row: "partial", "missing": lambda row: "missing",
              "met": lambda row: "met, but not every part is",
              "lowered": lambda row: f"the check lowered it from {row.get('status')} to {row.get('to')}",
              "never_claimed": lambda row: "counted as missing: never claimed (tool calling, function calling or MCP)",
              "no_citation": lambda row: "counted as missing: it cites no evidence",
              "no_evidence": lambda row: "counted as missing: the cited evidence didn't check out",
              "unverified": lambda row: "counted as missing: the quote isn't in the posting",
              "not_in_item": lambda row: "counted as missing: its quote isn't in its item"}
DEDUCTION_WORDS = {"above target": "above your target level"}   # below target costs nothing (v3.1)
JOIN_WORDS = {"and": "all of", "or": "any of"}                  # a requirement item's join of its parts


def loss_said(row: dict) -> str:
    words = LOSS_WORDS.get(row.get("reason"))
    return words(row) if words else spaced(row.get("reason"))


def deduction_said(reason) -> str:
    return DEDUCTION_WORDS.get(reason) or spaced(reason)


def join_said(join) -> str:
    return JOIN_WORDS.get(join or "and") or spaced(join)


def account_said(account: dict | None) -> dict | None:
    """score_account with `reason_said` beside each loss's, part's and deduction's reason; the account itself unchanged."""
    if not isinstance(account, dict):
        return account
    def loss(row):
        return {**row, "reason_said": loss_said(row),
                **({"parts": [{**x, "reason_said": loss_said(x)} for x in row["parts"]]} if row.get("parts") else {})}
    return {**account, "losses": [loss(r) for r in account.get("losses") or []],
            "deductions": [{**d, "reason_said": deduction_said(d.get("reason"))} for d in account.get("deductions") or []]}


# Why an evidence check didn't land (§5's unchecked_because); moved_on says what happened, from the posting's state.
UNCHECKED_BECAUSE = {"old_reply": "old-format reply, re-triage it to check",
                     "no_rows": "the reply lists no requirements", "nothing_to_check": "Nothing to check",
                     "off": "Check off", "failed": "the check failed twice",
                     "dismissed": "you dismissed the check", "moved_on": "it was {state} before its check ran"}
MOVED_ON = {"rejected": "you skipped it before its check ran", "applied": "you applied before its check ran",
            "expired": "it expired before its check ran"}


def unchecked_said(because, state=None) -> str | None:
    if not because:
        return None
    if because == "moved_on" and state in MOVED_ON:
        return MOVED_ON[state]
    return (UNCHECKED_BECAUSE.get(because) or spaced(because)).replace("{state}", str(state))


# Python's own flags (§2.4) as short labels; the model's flags are already sentences, and stay as they are.
FLAG_LABELS = {
    "verdict_score_mismatch": "verdict and fit disagree",
    "requirement_unverified": "a scored requirement's quote is not in the posting",
    "met_without_evidence": "a met or partial requirement has no usable evidence",
    "no_scored_requirements": "no requirement counts toward the score",
    "eligibility_to_check": "a required eligibility requirement is not met",
    "check_incomplete": "the evidence check left a row it was asked about unruled",
    "export_risk_possible": "the model reads possible export control",
    "export_risk_likely": "the model reads likely export control",
    "export_quote_unverified": "the export quote is not in the posting",
    "check_lowered_verdict": "the evidence check lowered the verdict after you queued it",
}
YEARS_FLAG = re.compile(r"yoe_above_(\d+)")


def flag_said(flag) -> str:
    years = YEARS_FLAG.fullmatch(str(flag or ""))
    return f"asks for {years[1]}+ years" if years else FLAG_LABELS.get(flag) or spaced(flag)


def flags_said(flags) -> list[str]:
    return [flag_said(f) for f in flags or []]


# The morning calls and the drop reasons in his words, keyed by db.MORNING_CALLS and db.DROP_REASONS (§1, §5).
CALL_LABELS = {"as_is": "Sent as is", "review_fix": "Sent after Revise with the review's fixes",
               "own_change": "Sent after my own changes, no review fix", "dropped": "Dropped"}
DROP_LABELS = {"role": "The role, on a closer read", "page": "The page isn't good enough", "closed": "The posting closed",
               "other": "Something else"}


def call_said(call) -> str | None:
    return None if call is None else CALL_LABELS.get(call) or spaced(call)


def drop_said(reason) -> str | None:
    return None if reason is None else DROP_LABELS.get(reason) or spaced(reason)


# Where the form questions were read from, before the time they were read (§2.6, §6).
FORM_FROM = {"greenhouse": "Read from Greenhouse", "ashby": "Read from Ashby", "page": "Read from its page",
             "pasted": "From your pasted questions,"}
FORM_FROM_UNKNOWN = "Read"


def form_from_said(source) -> str | None:
    """None for a form not read, which has no time to say it beside."""
    return None if source in (None, "not_read") else FORM_FROM.get(source) or FORM_FROM_UNKNOWN


# The live view (§2.7): what the panel says before the page shows, and how a submit ended with nothing sent.
LIVE_VIEW_SAYS = {"queued": "Waiting for the worker to finish its current job.", "filling": "Filling the form on the server."}
LIVE_VIEW_UNSEEN = {"cancelled": "Submit cancelled: it never started.",
                    "closed": "Ended before the form was shown. Nothing was sent."}


def live_state_said(state) -> str | None:
    """None for live, which shows the page, and ended, which the reason words."""
    return LIVE_VIEW_SAYS.get(state)


def live_reason_said(reason) -> str | None:
    """None for an end that could have sent something: the console asks whether it went through instead."""
    return LIVE_VIEW_UNSEEN.get(reason)


# What Add says about a link it can't read alone (§5, §6); a posting's link has its own line, with its board's name.
CHECK_LINES = {
    "board": "That's a company's job board, not one posting. Use Add company to follow it.",
    "linkedin": "LinkedIn can't be read. Paste the job description too, or use the company's link behind Apply.",
    "other": "This site can't be read. Paste the job description too.",
    "invalid": "A link starts with http:// or https://.",
}


def check_said(kind) -> str | None:
    return CHECK_LINES.get(kind)


# A posting Add found whose triage was already pending, by that job's state (§6).
WAITING_LINES = {"queued": "Already in line. It has moved to the front.",
                 "running": "Already being triaged.",
                 "needs_input": "Already parked in Needs you. It runs first once answered.",
                 "waiting": "Already being triaged: it waits for the night's batch."}


def waiting_said(pending) -> str | None:
    return None if not pending else WAITING_LINES.get(pending) or spaced(pending)


# A place a rule refused, a short tag and a sentence; the API keeps the rule's key (§2.5, §6).
PLACE_NOTES = {
    "max_applications_per_company": ("company limit",
        "This company is at its limit of applications; you selected this posting, so it still shows."),
    "second_must_differ_by_variant": ("same variant",
        "This company already has an application with this variant, and a second must use a different one; you selected this posting, so it still shows."),
}
PLACE_UNKNOWN = ("company rule", "A company rule leaves this posting no place; you selected this posting, so it still shows.")


def place_said(key) -> dict | None:
    if not key:
        return None
    tag, sentence = PLACE_NOTES.get(key) or PLACE_UNKNOWN
    return {"tag": tag, "sentence": sentence}


def revise_refused_said(code) -> str | None:
    """Why no Revise can run, in place of its button; None when one can."""
    return None if not code else REFUSED_WORDS.get(code) or REVISE_UNKNOWN


# ---------------------------------------------------------------- Tonight (issue 409)
# The words of GET /api/tonight (§5): each thing that stopped and waits for him, last night in one line, and each lane's
# worker in one line. Words on read, never stored.

# What stopped, one code each, which picks the card's title (docs/console/plan/DESIGN.md §4.1, Needs you).
NEED_STOPS = ("answers", "went_through", "revised_page", "review_held", "stopped", "fill_stopped", "link_unread")
NOTHING_TO_TYPE = ("readback", "not_on_page", "captcha")   # a fill's stops that ask him nothing (the console's NOTHING_TO_TYPE)
WENT_SAID = "Its submit ended with no confirmation, so it isn't marked sent."
LINK_UNREAD = "A link you added could not be read"


def need_stop(kind, result) -> str:
    """Which of NEED_STOPS a parked job is, from its kind and its result: a link that couldn't be read, a revised page
    waiting, a page the review held, a fill that asks him for answers (a field, and not a stop that asks nothing), a fill
    that stopped otherwise, or any other job that stopped."""
    result = result if isinstance(result, dict) else {}
    reason = result.get("reason")
    if kind == "ingest_url":
        return "link_unread"
    if reason == "revise_waiting":
        return "revised_page"
    if reason == "review_park":
        return "review_held"
    if kind == "fill_application":
        return "answers" if result.get("field") and reason not in NOTHING_TO_TYPE else "fill_stopped"
    return "stopped"


def answers_wanted(result) -> int:
    """How many answers a fill's card asks for: its fields that need him, else the one field it names."""
    detail = (result or {}).get("detail") if isinstance(result, dict) else None
    fields = detail.get("fields") if isinstance(detail, dict) else None
    return len(fields) if isinstance(fields, list) and fields else 1


def need_title_said(stop: str, company, kind, answers: int = 1) -> str:
    """left out of the public code: the working candidate's own material"""
    what = {"answers": f"the form needs {count(answers, 'answer')} from you", "went_through": "did it go through?",
            "revised_page": "a revised page is waiting", "review_held": "the review held this page",
            "fill_stopped": "the form fill stopped"}.get(stop) or f"the {job_name(kind)} stopped"
    if stop == "link_unread":
        return LINK_UNREAD
    return f"{company}: {what}" if company else capital(what)


def duration_said(seconds) -> str:
    """A span in words, as the morning report says an age: "under a minute", "12 minutes", "3 hours", "2 days"."""
    minutes = max(0, int(seconds or 0) // 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return count(minutes, "minute")
    return count(minutes // 60, "hour") if minutes < 48 * 60 else count(minutes // (24 * 60), "day")


def worker_said(name: str) -> str:
    """A worker by its name (§2.1, Lanes): "Main lane", "Fetch lane", and "Worker 2" for the triage lane's second slot,
    which makes pages too (issue 2084)."""
    if name.startswith("triage-"):
        return f"Worker {name.partition('-')[2]}"
    return f"{capital(name)} lane"


def working_said(name: str, lane: dict, idle_seconds) -> str:
    """left out of the public code: the working candidate's own material"""
    label, n = worker_said(name), lane.get("claimable") or 0
    if lane["state"] == "stopped":
        return f"{label}: stopped, with {count(n, 'job')} waiting. Its log says why."
    if lane["state"] == "paused":
        head = "paused, waiting out connection errors"
    elif lane.get("running"):
        head = "; ".join(job_doing(j["kind"]) + (f" for {j['company']}" if j.get("company") else "")
                         + f", {duration_said(j.get('seconds'))} so far" for j in lane["running"])
    else:
        head = f"idle for {duration_said(idle_seconds)}" if idle_seconds is not None else "idle"
    more = "more " if lane.get("running") else ""
    return f"{label}: {head}; " + (f"{n} {more}could run now." if n else "nothing to run.")


# Last night in one line, from Activity's night (llm.night), as the runner's morning report words it (issue 154, 323).
NO_NIGHT_BUDGET = "No nightly budget is set, so nothing ran overnight."


def night_did(night: dict) -> str:
    """What a night did, the morning report's words: its triages by verdict, pages, reviews, drafts and failures."""
    t = night["triaged"]
    verdicts = ", ".join(f"{t[v]} {v}" for v in ("apply", "consider", "skip", "blocked") if t.get(v) or v != "blocked")
    return (f"{count(sum(t.values()), 'posting')} triaged ({verdicts}); {count(night['tailored'], 'page')} tailored "
            f"and {night['reviewed']} reviewed; form questions drafted for {count(night.get('drafted', 0), 'posting')}; "
            f"{count(night['failed'], 'job')} failed.")


def nothing_ran(night: dict) -> str:
    """Why a night ran nothing, the morning report's words (issue 323)."""
    if not night.get("queued") and night.get("on"):
        return ("Nothing ran last night: its run was never queued, so the Nightly switch went on after its window "
                "or the main worker wasn't running.")
    if not night.get("queued"):
        return "Nothing ran last night: the Nightly switch was off."
    poller = night.get("poller") or 0
    if poller and not night.get("night_poller"):
        return (f"Nothing ran last night: none of your postings was waiting, and the poller's {count(poller, 'new posting')} "
                f"{'waits' if poller == 1 else 'wait'} for night_poller, which was off. Turn it on in Settings.")
    if poller:
        return (f"Nothing ran last night, though the poller's {count(poller, 'new posting')} "
                f"{'was' if poller == 1 else 'were'} waiting.")
    return "Nothing ran last night: no posting was waiting, yours or the poller's."


def company_night_said(c: dict) -> str:
    """left out of the public code: the working candidate's own material"""
    parts = [f"{c['triaged']} triaged"] if c.get("triaged") else []
    if c.get("waiting"):
        parts.append(f"{c['waiting']} {'waits' if c['waiting'] == 1 else 'wait'} for a later night")
    if c.get("archived_full"):
        parts.append(f"{c['archived_full']} archived as the company is full")
    return f"{c.get('company') or 'Company ' + str(c.get('company_id'))}: {', '.join(parts) or 'nothing triaged'}."


def unsure_words(waiting: dict) -> str:
    """The unsure postings waiting for a triage and the oldest's age (db.unsure_waiting; §2.4, Unsure titles; issue
    1716): "12 unsure postings are waiting; the oldest has waited 6 days"."""
    n, days = waiting["count"], waiting["oldest_days"]
    aged = count(days, "day") if days else "less than a day"
    return f"{count(n, 'unsure posting')} {'is' if n == 1 else 'are'} waiting; the oldest has waited {aged}"


def unsure_said(waiting: dict) -> str | None:
    """unsure_words as a sentence, for the morning report beside the night's counts and the Stats view; None with none."""
    return f"{unsure_words(waiting)}." if waiting["count"] else None


def fields_day_said(day: dict | None) -> str | None:
    """Yesterday's form fields in one sentence, with the day's file, for the morning report (field_measure.day; §2.7, the
    measurement; issue 1793): where Jev and the word patterns differed, or under `decide` what Jev left to him. None with
    none."""
    if not day:
        return None
    n, m = count(day["fields"], "field"), count(day["forms"], "form")
    said = (f"Jev left {n} to you on {m} yesterday" if day["mode"] == "decide" else
            f"Jev and the word patterns differed on {n} of {m} yesterday")
    return f"{said}: {day['file']}"


def night_said(night: dict, now: str) -> str:
    """The latest night in one line (§5, GET /api/tonight's headline): with no budget, that none runs; while its window
    is open, what it has done so far; after it, what it did and what it spent, or why it ran nothing. `now` and the
    night's times are §1's timestamps, so they compare as text."""
    if night.get("budget") is None:
        return NO_NIGHT_BUDGET
    t = night["triaged"]
    ran = (sum(t.values()) or night["tailored"] or night["reviewed"] or night.get("drafted") or night["failed"]
           or night["parked"] or night.get("last_finished"))
    spent = f"${night['spent']:.2f} of ${night['budget']:.2f} spent."
    if night.get("ends") and now < night["ends"]:
        return f"Tonight so far: {night_did(night)} {spent}" if ran else "Tonight's run is under way: nothing has finished yet."
    return f"Last night: {night_did(night)} {spent}" if ran else nothing_ran(night)


# ---------------------------------------------------------------- what to do (issue 410)
# `next` on every stop in Needs you and every alarm (§5, GET /api/tonight; §6, Proof: what a stop and an alarm offer):
# `said`, what to do in a sentence, and `actions`, only what a route can do, each {label, method, path, body, paid,
# kind}, a paid one with its job's kind; or a page of the new console, {label, page}, one of its links
# (docs/console/plan/DESIGN.md §3). No action exists that no route serves: nothing reruns a failed job, and nothing
# fixes a board's slug in place. Words on read, never stored.

SETTINGS_PAGE = "#/settings"
ACTIVITY_PAGE = "#/activity"


def route_action(label: str, method: str, path: str, body: dict | None = None, kind: str | None = None) -> dict:
    """A button a route does: `kind`, the job it starts or runs again, makes it paid when that kind calls a model."""
    from jobagent import db                          # db imports this module: its names are read at call time
    paid = kind in db.PAID_KINDS
    return {"label": label, "method": method, "path": path, "body": body, "paid": paid, "kind": kind if paid else None}


def page_action(label: str, page: str) -> dict:
    """A link to a page of the new console (§6, Proof), never a route."""
    return {"label": label, "page": page}


def workspace(application_id, tab: str, posting_id=None) -> str:
    """The workspace's tab for an application (#/page/:applicationId/:tab), else the posting's drawer, else Activity."""
    if application_id is not None:
        return f"#/page/{application_id}/{tab}"
    return f"#/postings/{posting_id}" if posting_id is not None else ACTIVITY_PAGE


# What to do for a stop, by its reason code, where the code says more than its stop's own line (NEXT_STOP_SAID).
NEXT_SAID = {
    "tailor_passes": "Run it again, or open its details first to see which check each pass failed.",
    "token_ceiling": "Run it again, or raise its token limit in Settings first.",
    "max_tokens": "Run it again: a reply that ran long often fits on the next run.",
    "spend_cap": "Run it again, or raise its spending limit in Settings first.",
    "drafts_failed": "Read the drafts on the Form tab, then run it again or dismiss it.",
    "daily_cost_ceiling": "Wait for the day's reset, or raise the day's limit in Settings, then run it again.",
    "nightly_budget": "Run it now, or leave it for tonight's run.",
    "connection_error": "Run it again once the model can be reached; it waits and tries on its own too.",
    "not_on_board": "Check that the link is the posting's own page on its board, then add it again.",
    "unsupported_url": "Add the posting's page on a job board the pipeline reads, or paste its text.",
    "unparseable": "Check that the link opens the posting, then add it again, or paste its text.",
    "no_description": "Paste its description, or run it again if the page shows one now.",
    "company_unnamed": "Answer with the company's name, and the link is read again.",
    "yc_stopped": "Run it again after the next poll, when YC is tried again.",
    "yc_limited": "Run it again after YC's pause.",
    "yc_page_unread": "Run it again later, or dismiss it.",
    "eightfold_details_unread": "Run it again later, or dismiss it.",
    "no_company": "Add the company with its careers link, then run it again.",
    "no_form": "Set the form's link on the Form tab, then run it again, or apply by hand.",
    "no_display": "Dismiss this, then submit it again.",
    "refused": "See the form, then run it again or dismiss it.",
    "action_cap": "Run it again, or submit it yourself.",
    "crashed": "Run it again: it stopped only because the worker did.",
    # the fill's stops that ask him nothing, the classic console's NOTHING_TO_TYPE words (§6)
    "readback": ("The page didn't keep what the fill entered; run it again, and if it stops here again, attach or fix "
                 "it in the window yourself."),
    "not_on_page": "A field the fill expected isn't on the page; run it again once the form loads as it should.",
    "captcha": "The page shows a challenge the filler never solves; run it again later, or submit it yourself.",
}
READBACK_SERVER = ("The page didn't keep what the fill entered. Run it again; if it stops here again, send it yourself "
                   "and record it.")                 # no window on the server (#72)
TAILOR_AGAIN_SAID = "Tailor it again: a new page from today's bank is the way past this."
NEXT_STOP_SAID = {
    "answers": "Answer the questions here; the fill runs again with your answers.",
    "went_through": "Say whether it went through: it is marked sent only when you say so.",
    "revised_page": "Compare the pages, then use the revised page or keep the current one.",
    "review_held": "Open the review, then accept the page anyway or run the tailor again.",
    "fill_stopped": "Run it again, or dismiss it.",
    "link_unread": "Check that the link opens the posting, then add it again, or dismiss this.",
    "stopped": "Run it again, or open its details first; dismiss it if another run isn't worth it.",
}


def next_said(stop: str, reason=None, *, screen=None, way_out: bool = False) -> str:
    """What to do for a stop, in a sentence: its reason's line where it has one (a fill's readback on the server, which
    has no window, its own), Tailor again's when that is the way out, else its stop's."""
    if stop in ("answers", "went_through", "revised_page", "review_held"):
        return NEXT_STOP_SAID[stop]
    if stop == "stopped" and way_out:
        return TAILOR_AGAIN_SAID
    if reason == "readback" and screen is False:
        return READBACK_SERVER
    if stop in ("stopped", "fill_stopped", "link_unread") and reason in NEXT_SAID:
        return NEXT_SAID[reason]
    return NEXT_STOP_SAID.get(stop) or NEXT_STOP_SAID["stopped"]


def answer_body(result: dict) -> dict:
    """Answer's body: the field it names and every field it lists, by the names the route takes (jobs.listed_fields),
    each still to answer."""
    detail = result.get("detail") if isinstance(result.get("detail"), dict) else {}
    fields = detail.get("fields") if isinstance(detail.get("fields"), list) else []
    named = [result.get("field"), *(f.get("name") for f in fields if isinstance(f, dict))]
    return {"answers": {n: "" for n in named if isinstance(n, str) and n}}


def need_next(stop: str, *, kind=None, result=None, job_id=None, application_id=None, posting_id=None, url=None,
              screen=None, retried=None) -> dict:
    """`next` for one thing in Needs you (§5, GET /api/tonight's `needs`, GET /api/jobs' parked jobs): {said, actions,
    retried}, its buttons in §6's order, each only where a route can do it. `retried`, {of, passed}, is the job log's
    for a stop of its kind and reason that ran again before (db.retried), else None."""
    result = result if isinstance(result, dict) else {}
    reason = result.get("reason")
    jobs_path = f"/api/jobs/{job_id}"
    dismiss = route_action("Dismiss", "POST", f"{jobs_path}/dismiss")
    run_again = route_action("Run again", "POST", f"{jobs_path}/answer", {}, kind)
    form = [page_action("See the form", workspace(application_id, "form"))] if application_id is not None else []
    way_out = stop == "stopped" and result.get("way_out") == "tailor_again" and posting_id is not None
    if stop == "answers":
        actions = [route_action("Answer", "POST", f"{jobs_path}/answer", answer_body(result), kind), *form, dismiss]
    elif stop == "went_through":
        path = f"/api/applications/{application_id}/submitted"
        actions = [route_action("It was sent", "POST", path, {"sent": True}),
                   route_action("It wasn't", "POST", path, {"sent": False})]
    elif stop == "revised_page":
        actions = [page_action("Compare the pages", workspace(application_id, "compare", posting_id)),
                   route_action("Use the revised page", "POST", f"{jobs_path}/use-revised"),
                   route_action("Keep the current one", "POST", f"{jobs_path}/keep-current")]
    elif stop == "review_held":
        actions = [page_action("Open the review", workspace(application_id, "review", posting_id)),
                   route_action("Accept anyway", "POST", f"{jobs_path}/accept"), run_again]
    elif stop == "fill_stopped":
        actions = [run_again, dismiss]
    elif stop == "link_unread":
        again = ([route_action("Add it again", "POST", "/api/ingest", {"url": url}, "triage_posting")]   # a new link's
                 if isinstance(url, str) and url else [])                     # add chains its triage (issue 623)
        actions = [*again, dismiss]
    else:                                            # a tailor, review, triage or fetch that stopped
        first = (route_action("Tailor again", "POST", "/api/tailor", {"posting_id": posting_id}, "tailor_resume")
                 if way_out else run_again)
        details = page_action("Details", workspace(application_id, "history", posting_id))
        actions = [first, details, dismiss]
    return {"said": next_said(stop, reason, screen=screen, way_out=way_out), "actions": actions,
            "retried": retried if stop == "stopped" else None}


# What to do for each alarm kind (db.alarms, and the API's ui_build_missing), and its button where a route has one.
ALARM_SAID = {
    "empty_board": "Check the company's careers page, then add the company again with its link.",
    "stale_poll": "Start the worker on the server.",
    "seed_error": "Fix the line in data/companies.txt.",
    "needs_review": "Paste each company's careers link.",
    "failed_jobs": "Tonight's run tries again; a third failure shows in Needs you.",
    "daily_ceiling": "Wait for the reset, or raise the limit.",
    "poller_paused": "Turn the nightly poll on.",
    "yc_stopped": "Nothing to do: it is tried again at the next poll.",
    "open_unknown": "Open each posting's link; archive the ones that are closed. Applied ones are never listed here.",   # issues 1278, 1347
    "unsure_waiting": "Raise jev_unsure_per_night in Settings, or archive the ones you don't want.",   # issue 1716
    "connection_errors": "The server can't reach the model's API; the jobs wait and try again on their own.",
    "backup_failed": "Read its journal, fix what it names, then run it again: `systemctl --user start jobagent-backup`.",
    "ui_build_missing": "Nothing to do: the runner builds it on the next update.",
    "wrong_note": "Fix what your note names, then clear the note.",   # with no item; alarm_next names its place (issue 454)
}
ALARM_UNKNOWN = "Read what happened, then check the server's logs."
BACKUP_AGAIN = "then run it again: `systemctl --user start jobagent-backup`."
BACKUP_SAID = {   # backup_failed's reasons that say what to do (issue 942; docs/server.md, Backup and restore)
    "Drive is full": f"Free space on Google Drive, {BACKUP_AGAIN}",
    "no Drive connection": f"Connect Drive as docs/server.md, Backup and restore, says, {BACKUP_AGAIN}",
    "Drive's sign-in expired": f"Reconnect Drive (`rclone config reconnect drive:`), {BACKUP_AGAIN}",
}


def alarm_next(kind: str, data) -> dict:
    """`next` for one alarm (§5, GET /api/alarms and GET /api/tonight's `watch`): {said, actions, retried}, Add company
    for each company it names that has no working board, Open Settings for a limit or the poller's switch, and no button
    where no route can do it."""
    data = data if isinstance(data, dict) else {}
    actions: list[dict] = []
    if kind == "empty_board" and isinstance(data.get("name"), str):
        actions = [route_action("Add company", "POST", "/api/companies", {"name": data["name"]})]
    elif kind == "needs_review":
        actions = [route_action("Add company", "POST", "/api/companies", {"name": c["name"]})
                   for c in data.get("companies") or [] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    elif kind in ("daily_ceiling", "poller_paused", "unsure_waiting"):
        actions = [page_action("Open Settings", SETTINGS_PAGE)]
    elif kind == "wrong_note" and type(data.get("note_id")) is int:   # a "This is wrong" note: Clear it (issue 454)
        from jobagent import db
        actions = [route_action(db.NOTE_CLEAR, "POST", f"/api/you/notes/{data['note_id']}/clear", {})]
    said = ALARM_SAID.get(kind, ALARM_UNKNOWN)
    if kind == "wrong_note" and isinstance(data.get("item"), str):
        from jobagent import db
        said = f"Fix it in {db.note_place(data['item'])}, then clear the note."
    if kind == "backup_failed" and data.get("reason") in BACKUP_SAID:   # by the journal's reason (issue 942)
        said = BACKUP_SAID[data["reason"]]
    if kind == "seed_error" and data.get("line") is not None:
        said = f"Fix line {data['line']} in data/companies.txt."
    return {"said": said, "actions": actions, "retried": None}


# ---------------------------------------------------------------- notifications (issue 456)
# The two sentences of each notification GET /api/notifications derives (§5; §6, Proof: notifications; the plan's §4.14):
# its title and its one line of detail, and where it opens. Words on read, never stored.

NOTIFICATION_KINDS = ("needs_you",)                # only what needs him (issue 1084); the rest stays on Activity
TONIGHT_PAGE = "#/tonight"                           # Watch, where an alarm stands (docs/console/plan/DESIGN.md §3)
YOU_PAGE = "#/you"
# The workspace's tab a parked job opens on, by its stop (need_stop); any other stop opens its history.
STOP_TABS = {"answers": "form", "fill_stopped": "form", "went_through": "form", "revised_page": "compare",
             "review_held": "review"}
ALARM_PAGES = {"daily_ceiling": SETTINGS_PAGE, "poller_paused": SETTINGS_PAGE, "unsure_waiting": SETTINGS_PAGE,
               "wrong_note": YOU_PAGE}
FILLED_WHAT = "the form is filled and waits for Submit"
FILLED_SAID = "Check what it filled, then submit it."


def money(dollars) -> str:
    return f"${dollars or 0:.2f}"


def headed(company, what: str) -> str:
    """left out of the public code: the working candidate's own material"""
    return f"{company}: {what}" if company else capital(what)


# ---------------------------------------------------------------- failures


ISSUES = [                                          # clarity's issues (verify/clarity.py) in words
    (re.compile(r"long \((\d+) words(?:, over \d+)?\)"), lambda m: f"it runs {m[1]} words, over {clarity.MAX_WORDS}"),   # stored older form too
    (re.compile(r"dense \((\d+) technologies: (.*)\)"), lambda m: f"it names {m[1]} technologies ({m[2]}), over {clarity.MAX_TECH}"),
    (re.compile(r"numbers \((\d+): (.*)\)"), lambda m: f"it has {m[1]} numbers ({m[2]}), over {clarity.MAX_QTY}"),
    (re.compile(r"ideas \(.*\)"), lambda m: "it holds more than one achievement"),
    (re.compile(r"list \((\d+) items in parentheses\)"), lambda m: f"it lists {m[1]} items in parentheses"),
    (re.compile(r'jargon \("(.*)" -> "(.*)"\)'), lambda m: f"it uses the jargon \"{m[1]}\" where \"{m[2]}\" is plainer"),
]


def issue(text: str) -> str:
    for pattern, said in ISSUES:
        if m := pattern.fullmatch(text.strip()):
            return said(m)
    return text


def detail(message: str, where: str) -> str:
    """A message without the 'where: ' it starts with."""
    return message[len(where) + 2:] if where and message.startswith(where + ": ") else message


def page_count(f: dict, names: Names) -> str:
    """A page-count failure from its stored data: how far over, and the shorter versions that close it."""
    pages = int(m[1]) if (m := re.search(r"== (\d+)", f["where"])) else 1
    over, shorter = f.get("over") or 0, f.get("shorter") or []
    said = f"Too long for {'one page' if pages == 1 else count(pages, 'page')}, by about {count(over, 'line')}."
    if not shorter:
        return said + f" The next pass has to {CUT}."
    saved = sum(s["saves"] for s in shorter)
    which = and_list([names.bullet(s["for"]) for s in shorter])
    said += (f" The next pass can use the shorter version{'s' if len(shorter) > 1 else ''} of {which},"
             f" which save{'s' if len(shorter) == 1 else ''} {count(saved, 'line')}.")
    if saved < over:
        said += f" That saves {saved} of {over}, so it also has to {CUT}."
    return said


def failure(f: dict, names: Names) -> str:
    """One layer failure as a sentence (§6)."""
    layer, where, message = f["layer"], f["where"], f["message"]
    place = names.where(where)
    if layer == "revise" and f.get("said"):        # a pass that undid a fix he ticked: its own words (fix round 1)
        return f"{f['said']} {NEXT}"
    if layer == "pdf" and where.startswith("page count") and "over" in f:
        return page_count(f, names)
    if layer == "pdf" and where.startswith("page count") and f.get("short"):
        pages = int(m[1]) if (m := re.search(r"== (\d+)", where)) else 2
        return f"Too short for {count(pages, 'page')}: it ends on page 1. The next pass has to add length."
    if layer == "revise_stopped" and "kept" in f:
        return f"Pass {f['n']} stopped: {stop_said(names.replace(f['why'])).rstrip('.')}. Pass {f['kept']}'s page lands."
    if layer == "page_read" and "text" in f:
        return f"A first-time reader misread new text: {place} reads as '{f['text'].rstrip('. ')}'. {f['because']} {NEXT}"
    if layer == "clarity" and "bullets" in f:      # the cap (§2.6)
        return (f"{capital(place)} prints {count(f['bullets'], 'bullet')}, over the {clarity.MAX_PER_ROLE} a role may print."
                f" {NEXT}")
    if layer == "clarity" and "pinned" in f:       # a pin the page leaves out (§2.6)
        return f"The page leaves out {names.bullet(f['pinned'])}, which always prints on this page. {NEXT}"
    if layer == "clarity" and (m := VERSION.fullmatch(message)):
        if m[2] in PAGE_LINES:
            return f"{capital(names.bullet(m[1]))} restates {PAGE_LINES[m[2]]} the page already prints, so the page says it twice. {NEXT}"
        one, other = names.pair(m[1], m[2])
        return (f"{capital(one)} and {other} are two versions of the same work, so the page says it"
                f" twice; it may print one. {NEXT}")
    if layer == "clarity":
        if (rest := detail(message, where)) != message:
            return f"{capital(place)} is hard to read: {issue(rest)}. {NEXT}"
        return f"A bullet is out of place: {names.replace(message)}. {NEXT}"
    if layer == "ai_tells" and (m := re.fullmatch(r".*?: (.*?)(?: '(.*)')? at offset \d+", message, re.S)):
        return f"{capital(place)} uses wording that reads as machine-written: {m[1]}{f' ({m[2]})' if m[2] else ''}. {NEXT}"
    if layer == "claims":
        return f"{capital(place)} makes a claim its facts don't back: {names.replace(detail(message, where))}. {NEXT}"
    if layer == "entailment_judge":
        rest = detail(message, where)
        if rest.startswith("misread: a reader took it to say "):
            return f"A reader took {place} to say {rest[len('misread: a reader took it to say '):]}, which its facts don't back. {NEXT}"
        return f"{capital(place)} says more than its facts back: {rest.removeprefix('not entailed: ')}. {NEXT}"
    if layer == "structure" and (m := APART.fullmatch(message)):   # the founding rule (§2.6): each bullet by its words
        one, other = [and_list([names.bullet(b) for b in re.split(r",\s*", ids)]) for ids in (m[1], m[2])]
        return f"{capital(one)} and {other} never print on one page, so the page keeps one. {NEXT}"
    if layer == "structure":
        return f"The reply broke a rule of the page: {names.replace(message)}. {NEXT}"
    if layer == "compile":
        return f"The page didn't compile: {message}. {NEXT}"
    if layer == "pdf":
        return f"The page failed a PDF check: {names.replace(message)}. {NEXT}"
    return f"{capital(names.replace(message))}. {NEXT}"


# ---------------------------------------------------------------- warnings


TELLS = {
    "every bullet opens in the past tense": "Every bullet opens with a past-tense verb, which can read as machine-written.",
    "a tricolon in over half the bullets": "Over half the bullets list three things in a row, which can read as machine-written.",
}


def warning(text: str, names: Names) -> str:
    """One warning as a sentence, ending 'A warning only.' (§6)."""
    if m := re.fullmatch(r"phrases: only (\d+) claimed from the posting, fewer than (\d+)", text):
        n = int(m[1])
        return f"Only {n} of the posting's own phrases {'is' if n == 1 else 'are'} on the page; the aim is {m[2]}. {WARNING}"
    if m := re.fullmatch(r"pass (\d+) stopped on an unexpected (\w+): (.*) \(traceback in worker\.log\)", text, re.S):
        return (f"Pass {m[1]} stopped on an unexpected error ({m[2]}: {m[3]}); the page kept before it landed,"
                f" and worker.log has the details. {WARNING}")
    if m := re.fullmatch(r"(.*?): (.*?)(?: '(.*)')?", text, re.S):
        where, rule, token = m[1], m[2], m[3]
        if rule in TELLS:
            return f"{TELLS[rule]} {WARNING}"
        if rule == "semicolon in the summary":
            return f"The summary uses a semicolon, which can read as machine-written. {WARNING}"
        if where in ("page", "summary") or ID.fullmatch(where) or where in names.bullets:
            return (f"{capital(names.where(where))} uses a pattern that can read as machine-written ({rule}"
                    f"{f': {token!r}' if token else ''}). {WARNING}")
    return f"{capital(names.replace(text))}. {WARNING}"


def fallback(fb: dict, names: Names) -> str:
    """A rewrite that fell back to the bank's text (§2.6)."""
    check = {"claims": "the facts check", "clarity": "the readability check", "rewrite_judge": "the before-and-after judge",
             "structure": "the page's rules"}.get(fb["check"], f"the {fb['check']} check")
    why = "; ".join(issue(i) for i in fb["why"].split("; ")) if fb["check"] == "clarity" else names.replace(fb["why"])
    return f"The rewrite of {names.bullet(fb['id'])} failed {check}, so the bank's own text printed instead: {why}."


def annotate(entry: dict, names: Names) -> dict:
    """A pass's entry with each failure's, warning's and fallback's sentence stored beside it (§2.6)."""
    for f in entry["failures"]:
        f["said"] = failure(f, names)
    for fb in entry.get("fallbacks", []):
        fb["said"] = fallback(fb, names)
    entry["warnings_said"] = [warning(w, names) for w in entry["warnings"]]
    return entry


# ---------------------------------------------------------------- read from what a pass stored


def page_read(read: dict, names: Names, failed: bool = False) -> list:
    """The page read's findings as sentences, a group of several misreads as {said, items}, one per line. `failed`: its misreads of new text failed the pass, under gate (§2.6)."""
    if read.get("stopped"):
        return [f"The page read stopped: {stop_said(read['stopped']).rstrip('.')}. That fails nothing."]
    said = [f"A first-time reader took {count(len(read['takeaways']), 'point')} from the page and had"
            f" {count(len(read['questions']), 'question')}, saved for interview prep."]
    one = lambda m, cap=False: f"{(capital if cap else str)(names.where(m['where']))} reads as '{m['text'].rstrip('. ')}'. {m['because']}".strip()

    def found(lead: str, ms: list[dict]):             # one misread in the sentence, several as a list (§6)
        return f"{lead}: {one(ms[0])}" if len(ms) == 1 else {"said": f"{lead}:", "items": [one(m, True) for m in ms]}
    approved = [m for m in read["misreads"] if not m["fails"]]
    new = [m for m in read["misreads"] if m["fails"]]
    if approved:
        single = len(approved) == 1
        said.append(found(f"{count(len(approved), 'possible misread')}, on approved text, so {'a note' if single else 'notes'}"
                          f" and not {'a failure' if single else 'failures'}", approved))
    if new:
        said.append(found(f"{count(len(new), 'misread')} of new text, so {'a failure' if len(new) == 1 else 'failures'}" if failed
                          else f"{count(len(new), 'possible misread')} of new text, a note while the page read only reports", new))
    if read.get("notes"):
        said.append(f"It couldn't place {count(len(read['notes']), 'term')}: {', '.join(n['term'] for n in read['notes'])}.")
    return said


def headline(entry: dict, last: bool) -> str:
    """What came of a pass, and what happened next."""
    n, failed = entry["pass"], len(entry["failures"])
    if entry.get("change_refused"):                  # the tailor couldn't follow his change: nothing was built (issue #37)
        return f"Pass {n}: the tailor couldn't make your change, so no page was built."
    if not failed:
        return f"Pass {n}: every check passed."
    return f"Pass {n}: {count(failed, 'check')} failed" + (", and no pass was left." if last else f", so pass {n + 1} tried again.")


# ------------------------------------------------------------- the workspace's track and its one button (issue 450)

# The track an application moves along, each step in a word (the plan's §4.3 and its prototype's stages), and the next
# step the workspace's one button takes, each in the button's words (§5, GET /api/applications/:id; §6, Proof).
TRACK = ("found", "triaged", "tailored", "reviewed", "filled", "sent")
TRACK_SAID = {"found": "Found", "triaged": "Triaged", "tailored": "Tailored", "reviewed": "Reviewed", "filled": "Filled",
              "sent": "Sent"}
NEXT_STEPS = ("next", "back", "went_through", "filling", "record", "working", "tailor_again", "no_page", "compare",
              "review_new", "submit", "fill", "revise")
NEXT_STEP_SAID = {"next": "Next: {company}", "back": "Back to Tonight", "went_through": "Did it go through?",
                  "filling": "Filling", "record": "Record as sent", "tailor_again": "Tailor again",
                  "no_page": "No page yet", "compare": "Compare the pages",
                  "review_new": "Review the new page", "submit": "Submit in the live view", "fill": "Fill the form",
                  "revise": "Revise"}
SUBMIT_HERE = "Submit"                               # with a screen, Submit opens his own window, not the live view (§2.7)
WORKING_SAID = {"tailor_resume": "Tailoring", "review_resume": "Reviewing", "revise_resume": "Revising",
                "tailor_answer": "Drafting the answers", "tailor_cover_letter": "Drafting the cover letter",
                "fill_application": "Filling"}   # the one button while a job on the page runs: disabled, the state's name
WORKING_UNKNOWN = "Working"
NIGHT_WAITS = "Waiting for the night run"            # a job queued for the night run, never claimed (issue 945, §2.1)


def workspace_step(*, sent: bool, triaged: bool, page: bool, reviewed: bool, projected: bool, filled: bool,
                   verdict=None, working=None, tailor_parked: bool = False, revised: bool = False, ask=None,
                   browser=None, screen: bool = False, next_company=None, has_next: bool = False) -> dict:
    """The workspace's track step and its one button's next step, each a code with its words (§5, GET
    /api/applications/:id): `step` and `step_said`, `next_step` and `next_step_said`. The button follows the plan's
    header (§4.3): a sent page offers the next application in Tonight's order, else Back to Tonight; a question of
    whether it went through asks it; a fill in his browser fills, then is his to record; a job on the page in motion
    (`working`, its kind) names what it does; a tailor parked with no page is tailored again; then no page yet; a
    revised page waiting is compared; a projected page with no review is reviewed; a filled form is submitted; a page whose
    review says send, or with no review, since it passed every check (issue 2019), is filled; any other is revised."""
    step = ("sent" if sent else "filled" if filled or browser == "filled" else "reviewed" if reviewed or projected
            else "tailored" if page else "triaged" if triaged else "found")
    said = None
    if sent:
        code = "next" if has_next else "back"
        said = NEXT_STEP_SAID["next"].format(company=next_company or "the next one") if has_next else None
    elif ask:
        code = "went_through"
    elif browser == "filling":
        code = "filling"
    elif browser == "filled":
        code = "record"
    elif working:
        code, said = "working", WORKING_SAID.get(working, WORKING_UNKNOWN)
    elif tailor_parked and not page:
        code = "tailor_again"
    elif not page:
        code = "no_page"
    elif revised:
        code = "compare"
    elif projected and not reviewed:
        code = "review_new"
    elif filled:
        code, said = "submit", SUBMIT_HERE if screen else None
    elif verdict == "send" or not reviewed:          # a page with no review passed every check: ready (issue 2019)
        code = "fill"
    else:
        code = "revise"
    return {"step": step, "step_said": TRACK_SAID[step], "next_step": code,
            "next_step_said": said or NEXT_STEP_SAID[code]}


# ------------------------------------------------------------- Compare, built from the two pages (issue 451)

# Each bullet that differs between the current page and the revised one gets one mark, in words here; what was asked
# for is worded apart from the marks, each fix done or not done with why (§5, GET /api/applications/:id/compare; §6,
# Proof: Compare).
MARKS = ("added", "removed", "moved", "reworded")
NO_REVISED = "No revised page is waiting for this application, so there is nothing to compare."
PAGE_UNREAD = "The {which} page's bullets can't be read, so the two pages can't be compared."
NO_CHANGE = "No bullet changed on the page."
NO_TEXT = "a bullet the bank no longer holds"
PROJECTED_SAID = ("Projected from the earlier page's review: code moved bullets, and no review has read this page yet. "
                  "Review reads it.")             # the classic console's PROJECTED_HINT, word for word
STATUS_SAID = {"done": "Done", "not_done": "Not done"}
DONE_BY_CODE = "Code made this change, with no model call."
DONE_BY_TAILOR = "The tailor made this change."
WORDS_FOLLOWED = "The tailor followed your words and refused none of them."
FIX_VERBS = {"swap": "Swap {target} for {with}", "drop": "Drop {target}", "add": "Add {with}",
             "move": "Move {target} to the top of its heading", "rewrite": "Reword {target}", "trim": "Shorten {target}"}


def ordinal(n: int) -> str:
    return ORDINALS.get(n, f"{n}th")


def quoted_bullet(text: str | None) -> str:
    """A bullet named in a sentence by its first words, quoted; one with no text says so."""
    return f"'{opening(text)}'" if text else NO_TEXT


def mark_said(mark: dict, role) -> str:
    """One change on the page in a sentence: what happened to the bullet, where, and its first words. `role` turns a
    page's role line into its title and employer (Names.role)."""
    what = quoted_bullet(mark.get("text"))
    if mark["mark"] == "added":
        return f"Added under {role(mark['role'])}, {ordinal(mark['place'])}: {what}."
    if mark["mark"] == "removed":
        return f"Removed from {role(mark['role'])}, where it was {ordinal(mark['place'])}: {what}."
    if mark["mark"] == "reworded":
        return f"Reworded under {role(mark['role'])}, {ordinal(mark['place'])}: {what}."
    was, now = mark["from"], mark["to"]
    words = ", and reworded" if mark.get("runs") else ""
    if (was["section"], was["role"]) == (now["section"], now["role"]):
        return f"Moved from {ordinal(was['place'])} to {ordinal(now['place'])} under {role(now['role'])}{words}: {what}."
    return (f"Moved from {role(was['role'])}, {ordinal(was['place'])}, to {role(now['role'])}, {ordinal(now['place'])}"
            f"{words}: {what}.")


def compare_count_said(counts: dict) -> str:
    """The count line: "3 changes to the page: 1 added, 1 removed, 1 moved.", each mark that occurs in MARKS' order."""
    total = sum(counts.get(m, 0) for m in MARKS)
    if not total:
        return NO_CHANGE
    return f"{count(total, 'change')} to the page: " + ", ".join(f"{counts[m]} {m}" for m in MARKS if counts.get(m)) + "."


def compare_scores_said(current: dict, revised: dict) -> str:
    """Both scores in a line, a projected one marked so: "Current page 70.0, revised page 74.5 projected." """
    def one(s: dict) -> str:
        if s.get("score") is None:
            return "not reviewed"
        return f"{s['score']}" + (" projected" if s.get("projected") else "")
    return f"Current page {one(current)}, revised page {one(revised)}."


def fix_asked_said(action: str, target: str | None, into: str | None) -> str:
    """A fix he ticked, in words: its action and the bullets it names by their first words."""
    form = FIX_VERBS.get(action)
    if form is None:
        return capital(action or "a fix")
    return form.format(target=quoted_bullet(target), **{"with": quoted_bullet(into)})


def not_done_said(action: str, target: str | None, into: str | None, *, target_after: bool, into_after: bool,
                  higher: bool, reworded: bool, shorter: bool) -> str | None:
    """Why a fix the revised page doesn't show is not done, from the two pages; None when the page shows it."""
    gone, came = f"{capital(quoted_bullet(target))}", f"{capital(quoted_bullet(into))}"
    if action == "drop":
        return None if not target_after else f"{gone} is still on the revised page."
    if action == "add":
        return None if into_after else f"{came} isn't on the revised page."
    if action == "swap":
        why = ([f"{gone} is still on the revised page."] if target_after else []) + \
              ([f"{came} isn't on the revised page."] if not into_after else [])
        return " ".join(why) or None
    if not target_after:
        return f"{gone} isn't on the revised page."
    if action == "move":
        return None if higher else f"{gone} prints no higher under its heading than it did."
    if action == "rewrite":
        return None if reworded else f"{gone} has the same words on both pages."
    if action == "trim":
        return None if shorter else f"{gone} is no shorter on the revised page."
    return "The page can't show whether this fix was made."
