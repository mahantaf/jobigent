// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md; issue 669), in
// jsdom: a row's review in plain words, "page 92.5, send", with "projected" and "borderline" as words after it and
// never a tag, and no words of its own for a page with no review (its row says "Not reviewed", ui/test/not-reviewed.test.ts).

import { describe, expect, it } from "vitest";
import { type Row, reviewWords } from "../src/pages/tonight/model";
import full from "../sample/tonight.json";

const BASE = (full as unknown as { ready: Row[] }).ready[0]!;
const row = (over: Partial<Row>): Row => ({ ...BASE, ...over });

describe("a row's review in words (issue 669)", () => {
  it("is the score and the verdict, after a comma", () => {
    expect(reviewWords(row({ review_score: 92.5, review_verdict: "send", review_projected: null, review_borderline: false })))
      .toEqual({ score: "92.5", after: ["send"] });
  });

  it("reads a code's underscores as spaces, and says borderline after the verdict", () => {
    expect(reviewWords(row({ review_score: 74, review_verdict: "send_after_fixes" as Row["review_verdict"],
                             review_projected: null, review_borderline: true })))
      .toEqual({ score: "74.0", after: ["send after fixes", "borderline"] });
  });

  it("says projected for a projected score with no review", () => {
    expect(reviewWords(row({ review_score: null, review_verdict: null, review_projected: 78.4, review_borderline: false })))
      .toEqual({ score: "78.4", after: ["projected"] });
  });

  it("is nothing for a page with no review", () => {
    expect(reviewWords(row({ review_score: null, review_verdict: null, review_projected: null, review_borderline: false })))
      .toBeNull();
  });
});
