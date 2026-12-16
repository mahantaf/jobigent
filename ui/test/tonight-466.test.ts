// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards; issue 466), in jsdom: a
// card for every kind of stop, its words (what happened, what it cost, how often a second run worked, what to do) and
// its buttons in their order; what each button does; each free action's request and its toast; Dismiss asks first;
// a paid one asks through the Ask; a card that leaves moves the count and the filled button and hands focus to the
// next card's first button; Watch's buttons; and no code, id or job kind in any card's or alarm's text.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentToast } from "../src/kit/Toast";
import { Needs, type Shown } from "../src/pages/tonight/Cards";
import { Watch } from "../src/pages/tonight/Side";
import { type Need, type TonightRead, needKey } from "../src/pages/tonight/model";
import {
  DISMISS_LINE, DISMISSED, QUEUED_AGAIN, addAddress, changesWords, costWords, kindOf, planOf, retriedWords,
} from "../src/pages/tonight/needs";
import full from "../sample/tonight.json";
import almost from "../sample/tonight@almost.json";
import cards from "../sample/tonight@cards.json";
import empty from "../sample/tonight@empty.json";
import long from "../sample/tonight@long.json";
import off from "../sample/tonight@off.json";
import ready from "../sample/tonight@ready.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const CARDS = cards as unknown as TonightRead;
const STATES = { full, almost, cards, empty, long, off, ready } as unknown as Record<string, TonightRead>;
const STOPS = ["answers", "went_through", "revised_page", "review_held", "stopped", "fill_stopped", "link_unread"];

let root: Root | null = null;
let box: HTMLElement | null = null;
let where = "";

function Where() {
  const location = useLocation();
  where = `${location.pathname}${location.search}`;
  return null;
}

function draw(element: ReactElement): HTMLElement {
  box = document.createElement("div");
  box.id = "view";
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(MemoryRouter, { initialEntries: ["/tonight"] }, element, h(Where)))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.querySelectorAll("[data-layer]").forEach((el) => el.remove());
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

async function settle(): Promise<void> {
  for (let i = 0; i < 8; i++) await act(async () => { await Promise.resolve(); });
}

function shown(read: TonightRead, leaving: ReadonlySet<string> = new Set()): Shown[] {
  return read.needs.map((need, i) => ({ key: needKey(need, i), need, leaving: leaving.has(needKey(need, i)) }));
}

/** The cards of a read, with a filled first card, drawn alone. */
function drawCards(read: TonightRead, cleared: (key: string) => void = () => {}, gone: (key: string) => void = () => {}) {
  const list = shown(read);
  return draw(h(Needs, { shown: list, count: list.length, filled: { at: "need", key: list[0]!.key }, all: true,
                         onAll: () => {}, open: true, onOpen: () => {}, onCleared: cleared, onGone: gone }));
}

function card(el: HTMLElement, stop: string, nth = 0): HTMLElement {
  return el.querySelectorAll<HTMLElement>(`[data-stop=${stop}]`)[nth]!;
}

function buttons(el: HTMLElement): string[] {
  return [...el.querySelectorAll(".tn-acts > .btn")].map((b) => b.textContent!.trim());
}

function click(el: HTMLElement, label: string): void {
  const button = [...el.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent!.trim() === label);
  if (!button) throw new Error(`no button ${label}: ${buttons(el).join(", ")}`);
  act(() => button.click());
}

/** fetch answering every request with `reply`, keeping what was sent. */
function stubFetch(reply: (url: string) => [number, unknown] = () => [200, { ok: true }]) {
  const sent: [string, string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    sent.push([url, init.method ?? "GET", init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    const [status, body] = reply(url);
    return new Response(JSON.stringify(body), { status });
  }));
  return sent;
}

