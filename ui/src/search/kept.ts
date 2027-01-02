// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). What Search keeps
// in this browser (issue 1896): the last five things opened from it, and what the user chose for the words the user typed, so the
// same words bring it up again. A browser that refuses storage keeps nothing, and a store that doesn't read is empty.

import { type Item, keyOf, plainWords } from "./results";

export const KEPT_KEY = "proof-search";
export const RECENT_MOST = 5;
/** Searches whose choice is kept, and choices kept for one. */
export const WORDS_MOST = 100;
export const CHOICES_MOST = 3;

export interface Kept {
  /** The newest first. */
  readonly recent: readonly Item[];
  /** [the words, the keys chosen for them, the newest first], the newest words first. */
  readonly chosen: readonly (readonly [string, readonly string[]])[];
}

export const NOTHING_KEPT: Kept = { recent: [], chosen: [] };

type Store = Pick<Storage, "getItem" | "setItem">;

function browserStore(): Store | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function isItem(value: unknown): value is Item {
  if (typeof value !== "object" || value === null) return false;
  const { group, label, run } = value as Record<string, unknown>;
  if (typeof group !== "string" || typeof label !== "string" || typeof run !== "object" || run === null) return false;
  const { go, add, frame } = run as Record<string, unknown>;
  return (typeof go === "string" && go.startsWith("/")) || typeof add === "string" || typeof frame === "string";
}

function isChoice(value: unknown): value is [string, string[]] {
  return Array.isArray(value) && typeof value[0] === "string" && Array.isArray(value[1])
    && value[1].every((key) => typeof key === "string");
}

export function readKept(store: Store | null = browserStore()): Kept {
  try {
    const read = JSON.parse(store?.getItem(KEPT_KEY) ?? "null") as { recent?: unknown; chosen?: unknown } | null;
    return {
      recent: Array.isArray(read?.recent) ? read.recent.filter(isItem).slice(0, RECENT_MOST) : [],
      chosen: Array.isArray(read?.chosen) ? read.chosen.filter(isChoice).slice(0, WORDS_MOST) : [],
    };
  } catch {
    return NOTHING_KEPT;
  }
}

/** The keys the user chose before for these words, the newest first. */
export function chosenFor(kept: Kept, query: string): readonly string[] {
  const words = plainWords(query);
  return kept.chosen.find(([was]) => was === words)?.[1] ?? [];
}

/** What is kept once `item` is chosen for `query`. Its note and its second line are left out: a step or a value goes
 * old, and no text of the user's is kept in the browser. */
export function withChoice(kept: Kept, query: string, item: Item): Kept {
  const key = keyOf(item);
  const { note: _, said: _said, byState: _byState, ...rest } = item;
  const recent = [rest, ...kept.recent.filter((was) => keyOf(was) !== key)].slice(0, RECENT_MOST);
  const words = plainWords(query);
  if (!words) return { ...kept, recent };
  const keys = [key, ...chosenFor(kept, query).filter((was) => was !== key)].slice(0, CHOICES_MOST);
  return { recent, chosen: [[words, keys] as const, ...kept.chosen.filter(([was]) => was !== words)].slice(0, WORDS_MOST) };
}

export function writeKept(kept: Kept, store: Store | null = browserStore()): void {
  try {
    store?.setItem(KEPT_KEY, JSON.stringify(kept));
  } catch {
    /* a browser that keeps nothing opens on the pages */
  }
}
