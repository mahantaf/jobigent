// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). Postings' rules
// with no React (the plan's R2, §4.2 and §17.5): the four tabs and the one remembered; the toolbar's state and the
// query it makes of GET /api/postings, every list asked with hide_skip_blocked but the Skipped by rules view, the
// Dropped by you view (issue 1686) and, while the search box holds words, the live view, which finds a rejected posting
// too (issue 1441), and Archived (issue 2336); the
// chips' and More filters' values in words, a zero not drawn but the pressed one, company largest first and the first
// 10 until expanded; the columns, their first-click order and Sort by; and each row's words and what it may offer: no
// tick, Archive or menu item on an applied posting or one with a sent application; the check's word after a fit, and a
// knockout's words and whether Tailor anyway is offered (issue 931), on a rejected skip too (issue 1441); and
// where a posting is, in plain words, with its chips and its link (issue 1930).

import type { components, paths } from "../../api/schema";
import { localTime } from "../../kit/time";

// --------------------------------------------------------------- the reads' types, schema.ts's own (issue 1611)

type Schemas = components["schemas"];
export type PostingRow = Schemas["PostingRow"];
export type PostingCounts = Schemas["PostingCounts"];
export type PostingsPage = Schemas["Postings"];
/** GET /api/postings' query: the filters, the archived set, the sort, the page, and a posting to open. */
export type PostingsQuery = NonNullable<paths["/api/postings"]["get"]["parameters"]["query"]>;
export type PostingSort = NonNullable<PostingsQuery["sort"]>;
/** The query's filters alone, which GET /api/triage-all takes too. */
export type PostingFilters = Omit<PostingsQuery, "archived" | "sort" | "dir" | "page" | "size" | "open">;
export type Gate1Row = Schemas["Gate1Row"];
export type Gate1Panel = Schemas["Gate1Panel"];
export type Gate1Page = Schemas["Gate1Page"];
export type Gate1Group = keyof Schemas["Gate1Totals"];

// --------------------------------------------------------------- the tabs

/** All first (Robin, Dec 27: "Postings page list should have all the postings no matter they are in queue or wherever"). */
export const TABS = [
  { key: "all", label: "All" },
  { key: "poller", label: "Found for you" },
  { key: "you", label: "Added by you" },
  { key: "rules", label: "Stopped by rules" },
] as const;
export type Tab = (typeof TABS)[number]["key"];

/** Where the tab last used is kept, in this browser. */
export const TAB_KEY = "proof.postings.list";

export function isTab(value: unknown): value is Tab {
  return TABS.some((t) => t.key === value);
}

export function rememberedTab(): Tab {
  try {
    const kept = window.localStorage.getItem(TAB_KEY);
    return isTab(kept) ? kept : "all";
  } catch {
    return "all";
  }
}

export function rememberTab(tab: Tab): void {
  try {
    window.localStorage.setItem(TAB_KEY, tab);
  } catch {
    /* a browser that keeps nothing opens on All */
  }
}

/** A posting opened from elsewhere opens on the tab its `added_by` names. */
export function tabOf(row: Pick<PostingRow, "added_by">): "poller" | "you" {
  return row.added_by === "you" ? "you" : "poller";
}

/** Rows a page a tab starts at: the poller's 100, his own 50 (§6, issue 171). */
export function startSize(tab: Tab): 25 | 50 | 100 {
  return tab === "you" ? 50 : 100;
}

export const SIZES = [25, 50, 100] as const;

/** A posting's drawer opened from a row of this page, carried in the address's state: the tab stays as it is (issue
 * 479). */
export const FROM_ROW = { from: "row" } as const;

// --------------------------------------------------------------- the toolbar

/** The three views beside the search: the archived set, the rules' skips, and what he dropped. One at a time. */
export type View = "live" | "archived" | "skipped" | "dropped";

export type FacetGroup = "state" | "decided_by" | "location_read" | "evidence_read" | "score_check" | "company";

export interface Filters {
  readonly q: string;
  readonly view: View;
  readonly verdict: "apply" | "consider" | "skip" | "blocked" | "untriaged" | null;
  readonly facets: Readonly<Partial<Record<FacetGroup, string>>>;
  /** Has a note: only the postings with a note of his (issue 700). Kept in the address, `?note=1`, never per tab. */
  readonly note: boolean;
}

