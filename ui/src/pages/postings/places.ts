// Implements docs/architecture.md §6 (Proof, the new interface: Postings, Tonight and Applications;
// docs/console/postings.md, "Elsewhere"). Where else a search finds something, with no React (issue 1922): a page whose
// search matches nothing says how many the same words find in each other place, each with its link. The counts are the
// places' own: GET /api/postings asked with the words alone, live and archived, by who added them, and GET
// /api/applications/page. A link to Postings names its tab and its view in the address, `?q=&tab=&view=`.

import type { AppPage } from "../applications/model";
import { NO_FILTERS, type PostingsPage, type PostingsQuery, type Tab, filtersQuery } from "./model";

export type ListTab = Exclude<Tab, "rules">;

/** A place the words find something in: how many, in words, and the address that shows them. */
export interface Place {
  readonly key: string;
  readonly said: string;
  readonly to: string;
}

const NAMES: Readonly<Record<Exclude<ListTab, "all">, string>> = { poller: "Found for you", you: "Added by you" };

/** What Postings' address asks it to open on: the words, the tab and the Archived view. */
export interface Arrival {
  readonly q: string;
  readonly tab: ListTab | null;
  readonly archived: boolean;
}

export function arrivalOf(search: URLSearchParams): Arrival {
  const tab = search.get("tab");
  return { q: (search.get("q") ?? "").trim(), tab: tab === "poller" || tab === "you" ? tab : null,
           archived: search.get("view") === "archived" };
}

/** The state a link of these carries, so Postings follows it even when the address is the one it is on already. */
export const ARRIVE = { arrive: true } as const;

export function arrives(state: unknown): boolean {
  return typeof state === "object" && state !== null && (state as { arrive?: unknown }).arrive === true;
}

/** The smallest page of GET /api/postings that counts the words over every posting, or the archived ones: the list's own
 * filters (`filtersQuery`), so a count is the rows its link shows, skipped and blocked ones included (issue 2336). */
export function countQuery(q: string, archived: boolean): PostingsQuery {
  return { ...filtersQuery("all", { ...NO_FILTERS, q, view: archived ? "archived" : "live" }), size: 25,
           ...(archived ? { archived: true } : {}) };
}

/** The archived postings a search on All leaves out (issue 1930), counted as the Archived view its link opens lists
 * them. */
export function archivedQuery(q: string): PostingsQuery {
  return countQuery(q, true);
}

export function archivedAddress(q: string): string {
  return `/postings?q=${encodeURIComponent(q.trim())}&view=archived`;
}

export const ARCHIVED_LOOKING = "Looking in the archived postings.";

export function archivedMatches(n: number, q: string): string {
  if (n === 0) return `No archived posting matches "${q.trim()}".`;
  return `${count(n)} archived ${n === 1 ? "posting matches" : "postings match"} "${q.trim()}" too.`;
}

export function archivedUnread(message: string): string {
  return `The archived postings couldn't be searched. ${message}`;
}

function count(n: number): string {
  return n.toLocaleString("en-US");
}

/** The places that hold a match, in this order: the user's own tab, the poller's, the archived of each, Applications. */
export function placesOf(q: string, live: PostingsPage | undefined, archived: PostingsPage | undefined,
                         applications: AppPage | undefined): Place[] {
  const words = encodeURIComponent(q.trim());
  const out: Place[] = [];
  for (const [page, view] of [[live, ""], [archived, "archived "]] as const) {
    for (const tab of ["you", "poller"] as const) {
      const n = page?.counts.added_by[tab] ?? 0;
      if (n > 0) {
        out.push({ key: `${view ? "archived-" : ""}${tab}`, said: `${count(n)} ${view}in ${NAMES[tab]}`,
                   to: `/postings?q=${words}&tab=${tab}${view ? "&view=archived" : ""}` });
      }
    }
  }
  const sent = applications ? Object.values(applications.counts).reduce((a, b) => a + b, 0) + applications.filled.length : 0;
  if (sent > 0) out.push({ key: "applications", said: `${count(sent)} in Applications`, to: `/applications?q=${words}` });
  return out;
}

export function lookingWords(q: string): string {
  return `Looking for "${q.trim()}" in the other lists.`;
}

export function nowhereWords(q: string): string {
  return `Nothing matches "${q.trim()}" in the other lists either.`;
}

export function unreadWords(message: string): string {
  return `Not every list could be searched. ${message}`;
}
