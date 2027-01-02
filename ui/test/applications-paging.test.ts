// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md; issue
// 1817), in jsdom: Applications read a page at a time. The places a page's rows keep; typing asked once the user pauses; the
// last page on screen until the next arrives, and when it fails; a corrected row keeping its place though the API moved
// it to another page; a detail open after its row left the page; and `?open=` of a row on another page.

import { act } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { type AppRow, keepPlaces, redrawn } from "../src/pages/applications/model";
import { PAGE, paged } from "./applications-page";
import { type Page, click, fill, fixture, hold, open } from "./harness";

const LONG = fixture<AppRow[]>("/api/applications", "long");
const NEWEST = paged(LONG)(new URLSearchParams("size=50")).sent;
const READY = "#view [data-page] [data-section=sent]";
const SENT = "[data-section=sent] tbody tr";

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

async function opened(address = "/applications", rows = LONG): Promise<Page> {
  p = await open(address, (pg) => pg.answer("GET", PAGE, paged(rows)), READY);
  return p;
}
const keys = (page: Page) => page.all(SENT).map((r) => Number(r.dataset.key));
const range = (page: Page) => page.text("[data-section=sent] [data-range]");
const swapped = (row: AppRow) => LONG.map((r) => (r.id === row.id ? row : r));

describe("the places a page's rows keep", () => {
  const none = () => false;
  it("keep a drawn row's place, a new one after the row it follows, a gone one left out", () => {
    expect(keepPlaces([5, 4, 3], [4, 5, 3], none, 1)).toEqual([5, 4, 3]);        // a corrected sent date moves nothing
    expect(keepPlaces([5, 4, 3], [7, 5, 4, 3], none, 1)).toEqual([7, 5, 4, 3]);
    expect(keepPlaces([5, 4, 3], [4, 3, 2], none, 1)).toEqual([4, 3, 2]);
  });

  it("keep a row an action moved off the page, the row that came in for it waiting", () => {
    const five = (id: number) => id === 5;
    expect(keepPlaces([6, 5, 4], [6, 4, 3], five, 1)).toEqual([6, 5, 4]);
    expect(keepPlaces([6, 5, 4], [7, 6, 4], five, 2)).toEqual([6, 5, 4]);          // it came from the page before
    expect(keepPlaces([5], [6], five, 2)).toEqual([5]);                               // a last page of one row
    expect(keepPlaces([6, 5, 4], [7, 6, 4], five, 1)).toEqual([7, 6, 5]);          // on page 1 it was just sent
  });

  it("drop the farther of two rows come in from the page before, after an edit and then a new send", () => {
    // 30 sent, 25 a page: row 28 moved to place 10, then one recorded as sent, so page 2 holds one row more
    const moved = (id: number) => id === 28;
    const edited = keepPlaces([26, 27, 28, 29, 30], [25, 26, 27, 29, 30], moved, 2);
    expect(edited).toEqual([26, 27, 28, 29, 30]);
    expect(keepPlaces(edited, [24, 25, 26, 27, 29, 30], moved, 2)).toEqual([25, 26, 27, 28, 29, 30]);
  });

  it("drop the farther of two rows come in from the page after, after an edit and then a row gone", () => {
    // 25 a page: row 28 moved to page 3, then row 30 given an outcome the pressed chip leaves out
    const from = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
    const moved = (id: number) => id === 28;
    const edited = keepPlaces(from(26, 50), [26, 27, 29, ...from(30, 51)], moved, 2);
    expect(edited).toEqual(from(26, 50));
    expect(keepPlaces(edited, [26, 27, 29, ...from(31, 52)], moved, 2)).toEqual([...from(26, 29), ...from(31, 51)]);
  });

  it("redraw a row wherever the page holds it, a filled one just sent leaving Filled", () => {
    const page = paged(fixture<AppRow[]>("/api/applications"))(new URLSearchParams("open=5"));
    const five = { ...page.opened!, outcome: "offer" } as AppRow;
    const now = redrawn(page, five);
    expect([now.sent[0], now.opened]).toEqual([five, five]);
    const sent = { ...page.filled[0]!, submitted_at: "2026-11-24T20:00:00Z" };
    expect(redrawn(page, sent).filled.map((r) => r.id)).toEqual([6]);
    expect(redrawn(page, { ...five, id: 999 })).toBe(page);
  });
});

