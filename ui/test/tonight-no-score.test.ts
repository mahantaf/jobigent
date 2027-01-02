// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md; issue 1657), in
// jsdom: a posting the user chose to tailor shows whatever its verdict, and a row with no fit says "No score", whoever decided
// it; one not read yet and with no page still says "Not read yet". Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { LaneSection } from "../src/pages/tonight/Lanes";
import { type Lane, type Row, type TonightRead } from "../src/pages/tonight/model";
import { RowsContext, type Rows } from "../src/pages/tonight/RowActions";
import full from "../sample/tonight.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FULL = full as unknown as TonightRead;
const ROWS: Rows = { skip: async () => {}, asked: new Set(), stop: () => {}, onGone: () => {}, onArrived: () => {} };
const GATE_1 = { triage_verdict: "skip", triage_score: null, decided_by: "gate_1", verdict_line: null,
                 triage_rationale: "outside your field: associate: Associate" } as const;

let root: Root | null = null;
let box: HTMLElement | null = null;

function lane(name: Lane, rows: readonly Row[]): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  const drawn = rows.map((row) => ({ key: String(row.id), row, leaving: false, arriving: false, landed: false }));
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(MemoryRouter, null,
    h(RowsContext.Provider, { value: ROWS },
      h(LaneSection, { lane: name, rows: drawn, filled: { at: "add" }, jobs: new Map() }))))));
  return box;
}

function find(name: "ready" | "almost" | "to_tailor", id: number): Row {
  return FULL[name].find((r) => r.id === id)!;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

describe("a row with no fit", () => {
  it("shows a tailored gate 1 skip in its lane with No score and a page's actions", () => {
    const page = find("ready", 1202);
    const el = lane("ready", [page, { ...page, ...GATE_1, id: 1 }]);
    const row = (id: number) => el.querySelector<HTMLElement>(`[data-row="${id}"]`)!;
    const buttons = (id: number) => [...row(id).querySelectorAll("button")].map((b) => b.textContent!.trim());
    expect(row(1).querySelector("[data-fit]")!.textContent).toBe("No score");
    expect(buttons(1)).toContain("Fill the form");
    expect(buttons(1)).toEqual(buttons(1202));                           // as any tailored row's
  });

  it("says No score on a page's row for every verdict, whoever decided it", () => {
    const base = find("almost", 1210);
    const decided = [["skip", "gate_1"], ["blocked", "gate_1"], ["skip", "model"], ["consider", "model"], [null, null]] as const;
    const el = lane("almost", decided.map(([triage_verdict, decided_by], i) =>
      ({ ...base, id: i + 1, triage_score: null, triage_verdict, decided_by }) as Row));
    expect([...el.querySelectorAll("[data-fit]")].map((f) => f.textContent)).toEqual(decided.map(() => "No score"));
  });

  it("says No score with no page too, and Not read yet for one not read", () => {
    const base = find("to_tailor", 1311);
    const el = lane("to_tailor", [
      { ...base, ...GATE_1, id: 1 },
      { ...base, id: 2, triage_score: null, triage_verdict: null, decided_by: null },
      { ...base, id: 3 },
    ] as Row[]);
    const at = (id: number) => el.querySelector(`[data-row="${id}"] .tn-trk`)!.textContent!;
    expect(at(1)).toBe("No score");
    expect(at(2)).toBe("Not read yet");
    expect(at(3)).toContain("74%");
  });
});
