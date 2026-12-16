// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Compare; issue 471), in jsdom: Compare's
// rules and its tab from the fixtures: each kind of change marked where it prints on each page (a reworded bullet in
// its own place on each, a moved one at from and to); every change in every reply with its row and its mark, and a
// change with no mark caught; the changed words of a rewording; issue 449's matching rule; Done and Not done with why;
// the projected and not-measured lines; nothing changed; a refusal; no revised page waiting; Keep current and Use
// revised, what each sends and what follows. Recorded fixtures, no network: fetch answers from them.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { MemoryRouter } from "react-router";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import {
  type Compare, KEPT, NO_REVISED, NOTHING_CHANGED, USED, changedSpans, findOnce, marksOn, normal, placeKey, runsOn,
  unmarked,
} from "../src/pages/workspace/compare";
import { CompareTab } from "../src/pages/workspace/CompareTab";
import type { Read } from "../src/pages/workspace/model";
import { Toaster } from "../src/kit/Toast";
import main from "../sample/applications.{application_id}.compare.json";
import gone from "../sample/applications.{application_id}.compare@compare-gone.json";
import none from "../sample/applications.{application_id}.compare@compare-none.json";
import old from "../sample/applications.{application_id}.compare@compare-old.json";
import reviewed from "../sample/applications.{application_id}.compare@compare-reviewed.json";
import waiting from "../sample/applications.{application_id}@compare.json";
import revise from "../sample/applications.{application_id}@revise.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const C = (x: unknown) => x as unknown as Compare;
const R = (x: unknown) => x as unknown as Read;
const ALL = { main, reviewed, old, none } as const;
const FERNWAY = ["Experience", "Software Engineer, Fernway Systems"] as const;

let root: Root | null = null;
let box: HTMLElement | null = null;
let sent: { url: string; method: string }[] = [];
let answers: Record<string, () => Response> = {};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  sent = [];
  answers = { compare: () => json(main) };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = (init?.method ?? "GET").toUpperCase();
    sent.push({ url, method });
    if (url.endsWith("/compare")) return answers.compare!();
    if (url.endsWith("/use-revised") || url.endsWith("/keep-current")) return (answers.write ?? (() => json({})))();
    return json({ detail: "Not here." }, 404);                       // the PDFs: none here, so the pages are text
  }));
});

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

