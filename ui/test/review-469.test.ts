// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; issue 469), in jsdom: each
// engine's Scorecard narrowed by its own code and drawn row by row (v1 its factors, penalties and gut call; v2 its
// gates, split votes, flags, earlier rules and what it reports; typed its summary copies and neither factors nor
// penalties); "page 81.2" and "projected" wherever a projected score shows; a fix already true of the page never
// listed and one that lowers the score never a top fix; the three states, not reviewed, running and stopped; and no
// ID on screen. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import {
  ALL_DONE, NEW_PAGE_LINE, NO_CARD, NO_FIXES, ROWS, RUNNING_WORDS, STOPPED, alreadyTrue, cardOf, keysOf, lowers,
  lowerWords, pageScore, printedOf, stateOf, topFixes, waitingWords,
} from "../src/pages/workspace/review";
import { NOT_REVIEWED } from "../src/pages/tonight/NotReviewed";
import { ReviewTab } from "../src/pages/workspace/ReviewTab";
import base from "../sample/applications.{application_id}.json";
import compare from "../sample/applications.{application_id}@compare.json";
import none from "../sample/applications.{application_id}@review.json";
import fresh from "../sample/applications.{application_id}@review-new.json";
import running from "../sample/applications.{application_id}@review-running.json";
import stopped from "../sample/applications.{application_id}@review-stopped.json";
import typed from "../sample/applications.{application_id}@review-typed.json";
import v1 from "../sample/applications.{application_id}@review-v1.json";
import v2 from "../sample/applications.{application_id}@review-v2.json";
import working from "../sample/applications.{application_id}@working.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const R = (x: unknown) => x as unknown as Read;
const ID = /\b(?:[BSXRFTQ]\d+[a-z]?|[A-Z]{1,2}\d+b?)\b/;

let root: Root | null = null;
let box: HTMLElement | null = null;
const opened: string[] = [];

function draw(read: Read): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(ReviewTab, { read, openTab: (t: string) => { opened.push(t); } }))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  opened.length = 0;
});

/** Every card key the fixture's engine records and the fixture fills, so the tab must draw it. */
function filled(read: Read): string[] {
  const card = read.review!.scorecard as Record<string, unknown>;
  return ROWS[read.review!.engine].filter((k) => {
    const v = card[k];
    return v !== null && v !== undefined && v !== "" && v !== false && !(Array.isArray(v) && v.length === 0)
      && k !== "verdict";
  });
}

