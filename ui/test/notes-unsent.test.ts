// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, A note not added yet), in
// jsdom, issue 2369: a note the user is typing, and one the user is editing, still there when its box is opened again, with "Not
// added yet.", each posting, application, note and item its own, until it is added, saved, cancelled or cleared; and
// each sent once, however often its button is clicked and even from a box opened again while it is on its way.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent } from "@testing-library/react";
import { createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { PostingNotes } from "../src/kit/Notes";
import { clearToasts, currentToast } from "../src/kit/Toast";
import { NOT_ADDED } from "../src/kit/unsent";
import { type Page, click, open } from "./harness";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NOTE = { id: 9, text: "Ask Priya first.", created_at: "2026-12-01T18:00:00Z", edited_at: null };
const NEW = "[data-pnote-new]";
const ADD = "[data-pnote-add]";
const EDIT = "[data-pnote='9'] [data-pnote-text]";

const $ = <E extends HTMLElement = HTMLElement>(selector: string) => document.querySelector<E>(selector);
const value = (selector: string) => $<HTMLTextAreaElement>(selector)!.value;
const type = (selector: string, words: string) => act(() => { fireEvent.change($(selector)!, { target: { value: words } }); });
const press = (selector: string) => act(() => { $(selector)!.click(); });

afterEach(() => {
  act(() => clearToasts());
  document.body.replaceChildren();
  vi.restoreAllMocks();
  window.localStorage.clear();
  vi.unstubAllGlobals();
});

describe("a posting's notes", () => {
  let root: Root | null = null;
  let sent: [string, string, unknown][];
  /** Each write's reply, held until the test lets it go. */
  let replies: ((body: unknown, status?: number) => void)[];

  beforeEach(() => {
    sent = [];
    replies = [];
    vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit = {}) => {
      sent.push([init.method ?? "GET", url, JSON.parse(String(init.body ?? "null"))]);
      return new Promise<Response>((land) => replies.push((body, status = 200) => land(answer(body, status))));
    }));
  });
  afterEach(close);

  function show(postingId = 1401) {
    const box = document.createElement("div");
    document.body.append(box);
    root ??= createRoot(box);
    act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(PostingNotes, { postingId, notes: [NOTE] }))));
  }
  function close() {
    act(() => root?.unmount());
    root = null;
  }
  const reply = async (n: number, body: unknown, status?: number) => {
    await act(async () => { replies[n]!(body, status); });
    await settle();
  };
  const kept = (text: string) => ({ posting_id: 1401, note_count: 1, notes: [{ ...NOTE, text }] });

  it("typed, closed and opened again keeps the text, Not added yet., until it is added", async () => {
    show();
    type(NEW, "They pay in April.");
    expect($("[data-unsent]")).toBeNull();
    close();
    show();
    expect(value(NEW)).toBe("They pay in April.");
    expect($("[data-unsent]")!.textContent).toBe(NOT_ADDED);
    expect($(NEW)!.getAttribute("aria-describedby")).toBe($("[data-unsent]")!.id);
    press(ADD);
    await reply(0, kept("They pay in April."));
    expect(value(NEW)).toBe("");
    expect($("[data-unsent]")).toBeNull();
    close();
    show();
    expect(value(NEW)).toBe("");
    expect($("[data-unsent]")).toBeNull();
    expect(sent).toHaveLength(1);
  });

  it("cleared by him is gone", () => {
    show();
    type(NEW, "Never mind");
    type(NEW, "");
    close();
    show();
    expect(value(NEW)).toBe("");
  });

  it("two postings each keep their own, the box moved from one to the other included", () => {
    show(1401);
    type(NEW, "For the first");
    show(1402);
    expect(value(NEW)).toBe("");
    type(NEW, "For the second");
    close();
    show(1401);
    expect(value(NEW)).toBe("For the first");
    show(1402);
    expect(value(NEW)).toBe("For the second");
  });

  it("clicked three times is sent once, and a refusal gives the button back with the text", async () => {
    show();
    type(NEW, "Once");
    act(() => { for (let i = 0; i < 3; i++) $(ADD)!.click(); });
    press(ADD);
    expect(sent).toEqual([["POST", "/api/postings/1401/notes", { text: "Once" }]]);
    expect($(ADD)!.getAttribute("aria-busy")).toBe("true");
    await reply(0, { detail: "This posting is archived." }, 409);
    expect(currentToast()?.text).toBe("This posting is archived.");
    expect($(ADD)!.getAttribute("aria-busy")).toBeNull();
    expect(value(NEW)).toBe("Once");
    press(ADD);
    expect(sent).toHaveLength(2);
    await reply(1, kept("Once"));
    expect(value(NEW)).toBe("");
  });

  it("opened again while its note is on its way is busy, and empties when it lands", async () => {
    show();
    type(NEW, "Slow");
    press(ADD);
    close();
    show();
    expect(value(NEW)).toBe("Slow");
    expect($(ADD)!.getAttribute("aria-busy")).toBe("true");
    press(ADD);
    expect(sent).toHaveLength(1);
    await reply(0, kept("Slow"));
    expect(value(NEW)).toBe("");
    expect($("[data-unsent]")).toBeNull();
    expect($(ADD)!.getAttribute("aria-busy")).toBeNull();
  });

  it("what he types while the note is on its way stays, still unsent", async () => {
    show();
    type(NEW, "First");
    press(ADD);
    type(NEW, "First, and more");
    await reply(0, kept("First"));
    expect(value(NEW)).toBe("First, and more");
    close();
    show();
    expect(value(NEW)).toBe("First, and more");
  });

  it("an edit opens again as he left it; Save sends it once, and Cancel drops it", async () => {
    show();
    press("[data-pnote-edit]");
    type(EDIT, "Ask Priya on Monday.");
    close();
    show();
    expect(value(EDIT)).toBe("Ask Priya on Monday.");
    expect($("[data-pnote='9'] [data-unsent]")!.textContent).toBe(NOT_ADDED);
    act(() => { $("[data-pnote-save]")!.click(); $("[data-pnote-save]")!.click(); });
    expect(sent).toEqual([["PUT", "/api/postings/1401/notes/9", { text: "Ask Priya on Monday." }]]);
    await reply(0, kept("Ask Priya on Monday."));
    expect($(EDIT)).toBeNull();
    expect($(".nb-note-text")!.textContent).toBe("Ask Priya on Monday.");
    press("[data-pnote-edit]");
    expect(value(EDIT)).toBe("Ask Priya on Monday.");
    expect($("[data-unsent]")).toBeNull();
    type(EDIT, "Changed my mind");
    press("[data-pnote-cancel]");
    close();
    show();
    expect($(EDIT)).toBeNull();
  });

  it("a browser that refuses storage still takes the note", async () => {
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => { throw new Error("denied"); });
    show();
    type(NEW, "No storage");
    press(ADD);
    await reply(0, kept("No storage"));
    expect(value(NEW)).toBe("");
  });
});

