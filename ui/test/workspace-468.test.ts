// Implements docs/architecture.md §6 (Proof, the new interface: The workspace; issue 468), in jsdom: the header's one
// button for every next step the read gives (never gone, disabled with the state's name while something runs, Fill the
// form anyway beside Revise); the address and the tabs at each width; Back's name; the track; History's lines, each
// sentence with its check's line one click away and a job from before the sentences showing that line alone; the cost
// table, quoted beside actual; previous and next at each end; Drop's reasons as the API words them; and the page's PDF,
// asked with the browser's cache revalidating, never in sample mode, and asked once for the same page.

import { afterEach, describe, expect, it, vi } from "vitest";
import { SAMPLE_NO_PDF, getPdf } from "../src/api/client";
import {
  DROP_REASONS, FIRST, LAST, NOT_QUOTED, NO_TEXT, type Read, addressOf, backOf, costHeading, costRows, droppable, dropped,
  headOf, pageKey, passLines, passReview, quoteWords, runningOrFilling, sentWords, stepTo, tabOf, tabOfKey, tabsOf,
  trackOf, versionWords,
} from "../src/pages/workspace/model";
import { pdfBytes } from "../src/pages/workspace/pdf";
import base from "../sample/applications.{application_id}.json";
import compare from "../sample/applications.{application_id}@compare.json";
import last from "../sample/applications.{application_id}@last.json";
import noPage from "../sample/applications.{application_id}@no-page.json";
import revise from "../sample/applications.{application_id}@revise.json";
import sent from "../sample/applications.{application_id}@sent.json";
import working from "../sample/applications.{application_id}@working.json";
import first from "../sample/applications.{application_id}@first.json";
import job from "../sample/jobs.{job_id}.json";
import old from "../sample/jobs.{job_id}@old.json";

const READ = base as unknown as Read;
const at = (search: string) => window.history.replaceState(null, "", `/next/${search}`);

afterEach(() => {
  at("");
  vi.unstubAllGlobals();
});

describe("the header's one button", () => {
  const cases: [Read["next_step"], string, string, boolean][] = [
    ["review", "Review this page", "ask", false],
    ["fill", "Fill the form", "tab", false],
    ["compare", "Compare the pages", "tab", false],
    ["review_new", "Review the new page", "ask", false],
    ["filling", "Filling", "none", true],
    ["record", "Record as sent", "record", false],
    ["submit", "Submit in the live view", "tab", false],
    ["working", "Reviewing", "none", true],
    ["tailor_again", "Tailor again", "ask", false],
    ["no_page", "No page yet", "none", true],
    ["went_through", "Did it go through?", "went", false],
    ["next", "Next: Meridian Rail", "go", false],
    ["back", "Back to Tonight", "back", false],
  ];
  it.each(cases)("%s: one filled button, %s, that does %s", (step, said, does, disabled) => {
    const buttons = headOf({ ...READ, next_step: step, next_step_said: said });
    expect(buttons).toHaveLength(1);
    expect(buttons[0]).toMatchObject({ label: said, kind: "filled", disabled });
    expect(buttons[0]!.does.does).toBe(does);
  });

  it("Revise is filled with Fill the form anyway beside it, outlined; each opens its tab", () => {
    const buttons = headOf(revise as unknown as Read);
    expect(buttons.map((b) => [b.label, b.kind, b.does])).toEqual([
      ["Fill the form anyway", "outlined", { does: "tab", tab: "form" }],
      ["Revise", "filled", { does: "tab", tab: "revise" }],
    ]);
    expect(headOf(compare as unknown as Read)[0]!.does).toEqual({ does: "tab", tab: "compare" });
    expect(headOf(READ)[0]!.does).toEqual({ does: "tab", tab: "form" });
  });

  it("a sent page offers the next application, and with none left goes back to Tonight", () => {
    expect(headOf(sent as unknown as Read)[0]!.does).toEqual({ does: "go", to: (sent as unknown as Read).next });
    expect(headOf(last as unknown as Read)[0]).toMatchObject({ label: "Back to Tonight", does: { does: "back" } });
    expect(headOf({ ...(sent as unknown as Read), next: null })[0]!.does).toEqual({ does: "back" });
  });

  it("says when it was sent, in his time zone", () => {
    expect(sentWords("2026-11-20T18:00:00Z", "America/Los_Angeles")).toBe("Sent Nov 20");
    expect(sentWords("2026-11-21T03:00:00Z", "America/Los_Angeles")).toBe("Sent Nov 20");
    expect(sentWords(null)).toBeNull();
    expect(sentWords("not a day")).toBeNull();
  });

  it("the track: the read's step, waiting for him on a question, a form to record or submit, a parked tailor", () => {
    expect(trackOf(READ)).toEqual({ at: 3, hold: false });
    expect(trackOf(sent as unknown as Read)).toEqual({ at: 5, hold: false });
    expect(trackOf({ ...READ, step: "filled", next_step: "record" })).toEqual({ at: 4, hold: true });
    expect(trackOf({ ...READ, step: "triaged", next_step: "tailor_again" })).toEqual({ at: 1, hold: true });
  });
});

