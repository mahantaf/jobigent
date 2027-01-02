// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; Tonight, Needs you's cards;
// issue 473), in jsdom: the Form tab's rules as plain functions (the head line, which section each question takes, the
// live count against a limit in words, characters and sentences, Redraft's and the earlier draft's rules, the parked
// fill's fields, the folded parts); and the tab drawn from its fixtures: every section in the plan's order, an edit
// saved as the user typed it and kept across a refresh, Redraft through the Ask with the user's edit's warning, Use the earlier
// draft, a close wording used only on the user's click, Paste and Draft's refusals, Add your own questions, Remove, and a
// sent application with no controls; and the parked fill's questions, answered through the Ask. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentToast } from "../src/kit/Toast";
import { FormTab } from "../src/pages/workspace/FormTab";
import {
  AT_SUBMIT_LINE, EARLIER_BACK, EDIT_LINE, FOR_YOU_LINE, KEPT_WORDING, NO_ADDED, NO_QUESTIONS, NOTHING_TO_DO,
  PENDING_LINE, REDRAFT_CONFIRM, type Draft, answersOf, bySection, capsOf, filledList, fromSaid, headLine, liveCount,
  parkedFields, parkedFill, redoes, sectionOf, sentenceCount, timeWords, wordCount,
} from "../src/pages/workspace/form";
import { ParkedAnswers } from "../src/pages/workspace/ParkedAnswers";
import type { JobRead } from "../src/api/planned";
import type { Read } from "../src/pages/workspace/model";
import fullRead from "../sample/applications.{application_id}@form-full.json";
import pendingRead from "../sample/applications.{application_id}@form-pending.json";
import sentRead from "../sample/applications.{application_id}@form-sent.json";
import goneRead from "../sample/applications.{application_id}@form-gone.json";
import pasteRead from "../sample/applications.{application_id}@form-paste.json";
import parkedRead from "../sample/applications.{application_id}@form-parked.json";
import parkedJob from "../sample/jobs.{job_id}@form-parked.json";
import estimates from "../sample/estimates.json";
import activity from "../sample/activity.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FULL = fullRead as unknown as Read;
const PENDING = pendingRead as unknown as Read;
const SENT = sentRead as unknown as Read;
const GONE = goneRead as unknown as Read;
const PASTE = pasteRead as unknown as Read;
const PARKED = parkedRead as unknown as Read;
const JOB = parkedJob as unknown as JobRead;
const q = (read: Read, name: string) => (read.form.drafted as unknown as Draft[]).find((d) => d.name === name)!;

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(node: ReturnType<typeof h>): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, node)));
  return box;
}

const tab = (read: Read) => draw(h(FormTab, { read }));

/** fetch answered by `reply`, each request kept as [path, method, body]. */
function stubFetch(reply: (url: string, method: string) => unknown = () => ({ ok: true })) {
  const sent: [string, string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    sent.push([url, method, init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    const answer = url.endsWith("/api/estimates") ? estimates : url.endsWith("/api/activity") ? activity : reply(url, method);
    return new Response(JSON.stringify(answer), { status: 200 });
  }));
  return sent;
}

