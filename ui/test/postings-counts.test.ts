// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md; issue 1459), in jsdom
// on the page harness (ui/test/harness.ts): Skipped by rules draws no count in the Archived view, whose counts are the
// archived set's; the other tab's count shows only while no filter is on; and a row's state gives way to "Waiting for
// the night run" for a night tailor alone, never for a night review or revise of a page that is there.

import { afterEach, describe, expect, it } from "vitest";
import type { PostingRow } from "../src/pages/postings/model";
import { stateWords } from "../src/pages/postings/model";
import { type Page, button, click, fill, fixture, open } from "./harness";

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const LIST = "/api/postings";
const NIGHT = "Waiting for the night run";

let p: Page | null = null;
afterEach(() => {
  p?.close();
  p = null;
  window.localStorage.clear();
});

const tabs = (page: Page) => page.texts("#view [role=tab]");
const chip = (page: Page, words: string) =>
  page.all(".ps-views .chip").find((c) => (c.textContent ?? "").startsWith(words))!;
const row = (page: Page, id: number) => page.all(`[data-row="${id}"]`).length > 0;

function counted(variant: string, change: (counts: Json) => void): Json {
  const data = fixture<Json>(LIST, variant);
  change(data.counts);
  return data;
}

describe("Skipped by rules' count", () => {
  it("isn't drawn in the Archived view, whose skips a click wouldn't list, and is back on the live list", async () => {
    p = await open("/postings");
    expect(chip(p, "Skipped by rules").textContent).toBe("Skipped by rules3");
    p.answer("GET", LIST, counted("archived", (c) => { c.skipped = 41; }));
    await click(chip(p, "Archived"));
    expect(chip(p, "Skipped by rules").textContent).toBe("Skipped by rules");      // while the archived read is out, too
    await p.until(() => row(p!, 1701));
    expect(chip(p, "Skipped by rules").textContent).toBe("Skipped by rules");
    p.answerFixture("GET", LIST, "skipped");
    await click(chip(p, "Skipped by rules"));
    expect(chip(p, "Skipped by rules").textContent).not.toContain("41");           // the archived count never shows
    await p.until(() => row(p!, 1802));
  });
});

describe("the tabs' counts", () => {
  it("hides the other tab's count while a filter is on, and shows it again once none is", async () => {
    p = await open("/postings");
    expect(tabs(p)).toEqual(["Found for you2412", "Added by you6", "Stopped by rules"]);
    p.answer("GET", LIST, counted("", (c) => { c.added_by = { poller: 40, you: 1 }; }));
    await fill("[data-search]", "lattice");
    await p.until(() => tabs(p!)[0] === "Found for you40");
    expect(tabs(p)[1]).toBe("Added by you");
    // Clear with a sort changed, so its read isn't one already kept: the filtered count never stands in for the whole
    await fill(".ps-sortby select", "company-asc");
    await p.idle();
    p.answer("GET", LIST, fixture(LIST));
    await click(button("Clear"));
    expect(tabs(p)[1]).not.toBe("Added by you1");
    await p.until(() => tabs(p!)[1] === "Added by you6");
    expect(tabs(p)[0]).toBe("Found for you2412");
  });

  it("hides it for a verdict too", async () => {
    p = await open("/postings");
    await click(p.all("[data-verdicts] .chip").find((c) => c.textContent!.startsWith("Apply"))!);
    await p.idle();
    expect(tabs(p)).toEqual(["Found for you2412", "Added by you", "Stopped by rules"]);
  });
});

describe("a row's state", () => {
  const waiting = (kind: string) => ({ id: 9, kind, kind_said: "", state: "queued", stopping: false, night: true,
                                       night_said: NIGHT }) as unknown as PostingRow["pending_job"];

  it("says it waits for the night run for a night tailor alone, a night review or revise leaving tailored", () => {
    const at = (state: PostingRow["state"], kind: string) =>
      stateWords({ state, triage_verdict: "apply", pending_job: waiting(kind) });
    expect(at("selected", "tailor_resume")).toBe(NIGHT);
    expect(at("tailored", "review_resume")).toBe("tailored");
    expect(at("tailored", "revise_resume")).toBe("tailored");
  });
});
