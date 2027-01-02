// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; docs/console/workspace.md), in
// jsdom: what the user types on the Form tab and doesn't save is kept in this browser (issue 2368). Each box, an edit of a
// draft, the user's own answer, a parked question's answer, Redraft's note, the questions the user adds and the pasted form: typed,
// left and back; saved or sent, left and back; an answer that changed underneath; Cancel; a question removed; an
// application sent; and a browser that refuses storage. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { type ReactElement, act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient, queryOptions } from "../src/api/queries";
import { FormTab } from "../src/pages/workspace/FormTab";
import { ParkedAnswers } from "../src/pages/workspace/ParkedAnswers";
import {
  CHANGED_SINCE, NOT_SAVED, type Draft, answerBox, dropAllKept, keptOf, savedKept, typeKept,
} from "../src/pages/workspace/form";
import type { Read } from "../src/pages/workspace/model";
import fullRead from "../sample/applications.{application_id}@form-full.json";
import pasteRead from "../sample/applications.{application_id}@form-paste.json";
import parkedRead from "../sample/applications.{application_id}@form-parked.json";
import parkedJob from "../sample/jobs.{job_id}@form-parked.json";
import estimates from "../sample/estimates.json";
import activity from "../sample/activity.json";
import { open as openPage } from "./harness";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FULL = fullRead as unknown as Read;
const PASTE = pasteRead as unknown as Read;
const PARKED = parkedRead as unknown as Read;
const WORDS = "My own words, half written";

let root: Root | null = null;
let box: HTMLElement;
let refuse: string | null = null;                          // the words a write is refused with

function draw(read: Read, el: ReactElement = h(FormTab, { read })) {
  const client = makeQueryClient();
  client.setQueryData(queryOptions("job", { jobId: 4807 }).queryKey, parkedJob as never);
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const at = root;
  const render = (node: ReactElement) => act(() => at.render(h(QueryClientProvider, { client }, node)));
  render(el);
  return (next: Read) => render(h(FormTab, { read: next }));
}

function leave() {
  act(() => root?.unmount());
  root = null;
  box.remove();
}

const find = <T extends HTMLElement>(css: string) => box.querySelector<T>(css)!;
const click = async (css: string, within: ParentNode = box) => {
  await act(async () => within.querySelector<HTMLElement>(css)!.click());
  await settle();
};

function type(css: string, text: string) {
  const el = find<HTMLTextAreaElement | HTMLInputElement | HTMLSelectElement>(css);
  const proto = Object.getPrototypeOf(el) as object;
  act(() => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, text);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
}

/** The read with one drafted question changed. */
function withQuestion(read: Read, name: string, part: Partial<Draft>): Read {
  const next = structuredClone(read) as unknown as { form: { drafted: Draft[] } };
  next.form.drafted = next.form.drafted.map((q) => (q.name === name ? { ...q, ...part } : q));
  return next as unknown as Read;
}

const edited = (text: string) => ({ edit: { text, at: "2026-12-30T01:00:00Z" }, edit_said: "Your edit is saved" }) as unknown as Partial<Draft>;

beforeEach(() => {
  window.localStorage.clear();
  refuse = null;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if (url.endsWith("/api/estimates")) return answer(estimates);
    if (url.endsWith("/api/activity")) return answer(activity);
    if (url.includes("/api/jobs/") && init.method !== "POST") return answer(parkedJob);
    return init.method === "POST" && refuse !== null ? answer({ detail: refuse }, 409) : answer({ ok: true });
  }));
});

afterEach(() => {
  leave();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.querySelectorAll("dialog").forEach((d) => d.remove());
  window.localStorage.clear();
});

interface Case {
  readonly what: string;
  readonly read: Read;
  /** The part of the tab that holds the box, and the box in it. */
  readonly card: string;
  readonly at: string;
  /** What opens the box, for one that isn't always open. */
  readonly opens?: string;
  readonly go: string;
  /** Whether its button asks through the Ask first. */
  readonly asks: boolean;
}

