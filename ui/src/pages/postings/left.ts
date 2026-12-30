// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). What Postings was
// left with, kept on its entry of the browser's history (frame/left.ts, issue 2373), with no React: the tab, what each
// list tab holds, the folds of the filters and the marked row. What an entry holds is checked before it is used, since
// an older build may have written it, and an address that names words, a tab or a view wins over it, but for Stopped by
// rules, which has no search and comes back under an address that names only words (issue 2421), the lists beside it
// holding the address's words (issue 2430).

import {
  DEFAULT_ORDER, FACETS, FIRST_DIR, type Filters, NO_FILTERS, type Order, SIZES, type Tab, VERDICTS, type View, isTab,
  startSize,
} from "./model";
import type { Arrival, ListTab } from "./places";

/** What each list tab keeps while another is shown: its filters, its order, its page and its size. */
export interface TabState {
  readonly filters: Filters;
  readonly typed: string;
  readonly order: Order;
  readonly page: number;
  readonly size: number;
}

export interface Left {
  readonly tab: Tab;
  readonly states: Readonly<Record<ListTab, TabState>>;
  /** The filters' fold on a phone and More filters, open or closed: they hold the table's place under them. */
  readonly foldOpen: boolean;
  readonly moreOpen: boolean;
  readonly marked: number | null;
}

/** A list tab with nothing chosen, on these words. */
export function fresh(tab: ListTab, q = ""): TabState {
  return { filters: q ? { ...NO_FILTERS, q } : NO_FILTERS, typed: q, order: DEFAULT_ORDER, page: 1, size: startSize(tab) };
}

/** A list tab as an address opens it: its words, and the Archived view on the tab it names (issue 1922). */
export function arrived(tab: ListTab, at: Arrival): TabState {
  const now = fresh(tab, at.q);
  return at.archived && (at.tab === null || at.tab === tab) ? { ...now, filters: { ...now.filters, view: "archived" } } : now;
}

const VIEWS: readonly View[] = ["live", "archived", "skipped", "dropped"];

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? value as Record<string, unknown> : {};
}

function tabStateOf(value: unknown): TabState | null {
  const { typed, page, size, order, filters } = record(value);
  const { sort, dir } = record(order);
  const { q, view, verdict, facets } = record(filters);
  const pressed = Object.entries(record(facets));
  const good = typeof typed === "string" && typeof q === "string" && Number.isInteger(page) && (page as number) > 0
    && SIZES.some((s) => s === size) && typeof sort === "string" && Object.hasOwn(FIRST_DIR, sort)
    && (dir === "asc" || dir === "desc") && VIEWS.some((v) => v === view)
    && (verdict === null || VERDICTS.some(([key]) => key === verdict))
    && pressed.every(([group, chosen]) => typeof chosen === "string"
                     && (group === "state" || FACETS.some((f) => f.group === group)));
  return good ? value as TabState : null;
}

/** What an entry holds, or null when it holds nothing this build can read. */
export function leftOf(value: unknown): Left | null {
  const { tab, states, foldOpen, moreOpen, marked } = record(value);
  const { all, poller, you } = record(states);
  const [a, p, y] = [tabStateOf(all), tabStateOf(poller), tabStateOf(you)];
  if (!isTab(tab) || a === null || p === null || y === null) return null;
  return { tab, states: { all: a, poller: p, you: y }, foldOpen: foldOpen === true, moreOpen: moreOpen === true,
           marked: typeof marked === "number" ? marked : null };
}

/** The words of the tab it was left on, "" on Stopped by rules. */
export function wordsLeft(left: Left): string {
  return left.tab === "rules" ? "" : left.states[left.tab].typed.trim();
}

/** What an entry holds under its address: an address that names words, a tab or the Archived view wins, so what was left
 * comes back only while it still shows what the address names. Stopped by rules has no search, so words alone never put
 * another tab in its place; a list tab beside it that holds other words starts from the address, as it would if it were
 * the one shown, or stays as `open` has it: the lists on screen, given when the page was open on this same address, as
 * when a drawer closes (issue 2440). */
export function leftUnder(value: unknown, at: Arrival, open: Left["states"] | null = null): Left | null {
  const left = leftOf(value);
  if (left === null || (!at.q && at.tab === null && !at.archived)) return left;
  if (left.tab === "rules") {
    if (at.tab !== null || at.archived) return null;
    const under = (tab: ListTab) =>
      (left.states[tab].typed.trim() === at.q ? left.states[tab] : open?.[tab] ?? arrived(tab, at));
    return { ...left, states: { all: under("all"), poller: under("poller"), you: under("you") } };
  }
  const shown = left.states[left.tab];
  const same = (!at.q || wordsLeft(left) === at.q) && (at.tab === null || left.tab === at.tab)
    && (!at.archived || shown.filters.view === "archived");
  return same ? left : null;
}
