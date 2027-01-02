// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md): the
// notifications' model (issue 477): the one read's refresh, the sample, the bell's name and count, a time in the user's clock,
// the address a link opens, a read drawn before the server answers, and a count that went up. Issue 1084 took the tabs
// away with every kind but Needs you.

import { describe, expect, it } from "vitest";
import { QUERIES, queryOptions } from "../src/api/queries";
import {
  MENU_SIZE, arrived, bellLabel, countWords, markedRead, newWords, placeOf, timeWords, type Notifications,
} from "../src/notifications/model";
import sample from "../sample/notifications.json";

const reply = sample as Notifications;

describe("the notifications' read", () => {
  it("is asked every 30 s while the tab is visible, on open, on focus and after an action, never planned", () => {
    expect(QUERIES.notifications).toMatchObject({ path: "/api/notifications", everyMs: 30_000, while: "always",
                                                  whileVisible: true, waitForLast: true, onOpen: true,
                                                  onFocus: "always", afterAction: true });
    expect("planned" in QUERIES.notifications).toBe(false);
    const options = queryOptions("notifications");
    expect(options.refetchInterval).toBe(30_000);
    expect(options.refetchIntervalInBackground).toBe(false);
    expect(options.refetchOnWindowFocus).toBe("always");
  });
});

describe("the sample", () => {
  it("holds more than the menu's six, newest first, only what needs him, some unread", () => {
    expect(reply.notifications.length).toBeGreaterThan(MENU_SIZE);
    const at = reply.notifications.map((n) => n.at);
    expect([...at].sort().reverse()).toEqual(at);
    expect(new Set(reply.notifications.map((n) => n.kind))).toEqual(new Set(["needs_you"]));
    expect(reply.unread).toBe(reply.notifications.filter((n) => !n.read).length);
    expect(reply.total).toBe(reply.notifications.length);
  });
});

describe("the bell", () => {
  it("is named with its count and shows none at 0", () => {
    expect(bellLabel(undefined)).toBe("Notifications");
    expect(bellLabel(0)).toBe("Notifications");
    expect(bellLabel(3)).toBe("Notifications, 3 new");
    expect(countWords(0)).toBeNull();
    expect(countWords(7)).toBe("7");
    expect(countWords(140)).toBe("99+");
    expect(newWords(2)).toBe("2 new");
    expect(newWords(0)).toBeNull();
  });

  it("flashes only when the count went up since the one drawn", () => {
    expect(arrived(undefined, 3)).toBe(false);
    expect(arrived(3, 4)).toBe(true);
    expect(arrived(4, 3)).toBe(false);
    expect(arrived(3, 3)).toBe(false);
  });
});

describe("a read", () => {
  it("marks the ids named, or every one, and lowers the count to match", () => {
    const one = markedRead(reply, [reply.notifications.find((n) => !n.read)!.id]);
    expect(one.unread).toBe(reply.unread - 1);
    expect(one.notifications.filter((n) => !n.read).length).toBe(reply.unread - 1);
    const all = markedRead(reply, "all");
    expect(all.unread).toBe(0);
    expect(all.notifications.every((n) => n.read)).toBe(true);
    expect(markedRead(all, "all")).toBe(all);                     // nothing to mark: the same reply
    const read = reply.notifications.find((n) => n.read)!.id;
    expect(markedRead(reply, [read])).toBe(reply);
  });

  it("opens its link's place, and Tonight for one that isn't Proof's", () => {
    expect(placeOf("#/page/12/review")).toBe("/page/12/review");
    expect(placeOf("#/postings")).toBe("/postings");
    expect(placeOf("/activity")).toBe("/activity");
    expect(placeOf("https://example.com")).toBe("/tonight");
  });
});

describe("a time", () => {
  it("is the clock today, Yesterday, the weekday within a week, else the date", () => {
    const now = new Date(2026, 10, 24, 15, 0);
    expect(timeWords(new Date(2026, 10, 24, 9, 42).toISOString(), now)).toBe("9:42 AM");
    expect(timeWords(new Date(2026, 10, 23, 21, 5).toISOString(), now)).toBe("Yesterday, 9:05 PM");
    expect(timeWords(new Date(2026, 10, 20, 8, 0).toISOString(), now)).toBe("Fri, 8:00 AM");
    expect(timeWords(new Date(2026, 10, 2, 8, 0).toISOString(), now)).toBe("Nov 2");
    expect(timeWords("not a time", now)).toBe("not a time");
  });
});
