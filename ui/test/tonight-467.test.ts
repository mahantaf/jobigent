// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; issue 467), in jsdom: each row's
// one button and what it does (Review and Tailor ask first through the Ask, Tailor with the version; the free steps
// open their workspace tab); a review queued for the night leaves Review live; Skip's request and its Restore; the row
// menu's entries (The review's comments, See the form, Record as sent, Download the CV (issue 1092), Archive, Cancel last; issue 1091 took The
// posting and The job page out),
// Cancel last); Cancel's question for a queued and a running job, "Stopping" once asked, its two toasts; and the keys,
// none while a field has focus.

import { QueryClientProvider } from "@tanstack/react-query";
import { Fragment, act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { handleKey } from "../src/frame/keys";
import { currentToast } from "../src/kit/Toast";
import { LaneSection } from "../src/pages/tonight/Lanes";
import { type Lane, type Row, type TonightRead, rowView } from "../src/pages/tonight/model";
import { type Drawn } from "../src/pages/tonight/moves";
import { RowsContext, type Rows } from "../src/pages/tonight/RowActions";
import {
  CANCEL_BILLED, STOPPING_HINT, cancelable, cancelTitle, cancelledWords, jobPage, menuOf, openTo,
  restoredWhere, restoredWords, skippedWords, stepOf, tailorBody, today,
} from "../src/pages/tonight/rows";
import { KEYS, items, useTonightKeys } from "../src/pages/tonight/keys";
import actions from "../sample/tonight@actions.json";
import full from "../sample/tonight.json";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const READ = actions as unknown as TonightRead;
const FULL = full as unknown as TonightRead;

function rowOf(read: TonightRead, id: number): Row {
  for (const lane of ["ready", "almost", "moving", "to_tailor", "to_look"] as const) {
    const row = read[lane].find((r) => r.id === id);
    if (row) return row;
  }
  throw new Error(`no row ${id}`);
}

let root: Root | null = null;
let box: HTMLElement | null = null;
let where = "";

function Where() {
  where = `${useLocation().pathname}`;
  return null;
}

function draw(element: ReactElement, rows: Partial<Rows> = {}): HTMLElement {
  box = document.createElement("div");
  box.id = "view";
  document.body.append(box);
  root = createRoot(box);
  const value: Rows = { skip: async () => {}, asked: new Set(), stop: () => {}, onGone: () => {}, onArrived: () => {}, ...rows };
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(MemoryRouter, { initialEntries: ["/tonight"] },
                             h(RowsContext.Provider, { value }, element), h(Where)))));
  return box;
}

function drawn(rows: readonly Row[]): Drawn[] {
  return rows.map((row) => ({ key: String(row.id), row, leaving: false, arriving: false, landed: false }));
}

