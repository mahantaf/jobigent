// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md). The
// routes that spend, each by the action that asks for it (the plan's §4.9): every write route whose body takes the
// quote shown, `quoted` (issue 410), with the kind whose estimate it quotes. This file and the Ask are the only places
// under ui/src/ that name these routes, so a paid call can only be sent through the Ask
// (tests/ui/test_paid_calls_463.py, the plan's §12.6). Below the table, the Ask's words, with no React: the range for
// the whole job, every pass counted, how many past jobs it comes from, about how long it takes, and the day's spend.
// Last, a pile's question (issue 484): GET /api/triage-all, free, read here because its path is the paid route's, and
// a pile's price, the triage's range times the postings that go to the model.

import { get, send, type Reply } from "../api/client";
import type { components, paths } from "../api/schema";
import { money } from "../frame/words";

type Schemas = components["schemas"];

/** A kind with an estimate of its own in GET /api/estimates. */
export type PaidKind = Exclude<keyof Schemas["Estimates"], "cost" | "thinking_share">;
export type Estimate = Schemas["Estimate"];
export type QuoteIn = Schemas["QuoteIn"];
export type Budget = Schemas["Budget"];

export interface PaidRoute {
  readonly method: "post";
  readonly path: string;
  /** Whose estimate it quotes; null where the job it sends again decides, and the caller names it. */
  readonly kind: PaidKind | null;
  /** false for a route whose body takes no `quoted`: the range is shown and never sent (POST /api/triage-all, and
   * Send to the model's POST /api/postings/{posting_id}/override, issue 479). */
  readonly quotes?: false;
}

/** Every route that spends, by the action that asks for it. */
export const PAID = {
  triage: { method: "post", path: "/api/postings/{posting_id}/triage", kind: "triage_posting" },
  "triage-all": { method: "post", path: "/api/triage-all", kind: "triage_posting", quotes: false },
  unarchive: { method: "post", path: "/api/postings/{posting_id}/unarchive", kind: "triage_posting" },
  override: { method: "post", path: "/api/postings/{posting_id}/override", kind: "triage_posting", quotes: false },
  add: { method: "post", path: "/api/ingest", kind: "triage_posting" },
  tailor: { method: "post", path: "/api/tailor", kind: "tailor_resume" },
  "tailor-anyway": { method: "post", path: "/api/postings/{posting_id}/tailor-anyway", kind: "tailor_resume" },
  review: { method: "post", path: "/api/review", kind: "review_resume" },
  revise: { method: "post", path: "/api/revise", kind: "revise_resume" },
  fill: { method: "post", path: "/api/applications/{application_id}/fill", kind: "fill_application" },
  draft: { method: "post", path: "/api/applications/{application_id}/form/draft", kind: "tailor_answer" },
  redraft: { method: "post", path: "/api/applications/{application_id}/form/redraft", kind: "tailor_answer" },
  // The pasted questions drafted, and his own questions added and drafted: each a draft's call that takes no quote
  // (issue 473), so the range is shown and never sent, as Triage all's.
  paste: { method: "post", path: "/api/applications/{application_id}/form/paste", kind: "tailor_answer", quotes: false },
  "add-own": { method: "post", path: "/api/applications/{application_id}/form/add", kind: "tailor_answer", quotes: false },
  "send-to-model": { method: "post", path: "/api/jobs/{job_id}/answer", kind: null },
} as const satisfies Record<string, PaidRoute>;

export type PaidAction = keyof typeof PAID;

/** The action a button's method and address are, with its path's ids, for the Ask to send (issue 2075); null when they are
 * none of PAID's. */
export function paidRoute(method: string, path: string):
  { readonly paid: PaidAction; readonly values: Record<string, number> } | null {
  for (const [name, route] of Object.entries(PAID)) {
    if (route.method !== method.toLowerCase()) continue;
    const ids: string[] = [];
    const pattern = route.path.replace(/\{([a-z_]+)\}/g, (_, id: string) => (ids.push(id), "(\\d+)"));
    const match = new RegExp(`^${pattern}$`).exec(path);
    if (match !== null) {
      return { paid: name as PaidAction, values: Object.fromEntries(ids.map((id, i) => [id, Number(match[i + 1])])) };
    }
  }
  return null;
}

/** Fewer past jobs than this and the quote says how many it comes from instead of "the middle half". */
export const FEW = 4;

/** What the Ask shows for its price: the figure, the sentence under it, and the quote it sends, or null. */
export interface Quote {
  /** "$0.22 to $0.27", "$0.24", "Under a cent", "About $0.24", "Free", or "" while nothing is known. */
  readonly figure: string;
  readonly line: string;
  readonly quoted: QuoteIn | null;
}

/** About how long the job takes: "About 40 seconds.", "About 1 minute.", "About 3 minutes."; null when unknown. */
export function durationWords(seconds: number | null): string | null {
  if (seconds === null || !Number.isFinite(seconds) || seconds <= 0) return null;
  if (seconds < 60) return `About ${Math.max(1, Math.round(seconds))} ${Math.round(seconds) === 1 ? "second" : "seconds"}.`;
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `About ${minutes} ${minutes === 1 ? "minute" : "minutes"}.`;
}

