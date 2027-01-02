// Implements docs/architecture.md §6 (Proof, the new interface: The workspace; docs/console/workspace.md; issue 468,
// moved out of the browser by issue 1109), in jsdom on the page harness (ui/test/harness.ts): the header's one button
// doing its step (its tab, the Ask and its request, Record as sent asked first, the question It was sent or It wasn't,
// Fill the form anyway beside Revise, Next opening the next application); Posting's verdict, fit, reason, role, flags and
// stored text; History's passes and its cost, quoted beside actual, Drop with its reason, its Undo and Tailor again
// through the Ask; a job from before the sentences, model text drawn as text, a sent page read only and no page; and a
// 404 from the read in its own words. The page's PDF answers 404 here, its drawing being the browser's: what only a
// browser shows stays in tests/ui/test_workspace.py.

import { afterEach, describe, expect, it } from "vitest";
import { type Page, button, click, fill, fixture, open } from "./harness";

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const ROUTE = "/api/applications/{application_id}";
const BASE = fixture<Json>(ROUTE);
const DRAWN = "[data-workspace][data-settled]";

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

function noPdf(page: Page): void {
  page.answer("GET", "/api/applications/{application_id}/resume", { detail: "No page." }, 404);
}

async function opened(address = "/page/302/review", setup: (p: Page) => void = () => {}, wait = DRAWN): Promise<Page> {
  p = await open(address, (pg) => { noPdf(pg); setup(pg); }, wait);
  return p;
}

const said = (el: ParentNode, selector: string) => (el.querySelector(selector)?.textContent ?? "").trim();

async function toast(page: Page, words: string): Promise<void> {
  await page.until(() => [...document.querySelectorAll(".toast")].some((t) => (t.textContent ?? "").includes(words)));
}

async function goTo(page: Page, app: number, tab = "review"): Promise<void> {
  await page.go(`/page/${app}/${tab}`);
  await page.until(() => document.querySelector(`[data-workspace='${app}'][data-settled]`) !== null);
  await page.idle();
}

describe("the header's button does its step", () => {
  it("Fill and watch here opens the Form tab; Review asks with its range and sends the quote", async () => {
    const page = await opened();
    await click("[data-head] .btn.filled");                                // no form yet: its tab
    await page.until(() => page.where() === "/page/302/form");
    await page.until(() => document.querySelector("[data-tab-body=form] [data-yours-to-do]") !== null);
    page.answerFixture("GET", ROUTE, "review");
    await goTo(page, 303);
    await click("[data-review=none] [data-review-ask]");                   // beside "Not reviewed" (issue 2019)
    await page.until(() => document.querySelector("dialog[data-k=ask] [data-figure]") !== null);
    expect(page.$("dialog[data-k=ask]").textContent).toContain("Review the page for Larkspur Health?");
    page.answer("POST", "/api/review", { job_id: 77 });
    await click("dialog[data-k=ask] [data-go]");
    await toast(page, "Review queued.");
    const [, path, body] = page.sent().at(-1)!;
    expect(path).toBe("/api/review");
    expect((body as Json).posting_id).toBe(1202);
    expect(body).toHaveProperty("quoted");
  });

  it("Record as sent asks first and sends the day to the read's own id; It wasn't keeps it filled", async () => {
    const page = await opened("/page/304/review", (pg) => pg.answerFixture("GET", ROUTE, "record"));
    page.answer("POST", "/api/applications/{application_id}/sent", {});
    await click("[data-head] .btn.filled");
    await page.until(() => document.querySelector("dialog[data-k=record-ask] [data-go]") !== null);
    await click("dialog[data-k=record-ask] [data-go]");                     // the form open in the user's browser: asked first
    await toast(page, "Recorded as sent.");
    const [, path, body] = page.sent().at(-1)!;
    expect(path).toBe("/api/applications/302/sent");                       // the read's own id
    expect(Object.keys(body as Json)).toEqual(["date"]);
    page.answerFixture("GET", ROUTE, "went-through");
    await goTo(page, 305);
    await click("[data-head] .btn.filled");
    await page.until(() => document.querySelector("dialog[data-k=went]") !== null);
    page.answer("POST", "/api/applications/{application_id}/submitted", {});
    await click(button("It wasn't", page.$("dialog[data-k=went]")));
    await toast(page, "Kept as filled, not submitted.");
    expect(page.sent().at(-1)).toEqual(["POST", "/api/applications/302/submitted", { sent: false }]);
  });

  it("Fill the form anyway and Revise each open their tab; Next opens the next application", async () => {
    const page = await opened("/page/306/review", (pg) => pg.answerFixture("GET", ROUTE, "revise"));
    await click([...document.querySelectorAll<HTMLElement>("[data-head] .btn.outlined")]
      .find((b) => b.textContent!.includes("Fill the form anyway"))!);
    await page.until(() => page.where() === "/page/306/form");
    await click("[data-head] .btn.filled");
    await page.until(() => page.where() === "/page/306/revise");
    page.answer("GET", ROUTE, { ...BASE, next_step: "next", next_step_said: "Next: Meridian Rail", step: "sent",
                                submitted_at: "2026-11-20T18:00:00Z" });
    await goTo(page, 307);
    await click("[data-head] .btn.filled");
    await page.until(() => page.where() === "/page/309/review");
  });
});

