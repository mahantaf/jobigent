"""
The Settings page's knobs (issue 178): every `policy:` knob in its group, the value in force and where it comes from,
and the console's changes to them, kept in the database and laid over the profile's `policy:` by `llm.policy()`.
Implements docs/architecture.md §6 (Settings) and §7 (The console's settings).

Nothing here writes config/profile.yaml: a change is a `setting` row, Reset drops it, and every one is logged in
`setting_change`. Nothing outside `policy:` is read or shown.
"""

import copy
import os
import sqlite3

from jobagent import db, deadline, fields, gate, jobs, llm, questions, worker, writer
from jobagent.agents import apply, tailor

RULE_8_CAPS = ("discover_iterations", "apply_actions", "tailor_passes", "max_tailor_escalations")   # CLAUDE.md rule 8
READ_ONLY = (*RULE_8_CAPS, "prices")                 # shown, never changed from the console (§6)
AUTO = ("poller_paused", "poll_triage", "night_poller", "add_triage", "jev_before_triage", "title_read", "evidence_check",
        "review_in_tailor", "fixes_mode", "batch", "day_batch")
PER_PROMPT = ("models", "effort", "thinking", "max_tokens")   # a Models row's cells, one prompt each
SPENDING = ("daily_cost_ceiling", "console_overdraft", "nightly_budget", "tailors_per_minute", "credit_amount",
            "credit_since")   # and token_ceiling, one row per job kind
KEYED_BY_KIND = ("token_ceiling",)
KEYED_BY_PROMPT = (*PER_PROMPT, "cache_ttl")
GROUPS = (("auto", "What runs by itself"), ("models", "Models"), ("spending", "Spending"),
          ("other", "Everything else"), ("fixed", "Read only"))


def backup_off_server_errors(pol: dict) -> list[str]:
    """policy.backup_off_server's error in the start check's words, [] when absent or a boolean (issue 702)."""
    value = pol.get("backup_off_server")
    return [] if value is None or isinstance(value, bool) else [f"backup_off_server ({value!r}, not true or false)"]


def backup_off_server(pol: dict) -> bool:
    """policy.backup_off_server, absent being true: does the nightly backup copy off the server (issue 702)."""
    return pol.get("backup_off_server", True) is not False


# Knobs checked where they run, not at start (§7): each shown and changed here like any other, its own check refusing
# a value (`checked`). policy.yc_interest_words, issue 714, the YC answer's word limit (apply.yc_interest_words);
# policy.letter_writer, issue 740, the writer of a cover letter under answer_writer topics, and under mindset (issue
# 971), which drafts the letter first in a call of its own (tailor.letter_writer), and its value mindset (issue 972);
# policy.backup_off_server, issue 702, the nightly backup's copy to Drive, which install-schedule's drop-in for the
# backup unit carries (cli.backup_drop_in).
# policy.outside_reader, issue 1197, the outside reader of the whole-text writer: shown here as these are, and checked
# at start by llm.knob_errors (llm.outside_reader_errors), so no profile, the test profile included, needs to set it;
# policy.outside_reader_zdr, issue 1207, whether its request asks zero data retention, checked there too.
# policy.letter_review, issue 1324, whether a cover letter of the whole-text writer is reviewed and mended or is its
# first draft (writer.letter_review_errors where it runs and here).
# policy.jev_deadline, issue 1377, the deadline read: off, report or decide (deadline.mode_errors where it runs and here).
WHERE_RUN = {"yc_interest_words": int, "letter_writer": str, "backup_off_server": bool, "outside_reader": str,
             "outside_reader_zdr": bool, "letter_review": str, "jev_deadline": str}
WHERE_RUN_ERRORS = (apply.yc_interest_words_errors, tailor.letter_writer_errors, backup_off_server_errors,
                    writer.letter_review_errors, deadline.mode_errors)

