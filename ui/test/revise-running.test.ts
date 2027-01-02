// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise), in jsdom: a send refused because
// a revise started in between. The refresh after it draws that revise running, with the refusal and the user's words under it,
// and the user's words are still in the box once it ends, a change of tab included. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import { NOT_MADE, RUNNING } from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import main from "../sample/applications.{application_id}@revise-fixes.json";
import running from "../sample/applications.{application_id}@revise-running.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ID = 903;                                                     // its own application: words are kept per page
const SAID = "This page can't be revised: a revise of this page is running.";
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

it("keeps his words and says why, when a revise started before his send", async () => {
  client = makeQueryClient();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const post = init.method === "POST" && String(url).includes("/api/revise");
    return new Response(JSON.stringify(post ? { detail: SAID } : {}),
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
  show(R(running));                                                 // the refresh the refused send asked for
  await settle();

  expect(box.querySelector("[data-revising] .job-words")!.textContent).toBe(RUNNING);
  expect(box.querySelector("[data-not-made]")!.textContent).toContain(NOT_MADE);
  expect(box.querySelector("[data-reason]")!.textContent).toBe(SAID);
  expect(area()!.value).toBe(WORDS);

  act(() => root.unmount());                                        // another tab, and back once that revise ended
  box.remove();
  mount();
  show(R({ ...main, fixes: { ...main.fixes, change: "First words." } }));
  expect(area()!.value).toBe(WORDS);
});
