// Implements docs/architecture.md §2.6 (The form questions, The writer's marks) and §6 (Proof, the new interface: The
// workspace, Form; issue 713), in jsdom: which card each written question takes; the "Yours to answer" sentence for
// every reason, with the words the user's material can't cover; the research state beside a company reason and on YC's card;
// "About the company only" and "Part of this is yours"; the chosen topic and its close second, the interest and the
// section that decided; the link line; YC's card first, its Copy taking the text alone; the box saving the user's text as the user
// typed it; a withdrawn draft folded; and a sent form with no box. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentToast } from "../src/kit/Toast";
import { FormTab } from "../src/pages/workspace/FormTab";
import {
  COPIED, LINK_LINE, MARKS, REASONS, YC_LINE, YC_TITLE, YOURS_TITLE, type WrittenQuestion, cardOf, copyText,
  interestLine, markOf, ordered, reasonLine, researchLine, showsResearch, topicLine, wordsLine,
} from "../src/pages/workspace/marks";
import type { Read } from "../src/pages/workspace/model";
import marksRead from "../sample/applications.{application_id}@form-marks.json";
import ycThin from "../sample/applications.{application_id}@form-yc-thin.json";
import base from "../sample/applications.{application_id}.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const MARKS_READ = marksRead as unknown as Read;
const YC_THIN = ycThin as unknown as Read;
const drafted = (read: Read) => read.form.drafted as unknown as WrittenQuestion[];
const byName = (read: Read, name: string) => drafted(read).find((q) => q.name === name)!;

let root: Root | null = null;
let box: HTMLElement | null = null;

function draw(read: Read): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(FormTab, { read }))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/next/");
});

describe("the marks, as plain functions", () => {
  it("gives each question its card", () => {
    expect(cardOf(byName(MARKS_READ, "yc_interest"))).toBe("yc");
    expect(cardOf(byName(YC_THIN, "yc_interest"))).toBe("yc");
    expect(cardOf(byName(MARKS_READ, "why_larkspur"))).toBe("yours");
    expect(cardOf(byName(MARKS_READ, "why_work"))).toBe("draft");
    const old = { name: "q", label: "Why?", cover_letter: false, required: true, limit: "", text: "A draft." };
    expect(cardOf(old)).toBe("draft");                         // the old path's draft, with no marks, is a draft
    expect(markOf(old)).toBeNull();
    expect(topicLine(undefined)).toBeNull();
    expect(researchLine(undefined)).toBeNull();
  });

  it("words every reason, the missing words after not_in_material's, and guesses none", () => {
    const q = (reason: string, lacks?: string) => ({ ...byName(MARKS_READ, "why_larkspur"), reason, lacks }) as WrittenQuestion;
    for (const [code, said] of Object.entries(REASONS)) {
      if (code !== "not_in_material") expect(reasonLine(q(code))).toBe(said);
    }
    expect(reasonLine(q("not_in_material", "your salary expectations")))
      .toBe("It asks for something nothing you gave me covers: “your salary expectations”");
    expect(reasonLine(q("not_in_material"))).toBe(REASONS.not_in_material);
    expect(reasonLine(q("no_working_source"))).toBeNull();     // the cause of a mark, never a card's sentence
    expect(reasonLine(q("a_code_from_later"))).toBeNull();
    expect(Object.values(REASONS).join(" ")).not.toContain("—");
  });

  it("shows the research beside a company reason and on YC's card only", () => {
    expect(showsResearch(byName(MARKS_READ, "why_larkspur"))).toBe(true);
    expect(showsResearch(byName(MARKS_READ, "salary"))).toBe(false);
    expect(showsResearch(byName(MARKS_READ, "yc_interest"))).toBe(true);
    expect(researchLine({ state: "thin", reason: "Drawn by scripts." }))
      .toBe("Research: the company's site says too little to read. Drawn by scripts.");
    expect(researchLine({ state: "ok", reason: "ignored" })).toBe("Research: read from the company's own site.");
    expect(researchLine({ state: "none", reason: null })).toBe("Research: no company site known.");
  });

  it("marks a company-only draft and a part answer, and words the choices", () => {
    expect(markOf(byName(MARKS_READ, "why_work"))).toEqual(
      { kind: "company_only", title: MARKS.company_only[0], line: MARKS.company_only[1], lacks: null });
    expect(markOf(byName(MARKS_READ, "project_and_team"))).toEqual(
      { kind: "part_yours", title: "Part of this is yours", line: "I answered the first part. This part is yours.",
        lacks: "how you would like your next team to work" });
    expect(topicLine(byName(MARKS_READ, "project_and_team").topic))
      .toEqual({ said: "Chose the project 5, close to thorough monitoring.", decided: "About the role decided." });
    expect(topicLine(byName(MARKS_READ, "yc_interest").topic)?.said)
      .toBe("Chose staying up on top of unreliable partner servers.");
    const interest = interestLine(byName(MARKS_READ, "why_work").interest)!;
    expect(interest.said).toMatch(/^Opens with your interest: “I want to build/);
    expect(interest.close).toBeNull();
    expect(interest.decided).toBe("Responsibilities decided.");
  });

  it("puts YC's question first, and Copy takes his edit or the draft alone", () => {
    const { yc, rest } = ordered(drafted(MARKS_READ));
    expect(yc.map((q) => q.name)).toEqual(["yc_interest"]);
    expect(rest.map((q) => q.name)).not.toContain("yc_interest");
    expect(copyText(byName(MARKS_READ, "yc_interest"))).toBe(byName(MARKS_READ, "yc_interest").text);
    expect(copyText(byName(YC_THIN, "yc_interest"))).toBe("I want to help clinics stop losing patients to handoff errors.");
    expect(wordsLine(byName(MARKS_READ, "yc_interest"))).toBe(`${byName(MARKS_READ, "yc_interest").words} words`);
    expect(wordsLine(byName(MARKS_READ, "why_larkspur"))).toBeNull();
  });
});

