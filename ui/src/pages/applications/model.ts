// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). The
// Applications page's rules as plain functions, no React (the plan's R4, §4.5, §17.3 and §17.6): the page asked of the
// API, which finds, sorts, counts and pages (issue 1817), the places its rows keep, each row's cells, the detail's
// lines (Sent, Where it stands, How it went out, the notes), the Record dialog's preselection and why, when "It wasn't
// sent after all" is offered, and the words of each toast and refusal made before anything is sent. Every other word is
// the API's `*_said`, or this file's.

import type { components } from "../../api/schema";
import { localDate, localTime } from "../../kit/time";

type Schemas = components["schemas"];
export type AppRow = Schemas["ApplicationRow"];
export type AppPage = Schemas["ApplicationsPage"];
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
  ["offer", "Offer", "go"], ["turned_down", "Turned down", "stop"],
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
  sent: "Pick the day you sent it.", turned: "Pick the day they turned you down.",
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

/** A filled form not sent yet (§6): parked by the filler, or filled in the user's browser by the extension, whether its tab is
 * still open or it asks "Did it go through?" (issue 1011: such a form may have been sent, so it never drops out of
 * sight). An unsent page with no fill stays on Tonight. */
export function isFilled(row: AppRow): boolean {
  return row.submitted_at === null
    && (row.submit_mode === "parked" || row.submit.browser === "filled" || row.submit.ask !== null);
}

/** The places a page's rows keep while the same page, order, words and chip are on screen: a row already drawn keeps
 * its own, so an open row never jumps after a corrected sent date; one new to the page comes after the row it follows in
 * the API's order; one gone from it leaves, but a row an action here moved to another page (`stays`) keeps its place,
 * and the row that came in for it waits, so the page holds as many rows as the API sent, a last page too. It takes its
 * sorted place the next time the page opens (§6). */
export function keepPlaces(drawn: readonly number[], now: readonly number[], stays: (id: number) => boolean,
                           page: number): number[] {
  const here = new Set(now);
  const out = drawn.filter((id) => here.has(id) || stays(id));
  const had = new Set(out);
  now.forEach((id, i) => { if (!had.has(id)) out.splice(i === 0 ? 0 : out.indexOf(now[i - 1]!) + 1, 0, id); });
  while (out.length > now.length) {
    // the first row of page 1 is one just sent, never one from the page before
    const came = out.filter((id) => !had.has(id) && (page > 1 || id !== now[0]));
    // past page 1 rows come from the page before, at the top, the farthest the first of them, or from the page after, at
    // the bottom, the farthest the last (issues 1854 and 1968)
    const extra = (page > 1 && came[0] === out[0] ? came[0] : came.at(-1)) ?? out.filter((id) => here.has(id)).at(-1);
    if (extra === undefined) break;
    out.splice(out.indexOf(extra), 1);
  }
  return out;
}

// --------------------------------------------------------------- a row's cells

/** The Sent cell: a day the user recorded by hand has no time; a form filler's send has its time. */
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

/** Each status change, newest first: "Moved to screen on Nov 3, 2026", and its note after a colon when it has one. */
export function historyLines(row: AppRow, timeZone?: string): string[] {
  return row.outcome_history.map((h) => `Moved to ${outcomeWord(h.outcome).toLowerCase()} on ${longDay(h.changed_at, timeZone)}`
    + (h.note ? `: ${h.note}` : ""));
}

// --------------------------------------------------------------- turned down (issue 2518)

/** An application as the Turned down dialog takes it, from a list's row or the workspace's read. */
export interface Mark {
  readonly id: number;
  readonly company: string | null;
  readonly title: string | null;
  readonly submitted_at: string | null;
  readonly outcome: string;
  /** It is turned down already, so saving corrects its day and note. */
  readonly already: boolean;
  /** The day on record, a stamp, and its note; null with none. */
  readonly since: string | null;
  readonly note: string | null;
}

export function markOf(row: AppRow): Mark {
  const already = row.outcome === "turned_down";
  return { id: row.id, company: row.company, title: row.title, submitted_at: row.submitted_at, outcome: row.outcome, already,
           since: already ? row.outcome_since : null,
           note: already && !row.outcome_undated ? row.outcome_history[0]?.note ?? null : null };
}

/** Whether a marked row's Undo is offered: its latest change on file is the one that turned it down. With no date on
 * record the latest change, if any, is another status, which Undo would take back instead. */
export function canUndoMark(row: AppRow): boolean {
  return row.outcome === "turned_down" && !row.outcome_undated && row.outcome_history.length > 0;
}

/** Whether a reply recorded a new mark, the one thing its toast's Undo takes back: not one that was there already, here or
 * in another window, whose day or note it corrected. */
export function newlyMarked(before: Pick<Mark, "already">, reply: Pick<AppRow, "changed" | "said">): boolean {
  return !before.already && reply.changed !== false && !(reply.said ?? "").startsWith("Corrected");
}

/** Whether a new mark's toast offers Undo: taking it back must put back the outcome the mark replaced. Undo goes to the
 * change before it, so a status with no day on record would become pending, or an older one (issue 2562). */
export function undoRestores(before: Pick<Mark, "outcome">, reply: Pick<AppRow, "outcome_history">): boolean {
  return (reply.outcome_history[1]?.outcome ?? "pending") === before.outcome;
}

