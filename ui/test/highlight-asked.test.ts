// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The highlight; docs/console/workspace.md),
// in jsdom: below 1100 px, Show it on the page pressed before the page was ever drawn. When the PDF then holds none of
// the bullets asked for, the sheet opens again over the page and says why, with nothing pinned; a bullet it holds, or
// the page as text, stays pinned with no sheet; only what is still pinned is told; and a page replaced before its first
// draw is asked for the bullets it proves the requirement with, not the old page's (issue 1611). No network.

import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { type Highlight, HighlightProvider, clearPins, useHighlight } from "../src/pages/workspace/HighlightProvider";
import { NOT_MARKED, type Proofs, proofsOf } from "../src/pages/workspace/highlight";
import type { Read } from "../src/pages/workspace/model";
import { cardOf } from "../src/pages/workspace/review";
import b from "../sample/applications.{application_id}@highlight-b.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const B = b as unknown as Read;
const PROOFS = proofsOf(cardOf(B.review), B.page);
const of = (key: string) =>
  ({ kind: "requirement", id: [...PROOFS.requirements].find(([, keys]) => keys.join() === key)![0] }) as const;

let root: Root;
let hl: Highlight;

function Spy() {
  hl = useHighlight();
  return null;
}

const sheet = () => document.querySelector<HTMLDialogElement>("dialog[data-k=proof][open]");
const show = () => act(() => document.querySelector<HTMLButtonElement>("[data-show-on-page]")!.click());

const draw = (proofs: Proofs, page: Read["page"]) =>
  act(() => root.render(h(HighlightProvider, { applicationId: 1, proofs, page, narrow: true, showPage: () => {},
                                               children: h(Spy) })));
/** The page replaced before it was drawn: the requirement B3 proved is proved by `keys` there. */
const replace = (keys: readonly string[]) =>
  draw({ ...PROOFS, requirements: new Map([...PROOFS.requirements, [of("B3").id, keys]]) }, { ...B.page! });

beforeEach(() => {
  const box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  draw(PROOFS, B.page);
  act(() => hl.pick(of("B3"), "Front end tooling."));
  show();
  expect(hl.pinned).toEqual(of("B3"));
});
afterEach(() => {
  act(() => root.unmount());
  document.body.replaceChildren();
  clearPins();
});

describe("Show it on the page, pressed before the page was drawn", () => {
  it("says why nothing is marked once the page is drawn without the bullet, and pins nothing", () => {
    act(() => hl.setFound(new Set(["B1"])));
    expect(sheet()!.textContent).toContain(NOT_MARKED);
    expect(sheet()!.textContent).toContain("Front end tooling.");
    expect(sheet()!.querySelector("[data-show-on-page]")).toBeNull();
    expect([hl.pinned, hl.scrollTo]).toEqual([null, null]);
    act(() => [...sheet()!.querySelectorAll("button")].find((x) => x.textContent === "Close")!.click());
    act(() => hl.setFound(new Set(["B1"])));                          // drawn again at another width: said once
    expect(hl.pinned).toBeNull();
    expect(document.querySelectorAll("[data-not-marked]").length).toBeLessThanOrEqual(1);
  });

  it("keeps the pin and opens no sheet when the page holds the bullet, or shows as text", () => {
    for (const found of [new Set(["B3"]), "text"] as const) {
      act(() => hl.setFound(found));
      expect(hl.pinned).toEqual(of("B3"));
      expect(document.querySelector("[data-not-marked]")).toBeNull();
    }
  });

  it("checks the bullets of the page just drawn, on one that replaced the page asked on", () => {
    replace(["B1"]);
    act(() => hl.setFound(new Set(["B1"])));                          // the new page holds the requirement's own bullet
    expect(hl.pinned).toEqual(of("B3"));
    expect(document.querySelector("[data-not-marked]")).toBeNull();
    expect(hl.scrollTo?.keys).toEqual(["B1"]);
  });

  it("shows the drawn page's bullets in the sheet when it holds none of them", () => {
    replace(["B1"]);
    act(() => hl.setFound(new Set(["B3"])));
    expect([...sheet()!.querySelectorAll("[data-proof]")].map((e) => e.getAttribute("data-proof"))).toEqual(["B1"]);
    expect(sheet()!.textContent).toContain(NOT_MARKED);
    expect(hl.pinned).toBeNull();
  });

  it("opens no sheet when no bullet of the page just drawn proves the requirement", () => {
    replace([]);
    act(() => hl.setFound(new Set(["B1"])));
    expect(document.querySelector("[data-not-marked]")).toBeNull();
    expect(hl.scrollTo).toBeNull();
  });

  it("says nothing about a bullet that is no longer the one pinned", () => {
    act(() => hl.pick({ kind: "bullet", id: "B1" }, ""));
    act(() => hl.setFound(new Set(["B1"])));
    expect(hl.pinned).toEqual({ kind: "bullet", id: "B1" });
    expect(document.querySelector("[data-not-marked]")).toBeNull();
  });
});
