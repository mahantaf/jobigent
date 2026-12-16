// Implements docs/architecture.md §6 (Proof, the new interface: Charts; issue 481): the chart kit in jsdom: units in
// words, round ticks from zero, a label cut to its room, the sentence a mark is read out as, the table behind each
// form, the legend's order, and each of the five forms drawn from its data with a mark a category or row.

import "@testing-library/jest-dom/vitest";
import { cleanup, render } from "@testing-library/react";
import { createElement as h } from "react";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import {
  Chart, ChartPanel, type ChartSpec, amount, cut, legendOf, measure, nice, sentence, signature, tableOf, tick, ticks,
} from "../src/kit/charts";

const POSTINGS = { one: "posting", many: "postings" };
const width = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 400 });
});
afterAll(() => {
  if (width) Object.defineProperty(HTMLElement.prototype, "clientWidth", width);
});
afterEach(cleanup);

const SPECS: Record<string, ChartSpec> = {
  columns: { form: "columns", title: "Postings each week", unit: POSTINGS, heading: "Week of", cats: ["Nov 3", "Nov 10"],
             series: [{ name: "Added", values: [40, 12] }, { name: "Read by the model", values: [10, 1] }] },
  bars: { form: "bars", title: "Not read yet", unit: POSTINGS, heading: "Kind",
          rows: [{ label: "Other", value: 212, hollow: true }, { label: "Senior", value: 9 }] },
  stacked: { form: "stacked", title: "By kind", unit: POSTINGS, heading: "Kind", series: ["Apply", "Consider", "Skip"],
             rows: [{ label: "Backend", parts: [5, 0, 44] }] },
  dots: { form: "dots", title: "Funnel", unit: POSTINGS, heading: "Stage",
          rows: [{ label: "Found", value: 27120 }, { label: "Read by the model", value: 811, note: "3.0% of the step above" }] },
  line: { form: "line", title: "Days to send", unit: { one: "day", many: "days" }, heading: "Week of",
          cats: ["Nov 3", "Nov 10", "Nov 17"], values: [5, 4, 1] },
};

describe("units, ticks and labels", () => {
  it("says an amount with its unit first", () => {
    expect(amount(811, POSTINGS)).toBe("811 postings");
    expect(amount(1, POSTINGS)).toBe("1 posting");
    expect(amount(27120, POSTINGS)).toBe("27,120 postings");
    expect(amount(4.2, "$")).toBe("$4.20");
    expect(amount(120.4, "$")).toBe("$120");
    expect(tick(4, "$")).toBe("$4");
    expect(tick(0.5, "$")).toBe("$0.50");
    expect(tick(1000, POSTINGS)).toBe("1k");
  });

  it("draws round ticks from zero past the largest value", () => {
    expect(nice(0.7)).toBe(1);
    expect(nice(130)).toBe(200);
    expect(ticks(501, 4)).toEqual([0, 200, 400, 600]);
    expect(ticks(7.25, 4)).toEqual([0, 2, 4, 6, 8]);
    expect(ticks(1, 2)).toEqual([0, 0.5, 1]);
  });

  it("cuts a label to its room with an ellipsis, and keeps one that fits", () => {
    expect(cut("QA", 100)).toBe("QA");
    const long = "Senior Machine Learning Infrastructure Engineer";
    const short = cut(long, 120);
    expect(short.endsWith("…")).toBe(true);
    expect(measure(short)).toBeLessThanOrEqual(120);
  });

  it("reads a mark as a sentence, its number first", () => {
    expect(sentence("811 postings", "3.0% of the step above. Read by the model")).toBe(
      "811 postings. 3.0% of the step above. Read by the model.");
  });

  it("keys a chart by its numbers", () => {
    expect(signature(SPECS.line!)).toBe(signature(JSON.parse(JSON.stringify(SPECS.line))));
    expect(signature(SPECS.line!)).not.toBe(signature({ ...SPECS.line!, values: [5, 4, 2] } as ChartSpec));
  });
});

describe("the legend and the table", () => {
  it("has a legend in drawing order for columns and stacks, none for one series", () => {
    expect(legendOf(SPECS.columns!).map((l) => [l.series, l.name])).toEqual([[1, "Added"], [2, "Read by the model"]]);
    expect(legendOf(SPECS.stacked!).map((l) => l.name)).toEqual(["Apply", "Consider", "Skip"]);
    expect(legendOf(SPECS.bars!)).toEqual([]);
  });

  it("puts every number in the table with its unit, each label whole", () => {
    const cols = tableOf(SPECS.columns!);
    expect(cols.columns.map((c) => c.label)).toEqual(["Week of", "Added", "Read by the model"]);
    expect(cols.rows[0]!.cells).toEqual({ label: "Nov 3", s0: "40 postings", s1: "10 postings" });
    const stack = tableOf(SPECS.stacked!);
    expect(stack.rows[0]!.cells).toEqual({ label: "Backend", s0: "5 postings", s1: "0 postings", s2: "44 postings", total: "49 postings" });
    const dots = tableOf(SPECS.dots!);
    expect(dots.columns.map((c) => c.label)).toEqual(["Stage", "Funnel", "Note"]);
    expect(dots.rows[1]!.cells).toEqual({ label: "Read by the model", v: "811 postings", note: "3.0% of the step above" });
  });
});

describe("the five forms", () => {
  it.each(Object.entries(SPECS))("draws %s from its data, a mark a category or row, at its box's width", (_, spec) => {
    const { container } = render(h(Chart, { spec }));
    const svg = container.querySelector("svg")!;
    expect(svg.getAttribute("width")).toBe("400");
    expect(svg).toHaveAttribute("aria-label", spec.title);
    const count = "rows" in spec ? spec.rows.length : spec.cats.length;
    const marks = [...container.querySelectorAll(".mark")];
    expect(marks).toHaveLength(count);
    for (const m of marks) {
      expect(m).toHaveAttribute("tabindex", "0");
      expect(m.getAttribute("aria-label")).toMatch(/^(\$|\d).*\.$/);
    }
    expect(container.querySelectorAll(".legend li")).toHaveLength(legendOf(spec).length >= 2 ? legendOf(spec).length : 0);
  });

  it("draws a hollow mark for what isn't read yet, and the value at a bar's end", () => {
    const { container } = render(h(Chart, { spec: SPECS.bars! }));
    const [other, senior] = [...container.querySelectorAll(".mark")];
    expect(other!.querySelector("path")).toHaveClass("hollow");
    expect(senior!.querySelector("path")).toHaveClass("s0");
    expect([...container.querySelectorAll("text.v")].map((t) => t.textContent)).toEqual(["212", "9"]);
  });

  it("skips a stack's empty part and rounds only its last", () => {
    const { container } = render(h(Chart, { spec: SPECS.stacked! }));
    const shapes = [...container.querySelectorAll(".mark rect:not(.hit), .mark path")];
    expect(shapes.map((s) => s.getAttribute("class"))).toEqual(["s1", "s3"]);
    expect(shapes.map((s) => s.tagName)).toEqual(["rect", "path"]);
  });

  it("puts the chart in a panel with its switch", () => {
    const { container, getByRole } = render(h(ChartPanel, { spec: SPECS.line!, sub: "Days, at the median." }));
    expect(getByRole("heading", { name: "Days to send" })).toBeInTheDocument();
    expect(getByRole("tablist", { name: "Show Days to send as" })).toBeInTheDocument();
    expect(container.querySelector(".unit-line")).toHaveTextContent("Days, at the median.");
  });
});
