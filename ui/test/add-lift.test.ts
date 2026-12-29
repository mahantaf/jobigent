// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md), in jsdom on the page harness:
// Move to front on a match shows the reply's own line, which names the batch its triage waits for.

import { afterEach, expect, it } from "vitest";
import { type Page, button, click, fill, open } from "./harness";

let p: Page | null = null;
afterEach(() => {
  p?.close();
  p = null;
  window.localStorage.clear();
});

it("says the batch a lifted triage waits for, from the reply", async () => {
  const page = p = await open("/tonight?add=posting", () => {}, "[data-k=add] .dlg-head");
  page.answerFixture("POST", "/api/ingest", "duplicate");
  await fill("[data-pane=posting] textarea", "Build and run the services behind our product. ".repeat(8));
  const fields = () => [...document.querySelectorAll<HTMLInputElement>("[data-fields] input")];
  await page.until(() => fields().length === 3);
  await fill(fields()[0]!, "Northwind Labs");
  await fill(fields()[1]!, "Software Engineer, Platform");
  await click("[data-k=add] [data-go]");
  await page.until(() => document.querySelector("[data-match='38']") !== null);
  const said = "Already being triaged: it waits for the next batch.";
  page.answer("POST", "/api/postings/{posting_id}/lift", { job_id: 92, pending: "waiting", pending_said: said });
  await click(button("Move to front", page.$("[data-match='38']")));
  await page.until(() => document.querySelector("[data-add-waiting]") !== null);
  expect(document.querySelector("[data-add-waiting]")!.textContent).toContain(said);
});
