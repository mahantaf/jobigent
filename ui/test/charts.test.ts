// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md), in jsdom, issue 1463: a
// hollow mark at zero still draws its outline; two categories or rows of one label are two marks, each with a key of
// its own; and a hovered mark's tooltip gives way to the focused one's when the pointer leaves. Where the tooltip sits is
// tests/ui/test_charts.py's.

import { cleanup, fireEvent, render } from "@testing-library/react";
import { createElement as h } from "react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { Chart, type ChartSpec, tableOf } from "../src/kit/charts";

const POSTINGS = { one: "posting", many: "postings" };
const width = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 400 });
});
afterAll(() => {
  if (width) Object.defineProperty(HTMLElement.prototype, "clientWidth", width);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const bars = (rows: { label: string; value: number; hollow?: boolean }[]): ChartSpec => (
  { form: "bars", title: "Not read yet", unit: POSTINGS, heading: "Kind", rows });

describe("a hollow mark at zero", () => {
  it("draws its outline, as a column and as a bar, and a full mark at zero draws nothing", () => {
    const { container: columns } = render(h(Chart, { spec: {
      form: "columns", title: "Spent each day", unit: "$", heading: "Day", cats: ["Nov 22", "Nov 23", "Nov 24"],
      series: [{ name: "Spent", values: [3, 0, 0] }], hollow: { index: 2, note: "So far" } } }));
    expect(columns.querySelectorAll("[data-mark='Nov 24'] path.hollow")).toHaveLength(1);
    expect(columns.querySelectorAll("[data-mark='Nov 23'] path")).toHaveLength(0);
    const { container: rows } = render(h(Chart, { spec: bars([{ label: "Other", value: 5, hollow: true },
      { label: "Senior", value: 0, hollow: true }, { label: "Research", value: 0 }]) }));
    expect(rows.querySelectorAll("[data-mark=Senior] path.hollow")).toHaveLength(1);
    expect(rows.querySelectorAll("[data-mark=Research] path")).toHaveLength(0);
  });
});

const TWICE: ChartSpec[] = [
  bars([{ label: "Backend", value: 5 }, { label: "Backend", value: 2 }]),
  { form: "columns", title: "C", unit: POSTINGS, heading: "Day", cats: ["Nov 3", "Nov 3"], series: [{ name: "A", values: [1, 2] }] },
  { form: "line", title: "L", unit: POSTINGS, heading: "Day", cats: ["Nov 3", "Nov 3"], values: [1, 2] },
  { form: "stacked", title: "S", unit: POSTINGS, heading: "Kind", series: ["A", "B"],
    rows: [{ label: "Backend", parts: [1, 2] }, { label: "Backend", parts: [3, 4] }] },
  { form: "dots", title: "D", unit: POSTINGS, heading: "Stage", rows: [{ label: "Found", value: 9 }, { label: "Found", value: 3 }] },
];

describe("two categories or rows of one label", () => {
  it.each(TWICE.map((spec) => [spec.form, spec] as const))("%s: a key each, in the chart and its table", (_form, spec) => {
    const said = vi.spyOn(console, "error").mockImplementation(() => {});
    const { container } = render(h(Chart, { spec }));
    const ids = [...container.querySelectorAll<SVGGElement>(".mark")].map((m) => m.dataset.mark);
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
    expect(new Set(tableOf(spec).rows.map((r) => r.key)).size).toBe(2);
    expect(said).not.toHaveBeenCalled();                                    // React's duplicate key warning
  });
});

describe("a hovered mark over a focused one", () => {
  it("shows the hovered mark's tooltip, then the focused one's again once the pointer leaves", () => {
    const { container } = render(h(Chart, { spec: bars([{ label: "Other", value: 5 }, { label: "Senior", value: 2 }]) }));
    const mark = (name: string) => container.querySelector<SVGGElement>(`[data-mark=${name}]`)!;
    const tip = () => container.querySelector<HTMLElement>(".chart-tip")?.dataset.tip ?? null;
    const mouse = { pointerType: "mouse" };
    fireEvent.focus(mark("Other"));
    expect(tip()).toBe("Other");
    fireEvent.pointerEnter(mark("Senior"), mouse);
    expect(tip()).toBe("Senior");
    fireEvent.pointerLeave(mark("Senior"), mouse);
    expect(tip()).toBe("Other");
    fireEvent.blur(mark("Other"));
    expect(tip()).toBeNull();
    fireEvent.pointerEnter(mark("Senior"), mouse);
    fireEvent.pointerLeave(mark("Senior"), mouse);
    expect(tip()).toBeNull();
  });
});
