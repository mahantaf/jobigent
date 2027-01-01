// Implements docs/architecture.md §6 (Proof, the new interface: Applications, The workspace, The posting drawer; issue
// 2516), in jsdom on the page harness (ui/test/harness.ts): a job sent with no page of Jobigent's reads "Sent outside
// Jobigent" wherever its resume, answers and cost would be, and the Outcome dialog opens on the day on record, since
// saving another day corrects it.

import { afterEach, describe, expect, it } from "vitest";
import { type AppRow, dateValue } from "../src/pages/applications/model";
import { type Page, click, fill, open } from "./harness";

const WORDS = "Sent outside Jobigent";
const LIST = "/api/applications/page";
const READY = "#view [data-page] [data-section=sent]";
const [OUTSIDE, SCREEN] = [5, 4] as const;

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

async function list(): Promise<Page> {
  p = await open("/applications", (pg) => pg.answerFixture("GET", LIST, "outside"), READY);
  return p;
}

describe("a job sent with no page of Jobigent's", () => {
  it("says so on its row in Applications and in its detail, where the version and the sent page would be", async () => {
    const page = await list();
    const company = page.text(`[data-section=sent] tr[data-key='${OUTSIDE}'] td.first`);
    expect(company).toContain(WORDS);
    expect(company).not.toContain("Version");
    expect(page.text(`[data-section=sent] tr[data-key='${SCREEN}'] td.first`)).not.toContain(WORDS);
    await click(`[data-section=sent] tr[data-key='${OUTSIDE}'] td.first`);
    await page.until(() => document.querySelector(`.drawer [data-detail='${OUTSIDE}']`) !== null);
    expect(page.text(".drawer [data-links] [data-outside]")).toBe(WORDS);
    expect(document.querySelector(".drawer [data-link=page]")).toBeNull();
    expect(page.$(".drawer").textContent).not.toContain("Version B");
  });

  it("says so on each tab of its workspace but Posting", async () => {
    const page = p = await open("/page/302/review", (pg) => {
      pg.answerFixture("GET", "/api/applications/{application_id}", "outside");
      pg.answer("GET", "/api/applications/{application_id}/resume", { detail: WORDS }, 404);
    }, "[data-workspace][data-settled]");
    for (const tab of ["review", "form", "history", "page"]) {
      await page.go(`/page/302/${tab}`);
      await page.until(() => document.querySelector("[data-workspace][data-settled] [data-outside]") !== null);
      expect(page.text("[data-outside]"), tab).toBe(WORDS);
      expect(document.querySelector("[data-no-page]"), tab).toBeNull();
    }
    await page.go("/page/302/posting");
    await page.until(() => document.querySelector("[data-tab-body=posting]") !== null);
    expect(document.querySelector("[data-tab-body=posting] [data-outside]")).toBeNull();
  });

  it("says so in its posting's drawer", async () => {
    const page = p = await open("/postings/1401", (pg) => {
      pg.answerFixture("GET", "/api/postings/{posting_id}", "outside");
    }, ".drawer [data-outside]");
    expect(page.text(".drawer [data-outside]")).toBe(WORDS);
  });
});

describe("the Outcome dialog", () => {
  it("opens on the day on record, moves to today for another outcome, and says what the API says it did", async () => {
    const page = await list();
    await click(`[data-section=sent] tr[data-key='${SCREEN}'] [data-outcome-row]`);
    await page.until(() => document.querySelector("[data-k=outcome] select") !== null);
    const day = () => page.$("[data-k=outcome]").querySelector<HTMLInputElement>("input")!.value;
    const recorded = dateValue("2026-11-19T20:00:00Z");
    expect(day()).toBe(recorded);
    const pick = page.$("[data-k=outcome]").querySelector("select")!;
    await fill(pick, "onsite");
    expect(day()).not.toBe(recorded);
    await fill(pick, "screen");
    expect(day()).toBe(recorded);
    const row = (page.reply("GET", LIST)![1] as { sent: AppRow[] }).sent.find((r) => r.id === SCREEN)!;
    page.answer("PATCH", `/api/applications/${SCREEN}`, { ...row, changed: false, said: "No change." });
    await click("[data-k=outcome] [data-go]");
    await page.until(() => [...document.querySelectorAll(".toast")].some((t) => t.textContent!.includes("No change")));
  });
});
