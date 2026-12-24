// Implements docs/architecture.md §6 (Proof, the new interface: Notifications and Tonight; docs/console/notifications.md,
// tonight.md): issue 1085. The bell's hover shows fewer than the menu, and Tonight's one filled button with Needs you
// closed, under Ready to send and Almost ready; the section starts closed with its count and Show draws its cards.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { MENU_SIZE, PAGE_SIZE, PEEK_SIZE } from "../src/notifications/model";
import { NEEDS_HIDE, NEEDS_SHOW, Needs } from "../src/pages/tonight/Cards";
import { type TonightRead, filledAt, needKey } from "../src/pages/tonight/model";
import full from "../sample/tonight.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FULL = full as unknown as TonightRead;

let root: Root | null = null;
let box: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

describe("the bell's hover", () => {
  it("shows the latest few, fewer than the menu, from the first page", () => {
    expect(PEEK_SIZE).toBe(3);
    expect(PEEK_SIZE).toBeLessThan(MENU_SIZE);
    expect(MENU_SIZE).toBeLessThanOrEqual(PAGE_SIZE);
  });
});

describe("Needs you", () => {
  it("holds the filled button only after Ready to send and Almost ready, and while closed only its Show, when no row has one", () => {
    expect(filledAt(FULL, new Map(), false)).toEqual({ at: "row", lane: "ready", id: 1202 });
    const none = { ...FULL, ready: [], almost: [] };
    expect(filledAt(none, new Map(), true).at).toBe("need");
    expect(filledAt(none, new Map(), false)).toEqual({ at: "row", lane: "to_tailor", id: FULL.to_tailor[0]!.id });
    expect(filledAt({ ...none, to_tailor: [], to_look: [] }, new Map(), false)).toEqual({ at: "needs" });   // its Show (issue 1458)
  });

  it("starts closed with its count, and Show draws its cards", () => {
    const shown = FULL.needs.map((need, i) => ({ key: needKey(need, i), need, leaving: false }));
    box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
    const draw = (open: boolean) => act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
      h(MemoryRouter, null, h(Needs, { shown, count: shown.length, filled: { at: "add" }, all: false, onAll: () => {},
                                         open, onOpen: () => draw(!open), onCleared: () => {}, onGone: () => {} })))));
    draw(false);
    expect(box.querySelector("#tn-h-needs")!.textContent).toBe(`Needs you ${shown.length}`);
    expect(box.querySelectorAll(".tn-card").length).toBe(0);
    const toggle = box.querySelector<HTMLButtonElement>("[data-needs-toggle]")!;
    expect([toggle.textContent, toggle.getAttribute("aria-expanded")]).toEqual([NEEDS_SHOW, "false"]);
    act(() => toggle.click());
    expect(box.querySelectorAll(".tn-card").length).toBe(shown.length);
    const after = box.querySelector<HTMLButtonElement>("[data-needs-toggle]")!;
    expect([after.textContent, after.getAttribute("aria-expanded")]).toEqual([NEEDS_HIDE, "true"]);
  });
});
