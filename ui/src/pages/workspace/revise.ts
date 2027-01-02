// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise; docs/console/workspace.md). The
// Revise tab's rules as plain functions, no React (the plan's E6, §4.3, §17.3): what the fixes reply offers (GET
// /api/applications/{application_id}/fixes, also the read's `fixes`), split into Fixes to send and the rows whose
// projection lowers the score, "Other changes you can make"; each row's tick from the reply (its default, or as the user
// last sent them from this page), kept while the rows stay the same; Ask for fixes in its two forms; why nothing can
// be ticked, or why no Revise runs at all, with Tailor again where that is the way out; the body POST /api/revise
// takes, and whether it is structural (moves, swaps, drops and adds, no words: code builds it for free); and the
// question's lines, which say when it replaces a revised page already waiting. Every word is the API's or this file's.

import type { components } from "../../api/schema";
import type { Read } from "./model";
import { lowers, pageScore } from "./review";

type Schemas = components["schemas"];
export type Fixes = Schemas["Fixes"];
export type FixRow = Schemas["FixRow"];

// --------------------------------------------------------------- the rows

export interface Row {
  /** Its place in the reply's `rows`, `groups` and `ticked`. */
  readonly at: number;
  readonly row: FixRow;
  /** Its projection lowers the score: it is under Other changes you can make. */
  readonly lowers: boolean;
}

/** The reply's rows: those to send, and those whose projection lowers the score. */
export function rowsOf(fixes: Fixes): { send: Row[]; other: Row[] } {
  const send: Row[] = [];
  const other: Row[] = [];
  (fixes.rows ?? []).forEach((row, at) => {
    const down = lowers(row.effect);
    (down ? other : send).push({ at, row, lowers: down });
  });
  return { send, other };
}

/** What the rows are, so ticks the user made are kept while the rows stay the same and start again when they change (a new
 * review, a page landed). */
export function rowsKey(fixes: Fixes): string {
  return JSON.stringify([(fixes.rows ?? []).map((r) => [r.do, r.where, r.bullet]), fixes.groups ?? []]);
}

/** Each row's tick as the reply gives it: Python's default (the best combination ticked), or the user's last ticks. */
export function ticksOf(fixes: Fixes): boolean[] {
  const rows = fixes.rows ?? [];
  return rows.map((_, i) => fixes.ticked?.[i] === true);
}

/** The user's ticks differ from those that started ticked, which the reply's projection line speaks for. */
export function ticksDiffer(fixes: Fixes, ticks: readonly boolean[]): boolean {
  const start = ticksOf(fixes);
  return ticks.some((t, i) => t !== start[i]);
}

/** The fixes a set of ticks sends: each ticked row's whole group, as the reply gave them. */
export function ticked(fixes: Fixes, ticks: readonly boolean[]): Record<string, unknown>[] {
  const groups = fixes.groups ?? [];
  return groups.flatMap((g, i) => (ticks[i] ? g.map((j) => fixes.fixes[j]).filter((f) => f !== undefined) : []));
}

/** Moves, swaps, drops and adds: with no words, code builds the page from them (tailor.structural, issue #96). */
export const STRUCTURAL = ["move", "swap", "drop", "add"] as const;

/** A Revise code builds with no model call and no review: its fixes all structural and no change in words. */
export function structural(fixes: readonly Record<string, unknown>[], change: string): boolean {
  return change.trim() === "" && fixes.length > 0
    && fixes.every((f) => (STRUCTURAL as readonly unknown[]).includes(f.action));
}

/** POST /api/revise's body: the posting, the ticked fixes, the user's words (or none), and the waiting page it replaces. */
export function reviseBody(read: Pick<Read, "posting_id">, fixes: Fixes, ticks: readonly boolean[], change: string) {
  const words = change.trim();
  return {
    posting_id: read.posting_id,
    fixes: ticked(fixes, ticks),
    change: words === "" ? null : words,
    replace_waiting: fixes.waiting?.job_id ?? null,
  };
}

// --------------------------------------------------------------- the tab's state

export type State =
  | { readonly state: "sent" }
  | { readonly state: "no_page" }
  | { readonly state: "revising"; readonly job: Schemas["JobRef"] }
  | { readonly state: "asking"; readonly job: Schemas["JobRef"] | null }
  | { readonly state: "closed" }                        // no Revise can run: why, and the way out
  | { readonly state: "open" };                         // the box, and the fixes when there are any

/** Which state the tab is in: a sent page reads only; a revise running; an ask for fixes running (the reply's, or one
 * the user just sent); no Revise at all; else the box and the fixes. */
export function stateOf(read: Pick<Read, "submitted_at" | "has_page">, fixes: Fixes, asked: boolean): State {
  if (read.submitted_at !== null) return { state: "sent" };
  if (!read.has_page) return { state: "no_page" };
  if (fixes.revising) return { state: "revising", job: fixes.revising };
  if (fixes.asking_fixes) return { state: "asking", job: fixes.asking_fixes };
  if (asked) return { state: "asking", job: null };
  if (fixes.words_refused !== null && (fixes.rows ?? []).length === 0) return { state: "closed" };
  return { state: "open" };
}

/** The box takes the user's change: a page any Revise can start from, reviewed or not (issue #37). */
export function takesWords(fixes: Fixes): boolean {
  return fixes.words_refused === null;
}

