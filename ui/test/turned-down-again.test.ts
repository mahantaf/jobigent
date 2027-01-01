// Implements docs/architecture.md §6 (Proof, the new interface: Applications; issue 2562), in jsdom on the page harness:
// the ticked rows read again before they are marked, so a day recorded elsewhere stays, and the toast's Undo offered only
// where it puts back the status the mark replaced.

import { afterEach, describe, expect, it } from "vitest";
import type { AppRow } from "../src/pages/applications/model";
import { PAGE, paged } from "./applications-page";
import { type Page, click, fixture, open } from "./harness";

const READY = "#view [data-page] [data-section=sent]";
const [LARKSPUR, QUILLON] = [5, 2] as const;
const ELSEWHERE = "2026-12-02T20:00:00Z";

let p: Page;
let rows: AppRow[];
afterEach(() => p.close());

const change = (at: string) => ({ outcome: "turned_down" as const, changed_at: at, created_at: at, note: null, logged_by: "console" as const });
const turned = (row: AppRow, at: string): AppRow => ({ ...row, outcome: "turned_down", outcome_since: at, outcome_undated: false,
                                                       outcome_history: [change(at), ...row.outcome_history] });
const set = (id: number, to: (row: AppRow) => AppRow) => { rows = rows.map((r) => (r.id === id ? to(r) : r)); };
const row = (id: number) => rows.find((r) => r.id === id)!;

async function list(first: (page: Page) => void = () => {}) {
  p = await open("/applications", (page) => {
    page.answer("GET", PAGE, (q: URLSearchParams) => paged(rows)(q));
    for (const { id } of rows) {
      page.answer("PATCH", `/api/applications/${id}`, () => {
        set(id, (r) => turned(r, "2026-12-08T20:00:00Z"));
        return { ...row(id), changed: true, said: "Recorded: turned down on Dec 8, 2026." };
      });
    }
    first(page);
  }, READY);
}
const tr = (id: number) => `[data-section=sent] tr[data-key='${id}']`;
const tick = (id: number) => click(`${tr(id)} input[type=checkbox]`);
const patched = () => p.sent("PATCH").map(([, path]) => Number(path.split("/").pop()));
const toasted = (words: string) => p.until(() => p.texts("[data-toast]").some((t) => t.includes(words)));
const undated = (r: AppRow): AppRow => ({ ...r, outcome: "screen", outcome_since: null, outcome_undated: true, outcome_history: [] });

describe("the ticked rows", () => {
  it("leave one turned down elsewhere since the list was read as it is, its day kept", async () => {
    rows = fixture<AppRow[]>("/api/applications");
    await list();
    await tick(LARKSPUR);
    await tick(QUILLON);
    await click("[data-mark-all]");
    set(LARKSPUR, (r) => turned(r, ELSEWHERE));                              // another window, with the dialog open here
    await click("[data-k=turned-down-all] [data-go]");
    await toasted("Turned down: Quillon.");
    expect(patched()).toEqual([QUILLON]);
    expect(row(LARKSPUR).outcome_since).toBe(ELSEWHERE);
    expect(p.text(`${tr(LARKSPUR)} .pill`)).toBe("Turned down");
  });

  it("leave one that can't be read again unmarked and still ticked", async () => {
    rows = fixture<AppRow[]>("/api/applications");
    await list();
    await tick(LARKSPUR);
    await click("[data-mark-all]");
    p.answer("GET", PAGE, { detail: "No." }, 500);
    await click("[data-k=turned-down-all] [data-go]");
    await p.until(() => document.querySelector("[data-refused]") !== null);
    expect(patched()).toEqual([]);
    expect((p.$(`${tr(LARKSPUR)} input[type=checkbox]`) as HTMLInputElement).checked).toBe(true);
  });
});

describe("a row whose status has no day on record", () => {
  it.each([["turned-down", "[data-turned-row]"], ["outcome", "[data-outcome-row]"]])(
    "is marked from the %s dialog with no Undo in the toast", async (dialog, opener) => {
      rows = fixture<AppRow[]>("/api/applications");
      set(LARKSPUR, undated);
      await list();
      await click(`${tr(LARKSPUR)} ${opener}`);
      if (dialog === "outcome") {
        const select = p.$("[data-k=outcome] select") as HTMLSelectElement;
        select.value = "turned_down";
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
      await click(`[data-k=${dialog}] [data-go]`);
      await toasted("Turned down: Larkspur Health.");
      expect(p.texts("[data-toast] button")).toEqual([]);
    });
});