describe("a card's words", () => {
  it("what it cost, and how often a second run worked", () => {
    expect([costWords(0.19), costWords(0.001), costWords(0)]).toEqual(["It cost $0.19.", "It cost under a cent.", "It cost nothing."]);
    const tailor = CARDS.needs.find((n) => n.stop === "stopped" && n.kind_said === "tailor")!;
    expect(retriedWords(tailor)).toBe("Of your last 4 tailors that stopped this way, 3 passed on the next run.");
    const search = CARDS.needs.find((n) => n.kind_said === "company search")!;
    expect(retriedWords(search)).toBe("The one company search that stopped this way didn't pass on the next run.");
    expect(retriedWords(CARDS.needs[0]!)).toBeNull();
    expect(retriedWords({ kind_said: "form fill", next: { said: "", actions: [], retried: { of: 3, passed: 1 } } }))
      .toBe("Of your last 3 form fills that stopped this way, 1 passed on the next run.");
  });

  it("a revised page waiting says its count of changes beside its title, once the API sends it", () => {
    const revised = CARDS.needs.find((n) => n.stop === "revised_page")!;
    expect(changesWords(revised)).toBeNull();                          // not served yet: nothing drawn
    expect(changesWords({ ...revised, changes: 3 })).toBe("with 3 changes");
    expect(changesWords({ ...revised, changes: 1 })).toBe("with 1 change");
    expect(changesWords({ ...CARDS.needs[0]!, changes: 3 })).toBeNull();
    const el = drawCards({ ...CARDS, needs: CARDS.needs.map((n) => (n.stop === "revised_page" ? { ...n, changes: 4 } : n)) });
    const c = card(el, "revised_page");
    expect(c.querySelector("h3")!.textContent).toBe(revised.title_said);
    expect(c.querySelector("[data-changes]")!.textContent).toBe("with 4 changes");
    expect(buttons(c)[0]).toBe("Compare the pages");
    expect(card(el, "went_through").querySelector("[data-changes]")).toBeNull();
  });

  it("the cards fixture holds every kind of stop", () => {
    expect(new Set(CARDS.needs.map((n) => n.stop))).toEqual(new Set(STOPS));
  });

  it("draws every kind: the title, the posting, what happened and its cost, what to do, the buttons in order", () => {
    const el = drawCards(CARDS);
    expect(el.querySelectorAll(".tn-card").length).toBe(CARDS.needs.length);
    for (const need of CARDS.needs) {
      const c = el.querySelector<HTMLElement>(`[data-k="${needKey(need, CARDS.needs.indexOf(need))}"]`)!;
      expect(c.querySelector("h3")!.textContent).toBe(need.title_said);
      expect(c.querySelector("[data-happened]")!.textContent).toContain(need.said);
      expect(c.querySelector("[data-spent]")!.textContent).toBe(costWords(need.cost));
      expect(c.querySelector("[data-todo]")!.textContent).toBe(`What to do: ${need.next.said}`);
      expect(buttons(c)).toEqual(need.next.actions.map((a) => a.label));
    }
    expect(buttons(card(el, "went_through"))).toEqual(["It was sent", "It wasn't"]);
    expect(buttons(card(el, "revised_page"))).toEqual(["Compare the pages", "Use the revised page", "Keep the current one"]);
    expect(buttons(card(el, "review_held"))).toEqual(["Open the review", "Accept anyway", "Run again"]);
    expect(buttons(card(el, "link_unread"))).toEqual(["Add it again", "Dismiss"]);
    expect(buttons(card(el, "fill_stopped"))).toEqual(["Run again", "Dismiss"]);
    expect(card(el, "stopped").querySelector("[data-retried]")!.textContent)
      .toBe("Of your last 4 tailors that stopped this way, 3 passed on the next run.");
    expect(card(el, "stopped", 2).querySelector("[data-happened]")!.textContent).toContain("It stopped and waits for you.");
    // the first card's first button is the page's one filled button; a paid one is outlined, Dismiss quiet
    expect(el.querySelectorAll(".btn.filled").length).toBe(1);
    expect(card(el, "went_through").querySelector(".btn")!.className).toContain("filled");
    const review = card(el, "review_held").querySelectorAll<HTMLElement>(".btn");
    expect([...review].map((b) => b.dataset.kind)).toEqual(["tonal", "outlined", "outlined"]);
    expect(card(el, "link_unread").querySelectorAll<HTMLElement>(".btn")[1]!.dataset.kind).toBe("quiet");
  });
});

