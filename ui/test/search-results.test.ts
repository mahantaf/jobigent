// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; issue 1896), with no browser: how a name
// answers the words typed and in what order, the best match and the groups under it, the server's rows joining what the
// page found, every setting by its name and its line, and what is kept in this browser.

import { describe, expect, it } from "vitest";
import search from "../sample/search.json";
import read from "../sample/settings.json";
import { TABS } from "../src/pages/insights/model";
import type { SettingsRead } from "../src/pages/settings/model";
import { KEPT_KEY, NOTHING_KEPT, chosenFor, readKept, withChoice, writeKept } from "../src/search/kept";
import {
  EXACT, type Found, INITIALS, INSIDE, INSIGHTS_TABS, type Item, KNOWN_AS, MOST, OPENED, PAGES, START, type Sources, TOP, TYPO,
  WORD_START, find, keyOf, lettersOff, match,
} from "../src/search/results";
import { fromSettings } from "../src/search/settings";

const FOUND = search as unknown as Found;
const SETTINGS = fromSettings(read as unknown as SettingsRead);

const item = (label: string, words = ""): Item => ({ group: "Do", label, words, run: { go: `/${label}` } });
const rank = (label: string, query: string, words = "") => match(item(label, words), query);
const labels = (query: string, sources: Sources = {}) =>
  Object.fromEntries(find(query, sources).map((s) => [s.name, s.rows.map((r) => r.item.label)]));

describe("how a name answers the words", () => {
  it("ranks exact, start, a word's start, initials, inside, another word for it, then a typo", () => {
    expect(rank("Ramp", "ramp")).toBe(EXACT);
    expect(rank("Rampart", "ramp")).toBe(START);
    expect(rank("Old Ramp", "ramp")).toBe(WORD_START);
    expect(rank("Ramp: Applied AI Engineer", "aae")).toBe(INITIALS);
    expect(rank("Trampoline", "ramp")).toBe(INSIDE);
    expect(rank("Activity", "spend", "money spend")).toBe(KNOWN_AS);
    expect(rank("Activity", "pend", "money spend")).toBeNull();
    expect(rank("Settings", "setings")).toBe(TYPO);
    expect([EXACT, START, WORD_START, INITIALS, INSIDE, KNOWN_AS, TYPO]).toEqual([0, 1, 2, 3, 4, 5, 6]);
  });

  it("takes one letter wrong, missing, added or swapped from four letters, two from eight, and none below", () => {
    for (const typed of ["remp", "rmp1", "ram"]) expect(rank("Bolt Romp", typed), typed).toBe(typed === "remp" ? TYPO : null);
    for (const typed of ["quilon", "quilllon", "qiullon", "quellon"]) expect(rank("Quillon", typed), typed).toBe(TYPO);
    expect(rank("Quillon", "qiulon")).toBeNull();                        // two off, under eight letters
    expect(rank("Notifications", "notifcatoins")).toBe(TYPO);
    expect(rank("Notifications", "ntifcatoins")).toBeNull();             // three off
    expect(rank("You", "yuo")).toBeNull();
    expect(rank("Plan 2024", "2025")).toBeNull();                        // a number is never a typo
    expect(lettersOff("abcd", "abdc", 1)).toBe(1);
    expect(lettersOff("abcd", "badc", 2)).toBe(2);
  });

  it("needs every word, reads neither case nor accents, and takes the worst word's rank", () => {
    expect(rank("Café Société: Engineer", "CAFE societe")).toBe(START);
    expect(rank("Cafe", "café")).toBe(EXACT);
    expect(rank("Add a posting", "add  a pos")).toBe(START);
    expect(rank("Add a posting", "posting add")).toBe(WORD_START);
    expect(rank("Add a posting", "add company")).toBeNull();
    expect(rank("Anything", "  ")).toBeNull();
  });
});

describe("what the bar shows", () => {
  it("before he types, the last things he opened, their notes as they are now, or the pages", () => {
    expect(find("", {})).toEqual([{ name: "Go to", rows: PAGES.map((i) => ({ key: keyOf(i), item: i })) }]);
    const day = SETTINGS.find((s) => s.label === "Most to spend in a day")!;
    const { note, ...old } = day;
    const gone: Item = { group: "Postings", label: "Ramp: Engineer", run: { go: "/postings/9" } };
    expect(note).toBe("$12.00");
    expect(find("", { settings: SETTINGS, recent: [gone, old] }).map((s) => [s.name, s.rows.map((r) => r.item)]))
      .toEqual([[OPENED, [gone, day]]]);
  });

  it("puts the best over all kinds first, and at most five a group", () => {
    const some = labels("settings");
    expect(some[TOP]).toEqual(["Settings"]);
    expect(labels("posting", { settings: SETTINGS })[TOP]).toEqual(["Postings"]);
    const many = find("tokens", { settings: SETTINGS }).find((s) => s.name === "Settings and money")!;
    expect(many.rows).toHaveLength(MOST);
    expect(find("zzqx", {}).map((s) => s.rows.map((r) => r.item))).toEqual([[
      { group: "Search", label: 'Search postings for "zzqx"', note: "company and title", run: { go: "/postings?q=zzqx" } }]]);
  });

  it("names the pages' tabs, Postings' with its tab", () => {
    expect(INSIGHTS_TABS).toEqual(TABS);
    expect(find("stopped by", {})[0]!.rows[0]!.item).toMatchObject({ label: "Postings: Stopped by rules", run: { go: "/postings", tab: "rules" } });
    expect(find("kind of role", {})[0]!.rows[0]!.item.run).toEqual({ go: "/insights/kinds" });
  });

  it("puts what he chose before for the same words first among equals, never over a better match", () => {
    const [first, ...rest] = find("add", {}).flatMap((s) => s.rows).filter((r) => r.item.group === "Do");
    const second = rest[0]!;
    expect(first!.item.label).toBe("Add a posting");
    expect(find("add", { chosen: [second.key] })[0]!.rows[0]!.item.label).toBe("Add a company");
    const kinds = find("insights", {}).flatMap((s) => s.rows).find((r) => r.item.label === "Insights: By kind of role")!;
    expect(find("insights", { chosen: [kinds.key] })[0]!.rows[0]!.item.label).toBe("Insights");
  });

  it("finds a setting by a misspelled name and by its line, opening Settings at it", () => {
    expect(find("overnigt calls", { settings: SETTINGS })[0]!.rows[0]!.item)
      .toMatchObject({ label: "Overnight calls wait for the batch", run: { go: "/settings?at=batch" } });
    expect(labels("cooldown", { settings: SETTINGS })[TOP]).toEqual(["reapply cooldown days"]);
    expect(labels("half price", { settings: SETTINGS })["Settings and money"]).toContain("Overnight calls wait for the batch");
    const all = (read as unknown as SettingsRead).groups.flatMap((g) => g.rows).reduce((n, r) => n + ("knob" in r ? 1 : 4), 0);
    expect(SETTINGS).toHaveLength(all);
    expect(new Set(SETTINGS.map(keyOf)).size).toBe(all);
  });
});

