// Implements docs/architecture.md §6 (Proof, the new interface: The workspace; docs/console/workspace.md). The
// workspace's rules as plain functions, no React (the plan's E4, §4.3, §3, §17.3, §4.9): its address and tabs; the
// header's one filled button for each next step the read gives, never gone, disabled with the state's name while
// something runs; the track; Back's name; History's lines (each sentence beside its check's own line) and its cost
// table, what each step cost beside what it was quoted, each step opening to its jobs, calls and prompts (issue 931); Drop's reasons; and the words of previous and next at the
// ends. Every word is the API's `*_said` or this file's.

import type { components } from "../../api/schema";
import { money } from "../../frame/words";
import { STAGES } from "../../kit/Track";
import { localTime } from "../../kit/time";
import { verdictWord } from "../../kit/verdict";
import { restoredWhere } from "../tonight/rows";

type Schemas = components["schemas"];
/** The application's read, `built` on it since issue 654 (connected, issue 489). */
export type Read = Schemas["Workspace"];
export type Built = Schemas["Built"];
export type ShownLine = Schemas["ShownLine"];
export type ShownPass = Schemas["ShownPass"];
export type PageView = Schemas["PageView"];
export type Cost = Schemas["ApplicationCost"];
export type StepCost = Schemas["StepCost"];
export type Neighbour = Schemas["Neighbour"];

// --------------------------------------------------------------- the address and the tabs

/** The tabs of the pane, in their order; `1` to `5` choose them. */
export const TABS = [
  ["review", "Review"], ["revise", "Revise"], ["form", "Form"], ["posting", "Posting"], ["history", "History"],
] as const;
export type Tab = (typeof TABS)[number][0];
/** Below 1100 px the page is a tab of its own, the first; Compare shows while a revised page waits or its address is
 * open. */
export type AnyTab = Tab | "page" | "compare";
const KNOWN = new Set<string>(["page", "compare", ...TABS.map(([t]) => t)]);

/** The width below which the page is the first tab, at full width (the plan's §4.3). */
export const NARROW_PX = 1100;
/** At or under this width a phone shows Picture or Text in place of Read full screen (§3, §10). */
export const PHONE_PX = 760;

/** The tab an address names, made one the workspace has: an unknown one is Review; Page only below 1100 px. */
export function tabOf(named: string | undefined, narrow: boolean): AnyTab {
  const tab = named !== undefined && KNOWN.has(named) ? (named as AnyTab) : "review";
  return tab === "page" && !narrow ? "review" : tab;
}

/** The workspace's heading: the job title, as every expanded posting opens with it (issue 1460), else the company; null
 * with neither. */
export function headingOf(of: { readonly title?: string | null; readonly company?: string | null }): string | null {
  return of.title || of.company || null;
}

/** The address of a workspace's tab: `/page/12/review`. */
export function addressOf(applicationId: number, tab: AnyTab): string {
  return `/page/${applicationId}/${tab}`;
}

/** The pane's tabs: the page first below 1100 px, the five, and Compare while a revised page waits or it is open. */
export function tabsOf(narrow: boolean, revised: boolean, open: AnyTab): { key: AnyTab; label: string }[] {
  const out: { key: AnyTab; label: string }[] = narrow ? [{ key: "page", label: "Page" }] : [];
  for (const [key, label] of TABS) {
    out.push({ key, label });
    if (key === "revise" && (revised || open === "compare")) out.push({ key: "compare", label: "Compare" });
  }
  return out;
}

/** The tab `1` to `5` choose. */
export function tabOfKey(key: string): Tab | null {
  const n = Number(key);
  return Number.isInteger(n) && n >= 1 && n <= TABS.length ? TABS[n - 1]![0] : null;
}

// --------------------------------------------------------------- Back

/** Back's name when the user came from another workspace, which has no name of its own here. */
export const BACK_TO_PAGE = "Back to the page you came from";

