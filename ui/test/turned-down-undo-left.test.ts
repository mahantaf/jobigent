// Implements docs/architecture.md §6 (Proof, the new interface: Applications; issue 2566), in jsdom on the page harness:
// a bulk mark's toast says when its Undo covers fewer rows than were marked, and by how many.

import { afterEach, describe, expect, it } from "vitest";
import type { AppRow } from "../src/pages/applications/model";
import { PAGE, paged } from "./applications-page";
import { type Page, click, fixture, open } from "./harness";

const READY = "#view [data-page] [data-section=sent]";
const [LARKSPUR, QUILLON] = [5, 2] as const;                             // Quillon is a screen with no day on record
const AT = "2026-12-08T20:00:00Z";

let p: Page;
afterEach(() => p.close());

const turned = (row: AppRow): AppRow => ({
  ...row, outcome: "turned_down", outcome_since: AT, outcome_undated: false,
  outcome_history: [{ outcome: "turned_down", changed_at: AT, created_at: AT, note: null, logged_by: "console" }, ...row.outcome_history],
});

describe("the toast after the ticked rows are marked", () => {
  it("says how many Undo leaves turned down when it can't put them all back", async () => {
    let rows = fixture<AppRow[]>("/api/applications");
    p = await open("/applications", (page) => {
      page.answer("GET", PAGE, (q: URLSearchParams) => paged(rows)(q));
      for (const id of [LARKSPUR, QUILLON]) {
        page.answer("PATCH", `/api/applications/${id}`, () => {
          rows = rows.map((r) => (r.id === id ? turned(r) : r));
          return { ...rows.find((r) => r.id === id)!, changed: true, said: "Recorded: turned down on Dec 8, 2026." };
        });
      }
    }, READY);
    for (const id of [LARKSPUR, QUILLON]) await click(`[data-section=sent] tr[data-key='${id}'] input[type=checkbox]`);
    await click("[data-mark-all]");
    await click("[data-k=turned-down-all] [data-go]");
    await p.until(() => p.texts("[data-toast]").some((t) => t.includes("2 applications")));
    expect(p.texts("[data-toast]").join(" ")).toMatch(/Undo leaves 1\b/);
    expect(p.texts("[data-toast] button")).toEqual(["Undo"]);
  });
});