describe("the Form tab", () => {
  it("draws YC's card above the form's line, every card and every mark", () => {
    const el = draw(MARKS_READ);
    const body = el.querySelector("[data-tab-body=form]")!;
    const yc = body.querySelector("[data-card=yc]")!;
    expect(yc.compareDocumentPosition(body.querySelector("[data-form-line]")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(yc.textContent).toContain(YC_TITLE);
    expect(yc.textContent).toContain(YC_LINE);
    expect(yc.querySelector("[data-copy]")).not.toBeNull();
    expect(yc.querySelector("textarea")).toBeNull();             // no box to fill: the user copies it
    expect(yc.querySelectorAll("[data-note]").length).toBe(2);
    expect(yc.querySelector("[data-research=ok]")).not.toBeNull();

    const yours = [...body.querySelectorAll("[data-card=yours]")];
    expect(yours.map((c) => (c as HTMLElement).dataset.q)).toEqual(["why_larkspur", "hard_problem", "salary", "portfolio"]);
    for (const c of yours) {
      expect(c.querySelector("h3")!.textContent).toBe(YOURS_TITLE);
      expect((c.querySelector("textarea") as HTMLTextAreaElement).value).toBe("");
    }
    const company = body.querySelector("[data-q=why_larkspur]")!;
    expect(company.querySelector("[data-reason]")!.textContent).toBe(REASONS.no_company_reason);
    expect(company.querySelector("[data-research=thin]")!.textContent).toContain("drawn by scripts");
    expect(body.querySelector("[data-q=salary] [data-research]")).toBeNull();
    expect(body.querySelector("[data-q=salary] [data-reason]")!.textContent).toContain("“your salary expectations”");
    const withdrawn = body.querySelector("[data-q=hard_problem] [data-withdrawn] details")!;
    expect(withdrawn.hasAttribute("open")).toBe(false);
    expect(withdrawn.textContent).toContain("I like hard problems");

    expect(body.querySelector("[data-q=why_work] [data-mark=company_only]")!.textContent)
      .toContain("About the company only");
    const part = body.querySelector("[data-q=project_and_team]")!;
    expect(part.querySelector("[data-mark=part_yours]")!.textContent).toContain("how you would like your next team to work");
    expect(part.querySelector("[data-topic=payments]")!.textContent).toContain("close to thorough monitoring");
    expect(body.querySelector("[data-q=side_project] [data-link-line]")!.textContent).toBe(LINK_LINE);
    expect(body.querySelectorAll("[data-link-line]").length).toBe(1);
    expect(body.querySelector("[data-yours-to-do]")).not.toBeNull();   // the rest of the tab, issue 473's
  });

  it("copies YC's draft, the text alone", async () => {
    const wrote: string[] = [];
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: async (t: string) => { wrote.push(t); } } });
    const el = draw(MARKS_READ);
    await act(async () => (el.querySelector("[data-card=yc] [data-copy]") as HTMLButtonElement).click());
    expect(wrote).toEqual([byName(MARKS_READ, "yc_interest").text]);
    expect(currentToast()?.text).toBe(COPIED);
  });

  it("saves the box as he typed it, and refuses a blank one", async () => {
    const sent: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      sent.push({ url, body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify({ question: "salary", edit: null, edit_said: "Your edit is saved" }), { status: 200 });
    }));
    const el = draw(MARKS_READ);
    const card = el.querySelector("[data-q=salary]")!;
    await act(async () => (card.querySelector("[data-save]") as HTMLButtonElement).click());
    expect(sent).toEqual([]);
    expect(card.textContent).toContain("Type your answer first.");
    const area = card.querySelector("textarea")!;
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
    act(() => {
      set.call(area, "  Open to talk about it.  ");
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => (card.querySelector("[data-save]") as HTMLButtonElement).click());
    expect(sent.length).toBe(1);
    expect(sent[0]!.url).toContain("/api/applications/302/form/answer");
    expect(sent[0]!.body).toEqual({ question: "salary", answer: "  Open to talk about it.  " });
    expect(currentToast()?.text).toBe("Your edit is saved");
  });

  it("shows YC's question as his with its research, his saved text in the box, and no box once sent", () => {
    let el = draw(YC_THIN);
    const yc = el.querySelector("[data-card=yc]")!;
    expect(yc.querySelector("[data-reason]")!.textContent).toBe(REASONS.company_too_thin);
    expect(yc.querySelector("[data-research=none]")!.textContent).toBe("Research: no company site known.");
    expect((yc.querySelector("textarea") as HTMLTextAreaElement).value)
      .toBe("I want to help clinics stop losing patients to handoff errors.");
    expect(yc.querySelector("[data-saved]")!.textContent).toBe("Your edit is saved");
    expect(el.querySelector("[data-written]")).toBeNull();
    act(() => root?.unmount());
    box?.remove();
    const sentRead = { ...YC_THIN, form: { ...YC_THIN.form, sent: true } } as Read;
    el = draw(sentRead);
    expect(el.querySelector("textarea")).toBeNull();
    expect(el.querySelector("[data-his]")!.textContent).toContain("handoff errors");
  });

  it("draws a form with no written questions as its line alone", () => {
    const el = draw(base as unknown as Read);
    expect(el.querySelector("[data-card]")).toBeNull();
    expect(el.querySelector("[data-form-line]")!.textContent).toBe("The form hasn't been read yet.");
  });
});
