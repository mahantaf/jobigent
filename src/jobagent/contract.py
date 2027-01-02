"""
The new interface's contract: one pydantic model for each route Proof reads, for the OpenAPI schema only.
Implements docs/architecture.md §6 (Proof, the new interface: The contract) and §5 (the routes that carry a model).

`api.py` attaches each model with `responses={200: {"model": ...}}`, never `response_model`, so no route's reply changes
by a byte: FastAPI never filters or validates a reply against these. `tests/test_contract_406.py` calls every route
that carries one on a seeded scratch database and validates its reply here, extra fields forbidden, and
`ui/scripts/schema.py` turns the schema into `ui/src/api/schema.ts`, the types the interface's one fetch replies with.

What the new console reads is typed field by field. A deep free-form part is an open object, `dict[str, Any]`, as §6
lists: an alarm's `data`, a review's fixes in GET /api/applications/:id/fixes (`fixes` and `gaps`), and the posting
POST /api/postings/:id/unarchive answers with (issue 672), and the extractor's view and the list it replaced, which
only GET /api/postings/:id carries (issue 831). A key a route sends only sometimes is optional here, with no
default sent.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel

from jobagent import db, jobs, search_index
from jobagent.verify import plain

Open = dict[str, Any]                                 # a deep free-form part (§6): its keys aren't typed here
JobKind = Literal[jobs.KINDS]
JobState = Literal[db.JOB_STATES]


def _no_default(schema: dict) -> None:
    schema.pop("default", None)


def sometimes() -> Any:
    """A key the route sends only sometimes: not required, and its schema has no default, since none is sent."""
    return Field(default=None, json_schema_extra=_no_default)


class Closed(BaseModel):
    """Every model forbids extra fields, so the schema says exactly what the route sends (§6)."""
    model_config = ConfigDict(extra="forbid", strict=True)


# ------------------------------------------------------------- GET /api/meta

class Meta(Closed):
    """GET /api/meta: the served build's id, null with no build, and whether this machine can open a window."""
    build: str | None
    screen: bool


# ------------------------------------------------------------- GET /api/activity

class PostingRef(Closed):
    """The posting a job names: its id, title and company."""
    id: int
    title: str | None
    company: str | None


class RunningJob(Closed):
    id: int
    kind: JobKind
    kind_said: str                                    # the kind as a noun, plain.JOB_NAMES (issue 407)
    kind_title_said: str                              # the kind as a title, plain.JOB_TITLES
    posting: PostingRef | None
    started_at: str | None
    seconds: int | None
    cancel_requested_at: str | None
    company: str | None
    by_hand_priority: int = sometimes()               # only a listed company's job (issue 375)
    pass_: int = Field(default=None, alias="pass", json_schema_extra=_no_default)   # a tailor's pass, while it runs (issue 457)
    passes: int = sometimes()                         # the passes it may take, policy.tailor_passes (issue 457)


class Worker(Closed):
    """One lane's worker, or one triage slot (§2.1, Lanes)."""
    state: Literal["running", "idle", "paused", "stopped"]
    alive: bool
    claimable: int
    last_started_at: str | None
    running: list[RunningJob]
    paused_until: str | None
    lane: Literal[jobs.MAIN, jobs.FETCH, jobs.TRIAGE]
    slot: str = sometimes()                           # only a triage slot's: triage-<n>
    log: str


class Backlog(Closed):
    waiting: int
    scheduled: int
    deferred: int
    parked: int
    held: int
    unscheduled: int
    run_now: int | None
    next_budget: int | None
    resets_at: str


class Budget(Closed):
    since: str
    resets_at: str
    spent: float
    ceiling: float
    overdraft: float
    calls: int
    per_posting: float | None
    fit: int | None


class RecentJob(Closed):
    id: int
    kind: JobKind
    kind_said: str
    kind_title_said: str
    state: JobState
    posting: PostingRef | None
    started_at: str | None
    finished_at: str | None
    seconds: int | None
    company: str | None
    verdict: str | None
    by_hand_priority: int = sometimes()


class Poller(Closed):
    paused: bool


class NightWindow(Closed):
    start: str
    end: str


class Triaged(Closed):
    apply: int
    consider: int
    skip: int
    blocked: int


class NightParked(Closed):
    job_id: int
    kind: JobKind
    kind_said: str
    kind_title_said: str
    posting: PostingRef | None
    company: str | None
    reason: str | None
    reason_said: str | None
    by_hand_priority: int = sometimes()


class NightUntaken(Closed):
    """A night job the worker dismissed as the night run didn't take it (db.night_untaken, issue 945)."""
    job_id: int
    kind: JobKind
    kind_said: str
    kind_title_said: str
    posting: PostingRef | None
    company: str | None


class NightCompany(Closed):
    """A company's night's day (db.company_nights, issue 1028): its postings triaged, those waiting for a later night,
    those archived as it was full, and the three in words."""
    company_id: int
    company: str | None
    triaged: int
    waiting: int
    archived_full: int
    said: str


class Unreached(Closed):
    triage: int
    tailor: int
    review: int


class NightBatches(Closed):
    rounds: int
    median_minutes: float | None
    half_price: float | None
    unused: int
    unused_cost: float


class Night(Closed):
    on: bool
    window: NightWindow
    night_poller: bool
    start: str | None
    ends: str | None
    next_start: str | None
    budget: float | None
    spent: float
    triaged: Triaged
    tailored: int
    reviewed: int
    drafted: int
    parked: list[NightParked]
    failed: int
    waiting: int
    last_finished: str | None
    budget_reached_at: str | None
    unreached: Unreached
    batches: NightBatches
    queued: bool
    poller: int


class Batch(Closed):
    waiting: int
    day: int                                         # of `waiting`, those that wait for the day's batch (issue 2173)
    in_flight: int
    sent_at: str | None
    said: str | None                                 # them all in one line, as working (issue 2456); null with none
    out: str | None                                  # the Worker panel's first line (issue 2459); null with none
    free: str | None                                 # what a worker with nothing to claim says meanwhile; null with none
    jobs: list["BatchJob"]                           # the oldest of them, at most db.BATCH_JOBS


class ClosedOvernight(Closed):
    """The postings an open check first found closed in the last day, and of those the applied ones (issue 1278)."""
    closed: int
    applied: int


class UnsureWaiting(Closed):
    """The postings whose title Jev's read left unsure and no triage has read (db.unsure_shown, issue 1716): how many,
    the oldest's title read and its age in whole days, and the words; the last three null with none."""
    count: int
    oldest_at: str | None
    oldest_days: int | None
    said: str | None


class Activity(Closed):
    """GET /api/activity: the three lanes, the backlog and the budget, the latest jobs, the night and the batches."""
    worker: Worker
    fetch_worker: Worker
    triage_workers: list[Worker]
    backlog: Backlog
    budget: Budget
    recent: list[RecentJob]
    parked_jobs: int
    poller: Poller
    night: Night
    night_untaken: list[NightUntaken]
    night_companies: list[NightCompany]
    closed_overnight: ClosedOvernight
    unsure_waiting: UnsureWaiting
    batch: Batch
    submit_window: str | None


# ------------------------------------------------------------- what to do (issue 410)

class RouteAction(Closed):
    """A button a route does: its method, its path with its ids in place, the body it takes (null for none); `paid`, a
    model call's job, with that job's kind (§5, `next`)."""
    label: str
    method: Literal["POST", "PUT"]
    path: str
    body: Open | None
    paid: bool
    kind: JobKind | None


class PageAction(Closed):
    """A link to a page of the new console, one of DESIGN.md §3's links, never a route."""
    label: str
    page: str


class Retried(Closed):
    """How often a stop of this kind and reason ran again, and how many of those next runs passed (db.retried)."""
    of: int
    passed: int


class Next(Closed):
    """What to do for a stop or an alarm (plain.need_next, plain.alarm_next): a sentence, the buttons a route can do or
    the pages they open, and for a stop that ran again before, how often that worked."""
    said: str
    actions: list[RouteAction | PageAction]
    retried: Retried | None


# ------------------------------------------------------------- GET /api/alarms

class Alarm(Closed):
    """One alarm of §5; `data` differs by kind, an open object (§6); `next`, what to do (issue 410; a "This is wrong"
    note's, issue 454)."""
    kind: Literal["empty_board", "poller_paused", "stale_poll", "seed_error", "yc_stopped", "open_unknown", "unsure_waiting",
                  "needs_review", "site_refused", "failed_jobs", "daily_ceiling", "connection_errors", "wrong_note", "backup_failed",
                  "ui_build_missing"]
    sev: Literal["bad", "warn"]
    title: str
    detail: str
    data: Open
    next: Next


class Alarms(RootModel[list[Alarm]]):
    """GET /api/alarms: every alarm, in §5's order."""


# ------------------------------------------------------------- GET /api/estimates

class HalfPrice(Closed):
    """The same jobs with every Claude call at a batch's price (issue 2077): their cost's median and quartiles, and the
    usual minutes of the jobs that waited for one, each null with none."""
    cost: float | None
    low: float | None
    high: float | None
    minutes: float | None


class Estimate(Closed):
    """A kind's medians over its latest jobs: `cost` in dollars, at the full price, and `seconds`, both null with no history; `low` and
    `high`, the first and third quartiles of their cost, the quote's range, null with no history, and `n`, how many
    (issue 410); `minutes`, the usual minutes of the jobs made at once, null with none, and `half`, the price in a batch,
    null for a kind no batch takes (issue 2077); the kind's count in words, one and many (plain.ESTIMATE_NOUNS, issue 407)."""
    jobs: int
    cost: float | None
    seconds: float | None
    low: float | None
    high: float | None
    n: int
    minutes: float | None
    half: HalfPrice | None
    noun_said: str
    nouns_said: str


