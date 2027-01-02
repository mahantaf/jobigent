// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The highlight; issue 475), in jsdom: the
// highlight's rules on the five variants' fixtures, each requirement the review places in a bullet proved by the bullets
// its quote names (a quote of two places, a quote with a gap, `×` and a thousands comma, a curly apostrophe) and each
// fix about the bullet the page prints; what pointing at each kind marks, both ways; and the Review tab with the
// highlight around it: pointing, a click and Enter pinning, the same again clearing, another picked replacing it, and
// below 1100 px the sheet with the bullet's text and "Show it on the page". Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import {
  HINT_NARROW, HINT_WIDE, NOT_MARKED, SHOW_ON_PAGE, fixBullets, fixId, marksOf, placeIn, proofsOf, quotedBullets,
  requirementId, words,
} from "../src/pages/workspace/highlight";
import { HighlightProvider, clearPins, useHighlight } from "../src/pages/workspace/HighlightProvider";
import type { Read } from "../src/pages/workspace/model";
import { cardOf } from "../src/pages/workspace/review";
import { ReviewTab } from "../src/pages/workspace/ReviewTab";
import a from "../sample/applications.{application_id}@highlight-a.json";
import b from "../sample/applications.{application_id}@highlight-b.json";
import c from "../sample/applications.{application_id}@highlight-c.json";
import d from "../sample/applications.{application_id}@highlight-d.json";
import e from "../sample/applications.{application_id}@highlight-e.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const R = (x: unknown) => x as unknown as Read;
const FIVE = { A: R(a), B: R(b), C: R(c), D: R(d), E: R(e) } as const;
const proofs = (r: Read) => proofsOf(cardOf(r.review), r.page);
/** A requirement's id without its place in the list, which the tests below name by list and words. */
const placeless = (id: string) => id.replace(/^(required|preferred):\d+:/, "$1:");

/** Each fixture's requirements and the bullets that prove each, by key; fixes and their bullets. */
const EXPECTED: Record<keyof typeof FIVE, { req: Record<string, string[]>; fix: Record<string, string[]> }> = {
  A: {
    req: {
      "required:Experience building developer tools or static analysis.": ["A5"],
      "required:Strong Go or Python backend experience.": ["A1"],
      "required:Experience evaluating code models.": ["A6"],
      "required:Mentoring and patient code review.": ["A2"],
      "preferred:Release engineering.": ["A3"],
    },
    fix: { Swap: ["A4"] },
  },
  B: {
    req: {
      "required:Full stack work across React and Python.": ["B1", "B2"],
      "required:Front end tooling.": ["B3"],
      "required:Payments or billing systems.": ["B2"],
      "preferred:Search systems.": ["B5"],
    },
    fix: { Drop: ["B6"], Move: ["B5"] },
  },
  C: {
    req: {
      "required:Learning to rank or search ranking.": ["C1"],
      "required:Benchmarks and evaluation design.": ["C3"],
      "required:Fine-tuning language models.": ["C4"],
      "required:Publications.": ["C5"],
      "preferred:Feature stores.": ["C2"],
    },
    fix: { Rewrite: ["C5"] },
  },
  D: {
    req: {
      "required:Running services at scale.": ["D1"],
      "required:Configuration and release safety.": ["D2"],
      "required:Cost work on cloud infrastructure.": ["D3"],
      "required:Queues and asynchronous work.": ["D4"],
      "preferred:On-call experience.": ["D5"],
    },
    fix: { Swap: ["D6"] },
  },
  E: {
    req: {
      "required:Testing research or tools.": ["E2"],
      "required:Teaching or mentoring.": ["E3", "E5"],
      "required:Static analysis.": ["E1"],
      "required:Large migrations.": ["E4"],
    },
    fix: { Drop: ["E4"] },
  },
};