/** Ask for fixes, in its two forms: a page at send whose review skipped them, or a page not at send (issue 300). */
export function askForm(fixes: Fixes): "send" | "not-send" | null {
  if (!takesWords(fixes) || fixes.fixes_unasked !== true) return null;
  return fixes.review_verdict === "send" ? "send" : "not-send";
}

/** The reason in words: the API's, else the classic console's line for a code it has no words for. */
export function reason(fixes: Pick<Fixes, "refused_said">): string {
  return fixes.refused_said ?? "this page can't be revised right now";
}

/** Why nothing can be ticked while the box still takes a change; null with fixes to tick, a page with no review, or
 * Ask for fixes in its place. */
export function nothingToTick(fixes: Fixes): string | null {
  if (!takesWords(fixes) || (fixes.rows ?? []).length > 0 || askForm(fixes) !== null) return null;
  if (fixes.refused === null || fixes.refused === "no_review") return null;
  return `Nothing to tick: ${reason(fixes)}. Your change can still go.`;
}

/** Why no Revise can run at all. */
export function cantRun(fixes: Fixes): string {
  return `Revise can't run: ${reason(fixes)}.`;
}

/** What the user must do first when the user sends nothing. */
export function nothingSent(fixes: Fixes, ticking: boolean): string {
  return takesWords(fixes) ? (ticking ? "Write your change or tick a fix" : "Write your change") : "Tick at least one fix";
}

// --------------------------------------------------------------- the words

export const CHANGE_LABEL = "Your change";
export const CHANGE_PLACEHOLDER = "What to change on this page, in your words";
export const CHANGE_HINT =
  "Your words never add a fact: the page is built from the bank, and a change it can't follow is refused in plain words.";
export const NOT_MADE = "Your change was not made";
/** A send refused because a revise ran, which ended by the read after the refusal. */
export const RAN_OUT = "A revise of this page was just ending, so your change wasn't sent.";
/** After RAN_OUT, only when that read still takes the user's change. */
export const SEND_AGAIN = "Send it again.";
export const REMEMBERED = "Ticked as you last sent them from this page.";
export const FIXES_HEAD = "Fixes to send";
export const OTHER_HEAD = "Other changes you can make";
export const OTHER_LINE = "Each of these lowers the projected score. You might still want one for the reason the review gives.";
export const WHY_WANT = "Why you might want it:";
export const PROJECTED_HEAD = "The projected score";
export const TICKS_DIFFER = "This projection is for the fixes that started ticked. Your ticks differ, so a review gives the page's score once it reads it.";
export const GAPS_HEAD = "Gaps";
export const SEND = "Revise";
export const QUEUED = "Revise queued.";
export const RUNNING = "A revise for this page is running.";
export const RUNNING_OUT = "The revised page waits beside this one for Compare once it passes every check.";
export const ASKING = "Asking the review for this page's fixes. Revise refreshes when they land.";
export const ASK_GO = "Ask for fixes";
export const ASKED = "Asking for fixes.";
export const ASK_SEND = "No fixes yet: this page's review lands send whatever they say, so it didn't ask for them.";
export const ASK_NOT_SEND = "Not at send yet. Ask for fixes to see what would get it there.";
export const STILL_GOES = "Your change can still go.";
export const ASK_LINE = "It makes one model call, the review's fixes, and stores them on this page's review. The page, its score and its verdict stay.";
export const ASK_NOT_SEND_LINE = "It makes one model call, the review's fixes, and stores them on this page's review. The page and its score stay; its verdict is computed again with the fixes.";
export const FREE = "Code makes this page from your fixes: no model call and no review, so it costs nothing ($0.00). "
  + "If the page then fails a check, the tailor revises it as before, which costs a revision.";
export const FREE_SAID = "Free: code makes this page from your fixes, with no model call and no review.";
export const NO_PAGE = "There is no page to revise yet.";

/** The question's title. */
export function askTitle(read: Pick<Read, "company">): string {
  return `Revise ${read.company}?`;
}

/** Ask for fixes' title. */
export function askFixesTitle(read: Pick<Read, "company">): string {
  return `Ask for the fixes of ${read.company}?`;
}

function counted(n: number): string {
  return `${n} ${n === 1 ? "fix" : "fixes"}`;
}

/** A waiting page's score: "page 84.0 projected". */
export function waitingScore(fixes: Pick<Fixes, "waiting">): string | null {
  const w = fixes.waiting;
  if (!w) return null;
  return w.score === null ? "not reviewed" : pageScore(w.score, w.projected === true);
}

/** The line above the box while a revised page waits. */
export function waitingLine(fixes: Pick<Fixes, "waiting">): string | null {
  const score = waitingScore(fixes);
  return score === null ? null : `A revised page is waiting: ${score}. Revise here replaces it.`;
}

/** The question's lines: what it sends, and when a revised page waits, that this replaces it. */
export function askLines(fixes: Fixes, rows: number, change: string): string[] {
  const words = change.trim() !== "";
  const out = [words && rows ? `It sends your change and ${counted(rows)}.` : words ? "It sends your change." : `It sends ${counted(rows)}.`];
  const score = waitingScore(fixes);
  if (score !== null) out.push(`A revised page is waiting (${score}). Revising again replaces it, and that page is discarded.`);
  return out;
}

/** A refusal of a send, as the tab shows it above the box: the route's sentence, and Tailor again when that is the
 * way out. */
export interface Refusal {
  readonly said: string;
  readonly tailorAgain: boolean;
  /** The send may have gone through all the same: its sentence says so, with no "Your change was not made" over it. */
  readonly maybeDone?: boolean;
}