export const NO_FILTERS: Filters = { q: "", view: "live", verdict: null, facets: {}, note: false };

/** Has a note's place in the address: `#/postings?note=1` (issue 700). */
export const NOTE_PARAM = "note";

/** The toolbar's Has a note: its label and its hover. */
export const HAS_NOTE = "Has a note";
export const HAS_NOTE_HOVER = "Only the postings you wrote a note on";

export interface Order {
  readonly sort: PostingSort;
  readonly dir: "asc" | "desc";
}

/** The default order: Fit, best first (issue 1081, Robin, Dec 6: "My first thing is to sort based on fit"), where
 * issue 171's was Added, newest first. */
export const DEFAULT_ORDER: Order = { sort: "fit", dir: "desc" };

/** How many filters are on, for "Filters (2 on)": the search, a verdict, each facet value and a view. */
export function filtersOn(f: Filters): number {
  return (f.q.trim() ? 1 : 0) + (f.verdict ? 1 : 0) + Object.keys(f.facets).length + (f.view === "live" ? 0 : 1)
    + (f.note ? 1 : 0);
}

/** The live view and Archived leave the skipped and blocked out with no words in the search, and list them with words. */
const wordsShowSkips = (view: View): boolean => view === "live" || view === "archived";

/** The filters as he left them, less a pressed Skip or Blocked the view can't match: the live view and Archived leave both
 * out but while the search box holds words, so with the words gone the chip would hold the list at no rows (issue 1554). */
export function matchable(f: Filters): Filters {
  const hidden = wordsShowSkips(f.view) && !f.q.trim() && (f.verdict === "skip" || f.verdict === "blocked");
  return hidden ? { ...f, verdict: null } : f;
}

/** The filters with new words in the search. As the words go, a pressed Skipped or dropped goes with them on the live
 * view and Archived, which then hide the skipped and blocked again (issue 1958). Only then: with no words the chip can
 * still be pressed, for what he dropped by hand, so `matchable` never releases it. */
export function searchedFor(f: Filters, q: string): Filters {
  const next = matchable({ ...f, q });
  if (!wordsShowSkips(f.view) || !f.q.trim() || q.trim() || f.facets.state !== "rejected") return next;
  const { state: _gone, ...facets } = next.facets;
  return { ...next, facets };
}

/** The filters GET /api/postings and GET /api/triage-all take for a tab and its toolbar. Every list is asked with
 * hide_skip_blocked (§6, issue 396), but Skipped by rules, which asks for gate 1's skips alone, and the live view
 * and Archived while the search box holds words, so a search finds a rejected posting too (issues 1441 and 2336), and
 * Dropped by you, which asks for what a Skip of his rejected, whatever its verdict (`dropped`, issue 1686). */
export function filtersQuery(tab: Exclude<Tab, "rules">, f: Filters): PostingsQuery {
  const query: PostingsQuery = tab === "all" ? {} : { added_by: tab };
  const q = f.q.trim();
  if (q) query.q = q;
  if (f.verdict) query.verdict = f.verdict;
  for (const [group, value] of Object.entries(f.facets) as [FacetGroup, string][]) {
    (query as Record<string, unknown>)[group] = value;
  }
  if (f.view === "skipped") {
    query.decided_by = "gate_1";
    query.verdict = "skip";
  } else if (f.view === "dropped") {
    query.dropped = true;
  } else if (!q) {
    query.hide_skip_blocked = true;
  }
  if (f.note) query.has_note = true;
  return query;
}

/** The list's query: the filters, the archived set, the order, the page and its size, and a posting to open. */
export function listQuery(tab: Exclude<Tab, "rules">, f: Filters, order: Order, page: number, size: number,
                          open: number | null): PostingsQuery {
  const query: PostingsQuery = { ...filtersQuery(tab, f), sort: order.sort, dir: order.dir, page, size };
  if (f.view === "archived") query.archived = true;
  if (open !== null) query.open = open;
  return query;
}

// --------------------------------------------------------------- the chips and More filters

export const VERDICTS = [
  ["apply", "Apply"], ["consider", "Consider"], ["skip", "Skip"], ["blocked", "Blocked"], ["untriaged", "Not read yet"],
] as const;

