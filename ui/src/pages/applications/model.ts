// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). The
// Applications page's rules as plain functions, no React (the plan's R4, §4.5, §17.3 and §17.6): the two lists and
// their order, the outcome filter, each row's cells, the detail's lines (Sent, Where it stands, How it went out, the
// notes), the Record dialog's preselection and why, when "It wasn't sent after all" is offered, and the words of each
// toast and refusal made before anything is sent. Every other word is the API's `*_said`, or this file's.

import type { components } from "../../api/schema";
import { localDate, localTime } from "../../kit/time";

type Schemas = components["schemas"];
export type AppRow = Schemas["ApplicationRow"];
export type Note = Schemas["ApplicationNote"];
export type Outcome = AppRow["outcome"];
export type SentCall = "as_is" | "review_fix" | "own_change";
export type Cost = Schemas["ApplicationCost"];

/** One row of the fill's trace, as apply.trace_view gives it: the question, what was put in it and where it came from. */
export interface TraceRow {
  readonly question: string;
  readonly answer: string | null;
  readonly from: string;
}

// --------------------------------------------------------------- the words

/** The five outcomes, in their order, each with its word and its pill's tone. */
export const OUTCOMES: readonly (readonly [Outcome, string, "plain" | "accent" | "go" | "stop"])[] = [
  ["pending", "Pending", "plain"], ["screen", "Screen", "accent"], ["onsite", "Onsite", "accent"],
  ["offer", "Offer", "go"], ["rejected", "Rejected", "stop"],
] as const;

export function outcomeWord(outcome: Outcome): string {
  return OUTCOMES.find(([k]) => k === outcome)?.[1] ?? outcome;
}

export function outcomeTone(outcome: Outcome): "plain" | "accent" | "go" | "stop" {
  return OUTCOMES.find(([k]) => k === outcome)?.[2] ?? "plain";
}

/** How a sent page went out, the three choices of the plan's §4.5, in its order. */
export const CALLS: readonly (readonly [SentCall, string])[] = [
  ["as_is", "As is"], ["review_fix", "After the review's fixes"], ["own_change", "After my own changes"],
] as const;

export const TOASTS = {
  noteAdded: "Note added.", noteSaved: "Note saved.", noteDeleted: "Note deleted.", outcomeSaved: "Outcome saved.",
  dateChanged: "Sent date changed.", callSaved: "Saved.", callCleared: "Cleared.",
} as const;

/** What an empty field says, before anything is sent. */
export const EMPTY = {
  note: "Write a note first.", edit: "A note needs some text.", changed: "Pick the day it changed.",
  sent: "Pick the day you sent it.",
} as const;

export const LEDE_TAIL = "You record each outcome yourself. Nothing here reads your email.";
export const NO_SENT = "Nothing sent yet. An application shows here once you record it as sent.";
export const NO_CALL = "Not said yet. It feeds Insights.";
export const NOT_SENT = "Not sent yet. Drop it from its page's History tab, with a reason.";
export const NO_CHANGES = "No changes recorded.";
export const FILLED_LINE = "Filled. Check it and click Submit in its Form tab.";
export const NO_TRACE = "No record of what the form was given.";
/** A filled form's answers with no row: the empty table's line (§6, An empty table). */
export const NO_FIELDS = "No fields filled.";
export const UNSENT_LINE = "It goes back to Ready to send with its page and its form as they were. Use this only if the "
  + "application did not go through.";
export const RECORD_LINE = "Use this once you clicked Submit on the form and saw it go through.";
export const DELETE_LINE = "It can't be brought back.";

/** "No change: it's already screen." */
export function noChange(outcome: Outcome): string {
  return `No change: it's already ${outcomeWord(outcome).toLowerCase()}.`;
}

/** The empty line of the sent list under a filter: "No sent application is at screen." */
export function noneAt(outcome: Outcome): string {
  return `No sent application is at ${outcomeWord(outcome).toLowerCase()}.`;
}

/** "3 sent. You record each outcome yourself. Nothing here reads your email." */
export function lede(sent: number): string {
  return `${sent} sent. ${LEDE_TAIL}`;
}

/** "Version A", or null with no variant. */
export function versionWord(variant: string | null): string | null {
  return variant ? `Version ${variant}` : null;
}

function format(at: string | null, options: Intl.DateTimeFormatOptions, timeZone?: string): string | null {
  return localTime(at, options, timeZone);
}

/** "Nov 3" */
export function dayWords(at: string | null, timeZone?: string): string | null {
  return format(at, { month: "short", day: "numeric" }, timeZone);
}