# What an absent optional knob means (§7): the value in force when neither the file nor the console sets it.
DEFAULTS = {"nightly_budget": None, "overnight_start": None, "poller_paused": False, "thinking": {}, "review_engine": "v1",
            "review_reading": "plain", "requirement_escalation": True, "requirement_core_votes": 1, "tailor_mode": "bank",
            "tailor_select": "variant", "answer_skip_companies": [], "batch": False, "day_batch": False, "batch_wait": llm.BATCH_WAIT,
            "batch_cutoff": llm.BATCH_CUTOFF, "evidence_check": True, "poll_triage": True,
            "requirement_lines_mode": "full", "review_votes": 3, "add_triage": "tonight", "brief": [],
            "night_poller": False, "fixes_mode": "ask", "voice_threshold": llm.VOICE_THRESHOLD,
            "voice_reader_threshold": llm.VOICE_READER_THRESHOLD, "voice_rules_threshold": llm.VOICE_RULES_THRESHOLD,
            "draft_reader_threshold": llm.DRAFT_READER_THRESHOLD,
            "by_hand_companies": [],
            "tailors_per_minute": llm.TAILORS_PER_MINUTE, "jev_before_triage": True, "credit_amount": None,
            "credit_since": None, "jev_gate": {}, "jev_fields": "report", "answers_optional": "answer",
            "answers_extra": "left", "research_days": llm.RESEARCH_DAYS,
            "supported_threshold": llm.SUPPORTED_THRESHOLD, "yc_interest_words": apply.YC_WORDS,
            "letter_writer": "stories", "backup_off_server": True, "letter_plan": "off",
            "letter_claim_place": "second", "letter_reads": "two", "letter_plan_check": "report",
            "triage_per_company": llm.TRIAGE_PER_COMPANY, "draft_on_land": "read", "review_on_land": "ask", "outside_reader": None,
            "outside_reader_zdr": True, "letter_review": "off", "jev_deadline": "off", "title_read": "off",
            "jev_unsure_per_night": llm.UNSURE_PER_NIGHT, "plan_spares": False, "plan_from": "extractor"}