describe("a search that failed, asked again", () => {
  const FAILED = "[data-results-error]";
  const down = (page: Page) => page.answer("GET", PAGE, { detail: "Internal Server Error" }, 500);
  /** Try again pressed, its reply held back: the message stays, and no row stands under words it doesn't answer. */
  async function heldRetry(page: Page): Promise<() => void> {
    const said = page.text(FAILED);
    const asked = page.asked("GET", PAGE);
    const release = hold("GET", PAGE);
    await click(`${FAILED} button`);
    await page.until(() => page.asked("GET", PAGE) === asked + 1);
    expect(page.all(FAILED).map((e) => e.textContent)).toEqual([said]);
    expect(page.all(SENT)).toHaveLength(0);
    return release;
  }

  it("keeps its message until the reply lands, words and a chip alike", async () => {
    const page = await opened();
    down(page);
    await fill("[data-find]", NEWEST[30]!.company!);
    await page.until(() => page.all(FAILED).length === 1);
    let release = await heldRetry(page);
    release();                                                                      // it fails again
    await page.idle();
    expect(page.all(FAILED)).toHaveLength(1);
    page.answer("GET", PAGE, paged(LONG));
    release = await heldRetry(page);
    release();
    await page.until(() => keys(page).includes(NEWEST[30]!.id));
    expect(page.all(FAILED)).toHaveLength(0);

    await click("[data-clear]");
    await page.until(() => range(page) === "Rows 1 to 25 of 50");
    down(page);
    await click("[data-section=sent] .chip");
    await page.until(() => page.all(FAILED).length === 1);
    page.answer("GET", PAGE, paged(LONG));
    release = await heldRetry(page);
    release();
    await page.until(() => page.all(SENT).length > 0);
    expect(page.all(FAILED)).toHaveLength(0);
  });

  it("keeps it on a page opened with words, nothing read yet", async () => {
    p = await open("/applications?q=a", down);
    const release = await heldRetry(p);
    p.answer("GET", PAGE, paged(LONG));
    release();
    await p.idle();
  });
});