describe("the header and the bar as the read gives them (issue 1460)", () => {
  it("heads the page with the job title, the company under it; with no title on file, the company", async () => {
    const page = await opened();
    expect(page.text("#view h1")).toBe(BASE.title);
    expect(page.text("[data-head] .ws-sub")).toBe("Larkspur Health");
    page.answer("GET", ROUTE, { ...BASE, title: null });
    await goTo(page, 303);
    expect(page.text("#view h1")).toBe("Larkspur Health");
    expect(document.querySelector("[data-head] .ws-sub")).toBeNull();
  });

  it("a submit queued on a machine with a screen offers no Live view; with none it does", async () => {
    const queued = fixture<Json>(ROUTE, "submit-queued");
    const page = await opened("/page/302/review", (pg) => pg.answer("GET", ROUTE, { ...queued, submit: { ...queued.submit, screen: true } }));
    await page.until(() => document.querySelector("[data-fill-bar]") !== null);
    expect(page.$("[data-fill-bar]").textContent).toContain("Submit queued");
    expect(page.$("[data-fill-bar]").textContent).toContain("The form opens in a window on your Mac when it starts.");
    expect(document.querySelector("[data-bar-button]")).toBeNull();
    page.answer("GET", ROUTE, queued);
    await goTo(page, 303);
    await page.until(() => document.querySelector("[data-bar-button=live_view]") !== null);
  });

  it("Draft one for me waits for a form job as the rest of the tab does, and not on a read with no pending", async () => {
    const parked = fixture<Json>(ROUTE, "form-parked");
    const { pending: _, ...form } = parked.form as Json;
    const page = await opened("/page/302/form", (pg) => {
      pg.answerFixture("GET", "/api/jobs/{job_id}", "form-parked");
      pg.answer("GET", ROUTE, { ...parked, form });
    });
    const one = () => document.querySelector<HTMLButtonElement>("[data-parked] [data-draft-one]");
    await page.until(() => one() !== null);
    expect(one()!.disabled).toBe(false);
    page.answer("GET", ROUTE, { ...parked, form: { ...form, pending: fixture<Json>(ROUTE, "form-pending").form.pending } });
    await goTo(page, 303, "form");
    await page.until(() => one() !== null);
    expect(one()!.disabled).toBe(true);
  });
});

