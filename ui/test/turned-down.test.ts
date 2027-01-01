// Implements docs/architecture.md §6 (Proof, the new interface: Applications, The workspace, Insights; issue 2518), in
// jsdom on the page harness (ui/test/harness.ts), over an API that keeps what it is sent: a job marked turned down from
// its page, its row and the ticked rows, one of several refused; the day and the note changed; Undo; the three counts
// against the rows, a skipped job in none; and turned down apart from a good answer.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { type AppRow, canUndoMark, dateValue, historyLines, markOf, markedWords, newlyMarked } from "../src/pages/applications/model";
import { today } from "../src/pages/tonight/rows";
import { PAGE, paged } from "./applications-page";
import { type Page, button, click, fill, fixture, open } from "./harness";

const ONE = "/api/applications/{application_id}";
const READY = "#view [data-page] [data-section=sent]";
const [LARKSPUR, TESSELLATE, BRIGHTWATER, QUILLON, HARROW] = [5, 4, 3, 2, 1] as const;
const LATE = "The date can't be before the day it was sent (Nov 23, 2026).";

let p: Page;
let rows: AppRow[];
beforeEach(() => { rows = fixture<AppRow[]>("/api/applications"); });
afterEach(() => p.close());

/** The API's own two writes over `rows`: each answers the row, and the next read holds it. */
function serve(page: Page, refuse: Record<number, string> = {}): void {
  page.answer("GET", PAGE, (q: URLSearchParams) => paged(rows)(q));
  for (const { id } of rows) {
    const body = () => page.requests.at(-1)![2] as { outcome: AppRow["outcome"]; date: string; note?: string };
    const put = (change: Partial<AppRow>, said: string) => {
      const next = { ...rows.find((r) => r.id === id)!, ...change, changed: true, said } as AppRow;
      rows = rows.map((r) => (r.id === id ? next : r));
      return next;
    };
    if (refuse[id]) page.answer("PATCH", `/api/applications/${id}`, { detail: refuse[id] }, 409);
    else page.answer("PATCH", `/api/applications/${id}`, () => {
      const { outcome, date, note } = body();
      const was = rows.find((r) => r.id === id)!;
      const again = was.outcome === outcome;
      const kept = was.outcome_history[0]?.note ?? null;
      const change = { outcome, changed_at: `${date}T20:00:00Z`, created_at: "2026-12-08 20:00:00", logged_by: "console" as const,
                       note: note === undefined ? (again ? kept : null) : note || null };
      return put({ outcome, outcome_since: change.changed_at, outcome_undated: false,
                   outcome_history: [change, ...was.outcome_history.slice(again ? 1 : 0)] }, again ? "Corrected: now." : "Recorded: now.");
    });
    page.answer("POST", `/api/applications/${id}/outcome/undo`, () => {
      const left = rows.find((r) => r.id === id)!.outcome_history.slice(1);
      return put({ outcome: left[0]?.outcome ?? "pending", outcome_since: left[0]?.changed_at ?? null, outcome_history: left },
                 "Undone: turned down. It's pending again.");
    });
  }
}

const list = async (refuse: Record<number, string> = {}) => {
  p = await open("/applications", (page) => serve(page, refuse), READY);
};
const tr = (id: number) => `[data-section=sent] tr[data-key='${id}']`;
const outcome = (id: number) => p.text(`${tr(id)} .pill`);
const tally = () => p.texts("[data-tally] .chip").map((t) => t.replace(/ (\d+)$/, ": $1"));
const toasted = (words: string) => p.until(() => p.texts("[data-toast]").some((t) => t.includes(words)));
const closed = (k: string) => p.until(() => document.querySelector(`[data-k=${k}]:not([inert] *)`) === null);
const tick = (id: number) => click(`${tr(id)} input[type=checkbox]`);
const shown = () => p.all("[data-section=sent] tbody tr").map((r) => Number(r.dataset.key));

