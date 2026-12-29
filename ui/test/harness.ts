// Implements docs/architecture.md §6 (Proof, the new interface: The harness; issue 1109), in jsdom: a page drawn whole
// from its own module at its address, as main.tsx routes it, inside the query client with the frame's Add and its
// Toaster, every `/api/`
// request answered from the fixtures under ui/sample/ as tests/ui/harness.py answers them in a browser. What a page
// shows, reads and sends (a state, a request, a text, a sort) is checked here; the browser keeps what only a browser
// can show (drawing, layout, focus, motion, axe). A request nobody set and no fixture answers, or a write the test
// didn't set, is kept in `unexpected` and fails the test at `close`.
//
//     const p = await open("/applications");
//     p.answer("PATCH", "/api/applications/{application_id}", { ... });
//     await p.until(() => p.text("[data-section=sent]").includes("Screen"));

import { QueryClientProvider } from "@tanstack/react-query";
import { act, waitFor } from "@testing-library/react";
import { createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { Outlet, RouterProvider, createMemoryRouter, type RouteObject } from "react-router";
import { vi } from "vitest";
import { AddHost } from "../src/add/Add";
import { makeQueryClient } from "../src/api/queries";
import { Toaster, clearToasts } from "../src/kit/Toast";
import * as activity from "../src/pages/activity";
import * as applications from "../src/pages/applications";
import * as insights from "../src/pages/insights";
import * as notifications from "../src/pages/notifications";
import * as postings from "../src/pages/postings";
import * as settings from "../src/pages/settings";
import * as tonight from "../src/pages/tonight";
import * as workspace from "../src/pages/workspace";
import * as you from "../src/pages/you";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FILES = import.meta.glob("../sample/*.json", { eager: true, import: "default" }) as Record<string, unknown>;
const REFUSAL = "$refusal";

/** Every fixture by its route, then by its variant ("" for the route's own), as harness.py's `fixtures`. */
export const FIXTURES: Record<string, Record<string, unknown>> = {};
for (const [file, data] of Object.entries(FILES)) {
  const name = file.slice(file.lastIndexOf("/") + 1, -".json".length);
  const [stem, variant = ""] = name.split("@") as [string, string?];
  const route = "/api/" + stem.split(".").join("/");
  (FIXTURES[route] ??= {})[variant] = data;
}

/** A fixture's data, a copy: `fixture("/api/applications", "long")`. */
export function fixture<T = unknown>(route: string, variant = ""): T {
  const data = FIXTURES[route]?.[variant];
  if (data === undefined) throw new Error(`no fixture ${route}@${variant}`);
  return structuredClone(data) as T;
}

/** A concrete path, as /api/applications/12/cost, against a route, as /api/applications/{application_id}/cost. */
export function matches(template: string, path: string): boolean {
  const pattern = template.split(/(\{[a-z_]+\})/).map((part) => part.startsWith("{") ? "[^/]+"
    : part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("");
  return new RegExp(`^${pattern}$`).test(path);
}

/** Each page's route, lazy as the app's are, but its module loaded with this file: imported inside `open`, a page's
 * files took their time from the first test's 5 s and from `until`'s 3 s (issue 1498). */
const PAGES: RouteObject[] = [
  { path: "tonight", lazy: async () => tonight },
  { path: "tonight/posting/:id", lazy: async () => tonight },
  { path: "postings", lazy: async () => postings },
  { path: "postings/:id", lazy: async () => postings },
  { path: "applications", lazy: async () => applications },
  { path: "page/:applicationId/:tab", lazy: async () => workspace },
  { path: "activity", lazy: async () => activity },
  { path: "notifications", lazy: async () => notifications },
  { path: "settings", lazy: async () => settings },
  { path: "insights/:tab", lazy: async () => insights },
  { path: "you", lazy: async () => you },
];

/** How long `open` waits for a page's first drawing, in ms: a file's first page is drawn cold, and on a busy machine that
 * ran past `until`'s 3 s (issue 1563). A test that opens a page may take TEST_LIMIT, past Vitest's own 5 s, so the wait
 * ends first, says what it waited for, and closes the page. */
const FIRST_WAIT = 10_000;
const TEST_LIMIT = 20_000;
vi.setConfig({ testTimeout: TEST_LIMIT });

type Sent = [method: string, path: string, body: unknown];

function Frame() {
  return h("div", null, h("main", { id: "view", "data-phase": "showing" }, h(Outlet)), h(AddHost), h(Toaster, { fallback: true }));
}

const CLIENT_WIDTH = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");

/** The browser APIs jsdom lacks that the pages call, each doing nothing; and every box 800 px wide, so a chart, drawn
 * to its box's width, draws. */
function stubBrowser(): void {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 800 });
  const proto = HTMLElement.prototype as unknown as Record<string, unknown>;
  if (!proto.animate) proto.animate = function () { return { finished: Promise.resolve(), cancel() {}, onfinish: null }; };
  if (!proto.getAnimations) proto.getAnimations = () => [];
  if (!proto.scrollIntoView) proto.scrollIntoView = () => {};
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {},
                                                    removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  if (!("showModal" in HTMLDialogElement.prototype)) {
    (HTMLDialogElement.prototype as unknown as Record<string, unknown>).showModal = function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
}

export class Page {
  readonly requests: Sent[] = [];
  readonly unexpected: string[] = [];
  inFlight = 0;
  private readonly answers: [method: string, template: string, status: number, body: unknown][] = [];
  router: ReturnType<typeof createMemoryRouter> | null = null;
  root: Root | null = null;
  box: HTMLElement | null = null;

  /** What `method path` answers from now on: `body` as JSON with `status`. `path` is a route or a concrete path. A `body`
   * that is a function is asked for each request's, with its query (issue 1817). */
  answer(method: string, path: string, body: unknown, status = 200): void {
    this.answers.push([method.toUpperCase(), path, status, body]);
  }

  /** What `method path` answers from now on: the named variant of the route's fixture, a refusal one included. */
  answerFixture(method: string, path: string, variant: string): void {
    const data = fixture(path, variant) as Record<string, { status: number; body: unknown }>;
    if (data && typeof data === "object" && REFUSAL in data) this.answer(method, path, data[REFUSAL]!.body, data[REFUSAL]!.status);
    else this.answer(method, path, data);
  }

  reply(method: string, path: string, query = ""): [number, unknown] | null {
    for (const [m, template, status, body] of [...this.answers].reverse()) {
      if (m === method && (template === path || matches(template, path))) {
        return [status, structuredClone(typeof body === "function" ? body(new URLSearchParams(query)) : body)];
      }
    }
    if (method !== "GET") return null;
    for (const [template, variants] of Object.entries(FIXTURES)) {
      if (matches(template, path) && "" in variants) {
        const data = structuredClone(variants[""]) as Record<string, { status: number; body: unknown }>;
        if (data && typeof data === "object" && REFUSAL in data) return [data[REFUSAL]!.status, data[REFUSAL]!.body];
        return [200, data];
      }
    }
    return null;
  }

  /** The writes the page sent, `[method, path, body]`, a path's query left out. */
  sent(method?: string, path?: string): Sent[] {
    return this.requests.filter(([m, p]) => m !== "GET" && (method === undefined || m === method)
      && (path === undefined || p.split("?")[0] === path || matches(path, p.split("?")[0]!)));
  }

  /** How many times the page asked for `method path`, a route or a concrete path, its query ignored. */
  asked(method: string, path: string): number {
    return this.requests.filter(([m, p]) => m === method && (p.split("?")[0] === path || matches(path, p.split("?")[0]!))).length;
  }

  $(selector: string): HTMLElement {
    const found = document.querySelector<HTMLElement>(selector);
    if (!found) throw new Error(`nothing matches ${selector}`);
    return found;
  }

  all(selector: string): HTMLElement[] {
    return [...document.querySelectorAll<HTMLElement>(selector)];
  }

  text(selector: string): string {
    return (this.$(selector).textContent ?? "").trim();
  }

  texts(selector: string): string[] {
    return this.all(selector).map((e) => (e.textContent ?? "").trim());
  }

  /** Waits until `test` holds (or stops throwing), the page's promises and timers let run. */
  async until(test: () => unknown, timeout = 3000): Promise<void> {
    try {
      await waitFor(() => {
        const ok = test();
        if (ok === false) throw new Error("not yet");
      }, { timeout, onTimeout: (e) => e });
    } catch (e) {
      throw new Error(`waited ${timeout} ms for ${test.toString().slice(0, 300)}: ${(e as Error).message.split("\n")[0]}`);
    }
  }

  /** Waits until no request is in flight and none started over a few turns of the page's tasks: every read it made
   * has landed and drawn. */
  async idle(): Promise<void> {
    let quiet = 0;
    await this.until(() => {
      quiet = this.inFlight === 0 ? quiet + 1 : 0;
      return quiet >= 3;
    });
  }

  /** The router's address now: its path and search. */
  where(): string {
    const loc = this.router!.state.location;
    return loc.pathname + loc.search;
  }

  async go(address: string): Promise<void> {
    await act(async () => { await this.router!.navigate(address); });
  }

  close(): void {
    act(() => this.root?.unmount());
    this.box?.remove();
    document.querySelectorAll("[data-layer], dialog, [role=menu]").forEach((el) => el.remove());
    act(() => clearToasts());
    vi.unstubAllGlobals();
    if (CLIENT_WIDTH) Object.defineProperty(HTMLElement.prototype, "clientWidth", CLIENT_WIDTH);
    if (this.unexpected.length) throw new Error(`requests the test didn't expect: ${this.unexpected.join("; ")}`);
  }
}

/** The page at `address` (as `/applications`), `setup` run before it draws; resolved once its heading shows. One that
 * hasn't drawn within `limit` ms is closed, so the next test starts on an empty document. */
export async function open(address: string, setup: (p: Page) => void = () => {}, wait = "#view h1",
                           limit = FIRST_WAIT): Promise<Page> {
  stubBrowser();
  const p = new Page();
  setup(p);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = (init.method ?? "GET").toUpperCase();
    const path = String(url);
    p.requests.push([method, path, init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    p.inFlight += 1;
    try {
      await Promise.resolve();
      const answered = p.reply(method, path.split("?")[0]!, path.split("?")[1]);
      if (answered === null) {
        p.unexpected.push(`${method} ${path}`);
        return new Response("{}", { status: 599 });
      }
      return new Response(JSON.stringify(answered[1]), { status: answered[0] });
    } finally {
      setTimeout(() => { p.inFlight -= 1; }, 0);
    }
  }));
  p.router = createMemoryRouter([{ path: "/", element: h(Frame), hydrateFallbackElement: h("div"), children: PAGES }], { initialEntries: [address] });
  p.box = document.createElement("div");
  document.body.append(p.box);
  p.root = createRoot(p.box);
  act(() => p.root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(RouterProvider, { router: p.router! }))));
  try {
    await p.until(() => document.querySelector(wait) !== null, limit);
    await p.idle();
  } catch (e) {
    try { p.close(); } catch { /* the wait's own error is the one to read */ }
    throw e;
  }
  return p;
}

