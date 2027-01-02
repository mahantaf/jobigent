// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md; issue 2261),
// in jsdom on the page harness: what the row menu and the keys do on the whole page, past the rows alone
// (tonight-467.test.ts): a job the user asked to stop says Stopping in its row's menu, See the form opens the Form tab, Enter
// opens a row's posting over Tonight, and E on a card asks Dismiss's question.

import { act } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { handleKey } from "../src/frame/keys";
import { type Page, button, click, open } from "./harness";

const MENU = "[role=menu]:not(.out)";

let p: Page | null = null;
const frame = (e: KeyboardEvent) => { if (handleKey(e, () => {})) e.preventDefault(); };   // the frame's own listener
afterEach(() => {
  document.removeEventListener("keydown", frame);
  p?.close();
  p = null;
});

async function tonight(): Promise<Page> {
  p = await open("/tonight", (q) => q.answerFixture("GET", "/api/tonight", "actions"));
  document.addEventListener("keydown", frame);
  await p.until(() => p!.$("[data-k=row-1209]"));
  return p;
}

async function menu(page: Page, id: number): Promise<void> {
  await click(`[data-k=row-${id}] [data-k=row-menu]`);
  await page.until(() => page.$(MENU));
}

async function press(el: HTMLElement, key: string): Promise<void> {
  await act(async () => {
    el.focus();
    el.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
  });
}

describe("Tonight's rows on the page", () => {
  it("a running job he cancelled says Stopping in its row's menu", async () => {
    const page = await tonight();
    page.answer("POST", "/api/jobs/{job_id}/cancel", { id: 4812, state: "running" });
    await menu(page, 1207);
    await click(`${MENU} [data-item=cancel]`);
    await click(button("Cancel job", page.$("[data-k=cancel]")));
    await page.until(() => page.all("[data-k=cancel]").length === 0);
    expect(page.sent("POST", "/api/jobs/4812/cancel").length).toBe(1);
    await menu(page, 1207);
    expect(page.texts(`${MENU} [role=menuitem]`).at(-1)).toBe("Stopping");
  });

  it("See the form opens the workspace's Form tab", async () => {
    const page = await tonight();
    page.answer("GET", "/api/applications/{application_id}/resume", { detail: "No page." }, 404);   // the PDF
    await menu(page, 1209);
    await click(`${MENU} [data-item=form]`);
    await page.until(() => page.where() === "/page/309/form");
    await page.idle();
  });

  it("Enter on a row opens its posting over Tonight", async () => {
    const page = await tonight();
    await press(page.$("[data-k=row-1202]"), "Enter");
    await page.until(() => page.where() === "/tonight/posting/1202");
    await page.idle();
  });

  it("E on a card asks Dismiss's question and sends nothing", async () => {
    const page = await tonight();
    await click("[data-section=needs] [data-needs-toggle]");
    const card = page.all(".tn-card[data-nav]").find((c) => [...c.querySelectorAll(".btn")].some((b) => b.textContent!.trim() === "Dismiss"))!;
    await press(card, "e");
    await page.until(() => page.$("[data-k=dismiss]"));
    expect(page.sent()).toEqual([]);
  });
});