describe("each engine's Scorecard", () => {
  it("narrows each engine to its own rows", () => {
    const t = cardOf(R(typed).review)!;
    expect(t.engine).toBe("typed");
    expect("factors" in t).toBe(false);
    expect(t.engine === "typed" && t.summaryCopy).toContain("summary sentence");
    const two = cardOf(R(v2).review)!;
    expect(two.engine === "v2" && [two.most, two.gates.length, two.earlierRules]).toEqual([90, 1, true]);
    const one = cardOf(R(v1).review)!;
    expect(one.engine === "v1" && one.gut).toContain("Gut call");
    expect(cardOf(R(base).review)).toBeNull();                       // a review that kept no Scorecard
    expect(cardOf({ ...R(typed).review!, scorecard: { score: "high", fixes: [{ do: 3 }], required: "x" } })).toMatchObject(
      { score: null, fixes: [], required: [] });                       // what isn't its shape is left out, never drawn
  });

  for (const [name, fixture] of [["typed", typed], ["v2", v2], ["v1", v1]] as const) {
    it(`draws every row a ${name} review has, and no ID`, () => {
      const read = R(fixture);
      const body = draw(read);
      expect(body.querySelector("[data-tab-body=review]")!.getAttribute("data-engine")).toBe(name);
      for (const key of filled(read)) {
        expect(body.querySelector(`[data-row~=${key}]`), key).not.toBeNull();
      }
      expect(body.textContent).not.toMatch(ID);
      expect(body.textContent).not.toContain("—");
    });
  }

  it("a typed review draws neither factors nor penalties; a v2 review no gut call; a v1 review no gates", () => {
    expect(draw(R(typed)).querySelector("[data-row=factors], [data-row=penalties], [data-row=gut]")).toBeNull();
    act(() => root?.unmount()); box?.remove();
    expect(draw(R(v2)).querySelector("[data-row=gut]")).toBeNull();
    act(() => root?.unmount()); box?.remove();
    expect(draw(R(v1)).querySelector("[data-row=gates], [data-row=reported], [data-row=summary_copy]")).toBeNull();
  });

  it("the score is 'page 81.2', the verdict in words with what it means, the flag beside it", () => {
    const body = draw(R(typed));
    expect(body.querySelector("[data-row=score]")!.textContent).toBe("page 81.2");
    expect(body.querySelector("[data-row=verdict] .pill")!.textContent).toBe("Send it");
    expect(body.querySelector("[data-means]")!.textContent).toBe("The page is ready to go out as it stands.");
    expect(body.querySelector("[data-flag]")!.textContent).toBe("Says it does not sponsor visas");
    expect([...body.querySelectorAll("[data-row=required] [data-requirement]")].map((r) => r.getAttribute("data-where")))
      .toEqual(["a bullet", "a bullet", "summary or skills only"]);
  });

  it("a v2 review made under earlier rules says so", () => {
    const body = draw(R(v2));
    expect(body.querySelector("[data-row~=earlier_rules]")!.textContent).toContain("Made under earlier rules");
    expect(body.querySelector("[data-row=most]")!.textContent).toBe("of 90: the title is a screen, not scored");
  });

  it("prints hostile text as text, wherever the card's words go", () => {
    const bad = "<img src=x onerror=alert(1)>";
    const read = R(v1);
    const card = read.review!.scorecard as Record<string, unknown>;
    const hostile = {
      ...card, gut: bad, title: bad, level: bad, rescored: bad, gaps: [bad], must_haves: [bad], penalties: bad,
      factors: [{ factor: bad, points: bad, detail: { lines: [bad], cols: [["x", bad]], rows: [{ x: bad }], note: bad } }],
      required: [{ requirement: bad, where: bad, evidence: bad }], screening: [{ requirement: bad, met: bad, detail: bad }],
      fixes: [{ do: bad, where: bad, bullet: bad, full: [{ label: bad, text: bad }], why: bad, effect: bad }],
      checks: bad, checks_detail: { lines: [bad], cols: [], rows: [], note: bad },
    };
    const body = draw({ ...read, review: { ...read.review!, scorecard: hostile, flags_said: [bad] } });
    expect(body.querySelector("img")).toBeNull();
    expect(body.textContent!.split(bad).length - 1).toBeGreaterThanOrEqual(15);
    expect(body.querySelector("input[type=checkbox]")).toBeNull();     // the review only reads: no tick box
  });

  it("a review with no Scorecard shows its score and says it kept nothing more", () => {
    const body = draw(R(base));
    expect(body.querySelector("[data-row=score]")!.textContent).toBe("page 81.2");
    expect(body.querySelector("[data-no-card]")!.textContent).toBe(NO_CARD);
  });
});

