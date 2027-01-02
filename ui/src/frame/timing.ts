// Implements docs/architecture.md §6 (Proof, the new interface: The frame, What the user waits for; issue 1923). Times what the user
// waits for: from a page's opening, or a search's last keystroke, to its rows on screen. A page opens as the router
// starts for its address, or for the first one as the browser began loading the app, and its rows are on screen once the
// view holds the new page with none of the loading states (LOADING), and for a posting or a workspace once its own read
// is in. A search's rows are on screen once the reads its words started have landed. The time is split by the browser's
// Resource Timing (`sharesOf`): downloading, waiting for the server, and the rest. One over SLOW_MS is posted to
// /api/waited, at most one a minute a page, with the page's name, the times and the bytes alone: never a word the user typed,
// an address or an id. None is sent from a tab that was hidden meanwhile, across a sleep, for a read that failed, for a
// page the user left before its rows came, or in sample mode. Waits.tsx hands it the router's moves.

import type { Query, QueryCacheNotifyEvent, QueryClient } from "@tanstack/react-query";
import { inSample, send } from "../api/client";
import { QUERIES } from "../api/queries";
import type { components } from "../api/schema";

export type Waited = components["schemas"]["WaitedIn"];
type Page = Waited["page"];

/** A wait longer than this is sent: the API's own line for a slow request (§5, The slow log). */
export const SLOW_MS = 1_000;
/** At most one a page in this long, over every tab of this browser. */
export const EVERY_MS = 60_000;
/** Longer than this is no wait of the user's: the API takes none. */
const MOST_MS = 600_000;
/** Two looks this far apart, or two clocks that differ by CLOCKS_MS: the laptop slept. */
const SLEPT_MS = 10_000;
const CLOCKS_MS = 1_000;
/** A search asks within 250 ms of the last keystroke; one that asked nothing in this long was answered already. */
const UNASKED_MS = 2_000;
/** The browser hands over a read's timing a moment after the read. */
export const SETTLE_MS = 150;
/** This browser's last sent, by page: {page: when}. */
const KEPT = "proof.waited";

/** The view's loading states: a page's grey blocks, Postings' table and Stopped by rules' line. */
const LOADING = "[data-skeleton], [data-table][aria-busy=true], [data-rules-loading]";
/** A read that failed: the whole page's, one part's on You, or the rows' of an Applications opened with words. */
const FAILED = "[data-page-error], [data-part-error], [data-results-error]";
/** The frame's own reads, which no page waits for but the one that shows them. */
const FRAME: Readonly<Record<string, Page | null>> = {
  "/api/activity": "activity", "/api/notifications": "notifications", "/api/meta": null, "/api/waited": null,
};
const NAMES: readonly Page[] = ["tonight", "postings", "applications", "insights", "activity", "notifications", "you", "settings"];

/** What an address opens: the page's name, and for a posting or a workspace the key of the read its rows are. */
export function placeOf(pathname: string): { readonly page: Page; readonly key?: readonly unknown[] } | null {
  const [first = "", second = "", third = ""] = pathname.split("/").slice(1);
  if (first === "page") return { page: "workspace", key: [...QUERIES.application.key, Number(second)] };
  const posting = first === "postings" ? second : first === "tonight" && second === "posting" ? third : "";
  if (posting) return { page: "posting", key: [...QUERIES.posting.key, Number(posting)] };
  const page = NAMES.find((name) => name === first);
  return page === undefined ? null : { page };
}

type Span = readonly [number, number];
/** What `sharesOf` reads of a Resource Timing entry. */
export type Timing = Pick<PerformanceResourceTiming, "name" | "startTime" | "responseStart" | "responseEnd" | "transferSize">;

/** The length the spans cover together, inside `start` to `end`. */
function covered(spans: readonly Span[], start: number, end: number): number {
  let total = 0;
  let upTo = start;
  for (const [from, to] of [...spans].sort((a, b) => a[0] - b[0])) {
    const at = Math.max(from, upTo);
    const until = Math.min(to, end);
    if (until <= at) continue;
    total += until - at;
    upTo = until;
  }
  return total;
}

/** Whether a page's wait from `start` holds this request: a read of the API's that is the page's and began in it, or one
 * of Proof's own files that ended in it, since the router asks for a page's code just before the wait begins. */
