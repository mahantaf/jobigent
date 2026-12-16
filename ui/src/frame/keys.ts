// Implements docs/architecture.md §6 (Proof, the new interface: The frame, The keys). The plan's §3 keys, as each page
// adds them: a page registers its keys with `useKeys` while it is open, the frame's `?` opens the list of every key in
// force, and single keys are off while a field has focus, while a dialog is open, and with Ctrl, Cmd or Alt held.
// Issue 476: Ctrl K, or Cmd K on a Mac, opens Search and jump, which the list names.

import { useEffect, useSyncExternalStore } from "react";

export interface Key {
  /** The keys as the list shows them, each in its own box: ["J", "K"], ["Shift", "Enter"]. */
  readonly shown: readonly string[];
  /** What they do, as a sentence. */
  readonly does: string;
  /** The KeyboardEvent.key values that run it; none for a key the list only names (Esc, which each layer handles). */
  readonly keys?: readonly string[];
  readonly run?: (event: KeyboardEvent) => void;
}

/** The frame's own: the list itself. */
export const LIST_KEY: Key = { shown: ["?"], does: "This list", keys: ["?"] };

let entries: readonly Key[] = [];
const listeners = new Set<() => void>();

function set(next: readonly Key[]): void {
  entries = next;
  for (const listener of listeners) listener();
}

/** Adds a page's keys while it is open; they leave the list when it closes. */
export function addKeys(keys: readonly Key[]): () => void {
  set([...entries, ...keys]);
  return () => set(entries.filter((entry) => !keys.includes(entry)));
}

/** A page's keys, in force while the page is open. Pass a list that keeps its identity between renders. */
export function useKeys(keys: readonly Key[]): void {
  useEffect(() => addKeys(keys), [keys]);
}

/** Every key in force: the list's own first, then each page's in the order they were added. */
export function useKeyList(): readonly Key[] {
  const pages = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => entries,
  );
  return [LIST_KEY, ...pages];
}

/** A field has focus: an input, a text area, a select or anything editable. */
export function typing(element: Element | null): boolean {
  if (!(element instanceof HTMLElement)) return false;
  return element.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName)
    || element.closest("[contenteditable='true'], [contenteditable='']") !== null;
}

/** Whether a key press may run a single key: no field focused, no dialog open, no Ctrl, Cmd or Alt. */
export function singleKeysOn(event: KeyboardEvent, doc: Document = document): boolean {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return false;
  if (typing(event.target instanceof Element ? event.target : doc.activeElement)) return false;
  return doc.querySelector("dialog[open]") === null;
}

/** The one key handler: `?` opens the list, and a page's key runs its action. True when a key ran. */
export function handleKey(event: KeyboardEvent, openList: () => void, doc: Document = document): boolean {
  if (!singleKeysOn(event, doc)) return false;
  if (event.key === "?") {
    openList();
    return true;
  }
  for (const entry of entries) {
    if (entry.run && entry.keys?.includes(event.key)) {
      entry.run(event);
      return true;
    }
  }
  return false;
}

/** Ctrl K, or Cmd K on a Mac: Search and jump (issue 476), from a field too, but not over a dialog already open. */
export function searchKey(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">): boolean {
  return event.key.toLowerCase() === "k" && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey;
}

/** "⌘K" on a Mac, an iPhone or an iPad, "Ctrl K" elsewhere. */
export function searchKeyWords(platform: string = typeof navigator === "undefined" ? "" : navigator.platform): string {
  return /mac|iphone|ipad/i.test(platform) ? "⌘K" : "Ctrl K";
}

/** The frame's own keys after `?`: Search and jump runs with Ctrl or Cmd held, so the list only names it. */
export const FRAME_KEYS: readonly Key[] = [{ shown: ["Ctrl", "K"], does: "Search and jump (Cmd K on a Mac)" }];
