// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). Menu (the
// plan's §9, moment 9): a button that opens a list of actions below it, or above it when there is no room, its right
// edge on the button's. Focus goes to the first item; Up and Down move, wrapping, Home and End go to the ends, and Tab
// closes it. Escape closes it alone (one layer: a dialog under it stays). Choosing an item closes it and then runs
// the item. As it closes it fades and shrinks to 98% in 90 ms, and focus returns to its button; a click elsewhere
// closes it and leaves focus where the click put it, or on the button when the click put it nowhere. An item that
// can't run now says why in its title and does nothing; another may carry a hover of its own. Scrolling or resizing the page closes it. It is drawn inside
// the dialog or drawer that holds its button, else in the page's main part.

import { type KeyboardEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button, type Kind } from "./Button";
import { useLayer } from "./useLayer";
import "./overlays.css";

export interface MenuItem {
  readonly key: string;
  readonly label: ReactNode;
  readonly onSelect: () => void;
  readonly danger?: boolean;
  /** Why it can't run now: shown as its title; choosing it does nothing. */
  readonly disabled?: string;
  /** What it does, its hover, where its words say more than its label (issue 931: Archive's). */
  readonly title?: string;
}

export type MenuEntry = MenuItem | "-";

export interface MenuProps {
  /** The button's name, and the menu's. */
  readonly label: string;
  /** What the button shows; its name alone when not given. */
  readonly button?: ReactNode;
  readonly kind?: Kind;
  readonly icon?: boolean;
  readonly items: readonly MenuEntry[];
  readonly "data-k"?: string;
}

export const MENU_OUT_MS = 90;
const GAP = 6;
const EDGE = 8;

function items(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>("[role=menuitem]")];
}

export function Menu({ label, button, kind = "quiet", icon = false, items: entries, "data-k": k }: MenuProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const back = useRef(true);
  const close = (refocus: boolean) => {
    back.current = refocus;
    setOpen(false);
  };
  const { phase, ref } = useLayer<HTMLDivElement>({
    open, onClose: () => close(true), leaveMs: MENU_OUT_MS, trap: false,
    focus: (root) => items(root)[0]?.focus({ preventScroll: true }),
    refocus: () => back.current,
  });

  // Placed under the button, its right edge on the button's, kept inside the window; above the button without room.
  useLayoutEffect(() => {
    if (phase !== "open") return;
    const menu = ref.current;
    const anchor = trigger.current;
    if (menu === null || anchor === null) return;
    const a = anchor.getBoundingClientRect();
    const m = { width: menu.offsetWidth, height: menu.offsetHeight };   // its own size, not its entrance's smaller scale
    let top = a.bottom + GAP;
    if (top + m.height > window.innerHeight - EDGE) top = Math.max(EDGE, a.top - m.height - GAP);
    const left = Math.min(Math.max(EDGE, a.right - m.width), window.innerWidth - m.width - EDGE);
    menu.style.top = `${top}px`;
    menu.style.left = `${left}px`;
  }, [phase, ref]);

  // A click elsewhere, a scroll or a resize closes it.
  useLayoutEffect(() => {
    if (phase !== "open") return;
    const opened = performance.now();
    const outside = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (ref.current?.contains(target) || trigger.current?.contains(target)) return;
      close(false);
    };
    const moved = () => {
      if (performance.now() - opened > 250) close(true);
    };
    document.addEventListener("click", outside, true);
    window.addEventListener("scroll", moved, true);
    window.addEventListener("resize", moved);
    return () => {
      document.removeEventListener("click", outside, true);
      window.removeEventListener("scroll", moved, true);
      window.removeEventListener("resize", moved);
    };
  }, [phase, ref]);

  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const root = ref.current;
    if (root === null) return;
    const list = items(root);
    const at = list.indexOf(document.activeElement as HTMLElement);
    let to: number | null = null;
    if (event.key === "ArrowDown") to = (at + 1) % list.length;
    else if (event.key === "ArrowUp") to = (at - 1 + list.length) % list.length;
    else if (event.key === "Home") to = 0;
    else if (event.key === "End") to = list.length - 1;
    else if (event.key === "Tab") {
      event.preventDefault();
      close(true);
      return;
    }
    if (to === null) return;
    event.preventDefault();
    list[to]?.focus();
  };

  const choose = (item: MenuItem) => {
    if (item.disabled !== undefined) return;
    close(true);
    item.onSelect();
  };

  const shown = phase !== "closed";
  // Drawn in the dialog or drawer that holds its button, else in the page's main part, so it stays in a landmark.
  const host = trigger.current?.closest<HTMLElement>("dialog, main") ?? document.body;
  return (
    <>
      <Button ref={trigger} kind={kind} icon={icon} aria-haspopup="menu" aria-expanded={phase === "open"}
              aria-controls={shown ? `${id}-m` : undefined} aria-label={icon ? label : undefined}
              onClick={() => (open ? close(true) : setOpen(true))} data-k={k}>
        {button ?? label}
      </Button>
      {shown && createPortal(
        <div ref={ref} id={`${id}-m`} role="menu" aria-label={label} className={`menu${phase === "leaving" ? " out" : ""}`}
             inert={phase === "leaving"} onKeyDown={keys} data-layer="menu">
          {entries.map((entry, i) => entry === "-"
            ? <hr key={`sep-${i}`} />
            : (
              <button key={entry.key} type="button" role="menuitem" tabIndex={-1}
                      className={entry.danger ? "danger" : undefined}
                      aria-disabled={entry.disabled !== undefined || undefined} title={entry.disabled ?? entry.title}
                      onClick={() => choose(entry)} data-item={entry.key}>
                {entry.label}
              </button>
            ))}
        </div>,
        host,
      )}
    </>
  );
}
