// Implements docs/architecture.md §6 (Proof, the new interface: The frame, What the user waits for; issue 1923), in jsdom: a
// page's opening and a search's last keystroke timed to their rows on screen, one over a second sent once with its
// shares, and none for a fast one, a second in the same minute, a hidden tab, a sleep, a failed read, a page the user left or
// sample mode. In a browser: tests/ui/test_waits.py.

import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EVERY_MS, placeOf, SETTLE_MS, sharesOf, type Timing, type Waited, type Waits, watchWaits } from "../src/frame/timing";
import { makeQueryClient, QUERIES } from "../src/api/queries";

const HOME = window.location.origin;
let client: QueryClient;
let sent: Waited[];
let waits: Waits;
let deliver: (timings: Timing[]) => void;
let hidden = false;

const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const view = (html: string, phase = "showing") => {
  document.body.innerHTML = `<div id="view" data-phase="${phase}">${html}</div>`;
};
const GREY = "<h1>Postings</h1><div data-skeleton></div>";
const ROWS = "<h1>Postings</h1><input type='search'><table></table>";

/** A page opened whose rows come `ms` later, and the moment a slow one is sent passed. */
async function opened(path: string, ms: number): Promise<void> {
  view(GREY);
  waits.at(path);
  await pass(ms);
  view(ROWS);
  await pass(100 + SETTLE_MS);
}

function hide(on: boolean): void {
  hidden = on;
  document.dispatchEvent(new Event("visibilitychange"));
}

/** A read as a page asks it, answered or refused `ms` later. */
function read(key: readonly unknown[], ms: number, ok = true): void {
  new QueryObserver(client, { queryKey: [...key], queryFn: () => new Promise((done, fail) => {
    setTimeout(() => (ok ? done({}) : fail(new Error("no"))), ms);
  }) }).subscribe(() => undefined);
}

/** A key typed in the page's search box, its words' read asked 220 ms later. */
function typed(words: string, ms: number, ok = true): void {
  document.querySelector("input")!.dispatchEvent(new Event("input", { bubbles: true }));
  setTimeout(() => read(["postings", { q: words }], ms, ok), 220);
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("PerformanceObserver", class {
    constructor(done: (list: { getEntries: () => Timing[] }) => void) {
      deliver = (timings) => done({ getEntries: () => timings });
    }
    observe() { /* the test delivers */ }
    disconnect() { /* nothing to stop */ }
    takeRecords() { return []; }
  });
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => (hidden ? "hidden" : "visible"));
  hidden = false;
  window.localStorage.clear();
  window.history.replaceState(null, "", "/next/#/postings");
  client = makeQueryClient();
  sent = [];
  waits = watchWaits(client, (waited) => sent.push(waited));
});