class Estimates(Closed):
    """GET /api/estimates: each paid kind's estimate, and review_fixes, Ask for fixes' own."""
    triage_posting: Estimate
    check_evidence: Estimate
    tailor_resume: Estimate
    review_resume: Estimate
    revise_resume: Estimate
    tailor_answer: Estimate
    tailor_cover_letter: Estimate
    fill_application: Estimate
    review_fixes: Estimate


# ------------------------------------------------------------- GET /api/costs, GET /api/applications/:id/cost

class Quote(Closed):
    """A step's quoted jobs (db.quoted_step, issue 410): how many kept a quote, their quotes summed, what they cost."""
    jobs: int
    low: float
    high: float
    cost: float


class CostStep(Closed):
    step: JobKind
    label: str
    postings: int
    cost: float
    median: float
    quoted: Quote = sometimes()                       # only a step with a quoted job (issue 410)


class ApplicationMedian(Closed):
    postings: int
    median: float | None


class Credit(Closed):
    """What remains of the API credit the user entered (issue 459): the amount, the day it was entered, every Anthropic
    call's dollars since, and the amount less them."""
    amount: float
    since: str
    spent: float
    left: float


class Costs(Closed):
    """GET /api/costs: each step's postings, total and median per posting over the window, and an application's median;
    and the credit left, null while policy.credit_amount and policy.credit_since are absent (issue 459)."""
    days: Literal[db.COST_WINDOWS]
    steps: list[CostStep]
    application: ApplicationMedian
    credit: Credit | None


class PromptCost(Closed):
    prompt: str
    label: str
    calls: int
    cost: float
    thinking_share: float | None


class StepCost(Closed):
    step: JobKind
    label: str
    jobs: int
    calls: int
    cost: float
    prompts: list[PromptCost]
    quoted: Quote = sometimes()                       # only a step with a quoted job (issue 410)


class ApplicationCost(Closed):
    """GET /api/applications/:id/cost: what every job naming the application cost, by step, then by prompt."""
    total: float
    calls: int
    steps: list[StepCost]


# ------------------------------------------------------------- GET /api/stats/daily

class DayStep(Closed):
    """A day's dollars spent by one step: the kind of the job that made the calls, null for calls of no job."""
    step: JobKind | None
    label: str
    cost: float


class Day(Closed):
    """One UTC day: its dollars, by step and the part a night was charged, and what they bought."""
    day: str
    over: bool
    spent: float
    night: float
    steps: list[DayStep]
    read: int
    tailored: int
    sent: int


class Daily(Closed):
    """GET /api/stats/daily: each of the last 14 or 30 UTC days, oldest first, today last and not over, and the day's
    limit now."""
    days: Literal[db.DAILY_WINDOWS]
    today: str
    ceiling: float
    daily: list[Day]


# ------------------------------------------------------------- GET /api/funnel (Insights, issue 484)

class Outcomes(Closed):
    """How many sent pages stand at each outcome (db.OUTCOMES)."""
    pending: int
    screen: int
    onsite: int
    offer: int
    turned_down: int


class Calls(Closed):
    """How many pages went out each way, the user's morning call (db.MORNING_CALLS), and `none`, no call yet."""
    as_is: int
    review_fix: int
    own_change: int
    dropped: int
    none: int


class StageRow(Closed):
    """The five stages counted over a set of postings, with what came of their sent pages (db._stage_row)."""
    added: int
    triaged: int
    tailored: int
    sent: int
    answered: int
    answers_per_50: float | None
    days_to_send: float | None
    outcomes: Outcomes
    calls: Calls


class SplitRow(StageRow):
    """One value of a split: a verdict, a version, a source or a site."""
    key: str


class Splits(Closed):
    verdict: list[SplitRow]
    variant: list[SplitRow]
    source: list[SplitRow]
    site: list[SplitRow]


class FunnelWeek(Closed):
    """Each stage counted in the local week, Monday first, it happened."""
    week: str
    added: int
    triaged: int
    tailored: int
    sent: int
    answered: int
    days_to_send: float | None


class ConsiderShare(Closed):
    tailored: int
    sent: int
    share: float | None


class ChangedShare(Closed):
    called: int
    changed: int
    review_fix: int
    share: float | None
    review_share: float | None
    uncalled: int


class Answered(Closed):
    sent: int
    answered: int
    per_50: float | None


class FunnelHeadline(Closed):
    """The pass rule's numbers (#155)."""
    consider: ConsiderShare
    changed: ChangedShare
    answers: Answered


class DropReasons(Closed):
    role: int
    page: int
    closed: int
    other: int


class DropReasonsSaid(Closed):
    role: str
    page: str
    closed: str
    other: str


class FunnelCalls(Calls):
    """Every page's call, and the dropped pages by reason with each reason's words."""
    reasons: DropReasons
    reasons_said: DropReasonsSaid


class CallsSaid(Closed):
    as_is: str
    review_fix: str
    own_change: str
    dropped: str


class Funnel(Closed):
    """GET /api/funnel (#155): the five stages over every posting, the pass rule's numbers, the weeks newest first, the
    splits, the calls and the outcomes."""
    total: StageRow
    headline: FunnelHeadline
    weeks: list[FunnelWeek]
    splits: Splits
    calls: FunnelCalls
    calls_said: CallsSaid
    outcomes: Outcomes


# ------------------------------------------------------------- GET /api/stats/kinds (Insights, issue 484)

class Untriaged(Closed):
    """A kind's postings not read yet, by triage group (roles.TRIAGE_ORDER past `yours`)."""
    other: int
    research: int
    qa: int
    senior: int


class Verdicts(Closed):
    """The model's verdicts (db.STATS_VERDICTS)."""
    apply: int
    consider: int
    skip: int


class Gate1Skips(Closed):
    """Gate 1's skips by rule (db.GATE_1_SKIP_LABELS)."""
    citizenship: int
    outside_us: int
    short_term: int
    off_target: int
    not_engineering: int
    off_field: int


class Counted(Closed):
    """A key, its words and how many postings."""
    key: str
    label: str
    postings: int


class Named(Closed):
    key: str
    label: str


class KindRow(Closed):
    """One kind's counts, or `all`'s, every kind summed."""
    key: str
    label: str
    postings: int
    untriaged: Untriaged
    triaged: Verdicts
    gate_1: Gate1Skips
    fields: list[Counted]
    blocked: int
    tailored: int
    sent: int


class RoleStats(Closed):
    """GET /api/stats/kinds (issue 193): every posting not archived, counted by kind of role, nothing stored."""
    source: Literal[db.STATS_SOURCES]
    groups: list[Named]
    verdicts: list[Literal[db.STATS_VERDICTS]]
    rules: list[Named]
    kinds: list[KindRow]
    total: KindRow
    unsure_waiting: UnsureWaiting


# ------------------------------------------------------------- GET /api/triage-all (Insights, issue 484)

class TriageAllForecast(Closed):
    """GET /api/triage-all (#32): what a Triage all or a pile would queue, before anything is spent."""
    postings: int
    gate_1: int
    model: int
    posting_ids: list[int]
    estimate: Estimate
    groups: list[Counted]


# ------------------------------------------------------------- GET /api/tailor-all (issue 2078)

class TailorLeftOut(Closed):
    """A posting the list's tailor leaves out, by name (null for an unknown id), and the single route's words for why."""
    id: int
    company: str | None
    title: str | None
    said: str


class TailorAllPrice(Closed):
    """The whole list at one price: the range, null while no tailor has run, how many would wait for tomorrow's budget,
    null then too, and the budget's sentence."""
    low: float | None
    high: float | None
    wait: int | None
    said: str


class TailorAllForecast(Closed):
    """GET /api/tailor-all: what tailoring these postings would queue, before anything is spent; `left`, the dollars left
    of today's budget for the console's jobs."""
    postings: int
    posting_ids: list[int]
    left_out: list[TailorLeftOut]
    left: float
    half: TailorAllPrice
    full: TailorAllPrice


# ------------------------------------------------------------- GET /api/notifications, POST /api/notifications/read

class Notification(Closed):
    """One notification, derived on read (issue 456): its id, the source row's kind and id; its kind; its two sentences;
    when it happened; whether the user read it; where it opens, a workspace tab or a page of the new console; and, since issue
    2073, `count`, how many things it is about, null for one that is always about one, and `acts`, false for one with
    nothing for the user to do, which the bell doesn't count."""
    id: str
    kind: Literal[plain.NOTIFICATION_KINDS]
    title_said: str
    body_said: str
    at: str
    read: bool
    link: str
    count: int | None
    acts: bool


class NoticeInput(Closed):
    """A box in an opened notification: its label, the key of its button's body it fills, and the button."""
    label: str
    field: str
    action: RouteAction


class NoticeItem(Closed):
    """One thing an opened notification is about (issue 2073): its key, unchanged between reads; its name; a word beside
    it; why; whether it waits (`open`), is being worked on or is done, with what became of it; its place in the console
    and its page outside; its box; its buttons; and the raw error, for a closed fold alone."""
    key: str
    name: str
    sub_said: str | None
    why_said: str | None
    state: Literal["open", "working", "done"]
    done_said: str | None
    link: str | None
    url: str | None
    input: NoticeInput | None
    actions: list[RouteAction | PageAction]
    raw: str | None


class NotificationOpened(Closed):
    """GET /api/notifications/:id (issue 2073): one notification opened: what happened; what happens if the user does nothing,
    null once it no longer stands, when `what_said` is what became of it; its items, at most 20, and how many `more`; and
    the buttons for the whole of it."""
    id: str
    what_said: str
    if_nothing_said: str | None
    items: list[NoticeItem]
    actions: list[RouteAction | PageAction]
    more: int


class Notifications(Closed):
    """GET /api/notifications: the last 30 days' that need the user, newest first, before a time or not, at most `limit` of
    them; `total`, how many there are past the limit too, and `unread`, how many of every one the user hasn't read with
    something for the user to do (issues 456, 1084 and 2073)."""
    notifications: list[Notification]
    total: int
    unread: int


