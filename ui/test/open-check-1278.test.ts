// Implements docs/architecture.md §6 (Proof: Postings, Tonight's rows and the drawer) and §2.3 (Is it still open,
// issue 1278): the open check's words beside a posting.

import { describe, expect, it } from "vitest";
import { openCheckWords } from "../src/pages/postings/OpenCheck";

const NOW = new Date("2026-12-17T18:00:00Z");
const base = { open_result: null, open_checked_at: null, closed_at: null, open_unknowns: 0 } as const;

describe("openCheckWords", () => {
  it("says nothing before the first check", () => {
    expect(openCheckWords(base, NOW)).toBeNull();
  });
  it("says when a posting was found closed, and that an applied one stays", () => {
    const closed = { ...base, open_result: "closed", open_checked_at: "2026-12-16T09:30:00Z", closed_at: "2026-12-15T09:30:00Z" } as const;
    expect(openCheckWords(closed, NOW)).toBe("Closed: the open check found it gone on Dec 15.");
    expect(openCheckWords({ ...closed, state: "applied" }, NOW)).toBe(
      "Closed: the open check found it gone on Dec 15. You applied, so it stays as it is.");
  });
  it("says an open read and an unknown one with its nights in a row", () => {
    const at = "2026-12-16T09:30:00Z";
    expect(openCheckWords({ ...base, open_result: "open", open_checked_at: at }, NOW)).toBe("Still open when checked on Dec 16.");
    expect(openCheckWords({ ...base, open_result: "unknown", open_checked_at: at, open_unknowns: 3 }, NOW)).toBe(
      "The open check couldn't tell whether it is open on Dec 16 (3 nights in a row).");
  });
});