/** Where it is (issue 1930): §1's states in its order, each as its chip says it and as a row's State does. */
export const PLACES: readonly (readonly [PostingRow["state"], string, string])[] = [
  ["discovered", "Not read", "not read"], ["triaged", "Read", "read"], ["queued", "In the queue", "in the queue"],
  ["tailored", "Page ready", "page ready"], ["applied", "Sent", "sent"],
  ["rejected", "Skipped or dropped", "skipped"], ["expired", "Closed", "closed"],
];

export const FACETS: readonly { readonly group: FacetGroup; readonly label: string;
                                readonly values: readonly (readonly [string, string])[] }[] = [
  { group: "decided_by", label: "Decided by",
    values: [["model", "The model"], ["gate_1", "A rule"], ["none", "Not read yet"]] },
  { group: "location_read", label: "Location",
    values: [["us", "In the US"], ["unclear", "Unclear"], ["non_us", "Outside the US, the model's read"],
             ["outside_us", "Outside the US, a rule's read"], ["none", "Not read"]] },
  { group: "evidence_read", label: "Evidence check",
    values: [["checked", "Checked"], ["pending", "Waiting for its check"], ["unchecked", "Not checked"],
             ["nothing_to_check", "Nothing to check"], ["off", "The check is off"], ["none", "No check"]] },
  { group: "score_check", label: "Score check",
    values: [["verdict_score_mismatch", "The verdict and the fit disagree"],
             ["check_lowered_verdict", "The check lowered the verdict"]] },
  { group: "company", label: "Company", values: [] },
];

/** The first companies shown until expanded. */
export const FIRST_COMPANIES = 10;

export interface Choice {
  readonly value: string;
  readonly label: string;
  readonly count: number;
  readonly pressed: boolean;
}

/** A group's values to draw, each with its count: a value with no posting is left out, but the pressed one, which is
 * always shown with its count, 0 included. The company group lists every company by count, largest first, ties A to
 * Z, the first 10 until expanded and the pressed one always. */
export function choices(group: FacetGroup, counts: PostingCounts | undefined, pressed: string | undefined,
                        expanded = false): { shown: Choice[]; more: number } {
  const counted = ((counts as Record<string, unknown> | undefined)?.[group] ?? {}) as Record<string, number>;
  if (group === "company") {
    const all = Object.entries(counted).map(([value, count]) => ({ value, label: value, count, pressed: value === pressed }))
      .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
    if (pressed !== undefined && !all.some((c) => c.pressed)) all.unshift({ value: pressed, label: pressed, count: 0, pressed: true });
    const shown = expanded ? all : all.filter((c, i) => i < FIRST_COMPANIES || c.pressed);
    return { shown, more: all.length - shown.length };
  }
  const facet = FACETS.find((f) => f.group === group);
  const shown = (facet?.values ?? []).map(([value, label]) => ({ value, label, count: counted[value] ?? 0,
                                                               pressed: value === pressed }))
    .filter((c) => c.count > 0 || c.pressed);
  return { shown, more: 0 };
}

/** The chips of Where it is (issue 1930), each with its count: a zero isn't drawn, but the pressed one. */
export function placeChips(counts: PostingCounts | undefined, pressed: string | undefined): Choice[] {
  return PLACES.map(([value, label]) => ({ value, label, count: counts?.state[value] ?? 0, pressed: value === pressed }))
    .filter((c) => c.count > 0 || c.pressed);
}

/** How many of More filters' own values are on: every facet but the state, which has its own row of chips. */
export function moreOn(f: Filters): number {
  return Object.keys(f.facets).filter((group) => group !== "state").length;
}

/** Skipped by rules' count, the rows a click on it shows, from counts read in `view`. None from the Archived view, whose
 * counts run over the archived set while a click there lists the live one (issue 1459). */
export function skippedCount(counts: PostingCounts | undefined, view: View): number | null {
  return view === "archived" ? null : counts?.skipped ?? null;
}

/** The verdict chips: a zero isn't drawn, but the pressed one. */
export function verdictChips(counts: PostingCounts | undefined, pressed: Filters["verdict"]): Choice[] {
  return VERDICTS.map(([value, label]) => ({ value, label, count: counts?.verdict[value] ?? 0, pressed: value === pressed }))
    .filter((c) => c.count > 0 || c.pressed);
}

