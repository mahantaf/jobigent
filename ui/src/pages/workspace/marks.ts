// Implements docs/architecture.md §2.6 (The form questions, The writer's marks) and §6 (Proof, the new interface: The
// workspace, Form; docs/console/workspace.md). The writer's marks on each written question as plain functions, no
// React (issue 713): which card a question takes ("Yours to answer", YC's standard question, or a draft), the card's
// sentence by its reason code, "About the company only" and "Part of this is yours" with their sentences, the research
// state the draft was written from, the chosen topic and interest with the section that decided and the close second,
// and the link line; and the plan's sentence under a letter written to it (issue 744). Every sentence is the design's,
// word for word; a test holds REASONS to §2.6's table.

import type { DecidedBy, WriterChoice, WriterReason, WriterResearch, WrittenQuestion } from "../../api/planned";

export type { WrittenQuestion };

/** The "Yours to answer" card's sentence, by its reason code (§2.6, The writer's marks). */
export const REASONS: Readonly<Record<Exclude<WriterReason, "no_working_source">, string>> = {
  own_view: "It asks for your own view, and nothing you gave me answers it.",
  not_in_material: "It asks for something nothing you gave me covers:",
  no_work: "None of your topics is what it asks for.",
  no_company_reason: "I found no reason of yours that fits what this company does.",
  no_company_source: "I could not read what this company does, so I wrote nothing about why you want it.",
  no_role_reason: "I found nothing of yours that fits what this role does.",
  unclear: "I could not tell what it needs from you.",
  links_or_fact: "It asks for a link or a fact about you.",
  draft_did_not_answer: "The draft did not answer the question, so I withdrew it.",
  opening_missed_the_work: "The opening did not reach the work of the role.",
  writer_declined: "The writer found nothing to say from your material.",
  company_too_thin: "I know too little about what this company builds to say why it interests you.",
  no_working_reason: "I found no reason of yours that fits how this company works.",
};

/** The reasons a card shows the research state beside: the company side's. */
export const RESEARCH_BESIDE: ReadonlySet<WriterReason> = new Set<WriterReason>(
  ["no_company_reason", "company_too_thin", "no_company_source"]);

export const YOURS_TITLE = "Yours to answer";
export const YC_TITLE = "YC's standard question";
export const YC_LINE = "Not read from the form. YC asks this on every application.";
export const LINK_LINE = "It asks for a link: add yours.";
export const WITHDRAWN = "The withdrawn draft";
export const WITHDRAWN_LINE = "It never goes into the form.";
export const COPIED = "Copied.";
export const COPY_FAILED = "The browser didn't allow the copy. Select the text and copy it.";
export const BLANK = "Type your answer first.";
export const YOUR_ANSWER = "Your answer";

/** A draft's mark: its title and its sentence. */
export const MARKS = {
  company_only: ["About the company only",
                 "I found nothing on what working at this company is like, so this draft is about the company only."],
  part_yours: ["Part of this is yours", "I answered the first part. This part is yours."],
} as const;

/** What the research stood at, in words (§2.6, company research's states). */
export const RESEARCH: Readonly<Record<WriterResearch["state"], string>> = {
  ok: "Research: read from the company's own site.",
  none: "Research: no company site known.",
  blocked: "Research: the company's site doesn't allow reading.",
  failed: "Research: the company's site couldn't be reached.",
  thin: "Research: the company's site says too little to read.",
};

/** The section that decided a choice, in words. */
export const SECTIONS: Readonly<Record<DecidedBy, string>> = {
  responsibilities: "Responsibilities", about_role: "About the role", qualifications: "Qualifications",
  posting: "the posting's text",
};

/** The line under a cover letter written to its plan: the plan in one sentence (issue 744); null for any other. */
export function planLine(q: WrittenQuestion): string | null {
  return q.cover_letter && q.plan?.sentence ? q.plan.sentence : null;
}