class NotificationsRead(Closed):
    """POST /api/notifications/read: the ids marked read, those listed now, and how many are still unread (issue 456)."""
    read: list[str]
    unread: int


# ------------------------------------------------------------- POST /api/postings/archive

class Refused(Closed):
    """A posting the archive refused, and the single route's own words for why."""
    id: int
    said: str


class ArchivedMany(Closed):
    """POST /api/postings/archive: the ids archived, in the order asked, and each refusal (issue 458)."""
    archived: list[int]
    refused: list[Refused]


# ------------------------------------------------------------- GET /api/applications/:id/fixes

class JobRef(Closed):
    """A queued or running job: its id and state."""
    job_id: int
    state: JobState


class FullLine(Closed):
    label: str
    text: str


class FixRow(Closed):
    """One fix as the Scorecard's table shows it (§6)."""
    do: str
    where: str
    out: str | None
    in_: str | None = Field(alias="in")
    bullet: str | None
    full: list[FullLine]
    why: str
    effect: str | None


class Projection(Closed):
    now: float
    score: float
    chosen: list[int]


class Waiting(Closed):
    """The revised page waiting beside the current one; a page code built has its projection as its score."""
    job_id: int
    score: float | None
    projected: bool = sometimes()


class Fixes(Closed):
    """GET /api/applications/:id/fixes: what Revise offers. A page no Revise can start from answers only `fixes`, `gaps`,
    `refused`, `words_refused` and `revising`, with `way_out` when tailoring again is the way out; a page with no current
    review has no `projection`; the rest come with every page a Revise can start from."""
    fixes: list[Open]
    gaps: list[Open]
    refused: str | None
    refused_said: str | None                          # why no Revise runs, plain.revise_refused_said (issue 407)
    words_refused: str | None
    revising: JobRef | None
    way_out: Literal["tailor_again"] = sometimes()
    rows: list[FixRow] = sometimes()
    groups: list[list[int]] = sometimes()
    ticked: list[bool] = sometimes()
    remembered: bool = sometimes()
    projection: Projection | None = sometimes()
    projection_said: str | None = sometimes()
    waiting: Waiting | None = sometimes()
    gap_lines: list[str] = sometimes()
    change: str = sometimes()
    change_refused: str | None = sometimes()
    fixes_unasked: bool = sometimes()
    review_verdict: str | None = sometimes()
    asking_fixes: JobRef | None = sometimes()


# ------------------------------------------------------------- GET /api/applications/:id/live

class Viewport(Closed):
    width: int
    height: int


class Live(Closed):
    """GET /api/applications/:id/live: the live view's state (§2.7)."""
    state: Literal["queued", "filling", "live", "ended"]
    state_said: str | None                            # plain.LIVE_VIEW_SAYS, null for live and ended (issue 407)
    frame: int | None
    ends_at: str | None
    reason: str | None
    reason_said: str | None                           # plain.LIVE_VIEW_UNSEEN, null for an end that could have sent
    viewport: Viewport | None
    ask: bool


# ------------------------------------------------------------- POST /api/applications/:id/unsent

class Unsent(Closed):
    """POST /api/applications/:id/unsent: a record of sending undone (issue 453), the application, its posting, and the
    state the posting is in now. A refusal is a 409 whose detail is the sentence (§5)."""
    application_id: int
    posting_id: int
    state: Literal[db.POSTING_STATES]


class JobStatus(Closed):
    """A job's status as the Claude connector names it: its posting's state and its last send's outcome, null if never sent."""
    state: Literal[db.POSTING_STATES]
    outcome: Literal[db.OUTCOMES] | None


class ConnectorDone(Closed):
    """POST /api/connector/rejection, /applied and /undo (issue 2517): the job, its status before and after, the day, an
    undo's being the one it took back, the day it was where a correction changed it, and what changed, in words."""
    job_id: int
    company: str | None
    title: str | None
    before: JobStatus
    after: JobStatus
    day: str
    day_was: str | None
    changed: bool
    said: str


# ------------------------------------------------------------- the form: the user's link, the user's edit, the user's end (issue 452)

class FormLink(Closed):
    """The link the user chose as the application's form, and when."""
    url: str
    at: str


class FormPage(Closed):
    """The page Fill the form opens in the user's browser (apply.form_page): null with no web link to open."""
    url: str | None
    site: Literal["ashby", "greenhouse", "other"]


class FormLinkSaved(Closed):
    """PUT /api/applications/:id/form-link: the link stored and the page Fill the form now opens (issue 452). A link
    that isn't one is a 422 whose detail is "That is not a web link."."""
    link: FormLink
    form_page: FormPage


class FormEdit(Closed):
    """The user's edit of a drafted answer: its text as the user typed it, when the user saved it, its words and characters."""
    text: str
    at: str
    words: int
    characters: int


class FormAnswerSaved(Closed):
    """POST /api/applications/:id/form/answer: the user's edit saved, and "Your edit is saved" (issue 452). A refusal is a
    422 or a 409 whose detail is the sentence (§5)."""
    question: str
    edit: FormEdit
    edit_said: str


class BrowserReported(Closed):
    """POST /api/applications/:id/browser: a report taken, the extension's or the console's `ended` (issue 452). A
    refusal is a 403 or a 409 whose detail is the sentence (§5)."""
    ok: bool


# ------------------------------------------------------------- GET /api/tonight

class BatchWait(Closed):
    """What a waiting job waits for (db.batch_wait, issue 2077): since when, whether a batch already holds its request,
    whether the batch is the night's, whether Now would change anything, and that in words; and the work itself in words,
    whole and for a narrow cell (db.batch_lines, issue 2456)."""
    since: str
    sent: bool
    night: bool
    can_go: bool
    said: str
    line: str
    short: str


class PendingJob(Closed):
    """The posting's job you could cancel now (db.pending_job)."""
    id: int
    kind: JobKind
    kind_said: str
    kind_title_said: str
    state: JobState
    stopping: bool
    night: bool
    night_said: str | None
    batch: BatchWait | None                          # a waiting job's: what it waits for (issue 2079)
    asking: bool = sometimes()                       # true on a review that is Revise's Ask for fixes (issue 2491)


class BatchJob(PendingJob):
    """A job in a batch, as Activity lists it (db.batch_working, issue 2456): a pending job and its posting."""
    posting: PostingRef | None


class GroupLink(Closed):
    """One posting of a row's group on its board (db.group_links)."""
    id: int
    url: str
    location: str | None


class GroupCopy(Closed):
    """A copy of a row's posting (db.with_copies)."""
    id: int
    url: str
    location: str | None
    state: Literal[db.POSTING_STATES]
    first_seen: str
    last_seen: str
    on_board: bool


class PlaceSaid(Closed):
    """A refused place in words (plain.place_said)."""
    tag: str
    sentence: str


class LinkRead(Closed):
    """How a link the user added stands while its page isn't read (db.link_reads, issue 1705): reading, or failed with why, in
    code and in words, what a parked read asks the user for, the job that reads it and the link itself."""
    state: Literal["reading", "failed"]
    said: str
    reason: str | None
    field: str | None
    job_id: int | None
    link: str


class ListedPosting(Closed):
    """A posting as a list shows it (db._listed, api.with_row_items): its listed columns less db.LEAN_LEFT_OUT, what the
    console groups on, the words beside its codes, its pending job, its group and whether it has text. Tonight's lane
    rows (`Row`) and Postings' rows (`PostingRow`) both hold it (issues 409, 657)."""
    id: int
    user_id: int
    company_id: int | None
    url: str
    title: str | None
    location: str | None
    remote: int | None
    source: Literal["poll", "discovery", "manual"]
    jd_fetched_at: str | None
    first_seen: str
    last_seen: str
    triage_verdict: Literal[db.VERDICTS] | None
    triage_score: int | None
    variant: str | None
    triage_flags: list[str]
    triage_rationale: str | None
    triage_model: str | None
    triage_prompt_hash: str | None
    triage_at: str | None
    state: Literal[db.POSTING_STATES]
    triage_block_hash: str | None
    evidence_model: str | None
    evidence_prompt_hash: str | None
    evidence_at: str | None
    requirement_list_model: str | None
    requirement_list_prompt_hash: str | None
    state_changed_at: str | None
    archived_at: str | None
    requirement_list_source: Literal["triage", "prompt", "extractor"] | None
    apply_url: str | None
    apply_url_source: str | None
    poll_gate: str | None
    role_group: str | None
    role_kind: str | None
    copy_of: int | None
    kept_at: str | None
    open_checked_at: str | None                       # the open check's last read, its result, when it found it closed
    open_result: Literal["open", "closed", "unknown"] | None   # (§2.3, Is it still open; issue 1278)
    closed_at: str | None
    open_unknowns: int
    published: str | None                             # the board's own published date (§2.3; issue 1376)
    deadline: str | None                              # the last day to apply (§2.3, The deadline; issue 1377)
    deadline_source: Literal["ats", "description"] | None
    company: str | None
    wave: int | None
    triage_pending: JobState | None
    decided_by: Literal["model", "gate_1"] | None
    gate_1_reason: str | None
    location_read: str | None
    added_by: Literal["you", "poller"]
    score_disagrees: bool
    score_check: list[str]
    review_first: list[str]
    evidence_read: str | None
    unchecked_because: str | None
    verdict_line: str | None
    just_under: bool
    last_activity_at: str
    last_activity: str
    last_activity_job_state: JobState | None
    awaits_triage: bool
    pending_job: PendingJob | None
    triage_pending_said: str | None
    last_activity_said: str | None
    unchecked_because_said: str | None
    triage_flags_said: list[str]
    review_first_said: list[str]
    sent: bool
    by_hand_priority: int = sometimes()               # only a listed company's row (issue 375)
    fill_job_id: int | None
    links: list[GroupLink]
    copies: list[GroupCopy]
    has_text: bool
    link_read: LinkRead = sometimes()                 # only a link whose page isn't read yet (issue 1705)
    note_count: int                                   # the posting's live notes (issue 699)
    note_first: str | None                            # its newest live note's first line, trimmed (issue 835)