function type(area: HTMLTextAreaElement | HTMLInputElement, text: string) {
  const proto = area instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  act(() => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(area, text);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function click(el: Element | null) {
  await act(async () => (el as HTMLElement).click());
}

async function settle() {
  for (let i = 0; i < 5; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
}

const posts = (sent: [string, string, unknown][]) => sent.filter(([, m]) => m !== "GET");

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  window.localStorage.clear();                           // what a test typed and didn't save (issue 2368)
  vi.unstubAllGlobals();
  document.querySelectorAll("dialog").forEach((d) => d.remove());
});

describe("the Form tab's rules", () => {
  it("words the head line with where and when, and a form not read as its line", () => {
    expect(timeWords("2026-11-28 09:12:00", "UTC")).toBe("Nov 28, 9:12 AM");
    expect(headLine(FULL.form, "UTC")).toBe(`Read from its page Nov 28, 9:12 AM: ${FULL.form.line}`);
    expect(headLine(PASTE.form, "UTC")).toBe(PASTE.form.line);
  });

  it("puts each question in its section", () => {
    expect(sectionOf(q(FULL, "team"))).toBe("yours");          // not drafted, no edit of the user's
    expect(sectionOf(q(FULL, "why_larkspur"))).toBe("written");
    const { yours, written } = bySection(FULL);
    expect(yours.map((d) => d.name)).toEqual(["team"]);
    expect(written.map((d) => d.name)).toEqual(["cover_letter", "why_larkspur", "hard_problem", "on_call"]);
  });

  it("counts a box live against every cap its limit states", () => {
    expect(capsOf("1 to 3 sentences, at most 60 words")).toEqual([
      { unit: "sentences", min: 1, max: 3 }, { unit: "words", min: null, max: 60 }]);
    expect(capsOf("no limit stated, drafted to 250 to 300 words")).toEqual([{ unit: "words", min: 250, max: 300 }]);
    expect(capsOf("at most 500 characters")).toEqual([{ unit: "characters", min: null, max: 500 }]);
    expect([wordCount("  one two  three "), sentenceCount("One. Two? Three"), sentenceCount("U.S. based.")])
      .toEqual([3, 3, 1]);
    expect(liveCount("One two three.", "at most 150 words")).toEqual({ said: "3 of at most 150 words", over: false });
    expect(liveCount("One. Two. Three. Four.", "1 to 3 sentences, at most 60 words"))
      .toEqual({ said: "4 of 1 to 3 sentences, 4 of at most 60 words", over: true });
    expect(liveCount("a b", undefined)).toEqual({ said: "2 words", over: false });
  });

  it("offers Redraft and the earlier draft only on an unsent, open application", () => {
    expect([redoes(FULL), redoes(SENT), redoes(GONE)]).toEqual([true, false, false]);
  });

  it("reads the parked fill and its fields, and answers only what he filled", () => {
    expect(parkedFill(PARKED)).toBe(4807);
    expect(parkedFill(FULL)).toBeNull();
    expect(parkedFields(JOB).map((f) => f.name)).toEqual(["years_rust", "team"]);
    expect(parkedFields({ result: { field: "salary", detail: { label: "Salary?", kind: "input" } } }))
      .toEqual([{ name: "salary", label: "Salary?", kind: "input", options: null, why: null }]);
    expect(parkedFields(null)).toEqual([]);
    expect(answersOf({ a: " 3 ", b: "  " })).toEqual({ a: "3" });
  });

  it("lists what was answered from what he said and everything that gets filled", () => {
    expect(fromSaid(FULL)).toEqual([{ label: "Preferred first name", answer: "Sam", said: "Answered from your saved answer." }]);
    const filled = filledList(FULL);
    expect(filled.usual).toBe("14 usual fields your profile answers.");
    expect(filled.rows.find((r) => r.label.startsWith("Why"))!.by).toBe("Your edit.");
    expect(filled.rows.find((r) => r.label.startsWith("What do you"))!.by).toBe("Nothing yet.");
  });
});

describe("the Form tab, drawn", () => {
  it("draws every section in the plan's order", () => {
    const el = tab(FULL);
    const order = [...el.querySelectorAll("[data-tab-body=form] > *")].map((e) => {
      const d = (e as HTMLElement).dataset;
      return d.formLine !== undefined ? "line" : d.yoursToDo !== undefined ? "yours" : d.written !== undefined ? "written"
        : d.where !== undefined ? "where" : d.formActs !== undefined ? "acts" : d.add !== undefined ? "add"
        : d.folded !== undefined ? "folded" : d.noteLine !== undefined ? "note" : e.tagName;
    });
    expect(order).toEqual(["line", "note", "yours", "written", "where", "acts", "add", "folded"]);
    const yours = el.querySelector("[data-yours-to-do]")!;
    expect(yours.querySelector("[data-flags]")!.textContent).toContain("Have you worked for Larkspur Health before?");
    expect(yours.querySelector("[data-card=not-drafted][data-q=team]")).not.toBeNull();
    expect(yours.querySelector("[data-for-you]")!.textContent).toContain(FOR_YOU_LINE);
    expect(yours.querySelector("[data-ai-line]")!.textContent).toBe(
      "This question is aimed at AI tools, so it's yours to answer or leave blank.");
    expect(yours.querySelector("[data-at-submit]")!.textContent).toContain(AT_SUBMIT_LINE);
    expect(yours.querySelector("[data-at-submit]")!.textContent).toContain("I agree to the processing of my data");
    expect(yours.querySelector("[data-saved-answer]")!.textContent).toBe("Answered from your saved answer. Sam");
    const written = el.querySelector("[data-written]")!;
    expect(written.querySelector("[data-q=hard_problem] [data-failed]")!.textContent)
      .toBe("Didn't pass: It runs to 4 sentences; the limit is 3.");
    expect(written.querySelector("[data-q=hard_problem] [data-flagged] mark")!.textContent).toBe("Failures dropped to one in two hundred.");
    expect(written.querySelector("[data-q=hard_problem] [data-second-read]")).not.toBeNull();
    expect(written.querySelector("[data-q=hard_problem] [data-count]")!.hasAttribute("data-over")).toBe(true);
    expect(written.querySelector("[data-edit-line]")!.textContent).toBe(EDIT_LINE);
    expect(written.querySelector("[data-q=on_call] [data-remove]")).not.toBeNull();   // a question the user added
    expect(written.querySelector("[data-q=why_larkspur] [data-saved]")!.textContent).toBe("Your edit is saved");
    expect((written.querySelector("[data-q=why_larkspur] textarea") as HTMLTextAreaElement).value)
      .toBe(q(FULL, "why_larkspur").edit!.text);                // the user's edit, not the draft
    expect(el.querySelector("[data-pending]")).toBeNull();
  });

  it("counts as he types, saves his edit as he typed it, and keeps it through a refresh", async () => {
    const sent = stubFetch(() => ({ question: "cover_letter", edit: null, edit_said: "Your edit is saved" }));
    const el = tab(FULL);
    const card = el.querySelector("[data-q=cover_letter]")!;
    const save = card.querySelector("[data-save-edit]") as HTMLButtonElement;
    expect(save.disabled).toBe(true);                           // nothing changed yet
    type(card.querySelector("textarea")!, "Short and mine.  ");
    expect(card.querySelector("[data-count]")!.textContent).toBe("3 of 250 to 300 words");
    expect(save.disabled).toBe(false);
    await click(save);
    await settle();
    expect(posts(sent)).toEqual([["/api/applications/302/form/answer", "POST",
                                  { question: "cover_letter", answer: "Short and mine.  " }]]);
    expect(currentToast()?.text).toBe("Your edit is saved");
    act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(FormTab, { read: { ...FULL } }))));
    expect((card.querySelector("textarea") as HTMLTextAreaElement).value).toBe("Short and mine.  ");
  });

  it("redrafts through the Ask, saying his edit goes, and brings the earlier draft back", async () => {
    const sent = stubFetch(() => FULL.form);
    const el = tab(FULL);
    const card = el.querySelector("[data-q=why_larkspur]")!;
    await click(card.querySelector("[data-redraft]"));
    type(card.querySelector("[data-redraft-box] textarea")!, "Say more about the clinics.");
    await click(card.querySelector("[data-redraft-go]"));
    await settle();
    const dialog = document.querySelector("dialog[data-k=ask]")!;
    expect(dialog.textContent).toContain(REDRAFT_CONFIRM);
    expect(dialog.textContent).toContain("Redrafting replaces your edit with a new draft, and your edit is not kept.");
    expect(posts(sent)).toEqual([]);                             // nothing goes before the user's yes
    await click(dialog.querySelector("[data-go]"));
    await settle();
    expect(posts(sent)[0]![0]).toBe("/api/applications/302/form/redraft");
    expect(posts(sent)[0]![2]).toMatchObject({ key: "why_larkspur", note: "Say more about the clinics.", replace_edit: true });
    await click(card.querySelector("[data-earlier] summary"));
    await click(card.querySelector("[data-use-earlier]"));
    await settle();
    expect(posts(sent)[1]).toEqual(["/api/applications/302/form/earlier", "POST", { key: "why_larkspur" }]);
    expect(currentToast()?.text).toBe(EARLIER_BACK);
  });

  it("waits while a form job runs, and shows no Redraft once sent or closed", () => {
    let el = tab(PENDING);
    expect(el.querySelector("[data-pending]")!.textContent).toBe(PENDING_LINE);
    expect((el.querySelector("[data-q=why_larkspur] [data-redraft]") as HTMLButtonElement).disabled).toBe(true);
    expect((el.querySelector("[data-read-form]") as HTMLButtonElement).disabled).toBe(true);
    act(() => root?.unmount());
    el = tab(GONE);
    expect(el.querySelector("[data-redraft]")).toBeNull();
    expect(el.querySelector("[data-use-earlier]")).toBeNull();
    expect(el.querySelector("[data-paste]")).toBeNull();
    expect(el.querySelector("[data-add]")).toBeNull();
    expect(el.querySelector("[data-draft]")).toBeNull();
  });

  it("shows a sent application whole, with no controls", () => {
    const el = tab(SENT);
    expect(el.querySelector("[data-written]")).not.toBeNull();
    expect(el.querySelector("[data-yours-to-do]")).not.toBeNull();
    for (const sel of ["textarea", "input", "select", "[data-redraft]", "[data-use-earlier]", "[data-read-form]",
                       "[data-draft]", "[data-add]", "[data-remove]", "[data-use-it]", "[data-save]"]) {
      expect(el.querySelector(sel), sel).toBeNull();
    }
    expect(el.querySelector("[data-q=why_larkspur] [data-text]")!.textContent).toBe(q(SENT, "why_larkspur").edit!.text);
  });

  it("offers a close wording and keeps it only on his click", async () => {
    const sent = stubFetch(() => ({}));
    const el = tab(FULL);
    const offer = el.querySelector("[data-offer='7']")!;
    expect(offer.textContent).toContain('You answered "Website" to a close wording. Use it here too?');
    expect(posts(sent)).toEqual([]);
    await click(offer.querySelector("[data-use-it]"));
    await settle();
    expect(posts(sent)).toEqual([["/api/answers/7/wordings", "POST", { wording: "Personal website or portfolio" }]]);
    expect(currentToast()?.text).toBe(KEPT_WORDING);
  });

  it("refuses an empty paste and an empty add, and drafts the pasted questions through the Ask", async () => {
    const sent = stubFetch(() => ({ job_id: 1, form: PASTE.form }));
    const el = tab(PASTE);
    expect(el.querySelector("[data-yours-to-do] [data-nothing]")!.textContent).toBe(NOTHING_TO_DO);
    await click(el.querySelector("[data-draft]"));
    expect(el.querySelector("[data-acts-error]")!.textContent).toBe(NO_QUESTIONS);
    await click(el.querySelector("[data-add-go]"));
    expect(el.querySelector("[data-add]")!.textContent).toContain(NO_ADDED);
    type(el.querySelector("[data-paste] textarea")!, "Why us?\nWhat would you build first?");
    await click(el.querySelector("[data-tick=cover]"));
    await click(el.querySelector("[data-draft]"));
    await settle();
    await click(document.querySelector("dialog[data-k=ask] [data-go]"));
    await settle();
    expect(posts(sent)).toEqual([["/api/applications/302/form/paste", "POST",
                                  { questions: "Why us?\nWhat would you build first?", cover_letter: true }]]);
  });

  it("adds his own questions through the Ask, and removes one he added", async () => {
    const sent = stubFetch((url, method) => (method === "DELETE" ? FULL.form : { job_id: 9, form: FULL.form, not_added: [], said: null }));
    const el = tab(FULL);
    type(el.querySelector("[data-add] textarea")!, "How do you like to get feedback?");
    await click(el.querySelector("[data-tick=required]"));
    await click(el.querySelector("[data-add-go]"));
    await settle();
    await click(document.querySelector("dialog[data-k=ask] [data-go]"));
    await settle();
    expect(posts(sent)).toEqual([["/api/applications/302/form/add", "POST",
                                  { questions: "How do you like to get feedback?", required: true }]]);
    expect(currentToast()?.text).toBe("Drafting your questions.");
    await click(el.querySelector("[data-q=on_call] [data-remove]"));
    await settle();
    expect(posts(sent)[1]).toEqual(["/api/applications/302/form/fields/on_call", "DELETE", undefined]);   // no body (issue 700)
  });
});