describe("the three counts", () => {
  it("are of the rows, each filters, and a skipped or a dropped job is in none", async () => {
    const skipped = { ...rows.find((r) => r.submitted_at === null)!, id: 90, company: "Skipped Co", morning_call: "dropped" as const };
    rows = [...rows, skipped];
    await list();
    const sent = rows.filter((r) => r.submitted_at !== null);
    const at = (o: string) => sent.filter((r) => r.outcome === o).map((r) => r.id);
    expect(tally()).toEqual([`Applied: ${sent.length}`, `Turned down: ${at("turned_down").length}`, `No answer yet: ${at("pending").length}`]);
    const press = (words: string) => click(p.all("[data-tally] .chip").find((c) => c.textContent!.startsWith(words))!);
    await press("Turned down");
    await p.until(() => shown().length === 1);
    expect(shown()).toEqual(at("turned_down"));
    await press("No answer yet");
    await p.until(() => shown()[0] === LARKSPUR);
    expect(shown()).toEqual(at("pending"));
    expect(p.text("[data-tally] .chip[aria-pressed=true]")).toContain("No answer yet");
    await press("Applied");
    await p.until(() => shown().length === sent.length);
    expect(shown()).not.toContain(90);
  });

  it("draws a zero", async () => {
    rows = rows.filter((r) => r.outcome !== "turned_down");
    await list();
    expect(tally()[1]).toBe("Turned down: 0");
  });
});

describe("a row's own button", () => {
  it("opens on today, never before the send, sends the day and the note, and Undo takes it back", async () => {
    await list();
    await click(`${tr(LARKSPUR)} [data-turned-row]`);
    const day = () => p.$("[data-k=turned-down] input[type=date]") as HTMLInputElement;
    expect(day().value).toBe(today());
    expect(day().min).toBe("2026-11-23");
    await fill(day(), "2026-11-20");
    await click("[data-k=turned-down] [data-go]");
    expect(p.text("[data-k=turned-down] [data-error]")).toBe(LATE);
    expect(p.sent()).toEqual([]);
    await fill(day(), "2026-12-08");
    await fill("[data-k=turned-down] textarea", "  By email. ");
    await click("[data-k=turned-down] [data-go]");
    await closed("turned-down");
    expect(p.sent()).toEqual([["PATCH", `/api/applications/${LARKSPUR}`, { outcome: "turned_down", date: "2026-12-08", note: "By email." }]]);
    await toasted("Turned down: Larkspur Health.");
    expect(outcome(LARKSPUR)).toBe("Turned down");
    expect(document.querySelector(`${tr(LARKSPUR)} [data-turned-row]`)).toBeNull();
    await p.until(() => tally()[1] === "Turned down: 2");
    await click(button("Undo"));
    await toasted("It's pending again.");
    expect(outcome(LARKSPUR)).toBe("Pending");
    await p.until(() => tally()[1] === "Turned down: 1");
  });

  it("asks for a day and holds the note to the API's length before it sends", async () => {
    await list();
    await click(`${tr(LARKSPUR)} [data-turned-row]`);
    await fill("[data-k=turned-down] textarea", "x".repeat(301));
    await click("[data-k=turned-down] [data-go]");
    expect(p.text("[data-k=turned-down] [data-error]")).toBe("Keep the note to 300 characters.");
    await fill("[data-k=turned-down] input[type=date]", "");
    await click("[data-k=turned-down] [data-go]");
    expect(p.text("[data-k=turned-down] [data-error]")).toBe("Pick the day they turned you down.");
    expect(p.sent()).toEqual([]);
  });
});