describe("Posting and History", () => {
  it("Posting shows the verdict, fit, reason, role, flags and the stored text", async () => {
    const page = await opened("/page/302/posting");
    await page.until(() => document.querySelector("[data-tab-body=posting] [data-jd]") !== null);
    const body = page.$("[data-tab-body=posting]");
    const posting = BASE.posting as Json;
    for (const words of ["Apply", "fit", "78%", posting.reason, posting.role, "Says it does not sponsor visas", "Denver, CO"]) {
      expect(body.textContent).toContain(words);
    }
    const link = [...body.querySelectorAll("a")].find((a) => a.textContent!.includes("The job page"))!;
    expect(link.getAttribute("href")).toBe(posting.url);
    expect(said(body, "[data-jd]")).toMatch(/^Larkspur Health builds the records platform/);
  });

  it("History's passes, the cost quoted beside actual, Drop with its reason and Undo, and Tailor again", async () => {
    const page = await opened("/page/302/history");
    await page.until(() => document.querySelector("[data-built=shown]") !== null);
    const passes = page.all("[data-pass]");
    expect(passes).toHaveLength(2);
    expect(said(passes[0]!, ".ws-pass-hd")).toBe("Pass 1: 1 check failed, so pass 2 tried again.");
    const fold = passes[0]!.querySelector("details.ws-orig")!;
    expect(said(fold, "summary")).toMatch(/^Too long for one page/);
    expect(said(fold, "[data-original]")).toBe("[pdf] page count == 1 (got 2): over by about 2 lines");
    expect(page.text("[data-landed]")).toBe("Pass 2's page landed.");
    expect(page.text("[data-cost] h2")).toBe("Cost so far: $0.61");
    const costs = page.all("[data-cost] tbody tr").map((r) => [...r.querySelectorAll("th, td")].map((c) => c.textContent!.trim()));
    expect(costs.map((c) => [c[0]!.replace(/\d+ calls?.*$/, ""), ...c.slice(1)]))      // each step's calls folded under it
      .toEqual([["Tailor", "$0.43", "$0.35 to $0.48"], ["Review", "$0.18", "Not quoted"]]);
    expect(page.asked("GET", "/api/jobs/11")).toBe(1);

    await click("[data-drop]");                                             // Drop: why, a note, no reason chosen
    await page.until(() => document.querySelector("dialog[data-k=drop] select") !== null);
    expect((page.$("dialog[data-k=drop] select") as HTMLSelectElement).value).toBe("");
    await click("dialog[data-k=drop] [data-go]");
    await page.until(() => said(document, "dialog[data-k=drop] [data-error]") === "Choose a reason first.");
    expect(page.sent("PUT")).toEqual([]);
    await fill("dialog[data-k=drop] select", "page");
    await fill("dialog[data-k=drop] textarea", "  Too thin on CI.  ");
    page.answer("PUT", "/api/applications/{application_id}/call", {});
    await click("dialog[data-k=drop] [data-go]");
    await toast(page, "Dropped Larkspur Health.");
    expect(page.sent().at(-1)).toEqual(["PUT", "/api/applications/302/call", { call: "dropped", reason: "page", note: "Too thin on CI." }]);
    page.answer("PATCH", "/api/postings/{posting_id}", {});
    await click(button("Undo", page.$(".toast")));
    await toast(page, "Restored Larkspur Health. It is back where it was.");
    expect(page.sent().at(-1)).toEqual(["PATCH", "/api/postings/1202", { state: "triaged" }]);

    await click("[data-tailor-again]");                                     // Tailor again: through the Ask
    await page.until(() => document.querySelector("dialog[data-k=ask] [data-figure]") !== null);
    expect(page.$("dialog[data-k=ask]").textContent).toContain("Tailor a page for Larkspur Health?");
    page.answer("POST", "/api/tailor", { job_id: 78 });
    await click("dialog[data-k=ask] [data-go]");
    await toast(page, "Tailoring queued.");
    const [, path, body] = page.sent().at(-1)!;
    expect(path).toBe("/api/tailor");
    expect((body as Json).posting_id).toBe(1202);
  });

  it("an old job's line alone, model text drawn as text, a sent page read only, and no page", async () => {
    const page = await opened("/page/302/history", (pg) => pg.answerFixture("GET", "/api/jobs/{job_id}", "old"));
    await page.until(() => document.querySelector("[data-built=shown]") !== null);
    const first = page.$("[data-pass='1']");
    expect(first.querySelectorAll("details")).toHaveLength(0);              // before the sentences: the line alone
    expect(said(first, "[data-said]")).toBe("[pdf] page count == 1 (got 2): over by about 2 lines");
    p!.close();
    const hostile = "<img src=x onerror=window.__owned=1>";               // model text is drawn as text
    const line = { said: hostile, original: hostile };
    const job = { id: 11, kind: "tailor_resume", state: "done", shown: {
      passes: [{ headline: hostile, failures: [line], warnings: [{ said: null, original: hostile }], fallbacks: [],
                 page_read: [hostile, { said: hostile, items: [hostile] }], review: null }],
      landed: hostile, changes: null, scorecard: null, revised: null } };
    const again = await opened("/page/302/history", (pg) => pg.answer("GET", "/api/jobs/{job_id}", job));
    await again.until(() => document.querySelector("[data-built=shown] [data-landed]") !== null);
    const built = again.$("[data-built=shown]");
    expect(built.querySelectorAll("img")).toHaveLength(0);
    expect(built.textContent!.split("<img src=x").length).toBeGreaterThanOrEqual(8);   // every line, as its text
    expect((window as { __owned?: number }).__owned).toBeUndefined();
    again.answerFixture("GET", ROUTE, "sent");
    await goTo(again, 310, "history");
    await again.until(() => document.querySelector("[data-workspace='310'][data-settled] [data-read-only]") !== null);
    expect(again.all("[data-tailor-again], [data-drop]")).toHaveLength(0);   // read only after sending
    again.answerFixture("GET", ROUTE, "no-page");
    await goTo(again, 311, "history");
    await again.until(() => document.querySelector("[data-built=none]") !== null);
    expect(again.text("[data-built=none]")).toBe("No page has been built yet.");
    expect(again.all("[data-drop]")).toHaveLength(0);
    expect(again.all("[data-tailor-again]")).toHaveLength(1);
    expect(again.all("[data-no-page]")).toHaveLength(1);
  });

  it("a 404 from the read is its own refusal", async () => {
    const page = await opened("/page/302/review", (pg) => pg.answer("GET", ROUTE, { detail: "No such application." }, 404),
                              "[data-page-error]");
    expect(page.text("[data-page-error]")).toMatch(/^No such application\./);
  });
});