/** Where Back goes and its name: the page it came from ("Back to Tonight"), another workspace among them, else Tonight. */
export function backOf(from: unknown): { to: string; label: string } {
  const names: Record<string, string> = { tonight: "Tonight", postings: "Postings", applications: "Applications",
                                          notifications: "Notifications" };
  const part = typeof from === "string" ? from.split(/[/?]/)[1] ?? "" : "";
  if (part === "page") return { to: from as string, label: BACK_TO_PAGE };
  const name = names[part];
  return name !== undefined ? { to: from as string, label: `Back to ${name}` } : { to: "/tonight", label: "Back to Tonight" };
}

// --------------------------------------------------------------- the header's one button

/** What the header's button does. */
export type Does =
  | { readonly does: "tab"; readonly tab: AnyTab }
  | { readonly does: "ask"; readonly action: "review" | "tailor" }
  | { readonly does: "record" }
  | { readonly does: "fill" }
  | { readonly does: "server_fill" }
  | { readonly does: "submit" }
  | { readonly does: "open_filled" }
  | { readonly does: "went" }
  | { readonly does: "go"; readonly to: Neighbour }
  | { readonly does: "back" }
  | { readonly does: "none" };

export interface HeadButton {
  readonly label: string;
  readonly kind: "filled" | "outlined";
  readonly does: Does;
  /** Disabled while something runs or nothing can be done, its label the state's name. */
  readonly disabled: boolean;
}

/** The header's buttons for the read's next step (§4.3, in its order): the one filled button, always there, and with
 * Revise "Fill the form anyway" beside it, outlined. Fill, Submit, Revise and Compare open their tab. */
export function headOf(read: Pick<Read, "next_step" | "next_step_said" | "next">): HeadButton[] {
  const said = read.next_step_said;
  const filled = (does: Does): HeadButton => ({ label: said, kind: "filled", does, disabled: false });
  const off: HeadButton = { label: said, kind: "filled", does: { does: "none" }, disabled: true };
  switch (read.next_step) {
    case "next": return [read.next !== null ? filled({ does: "go", to: read.next }) : filled({ does: "back" })];
    case "back": return [filled({ does: "back" })];
    case "went_through": return [filled({ does: "went" })];
    case "record": return [filled({ does: "record" })];
    case "tailor_again": return [filled({ does: "ask", action: "tailor" })];
    case "compare": return [filled({ does: "tab", tab: "compare" })];
    case "review_new": return [filled({ does: "ask", action: "review" })];
    case "submit": case "fill": return [filled({ does: "tab", tab: "form" })];
    case "revise": return [
      { label: "Fill the form anyway", kind: "outlined", does: { does: "tab", tab: "form" }, disabled: false },
      filled({ does: "tab", tab: "revise" }),
    ];
    case "filling": case "working": case "no_page": return [off];
  }
  return [off];
}

/** "Sent Nov 20", in the browser's time zone; null when the day can't be read. */
export function sentWords(submittedAt: string | null, timeZone?: string): string | null {
  const at = localTime(submittedAt, { month: "short", day: "numeric" }, timeZone);
  return at === null ? null : `Sent ${at}`;
}

// --------------------------------------------------------------- the track

/** The track's station and whether it waits for the user: a question, a filled form to record or submit, a parked tailor. */
export function trackOf(read: Pick<Read, "step" | "next_step">): { at: number; hold: boolean } {
  const at = STAGES.findIndex((s) => s.toLowerCase() === read.step);
  const hold = ["went_through", "record", "submit", "tailor_again"].includes(read.next_step);
  return { at: Math.max(0, at), hold };
}

// --------------------------------------------------------------- what runs

const MOVING = new Set(["queued", "running", "held", "waiting"]);

