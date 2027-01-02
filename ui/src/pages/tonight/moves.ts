// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md). The lanes
// as each read moves them (the plan's §7.1, moments 4, 5 and 12): a row that leaves a lane, skipped or gone from the
// read, is drawn there a while longer as a ghost that fades, moves 16 px right and collapses (Cards.leave); a row that
// lands in another lane, or comes back with Restore, expands where it lands in 220 ms and then flashes once, 420 ms; a
// row whose review lands shows its score once, as itself, and flashes once. Nothing counts up. Focus a read took away
// with a row's control follows the row to where it is; focus the user put anywhere else, or nowhere, a read never moves.

import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flash } from "../../frame/PageView";
import { EASE_OUT, reduced } from "./Cards";
import { LANES, type Lane, type Row, type TonightRead } from "./model";

/** Moment 5's expansion, in milliseconds. */
export const ARRIVE_MS = 220;

/** A row as a lane draws it. */
export interface Drawn {
  readonly key: string;
  readonly row: Row;
  /** A ghost: the row as it was, leaving the lane it was in. */
  readonly leaving: boolean;
  /** It landed in this lane from another, or came back: it expands, then flashes. */
  readonly arriving: boolean;
  /** Its review landed (a score where there was none, or a new one): it flashes once. */
  readonly landed: boolean;
}

interface Ghost {
  readonly lane: Lane;
  readonly at: number;
  readonly row: Row;
  readonly key: string;
}

type Where = ReadonlyMap<number, { lane: Lane; at: number; row: Row }>;

function placed(lanes: Record<Lane, readonly Row[]>): Where {
  const out = new Map<number, { lane: Lane; at: number; row: Row }>();
  for (const lane of LANES) lanes[lane].forEach((row, at) => out.set(row.id, { lane, at, row }));
  return out;
}

// --------------------------------------------------------------- focus that follows a row

/** The control in a row that last held focus, and its row. Kept only while focus is the user's on that row: a click on
 * blank space, a control outside the rows, or leaving the page forgets it. A dialog a row opened keeps it. */
interface Held {
  readonly el: Element;
  readonly row: number;
}

let held: Held | null = null;
/** The row focus last followed to: a dialog closing after the read can still hand its focus to the heading. */
let followed: HTMLElement | null = null;

function rowOf(el: Element): number | null {
  const row = el.closest<HTMLElement>(".tonight [data-row]:not([data-leaving])");
  return row ? Number(row.dataset.row) : null;
}

function heading(): Element | null {
  return document.querySelector("#view h1");
}

/** The row whose control held focus when this read took that control away; null when focus wasn't taken by a read. */
function taken(): Held | null {
  if (held === null || held.el.isConnected) return null;
  const active = document.activeElement;
  return active === null || active === document.body || active === heading() ? held : null;
}

/** Focus on the row its control was taken from, where the row is now (moment 5); false when it isn't drawn (skipped,
 * gone from the read) or focus wasn't taken by a read. */
export function followRow(): boolean {
  const was = taken();
  if (was === null) return false;
  const el = document.querySelector<HTMLElement>(`#view [data-k="row-${was.row}"]`);
  if (el === null) return false;
  followed = el;
  el.focus({ preventScroll: true });
  return true;
}

/** Whether the row `id`'s control held focus and this read took it: its ghost, once gone, hands focus on (moment 4). */
export function heldBy(id: number): boolean {
  return taken()?.row === id;
}

/** Follows where focus goes while Tonight is open, and forgets it when the page closes. */
export function useFocusMemory(): void {
  useLayoutEffect(() => {
    const on = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof Element)) return;
      if (target.closest("[data-layer]")) return;                   // a dialog or menu a row opened: still the user's row
      if (target === heading() && followed !== null && event.relatedTarget === followed && followed.isConnected) {
        const back = followed;                                     // the dialog's opener had gone: the row keeps focus
        queueMicrotask(() => back.focus({ preventScroll: true }));
        return;
      }
      if (target !== followed) followed = null;
      const row = rowOf(target);
      if (row !== null) {
        held = { el: target, row };
        return;
      }
      if (target === heading() && held !== null && !held.el.isConnected) {
        // A dialog closed onto a control a read took away and gave focus to the heading: the row, where it is now.
        queueMicrotask(followRow);
        return;
      }
      held = null;
    };
    const off = () => {
      const was = held;
      setTimeout(() => {                                             // focus went nowhere while the control stayed: blank space
        const active = document.activeElement;
        if (held === was && was !== null && was.el.isConnected && (active === null || active === document.body)) held = null;
      }, 0);
    };
    document.addEventListener("focusin", on);
    document.addEventListener("focusout", off);
    return () => {
      document.removeEventListener("focusin", on);
      document.removeEventListener("focusout", off);
      held = null;
      followed = null;
    };
  }, []);
}