describe("the proofs, read as review_score.py reads a quote", () => {
  it("reads words without case, × as x and a thousands comma dropped, and keeps C# and G++ apart", () => {
    expect(words("Runs 3× faster on 1,200 projects")).toEqual(["runs", "3x", "faster", "on", "1200", "projects"]);
    expect(words("C# and G++ and G")).toEqual(["c#", "and", "g++", "and", "g"]);
    expect(words("the team’s guide")).toEqual(["the", "team", "s", "guide"]);
  });

  it("finds a place's pieces whole and in order inside one bullet, never a word inside another", () => {
    const bullet = words("Trained a ranking model for cargo search that lifted click-through by 9% in an A/B test.");
    expect(placeIn("Trained a ranking model ... lifted click-through by 9%", bullet)).toBe(true);
    expect(placeIn("lifted click-through … Trained a ranking model", bullet)).toBe(false);   // out of order
    expect(placeIn("rank", bullet)).toBe(false);                                            // not inside "ranking"
    expect(placeIn("", bullet)).toBe(false);
  });

  it("finds each place of a quote joined by a semicolon in its own bullet", () => {
    expect(quotedBullets("'Shipped the checkout page in React; built the payments service in Python'", FIVE.B.page))
      .toEqual(["B1", "B2"]);
    expect(quotedBullets("'Nothing on this page says this'", FIVE.B.page)).toEqual([]);
    expect(quotedBullets("''", FIVE.B.page)).toEqual([]);
  });

  for (const [variant, read] of Object.entries(FIVE) as [keyof typeof FIVE, Read][]) {
    it(`proves every requirement placed in a bullet, and finds every fix's bullet, on variant ${variant}`, () => {
      expect(read.variant).toBe(variant);
      const p = proofs(read);
      expect(Object.fromEntries([...p.requirements].map(([id, keys]) => [placeless(id), keys]))).toEqual(EXPECTED[variant].req);
      const card = cardOf(read.review)!;
      for (const [list, rows] of [["required", card.required], ["preferred", card.preferred]] as const) {
        for (const [i, q] of rows.entries()) {
          if (q.where !== "a bullet") expect(p.requirements.has(requirementId(list, q, i))).toBe(false);
        }
      }
      const fixes = Object.fromEntries(card.fixes.flatMap((f) => {
        const keys = p.fixes.get(fixId(f));
        return keys ? [[f.do, keys]] : [];
      }));
      expect(fixes).toEqual(EXPECTED[variant].fix);
      for (const [id, keys] of p.requirements) for (const k of keys) expect(p.byBullet.get(k)).toContain(id);
    });
  }

  it("marks an add's bullet nowhere, since the page doesn't print it yet", () => {
    const add = cardOf(FIVE.A.review)!.fixes.find((f) => f.do === "Add")!;
    expect(fixBullets(add, FIVE.A.page)).toEqual([]);
  });

  it("marks both ways: a requirement its bullets, a bullet the requirements it proves, and nothing for a bullet that proves none", () => {
    const p = proofs(FIVE.B);
    const required = cardOf(FIVE.B.review)!.required;
    const idOf = (words: string) => {
      const i = required.findIndex((q) => q.requirement === words);
      return requirementId("required", required[i]!, i);
    };
    const full = idOf("Full stack work across React and Python.");
    const pay = idOf("Payments or billing systems.");
    expect(marksOf({ kind: "requirement", id: full }, p)).toEqual(
      { bullets: new Set(["B1", "B2"]), requirements: new Set([full]), fixes: new Set() });
    expect(marksOf({ kind: "bullet", id: "B2" }, p)).toEqual(
      { bullets: new Set(["B2"]), requirements: new Set([full, pay]), fixes: new Set() });
    expect(marksOf({ kind: "bullet", id: "B4" }, p).bullets.size).toBe(0);
    expect(marksOf({ kind: "fix", id: "Drop:'Built a dashboard that shows test...'" }, p).bullets).toEqual(new Set(["B6"]));
    expect(marksOf(null, p).bullets.size).toBe(0);
    expect(proofsOf(null, FIVE.B.page).requirements.size).toBe(0);   // no review: nothing proves anything
  });
});

// ------------------------------------------------------------- the Review tab with the highlight around it

let root: Root | null = null;
let box: HTMLElement | null = null;
let shown = 0;
let seen: { bullets: string[]; pinned: string | null } = { bullets: [], pinned: null };

function Spy() {
  const hl = useHighlight();
  seen = { bullets: [...hl.marks.bullets].sort(), pinned: hl.pinned ? `${hl.pinned.kind}:${placeless(hl.pinned.id)}` : null };
  return null;
}

function draw(read: Read, narrow: boolean, found: string[] | null = null): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const Found = () => {
    const hl = useHighlight();
    const { setFound } = hl;
    if (found !== null) queueMicrotask(() => setFound(new Set(found)));
    return null;
  };
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
    h(HighlightProvider, { applicationId: read.id, proofs: proofs(read), narrow, showPage: () => { shown += 1; } },
      h(ReviewTab, { read, openTab: () => {} }), h(Spy), h(Found)))));
  return box;
}

function redraw(read: Read, narrow: boolean) {
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
    h(HighlightProvider, { applicationId: read.id, proofs: proofs(read), narrow, showPage: () => { shown += 1; } },
      h(ReviewTab, { read: structuredClone(read), openTab: () => {} }), h(Spy)))));
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.querySelectorAll("dialog").forEach((x) => x.remove());
  root = null;
  box = null;
  shown = 0;
  clearPins();
});

const row = (el: HTMLElement, text: string) =>
  [...el.querySelectorAll<HTMLElement>("[data-requirement]")].find((r) => r.textContent!.includes(text))!;
