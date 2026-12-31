// Implements docs/architecture.md §6 (Proof, the new interface: The kit, A job waiting for its batch; issue 2497): Now on
// a waiting review that is Revise's Ask for fixes asks with that estimate, from a row's job and from the job's own read.

import { QueryClientProvider } from "@tanstack/react-query";
import { type ReactElement, act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import estimates from "../sample/estimates.json";
import { makeQueryClient } from "../src/api/queries";
import { AskHost, BatchWait, RowBatchWait } from "../src/kit";
import { type Estimate, atPrice, quoteOf } from "../src/kit/paid";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const JOB = {
  id: 9, kind: "review_resume", kind_said: "review", kind_title_said: "Review", state: "waiting", stopping: false,
  night: false, night_said: null,
  batch: { since: "2026-10-25T23:20:00Z", sent: true, night: false, can_go: true, said: "In a batch now.",
           line: "Reviewing, in a batch", short: "Sent" },
} as const;
const full = (kind: "review_resume" | "review_fixes") => quoteOf(atPrice(estimates[kind] as Estimate, "full")).figure;

let root: Root | undefined;
afterEach(() => {
  act(() => root?.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

/** The question Now opens on `line`, GET /api/jobs/9 answering with `payload`. */
async function asked(line: ReactElement, payload: object = {}): Promise<string> {
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(answer(
    String(url).includes("/api/estimates") ? estimates
      : String(url).includes("/api/jobs/9") ? { ...JOB, shown: null, posting: null, payload } : {}))));
  const box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, line, h(AskHost)))));
  await settle();
  act(() => document.querySelector<HTMLElement>("[data-batch-now]")!.click());
  await settle();
  return document.querySelector("[data-k=ask-now]")!.textContent!;
}

const row = (more: object) => h(RowBatchWait, { row: { id: 4, company: "Quillon", title: "Engineer", pending_job: { ...JOB, ...more } } });

it("a row's waiting Ask for fixes is priced as one, and its review as a review", async () => {
  expect(full("review_fixes")).not.toBe(full("review_resume"));
  expect(await asked(row({ asking: true }))).toContain(full("review_fixes"));
  act(() => root!.unmount());
  document.body.innerHTML = "";
  expect(await asked(row({}))).toContain(full("review_resume"));
});

it("the workspace's is priced by its job's payload", async () => {
  expect(await asked(h(BatchWait, { jobId: 9 }), { posting_id: 4, fixes_only: true })).toContain(full("review_fixes"));
});
