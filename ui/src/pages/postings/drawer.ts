// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; docs/console/postings.md).
// The drawer's rules with no React (the plan's R3, §4.2 and §17.5): where the posting came from in one line, with no
// wave; its stage on the track; how it was decided ("Sent to the model" for a posting gate 1 stopped that the user sent on);
// "Archived <time> ..." on an archived one; where the fit lost points in score_account's words; the requirement table's
// rows, Python's scoring beside the model's reply and the evidence check's reading of each part, a brief reply's why
// said from its status and facts (issue 931), and its folded line, open by default on a skip; the evidence check's
// line and its two lists beyond the rows (issue 931); and the gate 1
// groups of Stopped by rules, each with its name and what its rule tests.

import type {
  EvidenceFields, PostingDetail, RequirementRow, ScoreAccount, ScoringPart, ScoringRow,
} from "../../api/planned";
import { requirementText } from "../../kit/plain";
import { STAGES } from "../../kit/Track";
import { type Gate1Group, type Gate1Row, fullDate, shortDate } from "./model";
import { localTime } from "../../kit/time";

// --------------------------------------------------------------- the head

/** Where the posting came from: the plan's decision 23, one meta line and no wave. */
export function cameFrom(p: Pick<PostingDetail, "added_by">): string {
  return p.added_by === "you" ? "You added this posting." : "The poller found this posting.";
}

/** A time as the drawer says it: "Nov 24 at 3:12 PM". */
export function whenWords(at: string | null): string {
  const clock = localTime(at, { hour: "numeric", minute: "2-digit" });
  return clock === null ? "" : `${shortDate(at)} at ${clock}`;
}

/** An archived posting's line (§6, Show archived): its time, and what it was read with. */
export function archivedWords(p: Pick<PostingDetail, "archived_at" | "triage_verdict">): string | null {
  if (!p.archived_at) return null;
  const when = whenWords(p.archived_at);
  return p.triage_verdict ? `Archived ${when}: triaged with the old bank and prompt.` : `Archived ${when}: no model read it.`;
}

/** The posting's stage on the track: Found, Triaged, Tailored, then Sent; a rejected or expired one stays where its
 * read left it. */
export function stageOf(p: Pick<PostingDetail, "state" | "sent" | "triage_verdict">): number {
  if (p.sent || p.state === "applied") return STAGES.length - 1;
  if (p.state === "tailored") return 2;
  if (p.triage_verdict !== null) return 1;
  return 0;
}

/** A posting gate 1 decided that the user sent on to the model: decided by a rule, waiting for its triage (§6). */
export function sentOn(p: Pick<PostingDetail, "decided_by" | "state">): boolean {
  return p.decided_by === "gate_1" && p.state === "discovered";
}

/** How it was decided, in one line: "Sent to the model." for a rule's decision the user overrode, a rule's own line, a
 * triage in line by its job's state, or not read yet. Null for a model's verdict, whose verdict line says it. */
export function decidedWords(p: Pick<PostingDetail, "decided_by" | "state" | "triage_verdict" | "triage_pending" |
                                    "triage_pending_said" | "link_read">): string | null {
  if (p.link_read) return null;                        // its read's own line says it (LinkRead.tsx, issue 1706)
  if (sentOn(p)) return "Sent to the model.";
  if (p.triage_pending) return p.triage_pending_said ?? "Triage in line.";
  if (p.decided_by === "gate_1") return "Decided by a rule: no model read it.";
  if (p.triage_verdict === null) return "Not read yet.";
  return null;
}

/** The dates the table folds away where the width isn't there: added, and updated with what the activity was. */
export function datesWords(p: Pick<PostingDetail, "first_seen" | "last_activity_at" | "last_activity_said">): string {
  const added = `Added ${shortDate(p.first_seen)}`;
  if (!p.last_activity_at) return `${added}.`;
  const what = p.last_activity_said ? ` (${p.last_activity_said})` : "";
  return `${added}. Updated ${shortDate(p.last_activity_at)}${what}.`;
}

export { fullDate };

// --------------------------------------------------------------- where the fit lost points

export interface LossLine {
  readonly text: string;
  readonly parts: readonly string[];
}

/** score_account in words (§6): one line a loss, its parts beneath, then each deduction and the score before the
 * check; nothing lost says so. Null for a reply with no requirement rows. */