const fire = (el: Element, type: string, init: object = {}) =>
  act(() => { el.dispatchEvent(type.startsWith("key") ? new KeyboardEvent(type, { bubbles: true, ...init }) : new MouseEvent(type, { bubbles: true, ...init })); });

describe("the Review tab, pointing and picking", () => {
  it("at 1100 px and wider: points, pins with a click and with Enter, clears with the same again, keeps a pin across a refresh", () => {
    const el = draw(FIVE.B, false);
    expect(el.querySelector("[data-hl-hint]")!.textContent).toBe(HINT_WIDE);
    const full = row(el, "Full stack work");
    const access = row(el, "Accessibility work");
    expect(full.tabIndex).toBe(0);
    expect(access.hasAttribute("tabindex")).toBe(false);              // missing: nothing to mark, nothing to point at
    fire(full, "mouseover", { clientX: 10, clientY: 10 });
    expect(seen.bullets).toEqual(["B1", "B2"]);
    expect(full.dataset.hlOn).toBe("true");
    fire(full, "mouseout", { clientX: 10, clientY: 10 });             // the page moved under a still pointer
    expect(seen.bullets).toEqual(["B1", "B2"]);
    fire(row(el, "Front end tooling"), "mouseover", { clientX: 10, clientY: 10 });
    expect(seen.bullets).toEqual(["B1", "B2"]);
    fire(full, "mouseout", { clientX: 10, clientY: 40 });             // the user moved away
    expect(seen.bullets).toEqual([]);
    fire(full, "click");
    expect(seen.pinned).toBe("requirement:required:Full stack work across React and Python.");
    expect(full.getAttribute("aria-current")).toBe("true");
    redraw(FIVE.B, false);                                             // a refresh with a new copy of the same read
    expect(seen.pinned).toBe("requirement:required:Full stack work across React and Python.");
    expect(seen.bullets).toEqual(["B1", "B2"]);
    const tool = row(el, "Front end tooling");
    fire(tool, "keydown", { key: "Enter" });                           // another picked replaces it
    expect(seen.pinned).toBe("requirement:required:Front end tooling.");
    expect(seen.bullets).toEqual(["B3"]);
    fire(tool, "keydown", { key: "Enter" });                           // the same again clears it
    expect(seen.pinned).toBeNull();
    const drop = el.querySelector<HTMLElement>("[data-fix='0']")!;
    fire(drop, "click");
    expect(seen.bullets).toEqual(["B6"]);
    expect(document.querySelector("dialog")).toBeNull();
  });

  it("at 1100 px and wider: a bullet not found in the PDF opens its text instead of pinning", async () => {
    const el = draw(FIVE.E, false, ["E1", "E2", "E4", "E5"]);
    await act(async () => { await Promise.resolve(); });
    fire(row(el, "Teaching or mentoring"), "click");                   // E5 is found, so it pins
    expect(seen.pinned).toBe("requirement:required:Teaching or mentoring.");
    fire(row(el, "Teaching or mentoring"), "click");
    fire(row(el, "Static analysis"), "click");                         // E1 found: pins
    expect(seen.pinned).toBe("requirement:required:Static analysis.");
    act(() => { root!.render(h("div")); });
    const again = draw(FIVE.E, false, ["E1", "E2", "E4"]);
    await act(async () => { await Promise.resolve(); });
    fire(row(again, "Teaching or mentoring"), "click");
    const sheet = document.querySelector("dialog[data-k=proof]")!;
    expect(sheet.textContent).toContain("Taught the software testing lab for 120 students over two terms.");
    expect(sheet.textContent).toContain("Mentored three junior engineers through their first year.");
    expect(sheet.textContent).toContain(NOT_MARKED);
    expect(sheet.textContent).not.toContain(SHOW_ON_PAGE);
  });

  it("below 1100 px: no pointing; a tap opens the proving bullet in a sheet, and Show it on the page pins and opens the page", () => {
    const el = draw(FIVE.A, true);
    expect(el.querySelector("[data-hl-hint]")!.textContent).toBe(HINT_NARROW);
    const go = row(el, "Strong Go");
    fire(go, "mouseover", { clientX: 10, clientY: 10 });
    expect(seen.bullets).toEqual([]);
    fire(go, "click");
    const sheet = document.querySelector("dialog[data-k=proof]")!;
    expect(sheet.textContent).toContain("Led a team of five that moved the freight API to Go, cutting p95 latency from 480 to 120 ms.");
    expect(sheet.textContent).not.toContain(NOT_MARKED);
    expect(seen.pinned).toBeNull();
    const show = sheet.querySelector<HTMLButtonElement>("[data-show-on-page]")!;
    expect(show.textContent).toBe(SHOW_ON_PAGE);
    act(() => show.click());
    expect(shown).toBe(1);
    expect(seen.pinned).toBe("requirement:required:Strong Go or Python backend experience.");
    expect(seen.bullets).toEqual(["A1"]);
  });
});