describe("a page at a time", () => {
  it("asks once he pauses typing, the page on screen staying until the next arrives", async () => {
    const page = await opened();
    const release = hold("GET", PAGE);
    const word = NEWEST[30]!.company!;
    for (let n = 1; n <= word.length; n += 1) await fill("[data-find]", word.slice(0, n));
    expect(page.asked("GET", PAGE)).toBe(1);
    await page.until(() => page.asked("GET", PAGE) === 2);
    expect(new URLSearchParams(page.requests.at(-1)![1].split("?")[1]).get("q")).toBe(word);
    expect(range(page)).toBe("Rows 1 to 25 of 50");                                    // still the last page
    release();
    await page.until(() => range(page) !== "Rows 1 to 25 of 50");
    expect(keys(page)).toContain(NEWEST[30]!.id);
    expect(page.text(".ap-lede")).toMatch(/^50 sent\./);
  });

  it("a page that fails leaves the last one, says so, and Try again asks again", async () => {
    const page = await opened();
    page.answer("GET", PAGE, { detail: "Internal Server Error" }, 500);
    await click("[data-section=sent] [data-next]");
    await page.until(() => document.querySelector("[data-refresh-error]") !== null);
    expect(range(page)).toBe("Rows 1 to 25 of 50");
    page.answer("GET", PAGE, paged(LONG));
    await click("[data-refresh-error] button");
    await page.until(() => range(page) === "Rows 26 to 50 of 50");
    expect(keys(page)).toEqual(NEWEST.slice(25).map((r) => r.id));
    expect(document.querySelector("[data-refresh-error]")).toBeNull();
  });

  it("a row whose new sent date is on another page keeps its place, its detail open, until the view changes", async () => {
    const page = await opened();
    const before = keys(page);
    const row = NEWEST[2]!;
    await click(`${SENT}[data-key='${row.id}'] td.first`);
    await page.until(() => document.querySelector(`.drawer [data-detail='${row.id}']`) !== null);
    const late = { ...row, submitted_at: "2020-01-01T12:00:00Z", submit_mode: "manual", morning_call: "as_is" } as AppRow;
    page.answer("PUT", `/api/applications/${row.id}/call`, late);
    page.answer("GET", PAGE, paged(swapped(late)));
    await click(page.all(".drawer [data-block=call] .chip").find((c) => c.textContent === "As is")!);
    await page.until(() => page.text(".drawer [data-sent-line]").includes("2020"));
    await page.idle();
    expect(keys(page)).toEqual(before);
    expect(range(page)).toBe("Rows 1 to 25 of 50");
    await click(".drawer .drawer-close, .drawer [data-close], .drawer button[aria-label=Close]");
    await page.until(() => document.querySelector(".drawer") === null);
    await click("[data-section=sent] [data-next]");
    await page.until(() => keys(page).at(-1) === row.id);
    await click("[data-section=sent] [data-prev]");
    await page.until(() => range(page) === "Rows 1 to 25 of 50" && !keys(page).includes(row.id));
    expect(keys(page)).toEqual([...before.filter((id) => id !== row.id), NEWEST[25]!.id]);
  });

  it("a row moved off a last page that isn't full keeps its place, the page's rows and its count line as they were", async () => {
    const rows = NEWEST.slice(0, 30);
    const page = await opened("/applications", rows);
    await click("[data-section=sent] [data-next]");
    await page.until(() => range(page) === "Rows 26 to 30 of 30");
    const before = keys(page);
    const row = rows[27]!;
    await click(`${SENT}[data-key='${row.id}'] td.first`);
    await page.until(() => document.querySelector(`.drawer [data-detail='${row.id}']`) !== null);
    const early = { ...row, submitted_at: "2030-01-01T12:00:00Z", submit_mode: "manual", morning_call: "as_is" } as AppRow;
    page.answer("PUT", `/api/applications/${row.id}/call`, early);
    page.answer("GET", PAGE, paged(rows.map((r) => (r.id === row.id ? early : r))));      // now first on page 1
    await click(page.all(".drawer [data-block=call] .chip").find((c) => c.textContent === "As is")!);
    await page.until(() => page.text(".drawer [data-sent-line]").includes("2030"));
    await page.idle();
    expect(keys(page)).toEqual(before);
    expect(range(page)).toBe("Rows 26 to 30 of 30");
  });

  it("a detail stays open when its row leaves the page, read with it from then on", async () => {
    const page = await opened();
    const row = NEWEST[0]!;
    await click(`${SENT}[data-key='${row.id}'] td.first`);
    await page.until(() => document.querySelector(`.drawer [data-detail='${row.id}']`) !== null);
    const other = page.all("[data-section=sent] .chip").find((c) => !c.textContent!.toLowerCase().startsWith(row.outcome))!;
    await click(other);
    await page.until(() => !keys(page).includes(row.id));
    await page.until(() => page.requests.at(-1)![1].endsWith(`&open=${row.id}`));
    await page.idle();
    expect(document.querySelectorAll(`.drawer [data-detail='${row.id}']`)).toHaveLength(1);
  });

  it("opens ?open= of a row on another page, over the first page, in one read", async () => {
    const far = NEWEST[40]!;
    const page = await opened(`/applications?open=${far.id}`);
    await page.until(() => document.querySelector(`.drawer [data-detail='${far.id}']`) !== null);
    expect(keys(page)).toEqual(NEWEST.slice(0, 25).map((r) => r.id));
    expect(page.asked("GET", PAGE)).toBe(1);
    await act(async () => { await page.router!.navigate("/applications?q=zzqx"); });
    await page.until(() => document.querySelector("[data-section=sent] .tbl-empty") !== null);
    expect(page.text("[data-section=sent] .tbl-empty")).toBe('No sent application matches "zzqx".');
    expect(page.all("[data-elsewhere], [data-found-in]").map((e) => e.hasAttribute("data-found-in"))).toEqual([true]);
    await act(async () => { await page.router!.navigate("/applications?q=Northwind"); });     // filled, never sent
    await page.until(() => document.querySelector("[data-elsewhere] a") !== null);
    expect(document.querySelector("[data-elsewhere] a")!.getAttribute("href")).toBe("/postings?q=Northwind");
    expect(page.all("[data-found-in]")).toHaveLength(0);
  });
});
