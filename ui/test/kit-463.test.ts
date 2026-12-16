// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two, The paid question; issue 463): kit
// two in jsdom. The Ask's sentences for many, one, three and no past jobs and for a free run, nothing before the estimate
// lands; the quote sent with the request and the after-action read; a refusal above the buttons, cleared by
// the next edit; Escape closing one layer at a time; focus back on the opener, or on the heading when it is gone; the
// dialog's and the drawer's trap; the menu's keys; one toast at a time and Undo's seven seconds.

import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import {
  Ask, Button, Dialog, Drawer, LIFE, Menu, Toaster, clearToasts, currentToast, durationWords, freeQuote, layers,
  quoteOf, todayWords, toast, withQuote,
} from "../src/kit";
import type { components } from "../src/api/schema";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Estimate = components["schemas"]["Estimate"];

function estimate(over: Partial<Estimate>): Estimate {
  return { jobs: 12, cost: 0.24, seconds: 180, low: 0.22, high: 0.27, n: 12, noun_said: "tailor", nouns_said: "tailors",
           ...over };
}

let root: Root | null = null;
let box: HTMLElement | null = null;
let client: QueryClient;

function draw(element: ReactElement): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client }, h(MemoryRouter, null, element))));
  return box;
}

function $(selector: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(selector);
  if (!found) throw new Error(`nothing matches ${selector}`);
  return found;
}

function press(key: string, options: KeyboardEventInit = {}): void {
  act(() => {
    (document.activeElement ?? document.body).dispatchEvent(
      new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...options }));
  });
}

function click(element: HTMLElement): void {
  act(() => element.click());
}

async function settle(): Promise<void> {
  for (let i = 0; i < 5; i += 1) await act(async () => { await Promise.resolve(); });
}

beforeEach(() => {
  client = makeQueryClient();
  const heading = document.createElement("h1");
  heading.textContent = "Kit";
  const view = document.createElement("div");
  view.id = "view";
  view.append(heading);
  document.body.append(view);
});

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.body.innerHTML = "";
  root = null;
  box = null;
  clearToasts();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("the Ask's words", () => {
  it("quotes many past jobs as the middle half, with the time", () => {
    const q = quoteOf(estimate({}));
    expect(q.figure).toBe("$0.22 to $0.27");
    expect(q.line).toBe("The whole job, every pass counted: the middle half of your last 12 tailors. About 3 minutes.");
    expect(q.quoted).toEqual({ low: 0.22, high: 0.27 });
  });

  it("says how many past jobs it has under four: three, and one", () => {
    expect(quoteOf(estimate({ n: 3, jobs: 3 })).line)
      .toBe("The whole job, every pass counted: your 3 tailors so far. About 3 minutes.");
    const one = quoteOf(estimate({ n: 1, jobs: 1, low: 0.09, high: 0.09, cost: 0.09, seconds: 50,
                                   noun_said: "review", nouns_said: "reviews" }));
    expect(one.figure).toBe("$0.09");
    expect(one.line).toBe("The whole job, every pass counted: your only review so far. About 50 seconds.");
    expect(one.quoted).toEqual({ low: 0.09, high: 0.09 });
  });

  it("says no cost yet with none run, and sends no quote", () => {
    const q = quoteOf(estimate({ n: 0, jobs: 0, cost: null, low: null, high: null, seconds: null }));
    expect(q).toEqual({ figure: "", line: "No cost yet: none has run.", quoted: null });
  });

  it("says Free and why for a free run", () => {
    expect(freeQuote("It calls no model.")).toEqual({ figure: "Free", line: "It calls no model.", quoted: null });
  });

  it("quotes nothing before the estimate lands", () => {
    expect(quoteOf(undefined)).toEqual({ figure: "", line: "", quoted: null });
  });

  it("words the time and the day's spend", () => {
    expect(durationWords(40)).toBe("About 40 seconds.");
    expect(durationWords(70)).toBe("About 1 minute.");
    expect(durationWords(null)).toBeNull();
    expect(todayWords({ spent: 3.18, ceiling: 10 })).toBe("Today so far: $3.18 of $10.00.");
    expect(todayWords(undefined)).toBeNull();
    expect(withQuote({ posting_id: 4 }, { low: 1, high: 2 })).toEqual({ posting_id: 4, quoted: { low: 1, high: 2 } });
    expect(withQuote({ posting_id: 4 }, null)).toEqual({ posting_id: 4 });
  });
});

const BUDGET = { since: "2026-11-24T00:00:00Z", resets_at: "2026-11-25T00:00:00Z", spent: 3.18, ceiling: 10, overdraft: 0,
                 calls: 40, per_posting: null, fit: null };