describe("a marked row's detail", () => {
  it("changes the day and the note, a correction with no Undo in its toast, then undoes it", async () => {
    await list();
    await click(`${tr(HARROW)} td.first`);
    await p.until(() => document.querySelector(".drawer [data-change-mark]") !== null);
    await click(".drawer [data-change-mark]");
    expect((p.$("[data-k=turned-down] input[type=date]") as HTMLInputElement).value).toBe("2026-11-04");
    await fill("[data-k=turned-down] input[type=date]", "2026-11-06");
    await fill("[data-k=turned-down] textarea", "Headcount cut.");
    await click("[data-k=turned-down] [data-go]");
    await toasted("Outcome saved.");
    expect(p.texts("[data-toast] button")).toEqual([]);
    expect(p.texts(".drawer [data-history] li")).toEqual(["Moved to turned down on Nov 6, 2026: Headcount cut."]);
    await click(".drawer [data-change-mark]");                               // an emptied note is cleared, so it is sent
    await fill("[data-k=turned-down] textarea", "");
    await click("[data-k=turned-down] [data-go]");
    await p.until(() => p.text(".drawer [data-history] li") === "Moved to turned down on Nov 6, 2026");
    await click(".drawer [data-undo-mark]");
    await toasted("Undone");
    expect(p.text(".drawer [data-block=stands] .pill")).toBe("Pending");
    expect(document.querySelector(".drawer [data-undo-mark]")).toBeNull();
  });
});

describe("the ticked rows", () => {
  it("are named, take one day, and the one refused stays ticked with why while the rest are done and undone", async () => {
    await list({ [LARKSPUR]: LATE });
    expect(p.$("[data-mark-all]")).toHaveProperty("disabled", true);
    for (const id of [LARKSPUR, BRIGHTWATER, QUILLON, HARROW]) await tick(id);
    expect(p.text("[data-mark-all]")).toBe("Mark turned down (3)");          // Harrow & Finch already is: its day stays
    expect(p.text("[data-already]")).toBe("1 ticked is turned down already.");
    await click("[data-mark-all]");
    expect(p.texts("[data-names] li")).toEqual(["Larkspur Health, Platform Engineer", "Brightwater, Backend Engineer, Payments",
                                               "Quillon, Software Engineer"]);
    await fill("[data-k=turned-down-all] input[type=date]", "2026-11-22");
    await click("[data-k=turned-down-all] [data-go]");
    await closed("turned-down-all");
    expect(p.sent("PATCH").map(([, path, body]) => [path.split("/").pop(), body])).toEqual(
      [LARKSPUR, BRIGHTWATER, QUILLON].map((id) => [String(id), { outcome: "turned_down", date: "2026-11-22" }]));
    await toasted("Turned down: 2 of 3 applications.");
    expect(p.texts("[data-refused] li")).toEqual([`Larkspur Health, Platform Engineer: ${LATE}`]);
    expect(p.all("[data-section=sent] input:checked").map((b) => b.closest("tr")!.dataset.key)).toEqual([String(LARKSPUR)]);
    expect([LARKSPUR, BRIGHTWATER, QUILLON].map(outcome)).toEqual(["Pending", "Turned down", "Turned down"]);
    await click(button("Undo"));
    await toasted("Undone: turned down.");
    // Quillon's screen had no day on record, so Undo, which would make it pending, leaves it (issue 2562)
    expect([BRIGHTWATER, QUILLON, HARROW].map(outcome)).toEqual(["Onsite", "Turned down", "Turned down"]);
    await tick(LARKSPUR);
    expect(document.querySelector("[data-refused]")).toBeNull();
  });

  it("are let go when the view changes, so none is marked out of sight", async () => {
    await list();
    await tick(TESSELLATE);
    await click(p.all("[data-tally] .chip")[2]!);
    await p.until(() => shown().length === 1);
    expect(p.text("[data-mark-all]")).toBe("Mark turned down (0)");
  });
});

