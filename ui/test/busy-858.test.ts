// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Progress and loading; issue 858), in jsdom:
// the top bar counts only what the user started. A timed refresh, a refresh on focus and the refresh after a write, each of
// 400 ms on a query that holds its reply, show no bar; a page's first read, a read begun as its query is opened (a
// navigation), one begun in the user's click (a Retry), and a write, each of 400 ms, show it.

import { focusManager, QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type BusyState, openRequests, SHOW_AFTER_MS, watchBusy } from "../src/frame/Busy";
import { makeQueryClient } from "../src/api/queries";

const SLOW = 400;

let client: QueryClient;
let states: BusyState[];
let stop: () => void;
let stops: (() => void)[];

/** A read that answers its first ask in 10 ms and every later one in `later` ms. */
function reader(later: number, first = 10): () => Promise<number> {
  let asks = 0;
  return () => {
    asks += 1;
    const ms = asks === 1 ? first : later;
    return new Promise((ok) => setTimeout(() => ok(asks), ms));
  };
}

/** A query opened as a page opens it: an observer subscribed. */
function open(key: string, queryFn: () => Promise<number>, extra: Record<string, unknown> = {}): QueryObserver<number> {
  const observer = new QueryObserver<number>(client, { queryKey: [key], queryFn, retry: false, ...extra });
  stops.push(observer.subscribe(() => undefined));
  return observer;
}

beforeEach(() => {
  vi.useFakeTimers();
  client = makeQueryClient();
  client.mount();                                       // focus reaches its queries
  states = [];
  stops = [];
  stop = watchBusy(client, (state) => states.push(state));
});

afterEach(() => {
  for (const off of stops) off();
  stop();
  client.clear();
  client.unmount();
  focusManager.setFocused(undefined);
  vi.useRealTimers();
});

describe("what he didn't start shows no bar", () => {
  it("a timed refresh of 400 ms", async () => {
    open("tonight", reader(SLOW), { refetchInterval: 5_000 });
    await vi.advanceTimersByTimeAsync(10);              // the first read lands fast
    expect(states).toEqual([]);
    await vi.advanceTimersByTimeAsync(5_000 + SHOW_AFTER_MS + 1);
    expect(client.isFetching()).toBe(1);                // the refresh is open past 150 ms
    expect(openRequests(client)).toBe(0);
    await vi.advanceTimersByTimeAsync(SLOW);
    expect(states).toEqual([]);
  });

  it("a timed refresh of a query whose first read failed", async () => {
    let asks = 0;
    open("tonight", () => {
      asks += 1;
      return asks === 1 ? Promise.reject(new Error("down")) : new Promise((ok) => setTimeout(() => ok(asks), SLOW));
    }, { refetchInterval: 5_000 });
    await vi.advanceTimersByTimeAsync(5_000 + SLOW + 1);
    expect(asks).toBe(2);
    expect(states).toEqual([]);
  });

  it("a refresh on focus of 400 ms", async () => {
    open("activity", reader(SLOW), { refetchOnWindowFocus: "always" });
    await vi.advanceTimersByTimeAsync(10);
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS + 1);
    expect(client.isFetching()).toBe(1);
    await vi.advanceTimersByTimeAsync(SLOW);
    expect(states).toEqual([]);
  });

  it("the refresh after a write: the write's 150 ms rule holds, the refresh's 400 ms shows nothing", async () => {
    open("tonight", reader(SLOW));                      // an entry with afterAction
    await vi.advanceTimersByTimeAsync(10);
    const write = client.getMutationCache().build(client, { mutationFn: () => new Promise((ok) => setTimeout(ok, 20)) });
    const going = write.execute(undefined);             // settles once the refresh after it has landed
    await vi.advanceTimersByTimeAsync(20 + SHOW_AFTER_MS + 1);
    expect(client.isFetching()).toBe(1);                // tonight asked again after the write
    await vi.advanceTimersByTimeAsync(SLOW);
    await going;
    expect(states).toEqual([]);
  });
});

describe("what he started shows it", () => {
  it("a page's first read of 400 ms", async () => {
    open("tonight", reader(SLOW, SLOW), { refetchInterval: 5_000 });
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS + 1);
    expect(states).toEqual(["on"]);
    await vi.advanceTimersByTimeAsync(SLOW);
    expect(states).toEqual(["on", "ending"]);
  });

  it("a write of 400 ms", async () => {
    const write = client.getMutationCache().build(client, { mutationFn: () => new Promise((ok) => setTimeout(ok, SLOW)) });
    const going = write.execute(undefined);
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS + 1);
    expect(states).toEqual(["on"]);
    await vi.advanceTimersByTimeAsync(SLOW);
    await going;
    expect(states).toEqual(["on", "ending"]);
  });

  it("a navigation back to a page whose reply is kept: its read as the page opens it", async () => {
    const read = reader(SLOW);
    const first = open("activity", read, { refetchOnMount: "always" });
    await vi.advanceTimersByTimeAsync(10);
    stops.pop()!();                                     // the user leaves the page
    expect(first.hasListeners()).toBe(false);
    await vi.advanceTimersByTimeAsync(1_000);
    open("activity", read, { refetchOnMount: "always" });   // and comes back
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS + 1);
    expect(states).toEqual(["on"]);
  });

  it("a read begun in his click, as a Retry", async () => {
    const observer = open("activity", reader(SLOW));
    await vi.advanceTimersByTimeAsync(10);
    const button = document.createElement("button");
    button.addEventListener("click", () => void observer.refetch());
    document.body.append(button);
    button.click();
    button.remove();
    await vi.advanceTimersByTimeAsync(SHOW_AFTER_MS + 1);
    expect(states).toEqual(["on"]);
  });
});