const CASES: readonly Case[] = [
  { what: "an edit of a draft", read: FULL, card: "[data-q=hard_problem]", at: "[data-box] textarea", go: "[data-save-edit]", asks: false },
  { what: "his own answer", read: FULL, card: "[data-q=team]", at: "[data-box] textarea", go: "[data-save]", asks: false },
  { what: "a parked question's answer", read: PARKED, card: "[data-parked]", at: "[data-field=years_rust] input", go: "[data-save-answers]", asks: true },
  { what: "Redraft's note", read: FULL, card: "[data-q=hard_problem]", at: "[data-redraft-box] textarea", opens: "[data-redraft]", go: "[data-redraft-go]", asks: true },
  { what: "the questions he adds", read: FULL, card: "[data-add]", at: "textarea", go: "[data-add-go]", asks: true },
  { what: "the pasted form", read: PASTE, card: "[data-form-acts]", at: "[data-paste] textarea", go: "[data-draft]", asks: true },
];

describe.each(CASES)("$what", ({ read, card, at, opens, go, asks }) => {
  const field = `${card} ${at}`;
  const value = () => find<HTMLTextAreaElement>(field)?.value;
  const start = async () => {
    draw(read);
    if (opens) await click(`${card} ${opens}`);
  };
  const press = async () => {
    await click(`${card} ${go}`);
    if (asks) await click("[data-go]", document.querySelector("dialog")!);
  };

  it("is there when he leaves and comes back, and says it isn't saved", async () => {
    await start();
    expect(find(card).textContent).not.toContain(NOT_SAVED);
    type(field, WORDS);
    leave();
    draw(read);                                            // no click: a box with kept text is open
    expect(value()).toBe(WORDS);
    expect(find(`${card} [data-unsaved]`).textContent).toContain(NOT_SAVED);
    expect(find(card).querySelector("[data-changed]")).toBeNull();
  });

  it("is dropped once the API took it, and kept when it refused", async () => {
    await start();
    const was = value();
    type(field, WORDS);
    refuse = "Not now.";
    await press();
    leave();
    document.querySelectorAll("dialog").forEach((d) => d.remove());
    draw(read);
    expect(value()).toBe(WORDS);
    refuse = null;
    await press();
    expect(box.querySelector(`${card} [data-unsaved]`)).toBeNull();
    leave();
    draw(read);
    if (opens) await click(`${card} ${opens}`);
    expect(value()).toBe(was);
    expect(Object.keys(window.localStorage).filter((k) => k.startsWith("proof-form."))).toEqual([]);
  });

  it("goes back to what the box held on Cancel", async () => {
    await start();
    const was = value();
    type(field, WORDS);
    await click(`${card} [data-cancel-text]`);
    expect(value()).toBe(was);
    leave();
    draw(read);
    if (opens) await click(`${card} ${opens}`);
    expect(value()).toBe(was);
  });
});

describe("a saved answer that changed underneath", () => {
  it.each([["hard_problem", "a draft"], ["team", "a question he answers"]])("%s, %s: his text shows, the answer one tap away", async (name) => {
    draw(FULL);
    type(`[data-q=${name}] [data-box] textarea`, WORDS);
    leave();
    const redraw = draw(withQuestion(FULL, name, edited("Saved on the phone.")));
    const area = () => find<HTMLTextAreaElement>(`[data-q=${name}] [data-box] textarea`).value;
    expect(area()).toBe(WORDS);
    const fold = find(`[data-q=${name}] [data-changed]`);
    expect(fold.querySelector("summary")!.textContent).toBe(CHANGED_SINCE);
    expect(fold.querySelector(".ws-answer")!.textContent).toBe("Saved on the phone.");
    redraw(withQuestion(FULL, name, edited(WORDS)));       // saved elsewhere, the same words: nothing is unsaved
    expect(find(`[data-q=${name}]`).querySelector("[data-unsaved]")).toBeNull();
    redraw(withQuestion(FULL, name, edited("Another."))); // and they don't come back over a later answer
    expect(area()).toBe("Another.");
  });

  it("a parked question's draft: his text shows, the new draft one tap away", () => {
    draw(PARKED);
    type("[data-field=team] textarea", WORDS);
    leave();
    draw(withQuestion(PARKED, "team", { text: "A newer draft." }));
    expect(find<HTMLTextAreaElement>("[data-field=team] textarea").value).toBe(WORDS);
    expect(find("[data-field=team] [data-changed] .ws-answer").textContent).toBe("A newer draft.");
  });
});

