// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The highlight; docs/console/workspace.md).
// The highlight in the workspace (issue 475, the plan's E11, §4.3 and §9), held here for the page column and the pane:
// at 1100 px and wider, pointing at a requirement or a fix (the pointer, or focus) marks its bullet on the page in
// `--mark` yellow and scrolls the page to it when it is off screen; a click or Enter pins it until another is picked,
// and the same one again clears it; pointing at a bullet on the page marks the requirements it proves. Below 1100 px,
// where the page is a tab of its own, a tap or Enter opens the proving bullet in a small sheet with "Show it on the
// page", which pins it, opens the page and scrolls to it. A bullet the PDF's text doesn't hold whole and once gets no
// mark: a tap opens its text in the sheet instead (issue 449's decision), and one asked for before the page was ever
// drawn opens it over the page once it is (issue 1554). The pin is kept per application outside the
// page's state, so a refresh, a change of tab or of width never moves it; only the user's own pointing or picking scrolls.

import { type KeyboardEvent, type MouseEvent, type ReactNode, createContext, useCallback, useContext, useEffect, useMemo,
  useRef, useState } from "react";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import {
  type Marks, NOT_MARKED, NO_PROOFS, type Proofs, SHOW_ON_PAGE, type Target, bulletsOf, marksOf, sameTarget, sheetTitle,
} from "./highlight";
import type { PageView } from "./model";

/** The pin of each application, kept across a refresh, a change of tab and of width. */
const PINS = new Map<number, Target>();

/** Forget every pin (the tests' fresh start). */
export function clearPins(): void {
  PINS.clear();
}

/** The page shows as text: every bullet is on it. */
export const AS_TEXT = "text";
export type Found = ReadonlySet<string> | typeof AS_TEXT;

/** The page is known to hold none of these bullets. */
function lacks(found: Found, keys: readonly string[]): boolean {
  return found !== AS_TEXT && !keys.some((k) => found.has(k));
}

interface Sheet {
  readonly target: Target;
  readonly line: string;
  readonly keys: readonly string[];
  /** Below 1100 px: Show it on the page, unless the PDF is known not to hold the bullet. At 1100 px and wider the sheet
   * opens only for a bullet not found. */
  readonly show: boolean;
}

export interface Highlight {
  readonly proofs: Proofs;
  readonly marks: Marks;
  readonly pinned: Target | null;
  readonly narrow: boolean;
  /** Pointing starts (a target) or ends (null); with the pointer's place, an enter or a leave at the place of the
   * last enter taken is the page moving under a still pointer (the highlight's own scroll), not the user's pointing. */
  point(target: Target | null, at?: { readonly x: number; readonly y: number; readonly el: Element }): void;
  /** A click, a tap or Enter on a target; `line` is what the sheet says it is. */
  pick(target: Target, line: string): void;
  /** The bullets the drawn PDF holds whole and once, or AS_TEXT when the page shows as text, which holds every one. */
  setFound(found: Found): void;
  /** The bullet to bring into sight, asked by the user's pointing or picking alone, and the page's answer once it has. */
  readonly scrollTo: { readonly seq: number; readonly keys: readonly string[] } | null;
  scrolled(seq: number): void;
}

const NONE: Highlight = {
  proofs: NO_PROOFS, marks: marksOf(null, NO_PROOFS), pinned: null, narrow: false, point: () => {}, pick: () => {},
  setFound: () => {}, scrollTo: null, scrolled: () => {},
};

const Context = createContext<Highlight>(NONE);

export function useHighlight(): Highlight {
  return useContext(Context);
}

