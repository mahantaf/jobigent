// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards and Watch's buttons;
// docs/console/tonight.md). The cards' rules as plain functions, no React (the plan's §4.1 and §17.2): what happened and
// what it cost; how often a second run worked; what each of `next.actions` does when clicked (a page opens, Add opens
// through its address, a paid route asks first through the Ask, Dismiss asks first, the answers card's Answer opens
// its questions in the card, any other route is sent) and the toast its answer says; and each button's kind. Nothing here shows a code, an id or a job's kind: every word comes
// from the API's `*_said` and `next`, or from this file.

import type { PaidAction, PaidKind } from "../../kit/paid";
import { type Action, type Need, money } from "./model";

export type RouteAction = Extract<Action, { method: string }>;
export type PageAction = Extract<Action, { page: string }>;

export function isPage(action: Action): action is PageAction {
  return "page" in action;
}

// --------------------------------------------------------------- what happened

/** What it cost, after what happened: "It cost $0.19.", "It cost under a cent.", "It cost nothing." */
export function costWords(cost: number): string {
  if (!(cost > 0)) return "It cost nothing.";
  if (cost < 0.005) return "It cost under a cent.";
  return `It cost ${money(cost)}.`;
}

/** A kind's noun in the plural: "tailors", "company searches", "form questions". */
function plural(noun: string): string {
  if (/(?:s|x|ch|sh)$/.test(noun)) return noun.endsWith("s") ? noun : `${noun}es`;
  return `${noun}s`;
}

/** How often a second run worked, when the API gives it: "Of your last 4 tailors that stopped this way, 3 passed on
 * the next run."; one run, "The one tailor that stopped this way passed on the next run."; none, null. */
export function retriedWords(need: Pick<Need, "kind_said" | "next">): string | null {
  const retried = need.next.retried;
  if (retried === null || retried.of < 1) return null;
  const noun = need.kind_said ?? "run";
  if (retried.of === 1) {
    return `The one ${noun} that stopped this way ${retried.passed ? "passed" : "didn't pass"} on the next run.`;
  }
  return `Of your last ${retried.of} ${plural(noun)} that stopped this way, ${retried.passed} passed on the next run.`;
}

/** A revised page's count of changes, beside its title: "with 3 changes"; null for any other card, or before the API
 * sends the count. */
export function changesWords(need: Pick<Need, "stop" | "changes">): string | null {
  if (need.stop !== "revised_page" || typeof need.changes !== "number") return null;
  return `with ${need.changes} ${need.changes === 1 ? "change" : "changes"}`;
}

// --------------------------------------------------------------- what a button does

/** What every Dismiss asks first (§17.2), and what it says once done. */
export const DISMISS_TITLE = "Dismiss this?";
export const DISMISS_LINE = "It leaves Needs you and never runs again.";
export const DISMISSED = "Dismissed.";
/** What Run again says, naming no job (§17.2). */
export const QUEUED_AGAIN = "Queued again.";
/** What a paid button says when no question of the Ask fits it: nothing is sent. */
export const NOT_BUILT = "This button isn't connected yet.";

/** What a button does when clicked. */
export type Plan =
  | { readonly does: "open"; readonly to: string }
  | { readonly does: "add"; readonly to: string }
  | { readonly does: "ask"; readonly paid: PaidAction; readonly kind?: PaidKind; readonly values?: Record<string, number>;
      readonly body?: object; readonly title: string; readonly go: string; readonly done: string }
  | { readonly does: "dismiss"; readonly action: RouteAction; readonly done: string }
  | { readonly does: "send"; readonly action: RouteAction; readonly done: string; readonly leaves: boolean }
  | { readonly does: "toast"; readonly said: string }
  /** The answers card's Answer: the questions open in the card (the plan's E9, issue 473). */
  | { readonly does: "answer" };

function last(path: string): string {
  return path.split("?")[0]!.split("/").filter(Boolean).pop() ?? "";
}

function bodyOf(action: RouteAction): Record<string, unknown> {
  return action.body !== null && typeof action.body === "object" ? action.body as Record<string, unknown> : {};
}

