// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; docs/console/workspace.md), in
// jsdom: what the Review tab reads from the review as stored. A drop is done only when its bullet's bank ID is off the
// page, however the stored fix names it (its own ID, a bank ID, the review's key or the bullet's first words), and is
// still listed when the page prints that bullet in other words; a repeat dropped for a credential line has its row and
// says why; and the flags and gaps show a posting's words without their escapes, in the tab and in the review's
// comments. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import { ReviewComments } from "../src/pages/workspace/ReviewComments";
import { ReviewTab } from "../src/pages/workspace/ReviewTab";
import { CREDENTIAL, cardOf, topFixes } from "../src/pages/workspace/review";
import typed from "../sample/applications.{application_id}@review-typed.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const LINTER = "Wrote a linter for configuration files that 300 repositories run in their CI.";   // Q1, as the bank has it
const ROWS = [{ id: "B1", bullet_id: "F1", start: "Built a build cache for a" },
              { id: "B6", bullet_id: "Q1", start: "Wrote a linter for configuration files" }];

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(el: ReactElement): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, el)));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

/** The typed fixture with one fix, a drop of Q1 stored as `fix`, on a page that prints Q1 as `printed`, or not at all. */
function dropping(fix: Json, printed: string | null, stored: Json = {}): Read {
  const read = structuredClone(typed) as Json;
  read.fixes = { ...read.fixes, rows: [] };
  read.review.scorecard.fixes = [{ do: "Drop", where: "Projects", bullet: "'Wrote a linter...'",
                                   full: [{ label: "", text: LINTER }], why: "", effect: "" }];
  read.review.stored = { corrected: { bullets: ROWS, fixes: [{ rank: 2, action: "gap", target: "" }, { rank: 1, action: "drop", ...fix }] }, ...stored };
  for (const s of read.page.sections) for (const r of s.roles) {
    r.bullets = r.bullets.flatMap((b: Json) => (b.key !== "Q1" ? [b] : printed === null ? [] : [{ ...b, text: printed }]));
  }
  return read as unknown as Read;
}

const told = (read: Read) => {
  const { top, done } = topFixes(cardOf(read.review)!, read);
  return { listed: top.length, done };
};

describe("a drop is told by its bullet's bank ID", () => {
  const ways: [string, Json][] = [
    ["its own ID", { target: "the linter", target_id: "Q1" }],
    ["a bank ID", { target: "Q1" }],
    ["the review's key", { target: "B6" }],
    ["its first words", { target: "'Wrote a linter for configuration files that...'" }],
    ["fewer words than the review kept", { target: "Wrote a linter" }],
  ];
  for (const [how, fix] of ways) {
    it(`named by ${how}: listed while the page prints the bullet, trimmed or not, and done once it is off`, () => {
      expect(told(dropping(fix, LINTER))).toEqual({ listed: 1, done: 0 });
      expect(told(dropping(fix, "Wrote a linter 300 repositories run."))).toEqual({ listed: 1, done: 0 });
      expect(told(dropping(fix, null))).toEqual({ listed: 0, done: 1 });
    });
  }

  it("reads the words against the whole bullets the review kept, so one of two that open alike is never guessed", () => {
    const view = { bullets: [{ key: "B1", id: "F1", text: "Wrote a linter for shell scripts." }, { key: "B6", id: "Q1", text: LINTER }] };
    expect(told(dropping({ target: "Wrote a linter for configuration" }, null, { view }))).toEqual({ listed: 0, done: 1 });
    expect(told(dropping({ target: "Wrote a linter for" }, null, { view }))).toEqual({ listed: 1, done: 0 });
  });

  it("a drop that names no bullet, or a review whose fixes don't line up with the card's, is never taken as done", () => {
    expect(told(dropping({ target: "a bullet nobody wrote" }, null))).toEqual({ listed: 1, done: 0 });
    expect(told(dropping({}, null, { corrected: { bullets: ROWS, fixes: [] } }))).toEqual({ listed: 1, done: 0 });
  });

  it("the tab draws the drop of a trimmed bullet", () => {
    const body = draw(h(ReviewTab, { read: dropping({ target: "Q1" }, "Wrote a linter 300 repositories run."), openTab: () => {} }));
    expect(body.querySelector("[data-fix='0']")!.textContent).toContain("Drop");
    expect(body.querySelector("[data-no-fixes]")).toBeNull();
  });
});

describe("a repeat dropped for a credential line", () => {
  it("has its row, both bullets by their first words and why; none without one", () => {
    const read = structuredClone(typed) as Json;
    read.review.stored = { computed: { credential_pairs: [
      { ids: ["Q1", "G10"], texts: [LINTER, "Four papers on program analysis, one award."] }, { ids: ["Q1"], texts: [LINTER] }] } };
    const body = draw(h(ReviewTab, { read: read as unknown as Read, openTab: () => {} }));
    const lines = [...body.querySelectorAll("[data-row=credential_pairs] li")].map((x) => x.textContent);
    expect(lines).toEqual([`'Wrote a linter for configuration...' and 'Four papers on program analysis,...' were listed as `
      + `repeating one achievement, not counted: ${CREDENTIAL}.`]);
    act(() => root?.unmount()); box?.remove();
    expect(draw(h(ReviewTab, { read: typed as unknown as Read, openTab: () => {} })).querySelector("[data-row=credential_pairs]")).toBeNull();
  });
});

describe("a posting's words in the flags and gaps", () => {
  it("show each escaped mark without its backslash, in the comments and in the tab", () => {
    const read = structuredClone(typed) as Json;
    read.review.flags_said = ["Asks for R\\&D work"];
    read.fixes.gap_lines = ["Nothing on the page or in the bank proves '\\- 50\\% travel'."];
    for (const el of [h(ReviewComments, { read: read as unknown as Read }), h(ReviewTab, { read: read as unknown as Read, openTab: () => {} })]) {
      const body = draw(el);
      expect(body.textContent).toContain("Asks for R&D work");
      expect(body.textContent).toContain("proves '- 50% travel'.");
      expect(body.textContent).not.toContain("\\");
      act(() => root?.unmount()); box?.remove();
    }
  });
});
