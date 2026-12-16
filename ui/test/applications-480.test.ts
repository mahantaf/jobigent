// Implements docs/architecture.md §6 (Proof, the new interface: Applications; issue 480), in jsdom: the Applications
// page's rules from its fixtures: the two lists, a row keeping its place while the page is open, each outcome's count,
// the detail's lines, the Record dialog's preselection and why, when Unsent is offered, and "No change".

import { describe, expect, it } from "vitest";
import {
  type AppRow, canUnsend, counts, droppedLines, historyLines, isFilled, keepOrder, noChange, preselect, recordedNothing,
  sentCall, sentCell, sentLine, sentOrder, traceOf, undatedLine, unsentWords,
} from "../src/pages/applications/model";
import rows from "../sample/applications.json";
import cost from "../sample/applications.{application_id}.cost.json";
import revised from "../sample/applications.{application_id}.cost@revised.json";

const ROWS = rows as unknown as AppRow[];
const by = (id: number) => ROWS.find((r) => r.id === id)!;
const UTC = "UTC";

describe("the lists", () => {
  it("hold the parked forms, and the sent pages newest first", () => {
    expect(ROWS.filter(isFilled).map((r) => r.id)).toEqual([7, 6]);
    expect(sentOrder(ROWS)).toEqual([5, 4, 3, 2, 1]);
    expect(counts(ROWS)).toEqual({ pending: 1, screen: 2, onsite: 1, offer: 0, rejected: 1 });
  });

  it("keep a drawn row's place, a new one first, a gone one left out", () => {
    expect(keepOrder([], [5, 4, 3])).toEqual([5, 4, 3]);
    expect(keepOrder([5, 4, 3], [4, 5, 3])).toEqual([5, 4, 3]);           // a corrected sent date moves nothing
    expect(keepOrder([5, 4, 3], [7, 5, 4, 3])).toEqual([7, 5, 4, 3]);
    expect(keepOrder([5, 4, 3], [4, 3])).toEqual([4, 3]);
  });
});

describe("the detail", () => {
  it("says when it was sent, where it stands and how it went out", () => {
    expect(sentLine(by(5), UTC)).toBe("Sent on Nov 23, 2026");
    expect(sentLine(by(3), UTC)).toBe("Sent Nov 10, 11:12 PM");
    expect(sentLine(by(7), UTC)).toBe("Not sent yet.");
    expect(sentCell(by(5), UTC)).toBe("Nov 23");
    expect(undatedLine(by(2))).toBe("Screen, date not recorded.");
    expect(undatedLine(by(4))).toBeNull();
    expect(historyLines(by(3), UTC)).toEqual(["Moved to onsite on Nov 21, 2026", "Moved to screen on Nov 15, 2026"]);
    expect(sentCall(by(4))).toBe("review_fix");
    expect(droppedLines(by(6))?.reason).toBe("Dropped: The page isn't good enough.");
    expect(traceOf(by(7))?.rows.at(-1)).toEqual({ question: "Pronouns", answer: null, from: "yours at submit" });
  });

  it("offers Unsent on a just-sent page only, until an outcome is recorded", () => {
    expect(ROWS.filter(canUnsend).map((r) => r.id)).toEqual([5]);
    expect(unsentWords("Larkspur Health", "tailored")).toBe("Larkspur Health is back in Ready to send.");
  });

  it("says No change when the outcome route recorded nothing", () => {
    expect(recordedNothing(by(4), by(4), "screen")).toBe(true);
    expect(recordedNothing(by(2), { ...by(2), outcome_history: by(4).outcome_history }, "screen")).toBe(false);
    expect(noChange("screen")).toBe("No change: it's already screen.");
  });
});

describe("the Record dialog", () => {
  it("preselects from what ran on the page and says why", () => {
    expect(preselect(cost, null)).toEqual({ call: "as_is",
      why: "No revise ran on this page, so \"As is\" is chosen. Change it if that is wrong." });
    expect(preselect(revised, null).call).toBe("review_fix");
    expect(preselect(undefined, null)).toEqual({ call: null, why: "Reading what ran on this page." });
    expect(preselect(undefined, "No server.").call).toBeNull();
  });
});
