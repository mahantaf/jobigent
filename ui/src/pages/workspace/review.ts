// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; docs/console/workspace.md). The
// Review tab's rules as plain functions, no React (the plan's E5, §4.3, §17.3, §8). The read types a review as open
// (§6: `scorecard` and `stored` are open parts), so each engine's Scorecard is narrowed here by its own code: every
// row is the API's words (verify/scorecard.py's `card`), read only when it has the shape that row needs, and an engine
// draws only the rows it records: v1 its factors, penalties and gut call; v2 its factors, penalties, gates, split
// votes, flags, what it reports with no points, and that it was made under earlier rules; typed neither factors nor
// penalties, which it doesn't score, but the summary copies it charges. Every engine draws the requirements and
// where the page proves each, the screening filters, the top fixes, Gaps, the checks in code, the title, level and
// rescored lines. A fix already true of the page is never listed, and a fix that lowers the score is never a top
// fix: it is Revise's, under "Other changes you can make". A projected score says "projected" wherever it shows.

import type { components } from "../../api/schema";
import { requirementText, unescaped } from "../../kit/plain";
import type { Read } from "./model";

type Schemas = components["schemas"];
export type FixRow = Schemas["FixRow"];
export type Engine = Schemas["WorkspaceReview"]["engine"];

// --------------------------------------------------------------- narrowing an open part

type Open = Record<string, unknown>;

function isOpen(x: unknown): x is Open {
  return typeof x === "object" && x !== null && !Array.isArray(x);
}

function text(x: unknown): string | null {
  return typeof x === "string" && x.trim() !== "" ? x : null;
}

function texts(x: unknown): string[] {
  return Array.isArray(x) ? x.filter((t): t is string => typeof t === "string" && t.trim() !== "") : [];
}

function num(x: unknown): number | null {
  return typeof x === "number" && Number.isFinite(x) ? x : null;
}

/** A row's why, as Python builds it (`scorecard.detail`): lines, then a table, then a note. */
export interface Detail {
  readonly lines: string[];
  readonly cols: [string, string][];
  readonly rows: Record<string, string>[];
  readonly note: string | null;
}

function detailOf(x: unknown): Detail | null {
  if (!isOpen(x)) return null;
  const cols = Array.isArray(x.cols)
    ? x.cols.filter((c): c is [string, string] => Array.isArray(c) && c.length === 2 && c.every((s) => typeof s === "string"))
    : [];
  const rows = Array.isArray(x.rows)
    ? x.rows.filter(isOpen).map((r) => Object.fromEntries(cols.map(([k]) => [k, typeof r[k] === "string" ? r[k] : ""])))
    : [];
  const out = { lines: texts(x.lines), cols, rows, note: text(x.note) };
  return out.lines.length || out.rows.length || out.note ? out : null;
}

export interface Factor {
  readonly factor: string;
  readonly points: string;
  readonly detail: Detail | null;
}

export interface Requirement {
  readonly requirement: string;
  /** Where the page proves it, in words: "a bullet", "summary or skills only", "missing". */
  readonly where: string;
  /** The page's own words that prove it, quoted, or "". */
  readonly evidence: string;
}

export interface Screen {
  readonly requirement: string;
  readonly met: string;
  readonly detail: string;
}

export interface CardFix {
  readonly do: string;
  readonly where: string;
  readonly bullet: string;
  readonly full: { label: string; text: string }[];
  readonly why: string;
  readonly effect: string;
  /** The bullet a drop or a swap takes out, by its bank ID, as the stored review names it; null when it names none, and for
   * any other fix. */
  readonly drops: string | null;
}

function requirements(x: unknown): Requirement[] {
  return Array.isArray(x) ? x.filter(isOpen).flatMap((q) => {
    const requirement = text(q.requirement);
    return requirement ? [{ requirement: requirementText(requirement), where: text(q.where) ?? "", evidence: text(q.evidence) ?? "" }] : [];
  }) : [];
}

function fullOf(x: unknown): { label: string; text: string }[] {
  return Array.isArray(x) ? x.filter(isOpen).flatMap((f) => {
    const t = text(f.text);
    return t ? [{ label: typeof f.label === "string" ? f.label : "", text: t }] : [];
  }) : [];
}

