// Implements docs/architecture.md §6 (Proof, the new interface: The kit, Progress and loading; issue 464), in jsdom:
// the words and amounts of a tailor, a night, a fill and a pile, from the API's numbers only; every bar's role and its
// value only with an amount; segments; the top bar's 150 ms on the one query client, a 149 ms read showing nothing and
// a 151 ms one showing it, run to the end and gone; the page's 8 second line and its Retry; and a table's grey rows,
// its edge bar and its rows kept while it loads again.

import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FADE_MS, RUN_OUT_MS, SHOW_AFTER_MS, type BusyState, watchBusy } from "../src/frame/Busy";
import { PageLoad, STILL_LOADING, STILL_LOADING_MS } from "../src/frame/PageLoad";
import {
  Bar, Job, Segments, Table, fillProgress, nightProgress, pileProgress, tailorProgress, unknownProgress,
} from "../src/kit";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(element: ReactElement): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(element));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  vi.useRealTimers();
});

describe("the words come from the API's numbers only", () => {
  it("a tailor: its pass of its passes as segments, else a moving bar and a sentence", () => {
    expect(tailorProgress({ pass: 2, passes: 3 })).toEqual({
      words: "Tailoring, pass 2 of 3", label: "Tailoring", shape: "segments", amount: { now: 2, of: 3 },
    });
    expect(tailorProgress({})).toEqual({ words: "Tailoring the page.", label: "Tailoring", shape: "bar", amount: null });
    expect(tailorProgress({ pass: 2 }).amount).toBeNull();
  });

  it("a night: round, postings read of those the budget reaches, and spent; no time promised", () => {
    const night = nightProgress({ round: 2, rounds: 3, read: 41, to_read: 150, spent: 2.74, budget: 10 });
    expect(night.words).toBe("Round 2 of 3 batches. 41 of about 150 postings read. $2.74 of $10.00 spent.");
    expect(night.amount).toEqual({ now: 41, of: 150 });
    const before = nightProgress({ budget: 10 });
    expect(before.words).toBe("Tonight's run is on.");
    expect(before.amount).toBeNull();
    expect(night.words).not.toMatch(/%|minute|hour/);
  });

  it("a fill: its fields once the form is read", () => {
    expect(fillProgress({ filled: 11, fields: 22 }).words).toBe("Filling the form on the server: 11 of 22 fields");
    expect(fillProgress({ filled: 11, fields: 22 }).amount).toEqual({ now: 11, of: 22 });
    expect(fillProgress({}).amount).toBeNull();
    expect(fillProgress({ filled: 0, fields: 0 }).amount).toBeNull();
  });

  it("a pile and a job whose steps aren't known", () => {
    expect(pileProgress(12, 39).words).toBe("12 of 39 read");
    expect(unknownProgress("Reviewing the page.").amount).toBeNull();
  });
});

describe("bars", () => {
  it("a bar has aria-valuenow only with an amount", () => {
    const shown = draw(h("div", null, h(Bar, { label: "Fetching the link" }),
                         h(Bar, { label: "Read", amount: { now: 12, of: 39 }, words: "12 of 39 read" })));
    const [moving, counted] = [...shown.querySelectorAll('[role="progressbar"]')];
    expect(moving!.hasAttribute("aria-valuenow")).toBe(false);
    expect(moving!.getAttribute("aria-label")).toBe("Fetching the link");
    expect(counted!.getAttribute("aria-valuenow")).toBe("12");
    expect(counted!.getAttribute("aria-valuemax")).toBe("39");
    expect(counted!.getAttribute("aria-valuetext")).toBe("12 of 39 read");
    expect(parseFloat((counted!.firstElementChild as HTMLElement).style.width)).toBeCloseTo((12 / 39) * 100, 3);
  });

  it("segments: the passes before done, one now, the rest to come", () => {
    const shown = draw(h(Segments, { label: "Tailoring", now: 2, of: 3, words: "Tailoring, pass 2 of 3" }));
    const bar = shown.querySelector('[role="progressbar"]')!;
    expect(bar.getAttribute("aria-valuenow")).toBe("2");
    expect([...bar.children].map((i) => i.className)).toEqual(["done", "now", ""]);
  });

  it("a job says its words aloud over its bar, then its result takes the same place", () => {
    const shown = draw(h(Job, { progress: tailorProgress({ pass: 1, passes: 3 }) }));
    expect(shown.querySelector(".job-words")!.getAttribute("aria-live")).toBe("polite");
    expect(shown.querySelector(".job-words")!.textContent).toBe("Tailoring, pass 1 of 3");
    act(() => root!.render(h(Job, { progress: null, result: "Ready." })));
    expect(shown.querySelector('[role="progressbar"]')).toBeNull();
    expect(shown.querySelector(".job-result")!.textContent).toBe("Ready.");
  });
});