export function lossLines(account: ScoreAccount | null): { lines: LossLine[]; after: string[] } | null {
  if (account === null) return null;
  const lines = account.losses.map((l) => ({
    text: `${requirementText(l.text)}${l.weight ? `, weight ${l.weight}` : ""}: ${l.reason_said}`,
    parts: (l.parts ?? []).map((part) => `${requirementText(part.text)}: ${part.reason_said}`),
  }));
  const after = account.deductions.map((d) => `${d.points}: ${d.reason_said}`);
  if (account.before_check !== null) after.push(`Before the check the fit was ${account.before_check}.`);
  if (!lines.length && !account.deductions.length) {
    after.unshift(account.no_scored ? "No requirement counts toward the score." : "Nothing: every scored row is fully met.");
  }
  return { lines, after };
}

// --------------------------------------------------------------- the requirement table

export interface Evidence {
  readonly id: string;
  readonly project: string | null;
  readonly text: string;
}

/** What the drawer says of one part, or of a row of one part: its evidence, its why (the reply's, else "Met, on 1 cited
 * fact." from its status and the facts it cites: a brief reply's part is never an empty cell, #133), why Python counted
 * it missing ("Counted as missing: its quote isn't in its item."), and, once the evidence check ran, its reading of the
 * part ("Agrees", "Lowered from met to partial", "Not checked", "not asked") with the check's own why beneath. */
export interface Reading {
  readonly evidence: readonly Evidence[];
  readonly why: string;
  readonly mark: string | null;
  readonly ruling: string | null;
  readonly checkWhys: readonly string[];
}

export interface TableRow extends Reading {
  readonly n: number;
  readonly text: string;
  readonly section: string;
  readonly kind: string;
  readonly join: string | null;
  readonly weight: number | null;
  /** The row's status as Python counted it, else the reply's. */
  readonly status: string;
  /** The reply's own status, when Python's checks changed it. */
  readonly claimed: string | null;
  readonly scored: boolean;
  readonly parts: readonly TablePart[];
}

/** A part of a row (step 5f): its own status, evidence and why, as the reply gives them, its facts' texts Python's. */
export interface TablePart extends Reading {
  readonly text: string;
  readonly kind: string;
  readonly optional: boolean;
  readonly status: string;
}

type Facts = { facts?: Record<string, string>; projects?: Record<string, string> } | undefined;

/** The candidate summary's id, cited for what candidate.md says (§2.4). */
const FROM_CANDIDATE = "candidate.md";

export function evidenceOf(ids: readonly string[] | undefined, scored: Facts): Evidence[] {
  return (ids ?? []).map((id) => id === FROM_CANDIDATE ? { id, project: null, text: "the candidate summary" }
    : { id, project: scored?.projects?.[id] ?? null, text: scored?.facts?.[id] ?? id });
}

/** A part's why when the reply has none, the brief wording's (#133): its status and how many facts it cites. */
export function knownWhy(status: string | undefined, cited: number): string {
  const word = status || "unread";
  const said = word.charAt(0).toUpperCase() + word.slice(1);
  return cited ? `${said}, on ${cited === 1 ? "1 cited fact" : `${cited} cited facts`}.` : `${said}, citing no fact.`;
}

/** Why Python counted a part missing, each of §6's reasons that applies, or null: its quote, its citations, its facts. */
export function markOf(x: ScoringPart | undefined, row: Pick<ScoringRow, "unverified"> | undefined, cited: readonly string[],
                       old: boolean): string | null {
  if (!x) return null;
  const kept = x.evidence;
  const why = [
    x.unverified ? (old ? "its quote is not in the posting" : row?.unverified ? "its item's quote is not in the posting"
      : "its quote isn't in its item") : "",
    x.no_evidence && !cited.length ? "it cites no evidence" : "",
    x.no_evidence && cited.length && !(kept ?? []).length ? "none of its evidence was printed" : "",
    x.no_evidence && (kept ?? []).length ? "candidate.md alone never shows a technical or domain requirement" : "",
  ].filter(Boolean);
  if (!why.length) return null;
  return `${x.counted === false ? "Not counted; " : "Counted as missing: "}${why.join("; ")}.`;
}

/** The evidence check's reading of a part, once it ran (`first_score` in the scoring), in words with no credit numbers:
 * the score before the check, under Where the fit lost points, shows the effect. */
export function rulingOf(x: ScoringPart | undefined, status: string, checked: boolean): string | null {
  if (!checked || !x) return null;
  if (x.unruled) return "Not checked";
  if (!x.ruling) return "not asked";
  return (x.credit ?? 0) < (x.first_credit ?? 0) ? `Lowered from ${status} to ${x.ruling}` : "Agrees";
}

