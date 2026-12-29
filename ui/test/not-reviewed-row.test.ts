// Implements docs/architecture.md §6 (Proof, the new interface: Postings, Search and jump; docs/console/postings.md), issue
// 2066, in jsdom: a Postings row whose page has no review offers Review and its price, asked first and never on a sent
// or reviewed page or with a job in line; and search says an unsent page isn't reviewed. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { PostingRow } from "../src/pages/postings/model";
import { PostingsTable, type TableProps } from "../src/pages/postings/Table";
import { type Found, fromSearch } from "../src/search/results";
import postings from "../sample/postings.json";
import found from "../sample/search.json";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PAGE = (postings as unknown as { rows: PostingRow[] }).rows.find((r) => r.id === 1408)!;
const BARE: PostingRow = { ...PAGE, review_score: null, review_verdict: null };
const ESTIMATES = { review_resume: { n: 6, cost: 0.08, low: 0.07, high: 0.09, seconds: 40, noun_said: "review", nouns_said: "reviews" } };

let root: Root | null = null;
let box: HTMLElement | null = null;

async function draw(row: PostingRow): Promise<{ el: HTMLElement; sent: unknown[] }> {
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if ((init.method ?? "GET") !== "GET") sent.push([url, JSON.parse(String(init.body))]);
    return answer(url.endsWith("/estimates") ? ESTIMATES : { ok: true });
  }));
  const props = { rows: [row], filters: {}, order: { key: "fit", dir: "desc" }, onOrder: () => {}, ticked: new Set<number>(),
                  onTick: () => {}, onTickAll: () => {}, night: () => false, mine: false, loading: false, empty: "",
                  opened: null } as unknown as TableProps;
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, h(PostingsTable, props)))));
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

it("offers Review and its price on a row not reviewed, and sends it only once asked", async () => {
  const { el, sent } = await draw(BARE);
  expect(el.querySelector("[data-review-price]")!.textContent).toBe("$0.07 to $0.09");
  act(() => el.querySelector<HTMLElement>("[data-review-ask]")!.click());
  await settle();
  expect(sent).toEqual([]);
  act(() => document.querySelector<HTMLElement>("[data-k=ask] [data-go]")!.click());
  await settle();
  expect(sent).toEqual([["/api/review", { posting_id: 1408, quoted: { low: 0.07, high: 0.09 } }]]);
});

it.each([
  ["reviewed", PAGE],
  ["sent", { ...BARE, sent: true }],
  ["archived", { ...BARE, archived_at: "2026-12-20T12:00:00Z" }],
  ["with a job in line", { ...BARE, pending_job: { id: 1, kind: "review_resume", kind_said: "review", state: "queued" } }],
  ["with no page", { ...BARE, page_application_id: null }],
])("offers none on a row %s", async (_, row) => {
  expect((await draw(row as PostingRow)).el.querySelector("[data-review-ask]")).toBeNull();
});

it("search says a page isn't reviewed, never on a sent one", () => {
  const FOUND = found as unknown as Found;
  const it0 = { ...FOUND.applications[0]!, submitted_at: null, submit_mode: null, matched: "name", review_score: null } as
    unknown as Found["applications"][number];
  const notes = (a: Found["applications"][number]) => fromSearch({ ...FOUND, applications: [a] }).pages[0]!.note;
  expect(notes(it0)).toBe("not reviewed");
  expect(notes({ ...it0, submitted_at: "2026-12-20T12:00:00Z" })).toMatch(/^sent/);
});