describe("the parked fill's questions", () => {
  it("draws each with its control, why, the posting's part and the live count, and saves through the Ask", async () => {
    const sent = stubFetch((url) => (url.includes("/api/jobs/4807") ? JOB : PARKED));
    let done = 0;
    const el = draw(h(ParkedAnswers, { jobId: 4807, applicationId: 302, company: "Larkspur Health", read: PARKED,
                                       onDone: () => { done += 1; } }));
    await settle();
    const team = el.querySelector("[data-field=team]")!;
    expect(team.querySelector("[data-refers]")!.textContent).toContain("a team of six");
    type(team.querySelector("textarea")!, "Careful reviews.");
    expect(team.querySelector("[data-count]")!.textContent).toBe("2 of at most 150 words");
    expect(team.querySelector("[data-draft-one]")).not.toBeNull();   // a question the form drafts
    const rust = el.querySelector("[data-field=years_rust]")!;
    expect(rust.querySelector("[data-why]")!.textContent).toContain("Your profile has no answer");
    expect((rust.querySelector("input") as HTMLInputElement).value).toBe("");   // never assumed
    await click(rust.querySelector("[data-use-it]"));
    await settle();
    expect((rust.querySelector("input") as HTMLInputElement).value).toBe("3");  // on the user's click
    await click(el.querySelector("[data-save-answers]"));
    await settle();
    expect(document.querySelector("dialog[data-k=ask]")!.textContent).toContain("Answer and run the form fill again for Larkspur Health?");
    await click(document.querySelector("dialog[data-k=ask] [data-go]"));
    await settle();
    const answer = posts(sent).find(([p]) => p === "/api/jobs/4807/answer")!;
    expect(answer[2]).toMatchObject({ answers: { years_rust: "3", team: "Careful reviews." } });
    expect(currentToast()?.text).toBe("Answered 2. The fill runs again.");
    expect(done).toBe(1);
  });

  it("takes a box's text from the newest read until he types, so a paid draft lands in it", async () => {
    stubFetch(() => JOB);
    const drafted = (text: string | null) => ({ ...PARKED, form: { ...PARKED.form, drafted: (PARKED.form.drafted as unknown as Draft[])
      .map((d) => (d.name === "team" ? { ...d, text, words: text ? text.split(" ").length : undefined } : d)) } }) as unknown as Read;
    const node = (read: Read) => h(QueryClientProvider, { client }, h(ParkedAnswers, { jobId: 4807, applicationId: 302, company: null, read }));
    const client = makeQueryClient();
    box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
    act(() => root!.render(node(drafted(null))));
    await settle();
    const area = () => box!.querySelector("[data-field=team] textarea") as HTMLTextAreaElement;
    expect(area().value).toBe("");
    act(() => root!.render(node(drafted("A team that writes things down."))));   // the draft the user paid for, read again
    expect(area().value).toBe("A team that writes things down.");
    type(area(), "A team that reviews carefully.");
    act(() => root!.render(node(drafted("Another draft."))));
    expect(area().value).toBe("A team that reviews carefully.");              // the user's text stays
  });

  it("refuses to save with nothing answered", async () => {
    stubFetch(() => JOB);
    const el = draw(h(ParkedAnswers, { jobId: 4807, applicationId: 302, company: null, read: PARKED }));
    await settle();
    await click(el.querySelector("[data-save-answers]"));
    expect(el.querySelector("[data-answer-error]")!.textContent).toBe("Answer at least one question first.");
    expect(document.querySelector("dialog[data-k=ask][open]")).toBeNull();
  });
});
