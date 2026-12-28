// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; issue 1911), with no browser: the
// reply's groups as the bar shows them, each kind under its own heading with the piece of text that was found as its
// second line, opening its place; what a word names the state of; what is kept in this browser; and the addresses of an
// item on You and of a notification.

import { afterEach, describe, expect, it, vi } from "vitest";
import kinds from "../sample/search@kinds.json";
import { itemOf, notificationOf, placeIn } from "../src/search/arrive";
import { NOTHING_KEPT, withChoice } from "../src/search/kept";
import { type Found, HEADINGS, TOP, find, keyOf } from "../src/search/results";

const FOUND = kinds as unknown as Found;
const shown = () => find("kubernetes", { everything: FOUND });
const rowsOf = (name: string) => shown().find((s) => s.name === name)?.rows.map((r) => r.item) ?? [];

describe("each kind of record", () => {
  it("has its heading, its rows with the text that was found, and its place", () => {
    const all = shown().flatMap((s) => s.rows.map((r) => r.item));
    for (const group of FOUND.groups) {
      for (const row of group.rows) {
        const said = row.snippet.map((p) => p.text).join("");
        const item = all.find((i) => "go" in i.run && i.run.go === row.open && (i.said === said || i.label === said));
        expect(item, `${row.kind} ${row.id}`).toMatchObject({ group: HEADINGS[group.kind] });
      }
    }
    expect(rowsOf("Saved answers")).toEqual([{ group: "Saved answers", label: "container experience", id: "answer 1",
      run: { go: "/you?at=answer:1" }, said: "Yes, Kubernetes for three years." }]);
    expect(rowsOf("Profile, facts and bullets").map((i) => i.note)).toEqual(["fact", "bullet"]);
  });

  it("keeps a page, a note and a job of one application apart, and an application once", () => {
    const keys = shown().flatMap((s) => s.rows.map((r) => r.key));
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toEqual(expect.arrayContaining(["application 2", "resume 2", "application_note 7", "job 9"]));
    expect(rowsOf("Pages and applications").find((i) => keyOf(i) === "application 2"))
      .toMatchObject({ note: "page 81.5", run: { go: "/page/2/form" }, said: "Why us? We moved every service to Kubernetes." });
    expect(rowsOf("Postings")[0]).toMatchObject({ note: "consider", said: "…who run Kubernetes at scale…" });
  });

  it("puts what a word names the state of before what only holds the word", () => {
    const pages = [...shown().filter((s) => s.name === TOP || s.name === "Pages and applications")].flatMap((s) => s.rows);
    const at = (key: string) => pages.findIndex((r) => r.key === key);
    expect(at("application 3")).toBeLessThan(at("application 2"));
    expect(pages[at("application 3")]!.item.said).toBe("Rejected Nov 20, 2026, sent Nov 3, 2026");
  });

  it("keeps no text of his in this browser", () => {
    const [kept] = withChoice(NOTHING_KEPT, "kubernetes", rowsOf("Notes")[0]!).recent;
    expect(kept).toEqual({ group: "Notes", label: "Quillon: Software Engineer", id: "application_note 7", run: { go: "/applications?open=2" } });
  });
});

describe("arriving at an item", () => {
  afterEach(() => document.body.replaceChildren());

  it("reads the page and the item from the address", () => {
    expect(placeIn("/you", "")).toBeNull();
    expect(placeIn("/postings", "?at=x")).toBeNull();
    document.body.innerHTML = '<div id="view"><ul><li id="it"><button data-wrong="fact:F1"></button></li></ul></div>';
    expect(placeIn("/you", "?at=fact:F1")!()!.id).toBe("it");
    expect(itemOf("fact:F2")).toBeNull();
  });

  it("presses Show more until the notification is drawn, never while it loads", () => {
    document.body.innerHTML = '<div id="view"><ul><li data-note="job:9:0"></li></ul><button data-show-more=""></button></div>';
    const more = document.querySelector("button")!;
    const press = vi.fn();
    more.addEventListener("click", press);
    expect(notificationOf("job:9:0")).not.toBeNull();
    expect(press).not.toHaveBeenCalled();
    expect(notificationOf("job:1:0")).toBeNull();
    expect(press).toHaveBeenCalledTimes(1);
    more.setAttribute("aria-busy", "true");
    expect(notificationOf("job:1:0")).toBeNull();
    expect(press).toHaveBeenCalledTimes(1);
  });
});
