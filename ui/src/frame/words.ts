// Implements docs/architecture.md §6 (Proof, the new interface: The frame). The frame's words worked out from GET
// /api/activity, with no React: the spend in dollars, how full the day is, the overdraft beside it, the reset in the user's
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

export type Activity = Pick<components["schemas"]["Activity"], "worker" | "fetch_worker" | "triage_workers" | "batch">;

/** The page kinds a triage slot makes too (jobs.PAGE_KINDS, issue 2084). */
const PAGES: ReadonlySet<string> = new Set(["tailor_resume", "revise_resume", "review_resume"]);

/** The worker the line reads: the main lane's, and while that one is idle a slot making a page, else one running
 * anything, so the line never says nothing runs while a page is made or a posting triaged (issues 2084 and 2456). */
export function shownWorker(a: { readonly worker: Worker; readonly triage_workers: readonly Worker[] }): Worker {
  const making = a.worker.alive && a.worker.state === "idle"
    ? a.triage_workers.find((w) => w.alive && w.running.some((j) => PAGES.has(j.kind)))
      ?? a.triage_workers.find((w) => w.alive && w.running.length > 0) : undefined;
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

/** The frame's line and its dot (issue 2456): what runs, and how many jobs are in a batch beside it; with nothing running,
 * the jobs in a batch in the API's words (`batch.said`), since they work too. A paused or stopped worker says that first. */
export function frameLine(a: Activity, timeZone?: string): { words: string; dot: "busy" | "on" | "off" } {
  const worker = shownWorker(a);
  const words = workingWords(worker, timeZone);
  const dot = workingDot(worker);
  const batched = a.batch?.waiting ?? 0;
  if (dot === "off" || !batched) return { words, dot };
  if (dot === "busy") return { words: `${words}, and ${batched.toLocaleString("en-US")} in a batch`, dot };
  return { words: a.batch.said ?? words, dot: a.batch.said ? "busy" : dot };
}

/** Whether something runs, is in a batch or is about to be claimed, so the frame's read is asked again by itself. */
export function anyMoves(a: Activity | undefined): boolean {
  if (!a?.worker || !a.triage_workers) return false;
  return (a.batch?.waiting ?? 0) > 0
    || [a.worker, a.fetch_worker, ...a.triage_workers].some((w) => w && w.alive && (w.running.length > 0 || w.claimable > 0));
}
