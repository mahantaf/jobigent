// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; The writer's marks;
// docs/console/workspace.md) and §2.6 (the whole-text writer: docs/writer/DESIGN.md §5, §7.1 and §18;
// LETTER-DESIGN-REVISED.md §4). How a text the whole-text writer drafted was built, as plain functions, no React (issue
// 1169): the words of its three folds, "How it was built", "What a cold reader got" and "What an outside reader
// noticed", the letter's report, which fails nothing, and the flags left on their sentences. Every word is the API's or
// this file's.

import type {
  ShareKind, WholeFlag, WholeOutside, WholePlan, WholeRead, WholeReport, WholeReview, WholeText,
} from "../../api/planned";
import type { WrittenQuestion } from "./marks";

export type { WholeText };

// --------------------------------------------------------------- the words

export const BUILT = "How it was built";
export const COLD = "What a cold reader got";
export const OUTSIDE = "What an outside reader noticed";
export const REPORT_LINE = "Reported on this letter. Nothing here fails it.";
export const OTHER_SIDE = "This letter does not show your other side.";
export const WISH = "This letter ends on a wish.";
export const FLAGS_LINE = "Still flagged after the mends:";
export const WHOLE_TEXT = "The whole text";
export const FIRST_TEXT = "The first draft, before the reader and the mends:";
export const COLD_GOT = "A cold reader got:";
export const ANSWERS = "Answers the question:";
export const WHAT_CHANGED = "What it changed:";
export const WITHDREW = "The reader found nothing of yours behind this draft.";
export const POINT_GOT = "The point it got:";
export const NO_COMMENT = "No comment: it found nothing to say.";
// A onecall letter's two reads and its revise (issue 1349), shown beside it, failing nothing.
export const READS = "What the two readers found";
export const READS_LINE = "Read by a model of another maker. Nothing here fails the letter.";
export const FACTS = "The fact check";
export const STYLE = "The reading note";
export const NO_FINDING = "No finding.";
export const NO_NOTE = "No note.";
export const NOT_READ = "Not read: its call failed, so it found nothing.";
export const TOOK = "Taken";
export const LEFT = "Not taken";
export const REVISED = "The letter above is the revision. The first draft is under How it was built.";
export const NOT_CALLED = "Nothing to revise: the draft stands.";
export const KEPT = "The writer kept the draft.";
export const DROPPED = "The revision was dropped and the draft stands:";
export const REVISE_FAILED = "The revise's reply did not come back in shape, so the draft stands.";
export const STILL_OVER = "Still over the form's limit:";

/** The plan's parts in the fold's order, each with its heading. */
export const PLAN_PARTS: readonly (readonly [keyof WholePlan, string])[] = [
  ["point", "The point"],
  ["wants", "What you want"],
  ["lead", "The lead"],
  ["tie", "The tie"],
  ["shows", "Your other side"],
  ["brings", "What you bring"],
  ["not_his", "What the job asks that isn't yours"],
  ["left_out", "Left out"],
];

/** The cold reader's fault lists (read_text.md's, writer.FAULTS), each in words. */
export const FAULTS: Readonly<Record<string, string>> = {
  untied: "Told with no tie to the job",
  unearned: "Leans on what the text hasn't said",
  twice: "Said twice",
  any_company: "Could go to any company",
  off_question: "Answers another question",
  repeats: "Also in another text of this form",
  too_much: "More than this reader needs",
  steps: "Steps listed as a resume lists them",
  thin: "General where your material has a specific",
  forced: "A tie where the two don't meet closely",
};

/** The outside reader's kinds (read_outside.md's twelve, writer.OUTSIDE_KINDS), each in words. */
export const KINDS: Readonly<Record<string, string>> = {
  no_tie: "No tie",
  forced: "Forced",
  unearned: "Unearned",
  twice: "Said twice",
  too_detailed: "Too detailed",
  undersells: "Undersells you",
  oversells: "Oversells you",
  sounds_generated: "Sounds generated",
  any_company: "Any company",
  off_question: "Off the question",
  unclear: "Unclear",
  other: "Other",
};

/** The split's kinds (LETTER-DESIGN-REVISED.md §3.7), each in words. */
export const SHARES: Readonly<Record<ShareKind, string>> = {
  who: "who you are",
  story: "the story",
  why: "why this job",
  tie: "the tie",
  brings: "what you bring",
  other: "other",
};

/** A flag's kind in words: one that fails the text, one shown with its count, one only reported. */
export const FLAG_KINDS: Readonly<Record<WholeFlag["kind"], string>> = {
  fails: "Didn't pass",
  shown: "Shown",
  reported: "Reported",
};