// --------------------------------------------------------------- the columns and the order

export interface ColumnSpec {
  readonly key: string;
  readonly label: string;
  /** The sort its header asks for, or none. */
  readonly sort?: PostingSort;
  /** Folded into the drawer where the width isn't there, by postings.css's `ps-fold-<key>` (issue 2370). */
  readonly folds?: boolean;
}

export const COLUMNS: readonly ColumnSpec[] = [
  { key: "company", label: "Company", sort: "company" },
  { key: "role", label: "Role", sort: "title" },
  { key: "fit", label: "Fit", sort: "fit" },
  { key: "why", label: "Why" },
  { key: "verdict", label: "Verdict", sort: "verdict" },
  { key: "state", label: "State", sort: "state" },
  { key: "added", label: "Added", sort: "added", folds: true },
  { key: "updated", label: "Updated", sort: "updated", folds: true },
  { key: "link", label: "Link", folds: true },
];

/** A header's first click: Company and Role A to Z, Fit and Verdict best first, State in §1's order, the dates newest
 * first (§6). */
export const FIRST_DIR: Readonly<Record<PostingSort, "asc" | "desc">> = {
  company: "asc", title: "asc", fit: "desc", verdict: "asc", state: "asc", added: "desc", updated: "desc",
};

/** A header clicked: its first order, or the reverse when it is the order already. */
export function clicked(order: Order, sort: PostingSort): Order {
  if (order.sort === sort) return { sort, dir: order.dir === "asc" ? "desc" : "asc" };
  return { sort, dir: FIRST_DIR[sort] };
}

/** The order's aria-sort on its header: what is on screen, ascending for the first-click order of A to Z, State and
 * Verdict, descending for the rest's. */
export function ariaSort(order: Order, sort: PostingSort): "ascending" | "descending" | "none" {
  if (order.sort !== sort) return "none";
  return order.dir === "asc" ? "ascending" : "descending";
}

/** Sort by, the select that stands for the headers on a phone and for a folded date's under 1280 px. */
export const SORT_BY: readonly { readonly value: string; readonly label: string; readonly order: Order }[] = [
  { value: "fit-desc", label: "Fit, best first", order: { sort: "fit", dir: "desc" } },        // fit first (issue 1081)
  { value: "fit-asc", label: "Fit, lowest first", order: { sort: "fit", dir: "asc" } },
  { value: "added-desc", label: "Added, newest first", order: { sort: "added", dir: "desc" } },
  { value: "added-asc", label: "Added, oldest first", order: { sort: "added", dir: "asc" } },
  { value: "updated-desc", label: "Updated, newest first", order: { sort: "updated", dir: "desc" } },
  { value: "updated-asc", label: "Updated, oldest first", order: { sort: "updated", dir: "asc" } },
  { value: "company-asc", label: "Company, A to Z", order: { sort: "company", dir: "asc" } },
  { value: "company-desc", label: "Company, Z to A", order: { sort: "company", dir: "desc" } },
  { value: "title-asc", label: "Role, A to Z", order: { sort: "title", dir: "asc" } },
  { value: "title-desc", label: "Role, Z to A", order: { sort: "title", dir: "desc" } },
  { value: "verdict-asc", label: "Verdict, apply first", order: { sort: "verdict", dir: "asc" } },
  { value: "verdict-desc", label: "Verdict, not read first", order: { sort: "verdict", dir: "desc" } },
  { value: "state-asc", label: "State, not read first", order: { sort: "state", dir: "asc" } },
  { value: "state-desc", label: "State, closed first", order: { sort: "state", dir: "desc" } },
];

export function sortValue(order: Order): string {
  return `${order.sort}-${order.dir}`;
}

// --------------------------------------------------------------- a row

/** No tick, Archive or menu item on an applied posting or one with a sent application (§6, issue 211). */
export function settled(row: Pick<PostingRow, "state" | "sent">): boolean {
  return row.state === "applied" || row.sent;
}

/** A row no model has read with no triage in line: Triage and Tailor, and it counts toward Triage all. */
export function notRead(row: Pick<PostingRow, "triage_verdict" | "triage_pending" | "archived_at" | "link_read">): boolean {
  return !row.link_read && row.triage_verdict === null && !row.triage_pending && row.archived_at === null;
}