/** A job on the page in motion, or a fill open: the read asks again every 3 s while it holds (§12.5). */
export function runningOrFilling(read: Pick<Read, "jobs" | "submit"> | undefined): boolean {
  if (read === undefined) return false;
  return read.jobs.some((j) => MOVING.has(j.state)) || read.submit.browser === "filling";
}

/** A job on the page in motion: Tailor again waits for it, and says so. */
export function moving(read: Pick<Read, "jobs">): Schemas["PageJob"] | null {
  return read.jobs.find((j) => MOVING.has(j.state)) ?? null;
}

export const WAIT_FOR_JOB = "A job on this page is still running.";

// --------------------------------------------------------------- the page

/** The five versions a page starts from, as the plan's Tailor question names them. */
const VERSION_WORDS: Record<string, string> = {
  A: "Developer tools", B: "AI applications", C: "Backend", D: "Quant", E: "Research",
};

/** "Version A, Developer tools. 2 pages." */
export function versionWords(variant: string | null, pages: number | null): string | null {
  const name = variant !== null ? VERSION_WORDS[variant] : undefined;
  const which = variant !== null ? `Version ${variant}${name ? `, ${name}` : ""}.` : null;
  const count = pages !== null ? `${pages} ${pages === 1 ? "page" : "pages"}.` : null;
  return [which, count].filter(Boolean).join(" ") || null;
}

/** What a printed bullet the bank no longer holds says in its place (decision of issue 450). */
export const NO_TEXT = "A bullet the bank no longer holds.";

/** What identifies the page on screen: a read that changes it asks for the PDF again; one that doesn't, never. */
export function pageKey(read: Pick<Read, "id" | "variant" | "page" | "review" | "has_page">): string {
  return JSON.stringify([read.id, read.has_page, read.variant, read.page, read.review?.score ?? null]);
}

// --------------------------------------------------------------- previous and next

export const FIRST = "That was the first one in Tonight's order.";
export const LAST = "That was the last one in Tonight's order.";

/** Where `[` and `]` go: the neighbour, or the words at an end. */
export function stepTo(read: Pick<Read, "previous" | "next">, way: "previous" | "next"): Neighbour | string {
  const to = way === "next" ? read.next : read.previous;
  return to ?? (way === "next" ? LAST : FIRST);
}

// --------------------------------------------------------------- History

export interface Line {
  /** The sentence; a job from before the sentences shows its check's line alone. */
  readonly said: string;
  /** The check's own line, one click away, or null when the sentence is all there is. */
  readonly original: string | null;
}

function line(l: ShownLine): Line {
  return l.said ? { said: l.said, original: l.original } : { said: l.original, original: null };
}

/** A pass's lines in plain sentences, in the classic console's Layers order: what failed, what warned, what fell back,
 * what code applied, the user's change and what was refused of it, what was put back, and the first-time reader's notes. */
export function passLines(pass: ShownPass): { lines: Line[]; read: (string | { said: string; items: string[] })[] } {
  const lines = [...pass.failures, ...pass.warnings, ...pass.fallbacks, ...(pass.applied ?? [])].map(line);
  for (const words of [pass.change, pass.change_refused, pass.restored]) {
    if (words) lines.push({ said: words, original: null });
  }
  return { lines, read: pass.page_read };
}

/** A review's line on a pass: "Review: 81.2, send." */
export function passReview(pass: ShownPass): string | null {
  const r = pass.review;
  if (r === null || r.score === null) return null;
  return `Review: ${r.score.toFixed(1)}${r.verdict ? `, ${verdictWord(r.verdict)}` : ""}.`;
}

/** Whose passes these are: the tailor's or the revise's. */
export function builtWords(built: Built): string {
  return built.kind === "revise_resume" ? "From the last Revise of this page." : "From the tailor that built this page.";
}

