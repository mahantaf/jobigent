// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, A review's verdict in a
// line). A review's verdict as one word inside a line, the same word on every page: send, revise, hold. The stored
// value stays `park`, and so do the API's values and the filters'; only what is drawn changes (issue 2348). The Review
// tab's pill has words of its own (workspace/review.ts's VERDICT_WORDS), and the Scorecard's lines take theirs from
// verify/scorecard.py's VERDICT_WORDS, the same three.

/** Each stored verdict's word. */
export const REVIEW_WORDS: Readonly<Record<string, string>> = { send: "send", revise: "revise", park: "hold" };

/** A verdict's word in a line; a value with no word of its own, a triage's in the job log included, as it is, its
 * underscores read as spaces. */
export function verdictWord(verdict: string): string {
  return REVIEW_WORDS[verdict] ?? verdict.replaceAll("_", " ");
}