/** Holds back every answer to `method path` asked from now on, until the function it gives is called. */
export function hold(method: string, path: string): () => void {
  let release = () => {};
  const gate = new Promise<void>((done) => { release = done; });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const reply = await answer(url, init);
    if ((init.method ?? "GET").toUpperCase() === method && matches(path, String(url).split("?")[0]!)) await gate;
    return reply;
  });
  return release;
}

/** A click on `el` or the first match of a selector, inside act, the promises it started let run: in a browser each
 * click is a task of its own, so what a handler awaits has settled before the next. */
export async function click(target: HTMLElement | string): Promise<void> {
  const el = typeof target === "string" ? document.querySelector<HTMLElement>(target) : target;
  if (!el) throw new Error(`nothing to click: ${String(target)}`);
  await act(async () => {
    const at = { bubbles: true, cancelable: true, button: 0 };
    el.dispatchEvent(new MouseEvent("pointerdown", at));
    el.dispatchEvent(new MouseEvent("mousedown", at));       // Radix's tabs choose on the press, not the click
    el.dispatchEvent(new MouseEvent("pointerup", at));
    el.dispatchEvent(new MouseEvent("mouseup", at));
    el.click();
  });
}

/** A button by its words, inside `within` (the document by default). */
export function button(words: string, within: ParentNode = document): HTMLButtonElement {
  const found = [...within.querySelectorAll<HTMLButtonElement>("button")].find((b) => (b.textContent ?? "").trim() === words);
  if (!found) throw new Error(`no button ${words}`);
  return found;
}

/** A field's value set as typing sets it, its change event sent. */
export async function fill(target: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | string,
                           value: string): Promise<void> {
  const el = typeof target === "string" ? document.querySelector<HTMLInputElement>(target)! : target;
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
    : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
}
