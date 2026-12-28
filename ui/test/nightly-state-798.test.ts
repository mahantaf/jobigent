// Implements docs/architecture.md §6 (Proof, the new interface: The queries; Postings; docs/console/postings.md), issue
// 798: Postings reads the night's switch, GET /api/nightly, under a key of its own, never Tonight's whole page, so
// Tonight's first visit after Postings is never already cached and still shows its grey blocks.

import { describe, expect, it } from "vitest";
import { QUERIES, queryOptions } from "../src/api/queries";

describe("Postings' read of tonight's run", () => {
  it("has its own key under tonight and Tonight's refresh, and reads the night's switch alone", () => {
    expect(QUERIES.nightlyState.key).toEqual(["tonight", "nightly-state"]);
    expect(QUERIES.nightlyState.key.join("/")).not.toBe(QUERIES.tonight.key.join("/"));
    const { key: _own, ...state } = QUERIES.nightlyState;
    const { key: _theirs, ...tonight } = QUERIES.tonight;
    expect(state).toEqual({ ...tonight, path: "/api/nightly" });
  });

  it("is cached apart from Tonight's: a reply under one is never the other's", () => {
    expect(queryOptions("nightlyState").queryKey).toEqual(["tonight", "nightly-state"]);
    expect(queryOptions("tonight").queryKey).toEqual(["tonight"]);
  });
});
