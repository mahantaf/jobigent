// Implements docs/architecture.md §6 (Proof, the new interface: Add, Search and jump; issue 476): Add's rules with no
// browser (its address, the link's line, the refusals before sending, Tonight's option, the replies' words, the 409's
// matches, the draft), Search's results, and the frame's Ctrl K and Cmd K.

import { describe, expect, it } from "vitest";
import {
  type AddReply, DRAFT_KEY, EMPTY_DRAFT, NEED_NAMES, NOTHING, TOO_SHORT, addSearch, addedWords, checkLine, companyBody,
  pasteBody, postingBody, readAddress, readAsked, readCheck, readDraft, readMatches, readReply, tonightOption,
  unarchiveAsks, waitingLine, wantsFields, withoutAdd, writeDraft,
} from "../src/add/rules";
import { searchKey, searchKeyWords } from "../src/frame/keys";
import { ACTIONS, PAGES, found, fromTonight, results } from "../src/search/results";

const LONG = "x".repeat(200);
const UTC = "UTC";
const night = { on: true, budget: 6, next_start: "2026-11-24T06:00:00Z" };

function reply(part: Partial<AddReply>): AddReply {
  return { job_id: null, posting_id: null, created: null, blocked: null, pending: null, pending_said: null,
           unarchived: false, untriaged: null, when: null, tonight: null, not_started: null, skip_said: null, link_read: false, ...part };
}

describe("Add's address", () => {
  it("names a tab with its link and name, and is taken out whole", () => {
    expect(readAddress("?add=posting&url=https%3A%2F%2Fa.b%2Fjobs%2F1")).toEqual({ tab: "posting", url: "https://a.b/jobs/1", name: "" });
    expect(readAddress("?add=company&name=Ghostco")).toEqual({ tab: "company", url: "", name: "Ghostco" });
    expect(readAddress("?add=nope")).toBeNull();
    expect(readAddress("?q=ramp")).toBeNull();
    expect(withoutAdd("?q=ramp&add=company&name=X&url=y")).toBe("?q=ramp");
    expect(withoutAdd("?add=poll")).toBe("");
    expect(addSearch("?q=ramp&add=company", "poll")).toBe("?q=ramp&add=poll");
  });
});

describe("the link's check", () => {
  it("reads only a reply of the route's shape", () => {
    expect(readCheck({ kind: "posting", kind_said: null, ats: "lever" })).toEqual({ kind: "posting", kind_said: null, ats: "lever" });
    expect(readCheck({ kind: "elsewhere" })).toBeNull();
    expect(readCheck(null)).toBeNull();
  });

  it("says a posting's board, a board's line, and that a link is kept once a description is in", () => {
    expect(checkLine({ kind: "posting", kind_said: null, ats: "ashby" }, false))
      .toBe("Ashby posting: read from the board, no description needed.");
    expect(checkLine({ kind: "posting", kind_said: null, ats: "workday" }, true))
      .toBe("Workday posting: read from the board, no description needed. Your pasted text won't be used.");
    expect(checkLine({ kind: "board", kind_said: null, ats: "lever" }, true))
      .toBe("That's a company's job board, not one posting. Use Add company to follow it.");
    expect(checkLine({ kind: "other", kind_said: "This site can't be read.", ats: null }, false)).toBe("This site can't be read.");
    expect(checkLine({ kind: "linkedin", kind_said: null, ats: null }, true)).toBe("The link is kept for reference. Triage reads your text.");
  });

  it("offers Company, Title and Location only with a description and no posting's link", () => {
    expect(wantsFields(null, "", "text")).toBe(true);
    expect(wantsFields(null, "", "")).toBe(false);
    expect(wantsFields({ kind: "posting", kind_said: null, ats: "lever" }, "https://x", "text")).toBe(false);
    expect(wantsFields({ kind: "other", kind_said: null, ats: null }, "https://x", "text")).toBe(true);
  });
});

