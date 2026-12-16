// Implements docs/architecture.md §6 (Proof, the new interface: The query client), issue 460: the one query client's
// rules on fake timers: each entry's timer only while its `while` holds and the tab is visible where it says so, never
// a second ask while one waits, on open, on focus always or only when stale, after an action, and a late reply dropped.

import { focusManager, QueryObserver, type QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { afterAction, makeQueryClient, queryOptions, QUERIES } from "../src/api/queries";

type Pending = { url: string; signal: AbortSignal | undefined; resolve: (body: unknown) => void };

let pending: Pending[];
let asked: string[];
let client: QueryClient;
let stops: (() => void)[];

/** fetch answering each request at once with `{n}`, its count, unless `hold` keeps it waiting for a resolve. */
function api(hold = false) {
  vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit) => {
    asked.push(url);
    const n = asked.length;
    return new Promise<Response>((resolve, reject) => {
      const answer = (body: unknown) => resolve(new Response(JSON.stringify(body), { status: 200 }));
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      if (hold) pending.push({ url, signal: init.signal ?? undefined, resolve: answer });
      else answer({ n });
    });
  }));
}

function watch(options: ReturnType<typeof queryOptions>) {
  const observer = new QueryObserver(client, options);
  stops.push(observer.subscribe(() => {}));
  return observer;
}

async function tick(ms: number) {
  await vi.advanceTimersByTimeAsync(ms);
}

beforeEach(() => {
  vi.useFakeTimers();
  pending = [];
  asked = [];
  stops = [];
  client = makeQueryClient();
  client.mount();                                          // as QueryClientProvider does: focus reaches its queries
  focusManager.setFocused(true);
});

afterEach(() => {
  for (const stop of stops) stop();
  client.unmount();
  client.clear();
  focusManager.setFocused(undefined);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a timer", () => {
  it("asks on open, then every 5 s on Activity while it holds", async () => {
    api();
    watch(queryOptions("activity", { active: true }));
    await tick(0);
    expect(asked).toEqual(["/api/activity"]);
    await tick(5_000);
    await tick(5_000);
    expect(asked).toHaveLength(3);
  });

  it("never runs while its `while` doesn't hold", async () => {
    api();
    watch(queryOptions("activity", { active: false }));
    await tick(30_000);
    expect(asked).toHaveLength(1);                           // the open's ask only
  });

  it("stops while the tab is hidden when the entry says while visible, and runs on when it doesn't", async () => {
    api();
    watch(queryOptions("activity", { active: true }));
    watch(queryOptions("live", { active: true, applicationId: 7 }));
    await tick(0);
    focusManager.setFocused(false);
    asked = [];
    await tick(5_000);
    expect(asked.filter((u) => u === "/api/activity")).toHaveLength(0);
    expect(asked.filter((u) => u === "/api/applications/7/live")).toHaveLength(10);
  });

  it("never asks again while the last one waits", async () => {
    api(true);
    watch(queryOptions("activity", { active: true }));
    await tick(0);
    await tick(15_000);
    expect(asked).toHaveLength(1);
    pending[0]!.resolve({ n: 1 });
    await tick(5_000);
    expect(asked).toHaveLength(2);
  });

  it("names the application in its key and its path", async () => {
    api();
    const observer = watch(queryOptions("cost", { applicationId: 12 }));
    await tick(0);
    expect(asked).toEqual(["/api/applications/12/cost"]);
    expect(observer.getCurrentResult().data).toEqual({ n: 1 });
    expect(client.getQueryData(["applications", "cost", 12])).toEqual({ n: 1 });
    expect(() => queryOptions("cost")).toThrow(/application's id/);
  });
});

describe("on focus", () => {
  it("asks every time where the entry says always", async () => {
    api();
    watch(queryOptions("activity", { active: false }));
    await tick(0);
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await tick(0);
    expect(asked).toHaveLength(2);
  });

  it("asks only once older than 30 s where it says stale, and never where it says never", async () => {
    api();
    watch(queryOptions("alarms"));
    watch(queryOptions("fixes", { applicationId: 3 }));
    await tick(0);
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await tick(0);
    expect(asked).toEqual(["/api/alarms", "/api/applications/3/fixes"]);
    await tick(30_001);
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await tick(0);
    expect(asked).toEqual(["/api/alarms", "/api/applications/3/fixes", "/api/alarms"]);
  });
});

describe("after an action", () => {
  it("asks again for every open query whose entry says so, from one place", async () => {
    api();
    watch(queryOptions("activity", { active: false }));
    watch(queryOptions("alarms"));
    watch(queryOptions("fixes", { applicationId: 3 }));
    watch(queryOptions("live", { applicationId: 3 }));
    await tick(0);
    asked = [];
    await afterAction(client);
    expect(asked.sort()).toEqual(["/api/activity", "/api/alarms"]);
  });

  it("follows any mutation settling, through the client's one mutation cache", async () => {
    api();
    watch(queryOptions("costs"));
    await tick(0);
    asked = [];
    await client.getMutationCache().build(client, { mutationFn: async () => "done" }).execute(undefined);
    await tick(0);
    expect(asked).toEqual(["/api/costs"]);
  });

  it("drops a late reply: the timer's ask still waiting is aborted, and the newer one's answer stays", async () => {
    api(true);
    const observer = watch(queryOptions("activity", { active: true }));
    await tick(0);
    pending[0]!.resolve({ n: "first" });
    await tick(5_000);
    const late = pending[1]!;
    const again = afterAction(client);
    await tick(0);
    expect(late.signal?.aborted).toBe(true);
    pending[2]!.resolve({ n: "new" });
    await again;
    late.resolve({ n: "old" });
    await tick(0);
    expect(observer.getCurrentResult().data).toEqual({ n: "new" });
  });
});

describe("the table", () => {
  it("gives every timed entry its interval only while active", () => {
    for (const name of ["activity", "fixes", "live", "tonight"] as const) {
      const id = QUERIES[name].path.includes("{application_id}") ? { applicationId: 1 } : {};
      expect(queryOptions(name, { ...id, active: true }).refetchInterval).toBe(QUERIES[name].everyMs);
      expect(queryOptions(name, id).refetchInterval).toBe(false);
    }
    expect(queryOptions("alarms", { active: true }).refetchInterval).toBe(false);
  });
});
