// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; issue 465), in jsdom: the headline's
// sentences, a row's step and next step, the one filled button in every fixture state, the side column's words, the
// empty page's next run, and Tonight's run: every change saves all four, on with no budget is refused before anything
// is sent, and a refusal puts the switch back.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentToast } from "../src/kit/Toast";
import { NightlyRun } from "../src/pages/tonight/NightlyRun";
import {
  NIGHTLY_OFF, NO_NIGHT_BUDGET, type Nightly, type Row, type TonightRead, backlogWords, clock12, dateWords, filledAt, grouped, headline,
  isEmpty, nextRunWords, nightlyBody, nightlyLine, rowView,
} from "../src/pages/tonight/model";
import full from "../sample/tonight.json";
import almost from "../sample/tonight@almost.json";
import empty from "../sample/tonight@empty.json";
import long from "../sample/tonight@long.json";
import off from "../sample/tonight@off.json";
import ready from "../sample/tonight@ready.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const STATES = { full, almost, empty, long, off, ready } as unknown as Record<string, TonightRead>;
const FULL = STATES.full!;

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(element: ReactElement): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null, element))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

async function settle(): Promise<void> {
  for (let i = 0; i < 5; i++) await act(async () => { await Promise.resolve(); });
}

describe("the headline", () => {
  it("says what needs him and what is ready, and dims a sentence with nothing", () => {
    expect(headline(FULL)).toEqual({ needs: "3 things need you.", needsNone: false, ready: "2 pages are ready to send.", readyNone: false });
    const none = headline({ headline: { needs: 0, ready: 1, night_said: "" } });
    expect(none).toMatchObject({ needs: "Nothing needs you.", needsNone: true, ready: "1 page is ready to send." });
  });
});