describe("top fixes", () => {
  it("a fix already true of the page is never listed, and one that lowers the score is Revise's", () => {
    const read = R(typed);
    const card = cardOf(read.review)!;
    const { top, done, lower } = topFixes(card, read);
    expect([top.map((f) => f.do), done, lower]).toEqual([["Swap", "Move"], 1, 1]);
    expect(top[0]!.shown).toMatch(/^\+2\.4 points/);                  // Revise's projection, not "not estimated"
    const body = draw(read);
    expect(body.querySelectorAll("[data-fix]").length).toBe(2);
    expect(body.textContent).not.toContain("Moved the test suite to run in parallel across 8 workers, so a pull request waits");
    expect(body.querySelector("[data-lower]")!.textContent).toBe(lowerWords(1));
    (body.querySelector("[data-revise-with]") as HTMLButtonElement).click();
    expect(opened).toEqual(["revise"]);
  });

  it("an add is done when its bullet prints, a drop when its bullet's bank ID doesn't", () => {
    const printed = printedOf(R(typed));
    const keys = keysOf(R(typed));
    const linter = "Wrote a linter for configuration files that 300 repositories run in their CI.";
    const fix = (does: string, words: string, drops: string | null = null) => ({ do: does, full: [{ label: "", text: words }], drops });
    expect(alreadyTrue(fix("Add", linter), printed, keys)).toBe(true);
    expect(alreadyTrue(fix("Drop", linter, "Z9"), printed, keys)).toBe(true);               // its ID is off the page
    expect(alreadyTrue(fix("Drop", "The bank's longer wording.", "Q1"), printed, keys)).toBe(false);   // printed, in other words
    expect(alreadyTrue(fix("Drop", "A bullet the page never printed."), printed, keys)).toBe(false);   // no ID: can't be told
    expect(alreadyTrue(fix("Move", "Anything."), printed, keys)).toBe(false);
    expect(alreadyTrue(fix("Add", "Anything."), new Set(), new Set())).toBe(false);
    expect(alreadyTrue(fix("Drop", "Anything.", "Z9"), new Set(), new Set())).toBe(false);  // a page with no view
    expect(lowers("−1.8 points: takes out")).toBe(true);
    expect(lowers("-0.4 points")).toBe(true);
    expect(lowers("+2.4 points")).toBe(false);
    expect(lowers("no change: ...")).toBe(false);
    expect(lowers("up to +3.3 points; up to -2.0 points if ...")).toBe(false);
  });

  it("with every fix on the page it says none are left; with none listed, so", () => {
    const read = R(typed);
    const card = cardOf(read.review)!;
    const onlyDone = { ...card, fixes: card.fixes.filter((f) => f.do === "Add") };
    expect(topFixes(onlyDone, read)).toMatchObject({ top: [], done: 1, lower: 0 });
    const body = draw({ ...read, review: { ...read.review!, scorecard: { ...(read.review!.scorecard as object), fixes: [onlyDone.fixes[0]] } } });
    expect(body.querySelector("[data-no-fixes]")!.textContent).toBe(ALL_DONE);
    act(() => root?.unmount()); box?.remove();
    const empty = draw({ ...read, review: { ...read.review!, scorecard: { ...(read.review!.scorecard as object), fixes: [] } } });
    expect(empty.querySelector("[data-no-fixes]")!.textContent).toBe(NO_FIXES);
  });

  it("a sent page offers no Revise", () => {
    const body = draw({ ...R(typed), submitted_at: "2026-11-20T18:00:00Z" });
    expect(body.querySelector("[data-revise-with]")).toBeNull();
  });
});

describe("projected", () => {
  it("says projected wherever a projected score shows", () => {
    expect(pageScore(84, true)).toBe("page 84.0 projected");
    expect(waitingWords(R(compare))).toBe("A revised page is waiting: page 84.0 projected. No review has read it yet.");
    const body = draw(R(compare));
    expect(body.querySelector("[data-waiting]")!.textContent).toContain("page 84.0 projected");
    act(() => root?.unmount()); box?.remove();
    const page = draw(R(fresh));
    expect(page.querySelector("[data-projected-new]")!.textContent).toBe(NEW_PAGE_LINE);
    act(() => root?.unmount()); box?.remove();
    expect(draw(R(typed)).querySelector("[data-row=projected]")!.textContent).toContain("Projected before the revise");
  });
});

describe("the three states", () => {
  it("not reviewed: Review and its price, not the header's button (issue 2019)", () => {
    expect(stateOf(R(none)).state).toBe("none");
    const body = draw(R(none));
    expect(body.querySelector("[data-review=none] h3")!.textContent).toBe(NOT_REVIEWED);
    expect(body.querySelector("[data-review=none] [data-review-ask]")!.textContent).toBe("Review");
    expect(body.textContent).not.toContain("The header's button runs it and asks first.");
  });

  it("a review running: a moving bar and a sentence, the last review below it", () => {
    expect(stateOf(R(running)).state).toBe("running");
    const body = draw(R(running));
    const bar = body.querySelector("[role=progressbar]")!;
    expect(bar.hasAttribute("aria-valuenow")).toBe(false);
    expect(body.querySelector(".job-words")!.textContent).toBe(RUNNING_WORDS.running);
    expect(body.querySelector("[data-row=score]")!.textContent).toBe("page 81.2");
    act(() => root?.unmount()); box?.remove();
    const first = draw(R(working));                                     // the first review, running, with none before it
    expect(first.querySelector("[role=progressbar]")).not.toBeNull();
    expect(first.querySelector("[data-review=none]")).toBeNull();
  });

  it("a review that stopped: its words and Review again, which asks first", () => {
    expect(stateOf(R(stopped)).state).toBe("stopped");
    const body = draw(R(stopped));
    expect(body.querySelector("[data-review-job=stopped] .ws-said")!.textContent).toBe(STOPPED);
    act(() => (body.querySelector("[data-review-again]") as HTMLButtonElement).click());
    expect(document.querySelector("dialog[data-k=ask]")?.textContent ?? "").toContain("Run the review again for Larkspur Health?");
  });
});