export const NOT_READ_TONIGHT = "Not read yet. Tonight's run reads it, or read it now.";
export const NOT_READ_OFF = "Not read yet. Read it now.";
export const NOT_READ_COPY = "A copy: no model reads it.";
export const NOT_READ_EXPIRED = "Expired: no model read it.";
export const NOT_READ_ARCHIVED = "Archived: no model read it.";
export const NOT_READ = "No model read it.";

/** Whether tonight's run reads a posting: Nightly on, and his own posting, or the poller's while the night takes the
 * poller's too (§2.1, Overnight). */
export function nightReads(row: Pick<PostingRow, "added_by">, nightly: { on: boolean; nightPoller: boolean } | null): boolean {
  if (nightly === null || !nightly.on) return false;
  return row.added_by === "you" || nightly.nightPoller;
}

/** The Why cell's words: a triage in line by its job's state (`triage_pending_said`), its first words alone, since the
 * cell is narrow, the whole on hover and in the drawer (issue 2456); for one no model has read, "Not
 * read yet." with what reads it only while it waits for a triage (`awaits_triage`), else its state's own line (a copy,
 * an expired or an archived posting, issue 1129); else the verdict's line, else the rationale. */
export function whyOf(row: PostingRow, night: boolean): { text: string; kind: "pending" | "unread" | "reason"; whole?: string } {
  if (row.triage_pending) {
    const whole = row.triage_pending_said ?? "Triage in line.";
    return { text: whole.includes(": ") ? `${whole.split(": ")[0]}.` : whole, kind: "pending", whole };
  }
  if (row.triage_verdict === null) return { text: unreadLine(row, night), kind: "unread" };
  return { text: row.verdict_line ?? row.triage_rationale ?? "", kind: "reason" };
}

function unreadLine(row: Pick<PostingRow, "awaits_triage" | "copy_of" | "state" | "archived_at">, night: boolean): string {
  if (row.awaits_triage) return night ? NOT_READ_TONIGHT : NOT_READ_OFF;
  if (row.copy_of !== null) return NOT_READ_COPY;
  if (row.state === "expired") return NOT_READ_EXPIRED;
  if (row.archived_at !== null) return NOT_READ_ARCHIVED;
  return NOT_READ;
}

/** Unarchive's free line, or undefined when it reads the posting again, the one paid case: a posting the poller found,
 * not expired and not a copy (`bring_back`; issues 232 and 1129). Yours comes back untriaged. */
export function unarchiveFree(row: Pick<PostingRow, "added_by" | "state" | "copy_of">): string | undefined {
  if (row.state === "expired") return "It stays expired, so nothing is read and nothing is spent.";
  if (row.copy_of !== null) return "It is a copy, so nothing is read and nothing is spent.";
  return row.added_by === "poller" ? undefined : "It comes back untriaged: triage runs only when you click Triage.";
}

/** Unarchive's toast, by what bring_back did. */
export function unarchivedToast(row: Pick<PostingRow, "added_by" | "state" | "copy_of">): string {
  if (row.state === "expired") return "Brought back from the archive; it stays expired.";
  if (row.copy_of !== null) return "Brought back from the archive; a copy is never read.";
  return row.added_by === "poller" ? "Brought back from the archive; triage queued." : "Brought back from the archive. It waits to be read.";
}

/** The check's word after a row's fit (§6, the classic console's checkWord; issue 931): "Nothing to check" when it had
 * no part to rule, "Check off" when it ended with the check off, "unchecked" for any other check that didn't land, and
 * nothing for a checked, waiting or unread one. */
export function checkWord(row: Pick<PostingRow, "evidence_read" | "unchecked_because">): string | null {
  if (row.unchecked_because === "nothing_to_check") return "Nothing to check";
  if (row.unchecked_because === "off") return "Check off";
  return row.evidence_read === "unchecked" ? "unchecked" : null;
}

/** A knockout's items, the hard minimums the record fails (§2.6, Knockouts): each "<why>: "<quote>"". */
export function knockoutWords(row: Pick<PostingRow, "knockout">): string[] {
  const items = ((row.knockout ?? {}) as { items?: { why?: string; quote?: string }[] }).items ?? [];
  return items.map((k) => `${k.why ?? "A must-have"}: "${k.quote ?? ""}"`);
}

