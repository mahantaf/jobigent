// Implements docs/architecture.md §6 (Proof, the new interface: Routes not served yet). Each route a page reads that
// the API doesn't serve yet, and each field a backend issue adds to a route it serves, typed here with the issue that
// serves it, so a page is built on its fixtures (ui/sample/) and never waits for the API. client.ts takes a path from
// schema.ts or from here; where a path is in both, this file's type is used until the issue that connects it deletes
// its entry, so a backend issue merging never breaks the build. A planned route that answers 404 says
// "This part isn't connected to the API yet." (client.ts), never a fixture in its place. A part of a served reply that
// the contract leaves open (a job's `result`, `form.drafted`'s questions) is typed here too, with no entry of its own.

import type { components } from "./schema";

/** A part whose keys aren't typed yet: the page issue that reads it, or its backend issue's model, types it. */
export type Open = Record<string, unknown>;

/** One planned method of a route: the issue that serves it, its path's values, its query, its body and its reply. */
export interface Route<Issue extends number, R, Path = never, Query = never, Body = never> {
  issue: Issue;
  path: Path;
  query: Query;
  body: Body;
  reply: R;
}

// --------------------------------------------------------------- Postings' list (issue 478; typed in schema.ts by issue
// 657, connected by issue 492): schema.ts's reply, with the fields issue 835 adds and doesn't serve yet

/** A filter of the Postings list, as GET /api/postings and GET /api/triage-all take it (§5); the second is typed in
 * schema.ts since issue 484, and Postings asks it through paid.ts's pileQuestion (issue 798). */
export interface PostingFilters {
  state?: "discovered" | "triaged" | "queued" | "tailored" | "applied" | "rejected" | "expired";
  verdict?: "apply" | "consider" | "skip" | "blocked" | "untriaged";
  company?: string;
  q?: string;
  decided_by?: "model" | "gate_1" | "none";
  location_read?: "us" | "unclear" | "non_us" | "outside_us" | "none";
  score_check?: "verdict_score_mismatch" | "check_lowered_verdict";
  evidence_read?: "checked" | "pending" | "unchecked" | "nothing_to_check" | "off" | "none";
  added_by?: "you" | "poller";
  hide_skipped?: boolean;
  hide_skip_blocked?: boolean;
  /** Only the postings with at least one live note: the toolbar's Has a note (issue 700), served by issue 835. */
  has_note?: boolean;
}

export type PostingSort = "company" | "title" | "fit" | "verdict" | "state" | "added" | "updated";

/** GET /api/postings' query: the filters, the archived set, the sort, the page, and a posting to open. */
export interface PostingsQuery extends PostingFilters {
  archived?: boolean;
  sort?: PostingSort;
  dir?: "asc" | "desc";
  page?: number;
  size?: 25 | 50 | 100;
  open?: number;
}

/** A row of the list: schema.ts's `PostingRow`, and the first line of the newest of his live notes, or null (issue
 * 835): the note icon's hover until then says only "Has a note" (issue 700). */
export type PostingRow = Schemas["PostingRow"] & { note_first?: string | null };

/** Each counted group's values and their counts, over every filter but the group's own (§5): schema.ts's, and the
 * postings matching every other filter that have a live note (issue 835); absent until it is served, and the toolbar
 * draws Has a note only once it is here (issue 700). */
export type PostingCounts = Schemas["PostingCounts"] & { has_note?: number };

/** GET /api/postings: one page (§5), schema.ts's `Postings` with its rows and counts as above. */
export type PostingsPage = Omit<Schemas["Postings"], "rows" | "counts"> & { rows: PostingRow[]; counts: PostingCounts };

// --------------------------------------------------------------- the drawer's and Stopped by rules' reads (issue 479,
// served untyped: issue 831)

/** One of a lead's copies, the same job at another location (issue 194, §5): Split makes it a posting of its own. */
export interface PostingCopy {
  id: number;
  url: string;
  location: string | null;
  state: string;
  first_seen: string | null;
  last_seen: string | null;
  on_board: boolean;
}