describe("the address and the tabs", () => {
  it("an address names a tab; an unknown one is Review, and Page only below 1100 px", () => {
    expect(tabOf("history", false)).toBe("history");
    expect(tabOf("nowhere", false)).toBe("review");
    expect(tabOf(undefined, true)).toBe("review");
    expect(tabOf("page", false)).toBe("review");
    expect(tabOf("page", true)).toBe("page");
    expect(tabOf("compare", false)).toBe("compare");
    expect(addressOf(302, "posting")).toBe("/page/302/posting");
  });

  it("the page is the first tab below 1100 px; Compare shows while a revised page waits or is open", () => {
    const keys = (narrow: boolean, revised: boolean, open: Parameters<typeof tabsOf>[2] = "review") =>
      tabsOf(narrow, revised, open).map((t) => t.key);
    expect(keys(false, false)).toEqual(["review", "revise", "form", "posting", "history"]);
    expect(keys(true, false)).toEqual(["page", "review", "revise", "form", "posting", "history"]);
    expect(keys(false, true)).toEqual(["review", "revise", "compare", "form", "posting", "history"]);
    expect(keys(false, false, "compare")).toContain("compare");
  });

  it("1 to 5 choose the five tabs, and nothing else does", () => {
    expect(["1", "2", "3", "4", "5"].map(tabOfKey)).toEqual(["review", "revise", "form", "posting", "history"]);
    expect([tabOfKey("0"), tabOfKey("6"), tabOfKey("x")]).toEqual([null, null, null]);
  });

  it("Back is named for where he came from, and is Tonight when that isn't known", () => {
    expect(backOf("/tonight")).toEqual({ to: "/tonight", label: "Back to Tonight" });
    expect(backOf("/applications")).toEqual({ to: "/applications", label: "Back to Applications" });
    expect(backOf("/postings/12")).toEqual({ to: "/postings/12", label: "Back to Postings" });
    expect(backOf(undefined)).toEqual({ to: "/tonight", label: "Back to Tonight" });
    expect(backOf("/settings")).toEqual({ to: "/tonight", label: "Back to Tonight" });
  });
});

describe("previous and next", () => {
  it("open the neighbours in Tonight's order, and at each end say so", () => {
    expect(stepTo(READ, "next")).toEqual(READ.next);
    expect(stepTo(READ, "previous")).toEqual(READ.previous);
    expect(stepTo(first as unknown as Read, "previous")).toBe(FIRST);
    expect(stepTo(last as unknown as Read, "next")).toBe(LAST);
    expect(FIRST).toBe("That was the first one in Tonight's order.");
    expect(LAST).toBe("That was the last one in Tonight's order.");
  });
});