/** Tailor anyway is offered on a posting with a knockout the tailor sent back, not archived, its check not skipped
 * already (§2.6; POST /api/postings/{id}/tailor-anyway). */
export function tailorsAnyway(row: Pick<PostingRow, "knockout" | "state" | "archived_at">): boolean {
  const k = (row.knockout ?? {}) as { items?: unknown[]; skipped?: string | null };
  return (k.items ?? []).length > 0 && !k.skipped && row.archived_at === null &&
    (row.state === "triaged" || row.state === "discovered");
}

/** A posting triage rejected as a skip, neither archived nor a copy: Tailor anyway sets the skip aside, back to triaged
 * and kept, and tailors it (§5, Tailor a rejected posting; issue 1441). A blocked one never: rule 1 has no exception. */
export function rejectedSkip(row: Pick<PostingRow, "state" | "triage_verdict" | "archived_at" | "copy_of">): boolean {
  return row.state === "rejected" && row.triage_verdict === "skip" && row.archived_at === null && row.copy_of === null;
}

/** Whether a row or the drawer offers Tailor anyway: past a knockout, or past a skip. */
export function offersAnyway(row: Parameters<typeof tailorsAnyway>[0] & Parameters<typeof rejectedSkip>[0]): boolean {
  return tailorsAnyway(row) || rejectedSkip(row);
}

export interface AnywayWords {
  readonly hover: string;
  readonly line: string;
  readonly queued: string;
}

/** Tailor anyway's hover, its question's line and its toast, by what it sets aside. */
export function anywayWords(row: Parameters<typeof rejectedSkip>[0]): AnywayWords {
  return rejectedSkip(row) ? { hover: SKIP_ANYWAY_HOVER, line: SKIP_ANYWAY_LINE, queued: SKIP_ANYWAY_QUEUED }
    : { hover: ANYWAY_HOVER, line: ANYWAY_LINE, queued: ANYWAY_QUEUED };
}

export const SKIP_ANYWAY_HOVER = "Triage skipped it; set that aside and tailor it now";
export const SKIP_ANYWAY_LINE = "Triage skipped this posting. It goes back to triaged, kept, and is tailored now.";
export const SKIP_ANYWAY_QUEUED = "Tailoring queued past the skip.";
export const ANYWAY_HOVER = "A must-have this posting asks for is missing from your record; tailor it anyway";
export const ANYWAY_LINE = "A must-have this posting asks for is missing from your record.";
export const ANYWAY_QUEUED = "Tailoring queued past the knockout.";

export const VERDICT_WORDS: Readonly<Record<string, string>> = {
  apply: "Apply", consider: "Consider", skip: "Skip", blocked: "Blocked",
};

/** Gate 1's rule, as a skipped row's tag (§5, gate_1_reason). */
export const RULE_TAGS: Readonly<Record<string, string>> = {
  hard_stop: "a hard stop", citizenship: "requires citizenship", outside_us: "outside the US",
  short_term: "short-term role", off_target: "off-target title", not_engineering: "no engineering in the title",
  off_field: "outside your field",
};

/** What a job is doing to its posting while it runs or its request is in a batch, for the two that move the posting on. */
const WORKING: Readonly<Record<string, string>> = { triage_posting: "triaging", tailor_resume: "tailoring" };

/** "triaging" or "tailoring" on a row one works on now, a batch's request included (issue 2456); else null. */
export function workingWord(row: { readonly pending_job?: PostingRow["pending_job"] }): string | null {
  const job = row.pending_job;
  return job && (job.state === "running" || job.state === "waiting") ? WORKING[job.kind] ?? null : null;
}

/** Where a posting is, in plain words (issue 1930, `PLACES`); one being triaged or tailored says that (`workingWord`); a posting he dropped reads "dropped by you", every row of Dropped by you (`dropped`) included,
 * and one whose tailor waits for the night run says so
 * in its place (issue 945). A night review or revise leaves the state as it is: its page is there already. */