/** Characters in an outcome's note, the API's own limit. */
export const NOTE_LIMIT = 300;
export const NOTE_TOO_LONG = `Keep the note to ${NOTE_LIMIT} characters.`;

/** A day before the send, refused here in the API's own words. */
export function beforeSent(submittedAt: string | null): string {
  return `The date can't be before the day it was sent (${longDay(submittedAt)}).`;
}

/** "Northwind Labs, Platform Engineer": a row named in a list. */
export function nameOf(row: Pick<Mark, "company" | "title">): string {
  return [row.company ?? "No company", row.title].filter(Boolean).join(", ");
}

/** The toast after marking: "Turned down: Larkspur Health.", "Turned down: 2 of 3 applications." */
export function markedWords(marked: readonly Pick<Mark, "company">[], asked: number): string {
  if (asked === 1 && marked.length === 1) return `Turned down: ${marked[0]!.company ?? "the application"}.`;
  return marked.length === asked ? `Turned down: ${asked} applications.` : `Turned down: ${marked.length} of ${asked} applications.`;
}

/** What the toast adds for the ticked rows found turned down already, in another window or by the connector. */
export function keptWords(kept: number): string {
  return `${kept} ${kept === 1 ? "was turned down already, so it keeps its day." : "were turned down already, so they keep their days."}`;
}

/** The three counts at the top, each a filter: every sent application, the ones turned down, and those with no answer. */
export const TALLY: readonly (readonly [Outcome | null, string])[] = [
  [null, "Applied"], ["turned_down", "Turned down"], ["pending", "No answer yet"],
] as const;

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

/** The day the Outcome dialog opens on for an outcome: the day on record for the one it has, since saving another day
 * corrects it (issue 2516), and today for any other. */
export function outcomeDay(row: Pick<AppRow, "outcome" | "outcome_since">, chosen: Outcome, today: string): string {
  return chosen === row.outcome && row.outcome_since !== null ? dateValue(row.outcome_since) : today;
}

/** After the outcome route: whether it recorded nothing, the outcome already that one with no new change on file. */
export function recordedNothing(before: AppRow, after: AppRow, chosen: Outcome): boolean {
  if (after.changed !== undefined) return !after.changed;              // the API says (issue 2516)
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

/** Every row a page of the list holds, each once or more: the sent page, the filled ones and the one opened. */
export function rowsOf(page: AppPage): AppRow[] {
  return [...page.sent, ...page.filled, ...(page.opened ? [page.opened] : [])];
}

/** A page with one row replaced by its id, from a route's reply, so the row and its detail redraw in place; the same
 * page when it doesn't hold the row. */
export function redrawn(page: AppPage, row: AppRow): AppPage {
  if (!rowsOf(page).some((r) => r.id === row.id)) return page;
  const put = (r: AppRow) => (r.id === row.id ? row : r);
  return { ...page, sent: page.sent.map(put), filled: page.filled.map(put).filter(isFilled),
           opened: page.opened && put(page.opened) };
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
  [{ key: "outcome", dir: "asc" }, "Outcome, pending to turned down"], [{ key: "outcome", dir: "desc" }, "Outcome, turned down to pending"],
] as const;

/** A header clicked: the same column reverses its order; another starts at its own first direction. */
export function clicked(order: Order, key: SortKey): Order {
  return order.key === key ? { key, dir: order.dir === "asc" ? "desc" : "asc" } : { key, dir: FIRST_DIRECTION[key] };
}

/** A header's aria-sort: the column on screen's direction, "none" for the others. */
export function ariaSort(order: Order, key: SortKey): "ascending" | "descending" | "none" {
  return order.key !== key ? "none" : order.dir === "asc" ? "ascending" : "descending";
}

/** How long the find box waits after the last keystroke before it asks. */
export const FIND_WAIT_MS = 250;

/** What the Sent list shows: the words asked, the outcome pressed, the order, the page and its size. */
export interface View {
  readonly q: string;
  readonly outcome: Outcome | null;
  readonly order: Order;
  readonly page: number;
  readonly size: Size;
}

/** What the page was left with, kept on its entry of the browser's history (frame/left.ts, issue 2373). */
export interface Left {
  readonly words: string;
  readonly view: View;
}

/** What an entry holds, checked, since an older build may have written it, or null. The address's words win: with `?q=`
 * it comes back only while the box still held them. */
export function leftUnder(value: unknown, asked: string): Left | null {
  const { words, view } = (value ?? {}) as Partial<Left>;
  const good = typeof words === "string" && typeof view === "object" && view !== null && typeof view.q === "string"
    && (view.outcome === null || OUTCOMES.some(([k]) => k === view.outcome))
    && SORT_CHOICES.some(([o]) => o.key === view.order?.key && o.dir === view.order.dir)
    && Number.isInteger(view.page) && view.page > 0 && SIZES.some((s) => s === view.size);
  return good && (asked.trim() === "" || words.trim() === asked.trim()) ? { words, view } : null;
}

/** GET /api/applications/page's query for a view, with the application whose detail is asked for. */
export function pageQuery(view: View, open: number | null): Record<string, string | number | undefined> {
  return { page: view.page, size: view.size, sort: view.order.key, dir: view.order.dir, outcome: view.outcome ?? undefined,
           q: view.q || undefined, open: open ?? undefined };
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
