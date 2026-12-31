"""
The plain sentences the console shows for a tailor job's layers. Implements
docs/architecture.md §2.6.

left out of the public code: the working candidate's own material
"""

import datetime as dt
import re
from zoneinfo import ZoneInfo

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
                 skills: list | None = None, roles: dict | None = None, employers: list | None = None, page: dict | None = None,
                 gone: frozenset = frozenset()):
        self.bullets, self.facts = dict(bullets or {}), dict(facts or {})
        self.requirements, self.skills, self.roles = dict(requirements or {}), list(skills or []), dict(roles or {})
        self.employers = sorted(employers or [], key=len, reverse=True)
        self.page = dict(page or {})
        self.gone = frozenset(gone)                  # a stored page's bullets the bank has deleted, no text kept (issue 2319)

    def with_requirements(self, listed: list[dict]) -> "Names":
        """The same names, with a review's list as R1, R2 and so on (§2.6)."""
        return Names(self.bullets, self.facts, {q.get("id") or f"R{i}": q["text"].rstrip(". ") for i, q in enumerate(listed, 1)},
                     self.skills, self.roles, self.employers, self.page, self.gone)

    def with_page(self, keys: dict[str, str]) -> "Names":
        """The same names, with a review's keys for the page's bullets and summary sentences (page_keys) (§6)."""
        return Names(self.bullets, self.facts, self.requirements, self.skills, self.roles, self.employers, {**self.page, **keys},
                     self.gone)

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
        if text is None and bid in self.gone:
            return NO_TEXT
        return f"'{opening(text)}'" if text is not None else f"'{opening(bid)}'"

    def pair(self, a: str, b: str, n: int = OPENING_WORDS) -> tuple[str, str]:
        """Two bullets named together, each by its excerpt from apart(), quoted (§6)."""
        x, y = apart(self.text(a) or a, self.text(b) or b, n)
        return f"'{x}'", f"'{y}'"

    def where(self, where: str) -> str:
        """A failure's or a finding's place in words: a bullet's first words, a summary sentence,
        a skills row by its label, a role by its line, or a section by its name."""
        if where in self.bullets or where in self.page or where in self.gone:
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
            if token in self.gone:
                return self.bullet(token)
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


def batch_named(said: str, night: bool) -> str:
    """A waiting job's words with the batch it waits for: the night's, or for a day job the next one, minutes away
    (§2.1, Batches, day and night; issue 2156)."""
    return said if night else said.replace("the night's batch", "the next batch")


def job_state(state: str, *, night: bool = True) -> str:
    return batch_named(JOB_STATES.get(state, state), night)


def refusal(lead: str, code: str) -> str:
    """A refusal as the console prints it: "<lead>: <why>." for a code, "<lead>. <sentence>" for a refusal already
    worded as sentences (plan_refusal), never a code or a number (Robin, Nov 12)."""
    said = (refused_said(code) or "").rstrip()
    if not said:                                     # a code with no words: the console's own fallback (Robin, Nov 12)
        return f"{lead} right now."
    return f"{lead}: {said.rstrip('.')}." if said[:1].islower() else f"{lead}. {said}"