describe("the job's own page", () => {
  const at = (setup: (page: Page) => void) => open("/page/302/review", (page) => {
    page.answer("GET", `${ONE}/resume`, { detail: "no PDF here" }, 404);
    setup(page);
  }, "[data-workspace][data-settled]");

  it("marks it from the header, its day not read until it is marked, and offers nothing on one not sent", async () => {
    const reply = fixture<{ opened: AppRow }>(PAGE, "turned-down").opened;
    p = await at((page) => page.answerFixture("GET", ONE, "sent"));
    expect(p.asked("GET", PAGE)).toBe(0);
    await click("[data-turned-down-go]");
    await fill("[data-k=turned-down] input[type=date]", "2026-12-08");
    p.answer("PATCH", ONE, { ...reply, changed: true, said: "Recorded: turned down on Dec 8, 2026." });
    p.answerFixture("GET", ONE, "turned-down");
    p.answerFixture("GET", PAGE, "turned-down");
    await click("[data-k=turned-down] [data-go]");
    await p.until(() => p.text("[data-turned-down]") === "Turned down Dec 8");
    expect(p.sent("PATCH")).toEqual([["PATCH", "/api/applications/302", { outcome: "turned_down", date: "2026-12-08" }]]);
    expect(p.requests.some(([, path]) => path.startsWith(`${PAGE}?`) && path.includes("open=302"))).toBe(true);
    expect(p.text("[data-mark-note]")).toBe("By email: they filled it from inside.");
    expect(document.querySelector("[data-turned-down-go]")).toBeNull();
    p.close();
    p = await at(() => {});
    expect(document.querySelector("[data-turned-down-go], [data-turned-down]")).toBeNull();
  });

  it("shows the day and the note, and its Change and Undo send them", async () => {
    const reply = fixture<{ opened: AppRow }>(PAGE, "turned-down").opened;
    p = await at((page) => {
      page.answerFixture("GET", ONE, "turned-down");
      page.answerFixture("GET", PAGE, "turned-down");
      page.answer("PATCH", ONE, { ...reply, changed: true, said: "Corrected: now." });
      page.answer("POST", `${ONE}/outcome/undo`, { ...reply, outcome: "pending", outcome_history: [], outcome_since: null, changed: true,
                                                   said: "Undone: turned down on Dec 8, 2026. It's pending again." });
    });
    await click("[data-change-mark]");
    expect((p.$("[data-k=turned-down] input[type=date]") as HTMLInputElement).value).toBe(dateValue("2026-12-08T20:00:00Z"));
    await fill("[data-k=turned-down] input[type=date]", "2026-12-07");
    await click("[data-k=turned-down] [data-go]");
    await toasted("Outcome saved.");
    expect(p.sent("PATCH")[0]![2]).toEqual({ outcome: "turned_down", date: "2026-12-07", note: "By email: they filled it from inside." });
    p.answerFixture("GET", ONE, "sent");
    await click("[data-undo-mark]");
    await toasted("It's pending again.");
    await p.until(() => document.querySelector("[data-turned-down-go]") !== null);
    expect(p.sent("POST").map((s) => s[1])).toEqual(["/api/applications/302/outcome/undo"]);
  });

  it("says when the day can't be read, and offers no Change that would overwrite it", async () => {
    p = await at((page) => {
      page.answerFixture("GET", ONE, "turned-down");
      page.answer("GET", PAGE, { detail: "No." }, 500);
    });
    await p.until(() => document.querySelector("[data-mark-error]") !== null);
    expect(p.text("[data-turned-down]")).toBe("Turned down");
    expect(document.querySelector("[data-change-mark], [data-undo-mark]")).toBeNull();
  });
});

describe("the rules", () => {
  it("offer Undo only for the change that turned it down, and only for a new mark in the toast", async () => {
    await list();
    const row = rows.find((r) => r.id === HARROW)!;
    expect(canUndoMark(row)).toBe(true);
    expect(canUndoMark({ ...row, outcome_undated: true })).toBe(false);        // its latest change is another status's
    expect(markOf({ ...row, outcome_undated: true, outcome_since: null })).toMatchObject({ already: true, since: null, note: null });
    const fresh = { already: false };
    expect(newlyMarked(fresh, { changed: true, said: "Recorded: x." })).toBe(true);
    expect(newlyMarked(fresh, { changed: true, said: "Corrected: x." })).toBe(false);   // marked already in another window
    expect(newlyMarked({ already: true }, { changed: true, said: "Recorded: x." })).toBe(false);
    expect(markedWords([row, row], 2)).toBe("Turned down: 2 applications.");
    expect(historyLines(row)).toEqual(["Moved to turned down on Nov 4, 2026"]);
  });
});