/** A part of a requirement row that lost credit, or a row that did, in `score_account` (§5): its reason in words. */
export interface ScoreLoss {
  n?: number;
  p?: number;
  text: string;
  section?: string;
  weight?: number | null;
  status: string;
  reason: string;
  to?: string;
  reason_said: string;
  parts?: ScoreLoss[];
}

/** Where the fit lost points (§5, `triage.score_account`): null for a reply with no requirement rows. */
export interface ScoreAccount {
  losses: ScoreLoss[];
  deductions: { points: number; reason: string; reason_said: string }[];
  no_scored: boolean;
  before_check: number | null;
  to_check: { n: number; p: number; text: string; section: string; status: string }[];
}

/** A requirement row as the model's reply stores it (§2.4, step 5f), and as GET /api/postings/:id adds `join_said`. */
export interface RequirementRow {
  text: string;
  section: string;
  kind: string;
  weight: number | null;
  /** A row from before step 5f only: today's carry status, evidence and why on each part. */
  status?: string;
  evidence?: string[];
  why?: string;
  join?: "and" | "or";
  join_said?: string;
  parts?: { text: string; kind: string; optional?: boolean; status: string; evidence?: string[]; why?: string }[];
}

/** A requirement row's scoring, Python's (§2.4): whether it counts, its combined status and the check's ruling, and
 * each cited fact's text and project. */
export interface ScoringRow {
  n: number;
  scored: boolean;
  status: string;
  credit?: number;
  first_credit?: number;
  quote_found?: boolean;
  unverified?: boolean;
  ruling?: string | null;
  evidence?: string[];
  facts?: Record<string, string>;
  projects?: Record<string, string>;
  parts?: ScoringPart[];
}

/** A part's scoring, Python's (§2.4): its quote in its item, whether it counts, its credit before and after the check,
 * the check's ruling (`asked`, `unruled` when an asked part got none), and why Python counted it missing (issue 931). */
export interface ScoringPart {
  p: number;
  status: string;
  counted?: boolean;
  credit?: number;
  first_credit?: number;
  quote_found?: boolean;
  unverified?: boolean;
  no_evidence?: boolean;
  asked?: boolean;
  ruling?: string | null;
  unruled?: boolean;
  evidence?: string[];
  facts?: Record<string, string>;
  projects?: Record<string, string>;
}

/** The evidence check's reply as stored (§2.4, `posting.evidence_fields`): each ruling's why, and its two lists' own
 * words. */
export interface EvidenceFields {
  rulings?: { n: number; part?: number; ruling?: string; why?: string }[];
  missing_met?: { n: number; part?: number; evidence?: string[]; why?: string }[];
  left_out?: { text: string; section?: string; kind?: string; why?: string }[];
}

/** Python's checks on what the evidence check said beyond its rulings (§2.4, `triage.check_extras`, stored as
 * `posting.evidence_scoring`): each missing-but-met item with its evidence kept, and each left-out quote searched for. */
export interface EvidenceScoring {
  missing_met?: { n: number; part: number; evidence: string[]; dropped: string[]; facts?: Record<string, string>;
                  projects?: Record<string, string>; no_evidence: boolean; not_missing: boolean }[];
  left_out?: { text: string; quote_found: boolean }[];
}

/** The hard minimums the record fails, found before tailoring (§2.6, Knockouts; `posting.knockout`): `{}` with none. */
export interface Knockout {
  items?: { id?: string; kind?: string; text: string; quote: string; why: string }[];
  at?: string;
  skipped?: string | null;
}

/** GET /api/postings/{posting_id}: the posting with its company and text (§5, Response shapes: posting): the list's row
 * as schema.ts types it (the API builds both with one function), its text, its triage's open parts as the drawer reads
 * them, and his notes. */
export interface PostingDetail extends PostingRow {
  jd_text: string | null;
  triage_fields: Open & {
    actually_about?: string;
    title_misleading?: boolean;
    requirements?: RequirementRow[];
    soft?: string[];
  };
  triage_scoring: Open & { rows?: ScoringRow[]; first_score?: number | null };
  score_account: (Open & ScoreAccount) | null;
  evidence_fields: Open & EvidenceFields;
  evidence_scoring: Open & EvidenceScoring;
  knockout: Open & Knockout;
  /** His notes on the posting, newest first (issue 699). */
  notes: PostingNote[];
  /** The posting's newest application when it has a page, where Open full page goes; null with none (issue 892). */
  page_application_id: number | null;
}

