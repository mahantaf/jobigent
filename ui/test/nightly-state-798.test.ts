// Implements docs/architecture.md §6 (Proof, the new interface: The queries; Postings; docs/console/postings.md), issue
// 798: Postings reads GET /api/tonight under a key of its own, never Tonight's, with the same path and refresh, so
// Tonight's first visit after Postings is never already cached and still shows its grey blocks.

import { describe, expect, it } from "vitest";
import { QUERIES, queryOptions } from "../src/api/queries";

describe("Postings' read of tonight's run", () => {
  it("has its own key under tonight, the same path and the same refresh as Tonight's", () => {
    expect(QUERIES.nightlyState.key).toEqual(["tonight", "nightly-state"]);
    expect(QUERIES.nightlyState.key.join("/")).not.toBe(QUERIES.tonight.key.join("/"));
    const { key: _own, ...state } = QUERIES.nightlyState;
    const { key: _theirs, ...tonight } = QUERIES.tonight;
    expect(state).toEqual(tonight);
  });

  it("is cached apart from Tonight's: a reply under one is never the other's", () => {
    expect(queryOptions("nightlyState").queryKey).toEqual(["tonight", "nightly-state"]);
    expect(queryOptions("tonight").queryKey).toEqual(["tonight"]);
  });
});
