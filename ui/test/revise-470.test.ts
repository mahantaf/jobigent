// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise; issue 470), in jsdom: the Revise
// tab's rules and each of its states from the fixtures: Fixes to send with their defaults, Other changes you can make
// (the rows that lower the score) with why the user might want each, the projected score and Gaps; the user's ticks and words kept
// across a refresh; Ask for fixes in its two forms; "Nothing to tick: ... Your change can still go."; no Revise at all,
// with Tailor again; a structural revise free; the question saying it replaces a waiting page; and a change the tailor
// refused shown above the box with the user's words still in it. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { Read } from "../src/pages/workspace/model";
import {
  ASK_NOT_SEND, ASK_SEND, CHANGE_LABEL, NOT_MADE, OTHER_HEAD, REMEMBERED, RUNNING, askForm, askLines, cantRun,
  nothingSent, nothingToTick, reviseBody, rowsKey, rowsOf, stateOf, structural, ticked, ticksDiffer, ticksOf, waitingLine,
} from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import sent from "../sample/applications.{application_id}@sent.json";
import askNotSend from "../sample/applications.{application_id}@revise-ask-not-send.json";
import askSend from "../sample/applications.{application_id}@revise-ask-send.json";
import asking from "../sample/applications.{application_id}@revise-asking.json";
import closed from "../sample/applications.{application_id}@revise-closed.json";
import main from "../sample/applications.{application_id}@revise-fixes.json";
import nothing from "../sample/applications.{application_id}@revise-nothing.json";
import refused from "../sample/applications.{application_id}@revise-refused.json";
import running from "../sample/applications.{application_id}@revise-running.json";
import waiting from "../sample/applications.{application_id}@revise-waiting.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const R = (x: unknown) => x as unknown as Read;
const ID = /\b(?:[BSXRFTQJLGU]\d+[a-z]?)\b/;

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(read: Read): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const client = makeQueryClient();
  act(() => root!.render(h(QueryClientProvider, { client }, h(ReviseTab, { read }))));
  return box;
}

function redraw(read: Read): void {
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(ReviseTab, { read }))));
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

const ticks = (el: HTMLElement) => [...el.querySelectorAll<HTMLInputElement>("[data-tick]")]
  .sort((a, b) => Number(a.dataset.tick) - Number(b.dataset.tick)).map((t) => t.checked);

describe("the rules", () => {
  it("splits the rows that lower the score from the fixes to send, and keeps the reply's defaults", () => {
    const f = R(main).fixes;
    const { send, other } = rowsOf(f);
    expect(send.map((r) => r.row.do)).toEqual(["Swap", "Add", "Move", "Rewrite"]);
    expect(other.map((r) => r.row.do)).toEqual(["Drop"]);
    expect(ticksOf(f)).toEqual([true, true, false, true, true]);
    expect(ticksDiffer(f, ticksOf(f))).toBe(false);                // as they started, a ticked rewrite included
    expect(ticksDiffer(f, [true, true, false, true, false])).toBe(true);
  });

  it("sends each ticked row's group, and a revise of moves, swaps, drops and adds with no words is structural", () => {
    const f = R(main).fixes;
    expect(ticked(f, [true, false, false, false, false])).toEqual([f.fixes[0]]);
    expect(structural(ticked(f, [true, true, true, true, false]), "")).toBe(true);
    expect(structural(ticked(f, [true, true, true, true, false]), "Lead with the deploy tool.")).toBe(false);
    expect(structural(ticked(f, ticksOf(f)), "")).toBe(false);     // a rewrite needs the model
    expect(structural([], "")).toBe(false);
    const body = reviseBody(R(main), f, [true, false, false, false, false], "  ");
    expect(body).toEqual({ posting_id: R(main).posting_id, fixes: [f.fixes[0]], change: null, replace_waiting: null });
  });

  it("asks first with what it sends, and says when it replaces a revised page already waiting", () => {
    expect(askLines(R(main).fixes, 2, "")).toEqual(["It sends 2 fixes."]);
    expect(askLines(R(main).fixes, 1, "Lead with it.")).toEqual(["It sends your change and 1 fix."]);
    const w = R(waiting).fixes;
    expect(waitingLine(w)).toBe("A revised page is waiting: page 84.0 projected. Revise here replaces it.");
    expect(askLines(w, 0, "Lead with it.")).toEqual([
      "It sends your change.", "A revised page is waiting (page 84.0 projected). Revising again replaces it, and that page is discarded."]);
    expect(reviseBody(R(waiting), w, [true, true], "").replace_waiting).toBe(13);
  });

  it("says why nothing can be ticked, or why no Revise runs, and what to do when nothing is sent", () => {
    expect(askForm(R(askSend).fixes)).toBe("send");
    expect(askForm(R(askNotSend).fixes)).toBe("not-send");
    expect(askForm(R(main).fixes)).toBeNull();
    expect(nothingToTick(R(nothing).fixes)).toBe(
      "Nothing to tick: this page's review is from before the review read every bullet; run Review again first. Your change can still go.");
    expect(nothingToTick(R(askSend).fixes)).toBeNull();
    expect(cantRun(R(closed).fixes)).toBe("Revise can't run: this page was written from facts; tailor it again instead.");
    expect(nothingSent(R(main).fixes, true)).toBe("Write your change or tick a fix");
    expect(nothingSent(R(nothing).fixes, false)).toBe("Write your change");
    expect(stateOf(R(sent), R(sent).fixes, false).state).toBe("sent");
    expect(stateOf(R(running), R(running).fixes, false).state).toBe("revising");
    expect(stateOf(R(asking), R(asking).fixes, false).state).toBe("asking");
    expect(stateOf(R(askSend), R(askSend).fixes, true).state).toBe("asking");
    expect(stateOf(R(closed), R(closed).fixes, false).state).toBe("closed");
    expect(stateOf(R(main), R(main).fixes, false).state).toBe("open");
  });

  it("keys the rows by what they are, so the same rows keep their ticks", () => {
    expect(rowsKey(R(main).fixes)).toBe(rowsKey(R(refused).fixes));
    expect(rowsKey(R(main).fixes)).not.toBe(rowsKey(R(waiting).fixes));
  });
});

