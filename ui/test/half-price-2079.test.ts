// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md), issue
// 2079: half price first, with Now, with no browser: the two prices' words, what each button sends, the one button of a
// kind or a route that has no second price, a waiting job's line, and Tailor selected's price, reasons and toast.

import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import estimates from "../sample/estimates.json";
import settings from "../sample/settings.json";
import forecast from "../sample/tailor-all.json";
import waiting from "../sample/jobs.{job_id}@waiting.json";
import { makeQueryClient } from "../src/api/queries";
import { Ask, type AskProps } from "../src/kit/Ask";
import { agoWords, batchWords } from "../src/kit/BatchWait";
import {
  type Estimate, type TailorForecast, atPrice, buttonPrice, halfPriceOn, leftOutWords, quoteOf, tailorAllQuote, tailoredWords,
} from "../src/kit/paid";
import { clearToasts } from "../src/kit/Toast";
import { settle } from "./settle";

const TAILOR = estimates.tailor_resume as Estimate;
const NOW = new Date("2026-11-23T19:23:30Z");
const LIST = forecast as TailorForecast;

function withHalf(on: boolean) {
  const copy = structuredClone(settings);
  for (const g of copy.groups) for (const r of g.rows as { knob?: string; value?: unknown }[]) if (r.knob === "day_batch") r.value = on;
  return copy as unknown as Parameters<typeof halfPriceOn>[0];
}

describe("the two prices", () => {
  it("reads half price from the settings' day_batch alone", () => {
    expect(halfPriceOn(withHalf(true))).toBe(true);
    expect(halfPriceOn(withHalf(false))).toBe(false);
    expect(halfPriceOn(undefined)).toBe(false);
  });

  it("puts each price and its usual minutes on its button", () => {
    const half = atPrice({ ...TAILOR, minutes: 4 }, "half")!, full = atPrice({ ...TAILOR, minutes: 4 }, "full")!;
    expect(buttonPrice(quoteOf(half), half.seconds, "half")).toBe("$0.16 to $0.27, about 15 minutes");
    expect(buttonPrice(quoteOf(full), full.seconds, "full")).toBe("$0.33 to $0.53, about 4 minutes");
    expect(quoteOf(half).quoted).toEqual({ low: 0.164, high: 0.2665 });
  });

  it("says each for several jobs' one price, and only the time when the figure is all of theirs", () => {
    const quote = quoteOf(TAILOR);
    expect(buttonPrice(quote, 240, "full", "each")).toBe("$0.33 to $0.53 each, about 4 minutes each");
    expect(buttonPrice(quote, 900, "half", "each")).toBe("$0.33 to $0.53 each, about 15 minutes");
    expect(buttonPrice(quote, 240, "full", "total")).toBe("$0.33 to $0.53, about 4 minutes each");
  });

  it("leaves out what isn't known, and has no half price for a kind the batch never takes", () => {
    expect(buttonPrice(quoteOf(TAILOR), null, "half")).toBe("$0.33 to $0.53");
    expect(buttonPrice({ figure: "", line: "", quoted: null }, null, "half")).toBe("");
    expect(atPrice({ ...TAILOR, half: null }, "half")).toBeUndefined();
  });
});

describe("a waiting job's line", () => {
  const batch = waiting.batch;
  it("says how long ago its request was sent", () => {
    expect(batchWords(batch, NOW)).toBe("In a batch at half price, sent 3 minutes ago.");
    expect(agoWords(batch.since, new Date("2026-11-23T19:20:20Z"))).toBe("just now");
    expect(agoWords(batch.since, new Date("2026-11-23T19:21:20Z"))).toBe("1 minute ago");
    expect(agoWords(batch.since, new Date("2026-11-23T21:25:00Z"))).toBe("2 hours ago");
    expect(agoWords(batch.since, new Date("2026-11-26T20:00:00Z"))).toBe("3 days ago");
  });
  it("says it waits for the next one, and the API's words once he pressed Now", () => {
    expect(batchWords({ ...batch, sent: false }, NOW)).toBe("Waiting for the next batch, at half price.");
    expect(batchWords({ ...batch, can_go: false, said: "Going on at once, at the full price." }, NOW))
      .toBe("Going on at once, at the full price.");
  });
});