describe("what is refused before anything is sent", () => {
  const empty = { url: "", text: "", company: "", title: "", location: "" };
  const other = { kind: "other" as const, kind_said: null, ats: null };

  it("refuses nothing typed, a board, a site with no text, missing names and a short text", () => {
    expect(postingBody(empty, null, false)).toBe(NOTHING);
    expect(postingBody({ ...empty, url: "https://x" }, { kind: "board", kind_said: null, ats: "lever" }, false))
      .toBe("That's a company's job board, not one posting. Use Add company to follow it.");
    expect(postingBody({ ...empty, url: "https://x" }, other, false)).toBe("This site can't be read. Paste the job description too.");
    expect(postingBody({ ...empty, text: LONG }, null, false)).toBe(NEED_NAMES);
    expect(postingBody({ ...empty, text: "short", company: "A", title: "B" }, null, false)).toBe(TOO_SHORT);
  });

  it("sends a posting's link alone, and a pasted one with its names, Location and Add anyway", () => {
    expect(postingBody({ ...empty, url: " https://jobs.lever.co/a/1 ", text: LONG },
                       { kind: "posting", kind_said: null, ats: "lever" }, true)).toEqual({ url: "https://jobs.lever.co/a/1" });
    expect(postingBody({ url: "https://x", text: LONG, company: "A", title: "B", location: " NYC " }, other, true))
      .toEqual({ url: "https://x", jd_text: LONG, company_name: "A", title: "B", location: "NYC", allow_duplicate: true });
  });

  it("checks the pasted tailor and the company the same way", () => {
    expect(pasteBody({ text: LONG, company: "", title: "B", location: "", variant: "" })).toBe(NEED_NAMES);
    expect(pasteBody({ text: LONG, company: "A", title: "B", location: "", variant: "C" }))
      .toEqual({ jd_text: LONG, company_name: "A", title: "B", variant: "C" });
    expect(companyBody(" ", "")).toBe("Type the company's name.");
    expect(companyBody("Ramp", "ramp.com")).toBe("A link starts with http:// or https://.");
    expect(companyBody(" Ramp ", " https://ramp.com/careers ")).toEqual({ name: "Ramp", url: "https://ramp.com/careers" });
  });
});

describe("Tonight's option", () => {
  it("is Tonight alone until the night is known, off and no budget each with its line, else its hour", () => {
    expect(tonightOption(undefined, UTC)).toMatchObject({ enabled: true, label: "Tonight" });
    expect(tonightOption({ ...night, on: false }, UTC)).toMatchObject({ enabled: false, label: "Tonight: Nightly is off",
                                                                     why: "Nightly is off. Turn it on, or choose Now." });
    expect(tonightOption({ ...night, budget: null }, UTC)).toMatchObject({ enabled: false, label: "Tonight: no budget",
      why: "No nightly budget is set, so nothing runs overnight. Choose Now." });
    expect(tonightOption(night, UTC)).toMatchObject({ enabled: true, label: "Tonight, from 6:00 AM",
                                                      hint: "In the night's batch at half price, inside tonight's $6.00." });
  });
});

describe("the replies", () => {
  it("reads a reply with care", () => {
    expect(readReply({ job_id: 3, when: "later", pending: "queued", unarchived: true }))
      .toEqual(reply({ job_id: 3, pending: "queued", unarchived: true }));
  });

  it("says what will happen, with no posting number", () => {
    expect(addedWords(reply({ created: true, posting_id: 7 }), "tonight", "10:00 PM"))
      .toBe("Added. Tonight's run reads it from 10:00 PM. It shows under In motion on Tonight.");
    expect(addedWords(reply({ created: true, posting_id: 7 }), "now", null))
      .toBe("Added the posting. Not triaged yet: triage runs when you ask for it, or in tonight's run.");
    expect(addedWords(reply({ job_id: 5, created: true, when: "now", link_read: true }), "now", null))
      .toBe("Added. It is read from its board now. It shows under In motion on Tonight.");
    expect(addedWords(reply({ job_id: 5, created: true, link_read: true, when: "tonight", tonight: "2026-11-24T06:00:00Z" }), "tonight", null, UTC))
      .toBe("Added. It is read from its board now and triaged tonight from 6:00 AM. It shows under In motion on Tonight.");
    expect(addedWords(reply({ created: true, blocked: "It says \"U.S. Person\"." }), "tonight", null))
      .toBe("Added the posting, blocked: It says \"U.S. Person\".");
    expect(addedWords(reply({ created: false, job_id: 4, when: "now" }), "now", null)).toBe("Already in your postings, triage queued.");
    expect(addedWords(reply({ unarchived: true, job_id: 4 }), "now", null)).toBe("Brought back from the archive; triage queued.");
    expect(addedWords(reply({ unarchived: true, untriaged: true }), "now", null))
      .toBe("Brought back from the archive. Not triaged yet: triage runs when you ask for it, or in tonight's run.");
    expect(addedWords(reply({ unarchived: true }), "now", null)).toBe("Brought back from the archive; it stays expired.");
  });

  it("keeps a pending one's line, the API's words first", () => {
    expect(waitingLine(reply({ pending: "waiting" }))).toBe("Already being triaged: it waits for the night's batch.");
    expect(waitingLine(reply({ pending: "queued", pending_said: "Said here." }))).toBe("Said here.");
    expect(waitingLine(reply({ pending: "queued", when: "tonight", tonight: "2026-11-24T06:00:00Z" }), UTC))
      .toBe("It runs tonight from 6:00 AM.");
  });

  it("reads the 409's matches and its question", () => {
    const list = readMatches({ postings: [{ id: 2, company: "A", title: "B", state: "triaged", triage_verdict: null,
                                            added_by: "poller", archived: true, pending: null }, { id: "x" }] });
    expect(list).toEqual([{ id: 2, company: "A", title: "B", state: "triaged", triage_verdict: null, added_by: "poller",
                            archived: true, pending: null, copy_of: null }]);
    expect(readMatches({})).toBeNull();
    expect(unarchiveAsks({ added_by: "poller", state: "triaged" })).toBe(true);
    expect(unarchiveAsks({ added_by: "poller", state: "expired" })).toBe(false);
    expect(unarchiveAsks({ added_by: "you", state: "triaged" })).toBe(false);
    expect(readAsked({ confirm: "triage_posting", posting: { id: 4, title: "T", company: "C" } })).toEqual({ id: 4, company: "C", title: "T" });
    expect(readAsked({ postings: [] })).toBeNull();
  });
});

