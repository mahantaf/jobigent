// Implements docs/architecture.md §6 (Proof, the new interface: The kit, A job waiting for its batch; issue 2500): Now on
// a waiting review that is Revise's Ask for fixes names the fixes, not the review, in its label and in its question.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import estimates from "../sample/estimates.json";
import { makeQueryClient } from "../src/api/queries";
import { AskHost, RowBatchWait } from "../src/kit";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const JOB = {
  id: 9, kind: "review_resume", kind_said: "review", kind_title_said: "Review", state: "waiting", stopping: false,
  night: false, night_said: null,
  batch: { since: "2026-10-25T23:20:00Z", sent: true, night: false, can_go: true, said: "In a batch now.",
           line: "In a batch", short: "Sent" },
} as const;

let root: Root | undefined;
afterEach(() => {
  act(() => root?.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

it.each([[true, /\bfixes\b/i, /\breview\b/i], [false, /\breview\b/i, /\bfixes\b/i]])(
  "with asking %s, Now names its own work", async (asking, own, other) => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(answer(
      String(url).includes("/api/estimates") ? estimates : {}))));
    root = createRoot(document.body.appendChild(document.createElement("div")));
    const row = { id: 4, company: "Quillon", title: "Engineer", pending_job: { ...JOB, asking } };
    act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                             h(MemoryRouter, null, h(RowBatchWait, { row }), h(AskHost)))));
    await settle();
    const now = document.querySelector<HTMLElement>("[data-batch-now]")!;
    act(() => now.click());
    await settle();
    for (const said of [now.getAttribute("aria-label")!, document.querySelector("[data-k=ask-now]")!.textContent!]) {
      expect(said).toMatch(own);
      expect(said).not.toMatch(other);
    }
  });