/** "Nov 3, 2026" */
export function longDay(at: string | null, timeZone?: string): string | null {
  return format(at, { month: "short", day: "numeric", year: "numeric" }, timeZone);
}

/** "Nov 4, 3:12 PM" */
export function atWords(at: string | null, timeZone?: string): string | null {
  return format(at, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone);
}

/** A stamp's day in the browser's time zone, as a date field holds it: "2026-11-03". */
export function dateValue(at: string | null, timeZone?: string): string {
  return localDate(at, timeZone);
}

// --------------------------------------------------------------- the lists

/** A filled form not sent yet (§6): parked by the filler, or filled in his browser by the extension, whether its tab is
 * still open or it asks "Did it go through?" (issue 1011: such a form may have been sent, so it never drops out of
 * sight). An unsent page with no fill stays on Tonight. */
export function isFilled(row: AppRow): boolean {
  return row.submitted_at === null
    && (row.submit_mode === "parked" || row.submit.browser === "filled" || row.submit.ask !== null);
}

export function isSent(row: AppRow): boolean {
  return row.submitted_at !== null;
}

/** The sent rows' order: newest sent first. */
export function sentOrder(rows: readonly AppRow[]): number[] {
  return rows.filter(isSent).sort((a, b) => (b.submitted_at ?? "").localeCompare(a.submitted_at ?? "") || b.id - a.id)
    .map((r) => r.id);
}

/** The order a list keeps while the page is open: a row already drawn keeps its place, so an open row never jumps
 * after a corrected sent date; a row new to the list comes first, in its sorted place among the new ones; a row gone
 * from it leaves. It takes its sorted place the next time the page opens (§6). */
export function keepOrder(before: readonly number[], sorted: readonly number[]): number[] {
  const now = new Set(sorted);
  const kept = before.filter((id) => now.has(id));
  const had = new Set(kept);
  return [...sorted.filter((id) => !had.has(id)), ...kept];
}

/** Each outcome's count among the sent rows. */
export function counts(rows: readonly AppRow[]): Record<Outcome, number> {
  const out = Object.fromEntries(OUTCOMES.map(([k]) => [k, 0])) as Record<Outcome, number>;
  for (const r of rows) if (isSent(r)) out[r.outcome] += 1;
  return out;
}

// --------------------------------------------------------------- a row's cells

/** The Sent cell: a day he recorded by hand has no time; a form filler's send has its time. */
export function sentCell(row: AppRow, timeZone?: string): string {
  return (row.submit_mode === "manual" ? dayWords(row.submitted_at, timeZone) : atWords(row.submitted_at, timeZone)) ?? "";
}

/** The Outcome cell's day: "since Nov 3", when the current status's day is on record. */
export function sinceWords(row: AppRow, timeZone?: string): string | null {
  const day = dayWords(row.outcome_since, timeZone);
  return day ? `since ${day}` : null;
}

/** The Note cell: the latest note's first line, and its hover, the whole note and when it was written. */
export function noteCell(row: AppRow, timeZone?: string): { readonly text: string; readonly title: string } | null {
  const note = row.notes[0];
  if (note === undefined) return null;
  return { text: note.text.split("\n")[0] ?? "", title: `${note.text}\n${writtenWords(note, timeZone)}` };
}

// --------------------------------------------------------------- the detail

/** Sent: "Sent on Nov 3, 2026" for a day recorded by hand, "Sent Nov 4, 3:12 PM" for the filler's, else unsent. */
export function sentLine(row: AppRow, timeZone?: string): string {
  if (row.submitted_at === null) return "Not sent yet.";
  if (row.submit_mode === "manual") return `Sent on ${longDay(row.submitted_at, timeZone)}`;
  return `Sent ${atWords(row.submitted_at, timeZone)}`;
}

/** Where it stands: "Screen, date not recorded." above the changes when the API says the status has no date. */
export function undatedLine(row: AppRow): string | null {
  return row.outcome_undated ? `${outcomeWord(row.outcome)}, date not recorded.` : null;
}

/** Each status change, newest first: "Moved to screen on Nov 3, 2026". */
export function historyLines(row: AppRow, timeZone?: string): string[] {
  return row.outcome_history.map((h) => `Moved to ${outcomeWord(h.outcome).toLowerCase()} on ${longDay(h.changed_at, timeZone)}`);
}

/** "Written Nov 4, 3:12 PM", and " · edited Nov 5, 9:00 AM" once edited. */
export function writtenWords(note: Note, timeZone?: string): string {
  const edited = note.edited_at ? ` · edited ${atWords(note.edited_at, timeZone)}` : "";
  return `Written ${atWords(note.created_at, timeZone)}${edited}`;
}

