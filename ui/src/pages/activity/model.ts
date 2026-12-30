// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md). Activity's words as
// plain functions, no React, each from the API's own numbers and from nothing else (the plan's §4.7 and §17.2): each
// lane's and triage slot's line, a worker that looks stopped and why with its log file's name; the night's batch line;
// last night with its window, its counts, its parked jobs, what the budget or the window didn't reach and what waits
// for tonight; the backlog in one sentence; the day's budget with its overdraft, its calls and its reset; the cost
// table's rows with what the question quoted; the application's median; Credit left; Spent each day as the chart kit's
// columns; and Last finished. The classic console's lines (static/console.html, workerHtml, nightHtml, activityHtml,
// costsHtml) are kept word for word where §17.2 keeps them.

import type { components } from "../../api/schema";
import type { ColumnsSpec } from "../../kit/charts";
import { calendarDay, localTime } from "../../kit/time";
import { verdictWord } from "../../kit/verdict";

type Schemas = components["schemas"];
export type ActivityRead = Schemas["Activity"];
export type Worker = Schemas["Worker"];
export type RunningJob = Schemas["RunningJob"];
export type RecentJob = Schemas["RecentJob"];
export type Night = Schemas["Night"];
export type NightCompany = Schemas["NightCompany"];
export type Batch = Schemas["Batch"];
export type Backlog = Schemas["Backlog"];
export type Budget = Schemas["Budget"];
export type Costs = Schemas["Costs"];
export type CostStep = Schemas["CostStep"];
export type Credit = Schemas["Credit"];
export type Daily = Schemas["Daily"];

/** The two windows of the cost table, and of Spent each day (the API's db.COST_WINDOWS and db.DAILY_WINDOWS). */
export const COST_WINDOWS = [7, 30] as const;
export const DAILY_WINDOWS = [14, 30] as const;

// --------------------------------------------------------------- numbers, money and times

/** A whole number with its thousands grouped, "1,240". */
export function grouped(n: number): string {
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

export function count(n: number, one: string, many = `${one}s`): string {
  return `${grouped(n)} ${n === 1 ? one : many}`;
}

/** Dollars to the cent, "$3.27". */
export function money(dollars: number): string {
  const sign = dollars < 0 ? "-" : "";
  return `${sign}$${Math.abs(dollars).toFixed(2)}`;
}

/** Dollars as he entered them: "$175" for a whole amount, "$12.50" otherwise. */
export function entered(dollars: number): string {
  return Number.isInteger(dollars) ? `$${grouped(dollars)}` : money(dollars);
}

/** A cost too small for cents, as the estimates say it: "$0.021" stays three places, "$0.41" two. */
export function cents(dollars: number): string {
  return dollars > 0 && dollars < 0.1 ? `$${dollars.toFixed(3)}` : money(dollars);
}

/** A time short, in a cell: "Nov 23, 7:40 PM", in the browser's time zone (or `timeZone`, for a test). */
export function short(ts: string | null | undefined, timeZone?: string): string {
  return localTime(ts, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone) ?? ts ?? "";
}

/** The same time in full, on hover: "Nov 23, 2026, 7:40:02 PM". */
export function full(ts: string | null | undefined, timeZone?: string): string {
  return localTime(ts, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
                         second: "2-digit" }, timeZone) ?? ts ?? "";
}

/** A night's start or end as the console names it: its local hour, "10:00 PM". */
export function clock(ts: string | null | undefined, timeZone?: string): string {
  return localTime(ts, { hour: "numeric", minute: "2-digit" }, timeZone) ?? ts ?? "";
}