# One line on what each knob does, from §7 and the sections it names.
LINES = {
    "outside_reader": ("Runs nothing since issue 1273: the outside reader became the writer's reviewer, which reads "
                       "every drafted letter and answer on models.read_outside whatever this says. Still checked: report "
                       "needs models.read_outside, its price and its max_tokens (§2.6, §7)."),
    "letter_review": ("A cover letter of the whole-text writer: off, it is the writer's first draft, checked for facts "
                      "and the long dash and shown with the other checks' notes, never reviewed or mended; on, the "
                      "reviewer reads it and the mend pass runs, as for the answers (§2.6, §7)."),
    "outside_reader_zdr": ("The reviewer's request asks the gateway for zero data retention. With it the gateway "
                           "skips the OpenAI key you added in Vercel and bills its own credit; false asks none, so the "
                           "call runs on your key (§3, §7)."),
    "jev_deadline": ("Jev reads the last day to apply from each posting's description: off, nothing read; report, "
                     "read and kept, nothing archived; decide, a posting whose deadline has passed is archived (§2.3)."),
    "max_applications_per_company": "Applications per company the queue admits (§2.5).",
    "second_must_differ_by_variant": "A second application at one company must use another variant (§2.5).",
    "reapply_cooldown_days": "Days before a company's posting is admitted again after an application (§2.5).",
    "submit_mode_default": "How an application is submitted unless you choose: auto, parked or manual (§2.7).",
    "max_tailor_escalations": "Rule 8: tailor escalations an application may make before it parks (§2.7).",
    "empty_streak_alarm": "Nights a board may return nothing before the alarm is raised (rule 7, §2.3).",
    "yoe_flag_threshold": "Years of experience asked above which triage flags the row, never rejects it (rule 1, §2.4).",
    "discover_iterations": "Rule 8: the Discovery Agent's iteration cap (§2.2).",
    "apply_actions": "Rule 8: the Application Agent's action cap (§2.7).",
    "tailor_passes": "Rule 8: the tailor's revision passes (§2.6).",
    "review_in_tailor": "Run the recruiter review inside the tailor loop (§2.6).",
    "fixes_mode": ("When the review writes its fixes: ask, only when you click Ask for fixes; auto, on every page they "
                   "could move (§2.6)."),
    "page_read": "What the page read may do to a page: report, gate or skip (§2.6).",
    "rewrites": "May the tailor rewrite a bank bullet (§2.6).",
    "token_ceiling": "Tokens all model calls in one job may use, by job kind; the name reader's checks are outside it (§2.1).",
    "models": "The model each prompt's calls run on (§3).",
    "max_tokens": "The API's limit on one reply, thinking included, by prompt (§3).",
    "effort": "The effort each prompt sends; none sends none (§3).",
    "cache_ttl": "How long a prompt's cached block lives, 5m or 1h; none is the API's 5m (§3).",
    "daily_cost_ceiling": "Dollars per UTC day every call together may spend (§2.1, Budget).",
    "console_overdraft": "Dollars per UTC day console work may spend past the day's ceiling (§2.1, Budget).",
    "prices": "Dollars per million tokens for each model, Anthropic's published rates (§7).",
    "nightly_budget": ("Dollars per night for overnight jobs, read only while the Nightly switch was never saved; the "
                       "night's budget and window are the switch's, set through it (§2.1)."),
    "credit_amount": ("Dollars of API credit you entered, for Credit left; set with credit_since, the two together "
                      "or neither (§5, GET /api/costs)."),
    "credit_since": ("The day you entered credit_amount, YYYY-MM-DD: Credit left counts every Anthropic call from that "
                     "UTC day on (§5)."),
    "overnight_start": "Unused since the Nightly switch; still checked when present (§7).",
    "poller_paused": "Stop the nightly poll and Run poll now; no new posting is found (§2.3).",
    "thinking": "A prompt's pinned thinking mode, adaptive or between_tools; none sends none (§3).",
    "review_engine": "The engine a review runs: v1, v2 or typed (§2.6).",
    "review_reading": "The v2 score a verdict reads: plain, cautious or hopeful (§2.6).",
    "requirement_escalation": "Ask the escalation model about split votes in requirement extraction (§2.6).",
    "requirement_core_votes": "How many times the items call asks each item's core: 1 or 3 (§2.6).",
    "tailor_mode": "The tailor's mode: bank or facts (§2.6).",
    "tailor_select": "How the bank mode builds a page: variant, plan, or version, your version as it stands, then revised in code from its review (§2.6).",
    "plan_spares": ("Ask the plan for spare bullets, which code adds when page 2 comes out short instead of planning the "
                    "page again, and for a reply without what code prints itself; off sends today's request (§2.6)."),
    "plan_from": ("Whose requirement list the plan reads: extractor, extracted first where the posting has none; triage, "
                  "triage's own rows, with no extraction call and no must-have check. Read only while tailor_select is "
                  "plan (§2.6)."),
    "answer_skip_companies": "Companies whose forms are read and listed but never drafted (§2.6).",
    "by_hand_companies": ("Companies you apply to yourself, in priority order: triaged, picked, tailored, reviewed and "
                          "their form questions drafted like any company, their queue rows colored with their place on "
                          "the list, their forms never filled by the pipeline (§2.1, §6)."),
    "batch": "An overnight call waits for the night's next batch, at half price (§2.1, Batches, day and night).",
    "day_batch": "A day job's call waits a few minutes for a batch, at half price; Now sends it at once (§2.1, Batches, day and night).",
    "batch_wait": "Minutes a batch may run before it is canceled (§2.1).",
    "batch_cutoff": "Minutes before the night ends from which overnight calls go at the standard price (§2.1).",
    "jev_before_triage": ("Ask Jev about each posting gate 1 passed, before its triage, and skip what a category of "
                 "jev_gate.md rejects, with no Claude call (§2.4)."),
    "title_read": ("Who decides on a title: off, Python's title rules, as today; report, the same, with Jev's answers, "
                   "Haiku's read of the description and the skip each would have made kept on each triage; decide, Jev "
                   "and Haiku decide, and Python's title rules no longer skip for platform, associate, machine "
                   "learning, Member of Technical Staff, cloud or infrastructure. Under report and "
                   "decide the triage lane's start already needs its lines: posting_read's models and max_tokens, its "
                   "model's price and Jev's (§2.4, §7)."),
    "jev_unsure_per_night": ("Postings the title read left unsure that may be triaged a night, 0 being none. The "
                             "rest wait for a later night. It holds only while title_read is decide (§2.4, §7)."),
    "jev_gate": ("Each jev_gate.md block that reads the description, its mode, add or report, and its threshold; "
                 "absent, add at 0.90: a posting it reads as a yes is skipped with no Claude call (§2.4)."),
    "jev_fields": ("Who decides what each field of a form asks for: off, the word patterns, and Jev isn't asked; report, "
                   "the word patterns, with Jev's read kept beside each field; decide, Jev's read. Fill this "
                   "form, the fill on the server and the form read all follow decide (§2.7)."),
    "evidence_check": "Run the evidence check's model call after triage; off ends each check unread (§2.4).",
    "poll_triage": "Triage and check what a poll or a discovery stores; off runs gate 1 alone (§2.3).",
    "night_poller": ("Let the night triage the poller's newest postings, 20 at a time, once your own are done; each "
                     "batch's pages come before the next (§2.1, Overnight)."),
    "requirement_lines_mode": "How requirement_lines votes: full or lean (§2.6).",
    "review_votes": "How the typed review's voted questions vote: adaptive or 3 (§2.6).",
    "add_triage": "What a one-click Add does about triage: now, tonight, or never, added untriaged (§5).",
    "tailors_per_minute": ("Tailors Tailor, Tailor anyway and a pasted posting may queue together in any minute; past it "
                           "they are refused, and 0 refuses every one (§5)."),
    "brief": "Prompts whose replies leave out each explanation written after its answer (#133, §3).",
    "voice_threshold": ("A drafted answer or cover letter whose voice score is above this goes to the edit pass, until "
                        "the blind test's labels set it (§4, §2.6)."),
    "answers_optional": ("An optional form question that asks something specific: answer, drafted when what you gave "
                         "can answer it, never parking the application; skip, left to you (§2.6)."),
    "draft_on_land": ("What a landed page does with its form: read, the form is read and its questions listed, drafted "
                      "only when you click Draft; draft, its questions are drafted too, as before (§2.6)."),
    "review_on_land": "Review a page as it lands, or only when you ask.",
    "answers_extra": ("An optional \"anything else\" question: left, not drafted; starting_point, a marked starting "
                      "point where one of your interests answers it (§2.6)."),
    "triage_per_company": ("A company's postings triaged a night by the night's run, a poll or a discovery, its best "
                           "first; the rest wait for a later night, or are archived once the company is full (§2.4)."),
    "research_days": ("Days a company's research, the pages of its own site, is reused before a draft reads the site "
                      "again (§2.6)."),
    "supported_threshold": ("A company note Jev reads as supported by its quote under this probability is dropped "
                            "(§2.6)."),
    "yc_interest_words": ("Words at most in the answer to YC's standard question, \"Why are you interested in\" the "
                          "company, drafted for every YC posting (§2.6)."),
    "letter_writer": ("The writer that drafts a cover letter while answer_writer is topics, mindset or whole: stories, "
                      "your story bank, or topics, your topics file; or mindset, under answer_writer mindset only, a "
                      "read of the job and a plan that opens on your opening and ends on your closing; or whole, under "
                      "answer_writer whole only, the whole-text writer, which divides your material between the letter "
                      "and the answers; or onecall, under answer_writer topics, mindset or whole, the letter in one call, read "
                      "for its facts and its reading by a model of another maker and revised once; every other "
                      "question is drafted by answer_writer (§2.6)."),
    "letter_plan": ("The cover letter's plan, which line of the role's work it leads with and which of your topics "
                    "answers it: off, none; report, made and stored beside the letter, written as today; on, the "
                    "writer follows it once its build lands, until then as report (§2.6)."),
    "letter_claim_place": ("Where a planned letter says what you bring: second, right after the opening; last, at "
                           "the end, as in your own letters (§2.6)."),
    "letter_reads": ("The mindset writer's reads: two, the mindset and then the judgment in two calls; one, both in one "
                     "call. Nothing live reads it until the mindset writer's third build (§2.6)."),
    "letter_plan_check": ("What Jev's marks on the mindset writer's plan do: report, the plan is kept and shown with its "
                          "marks and nothing stops; stop, a marked plan stops its letter once the writer's third build "
                          "reads it (§2.6)."),
    "backup_off_server": ("The nightly backup's copy to Google Drive; off pauses it, from the next install-schedule "
                          "on the live checkout, and the morning report says it is paused (§8)."),
    "voice_reader_threshold": ("A sentence of the model's own that the second reader, Jev, gives \"an AI assistant\" at "
                               "this probability or above goes to the edit pass (§2.6)."),
    "voice_rules_threshold": ("A sentence of a drafted answer or cover letter that Jev reads as breaking one of your voice "
                              "rules at this probability or above fails that rule, until your labels move it (§4, §2.6)."),
    "draft_reader_threshold": ("A drafted answer or cover letter that the draft reader, Jev, reads as breaking one of its "
                               "checks at this probability or above is rewritten, edited or marked (§2.6)."),
}

