// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md). The
// routes that spend, each by the action that asks for it (the plan's §4.9): every write route whose body takes the
// quote shown, `quoted` (issue 410), with the kind whose estimate it quotes. This file and the Ask are the only places
// under ui/src/ that name these routes, so a paid call can only be sent through the Ask
// (tests/ui/test_paid_calls_463.py, the plan's §12.6). Below the table, the Ask's words, with no React: the range for
// the whole job, every pass counted, how many past jobs it comes from, about how long it takes, and the day's spend.
// Last, a pile's question (issue 484): GET /api/triage-all, free, read here because its path is the paid route's, and
// a pile's price, the triage's range times the postings that go to the model; and Tailor selected's (issue 2079), GET
// /api/tailor-all, the same way. The two prices (issue 2079): half price in a batch while policy.day_batch is on, for a
// kind the batch takes, and the full price for Now.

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
  /** false for a route whose body takes no `quoted`: the range is shown and never sent (POST /api/triage-all, POST /api/tailor-all, and
   * Send to the model's POST /api/postings/{posting_id}/override, issue 479). */
  readonly quotes?: false;
  /** false for a route whose body takes no `now` (issue 2077): with half price on its one button is the batch's price. */
  readonly now?: false;
}

/** Every route that spends, by the action that asks for it. */
export const PAID = {
  triage: { method: "post", path: "/api/postings/{posting_id}/triage", kind: "triage_posting" },
  "triage-all": { method: "post", path: "/api/triage-all", kind: "triage_posting", quotes: false },
  unarchive: { method: "post", path: "/api/postings/{posting_id}/unarchive", kind: "triage_posting", now: false },
  override: { method: "post", path: "/api/postings/{posting_id}/override", kind: "triage_posting", quotes: false, now: false },
  add: { method: "post", path: "/api/ingest", kind: "triage_posting" },
  tailor: { method: "post", path: "/api/tailor", kind: "tailor_resume" },
  "tailor-all": { method: "post", path: "/api/tailor-all", kind: "tailor_resume", quotes: false },
  "tailor-anyway": { method: "post", path: "/api/postings/{posting_id}/tailor-anyway", kind: "tailor_resume" },
  review: { method: "post", path: "/api/review", kind: "review_resume" },
  revise: { method: "post", path: "/api/revise", kind: "revise_resume" },
  fill: { method: "post", path: "/api/applications/{application_id}/fill", kind: "fill_application", now: false },
  draft: { method: "post", path: "/api/applications/{application_id}/form/draft", kind: "tailor_answer" },
  redraft: { method: "post", path: "/api/applications/{application_id}/form/redraft", kind: "tailor_answer" },
  // The pasted questions drafted, and the user's own questions added and drafted: each a draft's call that takes no quote
  // (issue 473), so the range is shown and never sent, as Triage all's.
  paste: { method: "post", path: "/api/applications/{application_id}/form/paste", kind: "tailor_answer", quotes: false },
  "add-own": { method: "post", path: "/api/applications/{application_id}/form/add", kind: "tailor_answer", quotes: false },
  "send-to-model": { method: "post", path: "/api/jobs/{job_id}/answer", kind: null, now: false },
  // A waiting job sent on at the full price (issue 2079): it quotes its job's kind and takes no body.
  now: { method: "post", path: "/api/jobs/{job_id}/now", kind: null, quotes: false, now: false },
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
  /** What today's budget holds at this price, after the sentence (Tailor selected's, issue 2079). */
  readonly note?: string;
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

// --------------------------------------------------------------- the two prices (issue 2079)

/** At half price, in a batch, or at the full price, at once. */
export type Price = "half" | "full";

/** Whether policy.day_batch is on, from GET /api/settings: a day job's calls then wait for a batch at half price. */
export function halfPriceOn(settings: Reply<"/api/settings"> | undefined): boolean {
  const rows = (settings?.groups ?? []).flatMap((g) => g.rows as readonly { knob?: string; value?: unknown }[]);
  return rows.some((r) => r.knob === "day_batch" && r.value === true);
}

/** A kind's estimate at one of the two prices, its time the usual minutes of the jobs that went that way; the half's of
 * a kind the batch never takes is undefined. */
export function atPrice(estimate: Estimate, price: Price): Estimate | undefined {
  const at = price === "half" ? estimate.half : estimate;
  if (at === null) return undefined;
  return { ...estimate, cost: at.cost, low: at.low, high: at.high, seconds: at.minutes === null ? null : at.minutes * 60 };
}

/** What a button says when there are two prices: "$0.11 to $0.14, about 15 minutes". `many` for several jobs: "each"
 * when the figure is one job's, "total" when it is all of theirs; a job sent now takes its own time either way. */
export function buttonPrice(quote: Quote, seconds: number | null, price: Price, many?: "each" | "total"): string {
  const time = durationWords(seconds)?.replace(/\.$/, "").replace(/^About/, "about");
  const figure = quote.figure.replace(/^(Under|About)/, (w) => w.toLowerCase());
  return [figure && many === "each" ? `${figure} each` : figure,
          time && many !== undefined && price === "full" ? `${time} each` : time].filter(Boolean).join(", ");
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

// --------------------------------------------------------------- Tailor selected (issue 2079)

/** What tailoring the ticked postings would queue, before anything is spent: GET /api/tailor-all. */
export type TailorForecast = Reply<"/api/tailor-all">;

/** Tailor selected's question, free; it lives beside PAID as a pile's does. */
export function tailorAllQuestion(ids: readonly number[]): Promise<TailorForecast> {
  return get(PAID["tailor-all"].path, { query: { posting_ids: ids.join(",") } });
}

/** The whole list's price, as the API gives it, and what today's budget holds of it. Its route keeps no quote. */
export function tailorAllQuote(forecast: TailorForecast, price: Price): Quote {
  const { low, high, said } = forecast[price];
  if (low === null || high === null) return { figure: "", line: "No cost yet: none has run.", quoted: null, note: said };
  return { figure: priceWords(low, high), line: forecast.postings === 1 ? "The whole job, every pass counted."
    : `All ${forecast.postings} pages, every pass counted.`, quoted: null, note: said };
}

/** The most postings GET and POST /api/tailor-all take at once (`api.TAILOR_MANY`). */
export const TAILOR_MANY = 50;

/** What Tailor selected says past that, in place of asking. */
export function tooManyWords(ticked: number): string {
  return `You ticked ${ticked} postings. Tailor at most ${TAILOR_MANY} at once.`;
}

/** The most companies a refusal names before "and 7 more". */
const NAMED = 5;

/** The postings left out or refused, a sentence a reason, by company: "Quillon, Vantage: This posting is archived." */
export function leftOutWords(left: readonly { company: string | null; title: string | null; said: string }[]): string[] {
  const why = new Map<string, string[]>();
  for (const { company, title, said } of left) why.set(said, [...(why.get(said) ?? []), company ?? title ?? "A posting"]);
  return [...why].map(([said, names]) => {
    const more = names.length - NAMED;
    return `${names.slice(0, NAMED).join(", ")}${more > 0 ? ` and ${more} more` : ""}: ${said}`;
  });
}

/** Tailor selected's toast: how many were queued, then each one left out, as the question or the reply refused it. */
export function tailoredWords(queued: number, left: Parameters<typeof leftOutWords>[0]): string {
  const head = queued ? `Queued ${queued} ${queued === 1 ? "tailor" : "tailors"}.` : "";
  const out = left.length ? `${left.length} ${left.length === 1 ? "posting" : "postings"} not tailored.` : "";
  return [head, out, ...leftOutWords(left)].filter(Boolean).join(" ") || "Nothing was tailored.";
}

// --------------------------------------------------------------- two paid routes sent with no question (issue 476)

/** Add for Tonight: `POST /api/ingest` with `when: "tonight"` and never `confirm`. It is the night's budget, which the user
 * set, that pays, and later; an add that would start a paid triage now (a posting the poller found) is refused by the
 * API itself with its 409 that asks first (`api.ask_before_triage`), which Add then asks through the Ask. So a Tonight
 * add never asks (the plan's §17.2), and nothing paid runs unasked. */
export function addForTonight(body: object): Promise<unknown> {
  const sent = { ...body, when: "tonight" } as Record<string, unknown>;
  delete sent.confirm;
  return send("post", PAID.add.path, { body: sent as never });
}

/** Unarchive of a posting that comes back with no triage: one the user added, or one that stays expired (§5's bring-back).
 * The caller asks through the Ask for any other (`unarchive`, which triages it again). */
export function bringBackFree(postingId: number): Promise<unknown> {
  return send("post", PAID.unarchive.path, { path: { posting_id: postingId }, body: {} });
}
