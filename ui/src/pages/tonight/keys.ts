// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions, the keys; docs/console/tonight.md).
// Tonight's keys (the plan's §3 and its prototype): J and K move through the cards and rows, Enter opens the one that
// has focus (a row's workspace or posting; a card's first action, as the prototype's key list says), Shift Enter does
// its next step without opening it, and E skips a posting or dismisses a card, with Dismiss's question or Skip's
// Restore. Each is listed under ? while Tonight is open. Every single key is off while a field has focus, while a
// dialog is open and with Ctrl, Cmd or Alt held (the frame's singleKeysOn).

import { useEffect, useMemo } from "react";
import { type Key, singleKeysOn, useKeys } from "../../frame/keys";

export const KEYS = {
  move: "Next and previous item on Tonight",
  open: "Open the item. On a Needs you card, do its first action.",
  step: "Do the item's next step without opening it",
  skip: "Skip or dismiss the item. It asks first or offers Restore.",
} as const;

/** The cards and rows J and K move through, in the page's order: none leaving, none hidden. */
export function items(root: ParentNode = document): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>("#view [data-nav]")].filter((el) => !el.closest("[data-leaving]"));
}

/** The item focus is in, or null. */
export function current(): HTMLElement | null {
  const active = document.activeElement;
  return active instanceof HTMLElement ? active.closest<HTMLElement>("#view [data-nav]") : null;
}

function go(el: HTMLElement | undefined): void {
  if (el === undefined) return;
  el.focus({ preventScroll: true });
  el.scrollIntoView?.({ block: "nearest" });
}

/** J and K: the next and the previous item; with none focused, the first. */
export function move(by: 1 | -1): void {
  const list = items();
  if (!list.length) return;
  const at = list.indexOf(current() as HTMLElement);
  go(list[at < 0 ? 0 : Math.max(0, Math.min(list.length - 1, at + by))]);
}

/** The control a card's or row's next step is: a row's button, else a card's first. */
function stepOf(item: HTMLElement): HTMLElement | null {
  return item.querySelector<HTMLElement>("[data-step]") ?? (item.matches(".tn-card")
    ? item.querySelector<HTMLElement>(".tn-acts > .btn") : null);
}

/** E: a row's Skip, or a card's Dismiss. */
function skipOf(item: HTMLElement): HTMLElement | null {
  const skip = item.querySelector<HTMLElement>("[data-skip]");
  if (skip) return skip;
  return [...item.querySelectorAll<HTMLElement>(".tn-acts > .btn")].find((b) => b.textContent?.trim() === "Dismiss") ?? null;
}

/** Tonight's keys while the page is open. `open` takes a row where Enter goes. */
export function useTonightKeys(open: (item: HTMLElement) => void): void {
  const keys = useMemo<readonly Key[]>(() => [
    { shown: ["J", "K"], does: KEYS.move, keys: ["j", "J", "k", "K"],
      run: (event) => move(event.key.toLowerCase() === "j" ? 1 : -1) },
    { shown: ["Enter"], does: KEYS.open },
    { shown: ["Shift", "Enter"], does: KEYS.step },
    { shown: ["E"], does: KEYS.skip, keys: ["e", "E"], run: () => {
      const item = current();
      if (item) skipOf(item)?.click();
    } },
  ], []);
  useKeys(keys);
  // Enter and Shift Enter are this page's own: the frame's handler would take Enter from every button.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Enter" || !singleKeysOn(event)) return;
      const item = current();
      if (item === null) return;
      if (event.shiftKey) {
        const step = stepOf(item);
        if (step === null) return;
        event.preventDefault();
        step.click();
        return;
      }
      if (document.activeElement !== item) return;           // Enter on a button inside presses that button
      event.preventDefault();
      if (item.matches(".tn-card")) stepOf(item)?.click();
      else open(item);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
}