// --------------------------------------------------------------- the rules

/** The draft's record of how it was built, or null for a draft another writer wrote. */
export function wholeOf(q: WrittenQuestion): WholeText | null {
  return q.whole ?? null;
}

/** One part of the plan as lines, none when it is empty. */
export function planLines(plan: WholePlan, key: keyof WholePlan): string[] {
  if (key === "lead") {
    const lead = plan.lead;
    if (!lead) return [];
    return [lead.why, lead.work.length ? `From ${lead.work.join(", ")}.` : null].filter((x): x is string => !!x);
  }
  if (key === "tie") {
    const tie = plan.tie;
    if (!tie) return [];
    return [tie.need ? `The need: ${tie.need}` : null, tie.quote ? `Its words: "${tie.quote}"` : null,
            tie.how ? `How your work bears on it: ${tie.how}` : null].filter((x): x is string => !!x);
  }
  const value = plan[key];
  if (Array.isArray(value)) return value as string[];
  return typeof value === "string" && value ? [value] : [];
}

/** The plan's parts that hold something, in the fold's order. */
export function planParts(plan: WholePlan | null): { key: keyof WholePlan; title: string; lines: string[] }[] {
  if (!plan) return [];
  return PLAN_PARTS.map(([key, title]) => ({ key, title, lines: planLines(plan, key) })).filter((p) => p.lines.length);
}

/** "Sentences 3 and 4", "Sentence 7". */
export function sentencesWord(n: readonly number[]): string {
  if (n.length === 1) return `Sentence ${n[0]}`;
  return `Sentences ${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
}

/** The letter's report as lines (LETTER-DESIGN-REVISED.md §4): its other side and its last sentence when they miss,
 * the ties past two, the split, and the figures and tools it names. */
export function reportLines(report: WholeReport | null): { key: string; said: string }[] {
  if (!report) return [];
  const out: { key: string; said: string }[] = [];
  if (!report.other_side) out.push({ key: "other-side", said: OTHER_SIDE });
  if (report.ends_on_wish) out.push({ key: "wish", said: WISH });
  if (report.ties > 2) out.push({ key: "ties", said: `ties: ${report.ties}` });
  if (report.share.length) {
    const parts = report.share.map((s) => `${SHARES[s.kind] ?? s.kind} ${s.share}%`).join(", ");
    out.push({ key: "share", said: `The split: ${parts}. About you ${report.about_you}%, about the job ${report.about_job}%.` });
  }
  out.push({ key: "figures", said: report.figures.length ? `Figures (${report.figures.length}): ${report.figures.join(", ")}.`
                                                         : "Figures: none." });
  out.push({ key: "tools", said: report.tools.length ? `Tools (${report.tools.length}): ${report.tools.join(", ")}.`
                                                     : "Tools: none." });
  return out;
}

/** A flag's line: its reason, and a long sentence's or a length's count of words. */
export function flagWhy(f: WholeFlag): string {
  return f.words !== null && f.words !== undefined && !f.why.includes(String(f.words)) ? `${f.why} (${f.words} words)` : f.why;
}

/** "Answers the question: yes", or the part it leaves out. */
export function answersLine(read: WholeRead): string | null {
  return read.answers ? `${ANSWERS} ${read.answers}` : null;
}

/** The outside reader's line: the model that read it. */
export function outsideBy(outside: WholeOutside): string | null {
  return outside.model ? `Read by ${outside.model}, a model of another maker. It changes nothing.` : null;
}

/** "Taken: why", "Not taken: why", or nothing where the revise wasn't called or said nothing of it. */
export function tookLine(took: boolean | null, why: string | null): string | null {
  if (took === null) return null;
  return `${took ? TOOK : LEFT}${why ? `: ${why}` : "."}`;
}

/** What became of the draft after the two reads, as lines: revised, kept and why, or not revised; and the limit. */
export function reviseLines(r: WholeReview): { key: string; said: string }[] {
  const out: { key: string; said: string }[] = [];
  if (!r.called) out.push({ key: "not-called", said: NOT_CALLED });
  else if (r.revised) out.push({ key: "revised", said: REVISED });
  else if (r.dropped.length) out.push({ key: "dropped", said: `${DROPPED} ${r.dropped.join("; ")}.` });
  else if (r.failure) out.push({ key: "failed", said: REVISE_FAILED });
  else out.push({ key: "kept", said: KEPT });
  if (r.over.length) out.push({ key: "over", said: `${STILL_OVER} ${r.over.join("; ")}.` });
  return out;
}