function reading(x: ScoringPart | undefined, row: ScoringRow | undefined, n: number, p: number, status: string,
                 cited: readonly string[], why: string | undefined, facts: Facts, old: boolean,
                 fields: EvidenceFields | undefined, checked: boolean): Reading {
  const ruling = rulingOf(x, status, checked);
  const counted = x?.evidence ?? cited;
  return {
    evidence: evidenceOf(cited, facts), why: why || knownWhy(status, counted.length), mark: markOf(x, row, cited, old),
    ruling,
    checkWhys: ruling === null ? [] : (fields?.rulings ?? []).filter((r) => r.n === n && (r.part ?? 1) === p)
      .map((r) => r.why ?? "").filter(Boolean),
  };
}

/** The table's rows: the reply's requirements, each beside Python's scoring of it by its place (§2.4), and the check's
 * reading of each part once it ran. */
export function tableRows(p: Pick<PostingDetail, "triage_fields" | "triage_scoring"> &
                          Partial<Pick<PostingDetail, "evidence_fields">>): TableRow[] {
  const rows: readonly RequirementRow[] = p.triage_fields?.requirements ?? [];
  const scoring: readonly ScoringRow[] = p.triage_scoring?.rows ?? [];
  const checked = p.triage_scoring?.first_score !== undefined;
  const fields = p.evidence_fields;
  return rows.map((r, i) => {
    const s = scoring.find((x) => x.n === i + 1) ?? scoring[i];
    const status = s?.status ?? r.status ?? "missing";
    // Today's reply (step 5f) puts status, evidence and why on each part, and Python each fact's text on its part's
    // scoring; a reply from before has them on the row, its one part.
    const parts: TablePart[] = (r.parts ?? []).map((part, j) => {
      const scored = s?.parts?.find((x) => x.p === j + 1) ?? s?.parts?.[j];
      return { text: requirementText(part.text), kind: part.kind, optional: part.optional === true, status: part.status,
               ...reading(scored, s, i + 1, j + 1, part.status, part.evidence ?? [], part.why, scored, false, fields, checked) };
    });
    const one = parts.length === 1 ? parts[0] : undefined;
    const own: Reading = r.parts
      ? one ? { evidence: one.evidence, why: one.why, mark: one.mark, ruling: one.ruling, checkWhys: one.checkWhys }
        : { evidence: [], why: "", mark: null, ruling: null, checkWhys: [] }
      : reading(s?.parts?.[0] ?? s as ScoringPart | undefined, s, i + 1, 1, r.status ?? status, r.evidence ?? [], r.why,
                s, true, fields, checked);
    return {
      n: i + 1, text: requirementText(r.text), section: r.section, kind: r.kind, join: parts.length > 1 ? r.join_said ?? null : null,
      weight: r.weight ?? null, status,
      claimed: r.status !== undefined && status !== r.status ? r.status : null,     // a 5f row has no status of its own
      scored: s ? s.scored : r.kind !== "soft" && r.kind !== "eligibility",
      ...own,
      parts,
    };
  });
}

// --------------------------------------------------------------- the evidence check

/** The drawer's evidence check line (§6, the Check group's words; issue 931): "Evidence check: checked · <model>
 * <prompt hash>", Python's words for why it is unchecked ("Nothing to check", "Check off", "unchecked: the check
 * failed twice"), or "waiting for its check". Null where no check applies. */
export function checkLine(p: Pick<PostingDetail, "evidence_read" | "evidence_model" | "evidence_prompt_hash" |
                                  "unchecked_because" | "unchecked_because_said">): string | null {
  if (!p.evidence_read) return null;
  if (p.evidence_read === "checked") {
    return `Evidence check: checked · ${[p.evidence_model, p.evidence_prompt_hash].filter(Boolean).join(" ")}`.trim();
  }
  if (p.unchecked_because === "nothing_to_check" || p.unchecked_because === "off") {
    return `Evidence check: ${p.unchecked_because_said ?? ""}`;
  }
  if (p.evidence_read === "unchecked") return `Evidence check: unchecked: ${p.unchecked_because_said ?? "no reason recorded"}`;
  if (p.evidence_read === "pending") return "Evidence check: waiting for its check";
  return `Evidence check: ${p.evidence_read}`;
}

/** One of the check's lists beyond the rows: the item or part it names, its evidence, and the check's own words. */
export interface CheckItem {
  readonly name: string;
  readonly evidence: readonly Evidence[];
  readonly note: string | null;
}

/** The evidence check's two lists beyond the rows (§2.4), neither of them scored: the support it found for parts
 * triage marked missing, an n naming no row "no such row" and a part none "no such part"; and the requirements triage
 * left out, each with its section and kind and whether its quote is in the posting. */