/** One of his notes on a posting (issue 699). */
export type PostingNote = Schemas["PostingNote"];

/** GET /api/postings/{posting_id}/cost: what every job of the posting cost, by step, the shape of an application's. */
export type PostingCost = Schemas["ApplicationCost"];

/** One posting gate 1 decided, as GET /api/gate-1 lists it: its own lean shape (§5). */
export interface Gate1Row {
  id: number;
  company: string | null;
  title: string | null;
  location: string | null;
  url: string;
  last_seen: string | null;
  triage_rationale: string | null;
  triage_verdict: "skip" | "blocked";
  state: string;
  triage_at: string | null;
  gate_1_reason: string | null;
  links: Schemas["GroupLink"][];
  copies: PostingCopy[];
  by_hand_priority?: number;
}

/** Gate 1's groups: the hard stops' blocks, then its skips by rule (`db.GATE_1_GROUPS`). */
export type Gate1Group = "blocks" | "citizenship" | "outside_us" | "short_term" | "title" | "off_field";

/** GET /api/gate-1: each group's latest 50, its total and the cursor of its next page. */
export type Gate1Panel = Record<Gate1Group, Gate1Row[]> & {
  totals: Record<Gate1Group, number>;
  next: Record<Gate1Group, string | null>;
};

/** GET /api/gate-1 with `group` and `after`: that group's next 50. */
export interface Gate1Page {
  rows: Gate1Row[];
  total: number;
  next: string | null;
}

type Schemas = components["schemas"];

/** Why the writer left a question to him (docs/architecture.md §2.6, The form questions, The writer's marks; issue
 * 713): its card's sentence is marks.ts's, by this code. `no_working_source` is never a card: it is the cause of an
 * "About the company only" draft. */
export type WriterReason =
  | "own_view" | "not_in_material" | "no_work" | "no_company_reason" | "no_company_source" | "no_role_reason"
  | "unclear" | "links_or_fact" | "draft_did_not_answer" | "writer_declined" | "company_too_thin"
  | "no_working_reason" | "no_working_source" | "opening_missed_the_work";

/** The section of the posting that decided a choice, in his order, or the posting's text when it has no sections. */
export type DecidedBy = "responsibilities" | "about_role" | "qualifications" | "posting";

/** A chosen topic or interest: its id in config/topics.yaml, its words (a topic's `name`, an interest's `text`), the
 * section that decided it, and the runner-up when the choice was close. */
export interface WriterChoice {
  id: string;
  name: string;
  section: DecidedBy;
  close: { id: string; name: string } | null;
}

/** What the research of the company stood at when the draft was written (§2.6, company research), and Python's plain
 * reason for a state that isn't `ok`. */
export interface WriterResearch {
  state: "none" | "blocked" | "failed" | "thin" | "ok";
  reason: string | null;
}

/** One drafted question of the form view (`form.drafted`, open in the contract), as the Form tab reads it: the keys the
 * form view gives today (issues 51, 142, 452), and the writer's marks, which the writer's builds add (issue 709, the
 * gate; 710, the research; 711, the writer; 714, YC's standard question). Every mark is absent on the old path and on
 * the live API until those merge; a draft with none shows as it does today. */
