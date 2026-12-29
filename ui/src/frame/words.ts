// Implements docs/architecture.md §6 (Proof, the new interface: The frame). The frame's words worked out from GET
// /api/activity, with no React: the spend in dollars, how full the day is, the overdraft beside it, the reset in his
// words with the hour worked out in the browser, and what runs now in one line. Nothing here invents a number: a
// value the read doesn't hold gives no words.

import type { components } from "../api/schema";
import { localTime, parseTime } from "../kit/time";

export type Budget = components["schemas"]["Budget"];
export type Worker = components["schemas"]["Worker"];

/** Dollars as the frame shows them: "$3.27". */
export function money(dollars: number): string {
  return `$${dollars.toFixed(2)}`;
}

/** How much of the day's limit is spent, 0 to 100, rounded; a spend past the limit is 100. */
export function share(budget: Pick<Budget, "spent" | "ceiling">): number {
  if (budget.ceiling <= 0) return budget.spent > 0 ? 100 : 0;
  return Math.max(0, Math.min(100, Math.round((budget.spent / budget.ceiling) * 100)));
}

/** At 80% of the day's limit or more, the meter takes the waiting color. */
export const WARN_AT = 80;

/** "Spent today: $3.27 of $10.00", the meter's name in all three forms. */
export function spentWords(budget: Pick<Budget, "spent" | "ceiling">): string {
  return `Spent today: ${money(budget.spent)} of ${money(budget.ceiling)}`;
}

/** The overdraft beside the limit, "Plus $3.00 for what you start yourself.", or null when there is none. */
export function overdraftWords(budget: Pick<Budget, "overdraft">): string | null {
  return budget.overdraft > 0 ? `Plus ${money(budget.overdraft)} for what you start yourself.` : null;
}

function two(n: number): string {
  return String(n).padStart(2, "0");
}

/** "The day starts at 00:00 UTC, which is 4:00 PM for you.": the reset's hour in UTC and in the browser's own time
 * zone (or `timeZone`, for a test); null when the time can't be read. */
export function resetWords(resetsAt: string, timeZone?: string): string | null {
  const at = parseTime(resetsAt);
  if (at === null) return null;
  const utc = `${two(at.getUTCHours())}:${two(at.getUTCMinutes())}`;
  const local = localTime(at, { hour: "numeric", minute: "2-digit" }, timeZone);
  return `The day starts at ${utc} UTC, which is ${local} for you.`;
}

/** The page kinds a triage slot makes too (jobs.PAGE_KINDS, issue 2084). */
const PAGES: ReadonlySet<string> = new Set(["tailor_resume", "revise_resume", "review_resume"]);

/** The worker the line reads: the main lane's, and while that one is idle a slot making a page, so the line never says
 * nothing runs while a page is made (issue 2084). */
export function shownWorker(a: { readonly worker: Worker; readonly triage_workers: readonly Worker[] }): Worker {
  const making = a.worker.alive && a.worker.state === "idle"
    ? a.triage_workers.find((w) => w.alive && w.running.some((j) => PAGES.has(j.kind))) : undefined;
  return making ?? a.worker;
}

/** What runs now, in one line, from one worker (shownWorker): its job and the company it is for, or why nothing runs. */
export function workingWords(worker: Worker, timeZone?: string): string {
  if (!worker.alive || worker.state === "stopped") return "Nothing runs: the worker is stopped.";
  if (worker.state === "paused") {
    const until = localTime(worker.paused_until, { hour: "numeric", minute: "2-digit" }, timeZone);
    return until !== null ? `Paused until ${until}.` : "Paused.";
  }
  const job = worker.running[0];
  if (job === undefined) return "Nothing is running.";
  const company = job.posting?.company ?? job.company;
  return company ? `${job.kind_title_said}: ${company}` : job.kind_title_said;
}

/** Whether the line's dot shows a job running (it pulses), a worker waiting for work, or neither. */
export function workingDot(worker: Worker): "busy" | "on" | "off" {
  if (!worker.alive || worker.state === "stopped" || worker.state === "paused") return "off";
  return worker.running.length > 0 ? "busy" : "on";
}