# A knob's line in plain words, shown above its name, where the user asked for one (issue 324, §6); every other row's is None.
PLAIN = {
    "poller_paused": "Pause the poller: no new postings are fetched.",
    "night_poller": "At night, after yours, triage and tailor the poller's postings, 20 at a time, best first.",
}

# The choices a knob takes, where the start check names them (§7); a model is one `prices` names, read per view.
CHOICES = {"page_read": llm.PAGE_READ_MODES, "review_engine": llm.ENGINES, "review_reading": llm.READINGS,
           "tailor_mode": llm.TAILOR_MODES, "tailor_select": llm.TAILOR_SELECTS, "plan_from": llm.PLAN_FROMS, "requirement_core_votes": llm.CORE_VOTES,
           "requirement_lines_mode": llm.LINES_MODES, "review_votes": llm.REVIEW_VOTES, "add_triage": llm.ADD_TRIAGES,
           "fixes_mode": llm.FIXES_MODES, "draft_on_land": llm.DRAFT_ON_LAND, "review_on_land": llm.REVIEW_ON_LAND, "jev_fields": fields.MODES, "answers_optional": questions.ANSWERS_OPTIONAL,
           "answers_extra": questions.ANSWERS_EXTRA, "letter_writer": tailor.LETTER_WRITERS,
           "letter_plan": questions.LETTER_PLANS, "letter_claim_place": questions.CLAIM_PLACES,
           "letter_reads": llm.LETTER_READS, "letter_plan_check": llm.PLAN_CHECKS,
           "outside_reader": (*llm.OUTSIDE_READERS, None), "letter_review": writer.LETTER_REVIEWS,
           "jev_deadline": deadline.MODES, "title_read": gate.TITLE_READS,
           "effort": (*llm.EFFORTS, None), "thinking": (*llm.THINKING, None), "cache_ttl": (*llm.CACHE_TTLS, None)}

