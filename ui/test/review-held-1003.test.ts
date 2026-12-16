// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review) and §2.6 (The review, typed:
// Held over the send line; issue 1003), in jsdom: a stored review over the send line whose verdict is revise shows,
// beside its score, why in Python's words (the Scorecard's `held`), in place of what revise means; a page with no
// `held` keeps what its verdict means. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import { VERDICT_WORDS, cardOf } from "../src/pages/workspace/review";
import { ReviewTab } from "../src/pages/workspace/ReviewTab";
import typed from "../sample/applications.{application_id}@review-typed.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// review_typed.held's words for a 97.2 page with a spelling block (tests/test_review_held_1003.py makes the same line).
const HELD = "Over the send line, 97.2 of 75, and still revise: a page is never sent with a spelling block, "
  + "'Evals' is in no word list.";

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(read: Read): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(ReviewTab, { read, openTab: () => {} }))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

/** The typed fixture as a stored review over the send line held at revise by a spelling block. */
function heldRead(): Read {
  const read = structuredClone(typed) as unknown as { review: Record<string, unknown> & { scorecard: Record<string, unknown> } };
  read.review.score = 97.2;
  read.review.verdict = "revise";
  read.review.scorecard = { ...read.review.scorecard, score: 97.2, verdict: "revise", held: HELD };
  return read as unknown as Read;
}

describe("a page over the send line that reads revise", () => {
  it("shows why beside its score in words, never that the fixes would move it over the line", () => {
    const body = draw(heldRead());
    expect(body.querySelector("[data-row=score]")!.textContent).toBe("page 97.2");
    expect(body.querySelector("[data-row=verdict] .pill")!.textContent).toBe("Revise first");
    expect(body.querySelector("[data-row=held]")!.textContent).toBe(HELD);
    expect(body.textContent).not.toContain(VERDICT_WORDS.revise.means);
  });

  it("reads `held` from the Scorecard, and a page without it keeps what its verdict means", () => {
    expect(cardOf(heldRead().review)!.held).toBe(HELD);
    expect(cardOf((typed as unknown as Read).review)!.held).toBeNull();
    const body = draw(typed as unknown as Read);
    expect(body.querySelector("[data-row=held]")).toBeNull();
    expect(body.querySelector("[data-means]")!.textContent).toBe(VERDICT_WORDS.send.means);
  });
});
