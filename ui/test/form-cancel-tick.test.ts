// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; docs/console/workspace.md, What the user
// hasn't saved), in jsdom: Cancel under the pasted form, and under the user's own questions, drops the tick kept with the text,
// so the next form the user pastes doesn't start with it. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { type Root, createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { FormTab } from "../src/pages/workspace/FormTab";
import type { Read } from "../src/pages/workspace/model";
import fullRead from "../sample/applications.{application_id}@form-full.json";
import pasteRead from "../sample/applications.{application_id}@form-paste.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let box: HTMLElement;

beforeEach(() => {
  window.localStorage.clear();
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
});

afterEach(() => {
  act(() => root.unmount());
  box.remove();
  window.localStorage.clear();
});

it.each([["the pasted form", pasteRead, "[data-paste]", "cover"], ["his own questions", fullRead, "[data-add]", "required"]])(
  "Cancel drops the tick of %s with its text", (_what, read, card, tick) => {
    act(() => root.render(h(QueryClientProvider, { client: makeQueryClient() }, h(FormTab, { read: read as unknown as Read }))));
    const area = () => box.querySelector<HTMLTextAreaElement>(`${card} textarea`)!;
    const ticked = () => box.querySelector<HTMLInputElement>(`${card} [data-tick=${tick}]`)!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area(), "Why us?");
      area().dispatchEvent(new Event("input", { bubbles: true }));
    });
    act(() => ticked().click());
    expect(ticked().checked).toBe(true);
    act(() => box.querySelector<HTMLButtonElement>(`${card} [data-cancel-text]`)!.click());
    expect([area().value, ticked().checked]).toEqual(["", false]);
    expect(Object.keys(window.localStorage).filter((k) => k.startsWith("proof-form."))).toEqual([]);
  });