describe("what a button does", () => {
  const action = (stop: string, label: string, nth = 0) => {
    const need = CARDS.needs.filter((n) => n.stop === stop)[nth]!;
    return { need, action: need.next.actions.find((a) => a.label === label)! };
  };

  it("a page opens, Add opens through its address, a paid route asks, Dismiss asks, any other is sent", () => {
    const compare = action("revised_page", "Compare the pages");
    expect(planOf(compare.action, compare.need)).toEqual({ does: "open", to: "/page/310/compare" });
    const again = action("link_unread", "Add it again");
    expect(planOf(again.action, again.need)).toEqual({ does: "add", to: "?add=posting&url=https%3A%2F%2Fboards.example.com%2Facme%2Fjobs%2F991" });
    const run = action("review_held", "Run again");
    expect(planOf(run.action, run.need)).toMatchObject({ does: "ask", paid: "send-to-model", kind: "review_resume",
                                                          values: { job_id: 4821 }, title: "Run the review again for Quarry Labs?", done: QUEUED_AGAIN });
    const free = action("stopped", "Run again", 1);          // a company search: no model, so no question
    expect(planOf(free.action, free.need)).toMatchObject({ does: "send", done: QUEUED_AGAIN, leaves: true });
    const dismiss = action("fill_stopped", "Dismiss");
    expect(planOf(dismiss.action, dismiss.need)).toMatchObject({ does: "dismiss", done: DISMISSED });
    const answer = action("answers", "Answer");
    expect(planOf(answer.action, answer.need)).toEqual({ does: "answer" });   // its questions in the card (issue 473)
    const tailor = (full as unknown as TonightRead).needs[1]!;
    expect(planOf(tailor.next.actions[0]!, tailor)).toMatchObject({ does: "ask", paid: "tailor", body: { posting_id: 1208 } });
    expect(kindOf(tailor.next.actions[0]!, 0, false)).toBe("outlined");
    expect(kindOf(tailor.next.actions[0]!, 0, true)).toBe("filled");
  });

  it("Watch's Add company opens Add with the company named, Open Settings opens Settings", () => {
    const board = CARDS.watch.find((a) => a.kind === "empty_board")!;
    const add = board.next.actions[0]!;
    expect(planOf(add, null)).toEqual({ does: "add", to: "?add=company&name=Tessellate" });
    expect(addAddress({ label: "Add company", method: "POST", path: "/api/companies", body: { name: "A", url: "https://a.example/jobs" },
                        paid: false, kind: null })).toBe("?add=company&url=https%3A%2F%2Fa.example%2Fjobs&name=A");
    const ceiling = CARDS.watch.find((a) => a.kind === "daily_ceiling")!;
    expect(planOf(ceiling.next.actions[0]!, null)).toEqual({ does: "open", to: "/settings" });
  });
});

describe("each answer's request and toast", () => {
  it("It was sent and It wasn't post the answer and toast it; the card is cleared", async () => {
    const sent = stubFetch();
    const cleared: string[] = [];
    const el = drawCards(CARDS, (k) => cleared.push(k));
    click(card(el, "went_through"), "It was sent");
    await settle();
    expect(sent).toEqual([["/api/applications/306/submitted", "POST", { sent: true }]]);
    expect(currentToast()?.text).toBe("Recorded as sent.");
    expect(cleared).toEqual([needKey(CARDS.needs[0]!, 0)]);
    click(card(el, "went_through"), "It wasn't");
    await settle();
    expect(sent[1]).toEqual(["/api/applications/306/submitted", "POST", { sent: false }]);
    expect(currentToast()?.text).toBe("Kept as filled, not submitted.");
  });

  it("Accept anyway, Use the revised page, Keep the current one and a free Run again, each its toast", async () => {
    const sent = stubFetch();
    const el = drawCards(CARDS);
    const cases: [string, string, number, string, string][] = [
      ["review_held", "Accept anyway", 0, "/api/jobs/4821/accept", "Accepted: the page landed."],
      ["revised_page", "Use the revised page", 0, "/api/jobs/4820/use-revised", "The revised page landed."],
      ["revised_page", "Keep the current one", 0, "/api/jobs/4820/keep-current", "The current page stays."],
      ["stopped", "Run again", 1, "/api/jobs/4822/answer", QUEUED_AGAIN],
    ];
    for (const [stop, label, nth, path, toast] of cases) {
      click(card(el, stop, nth), label);
      await settle();
      expect(sent.at(-1)!.slice(0, 2)).toEqual([path, "POST"]);
      expect(currentToast()?.text).toBe(toast);
    }
    expect(currentToast()?.text).not.toMatch(/4822|discover|company_search/);    // Queued again names no job
  });

  it("a refusal toasts its sentence, and the card stays", async () => {
    stubFetch(() => [409, { detail: "That page was already sent." }]);
    const cleared: string[] = [];
    const el = drawCards(CARDS, (k) => cleared.push(k));
    click(card(el, "review_held"), "Accept anyway");
    await settle();
    expect(currentToast()?.text).toBe("That page was already sent.");
    expect(cleared).toEqual([]);
  });

  it("Dismiss asks first, and sends only on its own button", async () => {
    const sent = stubFetch();
    const cleared: string[] = [];
    const el = drawCards(CARDS, (k) => cleared.push(k));
    click(card(el, "fill_stopped"), "Dismiss");
    await settle();
    const dialog = document.querySelector<HTMLElement>("[data-k=dismiss]")!;
    expect(dialog.querySelector("h2")!.textContent).toBe("Dismiss this?");
    expect(dialog.textContent).toContain(DISMISS_LINE);
    expect(dialog.textContent).toContain("Juniper Health: the form fill stopped");
    expect(sent).toEqual([]);
    click(dialog, "Keep it");
    await settle();
    expect(sent).toEqual([]);
    click(card(el, "fill_stopped"), "Dismiss");
    await settle();
    click(document.querySelector<HTMLElement>("[data-k=dismiss]")!, "Dismiss");
    await settle();
    expect(sent).toEqual([["/api/jobs/4830/dismiss", "POST", {}]]);
    expect(currentToast()?.text).toBe(DISMISSED);
    expect(cleared).toHaveLength(1);
  });

  it("a paid Run again asks through the Ask before anything is sent", async () => {
    const sent = stubFetch((url) => [200, url.endsWith("/estimates") ? {} : { budget: { spent: 1, ceiling: 10 } }]);
    const el = drawCards(CARDS);
    click(card(el, "review_held"), "Run again");
    await settle();
    expect(document.querySelector("[data-k=ask] h2")!.textContent).toBe("Run the review again for Quarry Labs?");
    expect(sent.filter(([, method]) => method === "POST")).toEqual([]);
  });

  it("Add it again opens Add through its address, and the answers card's Answer opens its questions", async () => {
    const sent = stubFetch();
    const el = drawCards(CARDS);
    click(card(el, "link_unread"), "Add it again");
    expect(where).toBe("/tonight?add=posting&url=https%3A%2F%2Fboards.example.com%2Facme%2Fjobs%2F991");
    click(card(el, "answers"), "Answer");
    expect(card(el, "answers").querySelector("[data-parked]")).not.toBeNull();
    click(card(el, "revised_page"), "Compare the pages");
    expect(where).toBe("/page/310/compare");
    expect(sent.filter(([, method]) => method !== "GET")).toEqual([]);   // the open card reads its questions, sends nothing
  });
});