# Why a job waits in Needs you, or why a pass stopped, by its reason code (§2.1, §2.6, §2.7): never the code itself.
REASONS = {
    "review_park": "The review parked this page: it scored under the hold line.",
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
    "calls_in_flight": "Other jobs' model calls hold what is left of the budget, so it tries again in a few minutes.",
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


# What a job waiting for a batch says, and what Now does to it (§2.1, Batches, day and night; issue 2077).
BATCH_WAIT_SAID = {
    (False, False): "Waiting for the next batch, at half price. Now sends it at once, at the full price.",
    (True, False): "In a batch now, at half price. Now makes the rest of its calls at once, at the full price.",
    (False, True): "Going on at once, at the full price.",
    (True, True): "Its answer is already in a batch, paid for once, so it waits for that. The rest goes at once, at the full price."}


def batch_wait_said(*, sent: bool, asked: bool, held_for: str | None = None) -> str:
    """A waiting job's line: whether a batch already holds its request, and whether he asked for it now. `held_for`, "page"
    or "posting", when its request is held for the first one's batch, whose cached block it reads (issue 2175)."""
    if held_for and not sent and not asked:
        return (f"Waiting for the first {held_for}'s batch, so this one costs less, at half price."
                " Now sends it at once, at the full price.")
    return BATCH_WAIT_SAID[sent, asked]


def usually_said(usual: tuple[int, int] | None, *, unit: bool) -> str:
    """How long past batches took, "usually 2 to 4", with its unit where the words before it name none; "" with too few."""
    if usual is None:
        return ""
    low, high = usual
    took = str(low) if low == high else f"{low} to {high}"
    return f"usually {took}" + ((" minute" if high == 1 else " minutes") if unit else "")


def batch_line(what: str, *, sent: bool, asked: bool = False, night: bool = False, minutes: int = 0,
               usual: tuple[int, int] | None = None, many: bool = False) -> dict:
    """Work whose request waits for a batch, said as the work it is (issue 2456, §6): `line`, "Triaging, in a batch: sent 1
    minute ago, usually 2 to 4", and `short`, the same without `what` or the batch, for a narrow cell beside them. `minutes`
    since the batch was sent, `usual` the minutes past ones took (db.usual_minutes): past them it is taking longer than
    usual, with how long. `asked` once he pressed Now; `many` when `what` is several jobs."""
    if not sent:
        if asked:
            return {"line": f"{what}: going on at once, at the full price", "short": "Going on at once"}
        goes = "the night's next batch" if night else "the next batch"
        return {"line": f"{what}: {'they go' if many else 'it goes'} in {goes}", "short": f"Goes in {goes}"}
    if usual is not None and minutes > usual[1]:
        long = duration_said(minutes * 60)
        return {"line": f"{what}, in a batch: taking longer than usual, sent {long} ago", "short": f"Longer than usual: {long}"}
    ago = "sent just now" if minutes < 1 else f"sent {duration_said(minutes * 60)} ago"
    told = ", ".join(filter(None, [ago, usually_said(usual, unit="minute" not in ago)]))
    return {"line": f"{what}, in a batch: {told}", "short": capital(told)}


def batch_work(kind: str, company=None) -> str:
    """What a waiting job is doing, as a line opens: "Triaging", or "Triaging for Quillon"."""
    return capital(job_doing(kind)) + (f" for {company}" if company else "")


def batch_works(kinds: list[str], count_: int) -> str:
    """The same for several: "Triaging 2" when all are one kind that a word names, else "3 jobs"."""
    doing = job_doing(kinds[0]) if len(set(kinds)) == 1 and len(kinds) == count_ else " "
    return count(count_, "job") if " " in doing else f"{capital(doing)} {count_}"


def batches_out(*, sent: int, night: int, waiting: int, waiting_night: int, batches: int, last=None, now=None) -> dict:
    """What the jobs in batches say of themselves on Activity's Worker panel (issue 2459, §6): `out`, its first line, "3 jobs
    are in 2 batches at half price, the last sent 2:30 PM", and `free`, what a worker with nothing to claim says meanwhile,
    "Free: 3 jobs are in a batch"; both None with none. `sent` jobs are in one of the `batches`, `night` of them the
    night's, the newest sent at `last`; of the `waiting`, the rest go in the next, all of them the night's when
    `waiting_night` says so. The time is in his clock, with its day when it isn't today's."""
    if not waiting:
        return {"out": None, "free": None}
    rest, some = waiting - sent, lambda n: f"{count(n, 'job')} {'is' if n == 1 else 'are'} in"
    goes = "the night's next batch" if rest and waiting_night - night == rest else "the next batch"
    if not sent:
        line = f"{count(rest, 'job')} {'goes' if rest == 1 else 'go'} in {goes}"
        return {"out": f"{line} at half price", "free": f"Free: {line}"}
    batches = min(batches, sent)                     # one whose jobs were all dismissed is still out, and holds none of these
    if night == sent:
        held = "the night's batch" if batches < 2 else f"{batches} of the night's batches"
    else:
        held = "a batch" if batches < 2 else count(batches, "batch", "batches")
    who = some(sent) if night in (0, sent) else f"{count(sent, 'job')}, {night} of them the night's, are in"
    at = sent_at_said(last, now)
    when = f", {'the last ' if batches > 1 else ''}sent {at}" if at else ""
    more = f"; {rest} more {'goes' if rest == 1 else 'go'} in {goes}" if rest else ""
    return {"out": f"{who} {held} at half price{when}{more}", "free": f"Free: {some(sent)} a batch"}


def sent_at_said(at, now) -> str | None:
    """A past time in his clock: "2:30 PM" today, else with its day as when_said gives it; None for no time."""
    said, today = when_said(at, now), when_said(now, now)
    if said and today and said.split()[0] == today.split()[0]:   # when_said names a day within the week by its name alone
        return " ".join(said.split()[-2:])
    return said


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


def pending_triage_said(pending, *, night: bool = True) -> str | None:
    return None if not pending else batch_named(PENDING_TRIAGE_LINES.get(pending) or f"Triage {spaced(pending)}.", night)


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


def waiting_said(pending, *, night: bool = True) -> str | None:
    return None if not pending else batch_named(WAITING_LINES.get(pending) or spaced(pending), night)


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
    "calls_in_flight": "Leave it: it tries again on its own in a few minutes.",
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
    "site_refused": "Paste another careers link for each company, or stop following it.",   # issue 2335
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
# The setting that ends each of these alarms, where its Settings button opens (issue 2076)
ALARM_KNOBS = {"daily_ceiling": "daily_cost_ceiling", "poller_paused": "poller_paused",
               "unsure_waiting": "jev_unsure_per_night"}
ALARM_UNKNOWN = "Read what happened, then check the server's logs."
BACKUP_AGAIN = "then run it again: `systemctl --user start jobagent-backup`."
BACKUP_SAID = {   # backup_failed's reasons that say what to do (issue 942; docs/server.md, Backup and restore)
    "Drive is full": f"Free space on Google Drive, {BACKUP_AGAIN}",
    "no Drive connection": f"Connect Drive as docs/server.md, Backup and restore, says, {BACKUP_AGAIN}",
    "Drive's sign-in expired": f"Reconnect Drive (`rclone config reconnect drive:`), {BACKUP_AGAIN}",
}


def alarm_next(kind: str, data) -> dict:
    """`next` for one alarm (§5, GET /api/alarms and GET /api/tonight's `watch`): {said, actions, retried}, Add company
    for each company it names that has no working board, Open Settings, at its own setting, for a limit or the poller's
    switch, and no button where no route can do it."""
    data = data if isinstance(data, dict) else {}
    actions: list[dict] = []
    if kind == "empty_board" and isinstance(data.get("name"), str):
        actions = [route_action("Add company", "POST", "/api/companies", {"name": data["name"]})]
    elif kind in ("needs_review", "site_refused"):
        actions = [route_action("Add company", "POST", "/api/companies", {"name": c["name"]})
                   for c in data.get("companies") or [] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    elif kind in ALARM_KNOBS:
        actions = [knob_action("Open Settings", ALARM_KNOBS[kind])]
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


# An alarm as a notification (issue 2073): its title, its line, and once it is opened what happened, what happens if he
# does nothing, true of the code, and the buttons for the whole of it. No name of a table, a knob or a job kind, and no
# raw error. db.alarms keeps its own words, which the classic console and the server's log read.

PACIFIC = ZoneInfo("America/Los_Angeles")            # his clock, for a time inside a sentence
NOTHING_TO_DO = ("yc_stopped", "connection_errors", "ui_build_missing")   # listed, and not on the bell's count
GROUPS = ("needs_review", "site_refused", "open_unknown", "failed_jobs")   # one notification for several, its id naming each one
AGAIN_ALONE = "Nothing to do: it tries again on its own."
NAMED = 3                                            # the names a line gives before "and 2 more"
SMALL = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
DROPPED_REASON = "You stopped following it."
SITE_REFUSES = "Its careers site refuses to be read, so its new jobs aren't being picked up."   # db.alarms finds these by it (issue 2335)
NO_REVIEW_REASON = "Its last search found no jobs board."   # a company in review since before issue 2073
NOTHING_TO_SEARCH = "Its name has no letters or digits a jobs board's address could use, so there was nothing to search for."
NO_BOARD_AT_LINK = "The link you gave leads to no jobs board with jobs on it."
FAILED_WHAT = {"poll_all": "the check for new jobs failed", "discover_company": "the search for its jobs board failed",
               "ingest_url": "the link couldn't be read", "research_company": "its site couldn't be read",
               "check_open": "the check for closed postings failed", "triage_posting": "the posting couldn't be read",
               "check_evidence": "the posting couldn't be checked against your record",
               "tailor_resume": "the resume couldn't be tailored", "review_resume": "the resume couldn't be reviewed",
               "revise_resume": "the resume couldn't be revised", "tailor_answer": "the form couldn't be read",
               "tailor_cover_letter": "the cover letter couldn't be written",
               "fill_application": "the form couldn't be filled"}
DRAFT_FAILED = "the form's answers couldn't be drafted"   # a tailor_answer that was to draft, once the form itself was read
FAILED_ELSE = "a job failed"
# Why a job failed, by failed_cause's code, each closing "<what failed>: ..." (issue 2074)
CAUSE_SAID = {
    "covered": "something on the page covered what it had to click",
    "unclickable": "a button or a field on the page couldn't be clicked",
    "page": "the page didn't load",
    "page_slow": "the page didn't show what was expected in time",
    "browser": "the browser closed before it was done",
    "refused": "the site refused to answer",
    "gone": "the site has no such page any more",
    "site_error": "the site answered with an error",
    "site_answer": "the site's answer couldn't be read",
    "model": "the model's service answered with an error",
    "reply": "the model's reply couldn't be read",
    "connection": "no connection could be made",
    "missing": "a file or a setting it needs is missing on the server",
    "busy": "the database was busy",
    "crashed": "the server's worker stopped while it ran",
}
CAUSE_UNKNOWN = "it stopped on an error this page has no words for; the technical detail has it whole"
FORM_CAUSES = ("covered", "unclickable", "page", "page_slow", "browser", "gone", "refused")   # the form's page, never the draft
_BLOCKED = re.compile(r"attempting \w+ action|\bwaiting \d+ms")        # Playwright's log of a click it tried again and again
_NO_NET = re.compile(r"ERR_(?:INTERNET|NAME|CONNECTION|ADDRESS|NETWORK|TIMED_OUT|PROXY)|got (?:an HTTP response|an answer)|"
                     r"no reply from the gateway|Connection (?:refused|reset)|Name or service not known")
_STATUS = re.compile(r"(?:Client|Server) error '(\d{3})|\bHTTP (\d{3})\b")
_MISSING = re.compile(r"\bis not set \(|\bis missing\b|not found on PATH|Executable doesn't exist|\bhas no entry for\b|^policy (?:lacks|knobs missing)")
WAITS_WHAT = {"poll_all": "The check for new jobs", "discover_company": "The search for its jobs board",
              "ingest_url": "Reading the link", "research_company": "Reading its site",
              "check_open": "The check for closed postings", "triage_posting": "Reading the posting",
              "check_evidence": "Checking the posting against your record", "tailor_resume": "Tailoring the resume",
              "review_resume": "Reviewing the resume", "revise_resume": "Revising the resume",
              "tailor_answer": "Drafting the form's answers", "tailor_cover_letter": "Writing the cover letter",
              "fill_application": "Filling the form"}
BACKUP_WHY = {"Drive is full": "Google Drive is full.", "no Drive connection": "Google Drive isn't connected.",
              "Drive's sign-in expired": "The sign-in to Google Drive expired.",
              "no room on the server": "The server has no room left to make the copy."}
BACKUP_WHY_ELSE = "The copy to Google Drive didn't finish."
SEED_WHY = (("no name before it", "it has a link and no company name before it"),
            ("no host", "its link names no site"), ("wave marker", "it starts as a group's line and isn't one"))
SEED_WHY_ELSE = "it couldn't be read"
SEED_HOW = ("A line is the company's name, then its careers page's link if you have one, as in \"Acme "
            "https://acme.com/careers\". A group starts with a line like \"[wave 2]\".")
SEED_FILE = "data/companies.txt"                     # he fixes the line there, so he is told where


def when_said(at, now) -> str | None:
    """A stored time in his clock, inside a sentence: "Sat 9:10 PM" within the last six days or the next, else "Dec 3,
    9:10 PM"; None for no time."""
    try:
        then, today = (dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).astimezone(PACIFIC)
                       for t in (at, now))
    except (TypeError, ValueError):
        return None
    day = f"{then:%a} " if abs((then.date() - today.date()).days) < 7 else f"{then:%b} {then.day}, "
    return day + clock_said(then)


def clock_said(when: dt.datetime) -> str:
    return f"{when.hour % 12 or 12}:{when:%M %p}"


def names_said(names) -> str:
    """The first three names, then how many more, each name once: "Clay, Codes Health, Kensho and 2 more"."""
    names = [n for n in dict.fromkeys(names) if isinstance(n, str) and n]
    if len(names) > NAMED:
        return f"{', '.join(names[:NAMED])} and {len(names) - NAMED} more"
    return and_list(names) if names else ""


def small(n: int) -> str:
    """A count as a word up to ten: "five"."""
    return SMALL[n] if 0 < n < len(SMALL) else str(n)


def no_board_said(tries: int, *, page: bool) -> str:
    """Why a company's search gave up (company.review_reason, §1): where it looked, and how many tries found nothing."""
    where = "on its careers page or under its name" if page else "under this name"
    return f"No jobs board was found {where}, after {count(tries, 'try', 'tries')}."


def held_said(holder) -> str:
    return f"Its jobs board is already followed as {holder}."


def note_item(title: str, item) -> str:
    """left out of the public code: the working candidate's own material"""
    from jobagent import db                          # db imports this module: its names are read at call time
    kind, _, ref = (item if isinstance(item, str) else "").partition(":")
    said = title.removeprefix("You marked ").removesuffix(" as wrong")
    if kind == "profile":
        label = db.profile_label(ref)
        if not ref.startswith("identity."):
            return f'your answer to "{label}"'
        return f"your {label if label[1:] != label[1:].lower() else label[:1].lower() + label[1:]}"
    if kind == "answer":
        return said.replace("the saved answer", "your saved answer", 1)
    return f"the {said.replace(' in the ledger', ' in your record')}"


def note_quoted(note) -> str:
    """His note as a sentence: its own closing mark ends it."""
    note = str(note or "")
    return f'Your note: "{note}"' + ("" if note.endswith((".", "!", "?")) else ".")


def note_place_said(item) -> str:
    """Where a note's item is fixed, for him: the file he opens, or his saved answers."""
    from jobagent import db
    item = item if isinstance(item, str) else ""
    return "your saved answers" if item.startswith("answer:") else db.note_place(item)


def seed_why(error) -> str:
    return next((said for part, said in SEED_WHY if part in str(error or "")), SEED_WHY_ELSE)


def failed_groups(data: dict) -> list[dict]:
    return [g for g in data.get("failed") or [] if isinstance(g, dict)]


def failed_cause(error) -> str | None:
    """The kind of error a failed job kept (CAUSE_SAID), None for one none of them knows (issue 2074): read from the
    traceback's last exception, its type and its message, never from the code lines above it."""
    text = str(error or "")
    if text.startswith("crashed: left running"):
        return "crashed"
    last = text.rsplit("Traceback (most recent call last):", 1)[-1]
    found = re.search(r"^\S.*", last, re.M | re.S)     # the frames are all indented, the exception's own line isn't
    whole = found[0] if found else last
    named = re.match(r"([A-Za-z_][\w.]*)(?::\s*|\s*$)", whole)
    path = named[1] if named else ""
    kind, said = path.rpartition(".")[2], whole[named.end():] if named else whole
    if kind in ("ValidationError", "InvalidReply"):    # by its type, before any search: its message quotes the model (issue 2146)
        return "reply"
    if "intercepts pointer events" in said:
        return "covered"
    if _BLOCKED.search(said):
        return "unclickable"
    if kind == "TargetClosedError" or "browser has been closed" in said:
        return "browser"
    if _MISSING.search(said) or kind == "FileNotFoundError":
        return "missing"
    if path.startswith("anthropic.") and "Error code:" in said or said.startswith("the gateway answered "):
        return "model"
    if kind in ("ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError", "RemoteProtocolError", "ConnectionError",
                "APIConnectionError", "APITimeoutError", "gaierror", "ConnectionRefusedError") or _NO_NET.search(said):
        return "connection"
    if "net::ERR_" in said or said.startswith("Page.goto"):
        return "page"
    if path.startswith("playwright.") and kind == "TimeoutError":
        return "page_slow"
    if status := _STATUS.search(said):
        code = int(status[1] or status[2])
        return ("refused" if code in (401, 403, 407, 429, 451) else "gone" if code in (404, 410) else "site_error")
    if kind == "JSONDecodeError":
        return "site_answer"
    return "busy" if kind == "OperationalError" and "locked" in said else None


def failed_what(kind, draft, cause) -> str:
    """What failed, by the kind of job; a form's job that was to draft failed at the form's page, or past it."""
    if kind == "tailor_answer" and draft in ("due", "again", "one") and cause not in FORM_CAUSES:
        return DRAFT_FAILED
    return FAILED_WHAT.get(kind, FAILED_ELSE)


def failed_why(job: dict, now: str) -> str:
    """A failed job in two sentences: what failed and why; when, after how many tries, and what it spent (issue 2074)."""
    cause = failed_cause(job["error"])
    what = capital(failed_what(job["kind"], job["payload"].get("draft"), cause))
    at, tries, spent = when_said(job["at"], now), job["attempts"], job["spent"] or 0
    tried = f", after {count(tries, 'try', 'tries')}" if tries else ""
    cost = "nothing was spent" if not spent else f"{'less than $0.01' if spent < 0.005 else money(spent)} was spent"
    return f"{what}: {CAUSE_SAID.get(cause, CAUSE_UNKNOWN)}. It failed{' ' + at if at else ''}{tried}, and {cost}."


def failed_name(job: dict) -> str:
    """The company a failed job is about, else its posting, else the job."""
    return job["company"] or job["title"] or {"ingest_url": "A link you added"}.get(job["kind"]) or WAITS_WHAT.get(job["kind"], "A job")


# What became of a failed job that left the alarm, by the state of its later run
FAILED_DONE = {"done": "it ran again and finished", "failed": "it ran again and failed, which has its own line",
               "needs_input": "it ran again and waits for you on Tonight"}
FAILED_EACH = "If you do nothing, each one's own line says what happens to it."
FAILED_OLD = "it failed over a day ago"


def failed_next(job: dict, *, again: str | None = None, paused: bool = False, unread: bool = False,
                asks_triage: bool = False) -> tuple[str, list[dict]]:
    """(what the code does with a failed job if he does nothing, the end of "If you do nothing, ..."; the buttons of the
    route that starts it again, none where no route does), by its kind (issue 2074, §5). `job` is db.failed_noticed's;
    `again`, what tries a triage (db.triage_again) or an evidence check (`poll`) again with no click; `paused`, the poller
    is; `unread`, the posting is a saved link whose page isn't read; `asks_triage`, that link's add asked for a triage."""
    kind, payload, pid, app = job["kind"], job["payload"], job["posting_id"], job["application"]
    sent = app is not None and app["sent"]
    if kind == "poll_all":
        return (("no check runs until you turn the nightly one on", [knob_action("Open Settings", "poller_paused")]) if paused
                else ("the next nightly check reads the same pages again",
                      [route_action("Check now", "POST", "/api/poll", None, "poll_all")]))
    if kind == "check_open":
        return "the next night's check reads the same postings again. No button starts it", []
    if kind == "discover_company":
        name, url = payload.get("name"), payload.get("url")
        search = [route_action("Search again", "POST", "/api/companies", {"name": name, **({"url": url} if url else {})}, kind)] if name else []
        if job["ats_slug"]:
            return "its jobs are still read from the board it had", search
        if paused or job["company_status"] not in ("active", "needs_review"):
            return "nothing searches for it again until you ask", search
        return "it isn't checked for new jobs until the weekly search finds its board", search
    if kind == "ingest_url":
        paid = "triage_posting" if asks_triage else None   # the read's own successor
        if pid is None:
            url = payload.get("url")
            return "the link stays unread until you add it again", (
                [route_action("Add it again", "POST", "/api/ingest", {"url": url}, "triage_posting")] if url else [])
        if not unread:
            return "nothing is lost: the posting has its description", []
        return "the link stays unread until you ask", [route_action("Read it again", "POST", f"/api/postings/{pid}/read", None, paid)]
    if kind == "triage_posting":
        if job["posting_state"] != "discovered" or unread:
            return "nothing is lost: the posting has moved on since", []
        read = [route_action("Read it now", "POST", f"/api/postings/{pid}/triage", {}, kind)]
        return {"poll": "the next check for new jobs tries it again, within its company's limit for the night",
                "night": "the next night run tries it again, within its company's limit for the night"}.get(
                    again, "the posting stays unread until you ask"), read
    if kind == "check_evidence":
        if again:
            return "the next check for new jobs runs it again. No button starts it alone", []
        return "the posting stays in your lists without this check, and it isn't tried again. If it keeps failing, Jobigent itself needs a fix", []
    if kind in ("tailor_resume", "review_resume", "revise_resume") and sent:
        return "nothing is lost: its application was already sent", []
    if kind == "tailor_resume":
        path, body = (("/api/tailor", {"posting_id": pid}) if not payload.get("skip_knockout") else
                      (f"/api/postings/{pid}/tailor-anyway", {}))
        ready = job["posting_state"] in ("triaged", "queued", "tailored") or (
            job["posting_state"] == "discovered" and job["triage_verdict"] is None and not payload.get("skip_knockout"))
        kept = "it keeps the page it had" if app is not None and app["page"] else "it has no page"
        return f"{kept}, and nothing tailors it again until you ask", (
            [route_action("Tailor again", "POST", path, body, kind)] if ready and pid is not None else [])
    if kind in ("review_resume", "revise_resume"):
        ready = job["posting_state"] == "tailored" and app is not None and app["page"]
        if kind == "review_resume":
            body = {"posting_id": pid, **({"fixes_only": True} if payload.get("fixes_only") else {})}
            return "the page stays as it is, without this review, until you ask", (
                [route_action("Review again", "POST", "/api/review", body, kind)] if ready else [])
        # an empty `fixes` is his words alone; left out, the route would take every usable fix of the review (§5)
        body = {"posting_id": pid, **{k: payload[k] for k in ("fixes", "change") if payload.get(k) is not None}}
        if payload.get("auto"):                      # the one a version page's review starts lands by itself (tailor.AUTO)
            clause = "the page stays as it is, without its review's fixes, until you ask" + (
                ". Revise again uses every fix the review offers, its rewording too, and the new page waits for you to accept it"
                if ready else "")
        else:
            clause = "the page stays as it is, without these changes, until you ask"
        if not ready:
            return clause, []
        from jobagent.agents import tailor           # its PDF imports stay out of every other read
        free = tailor.structural(payload.get("fixes") or [], payload.get("change"))   # code builds it, as the Revise tab says
        return clause, [route_action("Revise again", "POST", "/api/revise", body, None if free else kind)]
    if kind == "research_company":
        then = payload.get("then") if isinstance(payload.get("then"), dict) else None
        if then is not None and then.get("kind") == "tailor_answer":
            clause, buttons = _form_next(app, then.get("payload") or {})
            return ("the form's answers that waited for it aren't drafted until you ask" if buttons else clause), buttons
        return "its site isn't read again until a draft needs it, or you ask", (
            [route_action("Read its site again", "POST", f"/api/companies/{job['company_id']}/research", {})]
            if job["company_id"] is not None else [])
    if kind == "tailor_answer":
        return _form_next(app, payload)
    if kind == "fill_application":
        if sent:
            return "nothing is lost: its application was already sent", []
        fill = [] if app is None or payload.get("submit") is True or job["posting_state"] != "tailored" else [
            route_action("Fill it again", "POST", f"/api/applications/{app['id']}/fill", {}, kind)]
        return "the form isn't sent", fill
    return "nothing runs it again. Jobigent itself needs a fix", []


def _form_next(app: dict | None, payload: dict) -> tuple[str, list[dict]]:
    """failed_next of a form's job: read again for free, the whole form drafted again, or the one question it was on."""
    if app is None:
        return "nothing is lost: its application is gone", []
    if app["sent"]:
        return "nothing is lost: its application was already sent", []
    if app["gone"]:
        return "nothing is lost: the posting has closed", []
    path, draft = f"/api/applications/{app['id']}/form", payload.get("draft")
    see = page_action("Open the form", workspace(app["id"], "form"))
    if draft in ("due", "again"):
        return "no new answers are drafted until you ask", [route_action("Draft again", "POST", f"{path}/draft", {}, "tailor_answer"), see]
    if draft == "one":                               # one he edited, or several at once, only from the form, which asks first
        keys = payload.get("keys") or [payload.get("key")]
        one = keys[0] if len(keys) == 1 and isinstance(keys[0], str) and keys[0] not in app["edited"] else None
        note = {"note": payload["note"]} if payload.get("note") else {}
        return "no new answer is drafted until you ask", [
            *([route_action("Draft it again", "POST", f"{path}/redraft", {"key": one, **note}, "tailor_answer")] if one else []), see]
    return "the form isn't read again until you ask, and nothing is drafted from it", [
        route_action("Read the form again", "POST", f"{path}/read"), see]


def waiting_why(kind: str, job: dict, now: str) -> str:
    """What a job waiting for the day's budget or for the model does, and when it runs (issue 2074)."""
    what, at = WAITS_WHAT.get(job["kind"], "This job"), job["run_after"]
    if job["state"] == "running":
        return f"{what} is being tried now."
    due = f"{when_said(at, now)}" if at and at > now else None
    if kind == "daily_ceiling":
        if at and not due:                           # its time has come, or a batch's answer made room (llm.lift_held_day)
            return f"{what} runs as soon as the server is free."
        if job.get("sooner") and due:                # held only while batch requests are out, and one still is
            return f"{what} runs once a batch is answered, or when the day resets, {due}."
        return f"{what} runs when the day resets{', ' + due if due else ''}."
    return f"{what} is tried again {due if due else 'as soon as the server is free'}."


def sooner_said(jobs: int, sooner: int | None) -> str:
    """What the budget's sentence adds for the jobs held only while the day's batch requests are out, which may go on the
    same day (llm.lift_held_day; issue 2156): "" with none, how many when they aren't all."""
    if not sooner:
        return ""
    return ", or sooner, once a batch is answered" if sooner >= jobs else f", {sooner} of them maybe sooner, once a batch is answered"


def alarm_count(kind: str, data: dict) -> int | None:
    """How many things a notification of this kind is about; None for a kind that is always about one."""
    if kind in ("needs_review", "site_refused"):
        return len(data.get("companies") or [])
    if kind == "open_unknown":
        return len(data.get("postings") or [])
    if kind == "failed_jobs":
        return sum((data.get("by_kind") or {}).values())
    if kind in ("daily_ceiling", "connection_errors"):
        return data.get("jobs")
    return data.get("count") if kind == "unsure_waiting" else None


def alarm_words(alarm: dict, *, now: str, a_night: int) -> dict:
    """An alarm's row on Notifications (issue 2073, §5, GET /api/notifications): {title, body, count, acts}: a title that
    names the thing, or the count and what they are; one line, the names first; how many; and whether there is anything
    for him to do. `now` is a §1 timestamp, `a_night` how many unsure postings a night may read (llm.unsure_per_night)."""
    kind, data = alarm["kind"], alarm["data"] if isinstance(alarm["data"], dict) else {}
    n = alarm_count(kind, data)
    title, body = capital(spaced(kind)), "Open it to see what happened."   # a kind with no words here: none today
    if kind == "needs_review":
        names = [c.get("name") for c in data.get("companies") or [] if isinstance(c, dict)]
        title = f"{names[0]} couldn't be found" if n == 1 else f"{n} companies couldn't be found"
        body = "It isn't checked for new jobs." if n == 1 else f"{names_said(names)}. They aren't checked for new jobs."
    elif kind == "site_refused":
        names = [c.get("name") for c in data.get("companies") or [] if isinstance(c, dict)]
        title = f"{names[0]}: its careers site refuses to be read" if n == 1 else f"{n} careers sites refuse to be read"
        body = "Its new jobs aren't being picked up." if n == 1 else f"{names_said(names)}. Their new jobs aren't being picked up."
    elif kind == "failed_jobs":
        groups = failed_groups(data)
        if n == 1 and groups:
            one = groups[0]
            title = headed(one["company"], failed_what(one["kind"], one.get("draft"), one.get("cause")))
            body = " ".join(filter(None, [f"{one['title']}." if one["title"] else "",
                                          f"It failed {when_said(one['at'], now)}, after its last try."]))
        else:
            title = f"{n} jobs failed since yesterday"
            body = f"{names_said([g['company'] for g in groups] or []) or 'None was for one company'}."
    elif kind == "empty_board":
        title = headed(data.get("name"), f"no jobs listed for {count(data.get('empty_streak') or 0, 'night')}")
        body = ("Its jobs page gave an error, so its address may have changed." if data.get("error") else
                "Either it has none, or its address changed.")
    elif kind == "stale_poll":
        title = "No check for new jobs in 36 hours"
        last = when_said(data.get("last_finished_at"), now)
        body = f"The last one finished {last}." if last else "None has ever finished."
    elif kind == "poller_paused":
        title, body = "The nightly check for new jobs is off", "No new postings arrive until you turn it on."
    elif kind == "seed_error":
        title = "One line of your company list was skipped"
        body = f'"{data.get("text")}": {seed_why(data.get("error"))}.'
    elif kind == "open_unknown":
        rows = [p for p in data.get("postings") or [] if isinstance(p, dict)]
        if n == 1:
            title = headed(rows[0].get("company"), "a posting may have closed")
            body = f"{rows[0].get('title') or 'Its page'}. The nightly check couldn't read it."
        else:
            title = f"{n} postings may have closed"
            body = f"{names_said([p.get('company') or p.get('title') for p in rows]) or 'Their companies have no names'}."
    elif kind == "unsure_waiting":
        title = f"{count(n or 0, 'posting')} {'has' if n == 1 else 'have'} waited {count(data.get('oldest_days') or 0, 'day')} to be read"
        body = f"{a_night or 'None'} {'is' if a_night == 1 else 'are'} read a night."
    elif kind == "daily_ceiling":
        title = f"Today's budget is used: {count(n or 0, 'job')} {'waits' if n == 1 else 'wait'}"
        body = f"{'It runs on its own' if n == 1 else 'They run on their own'} when the day resets{reset_said(data)}{sooner_said(n or 0, data.get('sooner'))}."
    elif kind == "wrong_note":
        title, body = f"You marked {note_item(alarm['title'], data.get('item'))} as wrong", note_quoted(data.get("note"))
    elif kind == "backup_failed":
        title = "Last night's backup didn't leave the server"
        body = BACKUP_WHY.get(data.get("reason"), BACKUP_WHY_ELSE)
    elif kind == "yc_stopped":
        title, body = "YC pages stopped answering", AGAIN_ALONE
    elif kind == "connection_errors":
        title, body = f"The model can't be reached: {count(n or 0, 'job')} {'waits' if n == 1 else 'wait'}", AGAIN_ALONE
    elif kind == "ui_build_missing":
        title = "This console isn't built on the server"
        body = "Nothing to do: the next update builds it."
    return {"title": title, "body": body, "count": n, "acts": kind not in NOTHING_TO_DO}


def reset_said(data: dict) -> str:
    """", at 4:00 PM": when the day's budget resets, in his clock."""
    try:
        at = dt.datetime.strptime(data.get("run_after"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return ""
    return f", at {clock_said(at.astimezone(PACIFIC))}"


def opened(what: str, nothing: str | None, *actions: dict) -> dict:
    return {"what_said": what, "if_nothing_said": nothing, "actions": list(actions)}


def alarm_opened(alarm: dict, *, now: str, a_night: int, n: int | None = None, oldest: dict | None = None,
                 nothing: str | None = None) -> dict:
    """What an opened alarm says (issue 2073, §5, GET /api/notifications/:id): {what_said, if_nothing_said, actions}, each
    sentence true of the code, the actions the whole notification's. `n`, how many of a group still wait; `oldest`, the
    unsure posting that has waited longest, {title, company}; `nothing`, the failed jobs' sentence, which their items give."""
    kind, data = alarm["kind"], alarm["data"] if isinstance(alarm["data"], dict) else {}
    words = alarm_words(alarm, now=now, a_night=a_night)
    n = words["count"] if n is None else n
    one = n == 1
    if kind == "needs_review":
        what = "This one isn't checked for new jobs." if one else f"These {small(n)} aren't checked for new jobs."
        return opened(what, f"If you do nothing, {'it stays' if one else 'they stay'} unchecked, unless the weekly search "
                            f"finds {'it' if one else 'them'}.")
    if kind == "site_refused":
        what = ("This company's careers site answered with an error on 3 days or more, so its new jobs aren't being picked up."
                if one else f"The careers sites of these {small(n)} answered with an error on 3 days or more, so their new "
                            "jobs aren't being picked up.")
        return opened(what, f"If you do nothing, the weekly search tries {'it' if one else 'them'} again, and no new job of "
                            "theirs is found until it finds their jobs board.")
    if kind == "failed_jobs":
        what = "This job failed, and its tries are spent." if one else f"These {small(n)} jobs failed, and their tries are spent."
        return opened(what, nothing or FAILED_EACH)
    if kind == "empty_board":
        nights = count(data.get("empty_streak") or 0, "night")
        what = (f"Its jobs page gave an error, and {nights} went by with no jobs read from it." if data.get("error") else
                f"Its jobs page has listed no jobs for {nights}. A wrong address looks the same as no openings.")
        return opened(what, "If you do nothing, the page is read again every night, and no new job of theirs is found while "
                            "it lists none.")
    if kind == "stale_poll":
        return opened(f"No check for new jobs has finished in 36 hours. {words['body']}",
                      "If you do nothing, no new postings arrive until one runs.",
                      route_action("Check now", "POST", "/api/poll", None, "poll_all"))
    if kind == "poller_paused":
        return opened("The nightly check for new jobs is turned off.", "If you do nothing, no new postings arrive.",
                      route_action("Turn it on", "PUT", "/api/settings/poller_paused", {"value": False}))
    if kind == "seed_error":
        return opened(f"Line {data.get('line')} of your company list was skipped: {seed_why(data.get('error'))}.",
                      "If you do nothing, every nightly check skips it again.")
    if kind == "open_unknown":
        what = ("The nightly check couldn't tell whether this posting is still open." if one else
                f"The nightly check couldn't tell whether these {small(n)} postings are still open.")
        return opened(what, f"If you do nothing, {'it stays' if one else 'they stay'} in your lists as open, and the check "
                            f"reads {'it' if one else 'them'} again each night.")
    if kind == "unsure_waiting":
        named = f"{oldest['title'] or 'a posting'}{' at ' + oldest['company'] if oldest['company'] else ''}, has" if oldest else "has"
        what = (f"{count(n or 0, 'posting')} {'waits' if one else 'wait'} to be read, since the title alone didn't say whether "
                f"{'it fits' if one else 'they fit'}. The oldest{', ' if oldest else ' '}{named} waited "
                f"{count(data.get('oldest_days') or 0, 'day')}.")
        return opened(what, f"If you do nothing, at most {a_night} {'is' if a_night == 1 else 'are'} read a night." if a_night
                      else "If you do nothing, none is read.", knob_action("Open Settings", ALARM_KNOBS[kind]))
    if kind == "daily_ceiling":
        return opened(f"The day's budget for the model is used, so {count(n or 0, 'job')} {'waits' if one else 'wait'}.",
                      f"If you do nothing, {'it runs on its own' if one else 'they run on their own'} when the day "
                      f"resets{reset_said(data)}{sooner_said(n or 0, data.get('sooner'))}.", knob_action("Raise the limit", ALARM_KNOBS[kind]))
    if kind == "wrong_note":
        return opened(f"{words['title']}. Fix it in {note_place_said(data.get('item'))}, then clear the note.",
                      "If you do nothing, it stays in use as it is.")
    if kind == "backup_failed":
        newest = when_said(data.get("newest"), now)
        kept = f"The newest good copy there is from {newest}." if newest else "No good copy is known to be there."
        since = f"everything since {newest}" if newest else "everything"
        return opened(f"The backup was made, but its copy didn't reach Google Drive. {kept}" if data.get("reason") !=
                      "no room on the server" else f"The server had no room to make the copy for Google Drive. {kept}",
                      f"If you do nothing and it fails again tonight, losing the server's disk would lose {since}.")
    if kind == "yc_stopped":
        since = when_said(data.get("at"), now)
        return opened(f"YC refused to be read{' ' + since if since else ''}, so its companies' jobs pages are left alone for now.",
                      "Nothing to do: the next check for new jobs tries them again.")
    if kind == "connection_errors":
        return opened(f"The server couldn't reach the model, so {count(n or 0, 'job')} {'waits' if one else 'wait'}.",
                      f"Nothing to do: {'it tries' if one else 'they try'} again on {'its' if one else 'their'} own.")
    if kind == "ui_build_missing":
        return opened("The files of this console aren't on the server, so the classic console answers in its place. To build "
                      "them by hand, run `npm --prefix ui ci`, then `npm --prefix ui run build`, in the server's checkout.",
                      "Nothing to do: the next update builds it.")
    return opened(words["body"], None)


def knob_action(label: str, knob: str) -> dict:
    """Settings, opened at one setting (docs/console/add.md, Arriving at one)."""
    return page_action(label, f"{SETTINGS_PAGE}?at={knob}")


# What an opened notification says once it no longer stands, by the alarm's kind; any other id's is GONE_SAID (issue 2073)
GONE_SAID = "This is over: nothing here waits for you any more."
ALARM_GONE = {
    "needs_review": "None of these waits any more: each was found, or you stopped following it.",
    "site_refused": "None of these refuses any more: each site was read, its board was found, or you stopped following it.",
    "failed_jobs": "This is over: it ran again since, its posting was archived, or it failed over a day ago.",
    "empty_board": "This is over: its jobs page is no longer an empty one you follow.",
    "stale_poll": "A check for new jobs has finished since.",
    "poller_paused": "The nightly check for new jobs is on again.",
    "seed_error": "The last check read your company list without skipping this line.",
    "open_unknown": "None of these is in doubt any more.",
    "unsure_waiting": "None has waited that long any more.",
    "daily_ceiling": "No job waits for the day's budget any more.",
    "wrong_note": "You cleared this note.",
    "backup_failed": "A copy of the backup has left the server since.",
    "yc_stopped": "YC's pages are tried again since.",
    "connection_errors": "No job waits for the model any more.",
    "ui_build_missing": "This console is built on the server again.",
}
JOB_GONE = {"done": "It ran again and finished.", "queued": "It waits to run again.", "running": "It is running again.",
            "waiting": "It is running again.", "held": "It is held, and runs later.", "dismissed": "It was dismissed.",
            "failed": "It ran again and failed.", "needs_input": "It ran again and stopped again: the newer notification says why."}
SENT_GONE = "It was sent."
IF_PARKED = "If you do nothing, it waits here and on Tonight."
IF_FILLED = "If you do nothing, it isn't sent."
IF_WENT = "If you do nothing, it isn't marked sent."


# One item of an opened notification

FIND_IT = "Find it"
USE_LINK = "Use this link"
LINK_LABEL = "Careers page link"
NEW_LINK_LABEL = "New careers page link"
LOOKING = "Looking now"


def notice_item(key: str, name: str, *, why: str | None = None, sub: str | None = None, state: str = "open",
                done: str | None = None, link: str | None = None, url: str | None = None, input: dict | None = None,
                actions=(), raw: str | None = None) -> dict:
    """One thing an opened notification is about (contract.NoticeItem): a done one keeps its line alone."""
    if state == "done":
        why = sub = url = input = raw = None
        actions = ()
    return {"key": key, "name": name, "sub_said": sub, "why_said": why, "state": state, "done_said": done, "link": link,
            "url": url, "input": input, "actions": list(actions), "raw": raw}


def link_box(label: str, button: str, name: str) -> dict:
    """A box for a company's careers link, its button adding the company again with it (POST /api/companies)."""
    return {"label": label, "field": "url",
            "action": route_action(button, "POST", "/api/companies", {"name": name, "url": ""}, "discover_company")}


def drop_action(label: str, company_id: int) -> dict:
    return route_action(label, "POST", f"/api/companies/{company_id}/drop")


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