it("shows the saved text until the read that holds it, never the one before", async () => {
  draw(FULL);
  type("[data-q=hard_problem] [data-box] textarea", WORDS);
  await click("[data-q=hard_problem] [data-save-edit]");
  expect(find<HTMLTextAreaElement>("[data-q=hard_problem] [data-box] textarea").value).toBe(WORDS);
  type("[data-q=hard_problem] [data-box] textarea", `${WORDS}, and more`);
  expect(find("[data-q=hard_problem]").querySelector("[data-unsaved]")).not.toBeNull();
  expect(find("[data-q=hard_problem]").querySelector("[data-changed]")).toBeNull();
});

it("keeps what he typed on while the save was on its way, from the saved text", () => {
  typeKept(302, "x", "one", "");
  typeKept(302, "x", "one two", "");
  savedKept(302, "x", "one");
  expect(keptOf(302, "x")).toEqual({ text: "one two", base: "one" });
});

it("keeps each application's and each question's text apart, a new paste's first question included", () => {
  typeKept(302, answerBox({ name: "pasted_1", label: "Why us?" }), WORDS, "");
  expect(keptOf(302, answerBox({ name: "pasted_1", label: "Your salary?" }))).toBeNull();
  expect(keptOf(30, answerBox({ name: "pasted_1", label: "Why us?" }))).toBeNull();
  typeKept(30, "add", "other", "");
  dropAllKept(30);
  expect([keptOf(30, "add"), keptOf(302, answerBox({ name: "pasted_1", label: "Why us?" }))?.text]).toEqual([null, WORDS]);
});

it("keeps the pasted form's cover letter tick with it", () => {
  draw(PASTE);
  act(() => find("[data-tick=cover]").click());
  leave();
  draw(PASTE);
  expect(find<HTMLInputElement>("[data-tick=cover]").checked).toBe(true);
});

it("follows a save made in another tab of the browser", () => {
  draw(FULL);
  type("[data-add] textarea", WORDS);
  window.localStorage.clear();
  act(() => { window.dispatchEvent(new StorageEvent("storage", { key: null })); });
  expect(find<HTMLTextAreaElement>("[data-add] textarea").value).toBe("");
});

it("keeps it in memory where the browser refuses storage", () => {
  vi.spyOn(window, "localStorage", "get").mockImplementation(() => { throw new Error("denied"); });
  draw(FULL);
  type("[data-q=team] [data-box] textarea", WORDS);
  leave();
  draw(FULL);
  expect(find<HTMLTextAreaElement>("[data-q=team] [data-box] textarea").value).toBe(WORDS);
  dropAllKept(FULL.id);
  expect(keptOf(FULL.id, answerBox({ name: "team", label: "" }))).toBeNull();
});

it("is dropped for the whole application once it is sent, whatever tab is open", async () => {
  typeKept(302, "add", WORDS, "");
  typeKept(303, "add", WORDS, "");
  draw(PASTE);
  const page = await openPage("/page/302/history", (p) => {
    p.answerFixture("GET", "/api/applications/{application_id}", "form-sent");
    p.answer("GET", "/api/applications/{application_id}/resume", {}, 404);
  });
  await page.until(() => keptOf(302, "add") === null);
  expect(keptOf(303, "add")?.text).toBe(WORDS);
  page.close();
});
