// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md): issue
// 1084. The notifications a page at a time: the limit each read asks for, whether there are more, how many show of how
// many, and a read marked across every page held.

import { describe, expect, it } from "vitest";
import { queryOptions } from "../src/api/queries";
import {
  MOST, PAGE_SIZE, hasMore, limitOf, markedRead, type Notifications, shownWords,
} from "../src/notifications/model";
import sample from "../sample/notifications.json";

const reply = sample as Notifications;

describe("the first page", () => {
  it("is asked with limit PAGE_SIZE, on the key every page shares", () => {
    const first = queryOptions("notifications", { query: { limit: limitOf(1) } });
    expect(first.queryKey).toEqual(["notifications", { limit: PAGE_SIZE }]);
    expect(first.queryKey[0]).toBe("notifications");
  });
});

describe("a page of notifications", () => {
  it("asks for PAGE_SIZE a page, never past the route's most", () => {
    expect([limitOf(1), limitOf(2), limitOf(0)]).toEqual([PAGE_SIZE, 2 * PAGE_SIZE, PAGE_SIZE]);
    expect(limitOf(1000)).toBe(MOST);
  });

  it("has more while it holds fewer than the total, and says how many show of how many", () => {
    const page = { ...reply, total: 34 };
    expect(hasMore(page)).toBe(true);
    expect(shownWords(page)).toBe(`Showing ${reply.notifications.length} of 34.`);
    expect(hasMore(reply)).toBe(false);
  });

  it("marks every one read past the page too, and keeps the total", () => {
    const page = { ...reply, total: 40, unread: 12 };
    const all = markedRead(page, "all");
    expect([all.total, all.unread]).toEqual([40, 0]);
    const one = markedRead(page, [reply.notifications.find((n) => !n.read)!.id]);
    expect([one.total, one.unread]).toEqual([40, 11]);
    const quiet = { ...reply, notifications: reply.notifications.map((n) => ({ ...n, read: true })), total: 40, unread: 3 };
    expect(markedRead(quiet, "all").unread).toBe(0);          // the unread are past this page: all still clears them
  });
});