/** "$0.35 to $0.48", one figure when the two are the same, and "for 2 jobs" when it covers more than one. */
export function quoteWords(quoted: StepCost["quoted"]): string {
  if (quoted === undefined) return NOT_QUOTED;
  const range = money(quoted.low) === money(quoted.high) ? money(quoted.low) : `${money(quoted.low)} to ${money(quoted.high)}`;
  return quoted.jobs > 1 ? `${range} for ${quoted.jobs} jobs` : range;
}

export const NOT_QUOTED = "Not quoted";

/** The cost table: each step, what it cost, and what it was quoted beside it (§4.9: the quote shown is kept with the
 * job, and History shows it beside the real cost). */
export function costRows(cost: Cost): { step: string; label: string; cost: string; quoted: string; jobs: number }[] {
  return cost.steps.map((s) => ({ step: s.step, label: s.label, cost: money(s.cost), quoted: quoteWords(s.quoted),
                                  jobs: s.jobs }));
}

/** A step's jobs and calls: "2 jobs, 3 calls", or "1 call" for a step of one job (issue 931, the classic console's
 * callsText). */
export function callsWords(jobs: number, calls: number): string {
  return `${jobs > 1 ? `${jobs} jobs, ` : ""}${calls} ${calls === 1 ? "call" : "calls"}`;
}

/** How much of a prompt's output was thinking, from the calls that recorded a count: " · 50% of output was thinking",
 * and nothing when none did (#132). */
export function thinkingWords(share: number | null | undefined): string {
  return share === null || share === undefined ? "" : ` · ${Math.round(share * 100)}% of output was thinking`;
}

/** A step opened (§17.2, "Cost so far opens to steps, each to its prompts"; issue 931): its jobs and calls, then each
 * prompt, "Tailor's plan: $0.60 · 3 calls · 50% of output was thinking", in the API's words. */
export function stepLines(step: StepCost): string[] {
  return [callsWords(step.jobs, step.calls),
          ...step.prompts.map((pr) => `${pr.label}: ${money(pr.cost)} · ${callsWords(0, pr.calls)}${thinkingWords(pr.thinking_share)}`)];
}

/** The line a cost that can't be read shows in its place: fixed, since an error's own text may name a path. */
export const COST_FAILED = "Cost so far: it couldn't be read. Reload to try again.";

/** "Cost so far: $0.61", or that nothing has cost anything yet. */
export function costHeading(cost: Cost): string {
  return cost.calls === 0 ? "Cost so far: nothing yet" : `Cost so far: ${money(cost.total)}`;
}

// --------------------------------------------------------------- Drop

/** The drop reasons in the user's words, keyed by db.DROP_REASONS, as verify/plain.py's DROP_LABELS words them. */
export const DROP_REASONS = [
  ["role", "The role, on a closer read"], ["page", "The page isn't good enough"], ["closed", "The posting closed"],
  ["other", "Something else"],
] as const;
export type DropReason = (typeof DROP_REASONS)[number][0];
export const CHOOSE_REASON = "Choose a reason first.";
export const DROP_LINE = "It leaves Tonight. The page and its history stay.";

export function dropTitle(company: string | null): string {
  return `Drop the application${company ? ` for ${company}` : ""}?`;
}

export function droppedWords(company: string | null): string {
  return company ? `Dropped ${company}.` : "Dropped.";
}

export function restoredWords(company: string | null, reply: unknown): string {
  return `Restored${company ? ` ${company}` : ""}. ${restoredWhere(reply)}`;
}

/** A page Drop can take: unsent, its posting tailored. */
export function droppable(read: Pick<Read, "submitted_at" | "posting" | "has_page">): boolean {
  return read.submitted_at === null && read.has_page && read.posting.state === "tailored";
}

/** An unsent page whose posting was skipped: dropped, or skipped from Tonight. */
export function dropped(read: Pick<Read, "submitted_at" | "posting">): boolean {
  return read.submitted_at === null && read.posting.state === "rejected";
}

export const DROPPED_LINE = "This application was dropped. Restore puts it back where it was.";
export const READ_ONLY = "Sent, so this page is read only.";