/** A dropped page's reason and note, in its words; null for a page not dropped. */
export function droppedLines(row: AppRow): { readonly reason: string; readonly note: string | null } | null {
  if (row.morning_call !== "dropped") return null;
  return { reason: `Dropped: ${row.drop_reason_said ?? "no reason recorded"}.`, note: row.drop_note };
}

/** The call pressed on a sent page, or null with none: a dropped call never shows on a sent page. */
export function sentCall(row: AppRow): SentCall | null {
  return row.morning_call === "as_is" || row.morning_call === "review_fix" || row.morning_call === "own_change"
    ? row.morning_call : null;
}

/** "It wasn't sent after all" is offered on a sent page until an outcome is recorded (decision 13): no status change
 * on file and still pending. The API is the judge; a send it can't undo says why in the question. */
export function canUnsend(row: AppRow): boolean {
  return row.submitted_at !== null && row.outcome === "pending" && row.outcome_history.length === 0;
}

/** The stored confirmation's address, for a page sent with no `confirmation_page` to read: its screenshot when one was
 * taken, else its text (a browser submit stored before its first lines were), which has no picture; null with neither
 * (issue 1460). */
export function confirmationAddress(row: Pick<AppRow, "id" | "answers">): string | null {
  const stored = row.answers?.confirmation as { screenshot?: unknown; text?: unknown } | null | undefined;
  if (stored?.screenshot) return `/api/applications/${row.id}/screenshot?kind=confirmation`;
  return stored?.text ? `/api/applications/${row.id}/confirmation` : null;
}

/** After the outcome route: whether it recorded nothing, the outcome already that one with no new change on file. */
export function recordedNothing(before: AppRow, after: AppRow, chosen: Outcome): boolean {
  return after.outcome === chosen && after.outcome_history.length === before.outcome_history.length;
}

/** The toast after the unsend: where the page is now. */
export function unsentWords(company: string | null, state: string): string {
  const name = company ?? "The application";
  return state === "tailored" ? `${name} is back in Ready to send.` : `${name} is no longer recorded as sent.`;
}

/** The fill's trace: its rows and its count line, null before a fill. */
export function traceOf(row: AppRow): { readonly rows: TraceRow[]; readonly line: string } | null {
  const fill = row.fill as { rows?: unknown; line?: unknown } | null;
  if (fill === null || !Array.isArray(fill.rows)) return null;
  const rows = fill.rows.map((r: { question?: unknown; answer?: unknown; from?: unknown }) => ({
    question: String(r.question ?? ""), answer: r.answer === null || r.answer === undefined ? null : String(r.answer),
    from: String(r.from ?? ""),
  }));
  return { rows, line: typeof fill.line === "string" ? fill.line : "" };
}

// --------------------------------------------------------------- the Record dialog

/** The Record dialog's preselection from what Proof knows, and why: a revise that ran on the page (its cost read names a
 * Revise step) chooses "After the review's fixes"; none chooses "As is". While the read is out nothing is chosen; a
 * read that failed chooses nothing and says so. */
export function preselect(cost: Pick<Cost, "steps"> | undefined, failed: string | null):
  { readonly call: SentCall | null; readonly why: string } {
  if (cost === undefined) {
    return failed === null ? { call: null, why: "Reading what ran on this page." }
      : { call: null, why: `What ran on this page couldn't be read: ${failed} Choose how it went out.` };
  }
  const revised = cost.steps.some((s) => s.step === "revise_resume");
  return revised
    ? { call: "review_fix", why: "A revise ran on this page, so \"After the review's fixes\" is chosen. Change it if that is wrong." }
    : { call: "as_is", why: "No revise ran on this page, so \"As is\" is chosen. Change it if that is wrong." };
}

/** "Recorded as sent: Larkspur Health." */
export function recordedWords(company: string | null): string {
  return company ? `Recorded as sent: ${company}.` : "Recorded as sent.";
}

/** Replaces one row of the list by its id, from a route's reply, so the row and its detail redraw in place. */
export function replaced(rows: readonly AppRow[] | undefined, row: AppRow): AppRow[] | undefined {
  return rows?.map((r) => (r.id === row.id ? row : r));
}

// --------------------------------------------------------------- find, sort and pages (issue 999)

/** The Sent list's orders: a header's click, or Sort by on a phone. */
export type SortKey = "company" | "title" | "outcome" | "sent";
export type Direction = "asc" | "desc";
export interface Order {
  readonly key: SortKey;
  readonly dir: Direction;
}