describe("the tab", () => {
  it("draws Your change, Fixes to send, Other changes, the projected score and Gaps, with no ID", () => {
    const el = draw(R(main));
    expect(el.querySelector("[data-tab-body=revise]")!.getAttribute("data-revise")).toBe("open");
    expect(el.querySelector("[data-change] label")!.textContent).toBe(CHANGE_LABEL);
    expect(el.querySelectorAll("[data-row=send] [data-fix-row]").length).toBe(4);
    const other = el.querySelector("[data-row=other]")!;
    expect(other.querySelector("h3")!.textContent).toBe(OTHER_HEAD);
    expect(other.textContent).toContain("Why you might want it: A shorter page");
    expect(other.textContent).toContain("−1.8 points");
    expect(el.querySelector("[data-projected-score]")!.textContent).toBe("page 84.8 projected");
    expect(el.querySelector("[data-ticks-differ]")).toBeNull();     // nothing changed yet
    act(() => el.querySelector<HTMLInputElement>("[data-tick='1']")!.click());
    expect(el.querySelector("[data-ticks-differ]")).not.toBeNull();
    act(() => el.querySelector<HTMLInputElement>("[data-tick='1']")!.click());
    expect(el.querySelectorAll("[data-row=gaps] li").length).toBe(2);
    const swap = el.querySelector("[data-fix-row='0'] details")!;
    expect(swap.textContent).toContain("Going out:");
    expect(swap.textContent).toContain("Coming in:");
    const rewrite = el.querySelector("[data-fix-row='4'] details")!;
    expect(rewrite.textContent).toContain("Before:");
    expect(rewrite.textContent).toContain("After:");
    expect(ticks(el)).toEqual([true, true, false, true, true]);
    expect(ID.test(el.textContent!)).toBe(false);
    expect(el.textContent).not.toContain("—");
  });

  it("keeps his ticks and his words across a refresh", () => {
    const el = draw(R(main));
    const swap = el.querySelector<HTMLInputElement>("[data-tick='0']")!;
    act(() => swap.click());
    const area = el.querySelector<HTMLTextAreaElement>("[data-change] textarea")!;
    act(() => {
      const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
      set.call(area, "Lead with the deploy tool.");
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
    redraw(R(JSON.parse(JSON.stringify(main))));                  // the read again, the same rows
    expect(ticks(el)).toEqual([false, true, false, true, true]);
    expect(el.querySelector<HTMLTextAreaElement>("[data-change] textarea")!.value).toBe("Lead with the deploy tool.");
  });

  it("shows a change the tailor refused above the box, his words still in it, and his last ticks", () => {
    const el = draw(R({ ...refused, id: 901 }));                   // its own application: ticks are kept per page
    const said = el.querySelector("[data-not-made]")!;
    expect(said.textContent).toContain(NOT_MADE);
    expect(said.textContent).toContain("needs wording the bank doesn't hold");
    const area = el.querySelector<HTMLTextAreaElement>("[data-change] textarea")!;
    expect(area.value).toBe("Lead with the deploy tool and say it runs on Kubernetes.");
    expect(said.compareDocumentPosition(area) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(el.querySelector("[data-remembered]")!.textContent).toBe(REMEMBERED);
    expect(ticks(el)).toEqual([true, false, false, true, true]);
  });

  it("offers Ask for fixes in its two forms, its progress while it runs, and says a structural revise is free", () => {
    let el = draw(R(askSend));
    expect(el.querySelector("[data-ask-fixes=send]")!.textContent).toContain(ASK_SEND);
    expect(el.querySelector("[data-ask-fixes]")!.textContent).toContain("Your change can still go.");
    act(() => root?.unmount());
    el = draw(R(askNotSend));
    expect(el.querySelector("[data-ask-fixes=not-send]")!.textContent).toContain(ASK_NOT_SEND);
    act(() => root?.unmount());
    el = draw(R(asking));
    expect(el.querySelector("[data-asking-fixes] .job-words")!.textContent).toContain("Asking the review for this page's fixes");
    expect(el.querySelector("[data-ask-for-fixes]")).toBeNull();
    act(() => root?.unmount());
    el = draw(R(waiting));
    expect(el.querySelector("[data-waiting]")!.textContent).toContain("Revise here replaces it.");
    expect(el.querySelector("[data-free]")!.textContent).toContain("Free");
  });

  it("draws a sent page read only, a revise running, nothing to tick, and no Revise with Tailor again", () => {
    let el = draw(R(sent));
    expect(el.querySelector("[data-read-only]")!.textContent).toBe("Sent, so this page is read only.");
    expect(el.querySelector("textarea")).toBeNull();
    act(() => root?.unmount());
    el = draw(R(running));
    expect(el.querySelector("[data-revising] .job-words")!.textContent).toBe(RUNNING);
    act(() => root?.unmount());
    el = draw(R(nothing));
    expect(el.querySelector("[data-nothing-to-tick]")!.textContent).toContain("Your change can still go.");
    expect(el.querySelector("[data-change] textarea")).not.toBeNull();
    act(() => root?.unmount());
    el = draw(R(closed));
    expect(el.querySelector("[data-cant-run]")!.textContent).toContain("Revise can't run:");
    expect(el.querySelector("[data-tailor-again]")).not.toBeNull();
    expect(el.querySelector("textarea")).toBeNull();
  });

  it("prints hostile text as text", () => {
    const bad = "<img src=x onerror=alert(1)><b>bold</b>";
    const read = JSON.parse(JSON.stringify(refused)) as Read;
    const f = read.fixes as unknown as Record<string, unknown> & { rows: { why: string; bullet: string; full: { text: string }[] }[] };
    f.rows[0]!.why = bad;
    f.rows[0]!.bullet = bad;
    f.rows[0]!.full[0]!.text = bad;
    f.change_refused = bad;
    f.gap_lines = [bad];
    f.projection_said = bad;
    f.change = bad;
    const el = draw(R({ ...read, id: 902 }));
    expect(el.querySelector("img")).toBeNull();
    expect(el.querySelector("[data-fix-row] b + b, [data-reason] b")).toBeNull();
    expect(el.querySelector("[data-reason]")!.textContent).toBe(bad);
    expect(el.textContent!.split(bad).length - 1).toBeGreaterThanOrEqual(5);
    expect(el.querySelector<HTMLTextAreaElement>("[data-change] textarea")!.value).toBe(bad);
  });

  it("says what to do when nothing is ticked and no change is written, and sends nothing", () => {
    const el = draw(R(main));
    for (const t of el.querySelectorAll<HTMLInputElement>("[data-tick]")) if (t.checked) act(() => t.click());
    act(() => el.querySelector<HTMLButtonElement>("[data-send-revise]")!.click());
    expect(el.querySelector("[data-nothing-sent]")!.textContent).toBe("Write your change or tick a fix");
    expect(document.querySelector("dialog[data-k=ask][open]")).toBeNull();
  });
});