export function HighlightProvider({ applicationId, proofs, page = null, narrow, showPage, children }: {
  readonly applicationId: number; readonly proofs: Proofs; readonly narrow: boolean;
  /** The page the read holds: what was found in its PDF is kept while it is this one, and forgotten with it. */
  readonly page?: PageView | null;
  /** Below 1100 px: open the page's tab. */
  readonly showPage: () => void; readonly children: ReactNode;
}) {
  const [pin, setPin] = useState<{ app: number; target: Target | null }>(() => ({ app: applicationId, target: PINS.get(applicationId) ?? null }));
  const pinned = pin.app === applicationId ? pin.target : PINS.get(applicationId) ?? null;
  const [pointed, setPointed] = useState<Target | null>(null);
  const [found, setFoundState] = useState<Found | null>(null);   // null until the page is drawn; kept while its tab is shut
  const [foundOn, setFoundOn] = useState(page);
  if (foundOn !== page) {                              // another page: before its sheets draw and say what they hold
    setFoundOn(page);
    setFoundState(null);
  }
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [scrollTo, setScrollTo] = useState<{ seq: number; keys: readonly string[] } | null>(null);
  const seq = useRef(0);
  const last = useRef<Sheet | null>(null);             // the sheet stays drawn while it leaves
  const asked = useRef<Sheet | null>(null);            // shown on the page before it was known what the page holds
  useEffect(() => {
    setPointed(null);
    setSheet(null);
    setScrollTo(null);
    last.current = null;
    asked.current = null;
  }, [applicationId]);

  const keep = useCallback((target: Target | null) => {
    if (target === null) PINS.delete(applicationId);
    else PINS.set(applicationId, target);
    setPin({ app: applicationId, target });
  }, [applicationId]);
  const bringIntoSight = useCallback((keys: readonly string[]) => {
    if (keys.length === 0) return;
    seq.current += 1;
    setScrollTo({ seq: seq.current, keys });
  }, []);

  const latest = useRef({ proofs, narrow, found, pinned });
  latest.current = { proofs, narrow, found, pinned };
  const still = useRef<{ x: number; y: number; el: Element } | null>(null);
  const point = useCallback((target: Target | null, at?: { x: number; y: number; el: Element }) => {
    if (latest.current.narrow) return;
    if (at !== undefined) {                            // an enter or a leave where the last enter was: the page moved
      if (still.current !== null && still.current.x === at.x && still.current.y === at.y) return;
      still.current = target !== null ? { x: at.x, y: at.y, el: at.el } : null;
    } else if (target === null) {
      still.current = null;
    }
    setPointed(target);
    if (target === null) setScrollTo(null);            // a scroll still waiting ends with the pointing that asked for it
    else if (target.kind !== "bullet" && latest.current.found !== null) bringIntoSight(bulletsOf(target, latest.current.proofs));
  }, [bringIntoSight]);
  useEffect(() => {                                    // the pointer moved off what it pointed at while the page moved
    if (narrow) return undefined;
    const moved = (e: PointerEvent) => {
      const was = still.current;
      if (was === null || (was.x === e.clientX && was.y === e.clientY)) return;
      if (e.target instanceof Node && was.el.contains(e.target)) return;
      still.current = null;
      setPointed(null);
      setScrollTo(null);
    };
    window.addEventListener("pointermove", moved, { passive: true });
    return () => window.removeEventListener("pointermove", moved);
  }, [narrow]);
  const pick = useCallback((target: Target, line: string) => {
    const now = latest.current;
    const keys = bulletsOf(target, now.proofs);
    if (keys.length === 0) return;
    const { found: on } = now;
    const missing = on !== null && lacks(on, keys);
    if (target.kind !== "bullet" && now.narrow) {
      setSheet({ target, line, keys, show: !missing });
      return;
    }
    if (target.kind !== "bullet" && missing) {
      setSheet({ target, line, keys, show: false });
      return;
    }
    if (sameTarget(now.pinned, target)) {
      keep(null);
      return;
    }
    keep(target);
    if (target.kind !== "bullet" && now.found !== null) bringIntoSight(keys);
  }, [bringIntoSight, keep]);
  const show = useCallback(() => {
    if (sheet === null) return;
    keep(sheet.target);
    asked.current = latest.current.found === null ? sheet : null;
    setSheet(null);
    showPage();
    bringIntoSight(sheet.keys);
  }, [bringIntoSight, keep, sheet, showPage]);

  const setFound = useCallback((on: Found) => {
    setFoundState(on);
    const was = asked.current;
    asked.current = null;
    if (was === null || !sameTarget(latest.current.pinned, was.target)) return;
    const keys = bulletsOf(was.target, latest.current.proofs);   // the page just drawn's, which may not be the one pressed on
    if (keys.length === 0) {                           // nothing there proves it: no bullet to scroll to or to show
      setScrollTo(null);
      return;
    }
    if (!lacks(on, keys)) {
      if (keys.join() !== was.keys.join()) bringIntoSight(keys);
      return;
    }
    keep(null);                                        // nothing to mark: the sheet says why, as a pick would now
    setScrollTo(null);
    setSheet({ ...was, keys, show: false });
  }, [bringIntoSight, keep]);

  if (sheet !== null) last.current = sheet;
  const shown = sheet ?? last.current;
  const active = narrow ? pinned : pointed ?? pinned;
  const marks = useMemo(() => marksOf(active, proofs), [active, proofs]);
  const value = useMemo<Highlight>(() => ({
    proofs, marks, pinned, narrow, point, pick, setFound, scrollTo,
    scrolled: (n: number) => setScrollTo((s) => (s !== null && s.seq === n ? null : s)),
  }), [proofs, marks, pinned, narrow, point, pick, setFound, scrollTo]);
  return (
    <Context.Provider value={value}>
      {children}
      {shown !== null ? (
        <Dialog open={sheet !== null} onClose={() => setSheet(null)} title={sheetTitle(shown.target.kind, shown.keys.length)}
                data-k="proof"
                footer={(
                  <>
                    <Button kind={shown.show ? "outlined" : "filled"} onClick={() => setSheet(null)}>Close</Button>
                    {shown.show ? <Button kind="filled" onClick={show} data-show-on-page="">{SHOW_ON_PAGE}</Button> : null}
                  </>
                )}>
          <div className="hl-sheet" data-proof-sheet={shown.target.kind}>
            <p className="soft">{shown.line}</p>
            {shown.keys.map((k) => <p key={k} className="quote hl-quote" data-proof={k}>{proofs.text.get(k) ?? ""}</p>)}
            {shown.show ? null : <p className="soft xs" data-not-marked="">{NOT_MARKED}</p>}
          </div>
        </Dialog>
      ) : null}
    </Context.Provider>
  );
}