FIXED = "{knob} is CLAUDE.md rule 8's cap, so it is never changed from the console."
PRICED = "prices are Anthropic's published rates, kept in the profile: never changed from the console."
NOT_A_KNOB = "{knob} is not a §7 knob."
WHOLE_BLOCK = "{knob} is set one entry at a time, as {knob}.<name>."
NO_SUCH_ENTRY = "{knob}: {block} has no entry {entry!r}: {what}."
NOTHING_SET = "{knob} has no console value to reset."
PROFILE_ONLY = ("jev_gate is set in the profile, a block at a time, to report or a higher threshold (§2.4, Jev reads "
                "the description): never changed from the console.")
ON_THE_SWITCH = ("The night's budget is the Nightly switch's: change it there. nightly_budget is read only while the switch "
                 "was never saved (§2.1).")
FIELDS_PROFILE_ONLY = ("jev_fields is set in the profile, off, report or decide (§2.7, Jev's read of a form): never "
                       "changed from the console.")


class Refused(ValueError):
    """A change or a reset the start check, or the page's own rules, refuse: its words are the 422's detail."""


def knobs() -> dict:
    """Every top-level §7 knob and its type, required first, then those checked where they run (§7)."""
    return {**llm.KNOBS, **llm.OPTIONAL, **WHERE_RUN}