function lane(read: TonightRead, name: Lane, rows: Partial<Rows> = {}): HTMLElement {
  return draw(h(LaneSection, { lane: name, rows: drawn(read[name]), filled: { at: "add" }, jobs: new Map() }), rows);
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.querySelectorAll("[data-layer], dialog").forEach((el) => el.remove());
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

function buttons(el: ParentNode): string[] {
  return [...el.querySelectorAll<HTMLButtonElement>("button")].map((b) => b.textContent!.trim());
}

function click(el: ParentNode, label: string): void {
  const button = [...el.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent!.trim() === label);
  if (!button) throw new Error(`no button ${label}: ${buttons(el).join(", ")}`);
  act(() => button.click());
}

function row(el: HTMLElement, id: number): HTMLElement {
  return el.querySelector<HTMLElement>(`[data-k=row-${id}]`)!;
}

function stubFetch(reply: (url: string, method: string) => [number, unknown] = () => [200, { ok: true }]) {
  const sent: [string, string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    sent.push([url, method, init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    const [status, body] = reply(url, method);
    return answer(body, status);
  }));
  return sent;
}

const ESTIMATES = {
  tailor_resume: { n: 12, cost: 0.24, low: 0.22, high: 0.27, seconds: 180, noun_said: "tailored page", nouns_said: "tailored pages" },
  review_resume: { n: 6, cost: 0.08, low: 0.07, high: 0.09, seconds: 40, noun_said: "review", nouns_said: "reviews" },
};

function paidReplies(url: string): [number, unknown] {
  if (url.endsWith("/api/estimates")) return [200, ESTIMATES];
  if (url.endsWith("/api/activity")) return [200, { budget: { spent: 3.18, ceiling: 10 } }];
  return [200, { ok: true }];
}

// ------------------------------------------------------------------------------------------- the rules

describe("each row's next step", () => {
  it("Tailor and Review ask first; Compare the pages, Fill the form and Revise open their tab", () => {
    const step = (id: number) => { const r = rowOf(FULL, id); return stepOf(r, rowView(r)); };
    expect(step(1311)).toEqual({ does: "tailor" });                       // Next to tailor
    expect(step(1203)).toEqual({ does: "review" });                       // a projected page no review has read
    expect(step(1202)).toEqual({ does: "open", to: "/page/302/form" });   // the review says send: Fill the form
    expect(step(1211)).toEqual({ does: "open", to: "/page/311/revise" }); // any other review: Revise
    expect(step(1210)).toEqual({ does: "open", to: "/page/310/compare" }); // a revised page waits: Compare the pages
    expect(step(1207)).toBeNull();                                        // a tailor running: no button
  });

  it("a review queued for the night leaves Review live; one queued to run now doesn't", () => {
    const night = rowOf(READ, 1211);
    expect(night.review_job_overnight).toBe(true);
    expect(rowView(night).button).toBe("Review");
    expect(rowView(night).next).toBe("Review the new page");
    const now = { ...night, review_job_overnight: false };
    expect(rowView(now).button).toBeNull();
    expect(rowView(now).queued).toBe("Review waits to run.");
  });

  it("Enter opens the posting's drawer over Tonight, a page's row too (issue 892)", () => {
    expect(openTo(rowOf(FULL, 1202))).toBe("/tonight/posting/1202");
    expect(openTo(rowOf(FULL, 1311))).toBe("/tonight/posting/1311");
  });

  it("the Tailor question sends the version only when he chose one other than the posting's", () => {
    const r = rowOf(FULL, 1311);
    expect(r.variant).toBe("B");
    expect(tailorBody(r, "B")).toEqual({ posting_id: 1311 });
    expect(tailorBody(r, "C")).toEqual({ posting_id: 1311, variant: "C" });
    expect(tailorBody({ ...r, variant: null }, "")).toEqual({ posting_id: 1311 });
  });

  it("Skip's and Restore's words", () => {
    expect(skippedWords({ company: "Kestrel" })).toBe("Skipped Kestrel.");
    expect(restoredWords({ company: "Kestrel" }, { state: "triaged" })).toBe("Restored Kestrel. It is back where it was.");
  });

  it("Restore says a posting is back where it was unless its verdict still skips it, his own always (issue 1761)", () => {
    const back = (reply: unknown) => restoredWhere(reply).includes("back where it was");
    expect(back({ state: "rejected", source: "poll", kept_at: null })).toBe(false);
    expect(back({ state: "rejected", source: "manual", kept_at: null })).toBe(true);
    expect(back({ state: "rejected", source: "poll", kept_at: "2026-12-01T00:00:00Z" })).toBe(true);
    expect(back({ state: "tailored", source: "poll", kept_at: null })).toBe(true);
  });
});

describe("the row menu's entries", () => {
  // Issue 1091 took The posting and The job page out of the menu (the row opens the posting; Job page is a button on
  // the row) and put Archive in; issue 1092 put Download the CV in.
  it("The review's comments; See the form; Record as sent; Download the CV on a page; Archive; Cancel last", () => {
    const keys = (id: number, asked: ReadonlySet<number> = new Set()) => menuOf(rowOf(READ, id), asked).map((e) => e.key);
    expect(keys(1209)).toEqual(["comments", "form", "record", "download-cv", "archive"]);   // reviewed: its comments (issue 998)
    expect(keys(1322)).toEqual(["archive"]);                               // pasted: no page
    expect(jobPage({ url: "pasted:kestrel-1322" })).toBeNull();
    expect(jobPage({ url: "https://boards.example.test/x" })).toBe("https://boards.example.test/x");
    expect(keys(1207)).toEqual(["archive", "cancel"]);                     // a running tailor
    expect(keys(1213)).toEqual(["archive", "cancel"]);                     // a triage queued
    expect(keys(1202)).toEqual(["comments", "record", "download-cv", "archive"]);
    expect(keys(1203)).not.toContain("comments");                       // a page no review has read
  });

  it("Cancel: the job, running or queued, Stopping once asked, never a running form fill", () => {
    const tailor = cancelable(rowOf(READ, 1207))!;
    expect(tailor).toMatchObject({ id: 4812, said: "tailor", running: true, stopping: false });
    expect(cancelTitle(tailor, { company: "Northwind Labs" })).toBe("Cancel the tailor job for Northwind Labs?");
    expect(cancelable(rowOf(READ, 1213))).toMatchObject({ running: false, said: "triage" });
    expect(cancelable(rowOf(READ, 1212))!.stopping).toBe(true);           // the API says it was asked
    expect(cancelable(rowOf(READ, 1207), new Set([4812]))!.stopping).toBe(true);
    const fill = { ...rowOf(READ, 1207), pending_job: { ...rowOf(READ, 1207).pending_job!, kind: "fill_application" as const,
                                                         kind_said: "form fill" } };
    expect(cancelable(fill)).toBeNull();
    expect(cancelledWords(true)).toBe("Stopping after the current model call.");
    expect(cancelledWords(false)).toBe("Cancelled.");
  });

  it("today, in the browser's time zone", () => {
    expect(today(new Date(2026, 10, 4, 23, 30))).toBe("2026-11-04");
  });
});

// ------------------------------------------------------------------------------------------- drawn

describe("a row's controls", () => {
  it("Review asks through the Ask with its range, and sends the posting and the quote only on its button", async () => {
    const sent = stubFetch(paidReplies);
    const el = lane(FULL, "almost");
    click(row(el, 1203), "Review");
    await settle();
    const ask = document.querySelector<HTMLElement>("[data-k=ask]")!;
    expect(ask.querySelector("h2")!.textContent).toBe("Review the page for Quillon?");
    expect(ask.querySelector("[data-figure]")!.textContent).toBe("$0.07 to $0.09");
    expect(sent.filter(([, m]) => m !== "GET")).toEqual([]);
    click(ask, "Review");
    await settle();
    expect(sent.filter(([, m]) => m !== "GET")).toEqual([["/api/review", "POST",
                                                          { posting_id: 1203, quoted: { low: 0.07, high: 0.09 } }]]);
    expect(currentToast()?.text).toBe("Review queued.");
  });

  it("Tailor asks with the version to start from, the posting's chosen, and sends the one he picks", async () => {
    const sent = stubFetch(paidReplies);
    const el = lane(FULL, "to_tailor");
    click(row(el, 1311), "Tailor");
    await settle();
    const ask = document.querySelector<HTMLElement>("[data-k=ask]")!;
    expect(ask.querySelector("h2")!.textContent).toBe("Tailor a page for Halcyon Freight?");
    expect(ask.querySelector("[data-figure]")!.textContent).toBe("$0.22 to $0.27");
    const select = ask.querySelector<HTMLSelectElement>("select")!;
    expect(ask.querySelector("label")!.textContent).toContain("Version to start from");
    expect(select.value).toBe("B");
    expect([...select.options].map((o) => o.text)).toEqual(["A, Developer tools", "B, AI applications", "C, Backend",
                                                            "D, Quant", "E, Research"]);
    act(() => {
      const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!;
      set.call(select, "E");
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    click(ask, "Tailor");
    await settle();
    const posted = sent.filter(([, m]) => m !== "GET");
    expect(posted).toEqual([["/api/tailor", "POST", { posting_id: 1311, variant: "E", quoted: { low: 0.22, high: 0.27 } }]]);
    expect(currentToast()?.text).toBe("Tailoring queued.");
  });

  it("the free steps open their workspace tab and send nothing", async () => {
    const sent = stubFetch();
    const el = lane(FULL, "ready");
    click(row(el, 1202), "Fill the form");
    await settle();
    expect(where).toBe("/page/302/form");
    expect(sent.filter(([, m]) => m !== "GET")).toEqual([]);              // a row with no review reads Review's price
  });

  it("Skip goes to the page's skip, which a posting row offers beside Tailor and a page row doesn't", () => {
    const skipped: number[] = [];
    const el = lane(FULL, "to_look", { skip: async (r) => { skipped.push(r.id); } });
    expect(buttons(row(el, 1320))).toEqual(["Tailor", "Skip", ""]);
    click(row(el, 1320), "Skip");
    expect(skipped).toEqual([1320]);
    act(() => root?.unmount());
    const page = lane(FULL, "ready");
    expect(buttons(row(page, 1202)).filter(Boolean)).toEqual(["Fill the form"]);
  });

  it("the menu: See the form, Record as sent's request and toast", async () => {
    const sent = stubFetch();
    const el = lane(READ, "ready");
    act(() => row(el, 1209).querySelector<HTMLButtonElement>("[data-k=row-menu]")!.click());
    await settle();
    const menu = document.querySelector<HTMLElement>("[role=menu]")!;
    expect([...menu.querySelectorAll("[role=menuitem]")].map((i) => i.textContent))
      .toEqual(["The review's comments", "See the form", "Record as sent", "Download the CV", "Archive"]);
    act(() => menu.querySelector<HTMLElement>("[data-item=record]")!.click());
    await settle();
    expect(sent.filter(([, m]) => m === "POST")).toEqual([]);         // it asks the day first (issue 932)
    click(document.querySelector<HTMLElement>("[data-k=sent-on]")!, "Record as sent");
    await settle();
    expect(sent.filter(([, m]) => m === "POST")).toEqual([["/api/applications/309/sent", "POST", { date: today() }]]);
    expect(currentToast()?.text).toBe("Recorded as sent.");
  });

  it("Cancel of a running job asks with the billed line; Keep it running sends nothing; Cancel job stops it", async () => {
    const sent = stubFetch(() => [200, { id: 4812, state: "running" }]);
    const stopped: number[] = [];
    const el = lane(READ, "moving", { stop: (job) => stopped.push(job) });
    const open = (id: number) => {
      act(() => row(el, id).querySelector<HTMLButtonElement>("[data-k=row-menu]")!.click());
      return document.querySelector<HTMLElement>("[role=menu]")!;
    };
    let menu = open(1207);
    const items = [...menu.querySelectorAll("[role=menuitem]")].map((i) => i.textContent);
    expect(items.at(-1)).toBe("Cancel");
    act(() => menu.querySelector<HTMLElement>("[data-item=cancel]")!.click());
    await settle();
    let dialog = document.querySelector<HTMLElement>("[data-k=cancel]")!;
    expect(dialog.querySelector("h2")!.textContent).toBe("Cancel the tailor job for Northwind Labs?");
    expect(dialog.querySelector("[data-billed]")!.textContent).toBe(CANCEL_BILLED);
    click(dialog, "Keep it running");
    await settle();
    expect(sent.filter(([, m]) => m === "POST")).toEqual([]);
    menu = open(1207);
    act(() => menu.querySelector<HTMLElement>("[data-item=cancel]")!.click());
    await settle();
    dialog = document.querySelector<HTMLElement>("[data-k=cancel]")!;
    click(dialog, "Cancel job");
    await settle();
    expect(sent.filter(([, m]) => m === "POST")).toEqual([["/api/jobs/4812/cancel", "POST", {}]]);
    expect(currentToast()?.text).toBe("Stopping after the current model call.");
    expect(stopped).toEqual([4812]);
  });

  it("Cancel of a queued job has no billed line and says Cancelled.; a job asked to stop says Stopping, disabled", async () => {
    stubFetch(() => [200, { id: 4818, state: "dismissed" }]);
    const el = lane(READ, "moving");
    act(() => row(el, 1213).querySelector<HTMLButtonElement>("[data-k=row-menu]")!.click());
    act(() => document.querySelector<HTMLElement>("[role=menu] [data-item=cancel]")!.click());
    await settle();
    const dialog = document.querySelector<HTMLElement>("[data-k=cancel]")!;
    expect(dialog.querySelector("h2")!.textContent).toBe("Cancel the triage job for Saltmarsh?");
    expect(dialog.querySelector("[data-billed]")).toBeNull();
    click(dialog, "Cancel job");
    await settle();
    expect(currentToast()?.text).toBe("Cancelled.");
    act(() => row(el, 1212).querySelector<HTMLButtonElement>("[data-k=row-menu]")!.click());
    await settle();
    const stopping = [...document.querySelectorAll<HTMLElement>("[role=menu]:not(.out) [role=menuitem]")].at(-1)!;
    expect(stopping.textContent).toBe("Stopping");
    expect(stopping.getAttribute("aria-disabled")).toBe("true");
    expect(stopping.title).toBe(STOPPING_HINT);
  });

  it("a refusal of Cancel shows above its buttons and the dialog stays", async () => {
    stubFetch((url, method) => (method === "POST" ? [409, { detail: "That job already finished." }] : [200, {}]));
    const el = lane(READ, "moving");
    act(() => row(el, 1213).querySelector<HTMLButtonElement>("[data-k=row-menu]")!.click());
    act(() => document.querySelector<HTMLElement>("[role=menu] [data-item=cancel]")!.click());
    await settle();
    click(document.querySelector<HTMLElement>("[data-k=cancel]")!, "Cancel job");
    await settle();
    expect(document.querySelector<HTMLElement>("[data-k=cancel]")!.textContent).toContain("That job already finished.");
  });
});

function Probe({ opened }: { readonly opened: string[] }) {
  useTonightKeys((item) => opened.push(item.dataset.row!));
  return null;
}

describe("the keys", () => {
  it("J and K move, Enter opens, E skips, Shift Enter does the next step; none while a field has focus", async () => {
    stubFetch(paidReplies);
    const opened: string[] = [];
    const skipped: number[] = [];
    const frame = (e: KeyboardEvent) => { if (handleKey(e, () => {})) e.preventDefault(); };
    document.addEventListener("keydown", frame);
    try {
      const el = draw(h(Fragment, null,
                        h(LaneSection, { lane: "almost", rows: drawn(FULL.almost), filled: { at: "add" }, jobs: new Map() }),
                        h(LaneSection, { lane: "to_look", rows: drawn(FULL.to_look), filled: { at: "add" }, jobs: new Map() }),
                        h(Probe, { opened })),
                      { skip: async (r) => { skipped.push(r.id); } });
      const press = (key: string, shiftKey = false, target: Element = document.activeElement ?? document.body) =>
        act(() => { target.dispatchEvent(new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true })); });
      expect(items().map((i) => i.dataset.row)).toEqual(["1203", "1210", "1211", "1320", "1322"]);
      press("j");
      expect(document.activeElement).toBe(row(el, 1203));
      press("j");
      expect(document.activeElement).toBe(row(el, 1210));
      press("k");
      expect(document.activeElement).toBe(row(el, 1203));
      press("Enter");
      expect(opened).toEqual(["1203"]);
      const input = document.createElement("input");
      el.append(input);
      input.focus();
      press("j", false, input);
      press("e", false, input);
      expect(document.activeElement).toBe(input);
      expect(skipped).toEqual([]);
      act(() => row(el, 1320).focus());
      press("e");
      expect(skipped).toEqual([1320]);
      act(() => row(el, 1203).focus());
      press("Enter", true);
      await settle();
      expect(document.querySelector("[data-k=ask] h2")!.textContent).toBe("Review the page for Quillon?");
      expect(opened).toEqual(["1203"]);
      expect(Object.values(KEYS)).toContain("Skip or dismiss the item. It asks first or offers Restore.");
    } finally {
      document.removeEventListener("keydown", frame);
    }
  });
});
