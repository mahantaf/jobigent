// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, Notes on a posting), in
// jsdom: the page left while a deleted note's Undo is open sends the DELETE and takes the toast away, so a page the
// browser kept for Back and Forward shows no Undo that does nothing; with nothing held, a toast stays.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { NOTE_WORDS, PostingNotes } from "../src/kit/Notes";
import { clearToasts, currentToast, toast } from "../src/kit/Toast";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NOTE = { id: 9, text: "Ask Priya first.", created_at: "2026-12-01T18:00:00Z", edited_at: null };
let root: Root;
let sent: [string, string][];

beforeEach(() => {
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    sent.push([init.method ?? "GET", url]);
    return answer({ posting_id: 1401, notes: [], note_count: 0 });
  }));
  const box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root.render(h(QueryClientProvider, { client: makeQueryClient() }, h(PostingNotes, { postingId: 1401, notes: [NOTE] }))));
});
afterEach(() => {
  act(() => root.unmount());
  act(() => clearToasts());
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

const hide = () => act(() => { window.dispatchEvent(new Event("pagehide")); });

describe("the page left", () => {
  it("while a deleted note's Undo is open sends its DELETE once and shows no Undo any more", async () => {
    act(() => document.querySelector<HTMLButtonElement>("[data-pnote-delete]")!.click());
    expect(currentToast()?.text).toBe(NOTE_WORDS.deleted);
    hide();
    expect(sent).toEqual([["DELETE", "/api/postings/1401/notes/9"]]);
    expect(currentToast()).toBeNull();
    await settle();
    hide();
    expect(sent.length).toBe(1);
  });

  it("with no delete held keeps the toast showing and sends nothing", () => {
    act(() => toast(NOTE_WORDS.saved));
    hide();
    expect(currentToast()?.text).toBe(NOTE_WORDS.saved);
    expect(sent).toEqual([]);
  });
});