describe("Tailor selected's words", () => {
  it("gives the whole list's price and what the budget holds at each", () => {
    expect(tailorAllQuote(LIST, "half")).toEqual({ figure: "$0.33 to $0.53", line: "All 2 pages, every pass counted.", quoted: null,
                                                   note: "$0.71 is left of today's budget, enough for all 2." });
    expect(tailorAllQuote(LIST, "full").figure).toBe("$0.66 to $1.07");
    const none = { low: null, high: null, wait: null, said: "Nothing is left of today's budget." };
    expect(tailorAllQuote({ ...LIST, half: none }, "half")).toMatchObject({ figure: "", line: "No cost yet: none has run." });
  });
  it("names the ones left out by reason, five and then how many more", () => {
    const left = Array.from({ length: 7 }, (_, i) => ({ company: `Co ${i}`, title: null, said: "Over the minute's limit." }));
    expect(leftOutWords([...left, { company: null, title: "Engineer", said: "This posting is archived." }]))
      .toEqual(["Co 0, Co 1, Co 2, Co 3, Co 4 and 2 more: Over the minute's limit.", "Engineer: This posting is archived."]);
  });
  it("toasts how many were queued and each one that wasn't", () => {
    expect(tailoredWords(1, [])).toBe("Queued 1 tailor.");
    expect(tailoredWords(2, [{ company: "Quillon", title: "x", said: "This posting is archived." }]))
      .toBe("Queued 2 tailors. 1 posting not tailored. Quillon: This posting is archived.");
    expect(tailoredWords(0, [])).toBe("Nothing was tailored.");
  });
});

// ------------------------------------------------------------------ the Ask in jsdom

let close = () => {};
afterEach(() => {
  close();
  clearToasts();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

/** The Ask open, half price on or off or its read failing; the bodies its writes send. */
async function asked(half: boolean | "down", props: Partial<AskProps> = {}) {
  const sent: [string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if ((init.method ?? "GET").toUpperCase() !== "GET") {
      sent.push([String(url), init.body === undefined ? undefined : JSON.parse(String(init.body))]);
      return answer({ job_id: 1, state: "queued" });
    }
    if (String(url).startsWith("/api/estimates")) return answer(estimates);
    if (String(url).startsWith("/api/settings")) return half === "down" ? answer({ detail: "No." }, 404) : answer(withHalf(half));
    return answer({ detail: "No." }, 404);
  }));
  const box = document.body.appendChild(document.createElement("div"));
  const root = createRoot(box);
  close = () => act(() => root.unmount());
  const base = { open: true, onClose: () => {}, action: "tailor", body: { posting_id: 1 }, title: "Tailor a page?", go: "Tailor" } as unknown as AskProps;
  await act(async () => root.render(h(QueryClientProvider, { client: makeQueryClient() }, h(Ask, { ...base, ...props } as AskProps))));
  await vi.waitFor(() => {
    if (!document.querySelector("[data-go]:not(:disabled)") || !document.querySelector("[data-figure]")) throw new Error("not yet");
  }, { timeout: 5000 });
  const press = async (selector: string) => {
    await act(async () => document.querySelector<HTMLElement>(selector)!.click());
    await settle();
  };
  return { sent, press };
}

const main = () => document.querySelector("[data-go]")!.getAttribute("aria-label") ?? document.querySelector("[data-go]")!.textContent;

describe("the Ask's buttons", () => {
  it("sends the half price's range and no now from the main one", async () => {
    const { sent, press } = await asked(true);
    expect(main()).toBe("Tailor, $0.16 to $0.27, about 15 minutes");
    await press("[data-go]");
    expect(sent).toEqual([["/api/tailor", { posting_id: 1, quoted: { low: 0.164, high: 0.2665 } }]]);
  });
  it("sends the full price's range and now from Now", async () => {
    const { sent, press } = await asked(true);
    expect(document.querySelector("[data-now]")!.getAttribute("aria-label")).toMatch(/^Now, \$0\.33 to \$0\.53, about /);
    await press("[data-now]");
    expect(sent).toEqual([["/api/tailor", { posting_id: 1, quoted: { low: 0.328, high: 0.533 }, now: true }]]);
  });
  it.each([[false, "off"], ["down", "not known"]] as const)("has one button, as before, with half price %s (%s)", async (half) => {
    const { sent, press } = await asked(half);
    expect(main()).toBe("Tailor");
    expect(document.querySelector("[data-now]")).toBeNull();
    await press("[data-go]");
    expect(sent).toEqual([["/api/tailor", { posting_id: 1, quoted: { low: 0.328, high: 0.533 } }]]);
  });
  it("has one button for a kind the batch doesn't take", async () => {
    await asked(true, { action: "draft", values: { application_id: 1 }, go: "Draft" } as unknown as Partial<AskProps>);
    expect(main()).toBe("Draft");
    expect(document.querySelector("[data-now]")).toBeNull();
  });
  it("has the batch's button alone on a route that takes no now", async () => {
    await asked(true, { action: "unarchive", values: { posting_id: 1 }, go: "Unarchive" } as unknown as Partial<AskProps>);
    expect(main()).toMatch(/^Unarchive, .*about 15 minutes$/);
    expect(document.querySelector("[data-now]")).toBeNull();
  });
  it("gives a waiting job's Now the full price and sends no body of its own", async () => {
    const { sent, press } = await asked(true, { action: "now", kind: "tailor_resume", values: { job_id: 9310 }, body: undefined,
                                                go: "Now" } as unknown as Partial<AskProps>);
    expect(document.querySelector("[data-figure]")!.textContent).toBe("$0.33 to $0.53");
    await press("[data-go]");
    expect(sent.map(([url]) => url)).toEqual(["/api/jobs/9310/now"]);
  });
});
