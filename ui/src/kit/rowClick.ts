// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). A click anywhere on a
// row opens what its title opens (issue 859; the plan's DESIGN.md, "A click on a row opens its detail under it"): one
// rule for every list whose rows open a place. The row stays a plain element, never a nested control: its click is a
// handler, and keyboards and screen readers keep the title link and Enter on a focused row. A click keeps to its own
// control on a tick box, a menu, a link or a button inside the row, on anything drawn outside the row's own box (a
// menu's or a dialog's portal, whose clicks React still bubbles through the row), with a modifier key or another mouse
// button held, and when it ends a text selection.

import type { MouseEvent } from "react";

/** What keeps its own click inside a row. */
export const OWN_CLICK = "input, button, a, label, select, textarea, summary, [role='menuitem'], [role='menu'], [role='dialog']";

/** Whether a click on a row is the row's: on its own box, on nothing that has a click of its own, no text selected. */
export function rowClickOpens(event: MouseEvent<HTMLElement>): boolean {
  if (event.defaultPrevented || event.button !== 0) return false;
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return false;
  const row = event.currentTarget;
  const target = event.target;
  if (!(target instanceof Node) || !row.contains(target)) return false;          // a portal's click, bubbled by React
  const element = target instanceof Element ? target : target.parentElement;
  const own = element?.closest(OWN_CLICK);
  if (own && row.contains(own)) return false;
  const selection = typeof window === "undefined" ? null : window.getSelection();
  if (selection && !selection.isCollapsed && selection.anchorNode && row.contains(selection.anchorNode)) return false;
  return true;
}

/** A row's click that follows its title link's own target: the link is clicked, so its route and state are the ones
 * the title gives. `selector` names the title link inside the row. */
export function followTitle(selector: string) {
  return (event: MouseEvent<HTMLElement>) => {
    if (!rowClickOpens(event)) return;
    event.currentTarget.querySelector<HTMLAnchorElement>(selector)?.click();
  };
}
