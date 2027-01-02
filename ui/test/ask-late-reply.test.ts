// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; issue 2429): the frame's one
// AskHost. The reply to a question the user left, landing late, leaves the next question open.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { AskHost, openAsk } from "../src/kit";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

it("a late reply to a question he left leaves the next one open, whose own reply closes it", async () => {
  const replies: (() => void)[] = [];
  vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => init.method === "GET" ? Promise.resolve(answer({}))
    : new Promise<Response>((resolve) => { replies.push(() => resolve(answer({ said: "On its way." }))); })));
  const box = document.createElement("div");
  document.body.append(box);
  const root = createRoot(box);
  act(() => root.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, h(AskHost)))));

  const done: number[] = [];
  const ask = (job_id: number) => act(() => openAsk({
    action: "now", kind: "tailor_resume", values: { job_id }, title: `Go on with job ${job_id} now?`, go: "Now",
    "data-k": `ask-${job_id}`, onDone: () => { done.push(job_id); } }));
  const shown = (job_id: number) => document.querySelector(`.ov-wrap:not(.out) [data-k=ask-${job_id}]`);
  const go = (job_id: number) => act(() => shown(job_id)!.querySelector<HTMLElement>("[data-go]")!.click());

  ask(1);
  await settle();
  go(1);
  await settle();
  expect(replies).toHaveLength(1);
  act(() => { document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(shown(1)).toBeNull();

  ask(2);
  await settle();
  replies[0]!();
  await settle();
  expect(done).toEqual([1]);
  expect(shown(2)).not.toBeNull();

  go(2);
  await settle();
  replies[1]!();
  await settle();
  expect(done).toEqual([1, 2]);
  expect(shown(2)).toBeNull();
  act(() => root.unmount());
});
