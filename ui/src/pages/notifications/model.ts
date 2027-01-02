// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). The rules
// of a notification opened in place, with no React (issue 2075): which row of the list the address's `?at=<id>` names,
// since a group's id changes as its items are fixed; the list as it is drawn, the opened row kept in its place until the user
// closes it; the items in the order first drawn; which button is the main one; and what a button does when clicked: a
// page opens, a paid route asks first through the Ask, Add it again opens Add, a parked form's Answer opens its
// questions, Dismiss asks first, and any other route is sent where the user is. No kind of notification is named here: every
// word and every button is the API's (GET /api/notifications/:id, issue 2073).

import { type PaidAction, type PaidKind, paidRoute } from "../../kit/paid";
import type { components } from "../../api/schema";
import type { Notification } from "../../notifications/model";
import { addAddress, isPage, type RouteAction } from "../tonight/needs";

export type Opened = components["schemas"]["NotificationOpened"];
export type NoticeItem = components["schemas"]["NoticeItem"];
export type NoticeAction = Opened["actions"][number];

export const TECHNICAL = "Technical detail";
export const COPY = "Copy";
export const COPIED = "Copied.";
export const COPY_FAILED = "The browser wouldn't copy it. Select the text and copy it yourself.";
export const LINK_FIRST = "Paste the link first.";
export const LOOKING = "Looking now";
export const FINISHED = "It finished.";
export const DIDNT_FINISH = "It didn't finish. Activity says what happened.";
export const LEFT_LIST = "This one left the list";
export const TRY_AGAIN = "Try again";

// --------------------------------------------------------------- the row an address names

/** A group's id in two: what it is about and its items, "alarm:x:3-12"; null for an id that ends in no list of numbers. */
function groupOf(id: string): { readonly of: string; readonly items: ReadonlySet<string> } | null {
  const match = /^(.+):(\d+(?:-\d+)*)$/.exec(id);
  return match === null ? null : { of: match[1]!, items: new Set(match[2]!.split("-")) };
}

/** What an alarm that stands one at a time is about, "alarm:x" of "alarm:x:2026-12-28T16:00:00Z", whose time can move while
 * it stands, or be missing; null for any other id (issue 2146). */
function aloneOf(id: string): string | null {
  return /^(alarm:[a-z_]+)(?::\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)?$/.exec(id)?.[1] ?? null;
}

/** Whether two ids name one notification: the same id, a group that shares an item, since its id names its items and
 * changes as one is fixed or joins, or one alarm whose time moved. A job's id ends in how often it ran again, never a
 * group's items. */
export function same(a: string, b: string): boolean {
  if (a === b) return true;
  if (a.startsWith("job:") || b.startsWith("job:")) return false;
  if (aloneOf(a) !== null && aloneOf(a) === aloneOf(b)) return true;
  const one = groupOf(a), two = groupOf(b);
  return one !== null && two !== null && one.of === two.of && [...one.items].some((i) => two.items.has(i));
}

/** The id to ask for: the address's, whose items fixed since still show as done, unless something joined the group since. */
export function readId(at: string, listed: string): string {
  const one = groupOf(at), two = groupOf(listed);
  if (at === listed || one === null || two === null) return at;
  return [...two.items].every((i) => one.items.has(i)) ? at : listed;
}

/** The opened row as last listed, and its place, kept while it stays open: a notification, or an alarm of Tonight's Watch. */
export interface Kept<Row extends { readonly id: string } = Notification> {
  readonly at: string;
  readonly row: Row;
  readonly index: number;
}

/** The opened row as listed now, or as last listed. */
export function keep<Row extends { readonly id: string }>(at: string | null, listed: readonly Row[],
                                                          before: Kept<Row> | null): Kept<Row> | null {
  if (at === null) return null;
  const exact = listed.findIndex((n) => n.id === at);
  const index = exact >= 0 ? exact : listed.findIndex((n) => same(at, n.id));
  if (index >= 0) return { at, row: listed[index]!, index };
  return before?.at === at ? before : null;
}

