// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md). Tonight's rules as
// plain functions, no React: the headline's two sentences from the read's counts; each row's track step, its next step
// in words and its one button, from the row's own fields (plain.workspace_step's order, issue 450); which one control
// holds the page's only filled button (the plan's §4.1 and §2); the Nightly switch's lines and its save (§17.2); and the
// time until the next run. GET /api/tonight is served (issue 409) and read with schema.ts's types.

import type { components } from "../../api/schema";
import { type Progress, tailorProgress, unknownProgress } from "../../kit/Progress";
import { localTime } from "../../kit/time";
import { verdictWord } from "../../kit/verdict";
import { readFailed } from "../postings/LinkRead";
import { offersAnyway } from "../postings/model";

type Schemas = components["schemas"];
export type TonightRead = Schemas["Tonight"];
/** A row as GET /api/tonight sends it. */
export type Row = Schemas["Row"];
/** A need as GET /api/tonight sends it, and `changes`, how many changes a revised page waiting holds: not served yet (a
 * backend issue adds it to contract.Need), so the page is built on it now and draws it when it comes. */
export type Need = Schemas["Need"] & { changes?: number };
export type WatchAlarm = Schemas["WatchAlarm"];
export type Working = Schemas["Working"];
export type Nightly = Schemas["Nightly"];
export type NightlyIn = Schemas["NightlyIn"];
export type Action = Schemas["RouteAction"] | Schemas["PageAction"];
/** A running job as the frame's GET /api/activity gives it: a tailor's pass and passes (issue 457). */
export type RunningJob = Pick<Schemas["RunningJob"], "pass" | "passes">;

/** The lanes under Needs you, in the page's order. */
export const LANES = ["ready", "almost", "moving", "to_tailor", "to_look"] as const;
export type Lane = (typeof LANES)[number];

export const LANE_TITLES: Record<Lane, string> = {
  ready: "Ready to send", almost: "Almost ready", moving: "In motion", to_tailor: "Next to tailor", to_look: "Worth a look",
};
export const LANE_HINTS: Record<Lane, string> = {
  ready: "Passed every check, and no review holds it back", almost: "A page exists. It needs a look or a revise first.",
  moving: "Being built, reviewed or read", to_tailor: "Worth applying to. No page yet.", to_look: "Close calls. Yours to decide.",
};

/** How many Needs you shows before "Show all N". */
export const NEEDS_SHOWN = 8;

/** A whole number with its thousands grouped, "1,262": by hand, since an Intl formatter made on each call costs a
 * slow machine tens of milliseconds a page. */
