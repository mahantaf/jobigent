// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md). The rows'
// rules as plain functions, no React (the plan's E3, §3, §4.1 and §17.2): what each row's one button does, its next
// step; what Enter and a click open, the posting's drawer over Tonight (issue 892); the row menu's entries (The
// review's comments; See the form; Record as sent; Download the CV on a page (issue 1092); Archive on a posting not applied, sent or archived; Cancel last on a
// row with a pending job, "Stopping" once asked: issue 1091 took The posting and The job page out, since the row opens
// the posting and carries Job page as a button, and put Archive in); Cancel's question, its billed line only for a running job; the Tailor question's
// versions; and the toasts of Skip, Restore, Cancel and Record as sent. Every word is the API's `*_said` or this file's.

import { jobPageOf } from "../postings/JobPage";
import { type Row, type RowView, TAILOR_ANYWAY, TAILOR_NOW, ruledOut } from "./model";

// --------------------------------------------------------------- the row's one button

/** What a row's button does: open a tab of its workspace, or ask first and spend (Tailor, Review). */
export type Step =
  | { readonly does: "open"; readonly to: string }
  | { readonly does: "tailor" }
  | { readonly does: "anyway" }
  | { readonly does: "review" };

/** The workspace's tab each free next step opens. */
const TABS: Record<string, string> = { "Compare the pages": "compare", "Fill the form": "form", Revise: "revise" };

/** The step a row's button takes, from its view (model.rowView): Tailor and Review ask first; Compare the pages, Fill
 * the form and Revise open that tab of the row's workspace; none while a job runs on it. */
export function stepOf(row: Row, view: RowView): Step | null {
  if (view.button === null) return null;
  if (view.button === "Tailor" || view.button === TAILOR_NOW) return { does: "tailor" };   // Tailor now lifts it (#945)
  if (view.button === TAILOR_ANYWAY) return { does: "anyway" };                          // past the knockout (#932) or a skip (#1678)
  if (view.button === "Review") return { does: "review" };
  const tab = TABS[view.button];
  if (tab !== undefined && row.application_id !== null) return { does: "open", to: `/page/${row.application_id}/${tab}` };
  return null;
}

/** What a link from Tonight carries: where it came from, so a workspace's Back is named for Tonight and returns to it
 * (issue 468, moment 2), and the rail marks Tonight while it is open. */
export const FROM_TONIGHT = { state: { from: "/tonight" } } as const;

/** Where a row opens, by Enter, a click or its menu's The posting: the posting's drawer over Tonight, its own address
 * so Back closes it and a reload reopens it; the drawer's Open full page goes on to a page's workspace (issue 892). */
export function openTo(row: Pick<Row, "id">): string {
  return `/tonight/posting/${row.id}`;
}

/** What opening the drawer from a row carries, so closing it goes Back to the Tonight it came from. */
export const OPENED_HERE = { state: { from: "/tonight", drawer: true } } as const;

/** Whether the drawer was opened from a row on this page (Back closes it), not from a reload or a link. */
export function openedHere(state: unknown): boolean {
  return typeof state === "object" && state !== null && (state as { drawer?: unknown }).drawer === true;
}

/** A row that takes a tick for Tailor selected (issue 2079): its button is Tailor, never one past a knockout or a skip,
 * nor one the night already queued. */
export function tailorable(view: RowView): boolean {
  return view.button === "Tailor";
}

// --------------------------------------------------------------- the Tailor question

/** The five versions a page starts from, as the plan's Tailor question names them. */
export const VERSIONS = [
  ["A", "Developer tools"], ["B", "AI applications"], ["C", "Backend"], ["D", "Quant"], ["E", "Research"],
] as const;
export type Version = (typeof VERSIONS)[number][0];
export const LET_CHOOSE = "Let the tailor choose";
export const VERSION_LABEL = "Version to start from";
export const TAILOR_LINE = "Builds a two page resume for this posting. Every sentence must be backed by your facts, and "
  + "four checks read the page before you see it.";
