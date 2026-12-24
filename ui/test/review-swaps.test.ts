// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; docs/console/workspace.md), in
// jsdom: a swap is done only when its bullet coming in prints and the bank ID of the one going out is off the page, so
// one the page still prints trimmed or rewritten keeps its swap listed. Recorded fixtures, no network.

import { describe, expect, it } from "vitest";
import type { Read } from "../src/pages/workspace/model";
import { cardOf, topFixes } from "../src/pages/workspace/review";
import typed from "../sample/applications.{application_id}@review-typed.json";

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const LINTER = "Wrote a linter for configuration files that 300 repositories run in their CI.";   // Q1, as the bank has it
const COMING = "Cut the nightly build from 40 to 12 minutes.";
const ROWS = [{ id: "B6", bullet_id: "Q1", start: "Wrote a linter for configuration files" }];

/** The typed fixture with one fix, Q1 swapped for Q9 as stored with `target`, on a page printing Q1 as `going` and Q9
 * as `coming`, each null when it isn't there. */
function swapping(target: Json, going: string | null, coming: string | null): Read {
  const read = structuredClone(typed) as Json;
  read.fixes = { ...read.fixes, rows: [] };
  read.review.scorecard.fixes = [{ do: "Swap", where: "Projects", bullet: "'Wrote a linter...' for 'Cut the...'", why: "", effect: "",
                                   full: [{ label: "Going out", text: LINTER }, { label: "Coming in", text: COMING }] }];
  read.review.stored = { corrected: { bullets: ROWS, fixes: [{ rank: 1, action: "swap", with: "Q9", ...target }] } };
  for (const s of read.page.sections) for (const r of s.roles) {
    r.bullets = r.bullets.flatMap((b: Json) => (b.key !== "Q1" ? [b]
      : [...(going === null ? [] : [{ ...b, text: going }]), ...(coming === null ? [] : [{ ...b, key: "Q9", text: coming }])]));
  }
  return read as unknown as Read;
}

const told = (read: Read) => {
  const { top, done } = topFixes(cardOf(read.review)!, read);
  return { listed: top.length, done };
};

describe("a swap", () => {
  for (const target of [{ target_id: "Q1" }, { target: "B6" }, { target: "Wrote a linter for configuration files" }]) {
    it(`named by ${JSON.stringify(target)} is listed while its outgoing bullet prints, in any words, and done once it is off`, () => {
      expect(told(swapping(target, LINTER, COMING))).toEqual({ listed: 1, done: 0 });
      expect(told(swapping(target, "Wrote a linter 300 repositories run.", COMING))).toEqual({ listed: 1, done: 0 });
      expect(told(swapping(target, null, COMING))).toEqual({ listed: 0, done: 1 });
      expect(told(swapping(target, null, null))).toEqual({ listed: 1, done: 0 });     // nothing came in
    });
  }

  it("whose outgoing bullet the stored review doesn't name is never taken as done", () => {
    expect(told(swapping({ target: "a bullet nobody wrote" }, null, COMING))).toEqual({ listed: 1, done: 0 });
  });
});