describe("numbers and the date, by hand", () => {
  it("groups thousands and names the day as the browser's own words would", () => {
    expect([grouped(0), grouped(999), grouped(1262), grouped(26947), grouped(1234567)]).toEqual(["0", "999", "1,262", "26,947", "1,234,567"]);
    const day = new Date(2026, 10, 24, 18, 0);
    expect(dateWords(day)).toBe(day.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" }));
  });
});

describe("a row's step and next step", () => {
  const row = (lane: keyof TonightRead, i: number) => (FULL[lane] as Row[])[i]!;
  it("follows the workspace's order", () => {
    expect(rowView(row("ready", 0))).toMatchObject({ at: 3, next: "Fill the form", button: "Fill the form", spends: false });
    expect(rowView(row("almost", 0))).toMatchObject({ at: 2, next: "Review this page", button: "Review", spends: true });
    expect(rowView(row("almost", 1))).toMatchObject({ next: "Compare the pages" });
    expect(rowView(row("almost", 2))).toMatchObject({ next: "Revise", button: "Revise" });
    expect(rowView(row("to_tailor", 0))).toMatchObject({ at: 1, button: "Tailor", spends: true });
  });
  it("a running tailor is its pass of three from the frame's jobs, a review a moving bar, a waiting triage its words", () => {
    const tailor = rowView(row("moving", 0), new Map([[4812, { pass: 2, passes: 3 }]]));
    expect(tailor.busy).toMatchObject({ words: "Tailoring, pass 2 of 3", shape: "segments" });
    expect(tailor.button).toBeNull();
    expect(rowView(row("moving", 0)).busy).toMatchObject({ words: "Tailoring the page.", amount: null });
    expect(rowView(row("moving", 1)).busy).toMatchObject({ words: "Reviewing the page.", amount: null });
    expect(rowView(row("moving", 2))).toMatchObject({ busy: null, queued: "Waits for tonight's run, from 10:00 PM.", button: null });
  });
});

describe("the one filled button", () => {
  it("is the first ready row, else the first almost row, else the first need's action, else Add a posting", () => {
    // Needs you sits under Ready to send and Almost ready since issue 1085: its action holds the button after theirs.
    expect(filledAt(STATES.full!)).toEqual({ at: "row", lane: "ready", id: 1202 });
    expect(filledAt({ ...STATES.full!, ready: [], almost: [] })).toEqual({ at: "need", key: expect.stringMatching(/^went_through-4790/) });
    expect(filledAt(STATES.long!)).toEqual({ at: "row", lane: "ready", id: 1202 });
    expect(filledAt(STATES.ready!)).toEqual({ at: "row", lane: "ready", id: 1202 });
    expect(filledAt(STATES.almost!)).toEqual({ at: "row", lane: "almost", id: 1203 });
    expect(filledAt(STATES.empty!)).toEqual({ at: "add" });
    expect(filledAt(STATES.off!)).toEqual({ at: "add" });
    expect(isEmpty(STATES.off!)).toBe(true);
    expect(isEmpty(STATES.full!)).toBe(false);
  });
});

describe("the side column and the empty page", () => {
  it("Not read yet counts, prices and nights", () => {
    expect(backlogWords(FULL.backlog)).toEqual({ waiting: "212 postings wait for the model.",
                                                 cost: "Reading them all costs about $4.45. At $6.00 a night that is about 1 night." });
    expect(backlogWords(STATES.off!.backlog).cost).toBe("Reading them all costs about $4.45. With no nightly budget, no night reads them.");
    expect(backlogWords(STATES.empty!.backlog)).toEqual({ waiting: "No posting waits for the model.", cost: null });
  });
  it("the next run's time, the run on now, or that nothing runs", () => {
    const n = FULL.tonight;
    expect(nextRunWords(n, new Date("2026-11-25T04:52:00Z"))).toBe("The next run starts in 1 hour 8 minutes, at 10:00 PM.");
    expect(nextRunWords(n, new Date("2026-11-25T07:00:00Z"))).toBe("Tonight's run is on now.");
    expect(nextRunWords(n, new Date("2026-11-26T07:00:00Z"))).toBe("The next run starts at 10:00 PM.");
    expect(nextRunWords({ ...n, on: false }, new Date())).toBe(NIGHTLY_OFF);
  });
  it("what tonight's run still takes, in its three forms", () => {
    const n = FULL.tonight;
    expect(clock12("22:00")).toBe("10:00 PM");
    expect(nightlyLine(n)).toBe("Tonight, 10:00 PM to 7:00 AM: 4 postings waiting in its run and 38 more to triage, budget $6.00, then the poller's newest, 20 at a time.");
    expect(nightlyLine({ ...n, on: false })).toBe("Nightly is off: nothing runs tonight.");
    const idle = { ...n, tonight: { ...n.tonight, waiting: 0, postings: 0, poller: 0 } };
    expect(nightlyLine(idle)).toBe("Tonight, 10:00 PM to 7:00 AM: nothing to take: no posting is waiting.");
    const held = { ...n, tonight: { ...n.tonight, waiting: 0, postings: 0, poller: 1, night_poller: false } };
    expect(nightlyLine(held)).toBe("Tonight, 10:00 PM to 7:00 AM: nothing to take. None of your postings is waiting, and the poller's 1 new posting waits for night_poller, which is off.");
  });
});

describe("Tonight's run", () => {
  const switchOf = (el: HTMLElement) => el.querySelector<HTMLButtonElement>("[role=switch]")!;

  it("a change saves all four and draws from the reply", async () => {
    const sent: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      sent.push([url, init.method, JSON.parse(String(init.body))]);
      const body = JSON.parse(String(init.body));
      return new Response(JSON.stringify({ ...FULL.tonight, ...body }), { status: 200 });
    }));
    const el = draw(h(NightlyRun, { nightly: FULL.tonight }));
    expect(switchOf(el).getAttribute("aria-checked")).toBe("true");
    await act(async () => switchOf(el).click());
    await settle();
    expect(sent).toEqual([["/api/nightly", "PUT", { on: false, start: "22:00", end: "07:00", budget: 6 }]]);
    expect(switchOf(el).getAttribute("aria-checked")).toBe("false");
    expect(el.querySelector("[data-line]")!.textContent).toBe(NIGHTLY_OFF);
    expect(currentToast()?.text).toBe("Nightly is off.");
  });

  it("a refusal puts the switch back and says why", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "The night must end at another time than it starts." }), { status: 422 })));
    const el = draw(h(NightlyRun, { nightly: FULL.tonight }));
    await act(async () => switchOf(el).click());
    await settle();
    expect(switchOf(el).getAttribute("aria-checked")).toBe("true");
    expect(currentToast()?.text).toBe("The night must end at another time than it starts.");
  });

  it("on with no budget is refused before anything is sent", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const n: Nightly = { ...FULL.tonight, on: false, budget: null };
    const el = draw(h(NightlyRun, { nightly: n }));
    await act(async () => switchOf(el).click());
    await settle();
    expect(fetch).not.toHaveBeenCalled();
    expect(switchOf(el).getAttribute("aria-checked")).toBe("false");
    expect(currentToast()?.text).toBe(NO_NIGHT_BUDGET);
    expect(nightlyBody(true, "22:00", "07:00", "")).toBe(NO_NIGHT_BUDGET);
    expect(nightlyBody(false, "22:00", "07:00", "4.5")).toEqual({ on: false, start: "22:00", end: "07:00", budget: 4.5 });
  });

  it("Activity's form holds the two times and the budget", () => {
    const el = draw(h(NightlyRun, { nightly: FULL.tonight, hours: true }));
    expect(Array.from(el.querySelectorAll("input")).map((i) => i.value)).toEqual(["22:00", "07:00", "6"]);
    expect(el.querySelector("a")).toBeNull();
  });
});