def prompts() -> list[str]:
    """The prompts of §3, one per file, but the decision prompts, which take no model or max_tokens entry (§3, Decisions),
    and the outside one, read_text, whose model and max_tokens are read_outside's lines (llm.REVIEW_LINE, issue 1273):
    that row stands under read_outside's name."""
    # The folder's names, one listing, and the list worked out again only when they change (issue 1389): the Settings
    # page asks this once a knob, and a glob for each was most of its time
    key = (frozenset(os.listdir(llm.PROMPTS)), frozenset(llm.DECISION_PROMPTS), frozenset(llm.OUTSIDE_PROMPTS),
           llm.REVIEW_LINE)
    if _PROMPTS[0] != key:
        names = {p.stem for p in llm.PROMPTS.glob("*.md") if p.stem not in llm.DECISION_PROMPTS}
        _PROMPTS[:] = [key, sorted((names - set(llm.OUTSIDE_PROMPTS)) | {llm.REVIEW_LINE})]
    return list(_PROMPTS[1])


_PROMPTS: list = [None, []]                          # the folder's names and its prompts, worked out once a change (#1389)


def refusal(knob: str, named: list[str] | None = None) -> str | None:
    """Why `knob` can never be changed from the console, or None: a name outside §7, a rule 8 cap, prices, a whole
    keyed block, the night's budget (the Nightly switch's, issue 1502), or an entry no prompt or job kind has (§6). `named`, `prompts()` as its caller
    has read it, else read here."""
    block, dot, entry = knob.partition(".")
    if block not in knobs():
        return NOT_A_KNOB.format(knob=knob)
    if block in RULE_8_CAPS:
        return FIXED.format(knob=block)
    if block == "prices":
        return PRICED
    if block == "jev_gate":
        return PROFILE_ONLY
    if block == "jev_fields":
        return FIELDS_PROFILE_ONLY
    if block == "nightly_budget":                    # one control for the night's budget (issue 1502)
        return ON_THE_SWITCH
    keyed = block in KEYED_BY_KIND or block in KEYED_BY_PROMPT
    if keyed and not dot:
        return WHOLE_BLOCK.format(knob=block)
    if not keyed and dot:
        return NOT_A_KNOB.format(knob=knob)
    if block in KEYED_BY_KIND and entry not in jobs.KINDS:
        return NO_SUCH_ENTRY.format(knob=knob, block=block, entry=entry, what="not a job kind")
    if block in KEYED_BY_PROMPT and entry not in (prompts() if named is None else named):
        return NO_SUCH_ENTRY.format(knob=knob, block=block, entry=entry, what="no such prompt")
    return None


def laid_over(file: dict, values: dict) -> dict:
    """The file's policy with these console values laid over it (§7)."""
    return llm.laid(copy.deepcopy(file), llm.as_layer(values))