describe("History", () => {
  it("each pass's lines are sentences with the check's own line beside them", () => {
    const pass = job.shown.passes[0]!;
    const { lines } = passLines(pass);
    expect(lines).toEqual([
      { said: pass.failures[0]!.said, original: pass.failures[0]!.original },
      { said: pass.warnings[0]!.said, original: pass.warnings[0]!.original },
    ]);
    expect(passLines(job.shown.passes[1]!).read).toHaveLength(2);
  });

  it("a job from before the sentences shows the check's line alone", () => {
    const { lines } = passLines(old.shown.passes[0]!);
    expect(lines).toEqual([
      { said: old.shown.passes[0]!.failures[0]!.original, original: null },
      { said: old.shown.passes[0]!.warnings[0]!.original, original: null },
    ]);
  });

  it("his change, what was refused of it and what was put back are lines of their own", () => {
    const pass = { ...job.shown.passes[1]!, change: "Your change: lead with CI.", change_refused: "Not made: no number.",
                   restored: "Put back the bank's wording on 1 bullet an earlier tailor had rewritten." };
    expect(passLines(pass).lines.slice(-3).map((l) => [l.said, l.original])).toEqual([
      ["Your change: lead with CI.", null], ["Not made: no number.", null],
      ["Put back the bank's wording on 1 bullet an earlier tailor had rewritten.", null],
    ]);
    expect(passReview({ ...pass, review: { score: 81.24, verdict: "send" } })).toBe("Review: 81.2, send.");
    const applied = { said: "Code added G10 at the end of Research Experience: it prints there.", original: "applied: added G10" };
    expect(passLines({ ...pass, warnings: [], applied: [applied] }).lines[0]).toEqual(applied);   // what code applied, before his words
    expect(passReview(pass)).toBeNull();
  });

  it("the cost table: what each step cost beside what it was quoted", () => {
    expect(costRows(READ.cost)).toEqual([
      { step: "tailor_resume", label: "Tailor", cost: "$0.43", quoted: "$0.35 to $0.48", jobs: 1 },
      { step: "review_resume", label: "Review", cost: "$0.18", quoted: NOT_QUOTED, jobs: 1 },
    ]);
    expect(costHeading(READ.cost)).toBe("Cost so far: $0.61");
    expect(costHeading((noPage as unknown as Read).cost)).toBe("Cost so far: nothing yet");
    expect(quoteWords({ jobs: 2, low: 0.4, high: 0.4, cost: 0.81 })).toBe("$0.40 for 2 jobs");
    expect(quoteWords(undefined)).toBe("Not quoted");
  });

  it("Drop offers the API's four reasons in its words, and only an unsent tailored page", () => {
    expect(DROP_REASONS.map(([k]) => k)).toEqual(["role", "page", "closed", "other"]);
    expect(droppable(READ)).toBe(true);
    expect(droppable(sent as unknown as Read)).toBe(false);
    expect(droppable(noPage as unknown as Read)).toBe(false);
    expect(dropped({ ...READ, posting: { ...READ.posting, state: "rejected" } })).toBe(true);
    expect(dropped(sent as unknown as Read)).toBe(false);
  });
});

describe("the page", () => {
  it("names its version and pages; a bullet the bank dropped keeps its place with words of its own", () => {
    expect(versionWords("A", 2)).toBe("Version A, Developer tools. 2 pages.");
    expect(versionWords(null, null)).toBeNull();
    expect(NO_TEXT).toBe("A bullet the bank no longer holds.");
    expect(READ.page!.sections[0]!.roles[1]!.bullets[1]!.text).toBeNull();
  });

  it("its key changes with the page, never with a refresh that leaves it as it was", () => {
    expect(pageKey({ ...READ })).toBe(pageKey(READ));
    expect(pageKey({ ...READ, cost: { total: 9, calls: 9, steps: [] } })).toBe(pageKey(READ));
    expect(pageKey({ ...READ, variant: "B" })).not.toBe(pageKey(READ));
  });

  it("is read again every 3 s only while a job on it runs or a fill is open", () => {
    expect(runningOrFilling(READ)).toBe(false);
    expect(runningOrFilling(working as unknown as Read)).toBe(true);
    expect(runningOrFilling({ ...READ, submit: { ...READ.submit, browser: "filling" } })).toBe(true);
    expect(runningOrFilling(undefined)).toBe(false);
  });

  it("its PDF is asked with the cache revalidating, as bytes, and once for the same page", async () => {
    const calls: [string, RequestInit][] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push([url, init]);
      return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200, headers: { "Content-Type": "application/pdf" } });
    }));
    const bytes = await getPdf("/api/applications/{application_id}/resume", { path: { application_id: 302 } });
    expect(new Uint8Array(bytes)).toEqual(new Uint8Array([37, 80, 68, 70]));
    expect(calls[0]![0]).toBe("/api/applications/302/resume");
    expect(calls[0]![1]).toMatchObject({ method: "GET", cache: "no-cache", headers: { Accept: "application/pdf" } });
    calls.length = 0;
    await Promise.all([pdfBytes(77, "k"), pdfBytes(77, "k")]);
    await pdfBytes(77, "k");
    expect(calls).toHaveLength(1);
    await pdfBytes(77, "k2");                                    // the page changed: asked again
    expect(calls).toHaveLength(2);
  });

  it("a PDF that isn't there says the API's sentence, and sample mode sends nothing and says it has no PDF", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "This application has no page." }), { status: 404 })));
    await expect(getPdf("/api/applications/{application_id}/resume", { path: { application_id: 1 } }))
      .rejects.toThrow("This application has no page.");
    const fetched = vi.fn();
    vi.stubGlobal("fetch", fetched);
    at("?sample");
    await expect(getPdf("/api/applications/{application_id}/resume", { path: { application_id: 1 } })).rejects.toThrow(SAMPLE_NO_PDF);
    expect(fetched).not.toHaveBeenCalled();
  });
});
