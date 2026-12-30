// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md). Tonight's sort and
// filter of its lanes' rows (issue 1081, Robin's item 4 of Dec 6: "My first thing is to sort based on fit"): the
// queue's order, the fit or the review best first, kept in this browser, and words in the company or title, both asked
// of GET /api/tonight, which arranges each lane on the server. No React here.

/** The orders, in Sort the rows' list: GET /api/tonight's `sort`. */
export const ORDERS = [
  { key: "place", label: "Your queue's order" },
  { key: "fit", label: "Fit, best first" },
  { key: "review", label: "Review score, best first" },
] as const;
export type TonightOrder = (typeof ORDERS)[number]["key"];

export const ORDER_KEY = "proof.tonight.order";
export const SORT_LABEL = "Sort the rows";
export const FILTER_LABEL = "Filter the rows";
export const FILTER_HINT = "Company or title";
/** How long the words wait after the last key before they are asked of the server. */
export const FILTER_WAIT_MS = 250;

export function isOrder(value: unknown): value is TonightOrder {
  return ORDERS.some((o) => o.key === value);
}

/** The order this browser kept, else the queue's own. */
export function rememberedOrder(): TonightOrder {
  try {
    const kept = window.localStorage.getItem(ORDER_KEY);
    return isOrder(kept) ? kept : "place";
  } catch {
    return "place";
  }
}

export function rememberOrder(order: TonightOrder): void {
  try {
    window.localStorage.setItem(ORDER_KEY, order);
  } catch {
    /* a browser that keeps nothing still sorts */
  }
}

/** What the lanes were left with, kept on the page's entry of the browser's history (frame/left.ts, issue 2373). */
export interface Left {
  readonly order: TonightOrder;
  readonly words: string;
}

/** What an entry holds, or null when it holds nothing this build can read. */
export function leftOf(value: unknown): Left | null {
  const { order, words } = (value ?? {}) as Partial<Left>;
  return isOrder(order) && typeof words === "string" ? { order, words } : null;
}

/** GET /api/tonight's query for an order and words: nothing for the queue's order with no words, so the plain read
 * keeps its own key. */
export function tonightQuery(order: TonightOrder, words: string): { sort?: TonightOrder; q?: string } {
  const q = words.trim();
  return { ...(order !== "place" ? { sort: order } : {}), ...(q ? { q } : {}) };
}

/** How many of Needs you's cards hold the words in their company or title, as the lanes' rows are matched: Needs you is
 * never filtered, so words that match no row say these are there (issue 1922). */
export function needsHolding(needs: readonly { readonly company: string | null; readonly title: string | null }[],
                             words: string): number {
  const q = words.trim().toLowerCase();
  return q ? needs.filter((n) => `${n.company ?? ""} ${n.title ?? ""}`.toLowerCase().includes(q)).length : 0;
}

/** What the lanes say when the words match no row. */
export function noMatchWords(words: string): string {
  return `No row matches "${words.trim()}".`;
}