/** The rows drawn: the list, with the opened row where it was when it has left the list since. */
export function drawn<Row extends { readonly id: string }>(listed: readonly Row[], kept: Kept<Row> | null): readonly Row[] {
  if (kept === null || listed.some((n) => n.id === kept.row.id)) return listed;
  return [...listed.slice(0, kept.index), { ...kept.row, read: true }, ...listed.slice(kept.index)];
}

/** The items in the order they were first drawn, a new one last, so one that is done stays where the user reads. */
export function inOrder(order: readonly string[], items: readonly NoticeItem[]): readonly NoticeItem[] {
  const at = (item: NoticeItem) => {
    const i = order.indexOf(item.key);
    return i < 0 ? order.length : i;
  };
  return [...items].sort((a, b) => at(a) - at(b));
}

/** Whether an item is worked on, so the opened notification is asked for again every 3 s. */
export function working(opened: Opened | undefined): boolean {
  return opened?.items.some((item) => item.state === "working") ?? false;
}

/** What the list's own row follows: each item's state, and whether the notification still stands. */
export function stateOf(opened: Opened | undefined): string | null {
  return opened === undefined ? null : [opened.if_nothing_said !== null, ...opened.items.map((i) => `${i.key}=${i.state}`)].join();
}

/** The site an outside link opens, "acme.com"; null for anything but a web address, which is never drawn as a link. */
export function siteOf(url: string | null): string | null {
  if (url === null || !URL.canParse(url)) return null;
  const { protocol, hostname } = new URL(url);
  return protocol === "https:" || protocol === "http:" ? hostname.replace(/^www\./, "") : null;
}

// --------------------------------------------------------------- the buttons

const FORM_PAGE = /^#\/page\/\d+\/form$/;

/** A notification's buttons, its main one first: the one that opens the form when there is one, else the API's first. */
export function mainFirst(actions: readonly NoticeAction[]): readonly NoticeAction[] {
  const form = actions.find((a) => isPage(a) && FORM_PAGE.test(a.page));
  return form === undefined ? actions : [form, ...actions.filter((a) => a !== form)];
}

/** The application the buttons' pages are of, for a parked form's questions; null when none is. */
export function applicationOf(actions: readonly NoticeAction[]): number | null {
  for (const a of actions) {
    const id = isPage(a) ? /^#\/page\/(\d+)\//.exec(a.page)?.[1] : undefined;
    if (id !== undefined) return Number(id);
  }
  return null;
}

export type Plan =
  | { readonly does: "open"; readonly page: string }
  | { readonly does: "add"; readonly url: string }
  | { readonly does: "questions"; readonly jobId: number }
  | { readonly does: "ask"; readonly paid: PaidAction; readonly kind: PaidKind | null; readonly values: Record<string, number>;
      readonly body: object }
  | { readonly does: "dismiss" }
  | { readonly does: "send" }
  | { readonly does: "unknown" };

/** An action's body as an object, {} when it has none. */
export function bodyOf(action: RouteAction): Record<string, unknown> {
  return action.body !== null && typeof action.body === "object" ? action.body as Record<string, unknown> : {};
}

/** What a button does when clicked. */
export function planOf(action: NoticeAction): Plan {
  if (isPage(action)) return { does: "open", page: action.page };
  const body = bodyOf(action);
  const parked = /^\/api\/jobs\/(\d+)\/answer$/.exec(action.path);
  if (parked !== null && typeof body.answers === "object" && body.answers !== null && Object.keys(body.answers).length > 0) {
    return { does: "questions", jobId: Number(parked[1]) };
  }
  if (action.paid) {
    if (addAddress(action) !== null && typeof body.url === "string") return { does: "add", url: body.url };
    const route = paidRoute(action.method, action.path);
    return route === null ? { does: "unknown" } : { does: "ask", ...route, kind: action.kind as PaidKind | null, body };
  }
  return /^\/api\/jobs\/\d+\/dismiss$/.test(action.path) ? { does: "dismiss" } : { does: "send" };
}

/** A box's button with what the user pasted in the key it fills, trimmed. */
export function filledIn(input: NonNullable<NoticeItem["input"]>, typed: string): RouteAction {
  return { ...input.action, body: { ...bodyOf(input.action), [input.field]: typed.trim() } } as RouteAction;
}
