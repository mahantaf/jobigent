// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). The overlays'
// one stack (the plan's §9): every open dialog, drawer and menu is a layer; Escape closes the top one only; a dialog's
// and the drawer's Tab and Shift+Tab stay inside it; and a layer that closes hands focus back to what opened it, or to
// the page's heading when that is gone, so focus is never left on the document.

import { focusHeading } from "../frame/PageView";

export interface Layer {
  /** The layer's box, where focus is trapped. */
  readonly element: () => HTMLElement | null;
  /** Closes it, as its own close button would. */
  readonly close: () => void;
  /** Tab and Shift+Tab stay inside it: dialogs and the drawer; a menu closes on Tab instead. */
  readonly trap: boolean;
}

const stack: Layer[] = [];

const FOCUSABLE = "a[href], button, input, select, textarea, summary, [tabindex]";

/** What Tab can reach inside `root`: enabled, in the Tab order, not under a hidden or inert part, and drawn. */
export function focusables(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) =>
    !(el as HTMLButtonElement).disabled && el.tabIndex >= 0 && el.closest("[hidden], [inert]") === null &&
    (el.getClientRects().length > 0 || isJsdom()));
}

/** jsdom draws nothing, so every element has no box there; the browser's check is skipped only in it. */
function isJsdom(): boolean {
  return typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent);
}

/** The layers open now, the bottom first. */
export function layers(): readonly Layer[] {
  return stack;
}

export function isTop(layer: Layer): boolean {
  return stack[stack.length - 1] === layer;
}

/** Adds a layer on top; the function it returns takes it off, wherever it is in the stack. */
export function openLayer(layer: Layer): () => void {
  listen();
  stack.push(layer);
  return () => {
    const at = stack.indexOf(layer);
    if (at >= 0) stack.splice(at, 1);
  };
}

/** Focus back on what opened a layer, when it is still in the page and can take it; else on the page's heading. */
export function returnFocus(opener: Element | null): void {
  if (opener instanceof HTMLElement && opener.isConnected && opener !== document.body &&
      opener.closest("[inert], [hidden]") === null) {
    opener.focus({ preventScroll: true });
    if (document.activeElement === opener) return;
  }
  focusHeading();
}

/** Where focus goes when a layer opens: a control marked `data-autofocus`, the filled button of its foot, its heading,
 * or its first control. */
export function focusInto(root: HTMLElement): void {
  const target = root.querySelector<HTMLElement>("[data-autofocus]") ??
    root.querySelector<HTMLElement>(".dlg-foot .btn.filled:not(:disabled)") ??
    root.querySelector<HTMLElement>("h2[tabindex]") ?? focusables(root)[0] ?? null;
  target?.focus({ preventScroll: true });
}

function onKey(event: KeyboardEvent): void {
  const top = stack[stack.length - 1];
  if (top === undefined || event.defaultPrevented) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    top.close();
    return;
  }
  if (event.key !== "Tab" || !top.trap) return;
  const root = top.element();
  if (root === null) return;
  const inside = focusables(root);
  if (inside.length === 0) {
    event.preventDefault();
    return;
  }
  const first = inside[0]!;
  const last = inside[inside.length - 1]!;
  const at = document.activeElement;
  if (!root.contains(at)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  } else if (event.shiftKey && at === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && at === last) {
    event.preventDefault();
    first.focus();
  }
}

let listening = false;

function listen(): void {
  if (listening || typeof window === "undefined") return;
  listening = true;
  window.addEventListener("keydown", onKey, true);
}