export function grouped(n: number): string {
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

export function count(n: number, one: string, many = `${one}s`): string {
  return `${grouped(n)} ${n === 1 ? one : many}`;
}

export function money(dollars: number): string {
  return `$${dollars.toFixed(2)}`;
}

/** The headline's two sentences from the read's counts: what needs the user, then what is ready; one that has nothing is
 * dimmed. */
export function headline(read: Pick<TonightRead, "headline">): { needs: string; needsNone: boolean; ready: string; readyNone: boolean } {
  const { needs, ready } = read.headline;
  return {
    needs: needs ? `${count(needs, "thing needs", "things need")} you.` : "Nothing needs you.",
    needsNone: needs === 0,
    ready: ready ? `${count(ready, "page is", "pages are")} ready to send.` : "No page is ready yet.",
    readyNone: ready === 0,
  };
}

// --------------------------------------------------------------- a row

/** What a row shows: its station on the track, a job of its in motion, the next step in words and its button. */
export interface RowView {
  /** The station on the kit's Track, 0 Found to 5 Sent. */
  readonly at: number;
  /** A job on it that runs or waits, as its words and its bar; null when none. */
  readonly busy: Progress | null;
  /** A job on it queued, not yet running: its words, with no bar. */
  readonly queued: string | null;
  /** The next step in words, "Fill the form"; null while a job runs on it. */
  readonly next: string | null;
  /** The button's words; null for none. */
  readonly button: string | null;
  /** The button spends on a model, so it is outlined unless it is the page's first thing to do. */
  readonly spends: boolean;
  /** The row offers Live view: a submit still to finish with a live view to see (§17.4; `submit_live`, issue 1442). */
  readonly live?: boolean;
}

/** A job queued for the night run (issue 945): the API's `night_said`, and the button that runs it now. */
export const NIGHT_WAITS = "Waiting for the night run";
export const TAILOR_NOW = "Tailor now";
/** A posting whose knockout the tailor found (§2.6, Knockouts), or one of the user's own that triage or a rule skipped (issue
 * 1678): its button tailors past it, asked first (issue 932). */
export const TAILOR_ANYWAY = "Tailor anyway";
/** A review that only asks for the page's fixes, while it runs (§17.2, the classic console's busy label; issue 932). */
export const ASKING_FIXES = "Asking for fixes";

const RUNNING = new Set(["running"]);
const MOVING = new Set(["queued", "running", "held", "waiting"]);

/** A job's words while it runs, by kind; a tailor's pass comes from the frame's GET /api/activity (issue 457). */
function running(kind: string, job: RunningJob | undefined, asking = false): Progress {
  if (kind === "tailor_resume") return tailorProgress(job ?? {});
  if (kind === "review_resume" && asking) return unknownProgress(`${ASKING_FIXES}.`, ASKING_FIXES);
  if (kind === "review_resume") return unknownProgress("Reviewing the page.", "Reviewing");
  if (kind === "revise_resume") return unknownProgress("Revising the page.", "Revising");
  if (kind === "triage_posting" || kind === "check_evidence") return unknownProgress("Being read.", "Reading the posting");
  return unknownProgress("Working on it.", "Working");
}

/** One of the user's own that a hard stop, a rule or triage rejected, which the queue holds with its reason (§2.5, issue 1678). */
export function ruledOut(row: Pick<Row, "state" | "triage_verdict">): boolean {
  return row.state === "rejected" && (row.triage_verdict === "skip" || row.triage_verdict === "blocked");
}

/** A row's view. Its step and next step follow the workspace's order (plain.workspace_step): a job in motion names
 * what it does; no page yet is tailored; a revised page waiting is compared; a projected page no review has read is
 * reviewed; a page whose review says send, or with no review, since it passed every check (issue 2019), is filled; any
 * other is revised. */
export function rowView(row: Row, jobs: ReadonlyMap<number, RunningJob> = new Map()): RowView {
  // A link whose page isn't read: its state and its two ways on are its own (postings/LinkRead.tsx, issue 1706).
  if (row.link_read) return { at: 0, busy: null, queued: null, next: null, button: null, spends: false };
  const page = row.resume_path !== null;
  const reviewed = row.review_score !== null;
  const projected = row.review_projected !== null;
  const at = row.sent ? 5 : reviewed || projected ? 3 : page ? 2 : row.triage_verdict !== null ? 1 : 0;
  // A review queued for the night leaves Review live, and a click runs it at once (§17.2): it isn't in motion.
  const tonight = row.review_job_overnight && row.review_job_state === "queued";
  // A submit still to finish says the fill bar's line (§17.4, issue 932), and the row offers Live view only while there
  // is one to see, as the workspace's bar does: none for a submit parked in Needs you (issue 1442).
  if (row.submit_said) return { at, busy: null, queued: row.submit_said, next: null, button: null, spends: false, live: row.submit_live };
  const pending = tonight && row.pending_job?.kind === "review_resume" ? null : row.pending_job;
  const inMotion = pending !== null && MOVING.has(pending.state)
    ? pending
    : row.tailor_job_state !== null && MOVING.has(row.tailor_job_state) && row.tailor_job_id !== null
      ? { id: row.tailor_job_id, kind: "tailor_resume" as const, state: row.tailor_job_state, kind_title_said: "Tailor" }
      : !tonight && row.review_job_state !== null && MOVING.has(row.review_job_state)
        ? { id: -1, kind: "review_resume" as const, state: row.review_job_state, kind_title_said: "Review" }
        : null;
  if (inMotion !== null) {
    if (RUNNING.has(inMotion.state)) {
      return { at, busy: running(inMotion.kind, jobs.get(inMotion.id), row.review_job_asking), queued: null, next: null,
               button: null, spends: false };
    }
    // A job queued for the night run, which no worker has claimed, says so (issue 945); a tailor's offers Tailor now,
    // which asks with the estimate and lifts it, and the menu's Cancel puts the posting back.
    const night = pending !== null && pending.id === inMotion.id && pending.night ? pending : null;
    if (night !== null) {
      return { at, busy: null, queued: night.night_said ?? NIGHT_WAITS, next: null,
               button: night.kind === "tailor_resume" ? TAILOR_NOW : null, spends: night.kind === "tailor_resume" };
    }
    const said = inMotion.kind === "triage_posting" && row.triage_pending_said
      ? row.triage_pending_said
      : `${inMotion.kind_title_said} waits to run.`;
    return { at, busy: null, queued: said, next: null, button: null, spends: false };
  }
  if (row.awaits_triage || row.triage_verdict === null) {
    return { at, busy: null, queued: row.triage_pending_said ?? "Not read yet.", next: null, button: null, spends: false };
  }
  // The user's own that a hard stop blocked: its reason and no tailor, as Postings does (rule 1; issue 1678).
  if (!page && ruledOut(row) && row.triage_verdict === "blocked") {
    return { at, busy: null, queued: null, next: null, button: null, spends: false };
  }
  if (!page && offersAnyway(row)) return { at, busy: null, queued: null, next: TAILOR_ANYWAY, button: TAILOR_ANYWAY, spends: true };
  if (!page) return { at, busy: null, queued: null, next: "Tailor", button: "Tailor", spends: true };
  if (row.revise_waiting) return { at, busy: null, queued: null, next: "Compare the pages", button: "Compare the pages", spends: false };
  if (projected && !reviewed) return { at, busy: null, queued: null, next: "Review the new page", button: "Review", spends: true };
  if (row.review_verdict === "send" || !reviewed) return { at, busy: null, queued: null, next: "Fill the form", button: "Fill the form", spends: false };
  return { at, busy: null, queued: null, next: "Revise", button: "Revise", spends: false };
}

/** A row's review in plain words (issue 669): "page 78.4", then the verdict's word, hold for a park (kit/verdict.ts), and "projected" and "borderline" where they apply, each a word after a comma, never a tag:
 * "page 92.5, send", "page 74.0, revise, borderline". No review and no projected score: null, and a page's row says
 * "Not reviewed" with Review and its price (NotReviewed.tsx, issue 2019). */
export function reviewWords(row: Row): { score: string; after: string[] } | null {
  if (row.review_score === null && row.review_projected === null) return null;
  const score = (row.review_score ?? row.review_projected ?? 0).toFixed(1);
  const after: string[] = [];
  if (row.review_verdict !== null) after.push(verdictWord(row.review_verdict));
  if (row.review_projected !== null && row.review_score === null) after.push("projected");
  if (row.review_borderline) after.push("borderline");
  return { score, after };
}

/** The evidence check's word after a row's fit or its No score (§17.2; the classic console's checkWord, issue 932):
 * "Nothing to check" when there was no part to rule, "Check off" when the check ended with policy.evidence_check
 * false, "unchecked" for a reply the check never read; null for a checked one, or one with no check to speak of. */
export function checkWord(row: Pick<Row, "unchecked_because" | "evidence_read">): string | null {
  if (row.unchecked_because === "nothing_to_check") return "Nothing to check";
  if (row.unchecked_because === "off") return "Check off";
  return row.evidence_read === "unchecked" ? "unchecked" : null;
}

/** The fit's place on a row with no fit, whatever its verdict and whoever decided it (issue 1657). */
export const NO_SCORE = "No score";

// --------------------------------------------------------------- the one filled button

/** Where the page's only filled button sits: a need's first action, the closed Needs you's Show, a lane row's button,
 * or Add a posting. */
export type Filled = { readonly at: "need"; readonly key: string } | { readonly at: "row"; readonly lane: Lane; readonly id: number }
  | { readonly at: "needs" } | { readonly at: "add" };

/** A need's key, the same however many before it have left: its index only when it names no job, application or
 * posting. */
export function needKey(need: Need, index: number): string {
  const named = need.job_id !== null || need.application_id !== null || need.posting_id !== null;
  return `${need.stop}-${need.job_id ?? "x"}-${need.application_id ?? "x"}-${need.posting_id ?? (named ? "x" : index)}`;
}

/** The first thing to act on, in the page's order (§4.1; issue 1085): the first Ready to send row, else the first
 * Almost ready row with a step of the user's, else the first Needs you item's first action while that section is open, else
 * the first row of Next to tailor and then Worth a look, else the first link whose read failed, its Retry (issue 1706), else, while Needs you is closed over a need with an action, its
 * Show button (issue 1458); with none, the empty page's Add a posting. Exactly one a page. */
export function filledAt(read: TonightRead, jobs: ReadonlyMap<number, RunningJob> = new Map(), needsOpen = true): Filled {
  const first = read.needs.findIndex((n) => n.next.actions.length > 0);
  const need: Filled | null = first >= 0 ? { at: "need", key: needKey(read.needs[first]!, first) } : null;
  const lanes = (names: readonly ("ready" | "almost" | "to_tailor" | "to_look")[]): Filled | null => {
    for (const lane of names) {
      const row = read[lane].find((r) => rowView(r, jobs).button !== null);
      if (row) return { at: "row", lane, id: row.id };
    }
    return null;
  };
  const stopped = read.moving.find(readFailed);
  return lanes(["ready", "almost"]) ?? (needsOpen ? need : null) ?? lanes(["to_tailor", "to_look"])
    ?? (stopped ? { at: "row" as const, lane: "moving" as const, id: stopped.id } : null)
    ?? (need !== null ? { at: "needs" } : { at: "add" });
}

/** Nothing for the user to act on: no need, no row with a button in any lane and no link whose read failed. In
 * motion may still hold rows. */
export function isEmpty(read: TonightRead): boolean {
  return filledAt(read).at === "add";
}

// --------------------------------------------------------------- tonight's run (§17.2, §6's Nightly switch)

/** "22:00", as the switch stores the machine's local hour, the way the console names it: "10:00 PM". */
export function clock12(hm: string): string {
  const [h, m] = hm.split(":").map(Number);
  if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return hm;
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}

export function windowWords(n: Pick<Nightly, "start" | "end">): string {
  return `${clock12(n.start)} to ${clock12(n.end)}`;
}

export const NIGHTLY_OFF = "Nightly is off: nothing runs tonight.";
export const NO_NIGHT_BUDGET = "Set a budget for the night first.";
export const NO_TIMES = "Set both times for the night first.";

/** What tonight's run still takes, in the classic console's three forms (§6, the Nightly switch): off; a night that
 * takes nothing; else its postings, waiting and to triage, and its budget. */
export function nightlyLine(n: Nightly): string {
  if (!n.on) return NIGHTLY_OFF;
  const t = n.tonight;
  const when = `Tonight, ${windowWords(n)}`;
  if (!t.waiting && !t.postings) {
    if (t.poller && !t.night_poller) {
      return `${when}: nothing to take. None of your postings is waiting, and the poller's ${grouped(t.poller)} new `
        + `${t.poller === 1 ? "posting waits" : "postings wait"} for night_poller, which is off.`;
    }
    if (!t.poller) return `${when}: nothing to take: no posting is waiting.`;
  }
  const takes = !t.waiting
    ? `${count(t.postings, "posting")} to triage`
    : `${count(t.waiting, "posting")} waiting in its run` + (t.postings ? ` and ${grouped(t.postings)} more to triage` : "");
  const budget = t.budget === null ? "no budget" : `budget ${money(t.budget)}`;
  return `${when}: ${takes}, ${budget}` + (t.night_poller ? ", then the poller's newest, 20 at a time." : ".");
}

/** Whether tonight's run is on now: the API sends its progress only then (issue 457). */
export function nightRunning(n: Nightly): boolean {
  const t = n.tonight;
  return typeof t.read === "number" || typeof t.round === "number" || typeof t.spent === "number";
}

/** The night's batch requests and the dollars reserved for those still out (issue 1503): "62 batch requests read, 8 to
 * read. $1.28 reserved for those to read."; null before the API gives them. */
export function requestsLine(t: Pick<Nightly["tonight"], "requests" | "reserved">): string | null {
  if (t.requests === undefined || t.reserved === undefined) return null;
  const { read, to_read: out } = t.requests;
  if (!read && !out) return "No batch request sent yet. Nothing is reserved.";
  return `${count(read, "batch request")} read, ${out ? grouped(out) : "none"} to read. `
    + (out ? `${money(t.reserved)} reserved for those to read.` : "Nothing is reserved.");
}

/** The night's jobs put off, a line a reason (issue 1503): "1,467 jobs are deferred until Dec 7, 4:30 PM. <why>", or
 * "until a batch's answers come in" for those that wait for an answer and not for a time. */
export function deferredLines(t: Pick<Nightly["tonight"], "deferred">, timeZone?: string): string[] {
  if (t.deferred === undefined) return [];
  if (!t.deferred.length) return ["No job is deferred."];
  return t.deferred.map((d) => {
    const at = d.until === null ? "a batch's answers come in"
      : localTime(d.until, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone) ?? d.until;
    return `${count(d.jobs, "job")} ${d.jobs === 1 ? "is" : "are"} deferred until ${at}. ${d.said}`;
  });
}

/** The night that takes nothing (§6, the Nightly switch; the classic console's Needs you card, issue 323, here issue
 * 932): while the switch is on and none of the user's postings waits, its line, and Turn it on when the poller's new postings
 * wait for night_poller, which is off; null while the night takes something, or the poller's batches are its work. */
export function nightNothing(n: Nightly): { line: string; turnOn: boolean } | null {
  const t = n.tonight;
  if (!n.on || t.waiting || t.postings || t.night_poller) return null;
  return { line: nightlyLine(n), turnOn: t.poller > 0 };
}

export const NIGHT_NOTHING = "Tonight takes nothing";
export const TURN_ON = "Turn it on";
export const NIGHT_POLLER_ON = "The night takes the poller's newest, 20 at a time, once yours are done.";

/** The four the switch saves with every change, or the sentence that refuses it before anything is sent. */
export function nightlyBody(on: boolean, start: string, end: string, budget: string): NightlyIn | string {
  const raw = budget.trim();
  const value = raw === "" ? null : Number(raw);
  if (value !== null && (!Number.isFinite(value) || value < 0)) return "The budget is a number of dollars, 0 or more.";
  if (on && value === null) return NO_NIGHT_BUDGET;
  if (!start || !end) return NO_TIMES;
  return { on, start, end, budget: value };
}

export function savedWords(n: Pick<Nightly, "on" | "start" | "end">): string {
  return n.on ? `Nightly is on, ${windowWords(n)}.` : "Nightly is off.";
}

// --------------------------------------------------------------- the empty page

function span(ms: number): string {
  const minutes = Math.max(1, Math.round(ms / 60_000));
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return count(rest, "minute");
  return rest ? `${count(hours, "hour")} ${count(rest, "minute")}` : count(hours, "hour");
}

/** The empty page's line: how long until the next run and its hour, the run on now, or that none runs. */
export function nextRunWords(n: Nightly, now: Date): string {
  if (!n.on) return NIGHTLY_OFF;
  if (n.budget === null) return "No nightly budget is set, so nothing runs tonight.";
  const at = clock12(n.start);
  const start = Date.parse(n.tonight.start);
  const end = Date.parse(n.tonight.end);
  if (Number.isFinite(start) && start > now.getTime()) return `The next run starts in ${span(start - now.getTime())}, at ${at}.`;
  if (Number.isFinite(start) && Number.isFinite(end) && start <= now.getTime() && now.getTime() < end) return "Tonight's run is on now.";
  return `The next run starts at ${at}.`;
}

// --------------------------------------------------------------- not read yet

export interface Backlog {
  readonly waiting: string;
  readonly cost: string | null;
}

/** The side column's Not read yet: how many wait for the model, and what reading them all costs and how many nights. */
export function backlogWords(b: TonightRead["backlog"]): Backlog {
  const waiting = b.waiting === 0
    ? "No posting waits for the model."
    : `${count(b.waiting, "posting")} ${b.waiting === 1 ? "waits" : "wait"} for the model.`;
  if (b.waiting === 0 || b.cost === null) return { waiting, cost: null };
  const nights = b.budget !== null && b.nights !== null
    ? ` At ${money(b.budget)} a night that is about ${count(b.nights, "night")}.`
    : " With no nightly budget, no night reads them.";
  return { waiting, cost: `Reading them all costs about ${money(b.cost)}.${nights}` };
}