export function stateWords(row: Pick<PostingRow, "state" | "triage_verdict"> & { pending_job?: PostingRow["pending_job"] },
                           dropped = false): string {
  const working = workingWord(row);
  if (working !== null) return working;
  if (row.pending_job?.kind === "tailor_resume" && row.pending_job.night && row.pending_job.night_said) return row.pending_job.night_said;   // never "queued" (#945)
  if (row.state === "rejected" && (dropped || (row.triage_verdict !== "skip" && row.triage_verdict !== "blocked"))) return "dropped by you";
  return PLACES.find(([state]) => state === row.state)?.[2] ?? row.state;
}

/** Where a row's State links (issue 1930): a sent posting's application, else the posting's page, on its Review tab;
 * null with no page, and on "Waiting for the night run", "dropped by you" and a row being worked on, which stay words
 * alone. */
export function stateLink(row: Pick<PostingRow, "state" | "triage_verdict" | "pending_job" | "page_application_id" | "sent">,
                          dropped = false): string | null {
  const id = row.page_application_id;
  if (id === null || !PLACES.some(([state, , words]) => state === row.state && words === stateWords(row, dropped))) return null;
  return row.sent ? `/applications?open=${id}` : `/page/${id}/review`;
}

/** A tailor queued for the night run, which no worker has claimed (issue 945): it offers Tailor now and Cancel. */
export function nightTailor(row: Pick<PostingRow, "pending_job" | "archived_at">): boolean {
  return row.archived_at === null && row.pending_job !== null && row.pending_job.night
    && row.pending_job.kind === "tailor_resume";
}

export const TAILOR_NOW = "Tailor now";
export const TAILOR_NOW_HOVER = "It waits for the night run, which is off or hasn't started: tailor it now";
export const NIGHT_CANCELLED = "Cancelled. The posting is back where it was.";

/** A link's short label: Greenhouse, Lever or Ashby for those boards, otherwise the host without "www.", and "pasted"
 * for a pasted posting (§6). */
export function linkLabel(url: string): string {
  if (url.startsWith("pasted:")) return "pasted";
  let host: string;
  try {
    host = new URL(url).hostname.toLowerCase();
  } catch {
    return url;
  }
  if (host.endsWith("greenhouse.io")) return "Greenhouse";
  if (host.endsWith("lever.co")) return "Lever";
  if (host.endsWith("ashbyhq.com")) return "Ashby";
  return host.replace(/^www\./, "");
}

/** The Link cell: each of the group's links by its location, its board's label when it has none; one link by its label;
 * a pasted posting "pasted", with nothing to open. */
export function linksOf(row: Pick<PostingRow, "url" | "links">): { label: string; href: string | null; title: string }[] {
  const links = row.links.length ? row.links : [{ id: 0, url: row.url, location: null }];
  const several = links.length > 1;
  return links.map((l) => {
    const pasted = l.url.startsWith("pasted:");
    return { label: several && l.location ? l.location : linkLabel(l.url), href: pasted ? null : l.url,
             title: pasted ? "A posting you pasted: it has no link" : l.url };
  });
}

/** A time, short, in this browser's time zone: "Nov 24", or "Nov 24, 2025" in another year. */
export function shortDate(at: string | null, now: Date = new Date()): string {
  const day = localTime(at, { month: "short", day: "numeric" });
  if (day === null) return "";
  const year = localTime(at, { year: "numeric" });
  return year === localTime(now, { year: "numeric" }) ? day : `${day}, ${year}`;
}

/** A time in full, for a hover. */
export function fullDate(at: string | null): string {
  return localTime(at, { dateStyle: "medium", timeStyle: "short" }) ?? "";
}

/** The last poll's line, over Found for you and All, from `last_poll` (§6, issues 171 and 1934). */
export function lastPollWords(page: Pick<PostingsPage, "last_poll"> | undefined, now: Date = new Date()): string | null {
  if (page === undefined) return null;
  const poll = page.last_poll;
  if (poll === null) return "No poll has run yet.";
  const n = (x: number) => x.toLocaleString("en-US");
  const when = `${shortDate(poll.finished_at, now)} at ${localTime(poll.finished_at, { hour: "numeric", minute: "2-digit" }) ?? ""}`;
  const head = `Last poll ${when}: ${n(poll.polled)} ${poll.polled === 1 ? "company" : "companies"} polled, ` +
    `${n(poll.new)} new ${poll.new === 1 ? "posting" : "postings"}`;
  return poll.gate_1 === null ? `${head}; gate 1 runs with their triage.` : `${head}, ${n(poll.gate_1.passed)} passed the free rules.`;
}