/** Where the range comes from: the middle half of the last n jobs, or with fewer than four, how many there are. */
export function fromWords(estimate: Estimate): string {
  const n = estimate.n;
  if (n >= FEW) return `the middle half of your last ${n} ${estimate.nouns_said}`;
  if (n === 1) return `your only ${estimate.noun_said} so far`;
  return `your ${n} ${estimate.nouns_said} so far`;
}

/** Below this, a bound of a price says "Under a cent", never "$0.00" (the plan's §17.2, the estimate's forms). */
export const CENT = 0.005;

/** A bound of the Ask's price: "$0.24", or "Under a cent" below half a cent. */
export function boundWords(dollars: number): string {
  return dollars < CENT ? "Under a cent" : money(dollars);
}

/** A price from low to high: "$0.22 to $0.27", one figure when both bounds read alike ("$0.24", "Under a cent"), and
 * "Under a cent to $0.02" when only the low one is under a cent. */
export function priceWords(low: number, high: number): string {
  const a = boundWords(low), b = boundWords(high);
  return a === b ? a : `${a} to ${b}`;
}

/** The price the Ask shows for a kind's estimate (the plan's §4.9). A range, low to high, for the whole job with every
 * pass counted, sent with the request as `quoted`; one figure when low and high are the same. With none run, "No cost
 * yet: none has run." and no quote; the API sends no range only then (issue 410). Before the estimate lands, nothing:
 * no number is shown before it is known. */
export function quoteOf(estimate: Estimate | undefined): Quote {
  if (estimate === undefined) return { figure: "", line: "", quoted: null };
  const time = durationWords(estimate.seconds);
  const { low, high } = estimate;
  if (estimate.n === 0 || low === null || high === null) {
    return { figure: "", line: "No cost yet: none has run.", quoted: null };
  }
  const figure = priceWords(low, high);
  const line = `The whole job, every pass counted: ${fromWords(estimate)}.${time ? ` ${time}` : ""}`;
  return { figure, line, quoted: { low, high } };
}

/** A free run: "Free", and why. */
export function freeQuote(why: string): Quote {
  return { figure: "Free", line: why, quoted: null };
}

/** "Today so far: $3.18 of $10.00."; null before the day's spend is known. */
export function todayWords(budget: Pick<Budget, "spent" | "ceiling"> | undefined): string | null {
  return budget === undefined ? null : `Today so far: ${money(budget.spent)} of ${money(budget.ceiling)}.`;
}

/** The body a paid request sends: what the caller gave and, when the Ask showed a range, that range as `quoted`. */
export function withQuote<B extends object>(body: B | undefined, quoted: QuoteIn | null): B & { quoted?: QuoteIn } {
  return quoted === null ? { ...(body ?? ({} as B)) } : { ...(body ?? ({} as B)), quoted };
}

// --------------------------------------------------------------- a pile (issue 484)

/** What a pile or Triage all would queue, before anything is spent: GET /api/triage-all's forecast. */
export type PileForecast = Reply<"/api/triage-all">;

/** What GET /api/triage-all takes: a pile's kind and group, or the list's filters. */
type PileQuery = NonNullable<paths["/api/triage-all"]["get"]["parameters"]["query"]>;

/** The pile's question, as `kind`, `group` and `added_by` name it (none of them: every posting not read yet), or
 * Postings' Triage all's, over the list's filters (issue 798). The read is free; it is the only GET of the paid route,
 * so it lives beside PAID. */
export function pileQuestion(query: { kind?: string; group?: string; added_by?: string } | PileQuery): Promise<PileForecast> {
  return get(PAID["triage-all"].path, { query: query as never });
}

/** A pile's price: the triage's range times the postings that go to the model, "$0.60 to $0.84", and the range a
 * posting under it. Its route keeps no quote (`POST /api/triage-all` takes none), so nothing is sent with it. */
export function pileQuote(estimate: Estimate | undefined, model: number): Quote {
  if (estimate === undefined) return { figure: "", line: "", quoted: null };
  const go = `${model.toLocaleString("en-US")} ${model === 1 ? "goes" : "go"} to the model`;
  const { low, high } = estimate;
  if (estimate.n === 0 || low === null || high === null) return { figure: "", line: `${go}. No cost yet: none has run.`, quoted: null };
  const each = priceWords(low, high).replace(/^Under/, "under");
  return { figure: priceWords(low * model, high * model), line: `${go}, at ${each} each: ${fromWords(estimate)}.`,
           quoted: null };
}

// --------------------------------------------------------------- two paid routes sent with no question (issue 476)

/** Add for Tonight: `POST /api/ingest` with `when: "tonight"` and never `confirm`. It is the night's budget, which he
 * set, that pays, and later; an add that would start a paid triage now (a posting the poller found) is refused by the
 * API itself with its 409 that asks first (`api.ask_before_triage`), which Add then asks through the Ask. So a Tonight
 * add never asks (the plan's §17.2), and nothing paid runs unasked. */
export function addForTonight(body: object): Promise<unknown> {
  const sent = { ...body, when: "tonight" } as Record<string, unknown>;
  delete sent.confirm;
  return send("post", PAID.add.path, { body: sent as never });
}

/** Unarchive of a posting that comes back with no triage: one he added, or one that stays expired (§5's bring-back).
 * The caller asks through the Ask for any other (`unarchive`, which triages it again). */
export function bringBackFree(postingId: number): Promise<unknown> {
  return send("post", PAID.unarchive.path, { path: { posting_id: postingId }, body: {} });
}