describe("a card leaving", () => {
  it("hands focus to the next card's first button, or the section's heading", async () => {
    stubFetch();
    const read = { ...CARDS, needs: CARDS.needs.slice(0, 2) } as TonightRead;
    const list = shown(read);
    let leaving = new Set<string>();
    const gone: string[] = [];
    const render = () => h(Needs, { shown: shown(read, leaving).filter((s) => !gone.includes(s.key)), count: list.length - leaving.size,
                                    filled: { at: "need", key: list[0]!.key }, all: false, onAll: () => {},
                                    open: true, onOpen: () => {}, onCleared: (k: string) => { leaving = new Set([...leaving, k]); act(() => root!.render(wrap())); },
                                    onGone: (k: string) => { gone.push(k); } });
    const wrap = () => h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, render()));
    box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
    act(() => root!.render(wrap()));
    const first = card(box, "went_through").querySelector<HTMLButtonElement>(".btn")!;
    first.focus();
    act(() => first.click());
    await settle();
    expect(gone).toEqual([list[0]!.key]);                     // jsdom has no animations: it leaves at once
    expect(document.activeElement?.textContent).toBe("Compare the pages");
    expect(box.querySelector("#tn-h-needs")!.textContent).toBe("Needs you 1");
    act(() => root!.render(wrap()));
    const last = card(box, "revised_page").querySelectorAll<HTMLButtonElement>(".btn")[1]!;
    last.focus();
    act(() => last.click());
    await settle();
    expect(document.activeElement?.id).toBe("tn-h-needs");
  });
});

describe("no internal names", () => {
  /** Every snake_case code and job kind the API may send, and each need's ids. */
  const CODES = /\b[a-z]+_[a-z_]+\b/;

  for (const [name, read] of Object.entries(STATES)) {
    it(`no code, id or job kind on any card or alarm of ${name}`, () => {
      if (read.needs.length) drawCards(read);
      else draw(h("div"));
      const watch = document.createElement("div");
      box!.append(watch);
      const wroot = createRoot(watch);
      act(() => wroot.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, h(Watch, { watch: read.watch })))));
      watch.querySelectorAll("details").forEach((d) => { d.open = true; });
      const text = box!.textContent!;
      expect(text).not.toMatch(CODES);
      for (const need of read.needs as Need[]) {
        for (const id of [need.job_id, need.application_id, need.posting_id]) {
          if (id !== null) expect(text).not.toMatch(new RegExp(`\\b${id}\\b`));
        }
        if (need.kind) expect(text).not.toContain(need.kind);
        if (need.reason) expect(text).not.toContain(need.reason);
      }
      for (const alarm of read.watch) expect(text).not.toContain(alarm.kind);
      act(() => wroot.unmount());
    });
  }
});
