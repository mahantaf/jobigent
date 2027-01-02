// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Progress and loading;
// docs/console/progress.md). The plan's §4.15, a request is waiting: any read or write of the user's (issue 858, below) still
// open after 150 ms shows a 3 px bar at the top edge of the page column, fixed to the frame so it never moves the page,
// moving with no amount. When the last one settles it runs to the end and fades in 200 ms. A request that settles
// within 150 ms shows nothing. The count is read from the query client itself when the 150 ms are up, so a reply that
// landed a moment before never shows a bar. Issue 670: the router loading a page's code counts as a request open (its
// navigation state `loading`, or the app's first page before the router has drawn anything), on the same 150 ms rule,
// so moving between pages always shows the bar. Issue 858: the bar counts only the reads the user asked for. A read counts
// when it is a query's first ask (no reply yet), when it begins as a page, a panel, a tab or a new key (a filter, a sort)
// opens its query, or when it begins in the turn of the user's click or key (a Retry, a Try again); a timed refresh, a refresh
// on focus and the refresh after a write, of a query that already holds its reply, never count. Every write counts
// until its own request lands (queries.ts, `writeLanded`): the refresh after it, which the write waits for, is not the user's.

import { useQueryClient, type Query, type QueryCacheNotifyEvent, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigation } from "react-router";
import { writeLanded } from "../api/queries";
import "../kit/progress.css";

/** How long a request waits before the bar shows. */
export const SHOW_AFTER_MS = 150;
/** The bar runs to the end, then fades: */
export const RUN_OUT_MS = 160;
export const FADE_MS = 200;

/** The bar's states: off; on, moving; ending, run to the end and fading. */
export type BusyState = "off" | "on" | "ending";

/** Whether the router is loading a page's code: set from the router's navigation state, watched beside the query
 * client. */
export class PageCode {
  private on = false;
  private readonly listeners = new Set<() => void>();

  get loading(): boolean {
    return this.on;
  }

  set(loading: boolean): void {
    if (loading === this.on) return;
    this.on = loading;
    for (const listener of [...this.listeners]) listener();
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }
}

/** The reads the user asked for, open now: each marked as its fetch begins, by `followAsked`, and unmarked when it ends. */
const asked = new WeakSet<Query>();

/** The events of the user's own that start a read in their turn: a click, a key, a form sent. */
const HIS_INPUT = ["pointerdown", "click", "keydown", "submit"] as const;

/** Whether a read that begins now is the user's: its query's first ask, one begun as its query was opened (an observer added
 * in the same turn), or one begun in the turn of the user's click or key. A timed refresh, a refresh on focus and the refresh
 * after a write, of a query that already holds its reply, are none of these. */
export function isAsked(query: Query, opened: boolean, inHisTurn: boolean): boolean {
  const first = query.state.dataUpdatedAt === 0 && query.state.errorUpdatedAt === 0;   // never answered nor failed
  return first || opened || inHisTurn;
}

/** Marks each read of the query client as the user's or not as it begins, and unmarks it as it ends. Returns its stop. */
export function followAsked(client: QueryClient): () => void {
  const opening = new Set<Query>();
  let hisTurn = false;
  let turnEnd: ReturnType<typeof setTimeout> | null = null;
  const onInput = () => {
    hisTurn = true;
    if (turnEnd !== null) clearTimeout(turnEnd);
    turnEnd = setTimeout(() => {                         // the turn ends once the event's handlers have all run
      hisTurn = false;
      turnEnd = null;
    }, 0);
  };
  const target = typeof window === "undefined" ? null : window;
  for (const name of HIS_INPUT) target?.addEventListener(name, onInput, { capture: true });
  const stop = client.getQueryCache().subscribe((event: QueryCacheNotifyEvent) => {
    const query = event.query;
    if (event.type === "observerAdded") {
      if (query.state.fetchStatus === "fetching") asked.add(query);   // opened while a refresh was on its way
      opening.add(query);
      void Promise.resolve().then(() => opening.delete(query));      // an open's own read begins in the same turn
      return;
    }
    if (event.type === "removed") {
      asked.delete(query);
      return;
    }
    if (event.type !== "updated") return;
    if (event.action.type === "fetch" && isAsked(query, opening.has(query), hisTurn)) asked.add(query);
    if (query.state.fetchStatus === "idle") asked.delete(query);
  });
  return () => {
    stop();
    for (const name of HIS_INPUT) target?.removeEventListener(name, onInput, { capture: true });
    if (turnEnd !== null) clearTimeout(turnEnd);
  };
}