/** Add opened through its address (issue 476, R1): `?add=posting&url=...` with the link in it, `?add=company&name=...`
 * with the company's name, and its link when the action carries one. */
export function addAddress(action: RouteAction): string | null {
  const body = bodyOf(action);
  const tail = last(action.path);
  const params = new URLSearchParams();
  if (tail === "ingest") {
    params.set("add", "posting");
    if (typeof body.url === "string") params.set("url", body.url);
    return `?${params}`;
  }
  if (tail === "companies") {
    params.set("add", "company");
    if (typeof body.url === "string") params.set("url", body.url);
    if (typeof body.name === "string") params.set("name", body.name);
    return `?${params}`;
  }
  return null;
}

/** A route's own toast once the API took it: the classic console's words for each (§17.2). */
function doneWords(action: RouteAction): string {
  const tail = last(action.path);
  if (tail === "submitted") return bodyOf(action).sent === false ? "Kept as filled, not submitted." : "Recorded as sent.";
  if (tail === "accept") return "Accepted: the page landed.";
  if (tail === "use-revised") return "The revised page landed.";
  if (tail === "keep-current") return "The current page stays.";
  if (tail === "answer") return QUEUED_AGAIN;
  if (tail === "dismiss") return DISMISSED;
  if (tail === "cancel") return "Cancelled.";
  if (tail === "clear") return "The note is cleared.";
  return "Done.";
}

/** The Ask's question for a paid action of a card: the job it runs again, and for whom. */
function askFor(action: RouteAction, need: Need | null): Plan {
  const kind = action.kind as PaidKind | null;
  const whom = need?.company ? ` for ${need.company}` : "";
  const body = bodyOf(action);
  if (kind === "tailor_resume" && typeof body.posting_id === "number" && last(action.path) === "tailor") {
    return { does: "ask", paid: "tailor", body, title: `Tailor a new page${whom}?`, go: "Tailor", done: QUEUED_AGAIN };
  }
  if (kind === "review_resume" && last(action.path) === "review") {
    return { does: "ask", paid: "review", body, title: `Review the page${whom}?`, go: "Review", done: "Queued." };
  }
  if (last(action.path) === "answer" && need?.job_id != null && kind !== null) {
    const noun = need.kind_said ?? "job";
    return { does: "ask", paid: "send-to-model", kind, values: { job_id: need.job_id }, body,
             title: `Run the ${noun} again${whom}?`, go: action.label, done: QUEUED_AGAIN };
  }
  return { does: "toast", said: NOT_BUILT };
}

/** What a button of a card (`need`) or an alarm (`need` null) does. */
export function planOf(action: Action, need: Need | null): Plan {
  if (isPage(action)) return { does: "open", to: action.page.replace(/^#/, "") };
  const add = addAddress(action);
  if (add !== null) return { does: "add", to: add };
  if (need?.stop === "answers" && last(action.path) === "answer" && need.job_id != null) return { does: "answer" };
  if (action.paid) return askFor(action, need);
  if (last(action.path) === "dismiss") return { does: "dismiss", action, done: DISMISSED };
  return { does: "send", action, done: doneWords(action), leaves: need !== null };
}

// --------------------------------------------------------------- each button's kind

export type ButtonKind = "filled" | "tonal" | "outlined" | "quiet";

/** A card's buttons in their order, the way out first: the first the page's filled button when it holds it, else
 * tonal; a paid one outlined unless filled; Dismiss quiet; the rest outlined. */
export function kindOf(action: Action, index: number, filled: boolean): ButtonKind {
  const paid = !isPage(action) && action.paid;
  if (index === 0) return filled ? "filled" : paid ? "outlined" : "tonal";
  if (paid) return "outlined";
  if (!isPage(action) && last(action.path) === "dismiss") return "quiet";
  return "outlined";
}

/** A button's words: its label, and on an alarm with several buttons of one label, the company each adds. */
export function labelOf(action: Action, all: readonly Action[]): string {
  if (isPage(action)) return action.label;
  const same = all.filter((a) => a.label === action.label).length;
  const name = bodyOf(action).name;
  return same > 1 && typeof name === "string" ? `${action.label}: ${name}` : action.label;
}