/** Which card a question takes: YC's standard question, "Yours to answer", or a draft. */
export function cardOf(q: WrittenQuestion): "yc" | "yours" | "draft" {
  if (q.standard === "ycombinator") return "yc";
  return q.state === "manual" ? "yours" : "draft";
}

/** Whether the writer left it to the user. */
export function isYours(q: WrittenQuestion): boolean {
  return q.state === "manual";
}

/** The card's sentence, with the words of the question the user's material can't cover after `not_in_material`'s; null for
 * a code this build doesn't know, so no sentence is guessed. */
export function reasonLine(q: WrittenQuestion): string | null {
  const r = q.reason;
  if (r === null || r === undefined || r === "no_working_source") return null;
  const said = (REASONS as Record<string, string>)[r];
  if (said === undefined) return null;
  return r === "not_in_material" && q.lacks ? `${said} “${q.lacks}”` : said;
}

/** The research line, with Python's reason after a state that isn't ok; null with none recorded. */
export function researchLine(r: WriterResearch | null | undefined): string | null {
  if (!r) return null;
  const said = RESEARCH[r.state];
  if (said === undefined) return null;
  return r.state !== "ok" && r.reason ? `${said} ${r.reason}` : said;
}

/** Whether a card shows its research state: the company side's reasons, and YC's card always. */
export function showsResearch(q: WrittenQuestion): boolean {
  return cardOf(q) === "yc" || (q.reason !== null && q.reason !== undefined && RESEARCH_BESIDE.has(q.reason));
}

/** A draft's mark, title and sentence, with the words Haiku named after "Part of this is yours"; null with none. */
export function markOf(q: WrittenQuestion): { kind: "company_only" | "part_yours"; title: string; line: string; lacks: string | null } | null {
  if (q.mark !== "company_only" && q.mark !== "part_yours") return null;
  const [title, line] = MARKS[q.mark];
  return { kind: q.mark, title, line, lacks: q.mark === "part_yours" ? q.lacks ?? null : null };
}

/** The chosen topic's line: "Chose the project 5, close to thorough monitoring." for a close choice, else
 * "Chose the project 5.", and the section that decided it. */
export function topicLine(c: WriterChoice | null | undefined): { said: string; decided: string } | null {
  if (!c) return null;
  const said = c.close ? `Chose ${c.name}, close to ${c.close.name}.` : `Chose ${c.name}.`;
  return { said, decided: decidedLine(c.section) };
}

/** The interest that opens it, and the close second when there was one. */
export function interestLine(c: WriterChoice | null | undefined): { said: string; close: string | null; decided: string } | null {
  if (!c) return null;
  return { said: `Opens with your interest: “${c.name}”`, close: c.close ? `Close to: “${c.close.name}”` : null,
           decided: decidedLine(c.section) };
}

export function decidedLine(section: DecidedBy): string {
  const s = SECTIONS[section] ?? section;
  return section === "posting" ? `Read from ${s}.` : `${s} decided.`;
}

/** What Copy takes: the text alone, the user's edit where the user made one. */
export function copyText(q: WrittenQuestion): string | null {
  return q.edit?.text ?? q.text ?? null;
}

/** "42 words", the user's edit's count where the user made one. */
export function wordsLine(q: WrittenQuestion): string | null {
  const n = q.edit ? q.edit.words : q.words;
  if (n === undefined || (q.text === null && !q.edit)) return null;
  return `${n} ${n === 1 ? "word" : "words"}`;
}

/** The form's written questions in the order the Form tab draws them: YC's standard question first, above the form's
 * line, then the form's own in its order. */
export function ordered(drafted: readonly WrittenQuestion[]): { yc: WrittenQuestion[]; rest: WrittenQuestion[] } {
  return { yc: drafted.filter((q) => cardOf(q) === "yc"), rest: drafted.filter((q) => cardOf(q) !== "yc") };
}
