// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Page changes). The plan's moment 1 (§7.1,
// §7.3) with no View Transitions API: a state machine of three states, showing, leaving and entering, around the
// router's outlet. The old page fades to 0 in 90 ms; its content is swapped while it is invisible; the new one fades in
// and rises 6 px in 220 ms (under reduced motion it only fades, in 120 ms, since --m is 0). There is only ever one page
// in the document, so two never show at once. A new address starts at the top with focus on its heading; Back and
// Forward return to the scroll the page was left at and focus the control it was left from, flashed once, or its
// heading when that control is gone. Moment 2 (issue 468): into a workspace the new page enters from 12 px to the
// right, and out of one back to the page it came from, from 12 px to the left; between workspaces, and between a
// workspace's tabs, there is no page change: the workspace moves its own parts (moment 3). Nor between Postings and a
// posting's drawer, `#/postings` and `#/postings/:id`: the drawer opens over the list where it is (issue 479); nor
// between Tonight and a posting's drawer over it, `#/tonight` and `#/tonight/posting/:id` (issue 892). What a list was left
// with, its words, filters, order and page, comes back by the same entry of the history (left.ts, issue 2373), so the
// scroll and the focus land on the rows they were left on.

import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type NavigationType, useLocation, useNavigationType, useOutlet } from "react-router";
import { withoutAdd } from "../add/rules";

type Phase = "showing" | "leaving" | "entering";
/** Which way a page enters: into a workspace, out of one, or neither. */
type Way = "" | "fwd" | "back";

/** The workspace's addresses, `#/page/:applicationId/:tab`. */
const WORKSPACE = "/page/";
const APPLICATIONS = "/applications";                 // its find words and an opened detail (issue 999)
const NOTIFICATIONS = "/notifications";               // the one opened in place, `?at=<id>` (issue 2075)

/** Postings' addresses, the list and a posting's drawer over it (issue 479). */
function postings(path: string): boolean {
  return path === "/postings" || path.startsWith("/postings/");
}

/** Tonight's addresses, the page and a posting's drawer over it (issue 892). */
function tonight(path: string): boolean {
  return path === "/tonight" || path.startsWith("/tonight/");
}

/** A move one page draws itself: between workspaces or their tabs, between Postings or Tonight and a posting's drawer
 * over it, or within Applications, its find words or an application's detail in the address (issue 999), or within
 * Notifications, the one opened (issue 2075). */
function within(from: string, to: string): boolean {
  return (from.startsWith(WORKSPACE) && to.startsWith(WORKSPACE)) || (postings(from) && postings(to))
    || (tonight(from) && tonight(to)) || (from === to && (to === APPLICATIONS || to === NOTIFICATIONS));
}

function wayOf(from: string, to: string): Way {
  const was = from.startsWith(WORKSPACE);
  const is = to.startsWith(WORKSPACE);
  return !was && is ? "fwd" : was && !is ? "back" : "";
}

interface State {
  readonly phase: Phase;
  /** The history entry whose page is on screen (or leaving it). */
  readonly key: string;
  readonly path: string;
  /** Its search, so Add's own parameters opening and closing Add are no page change (issue 476). */
  readonly search: string;
  /** How that entry was reached: POP for Back, Forward or a reload. */
  readonly nav: NavigationType;
  /** Which way the page enters (moment 2). */
  readonly way?: Way;
}

/** What a page was left with: its scroll, and the control focus was on, in the page by its place among the page's
 * controls (the page is drawn anew), in the frame by the element itself (the frame stays). */
interface Left {
  readonly scroll: number;
  readonly focus: { readonly zone: "page"; readonly index: number } | { readonly zone: "keyed"; readonly key: string }
    | { readonly zone: "frame"; readonly element: Element } | null;
}

export const OUT_MS = 90;
const IN_MS = 220;
const SLACK_MS = 60;                                     // a timer's margin past the transition it waits for
const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

const left = new Map<string, Left>();
let pressed: Element | null = null;                      // the last control pressed: WebKit doesn't focus a clicked link