function AskHost({ free }: { readonly free?: string }) {
  const [open, setOpen] = useState(false);
  return h("div", null,
    h(Button, { kind: "tonal", "data-k": "asker", onClick: () => setOpen(true) }, "Tailor"),
    h(Ask, { open, onClose: () => setOpen(false), action: "tailor", body: { posting_id: 1207 }, title: "Tailor a page?",
             go: "Tailor", ...(free !== undefined ? { free } : {}) }));
}

describe("the Ask", () => {
  function seed(over: Partial<Estimate> = {}) {
    client.setQueryData(["estimates"], { tailor_resume: estimate(over) });
    client.setQueryData(["activity"], { budget: BUDGET });
  }

  it("shows the range, where it comes from and today's spend, then sends the quote and hands focus back", async () => {
    seed();
    const sent: { url: string; body: unknown }[] = [];
    const reads: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      if (init.method === "GET") {
        reads.push(url);
        const posted = sent.length > 0;
        return new Response(JSON.stringify(url === "/api/activity"
          ? { budget: { ...BUDGET, spent: posted ? 3.27 : 3.18 } }
          : { tailor_resume: estimate({}) }), { status: 200 });
      }
      sent.push({ url, body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify({ id: 7 }), { status: 200 });
    }));
    draw(h(AskHost));
    const asker = $("[data-k=asker]");
    asker.focus();
    click(asker);
    await settle();
    const ask = $("[data-k=ask]");
    expect(ask.getAttribute("aria-modal")).toBe("true");
    expect(ask.querySelector("[data-figure]")?.textContent).toBe("$0.22 to $0.27");
    expect(ask.querySelector("[data-line]")?.textContent)
      .toBe("The whole job, every pass counted: the middle half of your last 12 tailors. About 3 minutes.");
    expect(ask.querySelector("[data-today]")?.textContent).toBe("Today so far: $3.18 of $10.00.");
    expect(sent).toEqual([]);                            // nothing is sent before its button
    expect(document.activeElement).toBe(ask.querySelector("[data-go]"));
    const spendReads = () => reads.filter((url) => url === "/api/activity").length;
    const readBefore = spendReads();
    click(ask.querySelector<HTMLElement>("[data-go]")!);
    await settle();
    expect(sent[0]).toEqual({ url: "/api/tailor", body: { posting_id: 1207, quoted: { low: 0.22, high: 0.27 } } });
    await settle();
    expect(spendReads()).toBeGreaterThan(readBefore);   // the spend is asked again at once
    expect(client.getQueryData<{ budget: { spent: number } }>(["activity"])?.budget.spent).toBe(3.27);   // asked again at once
    expect(document.querySelector("[data-k=ask]")?.closest(".ov-wrap")?.classList.contains("out")).toBe(true);
    expect(document.activeElement).toBe(asker);
  });

  it("sends no quote with none run, and keeps a refusal above its buttons until the next edit", async () => {
    seed({ n: 0, jobs: 0, cost: null, low: null, high: null, seconds: null });
    const bodies: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      if (url === "/api/tailor") bodies.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify({ detail: "Today's limit is reached." }), { status: 409 });
    }));
    draw(h(AskHost));
    click($("[data-k=asker]"));
    await settle();
    expect($("[data-k=ask] [data-line]").textContent).toBe("No cost yet: none has run.");
    expect(document.querySelector("[data-k=ask] [data-figure]")).toBeNull();
    click($("[data-k=ask] [data-go]"));
    await settle();
    expect(bodies).toEqual([{ posting_id: 1207 }]);
    const error = $("[data-k=ask] [data-error]");
    expect(error.textContent).toBe("Today's limit is reached.");
    expect(error.nextElementSibling?.className).toBe("dlg-foot");   // above its buttons
    act(() => { $("[data-k=ask]").dispatchEvent(new Event("input", { bubbles: true })); });
    expect(document.querySelector("[data-k=ask] [data-error]")).toBeNull();
  });

  it("says Free and why, reads no estimate and sends no quote", async () => {
    client.setQueryData(["activity"], { budget: BUDGET });
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      urls.push(url);
      return new Response("{}", { status: 200 });
    }));
    draw(h(AskHost, { free: "The extension calls no model." }));
    click($("[data-k=asker]"));
    await settle();
    expect($("[data-k=ask] [data-figure]").textContent).toBe("Free");
    expect($("[data-k=ask] [data-line]").textContent).toBe("The extension calls no model.");
    expect(urls).not.toContain("/api/estimates");
  });
});

