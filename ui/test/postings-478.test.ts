// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md), issue 478: the
// Postings page's rules with no browser: the query each tab and view asks, the chips' and More filters' values, a
// header's order, the Link cell, a row's words and what it may offer, and Archive selected's and Triage all's toasts.

import { describe, expect, it } from "vitest";
import type { PostingCounts } from "../src/pages/postings/model";
import {
  NO_FILTERS, NOT_READ_OFF, NOT_READ_TONIGHT, anywayWords, archivedWords, ariaSort, choices, lastPollWords, clicked, filtersOn,
  filtersQuery, linkLabel, linksOf, listQuery, nightReads, offersAnyway, queuedWords, settled, startSize, stateWords,
  verdictChips,
} from "../src/pages/postings/model";

const COUNTS: PostingCounts = {
  verdict: { apply: 3, untriaged: 2 }, state: { discovered: 2, triaged: 3 }, decided_by: { model: 3, none: 2 }, location_read: {}, evidence_read: {},
  added_by: { poller: 5 }, score_check: {}, just_under: 0,
  company: Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`Co ${String(i).padStart(2, "0")}`, 20 - i])),
};

describe("the query", () => {
  it("asks each tab with hide_skip_blocked, the poller's 100 a page and his own 50", () => {
    expect(filtersQuery("poller", NO_FILTERS)).toEqual({ added_by: "poller", hide_skip_blocked: true });
    expect(startSize("poller")).toBe(100);
    expect(startSize("you")).toBe(50);
    expect(listQuery("you", NO_FILTERS, { sort: "added", dir: "desc" }, 2, 50, null))
      .toEqual({ added_by: "you", hide_skip_blocked: true, sort: "added", dir: "desc", page: 2, size: 50 });
  });

  it("asks Skipped by rules for gate 1's skips alone, Dropped by you for what he dropped whatever its verdict, Archived apart", () => {
    expect(filtersQuery("poller", { ...NO_FILTERS, view: "skipped" }))
      .toEqual({ added_by: "poller", decided_by: "gate_1", verdict: "skip" });
    expect(filtersQuery("poller", { ...NO_FILTERS, view: "dropped" }))
      .toEqual({ added_by: "poller", dropped: true });
    expect(stateWords({ state: "rejected", triage_verdict: "skip" }, true)).toBe("dropped by you");
    expect(stateWords({ state: "rejected", triage_verdict: "skip" })).toBe("skipped");
    expect(listQuery("poller", { ...NO_FILTERS, view: "archived" }, { sort: "fit", dir: "desc" }, 1, 100, 7))
      .toMatchObject({ archived: true, open: 7, sort: "fit" });
  });

  it("asks the live view and Archived without hide_skip_blocked while the search holds words, and the other views as without words", () => {
    const words = { ...NO_FILTERS, q: " vantage " };
    expect(filtersQuery("poller", words)).toEqual({ added_by: "poller", q: "vantage" });
    expect(filtersQuery("you", words)).toEqual({ added_by: "you", q: "vantage" });
    expect(filtersQuery("poller", { ...words, verdict: "skip", facets: { company: "Vantage Ledger" } }))
      .toEqual({ added_by: "poller", q: "vantage", verdict: "skip", company: "Vantage Ledger" });
    expect(filtersQuery("poller", { ...NO_FILTERS, q: "  " })).toEqual({ added_by: "poller", hide_skip_blocked: true });
    expect(filtersQuery("poller", { ...NO_FILTERS, facets: { company: "Vantage Ledger" } }))
      .toEqual({ added_by: "poller", hide_skip_blocked: true, company: "Vantage Ledger" });
    for (const view of ["skipped", "dropped"] as const) {
      expect(filtersQuery("poller", { ...words, view })).toEqual({ ...filtersQuery("poller", { ...NO_FILTERS, view }), q: "vantage" });
    }
    expect(filtersQuery("poller", { ...words, view: "archived" })).toEqual({ added_by: "poller", q: "vantage" });
    expect(filtersQuery("poller", { ...NO_FILTERS, view: "archived" })).toEqual({ added_by: "poller", hide_skip_blocked: true });
    expect(filtersQuery("poller", { ...words, view: "dropped" }).hide_skip_blocked).toBeUndefined();
  });

  it("counts the filters on, the search, a verdict, each facet and a view", () => {
    expect(filtersOn({ q: " ", view: "live", verdict: null, facets: {} })).toBe(0);
    expect(filtersOn({ q: "ml", view: "archived", verdict: "apply", facets: { company: "Co 01" } })).toBe(4);
  });
});

describe("the chips", () => {
  it("leave out a zero but the pressed one", () => {
    expect(verdictChips(COUNTS, null).map((c) => c.label)).toEqual(["Apply", "Not read yet"]);
    expect(verdictChips(COUNTS, "consider").map((c) => [c.label, c.count])).toContainEqual(["Consider", 0]);
  });

  it("list companies largest first, the first 10 until expanded, and the pressed one always", () => {
    const first = choices("company", COUNTS, undefined);
    expect(first.shown.map((c) => c.count)).toEqual([20, 19, 18, 17, 16, 15, 14, 13, 12, 11]);
    expect(first.more).toBe(2);
    expect(choices("company", COUNTS, undefined, true).shown).toHaveLength(12);
    expect(choices("company", COUNTS, "Co 11").shown.map((c) => c.value)).toContain("Co 11");
    expect(choices("company", COUNTS, "Gone Inc").shown[0]).toEqual({ value: "Gone Inc", label: "Gone Inc", count: 0, pressed: true });
    expect(choices("decided_by", COUNTS, "gate_1").shown.map((c) => [c.value, c.count]))
      .toEqual([["model", 3], ["gate_1", 0], ["none", 2]]);
  });
});