class Row(ListedPosting):
    """A row of a Tonight lane: what GET /api/queue's rows carry less db.LEAN_LEFT_OUT (a triage's fields and scoring,
    where the fit lost points, the requirement list and the check's fields and scoring, which the drawer
    reads from GET /api/postings/:id): the posting's other listed columns, what the console groups on, the words beside
    its codes, its newest application and its jobs, its group, its form page and its place (issue 409)."""
    resume_path: str | None
    application_id: int | None
    review_score: float | None
    review_verdict: str | None
    review_borderline: str | None
    review_must_haves: list[str]
    review_unscored: str | None
    review_projected: float | None
    review_job_state: JobState | None
    review_job_overnight: bool
    review_job_asking: bool
    revise_job_id: int | None
    revise_job_state: JobState | None
    revise_waiting: bool
    tailor_job_id: int | None
    tailor_job_state: JobState | None
    tailor_warning: str | None
    place_refused: str | None
    form_page: FormPage | None
    place_refused_said: PlaceSaid | None
    knockout: Open                                    # its mark and Tailor anyway on the row (issue 932)
    submit_said: str | None                           # a submit still to finish, in the fill bar's words (issue 932)
    submit_live: bool                                 # there is a live view of it to see (issue 1442)


class Need(Closed):
    """One thing that stopped and waits for the user: a parked job, or an application asking "Did it go through?"."""
    stop: Literal[plain.NEED_STOPS]
    title_said: str
    said: str
    reason: str | None
    company: str | None
    title: str | None
    cost: float
    job_id: int | None
    kind: JobKind | None
    kind_said: str | None
    kind_title_said: str | None
    application_id: int | None
    posting_id: int | None
    since: str | None
    next: Next                                        # what to do, and its buttons (issue 410)
    note_count: int                                   # its posting's live notes, 0 with no posting (issue 699)
    by_hand_priority: int = sometimes()


class Headline(Closed):
    """The counts the headline's two sentences need, and last night in one line."""
    needs: int
    ready: int
    night_said: str


class Working(Closed):
    """One lane's worker or triage slot in one line."""
    worker: str
    lane: Literal[jobs.MAIN, jobs.FETCH, jobs.TRIAGE]
    state: Literal["running", "idle", "paused", "stopped"]
    claimable: int
    said: str
    job_id: int | None
    seconds: int | None
    idle_since: str | None


class TonightBacklog(Closed):
    """The postings waiting for the model, what reading them all costs at the triage median, and the nights it takes."""
    waiting: int
    median: float | None
    cost: float | None
    budget: float | None
    nights: int | None


class NightRequests(Closed):
    """The night's batch requests: answered, and stored or sent and not yet answered (issue 1503)."""
    read: int
    to_read: int


class NightDeferred(Closed):
    """The night's jobs put off for one reason (llm.night_deferred, issue 1503): `until`, when they may all run, null
    while they wait for a batch's answer and not for a time."""
    reason: str
    said: str
    jobs: int
    until: str | None


class NightlyTonight(Closed):
    """What tonight's run still takes (GET /api/nightly's `tonight`); its progress only while the run is on."""
    start: str
    end: str
    waiting: int
    postings: int
    budget: float | None
    poller: int
    night_poller: bool
    round: int = sometimes()
    rounds: int = sometimes()
    read: int = sometimes()
    to_read: int = sometimes()
    spent: float = sometimes()
    reserved: float = sometimes()
    requests: NightRequests = sometimes()
    deferred: list[NightDeferred] = sometimes()


class NightlySwitch(Closed):
    """The Nightly switch alone, as GET /api/settings carries it (issue 1502): `saved` false until it is first saved."""
    on: bool
    start: str
    end: str
    budget: float | None
    saved: bool


class Nightly(NightlySwitch):
    """The Nightly switch, as GET /api/nightly gives it."""
    tonight: NightlyTonight


# ------------------------------------------------------------- GET /api/settings (issue 483)

class SettingRow(Closed):
    """One knob as Settings shows it (`settings.row`): its value in force, any JSON, where it comes from, the file's
    own value while the console's hides it, what it does, and whether and how it is edited."""
    knob: str
    value: Any
    source: Literal["console", "file", "default"]
    file: Any
    file_has: bool
    line: str
    plain: str | None
    editable: bool
    kind: Literal["bool", "int", "number", "word", "word_or_int", "list", "map"]
    choices: list[Any] | None


class PromptSpend(Closed):
    """A prompt's spend today (the budget's UTC day) and over seven days, and its calls over seven days."""
    today: float
    week: float
    calls: int


class ModelRow(Closed):
    """One prompt's row in Models: its four cells, each a knob, and its spend."""
    prompt: str
    models: SettingRow
    effort: SettingRow
    thinking: SettingRow
    max_tokens: SettingRow
    spend: PromptSpend


class SettingGroup(Closed):
    key: Literal["auto", "models", "spending", "other", "fixed"]
    title: str
    rows: list[ModelRow | SettingRow]


class SettingChange(Closed):
    """A change or a reset from the console, newest first, its values decoded."""
    knob: str
    action: Literal["set", "reset"]
    old: Any
    new: Any
    changed_at: str


class Settings(Closed):
    """GET /api/settings, and the reply of PUT /api/settings/{knob} and its reset: every knob under `policy:` in its
    group, the Nightly switch, the last changes, and the start check's words for the policy in force, empty when it
    passes (§6, §7)."""
    groups: list[SettingGroup]
    nightly: NightlySwitch
    changes: list[SettingChange]
    errors: list[str]


class WatchAlarm(Alarm):
    """An alarm in Tonight's Watch (issue 2076): with its notification's id, which opens it, its title and its line, and
    `acts`, false for one with nothing for the user to do."""
    id: str
    title_said: str
    body_said: str
    acts: bool


class Tonight(Closed):
    """GET /api/tonight: the evening's page in one read (issue 409): what needs the user, the page lanes, the workers, the
    backlog, the switch and the alarms."""
    headline: Headline
    needs: list[Need]
    ready: list[Row]
    almost: list[Row]
    moving: list[Row]
    to_tailor: list[Row]
    to_look: list[Row]
    to_look_count: int
    working: list[Working]
    backlog: TonightBacklog
    tonight: Nightly
    watch: list[WatchAlarm]


# ------------------------------------------------------------- GET /api/postings (Postings, issue 657)

class PostingRow(ListedPosting):
    """A row of the Postings list (§5, Response shapes: posting): a listed posting with the parts a lean row leaves out
    (db.LEAN_LEFT_OUT). Its open parts (§6): a triage's fields and scoring, where the fit lost points, the knockout, the
    check's fields and scoring, and each item of the requirement list, whose keys differ by the list's source."""
    triage_fields: Open
    triage_scoring: Open
    score_account: Open | None
    requirement_list: list[Open]
    knockout: Open
    evidence_fields: Open
    evidence_scoring: Open
    page_application_id: int | None                   # its newest application with a page: CV and Questions (#1092)
    review_score: float | None                        # that page's review score, null with none (issue 1092)
    review_verdict: str | None
    review_parked: bool = sometimes()                 # only a row whose review is parked, so Review is refused (issue 2146)


class PostingCounts(Closed):
    """The summary's counts (db.GROUPS, §6): each group's values over every filter but the group's own, each value and its
    postings; a company by its name; Score check by flag; the postings just under the line; and gate 1's skips over
    every filter but the verdict, Decided by and the two that hide skips, what Skipped by rules lists (issue 931); and the
    postings with a live note over every other filter (issue 835)."""
    verdict: dict[str, int]
    state: dict[str, int]                             # where each posting is (§1's states; issue 1930)
    decided_by: dict[str, int]
    location_read: dict[str, int]
    evidence_read: dict[str, int]
    added_by: dict[str, int]
    company: dict[str, int]
    score_check: dict[str, int]
    just_under: int
    skipped: int
    has_note: int                                     # the postings with a live note, over every other filter (#835)


class PollGate(Closed):
    """Gate 1 at a poll (triage.gate_on_poll): how many postings it blocked, skipped and passed."""
    blocked: int
    skipped: int
    passed: int


class LastPoll(Closed):
    """The line over the poller's table (db.last_poll, issue 171): the latest poll that ran, its boards and new postings
    with its YC batches', and gate 1's counts when gate 1 ran at that poll."""
    finished_at: str
    polled: int
    new: int
    gate_1: PollGate | None


class Postings(Closed):
    """GET /api/postings (§5): one page of the list, the filtered and whole counts, the page asked or the one holding
    `open`, `opened` null unless asked, the summary's counts, Triage all's count, what Show skipped adds back, and the
    last poll, null when none has run."""
    rows: list[PostingRow]
    total: int
    all: int
    page: int
    size: int
    opened: bool | None
    counts: PostingCounts
    triage_all: int
    gate_1_skips: int
    last_poll: LastPoll | None


# ------------------------------------------------------------- GET /api/applications/:id (issue 450)

class WorkspacePosting(Closed):
    """The posting as the workspace's Posting tab shows it."""
    id: int
    company: str | None
    title: str | None
    location: str | None
    locations: list[str]                              # every location of its group on its board (db.group_links)
    url: str
    apply_url: str | None
    state: Literal[db.POSTING_STATES]
    archived_at: str | None
    verdict: Literal[db.VERDICTS] | None
    fit: int | None
    reason: str | None                                # the verdict's one line why (triage.verdict_line)
    rationale: str | None                             # the model's reason, triage_rationale
    role: str | None                                  # what the role actually is, the triage's `actually_about`
    role_kind: str | None
    flags: list[str]
    flags_said: list[str]
    jd_text: str | None                               # the stored text


