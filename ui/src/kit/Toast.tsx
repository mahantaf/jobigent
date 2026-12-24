// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). Toast (the
// plan's §6.5, moment 15): one at a time, at the bottom center of the content, above the tab bar on a phone. A new one
// replaces the one showing in place, fading in over 120 ms; the first rises 10 px as it comes. A plain toast lives
// 3.6 s, one with an action 5.6 s, and an Undo toast 7 s with a line that drains over its life. Every toast is cleared
// when a dialog opens (Dialog calls clearToasts) or the page changes. `toast()` may be called from anywhere; the one
// Toaster draws it.

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router";
import "./overlays.css";

export interface ToastAction {
  readonly label: string;
  readonly run: () => void;
}

export interface ToastSpec {
  readonly text: string;
  readonly action?: ToastAction;
  /** An Undo toast: its action undoes what was just done, and it lives 7 s with a draining line. */
  readonly undo?: boolean;
}

export interface Shown extends ToastSpec {
  readonly id: number;
}

/** How long each kind of toast lives, in milliseconds. */
export const LIFE = { plain: 3_600, action: 5_600, undo: 7_000 } as const;
const OUT_MS = 120;

let current: Shown | null = null;
let made = 0;
const listeners = new Set<() => void>();

function changed(next: Shown | null): void {
  current = next;
  for (const listener of listeners) listener();
}

/** Shows a toast, replacing the one showing. */
export function toast(text: string, options: Omit<ToastSpec, "text"> = {}): void {
  made += 1;
  changed({ text, ...options, id: made });
}

/** Clears the toast showing, if any. */
export function clearToasts(): void {
  if (current !== null) changed(null);
}

/** The toast showing now, or null. */
export function currentToast(): Shown | null {
  return current;
}

export function lifeOf(spec: ToastSpec): number {
  return spec.undo ? LIFE.undo : spec.action ? LIFE.action : LIFE.plain;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// The pages that draw a Toaster of their own; the frame's (`fallback`) draws only while none does (issue 476), so a
// toast from Add or from Search shows on every page, and never twice.
let pageToasters = 0;
const counted = new Set<() => void>();

function countToasters(listener: () => void): () => void {
  counted.add(listener);
  return () => {
    counted.delete(listener);
  };
}

/** The toast, once a page: where it shows and for how long. Its region is always in the page, so a new toast is
 * read out. The frame holds one with `fallback`, drawn only on a page that holds none. */
export function Toaster({ fallback = false }: { readonly fallback?: boolean } = {}) {
  // Counted, and followed by the frame's, in layout effects: the frame's region goes before the page that brings its own
  // is painted, so the two are never in the page together to read one toast out twice (issue 1462).
  const [others, setOthers] = useState(pageToasters);
  useLayoutEffect(() => {
    if (fallback) {
      const follow = () => setOthers(pageToasters);
      follow();
      return countToasters(follow);
    }
    pageToasters += 1;
    for (const listener of counted) listener();
    return () => {
      pageToasters -= 1;
      for (const listener of counted) listener();
    };
  }, [fallback]);
  const shown = useSyncExternalStore(subscribe, currentToast, currentToast);
  const [leaving, setLeaving] = useState<Shown | null>(null);
  const before = useRef<Shown | null>(null);
  const seen = useRef<{ id: number | null; swap: boolean }>({ id: null, swap: false });
  const { pathname } = useLocation();
  const page = useRef(pathname);

  useEffect(() => {
    if (page.current !== pathname) clearToasts();
    page.current = pathname;
  }, [pathname]);

  useEffect(() => {
    if (shown === null) return;
    const timer = window.setTimeout(() => {
      if (currentToast()?.id === shown.id) clearToasts();
    }, lifeOf(shown));
    return () => window.clearTimeout(timer);
  }, [shown]);

  // A toast that goes with none after it fades for 120 ms; one replaced goes at once, under the new one's fade.
  useEffect(() => {
    const last = before.current;
    before.current = shown;
    if (shown !== null || last === null) {
      setLeaving(null);
      return;
    }
    setLeaving(last);
    const timer = window.setTimeout(() => setLeaving(null), OUT_MS);
    return () => window.clearTimeout(timer);
  }, [shown]);

  // Whether the toast showing replaced another, worked out once as it arrives, so a later render keeps its fade.
  if (shown === null) seen.current = { id: null, swap: false };
  else if (seen.current.id !== shown.id) seen.current = { id: shown.id, swap: seen.current.id !== null };
  const drawn = shown ?? leaving;
  const swap = shown !== null && seen.current.swap;
  if (fallback && others > 0) return null;
  return (
    <div className="toasts" role="status" aria-live="polite" data-toasts="">
      {drawn !== null && (
        <div key={drawn.id} className={`toast${shown === null ? " out" : ""}${swap ? " swap" : ""}`} data-toast={drawn.id}>
          <span>{drawn.text}</span>
          {drawn.action !== undefined && (
            <button type="button" onClick={() => {
              drawn.action?.run();
              if (currentToast()?.id === drawn.id) clearToasts();
            }}>
              {drawn.action.label}
            </button>
          )}
          {drawn.undo ? <i className="drain" aria-hidden="true" style={{ animationDuration: `${LIFE.undo}ms` }} /> : null}
        </div>
      )}
    </div>
  );
}