describe("the top bar", () => {
  let client: QueryClient;
  let states: BusyState[];
  let stop: () => void;

  beforeEach(() => {
    vi.useFakeTimers();
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    states = [];
    stop = watchBusy(client, (state) => states.push(state));
  });

  afterEach(() => {
    stop();
    client.clear();
  });

  async function read(ms: number): Promise<void> {
    const done = client.fetchQuery({ queryKey: ["read", ms], queryFn: () => new Promise((ok) => setTimeout(() => ok(ms), ms)) });
    await vi.advanceTimersByTimeAsync(ms);
    await done;
  }

  it("a read of 149 ms shows nothing", async () => {
    await read(149);
    await vi.advanceTimersByTimeAsync(1000);
    expect(states).toEqual([]);
  });

  it("a read of 151 ms shows the bar, which runs to the end, fades and goes", async () => {
    await read(151);
    expect(states).toEqual(["on", "ending"]);
    await vi.advanceTimersByTimeAsync(RUN_OUT_MS + FADE_MS - 1);
    expect(states).toEqual(["on", "ending"]);
    await vi.advanceTimersByTimeAsync(1);
    expect(states).toEqual(["on", "ending", "off"]);
  });

  it("a write counts as a read does, and the bar waits for the last", async () => {
    const write = client.getMutationCache().build(client, { mutationFn: () => new Promise((ok) => setTimeout(ok, 400)) });
    const going = write.execute(undefined);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS);
    expect(states).toEqual(["on"]);
    const reading = client.fetchQuery({ queryKey: ["long"], queryFn: () => new Promise((ok) => setTimeout(() => ok(1), 600)) });
    await vi.advanceTimersByTimeAsync(300);
    await going;
    expect(states).toEqual(["on"]);
    await vi.advanceTimersByTimeAsync(400);
    await reading;
    expect(states).toEqual(["on", "ending"]);
  });
});

describe("a page loading", () => {
  function Page({ ms }: { ms: number }) {
    const read = useQuery({ queryKey: ["page", ms], queryFn: () => new Promise<string>((ok) => setTimeout(() => ok("landed"), ms)) });
    return h(PageLoad<string>, { heading: "Activity", read, children: (data: string) => h("p", { className: "landed" }, data) });
  }

  function page(ms: number): { shown: HTMLElement; client: QueryClient } {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return { shown: draw(h(QueryClientProvider, { client }, h(Page, { ms }))), client };
  }

  it("its heading at once and grey blocks; at 8 seconds the line with Retry, which starts the 8 seconds over", async () => {
    vi.useFakeTimers();
    const { shown } = page(60_000);
    const heading = shown.querySelector("h1")!;
    expect(heading.textContent).toBe("Activity");
    expect(shown.querySelectorAll(".pageskel .blk")).toHaveLength(3);
    await act(() => vi.advanceTimersByTimeAsync(STILL_LOADING_MS - 1));
    expect(shown.querySelector("[data-still]")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(shown.querySelector("[data-still]")!.textContent).toBe(`${STILL_LOADING} Retry`);
    act(() => (shown.querySelector("[data-still] button") as HTMLButtonElement).click());
    expect(shown.querySelector("[data-still]")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(STILL_LOADING_MS - 1));
    expect(shown.querySelector("[data-still]")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(shown.querySelector("[data-still]")).not.toBeNull();
    expect(shown.querySelector("h1")).toBe(heading);
  });

  it("the same heading when the data lands, and no line once it has", async () => {
    vi.useFakeTimers();
    const { shown } = page(500);
    const heading = shown.querySelector("h1")!;
    await act(() => vi.advanceTimersByTimeAsync(501));
    expect(shown.querySelector(".landed")!.textContent).toBe("landed");
    expect(shown.querySelector(".pageskel")).toBeNull();
    expect(shown.querySelector("h1")).toBe(heading);
    await act(() => vi.advanceTimersByTimeAsync(STILL_LOADING_MS));
    expect(shown.querySelector("[data-still]")).toBeNull();
  });
});

describe("a table loading", () => {
  const columns = [{ key: "company", label: "Company" }, { key: "role", label: "Role" }];
  const rows = [{ key: "1", cells: { company: "Northwind Labs", role: "Engineer" } },
                { key: "2", cells: { company: "Ramp", role: "Applied AI Engineer" } }];

  it("its first load: grey rows inside its own box, then the rows fading in", () => {
    const shown = draw(h(Table, { label: "Postings", columns, rows: [], empty: "None.", loading: "first", skeletonRows: 4 }));
    expect(shown.querySelectorAll("tr.skel-row")).toHaveLength(4);
    expect(shown.querySelector(".tblwrap")!.getAttribute("aria-busy")).toBe("true");
    expect(shown.textContent).not.toContain("None.");
    act(() => root!.render(h(Table, { label: "Postings", columns, rows, empty: "None.", loading: false })));
    expect(shown.querySelectorAll("tr.skel-row")).toHaveLength(0);
    expect(shown.querySelector("tbody")!.className).toBe("landing");
  });

  it("loading again: the old rows stay, the same elements, under a 2 px edge bar with no amount", () => {
    const shown = draw(h(Table, { label: "Postings", columns, rows, empty: "None." }));
    const first = shown.querySelector('tr[data-key="1"]');
    expect(shown.querySelector("[data-edge]")).toBeNull();
    expect(shown.querySelector("tbody")!.className).toBe("");
    act(() => root!.render(h(Table, { label: "Postings", columns, rows, empty: "None.", loading: "again" })));
    const edge = shown.querySelector("[data-edge]")!;
    expect(edge.getAttribute("role")).toBe("progressbar");
    expect(edge.hasAttribute("aria-valuenow")).toBe(false);
    expect(shown.querySelector('tr[data-key="1"]')).toBe(first);
    act(() => root!.render(h(Table, { label: "Postings", columns, rows: rows.slice(0, 1), empty: "None." })));
    expect(shown.querySelector("[data-edge]")).toBeNull();
    expect(shown.querySelector('tr[data-key="1"]')).toBe(first);
  });
});