export function checkLists(p: Pick<PostingDetail, "triage_fields"> &
                           Partial<Pick<PostingDetail, "evidence_fields" | "evidence_scoring">>):
  { found: CheckItem[]; left: CheckItem[] } {
  const reqs: readonly RequirementRow[] = p.triage_fields?.requirements ?? [];
  const said = p.evidence_fields ?? {};
  const scored = p.evidence_scoring ?? {};
  const found = (scored.missing_met ?? []).map((m, i) => {
    const row = m.n >= 1 ? reqs[m.n - 1] : undefined;
    const part = row && row.parts ? (m.part >= 1 ? row.parts[m.part - 1] : undefined) : row;
    const dropped = m.dropped?.length ?? 0;
    const not = [
      m.not_missing && part ? (row?.parts ? "not a missing part" : "not a missing row") : "",
      m.no_evidence ? "none of its evidence counts" : "",
      dropped ? `${dropped} cited ${dropped === 1 ? "fact" : "facts"} the block never printed` : "",
    ].filter(Boolean);
    const why = said.missing_met?.[i]?.why ?? "";
    const note = [why, not.length ? `(${not.join("; ")})` : ""].filter(Boolean).join(" ");
    return { name: !row ? "no such row" : !part ? "no such part" : requirementText(part.text), evidence: evidenceOf(m.evidence, m),
             note: note || null };
  });
  const left = (scored.left_out ?? []).map((l, i) => {
    const words = said.left_out?.[i] ?? { text: l.text };
    const sub = [words.section, words.kind].filter(Boolean).join(" · ");
    const note = [sub, l.quote_found ? "" : "its quote is not in the posting"].filter(Boolean).join(" · ");
    return { name: requirementText(l.text), evidence: [], note: [note, words.why ?? ""].filter(Boolean).join(". ") || null };
  });
  return { found, left };
}

const FIRST_WORDS = ["met", "partial", "missing"];

/** The table's folded line (§6): "Requirements: 8 (5 met, 1 partial, 2 missing)", met, partial and missing first, any
 * other status after them, a status no row shows left out. */
export function foldWords(rows: readonly TableRow[]): string {
  if (!rows.length) return "No requirements listed.";
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.status, (counts.get(r.status) ?? 0) + 1);
  const order = [...FIRST_WORDS.filter((w) => counts.has(w)), ...[...counts.keys()].filter((w) => !FIRST_WORDS.includes(w))];
  return `Requirements: ${rows.length} (${order.map((w) => `${counts.get(w)} ${w}`).join(", ")})`;
}

/** Whether the drawer shows a fit, and so the requirement table: a model's read with requirement rows or a score. */
export function showsFit(p: Pick<PostingDetail, "decided_by" | "triage_score" | "score_account" | "triage_fields">): boolean {
  return p.decided_by === "model" && (p.triage_score !== null || p.score_account !== null ||
                                      (p.triage_fields?.requirements ?? []).length > 0);
}

/** The table opens by default on a skip, so a thrown-away posting can be checked (the plan's §4.2). */
export function tableOpens(p: Pick<PostingDetail, "triage_verdict">): boolean {
  return p.triage_verdict === "skip";
}

// --------------------------------------------------------------- Stopped by rules

/** Gate 1's groups in the order the panel gives them (§5, db.GATE_1_GROUPS), each with what its rule tests. */
export const GROUPS: readonly { readonly key: Gate1Group; readonly label: string; readonly line: string }[] = [
  { key: "blocks", label: "Hard stops", line: "The posting says U.S. Person or Permanent Resident." },
  { key: "citizenship", label: "Requires citizenship",
    line: "The description requires US citizenship, permanent residency or a clearance." },
  { key: "outside_us", label: "Outside the US", line: "It names a place outside the US and nothing in it." },
  { key: "short_term", label: "Short-term or contract", line: "The title names an internship, a contract or a term." },
  { key: "title", label: "Title off target", line: "The title is above your level, another role, or names no engineering." },
  { key: "off_field", label: "Outside your field", line: "The title names work outside your field." },
];

/** A group's fold line: its name and its total. */
export function groupSummary(label: string, total: number): string {
  return `${label} ${total.toLocaleString("en-US")}`;
}

/** Rows a later page brought, joined to the first page's without a repeat: a refresh never drops what Show more
 * showed. */
export function joined(first: readonly Gate1Row[], more: readonly Gate1Row[]): Gate1Row[] {
  const seen = new Set(first.map((r) => r.id));
  return [...first, ...more.filter((r) => !seen.has(r.id))];
}

/** Send to the model's question, its lines: what stopped it, and what the model does. */
export function sendLines(row: Pick<Gate1Row, "triage_rationale">): string[] {
  return [
    row.triage_rationale ? `A rule stopped it: ${row.triage_rationale}.`.replace(/\.\.$/, ".") : "A rule stopped it.",
    "The model reads it as if no rule had, and your verdict comes from its read.",
  ];
}
