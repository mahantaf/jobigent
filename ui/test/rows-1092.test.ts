// Implements docs/architecture.md §6 (Proof, the new interface: Tonight and Postings; docs/console/tonight.md,
// docs/console/postings.md), issue 1092: the row links' rules with no browser: the CV's one address, the drawer opened at its form, and the page's review in words.

import { describe, expect, it } from "vitest";
import { cvHref, opensAtForm, pageReviewWords } from "../src/pages/postings/links";

describe("the row links", () => {
  it("the CV's one address, the review in words", () => {
    expect(cvHref(408)).toBe("/api/applications/408/resume");
    expect(pageReviewWords(72.3, "revise")).toBe("page 72.3, revise");
    expect(pageReviewWords(80, "not_send")).toBe("page 80.0, not send");
    expect(pageReviewWords(null, "send")).toBeNull();
    expect(opensAtForm({ from: "row", part: "form" })).toBe(true);
    expect(opensAtForm({ from: "row" })).toBe(false);
  });
});