/** How long a job ran: "52s", "1m 14s", "2h 5m"; nothing when it isn't known. */
export function took(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

// --------------------------------------------------------------- Working now

/** What a slot running a job of each kind is doing, as Tonight's line says it (plain.JOB_DOING). */
const DOING: Readonly<Record<string, string>> = {
  triage_posting: "triaging", check_evidence: "checking the evidence", tailor_resume: "tailoring",
  revise_resume: "revising", review_resume: "reviewing",
};

/** A slot's number, from its name "triage-2". */
function slotNumber(w: Pick<Worker, "slot">): string {
  return (w.slot ?? "").split("-").pop() || "1";
}

/** Each worker's name: the main lane and the fetch lane as the classic console names them (§17.2), and a slot by its
 * number and what it is doing, "Worker 2: tailoring for Cohere", since it makes pages too (issue 2084). */
export function laneName(w: Pick<Worker, "lane" | "slot" | "running">): string {
  if (w.lane === "fetch") return "Boards and links";
  if (w.lane !== "triage") return "Models and browser";
  const job = w.running[0];
  const doing = job && DOING[job.kind];
  const company = job && (job.posting?.company ?? job.company);
  return `Worker ${slotNumber(w)}${doing ? `: ${doing}${company ? ` for ${company}` : ""}` : ""}`;
}

/** What the lane does, under its name. */
export function laneDoes(w: Pick<Worker, "lane" | "slot">): string {
  if (w.lane === "fetch") return "Polls, company searches and link fetches. It calls no model.";
  if (w.lane === "triage") {
    return slotNumber(w) === "1" ? "Triages and evidence checks, and nothing else."
      : "Triages and evidence checks first, then tailors, revisions and reviews.";
  }
  return "Tailors, reviews, forms and every browser job.";
}

/** Every worker in the page's order: the main lane, the fetch lane, then each triage slot. */
export function workers(a: Pick<ActivityRead, "worker" | "fetch_worker" | "triage_workers">): Worker[] {
  return [a.worker, a.fetch_worker, ...a.triage_workers];
}

/** A worker's key: its lane, or its slot. */
export function workerKey(w: Pick<Worker, "lane" | "slot">): string {
  return w.lane === "triage" ? (w.slot ?? "triage") : w.lane;
}

/** The state's word: "not running" for an idle lane with no process, else the state itself. */
export function stateWord(w: Pick<Worker, "state" | "alive">): string {
  return w.state === "idle" && !w.alive ? "not running" : w.state;
}

/** Whether the worker looks stopped: stopped, or no process with nothing to do. */
export function looksStopped(w: Pick<Worker, "state" | "alive">): boolean {
  return w.state === "stopped" || (w.state === "idle" && !w.alive);
}

/** A worker's line when it runs nothing: paused, idle, or why it looks stopped (§17.2). Null while it runs. */
export function workerLine(w: Worker, timeZone?: string): string | null {
  if (w.state === "running") return null;
  if (w.state === "paused") {
    return `${w.lane === "triage" ? "Connection errors or a rate limit" : "Connection errors"}: paused until `
      + `${short(w.paused_until, timeZone)}.`;
  }
  if (w.state === "idle") return w.alive ? "Idle: nothing to claim." : "No worker process is running, and there is nothing to claim.";
  if (!w.alive) {
    return "Looks stopped: no worker process is running, with "
      + (w.claimable ? `${count(w.claimable, "job")} it could claim.` : "a job left running.");
  }
  return `Looks stopped: ${count(w.claimable, "job")} could run, and nothing has started since `
    + `${short(w.last_started_at, timeZone)}.`;
}

/** Where a stopped worker says why: its log file's name, "Why it exited" when no process runs. Null otherwise. */
export function logLine(w: Worker): string | null {
  if (!looksStopped(w)) return null;
  return `${w.alive ? "Its log" : "Why it exited"}: ${w.log}`;
}

/** What it could claim and when it last started one. */
export function claimLine(w: Worker, timeZone?: string): string {
  const last = w.last_started_at ? ` Last started a job ${short(w.last_started_at, timeZone)}.` : " It hasn't started a job yet.";
  return `${count(w.claimable, "job")} it can claim.${last}`;
}

/** A job's posting in words: "Northwind Labs: Software Engineer, Agents", the company alone, or nothing. */
export function postingWords(j: { posting: { title: string | null; company: string | null } | null; company: string | null }): string {
  if (j.posting) return `${j.posting.company ?? "no company"}: ${j.posting.title ?? ""}`.replace(/: $/, "");
  return j.company ?? "";
}

/** A running job's line: "Tailor, Northwind Labs: Software Engineer, Agents, for 1m 14s". */
export function runningLine(j: RunningJob): string {
  const what = postingWords(j);
  const time = took(j.seconds);
  return [j.kind_title_said, what].filter(Boolean).join(": ") + (time ? `, for ${time}` : "");
}

/** Kinds a running job of is never cancelled, anywhere (§17.2: no Cancel for a running form fill). */
export const NOT_STOPPED: ReadonlySet<string> = new Set(["fill_application"]);

/** Cancel's question for a running job: "Cancel the tailor job for Northwind Labs?". */
export function cancelTitle(j: Pick<RunningJob, "kind_said" | "company" | "posting">): string {
  const company = j.posting?.company ?? j.company;
  return `Cancel the ${j.kind_said} job${company ? ` for ${company}` : ""}?`;
}

/** The main lane's line for jobs waiting on a batch (§17.2), the night's, the next one for day jobs, or how many of them
 * the night's when both wait (issue 2173); null with none. */
export function batchLine(b: Batch | null | undefined, timeZone?: string): string | null {
  if (!b || !b.waiting) return null;
  const flying = b.in_flight
    ? `: ${count(b.in_flight, "batch", "batches")} in flight, the oldest sent ${short(b.sent_at, timeZone)}`
    : ": its round goes out shortly";
  const night = b.waiting - b.day;
  const which = b.day === 0 ? "the night's batch" : night === 0 ? "the next batch" : `a batch, ${grouped(night)} of them for the night's`;
  return `${grouped(b.waiting)} ${b.waiting === 1 ? "job waits" : "jobs wait"} for ${which}${flying}.`;
}

// --------------------------------------------------------------- last night

export interface LastNight {
  readonly heading: string;
  /** The counts and the spend, or "Nothing ran last night.", or the no-budget line. */
  readonly line: string;
  readonly rounds: string | null;
  readonly parked: readonly { readonly key: string; readonly line: string; readonly priority: number | null }[];
  readonly unreached: string | null;
  readonly waiting: string | null;
}

/** "Batches: 3 rounds, 14.5 minutes each at the median; 82% of calls at half price.", or null with no round. */
export function roundsLine(r: Night["batches"] | null | undefined): string | null {
  if (!r || !r.rounds) return null;
  return `Batches: ${count(r.rounds, "round")}`
    + (r.median_minutes === null ? "" : `, ${r.median_minutes} minutes each at the median`)
    + (r.half_price === null ? "" : `; ${Math.round(100 * r.half_price)}% of calls at half price`) + ".";
}

/** Last night as §17.2 keeps it: its window in the heading; blocked and failed only above 0; "Nothing ran last night.";
 * the no-budget line; each parked job's line; the unreached line, still to run while the window is open; "N wait for
 * tonight". */
export function lastNight(n: Night, now: Date, timeZone?: string): LastNight {
  const heading = n.start && n.ends ? `Last night, ${clock(n.start, timeZone)} to ${clock(n.ends, timeZone)}` : "Last night";
  if (n.budget === null) {
    return {
      heading: "Last night",
      line: "No nightly budget is set, so nothing runs overnight."
        + (n.waiting ? ` ${grouped(n.waiting)} overnight ${n.waiting === 1 ? "job waits" : "jobs wait"} for one.` : ""),
      rounds: null, parked: [], unreached: null, waiting: null,
    };
  }
  const t = n.triaged;
  const triaged = t.apply + t.consider + t.skip + t.blocked;
  const any = triaged || n.tailored || n.reviewed || n.parked.length || n.failed || n.spent;
  const split = `${grouped(t.apply)} apply, ${grouped(t.consider)} consider, ${grouped(t.skip)} skip`
    + (t.blocked ? `, ${grouped(t.blocked)} blocked` : "");
  const line = any
    ? `${grouped(triaged)} triaged (${split}), ${grouped(n.tailored)} tailored, ${grouped(n.reviewed)} reviewed, `
      + `${grouped(n.parked.length)} parked` + (n.failed ? `, ${grouped(n.failed)} failed` : "")
      + `; ${money(n.spent)} of ${money(n.budget)}.`
    : "Nothing ran last night.";
  const parked = n.parked.map((j) => ({
    key: String(j.job_id),
    line: [j.kind_title_said, postingWords(j)].filter(Boolean).join(": ") + ", in Needs you"
      + (j.reason_said ? `: ${j.reason_said}` : "."),
    priority: j.by_hand_priority ?? null,
  }));
  const u = n.unreached;
  const left = u.triage + u.tailor + u.review;
  const steps = ([["triage", "to triage"], ["tailor", "to tailor"], ["review", "to review"]] as const)
    .filter(([k]) => u[k]).map(([k, w]) => `${grouped(u[k])} ${w}`).join(", ");
  const ends = n.ends ? Date.parse(n.ends) : Number.NaN;
  const open = Number.isFinite(ends) && now.getTime() < ends;     // still inside the window: what is left, not missed
  const unreached = left
    ? `${count(left, "posting")} ${open ? "still to run in this window" : "the budget or the window didn't reach"}: ${steps}.`
    : null;
  const waiting = n.waiting ? `${grouped(n.waiting)} wait for tonight, from ${clock(n.next_start, timeZone)}.` : null;
  return { heading, line, rounds: roundsLine(n.batches), parked, unreached, waiting };
}

// --------------------------------------------------------------- Spend

/** The backlog in one sentence (the plan's §4.7): how many wait for the model, how many can run now, how many wait for
 * the next budget and when it comes, what reading them all costs at the day's price a posting and how many nights at
 * the night's budget; then the parked, the held and those with no triage job right now. */
export function backlogWords(b: Backlog, budget: Pick<Budget, "per_posting">, nightBudget: number | null,
                             timeZone?: string): string {
  if (b.waiting === 0) {
    return "No posting waits for the model." + extras(b);
  }
  const parts = [`${count(b.waiting, "posting")} ${b.waiting === 1 ? "waits" : "wait"} for the model.`];
  if (b.run_now === null) {
    parts.push("How many can run now is unknown until a triage call made for a job records its cost.");
  } else {
    parts.push(`${grouped(b.run_now)} can run now.`);
    if (b.next_budget) parts.push(`${grouped(b.next_budget)} wait for the next budget, at ${short(b.resets_at, timeZone)}.`);
  }
  if (budget.per_posting !== null) {
    const cost = b.waiting * budget.per_posting;
    const nights = nightBudget ? Math.ceil(cost / nightBudget) : null;
    parts.push(`Reading them all costs about ${money(cost)}` + (nights === null
      ? ", and with no nightly budget no night reads them."
      : `: about ${count(Math.max(1, nights), "night")} at ${money(nightBudget!)}.`));
  }
  return parts.join(" ") + extras(b);
}

function extras(b: Backlog): string {
  const out: string[] = [];
  if (b.parked) out.push(`${grouped(b.parked)} stopped for you`);
  if (b.held) out.push(`${grouped(b.held)} held`);
  if (b.unscheduled) out.push(`${grouped(b.unscheduled)} with no triage job right now (after a failure, a dismiss, or never enqueued)`);
  if (!out.length) return "";
  const said = out.join(", ");
  return ` ${said[0]!.toUpperCase()}${said.slice(1)}.`;
}

/** Today's budget: "$3.27 of $10.00", then the overdraft beside the limit and the calls made. */
export function todayWords(g: Budget): { spent: string; overdraft: string | null; calls: string } {
  return {
    spent: `${money(g.spent)} of ${money(g.ceiling)}`,
    overdraft: g.overdraft > 0 ? `Plus ${money(g.overdraft)} for what you start yourself.` : null,
    calls: `${count(g.calls, "call")} made today.`,
  };
}

/** An application, triage to page, its review with it when he asked for one (§17.2, issue 2066), or why there is none. */
export function applicationWords(c: Pick<Costs, "days" | "application">): string {
  const a = c.application;
  return a.median === null
    ? `No posting was tailored in the last ${c.days} days.`
    : `The median of ${count(a.postings, "posting")} tailored in the last ${c.days} days.`;
}

/** What the question quoted for a step and what the same jobs cost, each a job's average: "$0.32 to $0.52 a job; they
 * cost $0.41", or that no job of the step kept a quote. */
export function quotedWords(step: Pick<CostStep, "quoted">): string {
  const q = step.quoted;
  if (!q || q.jobs === 0) return "No quote kept";
  return `${cents(q.low / q.jobs)} to ${cents(q.high / q.jobs)}; cost ${cents(q.cost / q.jobs)}, over ${count(q.jobs, "job")}`;
}

export interface CostRow {
  readonly key: string;
  readonly label: string;
  readonly postings: string;
  readonly total: string;
  readonly average: string;
  readonly median: string;
  readonly quoted: string;
  /** The step's share of the window's total, 0 to 1, for its bar. */
  readonly share: number;
}

/** The cost table's rows: each step's postings, its total, the average and the median of a posting, and what the
 * question quoted. */
export function costRows(c: Pick<Costs, "steps">): CostRow[] {
  const most = Math.max(0, ...c.steps.map((s) => s.cost));
  return c.steps.map((s) => ({
    key: s.step, label: s.label, postings: grouped(s.postings), total: money(s.cost),
    average: s.postings ? cents(s.cost / s.postings) : "",
    median: cents(s.median), quoted: quotedWords(s), share: most > 0 ? s.cost / most : 0,
  }));
}

export function costTotal(c: Pick<Costs, "steps">): string {
  return money(c.steps.reduce((sum, s) => sum + s.cost, 0));
}

/** Credit left (decision 6): "About $131.60 of your $175 credit is left.", and how many more applications that is at
 * the median; past it, how far. Null while the API sends none. */
export function creditWords(credit: Credit | null, median: number | null): { left: string; more: string | null } | null {
  if (credit === null) return null;
  if (credit.left <= 0) {
    return { left: `Your ${entered(credit.amount)} credit is spent` + (credit.left < 0 ? `, and ${money(-credit.left)} past it.` : "."),
             more: null };
  }
  const more = median !== null && median > 0
    ? `That is about ${count(Math.floor(credit.left / median), "more application")} at the median.`
    : null;
  return { left: `About ${money(credit.left)} of your ${entered(credit.amount)} credit is left.`, more };
}

/** Since when the credit counts, in words: "Entered Nov 1. Every call since counts against it." */
export function creditSince(credit: Credit): string {
  const day = calendarDay(credit.since);
  return `Entered ${day}. Every call since counts against it.`;
}

/** A day's label on the axis and in the table: "Nov 23". */
export function dayLabel(day: string): string {
  return calendarDay(day);
}

/** Spent each day as the chart kit's columns: a column a day in dollars, the day's limit a dashed line, today outlined
 * since it isn't over. */
export function dailySpec(d: Daily): ColumnsSpec {
  const today = d.daily.findIndex((day) => !day.over);
  return {
    form: "columns", title: "Spent each day", unit: "$", heading: "Day",
    cats: d.daily.map((day) => dayLabel(day.day)),
    series: [{ name: "Spent", values: d.daily.map((day) => day.spent) }],
    ...(today >= 0 ? { hollow: { index: today, note: "So far: today isn't over" } } : {}),
    limit: { value: d.ceiling, note: "The day's limit" },
  };
}

export function dailySub(d: Pick<Daily, "days" | "ceiling">): string {
  return `Dollars a day, the last ${d.days} days. The dashed line is the day's limit, ${money(d.ceiling)}. `
    + "Today is outlined: it isn't over.";
}

// --------------------------------------------------------------- Last finished

export interface Finished {
  readonly key: string;
  readonly when: string;
  readonly whenFull: string;
  readonly what: string;
  readonly posting: string;
  readonly took: string;
  readonly priority: number | null;
}

/** A finished job's row: its time, short with the full time on hover; its kind and state, the verdict only when there
 * is one; its posting; how long it took. */
export function finished(j: RecentJob, timeZone?: string): Finished {
  return {
    key: String(j.id),
    when: short(j.finished_at, timeZone),
    whenFull: full(j.finished_at, timeZone),
    what: `${j.kind_title_said} ${j.state.replaceAll("_", " ")}${j.verdict ? ` (${verdictWord(j.verdict)})` : ""}`,
    posting: postingWords(j),
    took: took(j.seconds),
    priority: j.by_hand_priority ?? null,
  };
}
