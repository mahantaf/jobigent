// Implements docs/architecture.md §6 (Proof, the new interface: Postings and Tonight's rows; docs/console/postings.md,
// docs/console/tonight.md). What a Postings row and a Tonight row open with no model call, as plain rules with no React
// (issue 1092, Robin's review of Dec 6, items 6, 9 and 11; the job page is JobPage.tsx, issue 1091): the CV, the page tailored for the posting, opened or downloaded from GET /api/applications/{id}/resume; the
// form questions, the posting's drawer opened at its Form questions block; and the page's review in plain words.

import { verdictWord } from "../../kit/verdict";

/** The CV's address: the application's page as a PDF, the one address every page is served from (issue 381). */
export function cvHref(applicationId: number): string {
  return `/api/applications/${applicationId}/resume`;
}

/** The words of the row's links, their hovers and the menu's Download the CV. */
export const CV = "CV";
export const CV_HOVER = "The page tailored for this posting, as a PDF in a new tab";
export const DOWNLOAD_CV = "Download the CV";
export const QUESTIONS = "Questions";
export const QUESTIONS_HOVER = "The form's questions and their drafts, in the posting's panel";

/** The drawer's part a row's Questions opens it at, carried in the address's state. */
export const FORM_PART = "form";

/** Whether the address's state asks the drawer to open at its Form questions. */
export function opensAtForm(state: unknown): boolean {
  return typeof state === "object" && state !== null && (state as { part?: unknown }).part === FORM_PART;
}

/** The page's review in plain words, as Tonight says it: "page 78.4, send"; null with no review. */
export function pageReviewWords(score: number | null | undefined, verdict: string | null | undefined): string | null {
  if (score === null || score === undefined) return null;
  return [`page ${score.toFixed(1)}`, verdict ? verdictWord(verdict) : null].filter(Boolean).join(", ");
}

/** Download the CV: the PDF saved under the name the server gives it, with no page change. */
export function downloadCv(applicationId: number): void {
  const a = document.createElement("a");
  a.href = cvHref(applicationId);
  a.download = "";
  a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
}
