// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Page changes; docs/console/frame.md): what a
// list was left with, kept on its entry of the browser's history (issue 2373). On the app's own hash router, in jsdom's
// history: written on the entry the page is at, never on the next page's, brought back by Back and Forward and by an
// opening of the same entry, absent on a new one; and what each page's entry holds, checked before it is used, an
// address that names words, a tab or a view winning over it.

import { act, cleanup, render, waitFor } from "@testing-library/react";
import { createElement as h, useState } from "react";
import { RouterProvider, createHashRouter, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { leave, leftOn, useLeft } from "../src/frame/left";
import { type View, DEFAULT_ORDER as SENT_ORDER, leftUnder as applicationsLeft } from "../src/pages/applications/model";
import { type Left, leftOf, leftUnder } from "../src/pages/postings/left";
import { DEFAULT_ORDER, NO_FILTERS } from "../src/pages/postings/model";
import { arrivalOf } from "../src/pages/postings/places";
import { leftOf as tonightLeft } from "../src/pages/tonight/arrange";

const words = (value: unknown) => (typeof value === "string" ? value : null);
let type: (text: string) => void = () => {};

function List() {
  const location = useLocation();
  const [now, setNow] = useState(() => words(leftOn(location)) ?? "");
  type = setNow;
  useLeft((path) => path === "/list", now, words, setNow);
  return h("p", { id: "list" }, now);
}

const shown = () => document.querySelector("#list")?.textContent;
let router: ReturnType<typeof createHashRouter>;

function start(): void {
  router = createHashRouter([{ path: "/list", element: h(List) }, { path: "/page", element: h("p", null, "a page") }]);
  render(h(RouterProvider, { router }));
}

const go = (to: string | number) => act(async () => { await router.navigate(to as string); });

beforeEach(() => {
  window.history.pushState(null, "", "#/list");
  start();
});

afterEach(() => {
  cleanup();
  router.dispose();
});

describe("what a list was left with", () => {
  it("comes back with Back and Forward, and a new entry starts fresh", async () => {
    act(() => type("acme"));
    await go("/page");
    expect((window.history.state as Record<string, unknown>).left).toBeUndefined();
    await go(-1);
    await waitFor(() => expect(shown()).toBe("acme"));
    await go("/page");
    await go("/list");
    expect(shown()).toBe("");
    act(() => type("birch"));
    await go(-2);
    await waitFor(() => expect(shown()).toBe("acme"));
    await go(2);
    await waitFor(() => expect(shown()).toBe("birch"));
  });

  it("comes back between two entries of the same page, which stays open", async () => {
    act(() => type("acme"));
    await go("/list?q=other");
    act(() => type("other"));
    await go(-1);
    await waitFor(() => expect(shown()).toBe("acme"));
  });

  it("is there when the app opens again on the same entry, and the router's own state stays", async () => {
    await go("/page");
    await go("/list");
    act(() => type("acme"));
    const state = window.history.state as { key: string; idx: number };
    expect([typeof state.key, typeof state.idx]).toEqual(["string", "number"]);
    cleanup();
    router.dispose();
    start();
    expect(shown()).toBe("acme");
  });

  it("is written on no entry but the page's own, and a browser that refuses the write changes nothing", () => {
    const at = { pathname: "/list", key: (window.history.state as { key?: string }).key ?? "default" };
    leave({ ...at, key: "another" }, "x");
    leave({ ...at, pathname: "/page" }, "x");
    expect(leftOn(at)).toBe("");
    const refuses = vi.spyOn(window.history, "replaceState").mockImplementation(() => { throw new Error("too many"); });
    expect(() => leave(at, "x")).not.toThrow();
    refuses.mockRestore();
    expect(leftOn(at)).toBe("");
  });
});

describe("what each page reads of it", () => {
  const list = { filters: { ...NO_FILTERS, q: "acme", verdict: "apply" as const, facets: { state: "tailored" } }, typed: "acme",
                 order: DEFAULT_ORDER, page: 2, size: 50 };
  const left: Left = { tab: "you", states: { all: list, poller: list, you: list }, foldOpen: true, moreOpen: false, marked: 7 };
  const at = (search: string) => arrivalOf(new URLSearchParams(search));

  it("is Postings' tab, filters, order, page and size, and null for anything else", () => {
    expect(leftOf(structuredClone(left))).toEqual(left);
    const broken = (change: object) => leftOf({ ...left, states: { ...left.states, all: { ...list, ...change } } });
    for (const change of [{ page: 0 }, { size: 30 }, { order: { sort: "gone", dir: "asc" } }, { typed: 4 },
                          { filters: { ...list.filters, view: "gone" } }, { filters: { ...list.filters, verdict: "gone" } },
                          { filters: { ...list.filters, facets: { gone: "x" } } }]) {
      expect(broken(change)).toBeNull();
    }
    for (const value of [undefined, null, "x", {}, { ...left, tab: "gone" }]) expect(leftOf(value)).toBeNull();
  });

  it("gives way to an address that names words, a tab or a view it no longer shows", () => {
    expect(leftUnder(left, at("note=1"))).toEqual(left);
    expect(leftUnder(left, at("q=acme"))).toEqual(left);
    expect(leftUnder(left, at("q=acme&tab=you"))).toEqual(left);
    expect(leftUnder(left, at("q=birch"))).toBeNull();
    expect(leftUnder(left, at("q=acme&tab=poller"))).toBeNull();
    expect(leftUnder(left, at("q=acme&view=archived"))).toBeNull();
    expect(leftUnder({ ...left, tab: "rules" }, at("q=acme"))?.tab).toBe("rules");
    expect(leftUnder({ ...left, tab: "rules" }, at("q=acme&tab=you"))).toBeNull();
    expect(leftUnder({ ...left, tab: "rules" }, at("q=acme&view=archived"))).toBeNull();
    expect(leftUnder({ ...left, tab: "rules" }, at(""))?.tab).toBe("rules");
  });

  it("is Stopped by rules with each list beside it on the address's words", () => {
    const other = { ...list, filters: { ...list.filters, q: "birch" }, typed: "birch" };
    const rules: Left = { ...left, tab: "rules", states: { all: other, poller: list, you: other } };
    const back = leftUnder(rules, at("q=acme"));
    expect(back?.tab).toBe("rules");
    expect(back?.states.poller).toEqual(list);
    for (const state of [back?.states.all, back?.states.you]) {
      expect(state).toMatchObject({ typed: "acme", page: 1, filters: { ...NO_FILTERS, q: "acme" } });
    }
    expect(leftUnder(rules, at(""))).toEqual(rules);
  });

  it("is Applications' words, chip, order, page and size, under the address's words", () => {
    const view: View = { q: "acme", outcome: "screen", order: SENT_ORDER, page: 2, size: 50 };
    expect(applicationsLeft({ words: "acme", view }, "")).toEqual({ words: "acme", view });
    expect(applicationsLeft({ words: "acme", view }, "acme")).toEqual({ words: "acme", view });
    expect(applicationsLeft({ words: "acme", view }, "birch")).toBeNull();
    for (const change of [{ page: 0 }, { size: 3 }, { outcome: "gone" }, { order: undefined }]) {
      expect(applicationsLeft({ words: "acme", view: { ...view, ...change } }, "")).toBeNull();
    }
    expect(applicationsLeft(undefined, "")).toBeNull();
  });

  it("is Tonight's words and order", () => {
    expect(tonightLeft({ order: "fit", words: "acme" })).toEqual({ order: "fit", words: "acme" });
    expect(tonightLeft({ order: "gone", words: "acme" })).toBeNull();
    expect(tonightLeft(undefined)).toBeNull();
  });
});