def in_force(pol: dict, knob: str):
    """The value `knob` has in `pol`, an absent one reading as its default (None where there is none)."""
    block, _, entry = knob.partition(".")
    if entry:
        found = pol.get(block)
        return found.get(entry) if isinstance(found, dict) else None
    return pol.get(block, DEFAULTS.get(block))


def present(pol: dict, knob: str) -> bool:
    block, _, entry = knob.partition(".")
    return (isinstance(pol.get(block), dict) and entry in pol[block]) if entry else block in pol


def checked(pol: dict) -> list[str]:
    """The start check's words for a policy: `llm.knob_errors`, and Jev's price while jev_before_triage is on
    (`llm.jev_price_errors`, issue 528), and the lines title_read report or decide needs
    (`worker.title_read_line_errors`, issue 1748), so switching either on here without them is refused as the triage
    lane's start would be; then the words of each knob checked where it runs (WHERE_RUN_ERRORS)."""
    found = (llm.knob_errors(pol) + llm.jev_price_errors(pol) + worker.title_read_line_errors(pol)
             + [e for check in WHERE_RUN_ERRORS for e in check(pol)])
    return list(dict.fromkeys(found))                # letter_writer whole's refusal is both kinds' (issue 1167)


def errors_of(file: dict, values: dict, knob: str, before: list[str]) -> list[str]:
    """The start check's words (`checked`) for the policy with `values` laid over the file: each error it didn't have
    before, and each naming `knob` itself."""
    def names_knob(error):
        name = error.split(" (")[0]
        return name == knob or name.startswith(knob + ".")
    return [e for e in checked(laid_over(file, values)) if e not in before or names_knob(e)]


def change(conn: sqlite3.Connection, knob: str, value) -> None:
    """PUT /api/settings/{knob} (§5, §6): checked as the worker's start check checks the profile, then saved and
    logged with the value in force before it. Refused raises with the check's words; nothing is written then."""
    if why := refusal(knob):
        raise Refused(why)
    file, values = llm.file_policy(), db.settings(conn)
    before = checked(laid_over(file, values))
    if errors := errors_of(file, {**values, knob: value}, knob, before):
        raise Refused(f"{knob} not changed: {'; '.join(errors)}")
    db.save_setting(conn, knob, value, in_force(laid_over(file, values), knob))


def reset(conn: sqlite3.Connection, knob: str) -> None:
    """POST /api/settings/{knob}/reset (§5, §6): the console's value dropped, so the file's (or the default) is in force
    again, and logged. `refusal` isn't asked: an older console value of a knob it now refuses, as the night's budget, can
    still be dropped (issue 1554). LookupError when the console set nothing; Refused when the start check would then refuse the
    policy, naming why."""
    file, values = llm.file_policy(), db.settings(conn)
    if knob not in values:
        raise LookupError(NOTHING_SET.format(knob=knob))
    rest = {k: v for k, v in values.items() if k != knob}
    before = checked(laid_over(file, values))
    if errors := errors_of(file, rest, knob, before):
        raise Refused(f"{knob} not reset: {'; '.join(errors)}")
    db.reset_setting(conn, knob, values[knob], in_force(laid_over(file, rest), knob))


def kind_of(knob: str) -> str:
    """The value's kind, for the page's control: bool, int, number, word, word_or_int or list."""
    block, _, entry = knob.partition(".")
    kind = llm.ENTRIES.get(block, str) if entry else knobs()[block]
    return {bool: "bool", int: "int", str: "word", list: "list", dict: "map", llm.NUMBER: "number",
            llm.WORD_OR_INT: "word_or_int"}[kind]