class WorkspaceReview(Closed):
    """The page's review as its engine recorded it, open (§6), with the flags in words beside its verdict."""
    engine: Literal["v1", "v2", "typed"]
    score: float | None
    verdict: str | None
    model: str | None
    flags_said: list[str]
    scorecard: Open | None                            # the review as the Scorecard shows it (tailor.application_card)
    stored: Open


class FormPending(Closed):
    """The form's job still to finish (tailor.form_view): its id and state, whether the user's added questions join it, one
    that hasn't started (tailor.FORM_JOINS), and its line in words, as "Waiting for tonight's batch." (issue 893);
    `asked`, a job they join whose batch request was already sent or answered, so they are drafted on their own after
    it, one call (issue 936)."""
    job_id: int
    state: JobState
    joins: bool
    asked: bool
    said: str


class FormParked(Closed):
    """A text of the form parked by its own job, the application's newest form job (tailor.form_view, issue 2187): Draft
    again, Read the form and the paste still run, and a change of one answer is refused until it is run or dismissed."""
    job_id: int
    said: str


class FormView(Closed):
    """GET /api/applications/:id/form's reply: the form section. Its questions and their drafts are the answers, open
    (§6)."""
    source: str | None
    source_said: str | None
    read_at: str | None
    why: str | None
    note: str | None
    gone: bool
    counts: dict[str, int]
    line: str
    flags: list[Open]
    drafted: list[Open]
    yours: list[Open]
    at_submit: list[Open]
    earlier_page: bool
    drafted_at: str | None
    model: str | None
    has_drafts: bool
    can_paste: bool
    pending: FormPending | None
    parked: FormParked = sometimes()                  # only while a text of the form waits in Needs you (issue 2187)
    sent: bool
    link: FormLink | None
    suggestions: list[Open]


# ------------------------------------------------------------- how a text was built (issue 1169)
#
# The `whole` key api.whole_view puts on a drafted question the whole-text writer wrote (docs/writer/DESIGN.md §18).
# `form.drafted` stays open (§6), so no route's model holds these; tests/test_api_whole.py validates every
# `whole` the form view sends, and ui/sample/'s fixture, against `WholeText`, extra fields forbidden, and planned.ts
# types it key for key.

class WholeLead(Closed):
    work: list[str]
    why: str | None


class WholeTie(Closed):
    need: str | None
    quote: str | None
    how: str | None


class WholePlan(Closed):
    """Pass 1's plan: the point, what the user wants, the lead, the tie, what it shows beyond the fit, what the user brings, what
    the job asks that is not the user's, and what was left out."""
    point: str | None
    wants: str | None
    lead: WholeLead | None
    tie: WholeTie | None
    shows: str | None
    brings: str | None
    not_his: list[str]
    left_out: list[str]


class WholePart(Closed):
    starts: str
    does: str


class WholeFault(Closed):
    kind: str                                         # a fault list of read_text.md (writer.FAULTS)
    sentences: list[str]


class WholeRead(Closed):
    """The cold reader's record (DESIGN.md §5)."""
    model: str | None
    said: str | None
    answers: str | None
    parts: list[WholePart]
    faults: list[WholeFault]
    changed: bool
    what_changed: str | None
    mark: str | None
    withdrawn: bool


class WholeShare(Closed):
    kind: Literal["who", "story", "why", "tie", "brings", "other"]
    words: int
    share: int


class WholeReport(Closed):
    """A letter's report (LETTER-DESIGN-REVISED.md §4), which fails nothing."""
    other_side: bool
    ends_on_wish: bool
    ties: int
    share: list[WholeShare]
    about_you: int
    about_job: int
    figures: list[str]
    tools: list[str]


class WholeFlag(Closed):
    """A flag still standing after the mend passes, on its sentence (DESIGN.md §7.1, §7.3)."""
    n: int | None
    sentence: str | None
    check: str
    kind: Literal["fails", "shown", "reported"]
    why: str
    words: int | None


class WholeSentence(Closed):
    n: int
    text: str


class WholeComment(Closed):
    n: list[int]
    kind: str                                         # one of read_outside.md's twelve (writer.OUTSIDE_KINDS)
    sentences: list[WholeSentence]
    quote: str
    comment: str


class WholeOutside(Closed):
    """The outside reader's record (issue 1197): its model, the point it got, its mark when its call failed, and its
    comments on their numbered sentences."""
    model: str | None
    point: str | None
    mark: str | None
    comments: list[WholeComment]


class WholeFinding(Closed):
    """A finding of the fact check on a onecall letter (issue 1349), with what the revise did with it."""
    sentence: str
    claim: str
    against: str
    problem: str
    took: bool | None
    why: str | None


class WholeNote(Closed):
    """A note of the reading note on a onecall letter (issue 1349), on a sentence or "paragraph N"."""
    about: str
    note: str
    took: bool | None
    why: str | None


class WholeFacts(Closed):
    model: str | None
    mark: str | None
    findings: list[WholeFinding]


class WholeStyle(Closed):
    model: str | None
    mark: str | None
    notes: list[WholeNote]


class WholeReview(Closed):
    """A onecall letter's two reads and its revise (issue 1349): the findings and notes, whether the revise was called
    and its revision stands, why a revision was dropped, the revise's failure, and how far over the limit it still is."""
    facts: WholeFacts
    style: WholeStyle
    called: bool
    revised: bool
    dropped: list[str]
    failure: str | None
    over: list[str]


class WholeText(Closed):
    """How a text the whole-text writer drafted was built: its model, when, its passes, whether it is a letter, the
    plan, pass 1's text where it changed since, the cold reader's record, a letter's report, the flags left, and the
    outside reader's record, sent only where the draft stores one."""
    model: str | None
    at: str | None
    passes: int
    letter: bool
    plan: WholePlan | None
    first_text: str | None
    read: WholeRead | None
    report: WholeReport | None
    flags: list[WholeFlag]
    outside: WholeOutside | None = sometimes()
    review: WholeReview | None = sometimes()          # a letter of the one-call writer only (issue 1349)


class FormAdded(Closed):
    """POST /api/applications/:id/form/add: the user's own questions added to the form (issue 741), the job drafting the ones a
    draft is written for (null when none is), the form's view, and the questions already on the form and so not added,
    with the line that says so (null with none). A refusal is a 422 or a 409 whose detail is the sentence (§5)."""
    job_id: int | None
    form: FormView
    not_added: list[str]
    said: str | None


class ConfirmationPage(Closed):
    url: str | None
    lines: list[str]


class SubmitView(Closed):
    """An application's submit as the console shows it (apply.submit_view, §6)."""
    waiting: int | None
    pending: JobState | None
    line: str | None
    ask: str | None
    confirmation: bool
    confirmation_page: ConfirmationPage | None
    left: list[str]
    screen: bool
    browser: Literal["filling", "filled"] | None
    filled: int = sometimes()                         # while a submit's fill runs and its fields are known (issue 457)
    fields: int = sometimes()


class PrintedBullet(Closed):
    """One printed bullet: its bank ID, which the console never shows, and its text as printed."""
    key: str
    text: str | None                                  # null for an ID the bank no longer holds


class PrintedRole(Closed):
    role: str
    bullets: list[PrintedBullet]


class PrintedSection(Closed):
    section: str
    roles: list[PrintedRole]


class PageView(Closed):
    """A page's printed bullets in print order, by section and role, from the .tex its tailor compiled."""
    sections: list[PrintedSection]


class Revised(Closed):
    """The revised page waiting beside the current one."""
    job_id: int
    score: float | None
    projected: bool
    changed: int | None
    page: PageView | None


class PageJob(Closed):
    """A job on the page still to finish (db.page_jobs), with a tailor's pass while it runs (issue 457)."""
    id: int
    kind: JobKind
    kind_said: str
    kind_title_said: str
    state: JobState
    pass_: int = Field(default=None, alias="pass", json_schema_extra=_no_default)
    passes: int = sometimes()


class Neighbour(Closed):
    """The previous or the next application in Tonight's order."""
    application_id: int
    company: str | None
    title: str | None


class Built(Closed):
    """The job whose passes the workspace's History shows (issue 654): the newer of the posting's newest tailor and, on a
    tailored posting, its newest revise, the job the classic console's Layers opens."""
    job_id: int
    kind: Literal["tailor_resume", "revise_resume"]


class Workspace(Closed):
    """GET /api/applications/:id: the workspace in one read (issue 450)."""
    id: int
    posting_id: int
    company: str | None
    title: str | None
    variant: str | None
    submitted_at: str | None
    outcome: str
    has_page: bool
    outside_said: str | None                          # "Sent outside Jobigent", in place of its page (issue 2516)
    posting: WorkspacePosting
    review: WorkspaceReview | None
    fixes: Fixes
    form: FormView
    form_page: FormPage | None
    fill: Open | None                                 # the fill's trace, the answers (apply.trace_view)
    fill_job_id: int | None
    cost: ApplicationCost
    submit: SubmitView
    live: Live
    revised: Revised | None
    page: PageView | None
    jobs: list[PageJob]
    step: Literal[plain.TRACK]
    step_said: str
    next_step: Literal[plain.NEXT_STEPS]
    next_step_said: str
    previous: Neighbour | None
    next: Neighbour | None
    built: Built | None                               # issue 654: the job History opens, null with neither
    by_hand_priority: int = sometimes()               # only a listed company's page: no server fill (issue 932)
    draft_estimate: Estimate = sometimes()            # only while Draft again would make the company's notes (issue 2187)


# ------------------------------------------------------------- GET /api/jobs/:id (issue 654)

class ShownLine(Closed):
    """One line of a pass: its sentence, null for a job from before the sentences, and the check's own line."""
    said: str | None
    original: str


