// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise; issue 2364), in jsdom: a refused
// send around a running revise. Its box is under that revise's bar after a change of tab too; a refusal because the
// revise runs goes when it ends, any other stays, and the user's words stay in the box. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import { RUNNING } from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import main from "../sample/applications.{application_id}@revise-fixes.json";
import running from "../sample/applications.{application_id}@revise-running.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ID = 2364;                                                     // its own application: words are kept per page
const RUNS = "This page can't be revised: a revise of this page is running.";
const RULE = "Your change would leave the page breaking a rule. Change your words and send it again.";
const WORDS = "Lead with the deploy tool.";
const R = (x: object) => ({ ...x, id: ID }) as unknown as Read;

let root: Root;
let box: HTMLElement;
let client = makeQueryClient();

function mount(): void {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
}
const show = (read: Read) => act(() => root.render(h(QueryClientProvider, { client }, h(ReviseTab, { read }))));
const area = () => box.querySelector<HTMLTextAreaElement>("[data-change] textarea");
const settle = () => act(async () => { await new Promise((done) => setTimeout(done, 20)); });

afterEach(() => {
  act(() => root.unmount());
  box.remove();
  vi.unstubAllGlobals();
});

/** The user's words sent and refused with `said`, a revise running at the refresh after it. */
async function refusedWhileOneRuns(said: string): Promise<void> {
  client = makeQueryClient();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const post = init.method === "POST" && String(url).includes("/api/revise");
    return new Response(JSON.stringify(post ? { detail: said } : {}),
                        { status: post ? 409 : 200, headers: { "content-type": "application/json" } });
  }));
  mount();
  show(R(main));
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area(), WORDS);
    area()!.dispatchEvent(new Event("input", { bubbles: true }));
  });
  act(() => box.querySelector<HTMLButtonElement>("[data-send-revise]")!.click());
  await settle();
  act(() => document.querySelector<HTMLButtonElement>("dialog[data-k=ask] [data-go]")!.click());
  show(R(running));
  await settle();
  expect(box.querySelector("[data-reason]")!.textContent).toBe(said);
}

it("drops the refusal once the revise it names ends, and no other, his words still in the box", async () => {
  await refusedWhileOneRuns(RUNS);
  show(R(main));
  expect(box.querySelector("[data-not-made]")).toBeNull();
  expect(area()!.value).toBe(WORDS);

  act(() => root.unmount());
  box.remove();
  await refusedWhileOneRuns(RULE);
  show(R(main));
  expect(box.querySelector("[data-reason]")!.textContent).toBe(RULE);
  expect(area()!.value).toBe(WORDS);
});

it("shows his refused words under the running revise after a change of tab", async () => {
  await refusedWhileOneRuns(RUNS);
  act(() => root.unmount());                                        // another tab, and back while it still runs
  box.remove();
  mount();
  show(R(running));
  expect(box.querySelector("[data-revising] .job-words")!.textContent).toBe(RUNNING);
  expect(area()!.value).toBe(WORDS);
});