export interface WrittenQuestion {
  name: string;
  label: string;
  cover_letter: boolean;
  required: boolean;
  limit: string;
  text: string | null;
  words?: number;
  characters?: number;
  passed?: boolean;
  failures?: unknown[];
  edit?: { text: string; at: string; words: number; characters: number } | null;
  edit_said?: string | null;
  /** What a Redraft's question adds about his edit, which a Redraft replaces (issue 452). */
  redraft_said?: string | null;
  /** Whether the limit caps characters and sentences beside words, and the draft's sentences (#142). */
  characters_limit?: boolean;
  sentences_limit?: boolean;
  sentences?: number;
  /** The draft a Redraft replaced, which Use the earlier draft brings back (#142). */
  earlier?: string | null;
  /** Each sentence that still reads as a model wrote it, and why, after the edit passes (issue 351). */
  flagged?: { text: string; reasons: string[] }[];
  /** The second read's line, when it ran. */
  second_read?: string | null;
  /** `manual`: the writer left it to him ("Yours to answer"), with `reason`. */
  state?: "drafted" | "manual";
  /** The card's reason when `manual`; on a drafted one, the cause of its mark. */
  reason?: WriterReason | null;
  /** "About the company only" (cause `no_working_source`) or "Part of this is yours". */
  mark?: "company_only" | "part_yours" | null;
  /** The words of the question his material can't answer, as the one Haiku call quoted them. */
  lacks?: string | null;
  /** A draft withdrawn because it didn't answer the question: kept folded under the card, never filled. */
  withdrawn?: string | null;
  /** It asks for a link beside a real question: the link line. */
  asks_link?: boolean;
  topic?: WriterChoice | null;
  interest?: WriterChoice | null;
  research?: WriterResearch | null;
  /** The company notes the draft drew on. */
  notes?: { id: string; kind: string; says: string }[];
  /** A question not read from the form, as YC's standard one. */
  standard?: "ycombinator" | null;
  /** A cover letter's plan, when the writer followed it (policy.letter_plan on, issue 744): its lines' text, their
   * topics, the background and domain topics, the interest and closing, and the plan in one sentence. */
  plan?: LetterPlan | null;
  /** How a text the whole-text writer drafted was built (issue 1169): absent on a draft of another writer. */
  whole?: WholeText | null;
}

/** How a text the whole-text writer drafted was built, as api.whole_view gives it and contract.WholeText types it,
 * key for key (docs/writer/DESIGN.md §18; issue 1169): its model, when, its passes, whether it is a letter, pass 1's
 * plan, pass 1's text where it changed since, the cold reader's record, a letter's report, the flags left on their
 * sentences, and the outside reader's record, only where the draft stores one. */
export interface WholeText {
  model: string | null;
  at: string | null;
  passes: number;
  letter: boolean;
  plan: WholePlan | null;
  first_text: string | null;
  read: WholeRead | null;
  report: WholeReport | null;
  flags: WholeFlag[];
  outside?: WholeOutside | null;
  /** A letter of the one-call writer only (issue 1349): its two reads and its revise. */
  review?: WholeReview | null;
}

export interface WholePlan {
  point: string | null;
  wants: string | null;
  lead: { work: string[]; why: string | null } | null;
  tie: { need: string | null; quote: string | null; how: string | null } | null;
  shows: string | null;
  brings: string | null;
  not_his: string[];
  left_out: string[];
}

export interface WholeRead {
  model: string | null;
  said: string | null;
  answers: string | null;
  parts: { starts: string; does: string }[];
  faults: { kind: string; sentences: string[] }[];
  changed: boolean;
  what_changed: string | null;
  mark: string | null;
  withdrawn: boolean;
}

export type ShareKind = "who" | "story" | "why" | "tie" | "brings" | "other";

export interface WholeReport {
  other_side: boolean;
  ends_on_wish: boolean;
  ties: number;
  share: { kind: ShareKind; words: number; share: number }[];
  about_you: number;
  about_job: number;
  figures: string[];
  tools: string[];
}

export interface WholeFlag {
  n: number | null;
  sentence: string | null;
  check: string;
  kind: "fails" | "shown" | "reported";
  why: string;
  words: number | null;
}

export interface WholeOutside {
  model: string | null;
  point: string | null;
  mark: string | null;
  comments: { n: number[]; kind: string; sentences: { n: number; text: string }[]; quote: string; comment: string }[];
}

/** A onecall letter's two reads and its revise (issue 1349), as api.whole_review gives it and contract.WholeReview
 * types it: the fact check's findings and the reading note's notes, each with whether the revise took it and why,
 * whether the revise was called and its revision stands, why one was dropped, its failure, and how far over the limit
 * the letter still is. It fails nothing. */
export interface WholeReview {
  facts: WholeFacts;
  style: WholeStyle;
  called: boolean;
  revised: boolean;
  dropped: string[];
  failure: string | null;
  over: string[];
}

export interface WholeFacts {
  model: string | null;
  mark: string | null;
  findings: WholeFinding[];
}