class ShownGroup(Closed):
    """Several of the page read's misreads under one lead sentence."""
    said: str
    items: list[str]


class PassReview(Closed):
    """A pass's review as Layers shows it."""
    score: float | None
    verdict: str | None
    borderline: str | None
    unscored: str | None
    landed: bool


class ShownPass(Closed):
    """One pass of a tailor or a revise in plain sentences, each beside its original line (scorecard.job_view)."""
    headline: str
    failures: list[ShownLine]
    warnings: list[ShownLine]
    fallbacks: list[ShownLine]
    applied: list[ShownLine]
    change: str | None
    change_refused: str | None
    restored: str | None
    page_read: list[str | ShownGroup]
    review: PassReview | None


class Shown(Closed):
    """GET /api/jobs/:id's `shown`: the passes, the landed line, and a revise's changes, a parked review's Scorecard and
    the revised page's review, those three open (§6)."""
    passes: list[ShownPass]
    landed: str | None
    changes: Open | None
    scorecard: Open | None
    revised: Open | None


class JobNow(Closed):
    """POST /api/jobs/:id/now's reply (issue 2077): the job as it stands, and what it does now, in words."""
    job_id: int
    state: JobState
    said: str


class Job(Closed):
    """GET /api/jobs/:id (issue 654): a job, and on a tailor, a review or a revise how its page was built (`shown`).
    The job's own row and the words beside it are open: each is optional here, so a reply naming only the four typed
    keys, as the sample fixtures do, answers the model too."""
    id: int
    kind: JobKind
    state: JobState
    shown: Shown | None                               # null for a job of any other kind
    user_id: int = sometimes()
    payload: Open = sometimes()
    priority: int = sometimes()
    parent_job_id: int | None = sometimes()
    created_at: str = sometimes()
    started_at: str | None = sometimes()
    finished_at: str | None = sometimes()
    result: Open = sometimes()
    error: str | None = sometimes()
    attempts: int = sometimes()
    max_attempts: int = sometimes()
    run_after: str | None = sometimes()
    connection_deferred_at: str | None = sometimes()
    overnight: int = sometimes()
    at_once: int = sometimes()                        # 1 once the user asked for it now: its calls wait for no batch (issue 2077)
    batch: BatchWait | None = sometimes()             # a waiting job's alone (issue 2077)
    cancel_requested_at: str | None = sometimes()
    claimed_by: str | None = sometimes()
    posting: PostingRef | None = sometimes()
    kind_said: str = sometimes()
    kind_title_said: str = sometimes()
    reason_said: str | None = sometimes()
    screen: bool | None = sometimes()
    triage_flags_said: list[str] = sometimes()        # a tailor's, a review's and a revise's alone (issue 410)


# ------------------------------------------------------------- GET /api/applications (issue 480)

class ApplicationNote(Closed):
    """One of the user's notes on an application, or on its posting, newest first; a deleted one is never sent (§5, build 6c),
    marked where it was written (issue 699)."""
    id: int
    text: str
    created_at: str
    edited_at: str | None
    written_on: Literal["application", "posting"]


class OutcomeChange(Closed):
    """One status change, newest `changed_at` first (§5, build 6c)."""
    outcome: Literal[db.OUTCOMES]
    changed_at: str
    created_at: str
    note: str | None                                  # the user's short note on it (issue 2516)
    logged_by: Literal[db.LOGGED_BY] | None           # who recorded it, null before issue 2516


class ApplicationRow(Closed):
    """One application as GET /api/applications lists it, and as its outcome, call, sent date and note routes answer
    (api.application_row): the application's own columns, its posting's company, title, variant and flags, its notes
    and status changes, the morning call in words, the Scorecard, the fill's trace, the submit view, the form section,
    the page Fill the form opens and the posting's newest fill job. Its open parts are the answers, the review as its
    engine stored it, the form's drafts, the Scorecard and the fill's trace, as on GET /api/applications/:id."""
    id: int
    user_id: int
    posting_id: int | None
    resume_path: str | None
    cover_letter_path: str | None
    tailor_model: str | None
    tailor_prompt_hash: str | None
    answers: Open | None
    screenshot_path: str | None
    review: Open | None
    review_score: float | None
    review_verdict: str | None
    review_model: str | None
    review_prompt_hash: str | None
    submitted_at: str | None
    submit_mode: Literal[db.SUBMIT_MODES] | None
    outcome: Literal[db.OUTCOMES]
    form_drafts: Open | None
    morning_call: Literal[db.MORNING_CALLS] | None
    drop_reason: Literal[db.DROP_REASONS] | None
    drop_note: str | None
    morning_call_at: str | None
    sent_via: Literal[db.SENT_VIA] | None             # how it was sent, when said (issue 2516)
    outside_said: str | None                          # "Sent outside Jobigent", for its page, answers and cost; else null
    company: str | None
    title: str | None
    variant: str | None
    triage_flags: list[str]
    notes: list[ApplicationNote]
    posting_notes: list[ApplicationNote]              # its posting's notes, beside its own, nothing copied (issue 699)
    note_count: int                                   # its posting's live notes (issue 699)
    outcome_history: list[OutcomeChange]
    outcome_since: str | None
    outcome_undated: bool
    morning_call_said: str | None
    drop_reason_said: str | None
    triage_flags_said: list[str]
    scorecard: Open | None
    fill: Open | None                                 # the fill's trace, {rows, line} (apply.trace_view)
    submit: SubmitView
    form: FormView
    form_page: FormPage | None
    fill_job_id: int | None
    by_hand_priority: int = sometimes()               # only a listed company's application (issue 375)
    changed: bool = sometimes()                       # the outcome, its undo and a posting's send alone say whether (issue 2516)
    said: str = sometimes()                           # they changed anything, and what, in words


class Applications(RootModel[list[ApplicationRow]]):
    """GET /api/applications: every application, newest first, an unsent one whose posting is archived left out (§5)."""


class OutcomeCounts(Closed):
    """How many sent applications the words find at each outcome (db.OUTCOMES)."""
    pending: int
    screen: int
    onsite: int
    offer: int
    turned_down: int


class ApplicationsPage(Closed):
    """GET /api/applications/page (issue 1817): one page of the sent applications the words and the chip find, the
    counts, every filled one the words find, and the one `open` names, each row as GET /api/applications gives it."""
    sent: list[ApplicationRow]
    total: int
    page: int
    pages: int
    size: Literal[db.PAGE_SIZES]
    sent_total: int
    counts: OutcomeCounts
    filled: list[ApplicationRow]
    opened: ApplicationRow | None


# ------------------------------------------------------------- GET /api/search (issue 999)

class SearchCompany(Closed):
    """A company whose name holds every word: how many postings it has, and applications as the Applications list
    holds them."""
    id: int
    name: str
    postings: int
    applications: int


class SearchApplication(Closed):
    """An application found: by name (company and title) or by text (the posting's description, the user's notes)."""
    id: int
    posting_id: int
    company: str | None
    title: str | None
    submitted_at: str | None
    submit_mode: Literal[db.SUBMIT_MODES] | None
    outcome: Literal[db.OUTCOMES]
    review_score: float | None
    matched: Literal["name", "text"]


class SearchPosting(Closed):
    """A posting found, any posting, archived, skipped and blocked ones too; none shown as an application above."""
    id: int
    company: str | None
    title: str | None
    location: str | None
    verdict: Literal["apply", "consider", "skip", "blocked"] | None
    state: Literal[db.POSTING_STATES]
    archived: bool
    matched: Literal["name", "text"]


class SearchMore(Closed):
    """Whether each group had more rows than it shows."""
    companies: bool
    applications: bool
    postings: bool


class SearchPiece(Closed):
    """A piece of a snippet: `hit` marks a word that was found."""
    text: str
    hit: bool


class SearchRow(Closed):
    """A record that holds every word (issue 1916): its kind and id, the company and the title it is known by (a saved
    answer's question, a wrong fact's item), its day, `open`, the new console's address that shows it, how it was found,
    `typo` with a letter or two wrong, `state` by a word that names its state, the field of it that holds the words, and
    that field's piece round them. What no table holds (issue 1911) has its own key as its id where it has no number."""
    kind: Literal[(*search_index.KINDS, *(kind for kinds in search_index.HELD.values() for kind in kinds))]
    id: int | str
    company: str | None
    title: str | None
    at: str | None
    open: str
    matched: Literal["name", "text", "typo", "state"]
    field: Literal["company", "domain", "about", "title", "location", "description", "reason", "requirement", "cover_letter",
                   "draft", "sent", "question", "answer", "wording", "note", "page", "state",
                   *(kind for kinds in search_index.HELD.values() for kind in kinds)]
    snippet: list[SearchPiece]


class SearchGroup(Closed):
    """The rows of one kind, the best first, and whether it had more."""
    kind: Literal[(*search_index.GROUPS, *search_index.HELD)]
    rows: list[SearchRow]
    more: bool


class Search(Closed):
    """GET /api/search?q=: the words asked, each group's rows, and whether it had more (db.search); `groups`, the same
    of everything the database holds and of what the API holds in memory; and `indexing`, the sentence while the index is still being filled."""
    q: str
    companies: list[SearchCompany]
    applications: list[SearchApplication]
    postings: list[SearchPosting]
    more: SearchMore
    indexing: str | None
    groups: list[SearchGroup]


# ------------------------------------------------------------- a posting's notes (issue 699)

class PostingNote(Closed):
    """One of the user's notes on a posting, in the user's own words."""
    id: int
    text: str
    created_at: str
    edited_at: str | None


class PostingNotes(Closed):
    """POST /api/postings/:id/notes, PUT and DELETE /api/postings/:id/notes/:note_id: the posting's live notes, newest
    first, and their count."""
    posting_id: int
    notes: list[PostingNote]
    note_count: int


