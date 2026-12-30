// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Page changes; docs/console/frame.md). What a
// list was left with, kept on its own entry of the browser's history beside the router's part of the entry's state
// (issue 2373): Back, Forward and a reload find it there, and a new entry, the menu's link or a typed address, holds
// none, so its list starts fresh. PageView.tsx keeps the scroll and the focus by the same entry. A page writes only on
// the entry its address names: a page still leaving, whose address is already the next one's, writes nothing.

import { useEffect, useRef } from "react";
import { type Location, useLocation } from "react-router";

/** Its place in the entry's state; the router's own are `usr`, `key` and `idx`. */
const LEFT = "left";
/** How long a list's reads are held once its page is closed, so Back draws the rows the last one gave at once. */
export const HELD_MS = 60 * 60_000;

type Entry = Pick<Location, "pathname" | "key">;

/** The state of the browser's current entry, or null when `at` isn't that entry. */
function stateOf(at: Entry): Record<string, unknown> | null {
  const state = (window.history.state ?? {}) as Record<string, unknown>;
  const path = window.location.hash.slice(1).split("?")[0];
  return path === at.pathname && (state.key ?? "default") === at.key ? state : null;
}

/** What the list was left with on this entry, as it was written, or undefined with none. */
export function leftOn(at: Entry): unknown {
  return stateOf(at)?.[LEFT];
}

/** Writes what the list holds now on this entry; undefined takes it off. */
export function leave(at: Entry, now: unknown): void {
  const state = stateOf(at);
  if (state === null || JSON.stringify(state[LEFT]) === JSON.stringify(now)) return;
  try {
    window.history.replaceState({ ...state, [LEFT]: now }, "");
  } catch {
    /* a browser that refuses, as Safari does past 100 writes in a few seconds, keeps the one before */
  }
}

/** Keeps `now` on the page's entry as it changes (null: nothing to keep yet). A move within the page to an entry that
 * holds one, Back or Forward between two searches, hands it to `bring`. `here` says whether an address is this page's;
 * `read` checks what was written, null when it isn't to be used. What an entry held as the page opened is the page's
 * own to read, with `leftOn`, before it first draws. Called after the page's own effects on its address, so what was
 * left is set last. */
export function useLeft<T>(here: (pathname: string) => boolean, now: T | null, read: (value: unknown) => T | null,
                           bring: (was: T) => void): void {
  const location = useLocation();
  const on = here(location.pathname);
  const entry = `${location.key} ${location.pathname}${location.search}`;   // an address typed by hand has no key of its own
  const at = useRef(entry);
  const written = JSON.stringify(now);
  useEffect(() => {
    if (!on) return;
    if (at.current !== entry) {
      at.current = entry;
      const was = read(leftOn(location));
      if (was !== null) {
        bring(was);
        return;
      }
    }
    leave(location, now ?? undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on, entry, written]);
}
