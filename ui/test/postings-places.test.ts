// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md, "Where it is"; issue
// 1930), in jsdom on the page harness (ui/test/harness.ts): each state's words and its link, the chips with their counts
// and what a click asks, and how many archived postings a search on All matches too, with the link that lists them.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { NO_FILTERS, PLACES, type PostingRow, filtersQuery, moreOn, placeChips, stateLink, stateWords } from "../src/pages/postings/model";
import { type Page, click, fill, fixture, open } from "./harness";

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const LIST = "/api/postings";

let p: Page | null = null;
beforeEach(() => window.localStorage.setItem("proof.postings.list", "all"));
afterEach(() => {
  p?.close();
  p = null;
  window.localStorage.clear();
});

const row = (over: Partial<PostingRow>) => ({ state: "triaged", triage_verdict: "apply", pending_job: null,
                                              page_application_id: null, sent: false, ...over }) as PostingRow;
const night = { id: 9, kind: "tailor_resume", kind_said: "", state: "queued", stopping: false, night: true,
                night_said: "Waiting for the night run" } as unknown as PostingRow["pending_job"];

describe("a row's State", () => {
  it("says where each state's posting is, in plain words", () => {
    const said = PLACES.map(([state]) => stateWords(row({ state, triage_verdict: state === "rejected" ? "skip" : "apply" })));
    expect(said).toEqual(["not read", "read", "in the queue", "page ready", "sent", "skipped", "closed"]);
    expect(stateWords(row({ state: "rejected" }))).toBe("dropped by you");
    expect(stateWords(row({ state: "queued", pending_job: night }))).toBe("Waiting for the night run");
  });

  it("links to the page, to the application once sent, and nowhere with no page or while its words are another line's", () => {
    expect(stateLink(row({ state: "tailored", page_application_id: 408 }))).toBe("/page/408/review");
    expect(stateLink(row({ state: "expired", page_application_id: 408 }))).toBe("/page/408/review");
    expect(stateLink(row({ state: "applied", page_application_id: 407, sent: true }))).toBe("/applications?open=407");
    expect(stateLink(row({ state: "applied", page_application_id: 407 }))).toBe("/page/407/review");   // set by hand, never sent
    expect(stateLink(row({ state: "applied" }))).toBeNull();
    expect(stateLink(row({ state: "triaged" }))).toBeNull();
    expect(stateLink(row({ state: "rejected", page_application_id: 5 }))).toBeNull();
    expect(stateLink(row({ state: "queued", pending_job: night, page_application_id: 5 }))).toBeNull();
  });

  it("is drawn so on the page, its link named with its posting", async () => {
    p = await open("/postings");
    const link = (id: number) => p!.all(`[data-row="${id}"] [data-state-link]`)[0]?.getAttribute("href") ?? null;
    expect([link(1401), link(1407), link(1408)]).toEqual([null, "/applications?open=407", "/page/408/review"]);
    expect(p.text('[data-row="1401"] .ps-state')).toBe("read");
    expect(p.text('[data-row="1407"] .ps-state')).toBe("sent");
    expect(p.$('[data-row="1408"] [data-state-link]').getAttribute("aria-label")).toMatch(/^page ready: /);
  });
});

describe("Where it is", () => {
  const chips = () => p!.texts(".ps-chips-wide [data-places] .chip");
  const chip = (words: string) => p!.all(".ps-chips-wide [data-places] .chip").find((c) => c.textContent!.startsWith(words))!;

  it("draws no zero but the pressed one", () => {
    const counts = { ...fixture<Json>(LIST).counts, state: { queued: 2 } };
    expect(placeChips(counts, undefined).map((c) => c.value)).toEqual(["queued"]);
    expect(placeChips(counts, "applied").map((c) => [c.value, c.count, c.pressed])).toEqual([["queued", 2, false], ["applied", 0, true]]);
    expect(placeChips(undefined, undefined)).toEqual([]);
  });

  it("filters by the one pressed, lets it go, and never counts as one of More filters", async () => {
    p = await open("/postings");
    expect(chips()).toEqual(["Not read1362", "Read968", "In the queue12", "Page ready30", "Sent40"]);
    await click(chip("Page ready"));
    await p.until(() => p!.requests.some(([, path]) => path.includes("state=tailored")));
    await p.idle();
    expect(chip("Page ready").getAttribute("aria-pressed")).toBe("true");
    expect(p.text(".ps-chips-wide [data-more-button]")).toBe("More filters");
    await click(chip("Sent"));                                       // one at a time
    await p.until(() => p!.requests.some(([, path]) => path.includes("state=applied")));
    await click(chip("Sent"));
    expect(p.all(".ps-chips-wide [data-places] [aria-pressed=true]").length).toBe(0);
    await p.idle();
    expect(filtersQuery("you", { ...NO_FILTERS, facets: { state: "queued" } }))
      .toEqual({ added_by: "you", state: "queued", hide_skip_blocked: true });
    expect(moreOn({ ...NO_FILTERS, facets: { state: "queued", company: "Acme" } })).toBe(1);
  });
});

describe("a search on All", () => {
  const list = (archived: number) => (query: URLSearchParams) =>
    query.get("archived") === "true" ? { ...fixture<Json>(LIST, "archived"), total: archived } : fixture(LIST);
  const said = () => p!.texts("[data-archived-too]");
  const archivedAsks = () => p!.requests.map(([, path]) => path).filter((path) => path.includes("archived=true"));

  it("says how many archived postings match too, asked as its link lists them", async () => {
    p = await open("/postings", (q) => q.answer("GET", LIST, list(3)));
    expect(said()).toEqual([]);
    expect(archivedAsks()).toEqual([]);                              // no search: nothing more is read
    await fill("[data-search]", "a & b");
    await p.until(() => said()[0]?.startsWith('3 archived postings match "a & b" too.') === true);
    expect(new URLSearchParams(archivedAsks()[0]!.split("?")[1]).get("hide_skip_blocked")).toBe("true");
    await click(p.$("[data-archived-too] a"));
    await p.until(() => p!.all('[data-row="1701"]').length === 1);
    expect(p.where()).toBe("/postings?q=a%20%26%20b&view=archived");
    expect(p.$("[role=tab][aria-selected=true]").textContent).toContain("All");
    const view = new URLSearchParams(archivedAsks().at(-1)!.split("?")[1]);
    expect([view.get("q"), view.get("hide_skip_blocked"), view.has("added_by")]).toEqual(["a & b", "true", false]);
    expect(said()).toEqual([]);                                      // it is showing them
  });

  it("says when none match", async () => {
    p = await open("/postings", (q) => q.answer("GET", LIST, list(0)));
    await fill("[data-search]", "lattice");
    await p.until(() => said()[0] === 'No archived posting matches "lattice".');
    expect(p.all("[data-archived-too] a").length).toBe(0);
    await p.idle();
  });

  it("isn't drawn on the other tabs", async () => {
    window.localStorage.setItem("proof.postings.list", "poller");
    p = await open("/postings", (q) => q.answer("GET", LIST, list(3)));
    await fill("[data-search]", "lattice");
    await p.until(() => p!.requests.some(([, path]) => path.includes("q=lattice")));
    await p.idle();
    expect(said()).toEqual([]);
    expect(archivedAsks()).toEqual([]);
  });
});
