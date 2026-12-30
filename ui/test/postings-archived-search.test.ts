// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md, "Elsewhere"), in
// jsdom on the page harness (ui/test/harness.ts), the list answered as the API filters it: the archived postings a search
// counts are the rows its link opens, a skipped and a blocked one included, and Archived hides both with no words.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { NO_FILTERS, listQuery } from "../src/pages/postings/model";
import { archivedQuery, countQuery } from "../src/pages/postings/places";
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

const ARCHIVED = { archived_at: "2026-11-18T09:00:00Z" };
// 1413, a skip, and 1414, a block, both the poller's and both archived here; 1701 to 1703, neither
const REJECTED: Json[] = fixture<Json>(LIST, "search").rows.map((r: Json) => ({ ...r, ...ARCHIVED }));
const OTHERS: Json[] = fixture<Json>(LIST, "archived").rows;

/** GET /api/postings over those five archived postings and, live, `live`: q, archived, added_by and hide_skip_blocked. */
const api = (live: Json[]) => (query: URLSearchParams): Json => {
  const base = fixture<Json>(LIST, "archived");
  const q = (query.get("q") ?? "").toLowerCase();
  const rows = (query.get("archived") === "true" ? [...OTHERS, ...REJECTED] : live).filter((r) =>
    `${r.company} ${r.title}`.toLowerCase().includes(q)
    && !(query.get("hide_skip_blocked") === "true" && ["skip", "blocked"].includes(r.triage_verdict)));
  const mine = rows.filter((r) => !query.has("added_by") || r.added_by === query.get("added_by"));
  const of = (key: string, value: string) => rows.filter((r) => r[key] === value).length;
  return { ...base, rows: mine, total: mine.length,
           counts: { ...base.counts, added_by: { poller: of("added_by", "poller"), you: of("added_by", "you") },
                     verdict: { skip: of("triage_verdict", "skip"), blocked: of("triage_verdict", "blocked") } } };
};
const ids = () => p!.all("tr[data-row]").map((r) => r.getAttribute("data-row"));
const verdict = (words: string) => p!.all("[data-verdicts] .chip").find((c) => c.textContent!.startsWith(words));

describe("an archived skipped posting, searched for by name", () => {
  it("is counted by Elsewhere's line and drawn after its link, and hides again once the words go", async () => {
    p = await open("/postings", (h) => h.answer("GET", LIST, api([])));
    await fill("[data-search]", "vantage");
    await p.until(() => p!.all('[data-place="archived-poller"]').length === 1);
    expect(p.text('[data-place="archived-poller"]')).toBe("2 archived in Found for you");
    await click(p.$('[data-place="archived-poller"]'));
    await p.until(() => ids().length === 2);
    expect(ids()).toEqual(["1413", "1414"]);
    expect(p.text('[data-row="1413"] .ps-verdict')).toBe("Skip");
    expect(p.text('[data-row="1413"] .ps-state')).toBe("skipped");
    expect(p.text('[data-row="1414"] .ps-verdict')).toBe("Blocked");
    expect(verdict("Skip")?.textContent).toBe("Skip1");
    await click(verdict("Skip")!);
    await p.idle();
    await fill("[data-search]", "");
    await p.until(() => ids().includes("1701"));
    await p.idle();
    expect(ids()).not.toContain("1413");
    expect(ids()).not.toContain("1414");
    expect(p.all("[data-verdicts] [aria-pressed=true]")).toEqual([]);       // Skip went with the words
  });

  it("is counted by the archived line of a search on All, and drawn after Show them", async () => {
    p = await open("/postings", (h) => h.answer("GET", LIST, api([{ ...REJECTED[0], id: 1, archived_at: null }])));
    await fill("[data-search]", "vantage");
    await p.until(() => p!.texts("[data-archived-too]")[0]?.startsWith('2 archived postings match "vantage" too.') === true);
    await click(p.$("[data-archived-too] a"));
    await p.until(() => ids().length === 2);
    expect(ids()).toEqual(["1413", "1414"]);
    await p.idle();
  });

  it("is asked for by one query, the count's and the list's", () => {
    const order = { sort: "fit", dir: "desc" } as const;
    const { sort: _s, dir: _d, page: _p, ...list } = listQuery("all", { ...NO_FILTERS, q: " x ", view: "archived" }, order, 1, 25, null);
    expect(countQuery("x", true)).toEqual(list);
    expect(archivedQuery("x")).toEqual(list);
  });
});
