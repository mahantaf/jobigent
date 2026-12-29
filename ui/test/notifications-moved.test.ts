// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md): an opened
// notification whose id moves while it stands (issue 2146): an alarm whose id carries a time stays the one opened, and a
// group that lost an item gives the focus back to its row's button. In jsdom on ui/sample/, no network.

import { afterEach, expect, it } from "vitest";
import { variantOf } from "../src/api/client";
import type { Notifications } from "../src/notifications/model";
import { type Opened, same } from "../src/pages/notifications/model";
import { FIXTURES, type Page, button, click, fixture, open } from "./harness";

const LIST = "/api/notifications";
const ONE = "/api/notifications/{notification_id}";
const reply = fixture<Notifications>(LIST);
const sampleOf = (id: string): Opened => (FIXTURES[ONE]![variantOf({ id })!] ?? FIXTURES[ONE]![""]) as Opened;
const at = (id: string) => `[data-note="${id}"]`;

let p: Page | null = null;
afterEach(() => {
  const was = p;
  p = null;
  was?.close();
});

it("an alarm that stands one at a time is the same one when its time moves or is missing", () => {
  const first = "alarm:connection_errors:2026-12-28T16:00:00Z";
  expect(same(first, "alarm:connection_errors:2026-12-28T16:05:00Z")).toBe(true);
  expect(same(first, "alarm:connection_errors")).toBe(true);
  expect(same(first, "alarm:daily_ceiling:2026-12-28T16:00:00Z")).toBe(false);
});

it("an address with the alarm's earlier time opens the row listed now, and nothing says it left", async () => {
  const listed = reply.notifications.find((n) => n.id.startsWith("alarm:connection_errors:"))!.id;
  p = await open(`/notifications?at=${encodeURIComponent("alarm:connection_errors:2026-01-02T03:04:05Z")}`,
                 (q) => q.answer("GET", ONE, sampleOf(listed)));
  await p.until(() => p!.$(`${at(listed)} [data-what]`));
  expect(p.all("[data-left]")).toEqual([]);
});

it("closing a group after one of its items is fixed leaves the focus on its row's button", async () => {
  const before = "alarm:needs_review:3-5-12-14-21", after = "alarm:needs_review:3-12-14-21";
  p = await open("/notifications", (q) => {
    q.answer("GET", ONE, sampleOf(before));
    q.answer("POST", "/api/notifications/read", { read: [before], unread: 3 });
    q.answer("POST", "/api/companies/5/drop", { company_id: 5, status: "dormant", dismissed: 0 });
  });
  await click(`${at(before)} [data-open]`);
  await p.until(() => p!.$(`${at(before)} [data-item="company:5"]`));
  p.answer("GET", LIST, { ...reply, notifications: reply.notifications.map((n) => (n.id === before ? { ...n, id: after } : n)) });
  await click(button("Never mind this company", p.$(`${at(before)} [data-item="company:5"]`)));
  await p.until(() => p!.all(at(after)).length === 1);
  const close = p.$(`${at(after)} [data-open]`);
  close.focus();
  await click(close);
  await p.until(() => p!.where() === "/notifications" && p!.all("[data-opened]").length === 0);
  expect(document.activeElement).toBe(p.$(`${at(after)} [data-open]`));
});