/** "Rows 1 to 100 of 2,412": what the page shows of the filtered set. */
export function rangeWords(page: Pick<PostingsPage, "page" | "size" | "total" | "rows">): string {
  if (page.total === 0 || page.rows.length === 0) return "No rows";
  const first = (page.page - 1) * page.size + 1;
  return `Rows ${first.toLocaleString("en-US")} to ${(first + page.rows.length - 1).toLocaleString("en-US")} of ` +
    `${page.total.toLocaleString("en-US")}`;
}

/** How many pages the filtered set takes. */
export function pagesOf(page: Pick<PostingsPage, "size" | "total">): number {
  return Math.max(1, Math.ceil(page.total / page.size));
}

/** The empty table's one line, by view. */
export function emptyWords(f: Filters): string {
  if (f.view === "dropped" || f.view === "skipped") return "Nothing dropped or skipped here.";
  if (f.view === "archived") return "No archived postings match.";
  if (f.note && filtersOn(f) === 1) return "No posting has a note yet. A note you write in a posting's drawer shows here.";
  return filtersOn(f) ? "No postings match. Clear a filter, or search for fewer words." : "No postings yet.";
}

// --------------------------------------------------------------- the actions' words

export function plural(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** Archive's hover and its toast, on every page's Archive (issue 1458). */
export const ARCHIVE_HOVER = "Archived postings stay stored, so adding the same link again finds it.";
export const ARCHIVED = "Archived. Archived lists it.";
export const TRIAGE_HOVER = "Run the free rules and the model now. Tailoring stays your choice.";
export const TRIAGE_LINE = "The free rules run first. Then a model reads the posting and lists what it asks for. Tailoring stays your choice.";
export const TRIAGE_QUEUED = "Triage queued.";
export const TAILOR_QUEUED = "Tailoring queued.";

/** Archive selected's toast (§17.1): how many were archived, then each refusal in its own words, with no Undo. */
export function archivedWords(archived: number, refused: readonly { id: number; said: string }[],
                              names: ReadonlyMap<number, string>): string {
  const head = archived === 0 ? "" : archived === 1 ? "Archived 1 posting. Archived lists it." : `Archived ${archived} postings. Archived lists them.`;
  const why = refused.map((r) => `${names.get(r.id) ?? "A posting"}: ${r.said}`).join(" ");
  if (!refused.length) return head;
  const left = `${plural(refused.length, "posting", "postings")} not archived.`;
  return [head, left, why].filter(Boolean).join(" ");
}

/** Triage all's and Triage selected's toast, from POST /api/triage-all's reply. */
export function queuedWords(reply: unknown): string {
  const r = (reply ?? {}) as { queued?: number; skipped?: number };
  const queued = r.queued ?? 0;
  const head = `Queued ${plural(queued, "triage", "triages")}.`;
  return r.skipped ? `${head} ${plural(r.skipped, "was", "were")} no longer waiting, left as they are.` : head;
}

/** The question's lines for Triage all, from GET /api/triage-all, and for Triage selected, from the ticks. */
export function triageAllLines(q: { postings: number; gate_1: number; model: number;
                                    groups: readonly { label: string; postings: number }[] }, where: string): string[] {
  const lines = [`${plural(q.postings, "posting", "postings")} ${where}, none with a triage in line.`];
  lines.push(q.gate_1 === 0 ? "The free rules stop none of them." : `The free rules stop ${q.gate_1} of them: no model reads ${q.gate_1 === 1 ? "it" : "them"}.`);
  lines.push(q.model === 0 ? "None goes to the model, so it costs nothing."
    : `${plural(q.model, "posting goes", "postings go")} to the model, each at the price below.`);
  const order = q.groups.filter((g) => g.postings > 0).map((g) => `${g.label} ${g.postings}`);
  if (order.length) lines.push(`Read in this order: ${order.join(", ")}.`);
  return lines;
}

/** A refusal's words, or the client's sentence for anything else. */
export function saidOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function nameOf(row: Pick<PostingRow, "company" | "title">): string {
  return [row.company, row.title].filter(Boolean).join(", ") || "This posting";
}