# ------------------------------------------------------------- GET /api/postings/:id (the drawer, issue 831)

class SectionBlock(Closed):
    """One block of the posting's text and the label Jev gave it; `p` null for an answer with no probabilities."""
    heading: str
    label: str                                        # an option of jev_sections.md
    p: float | None
    probabilities: dict[str, float]


class PostingSections(Closed):
    """`sections`: the posting's sections as Jev labelled them (posting_sections.read, §2.6; issue 708). Every key is
    optional, since it is `{}` before the read; a read sends them all, `whole` only when not `readable`."""
    blocks: list[SectionBlock] = sometimes()
    readable: bool = sometimes()
    about_company: str = sometimes()
    about_role: str = sometimes()
    responsibilities: str = sometimes()
    working_there: str = sometimes()
    requirements: str = sometimes()
    whole: str = sometimes()                          # only a posting with no readable sections
    model: str = sometimes()
    prompt_hash: str = sometimes()
    llm_call_id: int = sometimes()
    at: str = sometimes()


class WorkLine(Closed):
    """One line of the role's work, labelled and ranked (questions.read_work)."""
    key: str
    text: str
    section: str
    label: Literal["core", "supporting", "general"]
    p: float
    probabilities: dict[str, float]
    rank: int


class WorkCall(Closed):
    """The call that read the lines."""
    model: str
    prompt_hash: str
    llm_call_id: int
    at: str


class LineEvidence(Closed):
    """Which of the user's topics answers one line (questions.evidence); `topic` null when none does."""
    topic: str | None
    best: str | None
    p: float
    strength: float = sometimes()                     # a read from before issue 806 has none
    none: float
    answered: bool
    ranked: list[list[str | float]]                   # the first three, each [topic, p]
    probabilities: dict[str, float]
    llm_call_id: int
    prompt_hash: str


class WorkDomain(Closed):
    """The company's field (questions.domain); `topic` null for a field that is none of the user's."""
    option: str
    topic: str | None
    p: float
    probabilities: dict[str, float]
    llm_call_id: int
    prompt_hash: str


class PostingWork(Closed):
    """`work`: the role's work (§2.6, The form questions; issue 742), each part sent once it is read, `{}` before."""
    lines: list[WorkLine] = sometimes()
    work: WorkCall = sometimes()
    evidence: dict[str, LineEvidence] = sometimes()   # by the line's key
    evidence_hash: str = sometimes()
    domain: WorkDomain = sometimes()


class DeadlineLine(Closed):
    """One date the description gives, with Jev's answer (deadline.judge)."""
    key: str
    date: str
    words: str
    above: str
    below: str
    choice: Literal["apply_by", "not_final", "start_or_event", "other"] | None
    probabilities: dict[str, float]
    counts: bool
    unsure: bool
    resolved: str | None = sometimes()                # only a line that counts or is unsure: the date Python read
    why: str | None = sometimes()                     # beside it: why Python read none


class DeadlineArchive(Closed):
    """The archive a passed deadline made (deadline.archive_one)."""
    at: str
    deadline: str
    reason: str


class DeadlineRead(Closed):
    """`deadline_read`: the deadline read (deadline.read_posting, §2.3; issue 1377). Every key is optional, since it is
    `{}` before the read; a read sends `at`, `lines`, `left_out` and `deadline`, and its call's keys when one was made."""
    at: str = sometimes()
    lines: list[DeadlineLine] = sometimes()
    left_out: int = sometimes()
    errors: list[str] = sometimes()                   # only lines whose words the description lacks
    model: str = sometimes()                          # with prompt_hash and llm_call_id, only when a line was asked
    prompt_hash: str = sometimes()
    llm_call_id: int = sometimes()
    deadline: str | None = sometimes()
    archived: DeadlineArchive = sometimes()           # only once it archived the posting


class PostingDetail(PostingRow):
    """GET /api/postings/:id (§5, Response shapes: posting; issue 831): the posting the drawer reads, built by the
    function that builds a Postings row (api.with_row_items, api.with_pages), with what only the posting's own
    detail carries (db.POSTING_LARGE): its stored text and HTML; the model reads kept on it, the posting's sections,
    the role's work and the deadline read typed (issue 1496), the extractor's view and the list it replaced open (§6),
    each `{}` or `[]` before any read; and the user's notes on it, newest first (issue 699)."""
    jd_text: str | None
    jd_html: str | None
    requirement_extraction: Open
    requirement_list_previous: list[Open]
    sections: PostingSections
    work: PostingWork
    deadline_read: DeadlineRead
    notes: list[PostingNote]
    outside_said: str | None                          # "Sent outside Jobigent" when it was sent with no page (issue 2516)


# ------------------------------------------------------------- GET /api/gate-1 (Stopped by rules, issue 831)

class Gate1Row(Closed):
    """A posting gate 1 decided, in the panel's lean shape (db._GATE_1_ROW): a hard stop's block or a rule's skip,
    its reason's code, and its group (db.with_copies, issue 194)."""
    id: int
    company: str | None
    title: str | None
    location: str | None
    url: str
    last_seen: str
    triage_rationale: str | None
    triage_verdict: Literal["skip", "blocked"]
    state: Literal[db.POSTING_STATES]
    triage_at: str | None
    gate_1_reason: str | None
    links: list[GroupLink]
    copies: list[GroupCopy]
    by_hand_priority: int = sometimes()               # only a listed company's row (issue 375)


class Gate1Totals(Closed):
    """Each group's count of postings (db.GATE_1_GROUPS, the blocks first)."""
    blocks: int
    citizenship: int
    outside_us: int
    short_term: int
    title: int
    off_field: int


class Gate1Next(Closed):
    """Each group's cursor for its next page, `<triage_at>|<id>`, null when there is none."""
    blocks: str | None
    citizenship: str | None
    outside_us: str | None
    short_term: str | None
    title: str | None
    off_field: str | None


class Gate1Panel(Closed):
    """GET /api/gate-1: the hard stops' blocks, then gate 1's skips by rule, each group its latest db.GATE_1_PAGE,
    with every group's total and next cursor (§5, issue 171)."""
    blocks: list[Gate1Row]
    citizenship: list[Gate1Row]
    outside_us: list[Gate1Row]
    short_term: list[Gate1Row]
    title: list[Gate1Row]
    off_field: list[Gate1Row]
    totals: Gate1Totals
    next: Gate1Next


class Gate1Page(Closed):
    """GET /api/gate-1?group=&after=: one group's next page, its total and the cursor after it."""
    rows: list[Gate1Row]
    total: int
    next: str | None


class Gate1(RootModel[Gate1Panel | Gate1Page]):
    """GET /api/gate-1: the panel, or with `group` and `after` that group's next page."""


# Each typed route, by its path, and its model: api.py attaches these, and the contract test calls every one (§6).
# ------------------------------------------------------------- the You page (issue 454)

class ItemNote(Closed):
    """A "This is wrong" note the user hasn't cleared, beside its item."""
    id: int
    note: str
    created_at: str


class Wording(Closed):
    """Another wording the user confirmed a saved answer answers, as the form asked it, and when."""
    id: int
    wording: str
    at: str


class AnswerOrigin(Closed):
    """The posting a saved answer was first given for."""
    posting_id: int
    company: str | None
    title: str | None


class LastUse(Closed):
    """Where a saved answer was last used: the application whose fill named it and when; only `at` when the row's own
    `last_used` is all there is."""
    application_id: int | None
    posting_id: int | None
    company: str | None
    title: str | None
    at: str | None


class SavedAnswer(Closed):
    """One saved answer, as GET /api/answers lists it and POST /api/answers/:id/wordings replies."""
    id: int
    question: str | None
    answer: str | None
    char_limit: int | None
    source: Literal["tailor", "you"]
    source_said: str
    model: str | None
    origin: AnswerOrigin | None
    wordings: list[Wording]
    times_used: int
    last_used: LastUse | None
    last_used_said: str
    notes: list[ItemNote]


class Answers(Closed):
    """GET /api/answers: every saved answer, newest first, and the line an empty list shows, null otherwise."""
    answers: list[SavedAnswer]
    empty_said: str | None


class ProfileField(Closed):
    """A profile field the forms use: its value as a form gets it, or "Not set" and where to set it."""
    key: str
    label: str
    value: str | list[str] | None
    set: bool
    said: str | None
    where: str | None
    notes: list[ItemNote]


class Profile(Closed):
    """GET /api/you/profile: read only, and why."""
    read_only_said: str
    fields: list[ProfileField]


class LedgerFact(Closed):
    id: str
    kind: str | None
    text: str
    audience: str | None
    value: str | None
    confidence: str | None
    notes: list[ItemNote]


class LedgerProject(Closed):
    id: str
    name: str | None
    employer: str | None
    period: str | None
    role: str | None
    audience: str | None
    tech: list[str]
    never_say: list[str]
    bullets: int
    bullet_ids: list[str]
    facts: list[LedgerFact]
    notes: list[ItemNote]


class Facts(Closed):
    """GET /api/you/facts: each ledger project, read only, and why."""
    read_only_said: str
    projects: list[LedgerProject]


class WrongNote(Closed):
    """POST /api/you/notes and POST /api/you/notes/:id/clear: the note, its item in words, and where it is fixed."""
    id: int
    item: str
    item_said: str
    place: str
    note: str
    created_at: str
    cleared_at: str | None



# ------------------------------------------------------------- GET /api/applications/:id/compare (issue 451)

class PagePlace(Closed):
    """Where a bullet prints: its section, its role's line as the page view gives it, and its place under it from 1."""
    section: str
    role: str
    place: int


class WordRun(Closed):
    """A run of a reworded bullet's words: on both pages, only on the current one, or only on the revised one."""
    kind: Literal["same", "removed", "added"]
    text: str