/** Newest sent first, as the list opens. */
export const DEFAULT_ORDER: Order = { key: "sent", dir: "desc" };
/** A header's first click: Company and Role A to Z, Outcome in its order from pending, Sent newest first. */
export const FIRST_DIRECTION: Readonly<Record<SortKey, Direction>> = { company: "asc", title: "asc", outcome: "asc", sent: "desc" };
/** Rows a page, to choose from; the list opens at the first. */
export const SIZES = [25, 50, 100] as const;
export type Size = (typeof SIZES)[number];
export const FIND_LABEL = "Find an application";
export const FIND_HINT = "Company or role";

/** Sort by's choices on a phone, each an order and its words. */
export const SORT_CHOICES: readonly (readonly [Order, string])[] = [
  [{ key: "sent", dir: "desc" }, "Sent, newest first"], [{ key: "sent", dir: "asc" }, "Sent, oldest first"],
  [{ key: "company", dir: "asc" }, "Company, A to Z"], [{ key: "company", dir: "desc" }, "Company, Z to A"],
  [{ key: "title", dir: "asc" }, "Role, A to Z"], [{ key: "title", dir: "desc" }, "Role, Z to A"],
  [{ key: "outcome", dir: "asc" }, "Outcome, pending to rejected"], [{ key: "outcome", dir: "desc" }, "Outcome, rejected to pending"],
] as const;

/** A header clicked: the same column reverses its order; another starts at its own first direction. */
export function clicked(order: Order, key: SortKey): Order {
  return order.key === key ? { key, dir: order.dir === "asc" ? "desc" : "asc" } : { key, dir: FIRST_DIRECTION[key] };
}

/** A header's aria-sort: the column on screen's direction, "none" for the others. */
export function ariaSort(order: Order, key: SortKey): "ascending" | "descending" | "none" {
  return order.key !== key ? "none" : order.dir === "asc" ? "ascending" : "descending";
}

/** Whether a row holds every word typed in its company or its role, case folded; no words find every row. */
export function matches(row: Pick<AppRow, "company" | "title">, words: string): boolean {
  const hay = `${row.company ?? ""} ${row.title ?? ""}`.toLowerCase();
  return words.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

const RANK = new Map(OUTCOMES.map(([k], i) => [k, i]));

/** The ids of the sent rows in an order. A missing company or role is last either way; ties, newest sent first. */
export function sentSorted(rows: readonly AppRow[], order: Order): number[] {
  const sign = order.dir === "asc" ? 1 : -1;
  const text = (r: AppRow) => (order.key === "company" ? r.company : r.title)?.trim() || null;
  const newest = (a: AppRow, b: AppRow) => (b.submitted_at ?? "").localeCompare(a.submitted_at ?? "") || b.id - a.id;
  return rows.filter(isSent).sort((a, b) => {
    if (order.key === "sent") return sign * (a.submitted_at ?? "").localeCompare(b.submitted_at ?? "") || sign * (a.id - b.id);
    if (order.key === "outcome") return sign * ((RANK.get(a.outcome) ?? 0) - (RANK.get(b.outcome) ?? 0)) || newest(a, b);
    const x = text(a);
    const y = text(b);
    if (x === null || y === null) return x === y ? newest(a, b) : x === null ? 1 : -1;
    return sign * x.localeCompare(y, "en", { sensitivity: "base" }) || newest(a, b);
  }).map((r) => r.id);
}

/** One page of a list: its rows, the page held (a page past the last is the last), how many pages, and its line. */
export function pageOf<T>(rows: readonly T[], page: number, size: number):
  { readonly rows: T[]; readonly page: number; readonly pages: number; readonly range: string } {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const at = Math.min(Math.max(1, page), pages);
  const shown = rows.slice((at - 1) * size, at * size);
  return { rows: shown, page: at, pages, range: rangeWords((at - 1) * size + 1, shown.length, rows.length) };
}

/** "Rows 1 to 25 of 50", or "No rows". */
export function rangeWords(first: number, count: number, total: number): string {
  if (total === 0 || count === 0) return "No rows";
  const n = (x: number) => x.toLocaleString("en-US");
  return `Rows ${n(first)} to ${n(first + count - 1)} of ${n(total)}`;
}

/** The Sent list's empty line under a search, a pressed outcome, or both. */
export function noneFound(words: string, outcome: Outcome | null): string {
  if (!words.trim()) return outcome === null ? NO_SENT : noneAt(outcome);
  const at = outcome === null ? "" : ` at ${outcomeWord(outcome).toLowerCase()}`;
  return `No sent application${at} matches "${words.trim()}".`;
}