async function draw(read: Read, phone = false): Promise<HTMLElement> {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const client = makeQueryClient();
  await act(async () => {
    root!.render(h(MemoryRouter, null, h(QueryClientProvider, { client }, h(CompareTab, { read, phone }), h(Toaster))));
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
  return box;
}

const tab = (el: HTMLElement) => el.querySelector<HTMLElement>("[data-tab-body=compare]")!;

describe("Compare's marks", () => {
  it("puts each kind of change where it prints on each page", () => {
    const c = C(reviewed);
    const on = { current: marksOn(c, "current"), revised: marksOn(c, "revised") };
    const kinds = (m: Map<string, { mark: string }>) => [...m.entries()].map(([k, v]) => [JSON.parse(k), v.mark]);
    expect(kinds(on.current)).toEqual(expect.arrayContaining([
      [[...FERNWAY, 3], "moved"], [[...FERNWAY, 1], "reworded"], [[...FERNWAY, 2], "removed"],
      [["Projects", "Quillmark, an open source linter", 1], "reworded"]]));
    expect(on.current.size).toBe(4);                                         // no added bullet on the current page
    expect(kinds(on.revised)).toEqual(expect.arrayContaining([
      [[...FERNWAY, 1], "moved"], [[...FERNWAY, 2], "reworded"], [[...FERNWAY, 3], "added"],
      [["Projects", "Quillmark, an open source linter", 1], "reworded"]]));
    expect(on.revised.size).toBe(4);                                         // no removed bullet on the revised one
    // the reworded bullet's place differs on the two pages: first on the current page, second on the revised one
    expect(on.current.get(placeKey(...FERNWAY, 1))!.at).toBe(on.revised.get(placeKey(...FERNWAY, 2))!.at);
  });

  it("gives every change of every reply a mark, and catches one that has none", () => {
    for (const [name, c] of Object.entries(ALL)) expect([name, unmarked(C(c))]).toEqual([name, []]);
    const lost = structuredClone(C(main));
    lost.changes.push({ ...lost.changes[0]!, mark: "added", place: 9, said: "Added nowhere." });
    expect(unmarked(lost)).toEqual([lost.changes.length - 1]);
  });

  it("marks a rewording's changed words on each page, the other page's left out", () => {
    const f1 = C(reviewed).changes.find((c) => c.mark === "reworded")!;
    expect(runsOn(f1.runs, "current")!.map((r) => r.kind)).not.toContain("added");
    expect(runsOn(f1.runs, "revised")!.map((r) => r.kind)).not.toContain("removed");
    const revised = runsOn(f1.runs, "revised")!;
    const text = normal(f1.text!).text;
    const spans = changedSpans(revised);
    expect(spans.map(([a, b]) => text.slice(a, b))).toEqual(["minutes", "9"]);
    expect(runsOn(undefined, "current")).toBeNull();
  });

  it("matches a bullet as issue 449 decided: NFKC, case folded, × as x, only letters and digits, found once", () => {
    expect(normal("Cut CI 3× faster, roll-\nback’s ﬁne").text).toBe("cutci3xfasterrollbacksfine");
    expect(findOnce("abcabd", "abd")).toBe(3);
    expect(findOnce("abcabc", "abc")).toBeNull();                            // twice: no mark, never a guess
    expect(findOnce("abc", "zz")).toBeNull();
    expect(findOnce("abc", "")).toBeNull();
  });
});

describe("the Compare tab", () => {
  it("draws the count, both scores, every change with its row and its mark, and what was asked for", async () => {
    answers.compare = () => json(reviewed);
    const el = tab(await draw(R(waiting)));
    expect(el.querySelector("[data-count-said]")!.textContent).toBe(reviewed.count_said);
    expect(el.querySelector("[data-scores-said]")!.textContent).toBe("Current page 81.2, revised page 83.1.");
    expect(el.querySelector("[data-measured]")!.textContent).toContain("Factors not compared");
    const rows = el.querySelectorAll("[data-change-row]");
    expect(rows.length).toBe(reviewed.changes.length);
    reviewed.changes.forEach((c, i) => {
      expect(rows[i]!.textContent).toContain(c.said);
      const marked = el.querySelectorAll(`[data-text-page] [data-change="${i}"]`);
      expect(marked.length).toBe(c.mark === "added" || c.mark === "removed" ? 1 : 2);
    });
    expect(el.querySelectorAll("[data-text-page=current] del[data-word=removed]").length).toBeGreaterThan(0);
    expect(el.querySelectorAll("[data-text-page=revised] ins[data-word=added]").length).toBeGreaterThan(0);
    const asked = [...el.querySelectorAll<HTMLElement>("[data-asked]")];
    expect(asked.map((a) => a.dataset.asked)).toEqual(["done", "done", "done", "done", "not_done", "done"]);
    expect(asked[4]!.textContent).toContain("Why not: 'Designed an event pipeline in...' is no shorter on the revised page.");
    expect(asked[5]!.textContent).toContain('Your change: "Lead with the parallel test suite."');
    expect(el.textContent).not.toMatch(/\b[FTQ]\d\b/);                       // no bank ID on screen
    expect(el.textContent).not.toContain("—");
  });

  it("outlines a change's bullet on both pages while he points at its row", async () => {
    answers.compare = () => json(reviewed);
    const el = tab(await draw(R(waiting)));
    const row = el.querySelector<HTMLElement>("[data-change-row='0']")!;     // the moved bullet: on both pages
    act(() => row.focus());
    expect(el.querySelectorAll("[data-text-page] .cmp-on[data-change='0']").length).toBe(2);
    act(() => row.blur());
    expect(el.querySelectorAll("[data-text-page] .cmp-on").length).toBe(0);
  });

  it("says a page is projected, a revise not measured, nothing changed, and a refusal", async () => {
    let el = tab(await draw(R(waiting)));
    expect(el.querySelector("[data-scores-said]")!.textContent).toBe("Current page 81.2, revised page 84.0 projected.");
    expect(el.querySelector("[data-note]")!.textContent).toContain("no review has read this page yet");
    act(() => root!.unmount());
    answers.compare = () => json(old);
    el = tab(await draw(R(waiting)));
    expect(el.querySelector("[data-measured]")!.textContent).toBe("Effect not measured: this revise kept no earlier review.");
    expect(el.querySelector("[data-asked-kind=words]")!.getAttribute("data-asked")).toBe("not_done");
    act(() => root!.unmount());
    answers.compare = () => json(none);
    el = tab(await draw(R(waiting)));
    expect(el.querySelector("[data-count-said]")!.textContent).toBe("No bullet changed on the page.");
    expect(el.querySelector("[data-nothing-changed]")!.textContent).toBe(NOTHING_CHANGED);
    act(() => root!.unmount());
    answers.compare = () => json(gone.$refusal.body, gone.$refusal.status);
    el = tab(await draw(R(waiting)));
    expect(el.querySelector("[data-compare-error]")!.textContent).toContain(NO_REVISED);
  });

  it("asks nothing with no revised page waiting, and says so", async () => {
    const el = tab(await draw(R(revise)));
    expect(el.querySelector("[data-no-revised]")!.textContent).toBe(NO_REVISED);
    expect(sent.filter((s) => s.url.endsWith("/compare"))).toEqual([]);
  });

  it("Use revised and Keep current send their route, say what happened, and keep focus", async () => {
    const all = await draw(R(waiting));
    let el = tab(all);
    act(() => el.querySelector<HTMLButtonElement>("[data-use]")!.click());
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(sent.some((s) => s.method === "POST" && s.url === "/api/jobs/13/use-revised")).toBe(true);
    expect(el.querySelector("[data-chose=use]")!.textContent).toBe(USED);
    expect(document.activeElement).toBe(el.querySelector("[data-chose=use]"));
    expect(all.textContent).toContain(USED);                                  // the toast
    act(() => root!.unmount());

    el = tab(await draw(R(waiting)));
    act(() => el.querySelector<HTMLButtonElement>("[data-keep]")!.click());
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(sent.some((s) => s.method === "POST" && s.url === "/api/jobs/13/keep-current")).toBe(true);
    expect(el.querySelector("[data-chose=keep]")!.textContent).toBe(KEPT);
    act(() => root!.unmount());

    answers.write = () => json({ detail: "The revised page is gone." }, 409);  // a refusal: its sentence, the buttons stay
    const again = await draw(R(waiting));
    el = tab(again);
    act(() => el.querySelector<HTMLButtonElement>("[data-use]")!.click());
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(again.textContent).toContain("The revised page is gone.");
    expect(el.querySelector("[data-use]")).not.toBeNull();
    expect(el.querySelector("[data-chose]")).toBeNull();
  });

  it("on a phone lists the changes first and shows the pages as the switch, as text", async () => {
    const el = tab(await draw(R(waiting), true));
    const changed = el.querySelector("[data-changed]")!;
    const pages = el.querySelector("[data-pages]")!;
    expect(changed.compareDocumentPosition(pages) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(el.querySelector("[data-compare-view=one]")).not.toBeNull();
    expect(el.querySelectorAll("[data-stage] [data-text-page]").length).toBe(2);
    expect(el.querySelector("[data-side=current]")!.getAttribute("aria-hidden")).toBe("true");   // Revised first
    expect(el.querySelector("[data-open-tab]")).toBeNull();
  });
});
