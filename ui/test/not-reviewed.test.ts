// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, The workspace and Postings; issue 2019, Robin,
// Dec 28: "review only when I ask"), in jsdom: a page with no review says "Not reviewed" with Review and its price beside
// it, on its Tonight row, in the workspace's Review tab and in the posting's drawer, and its next step is the form's; Review
// asks first and sends only on its button; a sent page and a projected one offer none; and Use revised names a
// projected score only where there is one. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentToast } from "../src/kit/Toast";
import { PageBlock } from "../src/pages/postings/PageBlock";
import { LaneSection } from "../src/pages/tonight/Lanes";
import { type Row, type TonightRead, rowView } from "../src/pages/tonight/model";
import { RowsContext } from "../src/pages/tonight/RowActions";
import { USED, USED_PAGE } from "../src/pages/workspace/compare";
import { CompareTab } from "../src/pages/workspace/CompareTab";
import type { Read } from "../src/pages/workspace/model";
import { ReviewTab } from "../src/pages/workspace/ReviewTab";
import compared from "../sample/applications.{application_id}.compare.json";
import comparing from "../sample/applications.{application_id}@compare.json";
import none from "../sample/applications.{application_id}@review.json";
import fresh from "../sample/applications.{application_id}@review-new.json";
import tonight from "../sample/tonight.json";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NONE = none as unknown as Read;
const ROW = (tonight as unknown as TonightRead).ready.find((r) => r.id === 1209) as Row;
const ESTIMATES = { review_resume: { n: 6, cost: 0.08, low: 0.07, high: 0.09, seconds: 40, noun_said: "review", nouns_said: "reviews" } };

let root: Root | null = null;
let box: HTMLElement | null = null;

async function draw(element: ReactElement, read: unknown = NONE) {
  const sent: [string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if ((init.method ?? "GET") !== "GET") sent.push([url, init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    if (url.endsWith("/estimates")) return answer(ESTIMATES);
    if (url.endsWith("/compare")) return answer(compared);
    if (/\/api\/applications\/\d+$/.test(url)) return answer(read);
    return (init.method ?? "GET") !== "GET" ? answer({ ok: true }) : new Response("{}", { status: 404 });   // the PDFs: never read as JSON
  }));
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const rows = { skip: async () => {}, asked: new Set<number>(), stop: () => {}, onGone: () => {}, onArrived: () => {} };
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(MemoryRouter, null, h(RowsContext.Provider, { value: rows }, element)))));
  await settle();
  return { el: box, sent };
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.querySelectorAll("[data-layer], dialog").forEach((el) => el.remove());
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

const lane = (row: Row) => h(LaneSection, { lane: "ready", rows: [{ key: "1", row, leaving: false, arriving: false, landed: false }],
                                            filled: { at: "add" }, jobs: new Map() });
const tab = (read: Read) => h(ReviewTab, { read, openTab: () => {} });
const asks = (el: HTMLElement) => el.querySelectorAll("[data-review-ask]").length;

describe("a page with no review", () => {
  it("says so on its row, and its next step is the form's", async () => {
    expect(rowView(ROW)).toMatchObject({ next: "Fill the form", button: "Fill the form", spends: false });
    const { el } = await draw(lane(ROW));
    expect(el.querySelector("[data-not-reviewed]")!.textContent).toBe("Not reviewedReview$0.07 to $0.09");
    expect(el.querySelector(".tn-review")).toBeNull();
  });

  it("offers Review and its price in the Review tab and the drawer", async () => {
    const { el } = await draw(tab(NONE));
    expect(el.querySelector("[data-review=none] h3")!.textContent).toBe("Not reviewed");
    expect(el.querySelector("[data-review-price]")!.textContent).toBe("$0.07 to $0.09");
    act(() => root!.unmount());
    box!.remove();
    const drawer = await draw(h(PageBlock, { applicationId: NONE.id, from: "/postings" }));
    expect(drawer.el.textContent).toContain("Not reviewed. A review reads the page");
    expect(drawer.el.querySelector("[data-review-price]")!.textContent).toBe("$0.07 to $0.09");
  });

  it("Review asks first and sends the posting and the quote only on its button", async () => {
    const { el, sent } = await draw(lane(ROW));
    act(() => el.querySelector<HTMLElement>("[data-review-ask]")!.click());
    await settle();
    const ask = document.querySelector<HTMLElement>("[data-k=ask]")!;
    expect(ask.querySelector("h2")!.textContent).toBe("Review the page for Meridian Rail?");
    expect(sent).toEqual([]);
    act(() => ask.querySelector<HTMLElement>("[data-go]")!.click());
    await settle();
    expect(sent).toEqual([["/api/review", { posting_id: 1209, quoted: { low: 0.07, high: 0.09 } }]]);
    expect(currentToast()?.text).toBe("Review queued.");
  });

  it("offers none on a sent page, a reviewed one, or a projected one, whose header's button it is", async () => {
    const reviewed = await draw(lane({ ...ROW, review_score: 81.4, review_verdict: "send" }));
    expect(asks(reviewed.el)).toBe(0);
    for (const read of [{ ...NONE, submitted_at: "2026-12-20T12:00:00Z" }, fresh as unknown as Read]) {
      act(() => root!.unmount());
      box!.remove();
      expect(asks((await draw(tab(read))).el)).toBe(0);
    }
  });
});

describe("Use revised", () => {
  it.each([[true, USED], [false, USED_PAGE]])("with a projected score %s, says so", async (projected, line) => {
    const base = comparing as unknown as Read;
    const read = { ...base, revised: { ...base.revised!, projected, score: projected ? 84 : null } } as Read;
    const { el } = await draw(h(CompareTab, { read, phone: false }), read);
    const use = [...el.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Use revised")!;
    act(() => use.click());
    await settle();
    expect(el.querySelector("[data-chose=use]")!.textContent).toBe(line);
  });
});