const INSIDE = "summary, button, a, input, textarea, select, label";

/** What a row of the pane, or a bullet of the page as text, takes to be pointed at and picked: focus points as the
 * pointer does, and Enter picks as a click does. A click inside its own control (a fold, a button) is the control's. */
export function useTargetProps(target: Target | null, line: string, marked: boolean): Record<string, unknown> {
  const hl = useHighlight();
  if (target === null || bulletsOf(target, hl.proofs).length === 0) return {};
  const pinned = sameTarget(hl.pinned, target);
  return {
    tabIndex: 0,
    "data-hl": target.kind,
    "data-hl-on": marked || undefined,
    "data-pinned": pinned || undefined,
    "aria-current": pinned || undefined,
    className: `hl-target${marked ? " hl-on" : ""}${pinned ? " hl-pinned" : ""}`,
    onMouseEnter: (e: MouseEvent) => hl.point(target, { x: e.clientX, y: e.clientY, el: e.currentTarget }),
    onMouseLeave: (e: MouseEvent) => hl.point(null, { x: e.clientX, y: e.clientY, el: e.currentTarget }),
    onFocus: (e: { target: EventTarget; currentTarget: EventTarget }) => { if (e.target === e.currentTarget) hl.point(target); },
    onBlur: (e: { target: EventTarget; currentTarget: EventTarget }) => { if (e.target === e.currentTarget) hl.point(null); },
    onClick: (e: MouseEvent) => {
      if (e.target instanceof Element && e.target !== e.currentTarget && e.target.closest(INSIDE)) return;
      hl.pick(target, line);
    },
    onKeyDown: (e: KeyboardEvent) => {
      if (e.key !== "Enter" || e.target !== e.currentTarget) return;
      e.preventDefault();
      hl.pick(target, line);
    },
  };
}