export const REVIEW_LINE = "A recruiter's read of the page against the posting. It scores the page and lists fixes. It "
  + "changes nothing.";
export const TAILOR_QUEUED = "Tailoring queued.";
export const REVIEW_QUEUED = "Review queued.";

/** The Tailor question's body: the posting, and the version only when the user chose one other than the posting's own. */
export function tailorBody(row: Pick<Row, "id" | "variant">, chosen: string): { posting_id: number; variant?: Version } {
  const version = VERSIONS.find(([v]) => v === chosen)?.[0];
  return version !== undefined && version !== row.variant ? { posting_id: row.id, variant: version } : { posting_id: row.id };
}

/** "Tailor a page for Halcyon Freight?", and the review's "Review the page for Quillon?". */
export function tailorTitle(row: Pick<Row, "company">): string {
  return `Tailor a page${row.company ? ` for ${row.company}` : ""}?`;
}

export function reviewTitle(row: Pick<Row, "company">): string {
  return `Review the page${row.company ? ` for ${row.company}` : ""}?`;
}

// --------------------------------------------------------------- the row menu

export const STOPPING_HINT = "It stops after the model call already running.";
export const CANCEL_BILLED = "The model call already running finishes and is billed.";
/** Kinds a running job of is never cancelled, anywhere (§17.2: no Cancel for a running form fill). */
const NOT_STOPPED = new Set(["fill_application"]);
const PENDING = new Set(["queued", "running", "held", "waiting"]);

/** The job Cancel stops: the row's pending job, else its tailor in motion; null when there is none to cancel. */
export interface Cancelable {
  readonly id: number;
  readonly kind: string;
  /** "tailor", "review": the API's words for its kind. */
  readonly said: string;
  readonly running: boolean;
  readonly stopping: boolean;
}

export function cancelable(row: Row, asked: ReadonlySet<number> = new Set()): Cancelable | null {
  const job = row.pending_job !== null && PENDING.has(row.pending_job.state)
    ? { id: row.pending_job.id, kind: row.pending_job.kind, said: row.pending_job.kind_said, state: row.pending_job.state,
        stopping: row.pending_job.stopping }
    : row.tailor_job_id !== null && row.tailor_job_state !== null && PENDING.has(row.tailor_job_state)
      ? { id: row.tailor_job_id, kind: "tailor_resume", said: "tailor", state: row.tailor_job_state, stopping: false }
      : null;
  if (job === null) return null;
  const running = job.state === "running";
  if (running && NOT_STOPPED.has(job.kind)) return null;
  return { id: job.id, kind: job.kind, said: job.said, running, stopping: job.stopping || asked.has(job.id) };
}

/** Cancel's question: "Cancel the tailor job for Northwind Labs?". */
export function cancelTitle(job: Pick<Cancelable, "said">, row: Pick<Row, "company">): string {
  return `Cancel the ${job.said} job${row.company ? ` for ${row.company}` : ""}?`;
}

/** Cancel's toast: a running job stops after its model call; a queued one is gone at once. */
export function cancelledWords(running: boolean): string {
  return running ? "Stopping after the current model call." : "Cancelled.";
}

/** The posting's own site, on the row's Job page button; none for a pasted posting. */
export function jobPage(row: Pick<Row, "url">): string | null {
  return jobPageOf(row.url);
}

/** The row's page, what its CV, Questions and the menu's Download the CV open: its application with a page, or null. */
export function pageOf(row: Pick<Row, "application_id" | "resume_path">): number | null {
  return row.application_id !== null && row.resume_path !== null ? row.application_id : null;
}

/** Whether a row takes Archive: not applied, with no application sent and not archived (§6, issue 211), as on Postings. */
export function archivable(row: Pick<Row, "state" | "sent" | "archived_at">): boolean {
  return row.state !== "applied" && !row.sent && row.archived_at === null;
}