/** How many of the user's reads and writes are open now, a page's code loading counted as one: the reads `followAsked`
 * marked as the user's, and every write until its own request lands (the refresh after it is not the user's). */
export function openRequests(client: QueryClient, code?: PageCode): number {
  return client.isFetching({ predicate: (query) => asked.has(query) })
    + client.isMutating({ predicate: (mutation) => !writeLanded(mutation) }) + (code?.loading ? 1 : 0);
}

/** Watches the query client's reads the user asked for and its writes, and a page's code loading when `code` is given, and calls `change` with
 * the bar's state: on once a request has been open 150 ms with one still open at that moment, ending once none is, off
 * when it has faded. Returns its stop. */
export function watchBusy(client: QueryClient, change: (state: BusyState) => void, code?: PageCode): () => void {
  let state: BusyState = "off";
  let wait: ReturnType<typeof setTimeout> | null = null;
  let end: ReturnType<typeof setTimeout> | null = null;
  const set = (next: BusyState) => {
    if (next === state) return;
    state = next;
    change(next);
  };
  const clear = (timer: ReturnType<typeof setTimeout> | null) => {
    if (timer !== null) clearTimeout(timer);
    return null;
  };
  const check = () => {
    const open = openRequests(client, code) > 0;
    if (open) {
      end = clear(end);
      if (state === "ending") set("on");               // a new request while it fades: it runs again
      if (state === "off" && wait === null) {
        wait = setTimeout(() => {
          wait = null;
          if (openRequests(client, code) > 0) set("on");
        }, SHOW_AFTER_MS);
      }
      return;
    }
    wait = clear(wait);
    if (state === "on") {
      set("ending");
      end = setTimeout(() => {
        end = null;
        if (openRequests(client, code) === 0) set("off");
      }, RUN_OUT_MS + FADE_MS);
    }
  };
  const stopAsked = followAsked(client);                 // first, so a read is marked before the bar counts it
  const stopQueries = client.getQueryCache().subscribe(check);
  const stopMutations = client.getMutationCache().subscribe(check);
  const stopCode = code?.subscribe(check);
  check();
  return () => {
    stopAsked();
    stopQueries();
    stopMutations();
    stopCode?.();
    clear(wait);
    clear(end);
  };
}

/** Calls `done` once the new page is in the document and its effects have run: the old page fades out first (PageView,
 * `data-phase="leaving"`) and the new one, with its first read, mounts after that. So the page's code counts as loading
 * until its read is open, and the bar runs on with no break between them. Returns its stop. */
export function whenPageIn(done: () => void): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null;
  const later = () => {
    timer = setTimeout(done, 0);                         // the next task: the new page's effects have run by then
  };
  const view = typeof document === "undefined" ? null : document.getElementById("view");
  let watch: MutationObserver | null = null;
  if (view !== null && view.dataset.phase === "leaving") {
    watch = new MutationObserver(() => {
      if (view.dataset.phase === "leaving") return;
      watch?.disconnect();
      watch = null;
      later();
    });
    watch.observe(view, { attributes: true, attributeFilter: ["data-phase"] });
  } else {
    later();
  }
  return () => {
    watch?.disconnect();
    if (timer !== null) clearTimeout(timer);
  };
}

/** The bar itself, at the top of the page column. `starting` while the router hasn't drawn the app's first page: its
 * code is loading. */
export function Busy({ starting = false }: { starting?: boolean }) {
  const client = useQueryClient();
  const navigation = useNavigation();
  const [code] = useState(() => new PageCode());
  const [state, setState] = useState<BusyState>("off");
  const loading = starting || navigation.state === "loading";
  useEffect(() => {
    if (loading) {
      code.set(true);
      return undefined;
    }
    return whenPageIn(() => code.set(false));
  }, [code, loading]);
  useEffect(() => watchBusy(client, setState, code), [client, code]);
  return (
    <div className={`topprog ${state}`} role="progressbar" aria-label="Waiting for the API" aria-hidden={state === "off"}
         data-busy={state}>
      <i />
    </div>
  );
}