describe("the draft", () => {
  it("is kept while something is typed and dropped when nothing is", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v),
                      removeItem: (k: string) => void store.delete(k) };
    writeDraft({ ...EMPTY_DRAFT, posting: { ...EMPTY_DRAFT.posting, text: "typed" } }, storage);
    expect(readDraft(storage).posting.text).toBe("typed");
    writeDraft({ ...EMPTY_DRAFT, paste: { ...EMPTY_DRAFT.paste, variant: "C" } }, storage);
    expect(store.has(DRAFT_KEY)).toBe(false);
    store.set(DRAFT_KEY, "{broken");
    expect(readDraft(storage)).toEqual(EMPTY_DRAFT);
    expect(readDraft(null)).toEqual(EMPTY_DRAFT);
  });
});

describe("Search and jump", () => {
  it("opens on Ctrl K or Cmd K, and names its key by the platform", () => {
    expect(searchKey({ key: "k", ctrlKey: true, metaKey: false, altKey: false, shiftKey: false })).toBe(true);
    expect(searchKey({ key: "K", ctrlKey: false, metaKey: true, altKey: false, shiftKey: false })).toBe(true);
    expect(searchKey({ key: "k", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false })).toBe(false);
    expect(searchKey({ key: "k", ctrlKey: true, metaKey: false, altKey: false, shiftKey: true })).toBe(false);
    expect(searchKeyWords("MacIntel")).toBe("⌘K");
    expect(searchKeyWords("Linux x86_64")).toBe("Ctrl K");
  });

  it("finds by name and by words, every word typed", () => {
    expect(PAGES.map((p) => p.label)).toEqual(["Tonight", "Postings", "Applications", "Insights", "Activity", "You",
                                               "Settings", "Notifications"]);
    const activity = PAGES.find((p) => p.label === "Activity")!;
    expect(found(activity, "spend")).toBe(true);
    expect(found(activity, "SPEND night")).toBe(true);
    expect(found(activity, "spend poller")).toBe(false);
    expect(found(ACTIONS[0]!, "add post")).toBe(true);
  });

  it("lists the pages first with nothing typed, and ends a search with Search postings for", () => {
    const empty = results("", undefined);
    expect(empty.slice(0, 7).map((i) => i.label)).toEqual(["Tonight", "Postings", "Applications", "Insights", "Activity",
                                                           "You", "Settings"]);
    expect(empty.slice(-2).map((i) => i.label)).toEqual(["Add a posting", "Add a company"]);
    const spend = results("spend", undefined);
    expect(spend.map((i) => i.label)).toContain("Spent today, the day's limit and cost by step");
    expect(spend[spend.length - 1]).toEqual({ group: "Search", label: 'Search postings for "spend"', note: "company and title",
                                              run: { go: "/postings?q=spend" } });
  });

  it("makes Tonight's rows applications or postings, each once", () => {
    const row = (id: number, app: number | null, page: string | null) => ({
      id, application_id: app, resume_path: page, company: "Ramp", title: `Role ${id}`, location: null, role_kind: null,
      review_score: app ? 78.4 : null, triage_verdict: app ? "apply" : null,
    });
    const tonight = { ready: [row(1, 11, "a.pdf")], almost: [row(1, 11, "a.pdf")], moving: [row(2, null, null)],
                      to_tailor: [], to_look: [] } as unknown as Parameters<typeof fromTonight>[0];
    const { pages, postings } = fromTonight(tonight);
    expect(pages).toEqual([{ group: "Pages and applications", label: "Ramp: Role 1", words: " ", note: "page 78.4",
                             run: { go: "/page/11/review" } }]);
    expect(postings.map((p) => [p.label, p.note, p.run])).toEqual([["Ramp: Role 2", "not read yet", { go: "/postings/2" }]]);
  });
});