describe("the layers", () => {
  function Nested() {
    const [open, setOpen] = useState(false);
    return h("div", null,
      h(Button, { "data-k": "opener", onClick: () => setOpen(true) }, "Open"),
      h(Dialog, { open, onClose: () => setOpen(false), title: "Add",
                  footer: h(Menu, { label: "More", "data-k": "menu", items: [
                    { key: "a", label: "First", onSelect: () => undefined },
                    { key: "b", label: "Second", onSelect: () => undefined },
                    { key: "c", label: "Third", disabled: "Not now.", onSelect: () => undefined },
                  ] }) },
        h("input", { "aria-label": "Name", "data-k": "name" })));
  }

  it("closes one layer a press of Escape, and focus goes back to each opener", () => {
    vi.useFakeTimers();
    draw(h(Nested));
    const opener = $("[data-k=opener]");
    opener.focus();
    click(opener);
    expect(layers()).toHaveLength(1);
    const menuButton = $("[data-k=menu]");
    menuButton.focus();
    click(menuButton);
    expect(layers()).toHaveLength(2);
    expect(document.activeElement?.textContent).toBe("First");
    press("ArrowDown");
    expect(document.activeElement?.textContent).toBe("Second");
    press("End");
    expect(document.activeElement?.textContent).toBe("Third");
    press("Home");
    expect(document.activeElement?.textContent).toBe("First");
    press("ArrowUp");
    expect(document.activeElement?.textContent).toBe("Third");
    press("Escape");
    expect(layers()).toHaveLength(1);
    expect(document.activeElement).toBe(menuButton);
    expect($("[role=menu]").classList.contains("out")).toBe(true);   // it fades out
    act(() => { vi.advanceTimersByTime(100); });
    expect(document.querySelector("[role=menu]")).toBeNull();
    expect(document.querySelector("dialog[open]")).not.toBeNull();
    press("Escape");
    expect(layers()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
    act(() => { vi.advanceTimersByTime(200); });
    expect(document.querySelector("dialog")).toBeNull();
  });

  it("keeps Tab inside the dialog", () => {
    draw(h(Nested));
    click($("[data-k=opener]"));
    const dialog = $("dialog[open]");
    const inside = [...dialog.querySelectorAll<HTMLElement>("button, input")];
    inside[inside.length - 1]!.focus();
    press("Tab");
    expect(document.activeElement).toBe(inside[0]);
    press("Tab", { shiftKey: true });
    expect(document.activeElement).toBe(inside[inside.length - 1]);
  });

  it("hands focus to the page's heading when the opener is gone, and the drawer traps focus", () => {
    function Gone() {
      const [open, setOpen] = useState(false);
      const [here, setHere] = useState(true);
      return h("div", null,
        here ? h(Button, { "data-k": "opener", onClick: () => setOpen(true) }, "Open") : null,
        h(Drawer, { open, onClose: () => setOpen(false), title: "Kestrel",
                    footer: h(Button, { "data-k": "archive", onClick: () => { setHere(false); setOpen(false); } }, "Archive") },
          h("button", { type: "button", "data-k": "inner" }, "Inner")));
    }
    draw(h(Gone));
    const opener = $("[data-k=opener]");
    opener.focus();
    click(opener);
    expect(document.activeElement?.textContent).toBe("Kestrel");     // its heading
    $("[data-k=archive]").focus();
    press("Tab");
    expect($("dialog.drawer").contains(document.activeElement)).toBe(true);
    click($("[data-k=archive]"));
    expect(document.activeElement).toBe($("#view h1"));
  });
});

describe("toasts", () => {
  it("shows one at a time, a new one in the old one's place, and clears when a dialog opens", () => {
    vi.useFakeTimers();
    function Host() {
      const [open, setOpen] = useState(false);
      return h("div", null, h(Toaster), h(Button, { "data-k": "open", onClick: () => setOpen(true) }, "Open"),
               h(Dialog, { open, onClose: () => setOpen(false), title: "A dialog" }));
    }
    draw(h(Host));
    act(() => toast("First."));
    expect(document.querySelector("[data-toasts] .toast")!.classList.contains("swap")).toBe(false);   // it rises
    act(() => {
      toast("Second.");
      toast("Third.", { undo: true, action: { label: "Undo", run: () => undefined } });
    });
    const shown = document.querySelectorAll("[data-toasts] .toast");
    expect(shown).toHaveLength(1);
    expect(shown[0]!.textContent).toContain("Third.");
    expect(shown[0]!.classList.contains("swap")).toBe(true);
    expect(shown[0]!.querySelector(".drain")).not.toBeNull();
    act(() => { vi.advanceTimersByTime(LIFE.undo - 10); });
    expect(currentToast()?.text).toBe("Third.");
    act(() => { vi.advanceTimersByTime(20); });
    expect(currentToast()).toBeNull();
    act(() => toast("Poll queued."));
    expect(document.querySelector("[data-toasts] .toast .drain")).toBeNull();
    click($("[data-k=open]"));
    expect(currentToast()).toBeNull();
  });

  it("runs Undo and goes", () => {
    const undone = vi.fn();
    draw(h(Toaster));
    act(() => toast("Archived Kestrel.", { undo: true, action: { label: "Undo", run: undone } }));
    click($("[data-toasts] .toast button"));
    expect(undone).toHaveBeenCalledOnce();
    expect(currentToast()).toBeNull();
  });
});