describe("the server's rows", () => {
  const row = (id: number, company: string, title: string) => ({ id, application_id: null, resume_path: null, company, title,
    location: null, role_kind: null, review_score: null, triage_verdict: "apply" });
  const tonight = { ready: [row(1403, "Quillon", "Platform Engineer"), row(7, "Aquillon", "Baker")], almost: [], moving: [],
                    to_tailor: [], to_look: [] } as unknown as NonNullable<Sources["tonight"]>;

  it("join under what the page found, each once, one found only in its text last", () => {
    expect(labels("quillon", { tonight })).toEqual({ [TOP]: ["Quillon: Platform Engineer"], Postings: ["Aquillon: Baker"],
                                                     Search: ['Search postings for "quillon"'] });
    const after = find("quillon", { tonight, everything: FOUND });
    expect(after.map((s) => [s.name, s.rows.map((r) => r.item.label)])).toEqual([
      [TOP, ["Quillon"]], ["Pages and applications", ["Quillon: Software Engineer"]],
      ["Postings", ["Quillon: Platform Engineer", "Aquillon: Baker", "Quillon: Data Engineer",
                    "Marlow and Finch: Research Engineer, Language Models"]],
      ["Search", ['Search applications for "quillon"', 'Search postings for "quillon"']]]);
    expect(after.map((s) => s.all?.run)).toEqual([undefined, { go: "/applications?q=quillon" }, { go: "/postings?q=quillon" }, undefined]);
  });

  it("change no best match once he has moved the choice", () => {
    const held = { to: "/postings/7", top: "/postings/1403" };
    expect(labels("quillon", { tonight, everything: FOUND, held })).toMatchObject({
      [TOP]: ["Quillon: Platform Engineer"], Companies: ["Quillon"] });
  });

  it("never push the row he moved to out of its group", () => {
    const to = find("tokens", { settings: SETTINGS.slice().reverse() }).find((s) => s.name === "Settings and money")!.rows[4]!.key;
    const rows = find("tokens", { settings: SETTINGS, held: { to, top: null } }).find((s) => s.name === "Settings and money")!.rows;
    expect(rows).toHaveLength(MOST);
    expect(rows.map((r) => r.key)).toContain(to);
  });
});

describe("what is kept in this browser", () => {
  const store = (text: string | null = null) => {
    let kept = text;
    return { getItem: () => kept, setItem: (key: string, value: string) => { if (key === KEPT_KEY) kept = value; } };
  };

  it("keeps the last five opened, each once, with no note, and the choice for the words", () => {
    let kept = NOTHING_KEPT;
    for (const page of [...PAGES.slice(0, 6), PAGES[2]!]) kept = withChoice(kept, "", page);
    expect(kept.recent.map((i) => i.label)).toEqual(["Applications", "You", "Activity", "Insights", "Postings"]);
    expect(kept.chosen).toEqual([]);
    kept = withChoice(kept, " Café  ", { ...PAGES[0]!, note: "old" });
    kept = withChoice(kept, "cafe", PAGES[1]!);
    expect(kept.recent[1]).not.toHaveProperty("note");
    expect(chosenFor(kept, "CAFE")).toEqual([keyOf(PAGES[1]!), keyOf(PAGES[0]!)]);
    expect(chosenFor(kept, "caf")).toEqual([]);
    const box = store();
    writeKept(kept, box);
    expect(readKept(box)).toEqual(kept);
  });

  it("reads a store that is broken, foreign or refused as empty", () => {
    expect(readKept(store("{no"))).toEqual(NOTHING_KEPT);
    expect(readKept(store('{"recent":[1,{"label":"x"},{"group":"Do","label":"y","run":{"go":"https://x"}}],"chosen":[["a",[1]]]}')))
      .toEqual(NOTHING_KEPT);
    expect(readKept(null)).toEqual(NOTHING_KEPT);
  });
});