export interface WholeStyle {
  model: string | null;
  mark: string | null;
  notes: WholeNote[];
}

export interface WholeFinding {
  sentence: string;
  claim: string;
  against: string;
  problem: string;
  took: boolean | null;
  why: string | null;
}

export interface WholeNote {
  about: string;
  note: string;
  took: boolean | null;
  why: string | null;
}

/** A drafted letter's plan as the form view passes it (§2.6, The form questions: the letter's plan; issue 744). */
export interface LetterPlan {
  lead: string | null;
  lead_topic: string | null;
  second: string | null;
  second_topic: string | null;
  background: string | null;
  domain: string | null;
  interest: string | null;
  closing: string | null;
  sentence: string | null;
}

/** One field a parked fill asks him about (apply.asked_field, §2.7): its name and label, its kind and options, why it
 * parked, and a written question's passing draft, never a profile value. `refers`, the part of the posting a written
 * question refers to, is the plan's (§4.1, issue 473) and no API sends it yet: the card shows it only when it comes. */
export interface ParkedField {
  name: string;
  label: string;
  kind?: string | null;
  options?: string[] | null;
  why?: string | null;
  reason?: string | null;
  draft?: string | null;
  refers?: string | null;
}

/** A parked job's result as GET /api/jobs/{job_id} gives it (§2.1): its reason, the field it stopped on, and every
 * field that needs him in `detail.fields` (§2.7). */
export interface JobResult {
  reason?: string | null;
  field?: string | null;
  detail?: { label?: string; kind?: string; options?: string[] | null; why?: string | null;
             fields?: ParkedField[] } | null;
}

/** GET /api/jobs/{job_id} as the Form tab and Tonight's answers card read it: schema.ts's Job, served since issue 654,
 * with its `result`, open in the contract, typed as a parked job gives it (issue 473; connected, issue 489). */
export interface JobRead extends Omit<Schemas["Job"], "result"> {
  result?: JobResult | null;
}

/** Every planned route, by its path as schema.ts would name it, then by method. Issue 487 connected GET /api/tonight
 * (issue 409) and the ranges on GET /api/estimates (issue 410); issue 488 the workspace, and issue 489 the two routes
 * that waited for issue 654, the application's read with `built` and GET /api/jobs/{job_id}, beside Compare and the
 * form. Postings' list, GET /api/postings, has its model since issue 657 and is typed from it (issue 492), its entry kept
 * here only for the fields issue 835 adds, `note_first` on a row and `has_note` in its counts and its query; GET
 * /api/triage-all has its model since issue 484. The drawer's reads, GET /api/postings/{posting_id} and its cost, and
 * Stopped by rules' GET /api/gate-1, are served with no model, typed here until issue 831 adds theirs (issue 479). The
 * next page issue whose route isn't served yet, or is served with no model, adds its entry here,
 * `"/api/<path>": { get: Route<issue, Reply> }`, and to PLANNED below. */
export interface Planned {
  "/api/postings": { get: Route<835, PostingsPage, never, PostingsQuery> };
  "/api/postings/{posting_id}": { get: Route<831, PostingDetail> };
  "/api/postings/{posting_id}/cost": { get: Route<831, PostingCost> };
  "/api/gate-1": { get: Route<831, Gate1Panel | Gate1Page, never, { group?: Gate1Group; after?: string }> };
}

/** The same entries at run time: each planned route's methods and the issue serving each. The type holds the two
 * lists to one another: a path or method missing from either fails the build. */
export const PLANNED: { readonly [P in keyof Planned]: { readonly [M in keyof Planned[P]]: Planned[P][M] extends
  Route<infer I, unknown, unknown, unknown, unknown> ? I : never } } = {
  "/api/postings": { get: 835 },
  "/api/postings/{posting_id}": { get: 831 },
  "/api/postings/{posting_id}/cost": { get: 831 },
  "/api/gate-1": { get: 831 },
};

/** The issue that serves a method of a path, or null when the API serves it already. */
export function plannedBy(path: string, method: string): number | null {
  const entry = (PLANNED as Record<string, Record<string, number> | undefined>)[path];
  return entry?.[method] ?? null;
}