describe("on the pages", () => {
  let p: Page | null = null;
  afterEach(() => { p?.close(); p = null; });

  it("This is wrong opened again on an item holds his note, another item none, and Cancel drops it", async () => {
    const PHONE = "[data-wrong='profile:identity.phone']";
    const DIALOG = "dialog[data-k=wrong]";
    p = await open("/you", () => {}, PHONE);
    const page = p;
    const shut = async (how: string) => {
      await click([...page.all(`${DIALOG} button`)].find((b) => (b.getAttribute("aria-label") ?? b.textContent) === how)!);
      await page.until(() => page.all(DIALOG).length === 0);
    };
    await click(PHONE);
    type(`${DIALOG} textarea`, "The area code changed.");
    expect(page.text(`${DIALOG} .hint`)).not.toContain(NOT_ADDED);
    await shut("Close");
    await click("[data-wrong='answer:9']");
    expect(value(`${DIALOG} textarea`)).toBe("");
    await shut("Close");
    await click(PHONE);
    expect(value(`${DIALOG} textarea`)).toBe("The area code changed.");
    expect(page.text(`${DIALOG} .hint`)).toContain(NOT_ADDED);
    await shut("Cancel");
    await click(PHONE);
    expect(value(`${DIALOG} textarea`)).toBe("");
    expect(page.sent()).toEqual([]);
  });

  it("This is wrong clicked twice is kept once", async () => {
    p = await open("/you", () => {}, "[data-wrong='answer:9']");
    const page = p;
    page.answer("POST", "/api/you/notes", { id: 42, item: "answer:9", item_said: "a saved answer", place: "the answer bank",
                                            note: "Old", created_at: "2026-11-29T18:05:00Z", cleared_at: null });
    await click("[data-wrong='answer:9']");
    type("dialog[data-k=wrong] textarea", "Old");
    act(() => { for (let i = 0; i < 2; i++) $("dialog[data-k=wrong] [data-go]")!.click(); });
    await page.until(() => page.all("dialog[data-k=wrong]").length === 0);
    expect(page.sent()).toEqual([["POST", "/api/you/notes", { item: "answer:9", note: "Old" }]]);
  });

  it("an application's own new note stays when its drawer closes", async () => {
    const ROW = "[data-section=sent] tr[data-key='4'] td.first";
    p = await open("/applications", () => {}, ROW);
    const page = p;
    await click(ROW);
    await page.until(() => page.all("[data-new-note]").length === 1);
    type("[data-new-note]", "Onsite is in two rounds.");
    await click(".drawer button[aria-label=Close]");
    await page.until(() => page.all(".drawer").length === 0);
    await click(ROW);
    await page.until(() => page.all("[data-new-note]").length === 1);
    expect(value("[data-new-note]")).toBe("Onsite is in two rounds.");
    expect(page.text("[data-block=notes] [data-unsent]")).toBe(NOT_ADDED);
    expect(value(NEW)).toBe("");                                          // the posting's box beside it is its own
  });
});