/** What the row menu holds, in its order: The review's comments on a reviewed page (issue 998), See the form when a
 * fill has run, Record as sent on an unsent page, Download the CV on a
 * page (issue 1092), Archive on a row that takes it, then Cancel last on a pending job, or
 * "Stopping" disabled once asked (issue 1091). */
export type Entry =
  | { readonly key: "form"; readonly to: string }
  | { readonly key: "comments"; readonly application: number }
  | { readonly key: "record"; readonly application: number }
  | { readonly key: "download-cv"; readonly application: number }
  | { readonly key: "archive" }
  | { readonly key: "cancel"; readonly job: Cancelable };

export function menuOf(row: Row, asked: ReadonlySet<number> = new Set()): Entry[] {
  const out: Entry[] = [];
  if (row.application_id !== null && row.resume_path !== null && (row.review_score !== null || row.review_verdict !== null)) {
    out.push({ key: "comments", application: row.application_id });     // the review's comments in a dialog (issue 998)
  }
  if (row.fill_job_id !== null && row.application_id !== null) out.push({ key: "form", to: `/page/${row.application_id}/form` });
  if (row.application_id !== null && row.resume_path !== null && !row.sent) {
    out.push({ key: "record", application: row.application_id });
  }
  const page = pageOf(row);
  if (page !== null) out.push({ key: "download-cv", application: page });
  if (archivable(row)) out.push({ key: "archive" });
  const job = cancelable(row, asked);
  if (job !== null) out.push({ key: "cancel", job });
  return out;
}

export const ENTRY_WORDS: Record<Entry["key"], string> = {
  comments: "The review's comments", form: "See the form", record: "Record as sent", "download-cv": "Download the CV", archive: "Archive", cancel: "Cancel",
};

export const RECORDED = "Recorded as sent.";

export { today } from "../../kit/time";                 // what the sent route takes, beside the words that say it

// --------------------------------------------------------------- Skip and Restore

export function skippedWords(row: Pick<Row, "company">): string {
  return row.company ? `Skipped ${row.company}.` : "Skipped.";
}

/** Where Restore put a posting, from the posting its PATCH answers with (issue 1761): back where it was, except one the
 * poller found that is `rejected` still, its drop undone and its verdict's skip standing. One of the user's own, added or
 * brought back, is in the queue with its reason even so (§2.5). */
export function restoredWhere(reply: unknown): string {
  const p = (reply ?? {}) as { readonly state?: string; readonly source?: string; readonly kept_at?: string | null };
  const his = p.source === "manual" || (p.kept_at ?? null) !== null;
  return p.state === "rejected" && !his ? "It is no longer dropped, but its verdict still skips it." : "It is back where it was.";
}

export function restoredWords(row: Pick<Row, "company">, reply: unknown): string {
  return `Restored${row.company ? ` ${row.company}` : ""}. ${restoredWhere(reply)}`;
}

const TAILOR_MOVING = new Set(["queued", "running", "held", "waiting"]);

/** A row Skip can take: a posting with no page, beside its Tailor or Tailor anyway, and while its tailor is queued,
 * waits for the night or runs, as the classic queue offered it beside Queued and Tailoring (issue 932). A parked
 * tailor's posting is a card in Needs you, not a row. One of the user's own that was skipped or blocked too, which keeps it out
 * of the queue (issue 1678). */
export function skippable(view: RowView, row: Row): boolean {
  if (row.resume_path !== null) return false;
  if (ruledOut(row)) return true;
  if (view.button === "Tailor" || view.button === TAILOR_ANYWAY || view.button === TAILOR_NOW) return true;
  return (row.pending_job?.kind === "tailor_resume" && TAILOR_MOVING.has(row.pending_job.state))
    || (row.tailor_job_state !== null && TAILOR_MOVING.has(row.tailor_job_state));
}