/** The Scorecard every engine shares. */
interface Shared {
  readonly score: number | null;
  readonly verdict: string | null;
  readonly borderline: string | null;
  readonly unscored: string | null;
  /** Why a page over the send line still reads revise, in Python's words (issue 1003); null on any other page. */
  readonly held: string | null;
  readonly mustHaves: string[];
  readonly heading: string;
  readonly required: Requirement[];
  readonly preferred: Requirement[];
  readonly screeningNote: string | null;
  readonly screening: Screen[];
  readonly fixes: CardFix[];
  readonly gaps: string[];
  readonly checks: string | null;
  readonly checksDetail: Detail | null;
  readonly title: string | null;
  readonly level: string | null;
  readonly rescored: string | null;
  readonly parkedOn: string | null;
  readonly rollback: string | null;
  /** A revised page's projection beside its own review's score: "Projected before the revise: 84. ..." */
  readonly projected: string | null;
  readonly ruledTwo: string[];
  /** The repeats dropped for a credential line, in words, read from the review as stored: the card has no row for them. */
  readonly credentialPairs: string[];
}

/** What a v1 and a v2 review score by: their factors and penalties. */
interface Factored {
  readonly factors: Factor[];
  readonly penalties: string | null;
  readonly penaltyDetail: Detail | null;
}

export type Card =
  | (Shared & Factored & { readonly engine: "v1"; readonly gut: string | null })
  | (Shared & Factored & {
    readonly engine: "v2";
    /** "of 90": the most a v2 page can score, the title being a screen. */
    readonly most: number | null;
    readonly gates: string[];
    readonly uncertain: string | null;
    readonly flags: string[];
    readonly reported: string[];
    readonly earlierRules: boolean;
  })
  | (Shared & { readonly engine: "typed"; readonly summaryCopy: string | null });

/** The reply a stored review's card was built from, as review_score.scored_reply reads it: `corrected`, else `reply`. */
function replyOf(stored: Open): Open {
  for (const r of [stored.corrected, stored.reply]) if (isOpen(r) && Object.keys(r).length > 0) return r;
  return {};
}