let made = 0;

/** The lanes of a read less the rows the user skipped, each with its ghosts and its rows arriving. `read` is the read with
 * the skipped rows taken out, for the count and the one filled button. */
export function useMoves(read: TonightRead, hidden: ReadonlySet<number>) {
  const lanes = useMemo(() => {
    const out = {} as Record<Lane, Row[]>;
    for (const lane of LANES) out[lane] = read[lane].filter((row) => !hidden.has(row.id));
    return out;
  }, [read, hidden]);
  const shownRead = useMemo(() => (hidden.size ? { ...read, ...lanes } : read), [read, lanes, hidden]);
  const before = useRef<Where | null>(null);
  const [ghosts, setGhosts] = useState<readonly Ghost[]>([]);
  const [arriving, setArriving] = useState<ReadonlySet<number>>(new Set());
  const [landed, setLanded] = useState<ReadonlySet<number>>(new Set());

  useLayoutEffect(() => {
    const now = placed(lanes);
    const was = before.current;
    before.current = now;
    if (was === null) return;
    const gone: Ghost[] = [];
    const come = new Set<number>();
    const scored = new Set<number>();
    for (const [id, here] of now) {
      const then = was.get(id);
      if (then === undefined) come.add(id);
      else if (then.lane !== here.lane) {
        come.add(id);
        gone.push({ lane: then.lane, at: then.at, row: then.row, key: `ghost-${id}-${++made}` });
      } else if (here.row.review_score !== null && here.row.review_score !== then.row.review_score) scored.add(id);
    }
    for (const [id, then] of was) {
      if (!now.has(id)) gone.push({ lane: then.lane, at: then.at, row: then.row, key: `ghost-${id}-${++made}` });
    }
    followRow();                                          // a row this read moved took the user's focus with it
    if (gone.length) setGhosts((g) => [...g, ...gone]);
    if (come.size) setArriving((a) => new Set([...a, ...come]));
    if (scored.size) setLanded((l) => new Set([...l, ...scored]));
  }, [lanes]);

  const onGone = useCallback((key: string) => setGhosts((g) => g.filter((ghost) => ghost.key !== key)), []);
  const onArrived = useCallback((id: number) => {
    setArriving((a) => {
      const next = new Set(a);
      next.delete(id);
      return next;
    });
    setLanded((l) => {
      if (!l.has(id)) return l;
      const next = new Set(l);
      next.delete(id);
      return next;
    });
  }, []);

  const drawn = useMemo(() => {
    const out = {} as Record<Lane, Drawn[]>;
    for (const lane of LANES) {
      const list: Drawn[] = lanes[lane].map((row) => ({
        key: String(row.id), row, leaving: false, arriving: arriving.has(row.id), landed: landed.has(row.id),
      }));
      for (const ghost of ghosts) {
        if (ghost.lane !== lane) continue;
        list.splice(Math.min(ghost.at, list.length), 0,
                    { key: ghost.key, row: ghost.row, leaving: true, arriving: false, landed: false });
      }
      out[lane] = list;
    }
    return out;
  }, [lanes, ghosts, arriving, landed]);

  return { drawn, read: shownRead, onGone, onArrived };
}

/** Moment 5's landing: the row's box grows from nothing to its height in 220 ms, then one flash; under reduced motion
 * only the flash, 120 ms. `done` runs once it has landed. */
export function arrive(el: HTMLElement, done: () => void): void {
  const flashed = () => {
    flash(el);
    el.dataset.flashes = String(Number(el.dataset.flashes ?? 0) + 1);
    done();
  };
  if (typeof el.animate !== "function" || reduced()) {
    flashed();
    return;
  }
  const box = getComputedStyle(el);
  const height = `${el.getBoundingClientRect().height}px`;
  el.style.overflow = "hidden";
  el.animate([
    { height: "0px", minHeight: "0px", paddingTop: "0px", paddingBottom: "0px" },
    { height, minHeight: height, paddingTop: box.paddingTop, paddingBottom: box.paddingBottom },
  ], { duration: ARRIVE_MS, easing: EASE_OUT }).finished.then(() => {
    el.style.overflow = "";
    flashed();
  }, flashed);
}

/** Moment 12: a review landed on a row that stayed in its lane; its score is drawn as itself, and the row flashes. */
export function landedFlash(el: HTMLElement): void {
  flash(el);
  el.dataset.flashes = String(Number(el.dataset.flashes ?? 0) + 1);
}