describe("the order", () => {
  it("sorts a header's first click A to Z, best first or newest first, and reverses it on the second", () => {
    const start = { sort: "added", dir: "desc" } as const;
    expect(clicked(start, "company")).toEqual({ sort: "company", dir: "asc" });
    expect(clicked(start, "fit")).toEqual({ sort: "fit", dir: "desc" });
    expect(clicked(start, "verdict")).toEqual({ sort: "verdict", dir: "asc" });
    expect(clicked(start, "added")).toEqual({ sort: "added", dir: "asc" });
    expect(ariaSort({ sort: "company", dir: "asc" }, "company")).toBe("ascending");
    expect(ariaSort({ sort: "company", dir: "asc" }, "fit")).toBe("none");
  });
});

describe("a row", () => {
  it("labels its links by board, host, location or pasted", () => {
    expect(linkLabel("https://job-boards.greenhouse.io/x/jobs/1")).toBe("Greenhouse");
    expect(linkLabel("https://jobs.lever.co/x/1")).toBe("Lever");
    expect(linkLabel("https://www.example.com/careers/1")).toBe("example.com");
    expect(linksOf({ url: "pasted:ab", links: [{ id: 1, url: "pasted:ab", location: null }] }))
      .toEqual([{ label: "pasted", href: null, title: "A posting you pasted: it has no link" }]);
    expect(linksOf({ url: "https://a.io/1", links: [{ id: 1, url: "https://a.io/1", location: "Austin, TX" },
                                                    { id: 2, url: "https://a.io/2", location: null }] }).map((l) => l.label))
      .toEqual(["Austin, TX", "a.io"]);
  });

  it("offers no tick or Archive once applied or sent", () => {
    expect(settled({ state: "applied", sent: false })).toBe(true);
    expect(settled({ state: "tailored", sent: true })).toBe(true);
    expect(settled({ state: "triaged", sent: false })).toBe(false);
  });

  it("offers Tailor anyway on a rejected skip that is neither archived nor a copy, and on a knockout, each in its words", () => {
    const skip = { state: "rejected", triage_verdict: "skip", archived_at: null, copy_of: null, knockout: {} } as const;
    expect(offersAnyway(skip)).toBe(true);
    expect(offersAnyway({ ...skip, triage_verdict: "blocked" })).toBe(false);
    expect(offersAnyway({ ...skip, triage_verdict: "consider" })).toBe(false);     // one the user dropped: Restore's
    expect(offersAnyway({ ...skip, state: "triaged" })).toBe(false);
    expect(offersAnyway({ ...skip, archived_at: "2026-12-01T00:00:00Z" })).toBe(false);
    expect(offersAnyway({ ...skip, copy_of: 7 })).toBe(false);
    const knocked = { ...skip, state: "triaged", triage_verdict: "apply", knockout: { items: [{ why: "8+ years", quote: "8+" }] } } as const;
    expect(offersAnyway(knocked)).toBe(true);
    expect(anywayWords(skip).line).toBe("Triage skipped this posting. It goes back to triaged, kept, and is tailored now.");
    expect(anywayWords(skip).queued).toBe("Tailoring queued past the skip.");
    expect(anywayWords(knocked).line).toBe("A must-have this posting asks for is missing from your record.");
    expect(anywayWords(knocked).queued).toBe("Tailoring queued past the knockout.");
  });

  it("says whether tonight's run reads it", () => {
    expect(nightReads({ added_by: "you" }, { on: true, nightPoller: false })).toBe(true);
    expect(nightReads({ added_by: "poller" }, { on: true, nightPoller: false })).toBe(false);
    expect(nightReads({ added_by: "poller" }, { on: false, nightPoller: true })).toBe(false);
    expect(NOT_READ_TONIGHT).toBe("Not read yet. Tonight's run reads it, or read it now.");
    expect(NOT_READ_OFF).toBe("Not read yet. Read it now.");
  });
});

describe("the last poll's line", () => {
  it("reads each case", () => {
    const poll = { finished_at: "2026-11-25T09:12:00Z", polled: 31, new: 1240, gate_1: { blocked: 3, skipped: 815, passed: 422 } };
    const now = new Date("2026-11-25T20:00:00Z");
    expect(lastPollWords({ last_poll: null }, now)).toBe("No poll has run yet.");
    expect(lastPollWords({ last_poll: poll }, now)).toMatch(/^Last poll Nov 25 at .*: 31 companies polled, 1,240 new postings, 422 passed the free rules\.$/);
    expect(lastPollWords({ last_poll: { ...poll, polled: 1, new: 1, gate_1: null } }, now))
      .toMatch(/: 1 company polled, 1 new posting; gate 1 runs with their triage\.$/);
    // a poll of last year says its year (issue 2360)
    expect(lastPollWords({ last_poll: poll }, new Date("2027-01-02T20:00:00Z"))).toMatch(/^Last poll Nov 25, 2026 at .*: 31 companies polled, /);
  });
});

describe("the toasts", () => {
  it("say how many were archived and each refusal in its own words", () => {
    const names = new Map([[1, "Acme"], [2, "Beta"]]);
    expect(archivedWords(2, [], names)).toBe("Archived 2 postings. Archived lists them.");
    expect(archivedWords(0, [{ id: 2, said: "It was sent." }], names)).toBe("1 posting not archived. Beta: It was sent.");
    expect(queuedWords({ queued: 3, skipped: 1 })).toBe("Queued 3 triages. 1 was no longer waiting, left as they are.");
  });
});
