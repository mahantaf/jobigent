// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The highlight; docs/console/workspace.md),
// in jsdom: the highlight and what the drawn page is known to hold. Below 1100 px the sheet offers Show it on the page
// unless the PDF is known not to hold the bullet; at 1100 px and wider a scroll is asked only once the page is drawn, and
// one still waiting ends with the pointing that asked for it; two requirements with the same words are two rows; a word
// reads as Python's casefold reads it; and the bullets are found only once every sheet is drawn at the column's width,
// a width left and come back to included (pdf.ts and find.ts stood in for). No network.

import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

interface Draw { readonly n: number; readonly width: number; finish(): Promise<void> }
const draws: Draw[] = [];
const reads: string[][] = [];
vi.mock("../src/pages/workspace/pdf", () => ({
  pdfBytes: () => Promise.resolve(new ArrayBuffer(0)),
  openDoc: () => Promise.resolve({ numPages: 2 }),
  drawPage: (_: unknown, n: number, el: HTMLElement, width: number, stale: () => boolean) => new Promise<void>((done) => {
    draws.push({ n, width, finish: async () => {
      if (!stale()) el.dataset.at = String(width);
      done();
      await Promise.resolve();
    } });
  }),
}));
vi.mock("../src/pages/workspace/find", () => ({
  findBullets: (sheets: HTMLElement[]) => {
    reads.push(sheets.map((s) => s.querySelector<HTMLElement>(".ws-sheet-in")!.dataset.at ?? "none"));
    return new Map();
  },
}));

import { type Highlight, HighlightProvider, clearPins, useHighlight } from "../src/pages/workspace/HighlightProvider";
import { NOT_MARKED, type Proofs, proofsOf, words } from "../src/pages/workspace/highlight";
import type { Read } from "../src/pages/workspace/model";
import { Paper } from "../src/pages/workspace/Paper";
import { cardOf } from "../src/pages/workspace/review";
import b from "../sample/applications.{application_id}@highlight-b.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const B = b as unknown as Read;
const PROOFS = proofsOf(cardOf(B.review), B.page);
const TOOLS = [...PROOFS.requirements].find(([, keys]) => keys.join() === "B3")![0];
const target = { kind: "requirement", id: TOOLS } as const;

let root: Root | null = null;
let hl: Highlight;

function Spy() {
  hl = useHighlight();
  return null;
}

function draw(narrow: boolean, page: Read["page"] = B.page, proofs: Proofs = PROOFS): void {
  if (root === null) {
    const box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
  }
  act(() => root!.render(h(HighlightProvider, { applicationId: 1, proofs, page, narrow, showPage: () => {}, children: h(Spy) })));
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.replaceChildren();
  clearPins();
});

const offered = () => document.querySelector("dialog[data-k=proof] [data-show-on-page]") !== null;

describe("below 1100 px, Show it on the page", () => {
  it("isn't offered for a bullet the PDF is known not to hold, and the sheet says why", () => {
    draw(true);
    act(() => hl.setFound(new Set(["B1"])));
    act(() => hl.pick(target, "Front end tooling."));
    expect(offered()).toBe(false);
    expect(document.querySelector("dialog[data-k=proof]")!.textContent).toContain(NOT_MARKED);
  });

  it("is offered while nothing is known, for a bullet found, for the page as text, and for a page that has changed", () => {
    draw(true);
    act(() => hl.pick(target, ""));
    expect(offered()).toBe(true);
    for (const found of [new Set(["B3"]), "text"] as const) {
      act(() => hl.setFound(found));
      act(() => hl.pick(target, ""));
      expect(offered()).toBe(true);
    }
    act(() => hl.setFound(new Set(["B1"])));
    draw(true, structuredClone(B.page));                               // another page: what the last one held is forgotten
    act(() => hl.pick(target, ""));
    expect(offered()).toBe(true);
  });
});

describe("at 1100 px and wider, the scroll", () => {
  it("isn't asked while the page is still loading, by pointing or by a pick, which still marks and pins", () => {
    draw(false);
    act(() => hl.point(target));
    expect(hl.scrollTo).toBeNull();
    expect([...hl.marks.bullets]).toEqual(["B3"]);
    act(() => hl.pick(target, ""));
    expect(hl.scrollTo).toBeNull();
    expect(hl.pinned).toEqual(target);
  });

  it("is asked once the page is drawn, or shows as text, and is dropped when the pointing ends", () => {
    draw(false);
    for (const found of [new Set(["B3"]), "text"] as const) {
      act(() => hl.setFound(found));
      act(() => hl.point(target));
      expect(hl.scrollTo?.keys).toEqual(["B3"]);
      act(() => hl.point(null));
      expect(hl.scrollTo).toBeNull();
    }
  });

  it("asked by Show it on the page below 1100 px waits for the page", () => {
    draw(true);
    act(() => hl.pick(target, ""));
    act(() => document.querySelector<HTMLButtonElement>("[data-show-on-page]")!.click());
    act(() => hl.point(null));
    expect(hl.scrollTo?.keys).toEqual(["B3"]);
  });
});

describe("the highlight's rules", () => {
  it("two requirements with the same words in one list are two rows, each marked alone", () => {
    const card = cardOf(B.review)!;
    const row = card.required.find((q) => q.requirement === "Front end tooling.")!;
    const other = { ...row, evidence: "'Wrote the search API'" };
    const p = proofsOf({ ...card, required: [row, other], preferred: [] }, B.page);
    expect([...p.requirements.values()]).toEqual([["B3"], ["B5"]]);
  });

  it("reads ß and a ligature as Python's casefold does", () => {
    expect(words("Straße, a ﬁne ﬂow")).toEqual(["strasse", "a", "fine", "flow"]);
    expect(words("Größe")).toEqual(words("GRÖSSE"));
  });
});

describe("the page's sheets", () => {
  let width = 800;
  let measured: (() => void)[] = [];
  const real = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");

  beforeEach(() => {
    width = 800;
    measured = [];
    draws.length = 0;
    reads.length = 0;
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => width });
    vi.stubGlobal("ResizeObserver", class { constructor(tell: () => void) { measured.push(tell); } observe() {} disconnect() {} });
    vi.stubGlobal("requestAnimationFrame", (f: () => void) => { f(); return 0; });
    vi.stubGlobal("cancelAnimationFrame", () => {});
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    if (real) Object.defineProperty(HTMLElement.prototype, "clientWidth", real);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
  });

  const resize = (to: number) => act(() => { width = to; measured.forEach((tell) => tell()); });
  const finish = (n: number, at: number) => act(async () => { await draws.filter((d) => d.n === n && d.width === at).at(-1)!.finish(); });

  it("are read only when every one is drawn at the column's width, a width left and come back to included", async () => {
    const box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
    await act(async () => root!.render(h(HighlightProvider, { applicationId: 1, proofs: PROOFS, page: B.page, narrow: false, showPage: () => {},
      children: h(Paper, { applicationId: 1, pageKey: "k", page: B.page, variant: "B", company: null, phone: false }) })));
    await finish(1, 800);
    expect(reads).toEqual([]);
    await finish(2, 800);
    expect(reads).toEqual([["800", "800"]]);
    resize(500);
    await finish(1, 500);                                              // one sheet redrawn, then back before the other
    resize(800);
    expect(reads).toHaveLength(1);                                     // never read while a sheet holds the other width's text
    await finish(1, 800);
    expect(reads).toHaveLength(1);
    await finish(2, 800);
    expect(reads).toEqual([["800", "800"], ["800", "800"]]);
  });
});
