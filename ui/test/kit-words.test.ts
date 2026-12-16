// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question and One local time; the
// parity audit's F3, issue 933): the Ask's price says "Under a cent" for a bound under half a cent, never "$0.00", in
// one figure, in a range and in a pile's price; and the one local time function, read from ISO and from SQLite's UTC,
// in the browser's zone or a test's, a calendar day never moved by the zone, a date field's day, and nothing for a
// time it can't read.

import { describe, expect, it } from "vitest";
import { CENT, boundWords, pileQuote, priceWords, quoteOf } from "../src/kit/paid";
import { calendarDay, localDate, localTime, parseTime } from "../src/kit/time";
import type { components } from "../src/api/schema";

type Estimate = components["schemas"]["Estimate"];

function estimate(over: Partial<Estimate>): Estimate {
  return { jobs: 12, cost: 0.003, seconds: 20, low: 0.002, high: 0.004, n: 12, noun_said: "triage", nouns_said: "triages",
           ...over };
}

describe("Under a cent", () => {
  it("says Under a cent for a whole price under half a cent, and still sends the quote", () => {
    const q = quoteOf(estimate({}));
    expect(q.figure).toBe("Under a cent");
    expect(q.figure).not.toContain("$0.00");
    expect(q.quoted).toEqual({ low: 0.002, high: 0.004 });
  });

  it("says it for the low bound alone, and dollars from half a cent up", () => {
    expect(quoteOf(estimate({ low: 0.001, high: 0.02 })).figure).toBe("Under a cent to $0.02");
    expect(boundWords(CENT)).toBe("$0.01");
    expect(boundWords(0.0049)).toBe("Under a cent");
    expect(boundWords(0)).toBe("Under a cent");
    expect(priceWords(0.22, 0.27)).toBe("$0.22 to $0.27");
  });

  it("says it in a pile's price, the figure and the price each", () => {
    const pile = pileQuote(estimate({}), 1);
    expect(pile.figure).toBe("Under a cent");
    expect(pile.line).toBe("1 goes to the model, at under a cent each: the middle half of your last 12 triages.");
    expect(pileQuote(estimate({}), 10).figure).toBe("$0.02 to $0.04");
  });
});

describe("one local time", () => {
  it("reads ISO and SQLite's UTC alike, in the zone asked", () => {
    const options = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" } as const;
    expect(localTime("2026-11-28T17:12:00Z", options, "America/Los_Angeles")).toBe("Nov 28, 9:12 AM");
    expect(localTime("2026-11-28 17:12:00", options, "America/Los_Angeles")).toBe("Nov 28, 9:12 AM");
    expect(localTime("2026-11-28T17:12:00Z", { hour: "numeric", minute: "2-digit" }, "UTC")).toBe("5:12 PM");
  });

  it("gives nothing for no time or one it can't read", () => {
    expect(localTime(null, { hour: "numeric" })).toBeNull();
    expect(localTime("", { hour: "numeric" })).toBeNull();
    expect(localTime("not a time", { hour: "numeric" })).toBeNull();
    expect(parseTime("soon")).toBeNull();
    expect(localDate("soon")).toBe("");
  });

  it("keeps a calendar day on its day, and gives a date field's day in the zone", () => {
    expect(calendarDay("2026-11-23")).toBe("Nov 23");
    expect(calendarDay("someday")).toBe("someday");
    expect(localDate("2026-11-03T06:00:00Z", "America/Los_Angeles")).toBe("2026-11-02");
    expect(localDate("2026-11-03T06:00:00Z", "UTC")).toBe("2026-11-03");
  });
});
