// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). The
// notifications' words and arithmetic, with no React (the plan's §4.14, issue 477): the one kind, what needs the user (issue
// 1084), and its glyph, the bell's name, the six the menu holds, the page's size and what
// Show more asks for, a time in the user's own clock, the address that opens a notification, and a read marked in a reply before
// the server says so. Every title and detail is the API's own (GET /api/notifications, issue 456); nothing here writes
// a sentence about a notification.

import type { components } from "../api/schema";
import type { IconName } from "../frame/icons";
import { daysAgo, localTime, parseTime } from "../kit/time";

export type Notification = components["schemas"]["Notification"];
export type Notifications = components["schemas"]["Notifications"];
export type Kind = Notification["kind"];

/** The menu holds the six newest. */
export const MENU_SIZE = 6;
/** A mouse resting on the bell shows the three newest (issue 1085). */
export const PEEK_SIZE = 3;
/** One read lists this many, the bell's and the page's first; Show more asks for this many more (issue 1084). */
export const PAGE_SIZE = 20;
/** The most one read lists (GET /api/notifications' `limit`). */
export const MOST = 200;

export const GLYPH: Readonly<Record<Kind, IconName>> = { needs_you: "hand" };

/** The `limit` that lists `pages` pages, never past what the route allows. */
export function limitOf(pages: number): number {
  return Math.min(MOST, Math.max(1, pages) * PAGE_SIZE);
}

/** Whether the reply holds fewer than there are, and another page can still be asked for. */
export function hasMore(reply: Notifications): boolean {
  return reply.notifications.length < reply.total && reply.notifications.length < MOST;
}

/** "Showing 20 of 34.", under the list. */
export function shownWords(reply: Notifications): string {
  return `Showing ${reply.notifications.length} of ${reply.total}.`;
}

export const HEADING = "Notifications";
export const LEDE = "What needs you: a form waiting for Submit, a job parked for your answer, an alarm. Newest first, kept "
  + "for 30 days. What finished, failed or ran overnight is on Activity.";
export const SEE_ALL = "See all notifications";
export const SHOW_MORE = "Show more";
export const MARK_ALL = "Mark all as read";
export const MARKED_ALL = "All marked as read.";
export const NOTHING_UNREAD = "Nothing is unread.";
export const MENU_EMPTY = "Nothing needs you. What waits for your answer shows here.";
export const EMPTY_HEAD = "Nothing here";
export const EMPTY_LINE = "Nothing needs you in the last 30 days. What waits for your answer shows here.";
export const ACTIVITY_LINK = "See what finished on Activity";
export const NEW = "New";
export const OPEN = "Open";
export const CLOSE = "Close";
export const NOTHING_TO_DO = "Nothing to do";
export const KEY_WORDS = "Notifications: the newest, from the bell";

/** The bell's name, read out: "Notifications", or "Notifications, 3 new". */
export function bellLabel(unread: number | undefined): string {
  return unread ? `${HEADING}, ${unread} new` : HEADING;
}

/** The count the bell shows: none at 0, 99+ past 99. */
export function countWords(unread: number | undefined): string | null {
  if (!unread) return null;
  return unread > 99 ? "99+" : String(unread);
}

/** "3 new", the menu's pill, or null with none unread. */
export function newWords(unread: number | undefined): string | null {
  return unread ? `${unread} new` : null;
}

/** When it happened, in the user's clock: the time today, "Yesterday, 9:40 PM", the weekday within a week, else the date. */
export function timeWords(at: string, now: Date = new Date()): string {
  const when = parseTime(at);
  if (when === null) return at;
  const clock = localTime(when, { hour: "numeric", minute: "2-digit" }) ?? "";
  const days = daysAgo(when, now);
  if (days <= 0) return clock;
  if (days === 1) return `Yesterday, ${clock}`;
  if (days < 7) return `${localTime(when, { weekday: "short" })}, ${clock}`;
  return localTime(when, { month: "short", day: "numeric" }) ?? "";
}

/** The whole time, for a title: "Nov 24, 2026, 9:42 PM". */
export function fullTime(at: string): string {
  return localTime(at, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }) ?? at;
}

/** The Notifications page, and the address that opens one in place on it (issue 2075), as the API writes it for Search. */
export const PAGE = "/notifications";
export function noteAddress(id: string): string {
  return `${PAGE}?at=${encodeURIComponent(id).replace(/%3A/g, ":")}`;
}

/** The router's address of a link the API gives: "#/page/12/review" is "/page/12/review"; one that isn't a hash address
 * of Proof's opens Tonight. */
export function placeOf(link: string): string {
  if (link.startsWith("#/")) return link.slice(1);
  if (link.startsWith("/")) return link;
  return "/tonight";
}

/** A reply with these ids read, or every one with `all`, its count lowered to match: drawn at once, before the
 * server's answer, which the read after it then confirms. */
export function markedRead(reply: Notifications, ids: readonly string[] | "all"): Notifications {
  const marking = (n: Notification) => !n.read && (ids === "all" || ids.includes(n.id));
  const marked = reply.notifications.filter(marking);
  if (marked.length === 0 && (ids !== "all" || reply.unread === 0)) return reply;
  return {
    ...reply,
    notifications: reply.notifications.map((n) => (marking(n) ? { ...n, read: true } : n)),
    unread: ids === "all" ? 0 : Math.max(0, reply.unread - marked.filter((n) => n.acts).length),   // one with nothing to do never counted (issue 2073)
  };
}

/** Whether the count went up since the one drawn before: a new one arrived, so the count flashes once. */
export function arrived(before: number | undefined, now: number | undefined): boolean {
  return before !== undefined && now !== undefined && now > before;
}