const QUOTES = /\.{2,}|…|["'`‘’“”]/g;

/** A target's or a bullet's words, as agents/review.py's `words` compares them. */
function targetWords(t: string): string[] {
  return t.replace(QUOTES, " ").toLowerCase().match(/[\p{L}\p{N}_%+.-]+/gu) ?? [];
}

const starts = (long: readonly string[], short: readonly string[]) => short.length > 0 && short.every((w, i) => long[i] === w);

/** The bank ID of the bullet a stored drop or swap takes out: its own `target_id`, or its target read against the bullets the
 * review read, a bank ID, a review key ("B7") or the words one bullet alone starts with; null when none or several. */
function dropped(fix: Open, reply: Open, stored: Open): string | null {
  const own = text(fix.target_id);
  if (own !== null) return own;
  const target = (text(fix.target) ?? "").trim();
  const rows = (Array.isArray(reply.bullets) ? reply.bullets.filter(isOpen) : [])
    .map((b) => ({ key: text(b.id), id: text(b.bullet_id), start: text(b.start) ?? "" }));
  const head = /^\s*([\w-]+)/.exec(target.replace(QUOTES, " "))?.[1];
  if (head !== undefined && rows.some((b) => b.id === head)) return head;
  const keyed = rows.find((b) => b.key === target);
  if (keyed !== undefined) return keyed.id;
  const wanted = targetWords(target);
  const view = isOpen(stored.view) && Array.isArray(stored.view.bullets) ? stored.view.bullets.filter(isOpen) : [];
  const whole = new Map(view.map((b) => [text(b.key), text(b.text)]));
  const named = rows.filter((b) => {
    const full = whole.get(b.key);
    if (full) return starts(targetWords(full), wanted);
    const start = targetWords(b.start);                // only its first words are kept: as far as both go
    return start.length <= wanted.length ? starts(wanted, start) : starts(start, wanted);
  });
  return named.length === 1 ? named[0]!.id : null;
}

/** Each of the card's fixes as stored, in the card's order (scorecard.card: by rank, the gaps left out), to the bank ID
 * its drop or swap takes out; empty when the two don't line up, so nothing is read off the wrong fix. */
function dropsOf(stored: Open, rows: number): (string | null)[] {
  const reply = replyOf(stored);
  const fixes = (Array.isArray(reply.fixes) ? reply.fixes.filter(isOpen) : [])
    .sort((a, b) => (num(a.rank) ?? 0) - (num(b.rank) ?? 0)).filter((f) => f.action !== "gap");
  if (fixes.length !== rows) return [];
  return fixes.map((f) => (f.action === "drop" || f.action === "swap" ? dropped(f, reply, stored) : null));
}

/** verify/plain.py's `opening`: a bullet's first words, with "..." when there are more. */
function opening(t: string, n = 5): string {
  const all = t.split(/\s+/).filter(Boolean);
  return all.slice(0, n).join(" ") + (all.length > n ? "..." : "");
}

/** Why a repeat with a credential line isn't counted: what review_typed.DROPPED["credential"] says, less the setting it
 * names, as the ruled pairs' row says theirs, and in words of its own: the public export publishes this line, and
 * Python's words hold seven in a row of a config/ file (issue 1563). */
export const CREDENTIAL = "a credential line names credentials and has no result, so it repeats none";

function credentialPairs(stored: Open): string[] {
  const pairs = isOpen(stored.computed) ? stored.computed.credential_pairs : null;
  return Array.isArray(pairs) ? pairs.filter(isOpen).flatMap((p) => {
    const [a, b] = texts(p.texts);
    return a !== undefined && b !== undefined
      ? [`'${opening(a)}' and '${opening(b)}' were listed as repeating one achievement, not counted: ${CREDENTIAL}.`] : [];
  }) : [];
}

function shared(c: Open, stored: Open): Shared {
  const drops = dropsOf(stored, Array.isArray(c.fixes) ? c.fixes.length : 0);
  return {
    score: num(c.score), verdict: text(c.verdict), borderline: text(c.borderline), unscored: text(c.unscored),
    held: text(c.held), mustHaves: texts(c.must_haves), heading: text(c.heading) ?? "Required items",
    required: requirements(c.required), preferred: requirements(c.preferred),
    screeningNote: text(c.screening_note),
    screening: Array.isArray(c.screening) ? c.screening.filter(isOpen).flatMap((s) => {
      const requirement = text(s.requirement);
      return requirement ? [{ requirement: requirementText(requirement), met: text(s.met) ?? "", detail: text(s.detail) ?? "" }] : [];
    }) : [],
    fixes: Array.isArray(c.fixes) ? c.fixes.flatMap((f: unknown, i) => {
      if (!isOpen(f)) return [];
      const did = text(f.do);
      return did ? [{ do: did, where: text(f.where) ?? "", bullet: text(f.bullet) ?? "", full: fullOf(f.full),
                      why: text(f.why) ?? "", effect: text(f.effect) ?? "",
                      drops: did === DO_DROP || did === DO_SWAP ? drops[i] ?? null : null }] : [];
    }) : [],
    gaps: texts(c.gaps), checks: text(c.checks), checksDetail: detailOf(c.checks_detail), title: text(c.title),
    level: text(c.level), rescored: text(c.rescored), parkedOn: text(c.parked_on), rollback: text(c.rollback),
    projected: text(c.projected), ruledTwo: texts(c.ruled_two), credentialPairs: credentialPairs(stored),
  };
}

function factored(c: Open): Factored {
  return {
    factors: Array.isArray(c.factors) ? c.factors.filter(isOpen).flatMap((f) => {
      const factor = text(f.factor);
      return factor ? [{ factor, points: text(f.points) ?? "", detail: detailOf(f.detail) }] : [];
    }) : [],
    penalties: text(c.penalties), penaltyDetail: detailOf(c.penalty_detail),
  };
}

/** The review's Scorecard narrowed by its engine, the read's `engine` (the card itself names a typed review v1, its
 * shape); null when the review kept none. */
export function cardOf(review: Read["review"]): Card | null {
  if (review === null || !isOpen(review.scorecard)) return null;
  const c = review.scorecard;
  const s = isOpen(review.stored) ? review.stored : {};
  switch (review.engine) {
    case "typed": return { engine: "typed", ...shared(c, s), summaryCopy: text(c.summary_copy) };
    case "v2": return {
      engine: "v2", ...shared(c, s), ...factored(c), most: num(c.most), gates: texts(c.gates), uncertain: text(c.uncertain),
      flags: texts(c.flags), reported: texts(c.reported), earlierRules: c.earlier_rules === true,
    };
    default: return { engine: "v1", ...shared(c, s), ...factored(c), gut: text(c.gut) };
  }
}

/** The rows each engine records, by the card's key, in the tab's order: the "Done when" of issue 469. */
export const ROWS: Record<Engine, readonly string[]> = {
  v1: ["score", "verdict", "borderline", "unscored", "must_haves", "factors", "penalties", "required", "preferred",
       "screening", "fixes", "gaps", "rescored", "parked_on", "rollback", "projected", "ruled_two", "title", "level", "gut",
       "checks"],
  v2: ["score", "verdict", "borderline", "unscored", "must_haves", "most", "gates", "uncertain", "flags", "earlier_rules",
       "factors", "penalties", "required", "preferred", "screening", "fixes", "gaps", "rescored", "parked_on", "rollback",
       "projected", "ruled_two", "title", "level", "checks", "reported"],
  typed: ["score", "verdict", "borderline", "unscored", "held", "must_haves", "required", "preferred", "screening", "fixes", "gaps",
          "rescored", "parked_on", "rollback", "projected", "summary_copy", "ruled_two", "title", "level", "checks"],
};

// --------------------------------------------------------------- the score and the verdict

/** "page 78.4", and "page 84.0 projected" for a score no review has read (§8: two scores carry their names). */
export function pageScore(score: number, projected = false): string {
  return `page ${score.toFixed(1)}${projected ? " projected" : ""}`;
}

/** The verdict in words, and what it means for the page. */
export const VERDICT_WORDS: Record<string, { said: string; means: string; tone: "go" | "wait" | "stop" }> = {
  send: { said: "Send it", means: "The page is ready to go out as it stands.", tone: "go" },
  revise: { said: "Revise first", means: "The review's fixes would likely move it over the send line.", tone: "wait" },
  park: { said: "Hold", means: "It can't be sent as it stands.", tone: "stop" },
};

export function verdictOf(verdict: string | null): { said: string; means: string; tone: "go" | "wait" | "stop" } | null {
  return verdict !== null ? VERDICT_WORDS[verdict] ?? null : null;
}

export const COMPUTED = "The score is computed from what the review found, never given by the model.";

// --------------------------------------------------------------- top fixes

/** Python's words for a fix's action (`scorecard.DO`): the ones whose bullets say whether the page already holds it. */
export const DO_SWAP = "Swap";
export const DO_ADD = "Add";
export const DO_DROP = "Drop";

/** A bullet's words as the page view prints them and a fix quotes them, compared without case, spacing or
 * punctuation, so a quote's curly apostrophe matches the page's straight one. */
function plain(t: string): string {
  return t.normalize("NFKC").toLowerCase().replace(/[^a-z0-9]+/g, "");
}

/** Every bullet the page prints, in plain letters and digits. */
export function printedOf(read: Pick<Read, "page">): Set<string> {
  const out = new Set<string>();
  for (const s of read.page?.sections ?? []) for (const r of s.roles) for (const b of r.bullets) {
    if (b.text) out.add(plain(b.text));
  }
  return out;
}

/** The bank ID of every bullet the page prints. */
export function keysOf(read: Pick<Read, "page">): Set<string> {
  return new Set((read.page?.sections ?? []).flatMap((s) => s.roles.flatMap((r) => r.bullets.map((b) => b.key))));
}

/** A fix the page already holds: an add or a swap whose bullet coming in is printed (a swap's going out no longer
 * is), or a drop whose bullet the page no longer prints. A bullet going out is told by its bank ID (`keys`) and never by
 * its words, since the page may print it trimmed or rewritten while the fix quotes the bank. A drop or a swap whose
 * bullet the stored review doesn't name, a move, a rewrite or a trim can't be told from the page, so it is never taken
 * as done. A page with no view says nothing is done. */
export function alreadyTrue(fix: Pick<CardFix, "do" | "full" | "drops">, printed: ReadonlySet<string>, keys: ReadonlySet<string>): boolean {
  const out = keys.size > 0 && fix.drops !== null && !keys.has(fix.drops);
  if (fix.do === DO_DROP) return out;
  if (printed.size === 0) return false;
  const on = (t: string) => printed.has(plain(t));
  const coming = fix.full.find((f) => f.label === "Coming in")?.text;
  if (fix.do === DO_SWAP) return out && coming !== undefined && on(coming);
  const only = fix.full.length === 1 ? fix.full[0]!.text : undefined;
  if (only === undefined) return false;
  if (fix.do === DO_ADD) return on(only);
  return false;
}

/** The projected effect Revise gives a fix's row ("+3.2 points: ...", "−2.1 points: ...", "no change: ..."), found
 * by the row's action and bullet, the words both views build alike. */
export function projectedRow(fix: Pick<CardFix, "do" | "bullet">, rows: readonly FixRow[]): FixRow | null {
  return rows.find((r) => r.do === fix.do && (r.bullet ?? "") === fix.bullet) ?? null;
}

/** Does the projection say this row lowers the score: its effect starts with a minus and a number. */
export function lowers(effect: string | null | undefined): boolean {
  return effect !== null && effect !== undefined && /^[−-]\s?\d/.test(effect.trim());
}

export interface TopFix extends CardFix {
  /** The effect shown: Revise's projection of it when it has one, else the review's own estimate. */
  readonly shown: string;
}

export interface TopFixes {
  readonly top: TopFix[];
  /** How many the page already holds, never listed. */
  readonly done: number;
  /** How many lower the score: Revise's "Other changes you can make". */
  readonly lower: number;
}

/** The top fixes: the review's, in its order, less those the page already holds and those that lower the score. */
export function topFixes(card: Card, read: Pick<Read, "page" | "fixes">): TopFixes {
  const printed = printedOf(read);
  const keys = keysOf(read);
  const rows = read.fixes.rows ?? [];
  let done = 0;
  let lower = 0;
  const top: TopFix[] = [];
  for (const fix of card.fixes) {
    if (alreadyTrue(fix, printed, keys)) { done += 1; continue; }
    const row = projectedRow(fix, rows);
    const effect = row?.effect ?? null;
    if (lowers(effect) || lowers(fix.effect)) { lower += 1; continue; }
    top.push({ ...fix, shown: effect ?? fix.effect });
  }
  return { top, done, lower };
}

export const NO_FIXES = "No fixes listed.";
export const ALL_DONE = "None left: every fix the review gave is already on the page.";

export function lowerWords(n: number): string {
  return n === 1
    ? "1 more fix lowers the score. It is in Revise, under Other changes you can make."
    : `${n} more fixes lower the score. They are in Revise, under Other changes you can make.`;
}

/** Gaps: Revise's sentences when the fixes reply gives them (why each fix no Revise can send stays off it), else the
 * review's own Gaps row; a posting's words quoted in one without their escapes, as the console shows a posting. */
export function gapsOf(card: Card, read: Pick<Read, "fixes">): string[] {
  const lines = read.fixes.gap_lines;
  return (lines !== undefined ? lines : card.gaps).map((g) => unescaped(g));
}

// --------------------------------------------------------------- the tab's state

export type ReviewJob = Schemas["PageJob"];

/** The review job on the page still to finish, if any. */
export function reviewJob(read: Pick<Read, "jobs">): ReviewJob | null {
  return read.jobs.find((j) => j.kind === "review_resume") ?? null;
}

export type State =
  | { readonly state: "no_page" }
  | { readonly state: "running"; readonly job: ReviewJob }
  | { readonly state: "stopped"; readonly job: ReviewJob }
  | { readonly state: "none" }
  | { readonly state: "reviewed" };

const RUNNING = new Set(["queued", "running", "held", "waiting"]);

/** Which of the tab's states the read is in: a review running or stopped comes first, over the last review if any. */
export function stateOf(read: Pick<Read, "has_page" | "jobs" | "review">): State {
  if (!read.has_page) return { state: "no_page" };
  const job = reviewJob(read);
  if (job !== null && RUNNING.has(job.state)) return { state: "running", job };
  if (job !== null && job.state === "needs_input") return { state: "stopped", job };
  return read.review === null ? { state: "none" } : { state: "reviewed" };
}

export const RUNNING_WORDS: Record<string, string> = {
  queued: "The review is queued. It reads the page once a worker is free.",
  running: "Reviewing the page: reading it as a recruiter would, against the posting.",
  held: "The review is held. It runs once the hold is lifted.",
  waiting: "The review is waiting its turn.",
};
export const LAST_REVIEW = "The review below is the last one. The new one takes its place when it lands.";
export const STOPPED = "The review stopped before it finished, so nothing on this page changed.";
export const STOPPED_OUT = "Review again runs the stopped review again, and asks first.";

/** Review again's question: the parked review job run again (`POST /api/jobs/{job_id}/answer`), since POST
 * /api/review refuses a posting whose review is parked. */
export function againTitle(read: Pick<Read, "company">): string {
  return `Run the review again${read.company ? ` for ${read.company}` : ""}?`;
}
export const NOT_REVIEWED_LINE =
  "A review reads the page as a recruiter would, against the posting. It gives a score, a verdict and fixes. It never changes the page.";
export const HEADER_RUNS = "The header's button runs it and asks first.";
export const NEW_PAGE_LINE =
  "This page was made from the last review's fixes, so its score is projected until a review reads it.";
export const NO_CARD = "This review kept nothing more than its score.";
export const NO_PAGE = "There is no page to review yet.";

/** The revised page waiting beside this one, with its score: "page 84.0 projected" until its review reads it, or "not
 * reviewed" for one with neither (issue 2019). */
export function waitingWords(read: Pick<Read, "revised">): string | null {
  const r = read.revised;
  if (r === null) return null;
  if (r.score === null) return "A revised page is waiting, not reviewed.";
  return `A revised page is waiting: ${pageScore(r.score, r.projected)}.${r.projected ? " No review has read it yet." : ""}`;
}