function reduced(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function controls(view: HTMLElement): Element[] {
  return Array.from(view.querySelectorAll(FOCUSABLE));
}

/** The page's heading, focused without scrolling; it takes tabindex -1 so it can hold focus. */
export function focusHeading(): void {
  const heading = document.querySelector<HTMLElement>("#view h1");
  if (heading === null) return;
  if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
  heading.focus({ preventScroll: true });
}

/** One flash of the accent's tint: 420 ms, or 120 ms under reduced motion (§7.2). */
export function flash(element: Element): void {
  if (typeof (element as HTMLElement).animate !== "function") return;
  const tint = getComputedStyle(document.documentElement).getPropertyValue("--accent-soft").trim();
  (element as HTMLElement).animate([{ backgroundColor: tint }, { backgroundColor: "transparent" }],
                                   { duration: reduced() ? 120 : 420, easing: "cubic-bezier(.2,.8,.2,1)" });
}

function remember(key: string, view: HTMLElement): void {
  const active = document.activeElement;
  const from = active !== null && active !== document.body ? active : pressed;
  let focus: Left["focus"] = null;
  if (from !== null && from.isConnected) {
    // A keyed item, a row J and K move to (tabindex -1, so not a control), comes back by its key (moment 2).
    const keyed = view.contains(from) ? from.closest<HTMLElement>("[data-k]") : null;
    if (keyed !== null && keyed === from) {
      focus = { zone: "keyed", key: keyed.dataset.k ?? "" };
    } else if (view.contains(from)) {
      const index = controls(view).indexOf(from);
      if (index >= 0) focus = { zone: "page", index };
    } else {
      focus = { zone: "frame", element: from };
    }
  }
  left.set(key, { scroll: window.scrollY, focus });
}

function restore(state: State, view: HTMLElement): void {
  const memo = state.nav === "POP" ? left.get(state.key) : undefined;
  window.scrollTo(0, memo?.scroll ?? 0);
  let target: Element | null = null;
  if (memo?.focus?.zone === "page") target = controls(view)[memo.focus.index] ?? null;
  else if (memo?.focus?.zone === "keyed") target = view.querySelector(`[data-k="${CSS.escape(memo.focus.key)}"]`);
  else if (memo?.focus?.zone === "frame" && memo.focus.element.isConnected) target = memo.focus.element;
  if (target instanceof HTMLElement && target.getClientRects().length > 0) {
    target.focus({ preventScroll: true });
    flash(target);
  } else {
    focusHeading();
  }
}

/** Waits for the view's own transition or animation to end, or for its length and a margin, whichever is first. */
function after(view: HTMLElement, ms: number, done: () => void): () => void {
  let over = false;
  const finish = (event?: Event) => {
    if (over || (event !== undefined && event.target !== view)) return;
    over = true;
    window.clearTimeout(timer);
    view.removeEventListener("transitionend", finish);
    view.removeEventListener("animationend", finish);
    done();
  };
  const timer = window.setTimeout(finish, ms + SLACK_MS);
  view.addEventListener("transitionend", finish);
  view.addEventListener("animationend", finish);
  return () => {
    over = true;
    window.clearTimeout(timer);
    view.removeEventListener("transitionend", finish);
    view.removeEventListener("animationend", finish);
  };
}

export function PageView() {
  const location = useLocation();
  const nav = useNavigationType();
  const live = useOutlet();
  const view = useRef<HTMLDivElement>(null);
  const shown = useRef<ReactNode>(live);                 // the outlet of the page on screen, kept while it leaves
  const latest = useRef({ key: location.key, path: location.pathname, search: location.search, nav });
  latest.current = { key: location.key, path: location.pathname, search: location.search, nav };
  const [state, setState] = useState<State>({ phase: "showing", key: location.key, path: location.pathname,
                                              search: location.search, nav });

  const moved = location.key !== state.key;
  if (moved && state.phase !== "leaving") {
    // `#/` replaced by `#/tonight` as the app opens is no page change: the index draws nothing; nor is a move from one
    // workspace or tab to another, which the workspace draws itself, or into and out of a posting's drawer.
    // Nor is Add opening or closing over the page (`?add=...`, issue 476): the page stays as it is.
    const adding = state.path === location.pathname && withoutAdd(state.search) === withoutAdd(location.search);
    if (state.path === "/" || within(state.path, location.pathname) || adding) setState({ phase: "showing", ...latest.current });
    else setState({ ...state, phase: "leaving" });
  }
  if (!moved) shown.current = live;

  useEffect(() => {
    const press = (event: Event) => {
      pressed = event.target instanceof Element ? event.target.closest(FOCUSABLE) : null;
    };
    document.addEventListener("pointerdown", press, true);
    if ("scrollRestoration" in window.history) window.history.scrollRestoration = "manual";
    return () => document.removeEventListener("pointerdown", press, true);
  }, []);

  useLayoutEffect(() => {
    const element = view.current;
    if (element === null) return;
    if (state.phase === "leaving") {
      remember(state.key, element);
      const way = wayOf(state.path, latest.current.path);
      return after(element, OUT_MS, () => setState({ phase: "entering", ...latest.current, way }));
    }
    if (state.phase === "entering") {
      restore(state, element);
      return after(element, reduced() ? 120 : IN_MS, () => setState((now) => (now.phase === "entering" ? { ...now, phase: "showing" } : now)));
    }
    return undefined;
  }, [state]);

  return (
    <div id="view" ref={view} className={`view ${state.phase}${state.phase === "entering" && state.way ? ` ${state.way}` : ""}`}
         data-phase={state.phase}>
      {moved ? shown.current : live}
    </div>
  );
}
