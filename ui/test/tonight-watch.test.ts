// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Watch; docs/console/tonight.md; issue 2076), in
// jsdom on ui/sample/: each alarm in Notifications' words, its details asked only as it opens and marking it read, one
// open at a time, a group keeping its row as its items are fixed, one that is over staying until the user closes it, its
// buttons none of them the page's filled one, and a workspace opened from it going back to Tonight.

import { act } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { variantOf } from "../src/api/client";
import type { Opened } from "../src/pages/notifications/model";
import type { TonightRead } from "../src/pages/tonight/model";
import { FIXTURES, type Page, button, click, fixture, open } from "./harness";

const ONE = "/api/notifications/{notification_id}";
const READ = "/api/notifications/read";
const TONIGHT = "/api/tonight";
const cards = fixture<TonightRead>(TONIGHT, "cards");
const idOf = (kind: string) => cards.watch.find((a) => a.kind === kind)!.id;
const sampleOf = (id: string) => structuredClone(FIXTURES[ONE]![variantOf({ id })!]) as Opened;
const row = (kind: string) => `[data-alarm="${kind}"]`;

let p: Page | null = null;
afterEach(() => {
  p?.close();
  p = null;
});

async function tonight(setup: (q: Page) => void = () => {}): Promise<Page> {
  p = await open("/tonight", (q) => {
    q.answerFixture("GET", TONIGHT, "cards");
    q.answer("POST", READ, { read: [], unread: 0 });
    for (const a of cards.watch) q.answer("GET", `/api/notifications/${encodeURIComponent(a.id)}`, sampleOf(a.id));
    setup(q);
  });
  await p.until(() => p!.$("[data-alarm]"));
  return p;
}

/** The fold opened or closed as the browser does it: jsdom toggles a details on its summary's click. */
async function press(kind: string): Promise<void> {
  await click(`${row(kind)} summary`);
  await act(async () => { await new Promise((done) => setTimeout(done, 0)); });
}

/** Tonight asked for again, its watch as given. */
async function reads(page: Page, watch: TonightRead["watch"]): Promise<void> {
  page.answer("GET", TONIGHT, { ...cards, watch });
  const before = page.asked("GET", TONIGHT);
  act(() => { window.dispatchEvent(new Event("visibilitychange")); });      // the user's coming back asks at once
  await page.until(() => page.asked("GET", TONIGHT) > before, 7000);        // else the 5 s timer does
  await page.idle();
}

describe("Watch", () => {
  it("has a sample opened for every kind, and draws each in its notification's words, asking for none", async () => {
    const page = await tonight();
    expect(cards.watch.length).toBe(15);
    for (const a of cards.watch) {
      expect(sampleOf(a.id).id).toBe(a.id);
      expect(page.text(`${row(a.kind)} [data-alarm-title]`)).toBe(a.title_said);
      expect(page.text(`${row(a.kind)} [data-alarm-line]`)).toBe(a.body_said);
      expect(page.texts(`${row(a.kind)} summary .tag`)).toEqual(a.acts ? [] : ["Nothing to do"]);
    }
    expect(page.asked("GET", ONE)).toBe(0);
    expect(page.all("[data-section=watch] .btn").length).toBe(0);
  });

  it("opens one at a time, asked for as it opens and marked read once", async () => {
    const page = await tonight();
    await press("failed_jobs");
    await page.until(() => page.$(`${row("failed_jobs")} [data-what]`));
    expect(page.sent("POST", READ).map(([, , body]) => body)).toEqual([{ ids: [idOf("failed_jobs")] }]);
    await press("needs_review");
    await page.until(() => page.$(`${row("needs_review")} [data-what]`));
    expect(page.all("[data-section=watch] [data-opened]").length).toBe(1);
    expect(page.$(`${row("failed_jobs")} details`).hasAttribute("open")).toBe(false);
    const asked = page.requests.map(([, path]) => path).filter((path) => path.startsWith("/api/notifications/alarm"));
    expect(new Set(asked).size).toBe(2);                                    // the two the user opened, and no other
    await press("needs_review");
    expect(page.all("[data-section=watch] [data-opened]").length).toBe(0);
  });

  it("holds none of the page's filled button, and a setting's button opens Settings at it", async () => {
    const page = await tonight();
    for (const kind of ["poller_paused", "daily_ceiling"]) {
      await press(kind);
      await page.until(() => page.$(`${row(kind)} [data-act]`));
      expect(page.all("[data-section=watch] .btn.filled").length).toBe(0);
    }
    await click(button("Raise the limit"));
    await page.until(() => page.where() === "/settings?at=daily_cost_ceiling");
  });

  it("keeps a group's row open, and what is typed in it, when one of its companies is found", async () => {
    const page = await tonight();
    await press("needs_review");
    await page.until(() => page.$('[data-item="company:5"] input'));
    const box = page.$('[data-item="company:5"] input');
    const review = cards.watch.find((a) => a.kind === "needs_review")!;
    const fewer = { ...review, id: "alarm:needs_review:5-12-14-21", title_said: "4 companies couldn't be found" };
    await reads(page, cards.watch.map((a) => (a === review ? fewer : a)));
    expect(page.text(`${row("needs_review")} [data-alarm-title]`)).toBe("4 companies couldn't be found");
    expect(page.$('[data-item="company:5"] input')).toBe(box);
    const summary = page.$(`${row("needs_review")} summary`);
    await press("needs_review");
    expect(page.$(`${row("needs_review")} summary`)).toBe(summary);         // closed, the same row: focus stays on it
  });

  it("keeps one that is over until he closes it, then hands focus to the heading", async () => {
    const page = await tonight();
    await press("empty_board");
    await page.until(() => page.$(`${row("empty_board")} [data-what]`));
    await reads(page, []);
    expect(page.all("[data-alarm]").length).toBe(1);
    await press("empty_board");
    expect(page.text("[data-section=watch]")).toBe("WatchNothing to watch.");
    expect(document.activeElement?.id).toBe("tn-h-watch");
  });

  it("goes back to Tonight from a workspace opened here", async () => {
    const id = idOf("failed_jobs");
    const said = { ...sampleOf(id), actions: [{ label: "See the page", page: "#/page/302/history" }] };
    const page = await tonight((q) => {
      q.answer("GET", `/api/notifications/${encodeURIComponent(id)}`, said);
      q.answer("GET", "/api/applications/{application_id}/resume", { detail: "No page." }, 404);
    });
    await press("failed_jobs");
    await page.until(() => page.$('[data-act="See the page"]'));
    await click('[data-act="See the page"]');
    await page.until(() => page.where() === "/page/302/history");
    expect(page.router!.state.location.state).toEqual({ from: "/tonight" });
  });
});