afterEach(() => {
  waits.stop();
  client.clear();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("a page's opening", () => {
  it("over a second is sent once, its shares adding up to it", async () => {
    await opened("/postings", 1_500);
    expect(sent).toHaveLength(1);
    const one = sent[0]!;
    expect(Object.keys(one).sort()).toEqual(["bytes", "download_ms", "kind", "ms", "page", "rest_ms", "server_ms"]);
    expect([one.page, one.kind]).toEqual(["postings", "open"]);
    expect(one.ms).toBeGreaterThanOrEqual(1_500);
    expect(one.ms).toBeLessThan(1_600);
    expect(one.server_ms + one.download_ms + one.rest_ms).toBe(one.ms);
    await pass(5_000);
    expect(sent).toHaveLength(1);
  });

  it("under a second is not sent", async () => {
    await opened("/postings", 800);
    expect(sent).toEqual([]);
  });

  it("begins as the router starts for it, not as its code has come, and the old page is not its rows", async () => {
    view(ROWS);
    waits.going("/applications");
    await pass(900);
    view("<h1>Postings</h1>", "leaving");
    waits.at("/applications");
    await pass(200);
    view("<h1>Applications</h1>", "entering");
    await pass(100 + SETTLE_MS);
    expect(sent.map((w) => w.page)).toEqual(["applications"]);
    expect(sent[0]!.ms).toBeGreaterThanOrEqual(1_100);
  });

  it("is sent at most once a minute a page, and each page has its own minute", async () => {
    await opened("/postings", 1_500);
    await opened("/tonight", 1_500);
    await opened("/postings", 1_500);
    expect(sent.map((w) => w.page)).toEqual(["postings", "tonight"]);
    await pass(EVERY_MS);
    await opened("/tonight", 1_500);
    expect(sent.map((w) => w.page)).toEqual(["postings", "tonight", "tonight"]);
  });

  it("holds a posting's and a workspace's own read, whatever the list under it shows", async () => {
    view(ROWS);
    waits.at("/postings/12");
    read([...QUERIES.posting.key, 12], 1_400);
    await pass(1_400 + 100 + SETTLE_MS);
    expect(sent.map((w) => w.page)).toEqual(["posting"]);
    expect(placeOf("/page/7/review")).toEqual({ page: "workspace", key: [...QUERIES.application.key, 7] });
    expect(placeOf("/kit")).toBeNull();
  });
});

describe("what is never sent", () => {
  it("a page of a tab that was hidden meanwhile, or opened hidden", async () => {
    view(GREY);
    waits.at("/postings");
    await pass(500);
    hide(true);
    await pass(500);
    hide(false);
    await pass(1_000);
    view(ROWS);
    await pass(1_000);
    hide(true);
    await opened("/tonight", 1_500);
    expect(sent).toEqual([]);
  });

  it("a page across a sleep", async () => {
    view(GREY);
    waits.at("/postings");
    await pass(300);
    vi.setSystemTime(Date.now() + 3_600_000);
    view(ROWS);
    await pass(2_000);
    expect(sent).toEqual([]);
  });

  it("a page whose read failed, and one he left before its rows", async () => {
    view(GREY);
    waits.at("/postings");
    await pass(1_500);
    view("<h1>Postings</h1><p data-page-error></p>");
    await pass(1_000);
    for (const [path, mark] of [["/you", "data-part-error"], ["/applications", "data-results-error"]] as const) {
      view(GREY);
      waits.at(path);
      await pass(1_500);
      view(`<h1>Its name</h1><p ${mark}></p>`);
      await pass(1_000);
    }
    view(GREY);
    waits.at("/tonight");
    await pass(3_000);
    await opened("/settings", 100);
    expect(sent).toEqual([]);
  });

  it("anything in sample mode", async () => {
    window.history.replaceState(null, "", "/next/?sample#/postings");
    await opened("/postings", 1_500);
    expect(sent).toEqual([]);
  });
});

describe("a search", () => {
  it("is timed from its last keystroke to its own reply", async () => {
    view(ROWS);
    typed("nor", 5_000);
    await pass(400);
    typed("north", 1_200);
    await pass(220 + 1_200 + 100 + SETTLE_MS);
    expect(sent).toHaveLength(1);
    expect([sent[0]!.page, sent[0]!.kind]).toEqual(["postings", "search"]);
    expect(sent[0]!.ms).toBeGreaterThanOrEqual(1_420);
    expect(sent[0]!.ms).toBeLessThan(1_520);
    expect(JSON.stringify(sent)).not.toContain("nor");
  });

  it("in Search and jump has a name of its own", async () => {
    document.body.innerHTML = `<div id="view"><h1>Tonight</h1></div><div data-k="search"><input></div>`;
    typed("north", 1_200);
    await pass(2_000);
    expect(sent.map((w) => [w.page, w.kind])).toEqual([["search", "search"]]);
  });

  it("answered already, or refused, is not sent", async () => {
    view(ROWS);
    document.querySelector("input")!.dispatchEvent(new Event("input", { bubbles: true }));
    await pass(4_000);
    typed("north", 1_500, false);
    await pass(4_000);
    expect(sent).toEqual([]);
  });
});

describe("the shares", () => {
  const timing = (path: string, startTime: number, responseStart: number, responseEnd: number, transferSize = 1_000): Timing =>
    ({ name: path.startsWith("http") ? path : HOME + path, startTime, responseStart, responseEnd, transferSize });

  it("are downloading, then waiting for the server, then the rest, no moment counted twice", () => {
    const shares = sharesOf([timing("/next/assets/postings.js", 0, 100, 200), timing("/api/postings?q=x", 200, 700, 1_500, 90_000),
                             timing("/api/nightly", 200, 1_000, 1_100)], 0, 2_000, "postings", HOME);
    expect(shares).toEqual({ ms: 2_000, server_ms: 600, download_ms: 900, rest_ms: 500, bytes: 92_000 });
  });

  it("leave out the frame's own reads, another origin's, and what began before or ended after", () => {
    const others = [timing("/api/activity", 0, 900, 1_000), timing("/api/meta", 0, 900, 1_000),
                    timing("https://elsewhere.test/api/postings", 0, 900, 1_000), timing("/api/postings", 0, 900, 3_000)];
    expect(sharesOf(others, 0, 2_000, "postings", HOME)).toEqual({ ms: 2_000, server_ms: 0, download_ms: 0, rest_ms: 2_000, bytes: 0 });
    expect(sharesOf(others, 0, 2_000, "activity", HOME).server_ms).toBe(900);
    expect(sharesOf([timing("/api/postings", 0, 100, 200)], 50, 2_000, "postings", HOME).bytes).toBe(0);
  });

  it("hold a page's code asked for just before the wait began, from its start on, and not a file that had ended", () => {
    const files = [timing("/next/assets/postings.js", 90, 600, 1_500, 80_000), timing("/next/assets/old.js", 10, 50, 95)];
    expect(sharesOf(files, 100, 2_100, "postings", HOME)).toEqual({ ms: 2_000, server_ms: 500, download_ms: 900, rest_ms: 600, bytes: 80_000 });
  });

  it("of a page sent come from the timings the browser hands over, a late one too", async () => {
    view(GREY);
    waits.at("/postings");
    const from = performance.now();
    await pass(1_500);
    view(ROWS);
    await pass(50);
    deliver([timing("/api/postings", from + 100, from + 200, from + 1_400, 3_000_000)]);
    await pass(50 + SETTLE_MS);
    expect(sent[0]).toMatchObject({ server_ms: 100, download_ms: 1_200, bytes: 3_000_000 });
  });
});