def row(knob: str, pol: dict, file: dict, values: dict, *, editable: bool = True, priced: list[str] = (),
        named: list[str] | None = None) -> dict:
    """One knob as the page shows it: the value in force, where it comes from (console, file or default), the file's
    own value when the console's hides it, what it does (and, for a few, in plain words), and whether and how it is
    edited. `named` is `refusal`'s."""
    block = knob.partition(".")[0]
    source = "console" if knob in values else "file" if present(file, knob) else "default"
    choices = list(priced) + [None] if block == "models" else CHOICES.get(block)
    return {"knob": knob, "value": in_force(pol, knob), "source": source,
            "file": in_force(file, knob) if source == "console" else None,
            "file_has": present(file, knob), "line": LINES.get(block, "Not a §7 knob: nothing reads it."),
            "plain": PLAIN.get(knob),
            "editable": editable and block in knobs() and refusal(knob, named) is None,
            "kind": kind_of(knob) if block in knobs() else "map", "choices": list(choices) if choices else None}


def spend(conn: sqlite3.Connection) -> dict:
    """Each prompt's spend today (the budget's UTC day) and over the last seven days, from llm_call (§2.1, §6)."""
    since, _ = llm.budget_day(conn)
    rows = conn.execute(
        """SELECT prompt, SUM(CASE WHEN created_at >= ? THEN COALESCE(cost, timeout_cost, 0) ELSE 0 END) AS today,
                  SUM(COALESCE(cost, timeout_cost, 0)) AS week, COUNT(*) AS calls
           FROM llm_call WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-7 days') GROUP BY prompt""",
        (since,)).fetchall()
    return {r["prompt"]: {"today": round(r["today"], 6), "week": round(r["week"], 6), "calls": r["calls"]} for r in rows}


def view(conn: sqlite3.Connection) -> dict:
    """GET /api/settings (§5, §6): {groups, nightly, changes, errors}. Every knob under `policy:` in its group, nothing
    outside it; `nightly` is the Nightly switch, {on, start, end, budget, saved} (llm.nightly, §2.1), whose budget and
    window the page shows and saves with PUT /api/nightly (issue 1502); `errors` is the start check's words for the
    policy in force, empty when it passes."""
    file, values = llm.file_policy(), db.settings(conn)
    pol = laid_over(file, values)
    priced = sorted(pol["prices"]) if isinstance(pol.get("prices"), dict) else []
    names = prompts()                                # once for all the rows: the folder's listing is a read each time (issue 1969)
    one = lambda knob, **kw: row(knob, pol, file, values, priced=priced, named=names, **kw)   # noqa: E731
    spent = spend(conn)
    sent_as = lambda n: llm.OUTSIDE_PROMPTS[0] if n == llm.REVIEW_LINE else n   # noqa: E731  its calls' prompt
    models = [{"prompt": n, **{cell: one(f"{cell}.{n}") for cell in PER_PROMPT},
               "spend": spent.get(sent_as(n), {"today": 0, "week": 0, "calls": 0})} for n in names]
    spending = [one(k) for k in SPENDING] + [one(f"token_ceiling.{k}") for k in jobs.KINDS]
    placed = {*AUTO, *SPENDING, *READ_ONLY, *PER_PROMPT, *KEYED_BY_KIND, "cache_ttl"}
    cached = [n for n in names if n in (pol.get("cache_ttl") or {}) or (llm.PROMPTS / f"{n}.md").is_file()
              and n not in llm.OUTSIDE_PROMPTS and llm.MARK_LINE.search((llm.PROMPTS / f"{n}.md").read_text(encoding="utf-8"))]
    other = ([one(k) for k in knobs() if k not in placed] + [one(f"cache_ttl.{n}") for n in cached]
             + [one(k, editable=False) for k in file if k not in knobs()])   # a line nothing reads, shown as it is
    fixed = [one(k, editable=False) for k in READ_ONLY]
    rows = {"auto": [one(k) for k in AUTO], "models": models, "spending": spending, "other": other, "fixed": fixed}
    switch = llm.nightly(conn, pol)
    return {"groups": [{"key": key, "title": title, "rows": rows[key]} for key, title in GROUPS],
            "nightly": {k: switch[k] for k in ("on", "start", "end", "budget", "saved")},
            "changes": db.setting_changes(conn), "errors": checked(pol)}
