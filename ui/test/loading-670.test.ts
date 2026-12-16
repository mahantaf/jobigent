// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Progress and loading; issue 670), in jsdom:
// the top bar's rule for a page's code, the router's loading counted as a request open on the same 150 ms rule beside
// the query client's reads; and a page's first load, the spinner and "Loading" beside its heading for as long as the
// grey blocks show, gone when the page lands, the heading the same element throughout.

import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FADE_MS, PageCode, RUN_OUT_MS, SHOW_AFTER_MS, type BusyState, openRequests, watchBusy } from "../src/frame/Busy";
import { PageLoad } from "../src/frame/PageLoad";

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

describe("the top bar and a page's code", () => {
  let client: QueryClient;
  let code: PageCode;
  let states: BusyState[];
  let stop: () => void;

  beforeEach(() => {
    vi.useFakeTimers();
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    code = new PageCode();
    states = [];
    stop = watchBusy(client, (state) => states.push(state), code);
  });

  afterEach(() => {
    stop();
    client.clear();
  });

  it("counts as one request open while it loads", () => {
    expect(openRequests(client, code)).toBe(0);
    code.set(true);
    expect(openRequests(client, code)).toBe(1);
    expect(openRequests(client)).toBe(0);
    code.set(false);
    expect(openRequests(client, code)).toBe(0);
  });

  it("code that loads in 149 ms shows nothing", async () => {
    code.set(true);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS - 1);
    code.set(false);
    await vi.advanceTimersByTimeAsync(1000);
    expect(states).toEqual([]);
  });

  it("code that loads past 150 ms shows the bar, which runs to the end, fades and goes", async () => {
    code.set(true);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS);
    expect(states).toEqual(["on"]);
    code.set(false);
    expect(states).toEqual(["on", "ending"]);
    await vi.advanceTimersByTimeAsync(RUN_OUT_MS + FADE_MS);
    expect(states).toEqual(["on", "ending", "off"]);
  });

  it("the page's first read, started as its code lands, keeps the bar on with no gap", async () => {
    code.set(true);
    await vi.advanceTimersByTimeAsync(400);
    const reading = client.fetchQuery({ queryKey: ["page"], queryFn: () => new Promise((ok) => setTimeout(() => ok(1), 600)) });
    code.set(false);
    await vi.advanceTimersByTimeAsync(599);
    expect(states).toEqual(["on"]);
    await vi.advanceTimersByTimeAsync(1);
    await reading;
    expect(states).toEqual(["on", "ending"]);
  });

  it("a page's code while the bar fades runs it again", async () => {
    code.set(true);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS);
    code.set(false);
    code.set(true);
    expect(states).toEqual(["on", "ending", "on"]);
  });

  it("stopping it stops listening to the code", async () => {
    stop();
    code.set(true);
    await vi.advanceTimersByTimeAsync(1000);
    expect(states).toEqual([]);
  });
});

describe("a page's first load says Loading beside its heading", () => {
  function Page({ ms }: { ms: number }) {
    const read = useQuery({ queryKey: ["page", ms], queryFn: () => new Promise<string>((ok) => setTimeout(() => ok("landed"), ms)) });
    return h(PageLoad<string>, { heading: "Activity", read, children: (data: string) => h("p", { className: "landed" }, data) });
  }

  it("the spinner and the word beside the heading while the blocks show, then gone, the heading kept", async () => {
    vi.useFakeTimers();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const shown = draw(h(QueryClientProvider, { client }, h(Page, { ms: 500 })));
    const heading = shown.querySelector("h1")!;
    const head = shown.querySelector(".page-head")!;
    expect(head.firstElementChild).toBe(heading);
    const status = head.querySelector("[role=status]")!;
    expect(status.textContent).toBe("Loading");
    expect(status.previousElementSibling).toBe(heading);
    expect(status.querySelector(".spin")!.getAttribute("aria-hidden")).toBe("true");
    expect(shown.querySelectorAll(".pageskel .blk")).toHaveLength(3);
    expect(shown.querySelectorAll("[role=status]")).toHaveLength(1);
    await act(() => vi.advanceTimersByTimeAsync(501));
    expect(shown.querySelector(".landed")).not.toBeNull();
    expect(shown.querySelector(".pageskel")).toBeNull();
    expect(shown.querySelector("[data-loading]")).toBeNull();
    expect(shown.querySelector("h1")).toBe(heading);
  });

  it("a read that fails shows no spinner", async () => {
    vi.useFakeTimers();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function Failing() {
      const read = useQuery({ queryKey: ["fails"], queryFn: () => Promise.reject(new Error("The API isn't answering.")) });
      return h(PageLoad<string>, { heading: "Activity", read, children: () => null });
    }
    const shown = draw(h(QueryClientProvider, { client }, h(Failing)));
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(shown.querySelector("[data-page-error]")).not.toBeNull();
    expect(shown.querySelector("[data-loading]")).toBeNull();
  });
});