function counts(t: Timing, start: number, page: Page, origin: string): boolean {
  if (!t.name.startsWith(`${origin}/`)) return false;
  const path = t.name.slice(origin.length).split(/[?#]/)[0] ?? "";
  if (!path.startsWith("/api/")) return path.startsWith("/next/") && t.responseEnd > start;
  if (t.startTime < start) return false;
  return path in FRAME ? FRAME[path] === page : true;
}

/** A wait's three shares, which add up to it, and the bytes that came over, from the requests `counts` holds that
 * ended in it. Downloading is any moment one of them was arriving; waiting for the server, any other from one's being asked to
 * its first byte, the connection's own delay included; the rest is the browser's own work and the pauses between. */
export function sharesOf(timings: readonly Timing[], start: number, end: number, page: Page,
                         origin: string): Omit<Waited, "page" | "kind"> {
  const its = timings.filter((t) => t.responseEnd <= end && counts(t, start, page, origin));
  const first = (t: Timing) => t.responseStart || t.responseEnd;
  const downloads = its.map((t): Span => [first(t), t.responseEnd]);
  const ms = Math.round(end - start);
  const download = covered(downloads, start, end);
  const either = covered([...downloads, ...its.map((t): Span => [t.startTime, first(t)])], start, end);
  const download_ms = Math.min(ms, Math.round(download));
  const server_ms = Math.min(ms - download_ms, Math.round(either - download));
  return { ms, server_ms, download_ms, rest_ms: ms - server_ms - download_ms,
           bytes: its.reduce((sum, t) => sum + (t.transferSize || 0), 0) };
}

/** Whether this page may be sent now, none of it having been in the last minute; kept as sent if so. */
function mayTell(page: Page): boolean {
  try {
    const kept: unknown = JSON.parse(window.localStorage.getItem(KEPT) ?? "{}");
    const sent = (kept !== null && typeof kept === "object" ? kept : {}) as Record<string, unknown>;
    const last = sent[page];
    const now = Date.now();
    if (typeof last === "number" && now >= last && now - last < EVERY_MS) return false;
    window.localStorage.setItem(KEPT, JSON.stringify({ ...sent, [page]: now }));
    return true;
  } catch {
    return false;                                        // nowhere to keep the minute: none is sent
  }
}

interface Wait {
  readonly page: Page;
  readonly kind: Waited["kind"];
  readonly start: number;
  /** The wall clock at its start. */
  readonly wall: number;
  /** An opening: its address, the key of the read its rows are, and whether the router has got there. */
  readonly path?: string;
  readonly key?: readonly unknown[] | undefined;
  arrived: boolean;
  /** A search: the reads its words started, until they have all landed. */
  readonly reads: Set<Query>;
  landed: boolean;
  /** When it was last looked at, by the wall clock. */
  looked: number;
}

/** How a wait stands: its rows are on screen, not yet, or it is one never sent. */
type Standing = "in" | "out" | "drop";

export interface Waits {
  /** The router began opening an address. */
  going(pathname: string): void;
  /** The router is at an address, its page in the document. */
  at(pathname: string): void;
  stop(): void;
}

/** The browser's timings of one kind; none where it keeps none (jsdom). */
function entriesOf(kind: string): PerformanceEntry[] {
  return typeof performance.getEntriesByType === "function" ? performance.getEntriesByType(kind) : [];
}

/** Whether the tab was hidden at any time since the app began loading, where the browser keeps it. */
function startedHidden(): boolean {
  return document.visibilityState === "hidden"
    || entriesOf("visibility-state").some((entry) => entry.name === "hidden");
}

/** Watches what the user waits for, and sends each slow one with `tell`. */
export function watchWaits(client: QueryClient, tell: (waited: Waited) => void = tellApi): Waits {
  let wait: Wait | null = null;
  let frame = 0;
  let first = true;
  const settling = new Set<ReturnType<typeof setTimeout>>();
  let timings: Timing[] = [];
  const take = (entries: readonly PerformanceEntry[]) => {
    if (wait !== null || settling.size > 0) timings.push(...(entries as PerformanceResourceTiming[]));
  };
  // An observer, since the browser's own list stops at 250 entries, which the timed reads fill in minutes.
  let observer: PerformanceObserver | null = null;

  const drop = () => {
    wait = null;
    cancelAnimationFrame(frame);
  };
  const begin = (next: Pick<Wait, "page" | "kind" | "path" | "key">, fromLoad = false) => {
    drop();
    if (inSample() || (fromLoad ? startedHidden() : document.visibilityState === "hidden")) return;
    const start = fromLoad ? 0 : performance.now();
    if (settling.size === 0) timings = timings.filter((t) => t.responseEnd > start);
    wait = { ...next, start, wall: fromLoad ? performance.timeOrigin : Date.now(), arrived: false, reads: new Set(),
             landed: false, looked: Date.now() };
    frame = requestAnimationFrame(look);
  };
  const standing = (w: Wait): Standing => {
    const view = document.getElementById("view");
    if (view === null || view.dataset.phase === "leaving" || view.querySelector(LOADING) !== null) return "out";
    if (w.kind === "search") {
      if (w.landed) return "in";
      const reads = [...w.reads];
      if (reads.some((q) => q.state.fetchStatus === "idle" && q.state.status !== "success")) return "drop";   // failed, or let go of
      return reads.length === 0 && performance.now() - w.start > UNASKED_MS ? "drop" : "out";
    }
    if (!w.arrived) return "out";
    if (view.querySelector(FAILED) !== null) return "drop";
    if (w.key !== undefined) {
      const read = client.getQueryState(w.key);
      if (read?.status === "error") return "drop";
      if (read?.data === undefined) return "out";
    }
    return view.querySelector("h1") === null ? "out" : "in";
  };
  const slept = (w: Wait): boolean => {
    const now = Date.now();
    const gap = now - w.looked;
    w.looked = now;
    return gap > SLEPT_MS || Math.abs(now - w.wall - (performance.now() - w.start)) > CLOCKS_MS;
  };
  const look = () => {
    const w = wait;
    if (w === null) return;
    const stands = slept(w) ? "drop" : standing(w);
    if (stands === "drop") drop();
    else if (stands === "out") frame = requestAnimationFrame(look);
    else {
      frame = requestAnimationFrame(() => {              // the frame that holds the rows has been drawn by the next one
        if (wait !== w) return;
        drop();
        if (!slept(w)) ended(w, performance.now());
      });
    }
  };
  const ended = (w: Wait, end: number) => {
    if (end - w.start <= SLOW_MS || end - w.start > MOST_MS) return;
    const timer = setTimeout(() => {
      take(observer?.takeRecords() ?? []);
      settling.delete(timer);
      const page = w.start === 0 ? entriesOf("navigation") as PerformanceNavigationTiming[] : [];
      const waited = { page: w.page, kind: w.kind,
                       ...sharesOf([...page, ...timings], w.start, end, w.page, window.location.origin) };
      if (waited.ms > SLOW_MS && mayTell(w.page)) tell(waited);
    }, SETTLE_MS);
    settling.add(timer);
  };

  const onInput = (event: Event) => {
    const box = event.target;
    if (!(box instanceof HTMLInputElement)) return;
    const page = box.closest("[data-k=search]") !== null ? "search"
      : box.type === "search" && box.closest("#view") !== null ? placeOf(window.location.hash.slice(1).split("?")[0] ?? "")?.page
        : undefined;
    if (page !== undefined) begin({ page, kind: "search" });
  };
  const onHidden = () => {
    if (document.visibilityState === "hidden") drop();
  };
  const stopReads = client.getQueryCache().subscribe((event: QueryCacheNotifyEvent) => {
    const w = wait;
    if (w === null || w.kind !== "search" || w.landed || event.type !== "updated") return;
    // its words' reads are new keys, never answered; a timed refresh has its reply already
    if (event.action.type === "fetch" && event.query.state.data === undefined) w.reads.add(event.query);
    w.landed = w.reads.size > 0 && [...w.reads].every((q) => q.state.status === "success");
  });
  document.addEventListener("input", onInput, true);
  document.addEventListener("visibilitychange", onHidden);
  try {
    observer = new PerformanceObserver((list) => take(list.getEntries()));
    observer.observe({ type: "resource", buffered: true });
  } catch {
    observer = null;                                     // no Resource Timing: the whole wait is "the rest"
  }

  const open = (pathname: string) => {
    if (wait?.path === pathname) return;
    const place = placeOf(pathname);
    const fromLoad = first && entriesOf("navigation").length > 0;
    if (pathname !== "/") first = false;                 // `#/` goes on to Tonight, still the app's first page
    if (place === null) drop();
    else begin({ page: place.page, kind: "open", path: pathname, key: place.key }, fromLoad);
  };
  return {
    going: open,
    at(pathname) {
      open(pathname);
      if (wait?.path === pathname) wait.arrived = true;
    },
    stop() {
      drop();
      stopReads();
      observer?.disconnect();
      document.removeEventListener("input", onInput, true);
      document.removeEventListener("visibilitychange", onHidden);
      for (const timer of settling) clearTimeout(timer);
      settling.clear();
    },
  };
}

/** Posted by itself, no mutation: the top bar never shows for it, and one that fails is let go. */
function tellApi(waited: Waited): void {
  void send("post", "/api/waited", { body: waited }).catch(() => undefined);
}