class PageMark(Closed):
    """One bullet that differs between the two pages, with its one mark, built from the pages, never from a fix."""
    mark: Literal[plain.MARKS]
    key: str                                          # its bank ID, which the console never shows
    text: str | None                                  # as printed: the revised page's, a removed bullet's the current one's
    section: str
    role: str
    place: int
    from_: PagePlace = Field(default=None, alias="from", json_schema_extra=_no_default)   # a moved bullet's place before
    to: PagePlace = sometimes()                       # and after
    runs: list[WordRun] = sometimes()                 # a reworded bullet's words, and a moved one's when they changed too
    said: str


class MarkCounts(Closed):
    total: int
    added: int
    removed: int
    moved: int
    reworded: int


class PageScore(Closed):
    score: float | None
    verdict: str | None
    projected: bool


class RevisedScore(PageScore):
    projection: float | None                          # what the fixes projected, beside a reviewed page's own score


class CompareScores(Closed):
    current: PageScore
    revised: RevisedScore


class Asked(Closed):
    """A fix the user ticked, or the user's own words, done or not done with why, from the revise job's record and the two pages."""
    kind: Literal["fix", "words"]
    action: str | None
    said: str
    serves: str
    status: Literal["done", "not_done"]
    status_said: str
    why: str


class Compare(Closed):
    """GET /api/applications/:id/compare: the current page and the revised one waiting, compared bullet by bullet."""
    application_id: int
    job_id: int
    counts: MarkCounts
    count_said: str
    scores: CompareScores
    scores_said: str
    measured: str | None
    notes: list[str]
    changes: list[PageMark]
    asked: list[Asked]
    current: PageView
    revised: PageView

# ------------------------------------------------------------- Add's routes (issue 672)

class IngestCheck(Closed):
    """GET /api/ingest/check: the link's kind as POST /api/ingest would route it, its line (null for a posting's link,
    whose line names its board), and its ATS for a posting or a board (api.classify; §5, issue 407)."""
    kind: Literal["posting", "board", "linkedin", "other", "invalid"]
    kind_said: str | None
    ats: str | None


class NotStarted(Closed):
    """Why a Tonight add started no triage (api.tonight_add, issue 1017): the reason and its line."""
    reason: Literal["copy", "archived", "pending", "hand_skip", "past_triage", "blocked"]
    said: str


class Ingested(Closed):
    """POST /api/ingest, every shape in one model (§5): a link saved, `posting_id` and `created`, `job_id` its page's
    read, false for one saved or known before (issue 1705); a pasted posting written,
    `posting_id`, `created: true` and `blocked`; a known posting, `created: false` with `pending` and `pending_said`;
    one brought back from the archive, `unarchived: true` and, for the user's own or a held auto add's, `untriaged` and
    `blocked`. Each with `when` (api.add_outcome), `tonight` with `when: tonight`, and an auto add's `nightly` and
    `untriaged` (api.auto_said); `link_read` while the posting's page isn't read (api.unread_said, issue 1747), no
    other reply having it; a Tonight add's `queued` and `not_started` (api.tonight_add, issue 1017); and
    `skip_said` when a rule skips the posting (api.skip_said, issue 1678)."""
    job_id: int | None
    posting_id: int                                   # every add has its posting (issue 1705)
    created: bool
    blocked: str | None = sometimes()                 # a paste's hard stop; one brought back that is the user's own
    pending: JobState | None = sometimes()            # a known posting's pending triage, as it stands
    pending_said: str | None = sometimes()            # beside `pending` (issue 407)
    unarchived: Literal[True] = sometimes()           # brought back from the archive
    untriaged: bool = sometimes()                     # one brought back that is the user's own; an auto add's posting
    when: Literal["tonight", "now"] | None
    tonight: str = sometimes()                        # with `when: tonight`, the start
    nightly: Literal["on", "off", "no_budget"] = sometimes()   # an auto add's (#169)
    queued: int = sometimes()                         # a Tonight add's: the triages it started, 0 or 1 (issue 1017)
    not_started: NotStarted | None = sometimes()      # a Tonight add's: why it started none, else null (issue 1017)
    skip_said: str = sometimes()                      # a rule skips it: why, and that it is in the queue (issue 1678)
    link_read: LinkRead = sometimes()                 # only a link whose page isn't read yet (issue 1747)


class Queued(Closed):
    """POST /api/companies and POST /api/poll: the job queued, a discovery or the poll (a pending poll_all, not doubled)."""
    job_id: int


class Lifted(Closed):
    """POST /api/postings/:id/lift: the posting's pending triage, moved to the front, as it stands now, and its
    line, naming the batch a waiting one waits for (issue 2185)."""
    job_id: int
    pending: JobState
    pending_said: str


class Unarchived(Closed):
    """POST /api/postings/:id/unarchive: its triage as it stands, null for one that comes back untriaged, expired or a
    copy; the posting as db.posting gives it, open, since no model holds that shape yet; and, for the user's own, `untriaged`
    and `blocked` (api.back_untriaged)."""
    job_id: int | None
    pending: JobState | None
    posting: Open
    untriaged: bool = sometimes()
    blocked: str | None = sometimes()


class CompanyDropped(Closed):
    """POST /api/companies/:id/drop (issue 2073): the company, no longer polled or searched, and its waiting searches
    dismissed."""
    company_id: int
    status: Literal["dormant"]
    dismissed: list[int]


class LinkReadAgain(Closed):
    """POST /api/postings/:id/read: the job reading the saved link's page, and the posting as a row shows it (issue 1705)."""
    job_id: int
    posting: Open


class Described(Closed):
    """POST /api/postings/:id/description: the triage its add had asked for, null for none; the hard stop's words, null for
    none; and the posting as a row shows it (issue 1705)."""
    job_id: int | None
    blocked: str | None
    posting: Open


class LinkSet(Closed):
    """PUT /api/postings/:id/link: the parked adds of that link it settled, and the posting as a row shows it (issue 1705)."""
    settled: list[int]
    posting: Open


ROUTES: dict[str, type[BaseModel]] = {
    "/api/meta": Meta,
    "/api/activity": Activity,
    "/api/alarms": Alarms,
    "/api/estimates": Estimates,
    "/api/costs": Costs,
    "/api/stats/daily": Daily,
    "/api/funnel": Funnel,                            # Insights reads these three (issue 484)
    "/api/stats/kinds": RoleStats,
    "/api/triage-all": TriageAllForecast,             # its GET, the pile's question; the POST carries none
    "/api/tailor-all": TailorAllForecast,             # its GET, the list's question; the POST carries none (issue 2078)
    "/api/notifications": Notifications,
    "/api/notifications/read": NotificationsRead,
    "/api/notifications/{notification_id}": NotificationOpened,   # one opened (issue 2073)
    "/api/postings/archive": ArchivedMany,
    "/api/applications": Applications,
    "/api/applications/page": ApplicationsPage,
    "/api/postings/{posting_id}/notes": PostingNotes,
    "/api/postings/{posting_id}/notes/{note_id}": PostingNotes,
    "/api/applications/{application_id}": Workspace,
    "/api/applications/{application_id}/compare": Compare,
    "/api/applications/{application_id}/cost": ApplicationCost,
    "/api/applications/{application_id}/fixes": Fixes,
    "/api/applications/{application_id}/live": Live,
    "/api/applications/{application_id}/unsent": Unsent,
    "/api/applications/{application_id}/outcome/undo": ApplicationRow,   # issue 2516
    "/api/postings/{posting_id}/applied": ApplicationRow,               # a send on any posting (issue 2516)
    "/api/connector/rejection": ConnectorDone,        # the Claude connector's three (issue 2517)
    "/api/connector/applied": ConnectorDone,
    "/api/connector/undo": ConnectorDone,
    "/api/applications/{application_id}/form-link": FormLinkSaved,
    "/api/applications/{application_id}/form/answer": FormAnswerSaved,
    "/api/applications/{application_id}/form/add": FormAdded,           # the user's own questions (issue 741)
    "/api/applications/{application_id}/form/fields/{key}": FormView,   # DELETE: one the user added, removed
    "/api/applications/{application_id}/browser": BrowserReported,
    "/api/jobs/{job_id}": Job,
    "/api/jobs/{job_id}/now": JobNow,
    "/api/tonight": Tonight,
    "/api/postings": Postings,
    "/api/nightly": Nightly,
    "/api/settings": Settings,                        # Settings reads it and its two writes answer it (issue 483)
    "/api/settings/{knob}": Settings,
    "/api/settings/{knob}/reset": Settings,
    "/api/answers": Answers,
    "/api/answers/{answer_id}/wordings": SavedAnswer,
    "/api/you/profile": Profile,
    "/api/you/facts": Facts,
    "/api/you/notes": WrongNote,
    "/api/you/notes/{note_id}/clear": WrongNote,
    "/api/ingest/check": IngestCheck,                 # Add's six (issue 672)
    "/api/ingest": Ingested,
    "/api/companies": Queued,
    "/api/companies/{company_id}/drop": CompanyDropped,   # issue 2073
    "/api/poll": Queued,
    "/api/postings/{posting_id}/lift": Lifted,
    "/api/postings/{posting_id}/unarchive": Unarchived,
    "/api/search": Search,                            # Search and jump (issue 999)
    "/api/postings/{posting_id}/read": LinkReadAgain,  # a saved link's two, and a pasted posting's link (issue 1705)
    "/api/postings/{posting_id}/description": Described,
    "/api/postings/{posting_id}/link": LinkSet,
    "/api/postings/{posting_id}": PostingDetail,      # the drawer's two reads and Stopped by rules' (issue 831)
    "/api/postings/{posting_id}/cost": ApplicationCost,
    "/api/gate-1": Gate1,
}


def responses(path: str) -> dict:
    """The `responses` argument a typed route passes to FastAPI: its 200's model, for the schema only."""
    return {200: {"model": ROUTES[path]}}
