// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). A chart in its panel:
// the title, the line under it naming the unit, and the Chart and Table switch. The table is the chart's numbers, every
// one, each label whole, in the same panel and the same box (moment 20, the plan's §7.6): the box keeps the chart's
// height while the table shows, the table scrolling inside it when it is taller, so the panel and everything below it
// stay where they were; the table and the chart each fade in over 120 ms, and focus stays on the switch. With `grow`
// (Insights, issue 1075) the table takes its own height instead and nothing scrolls inside it: what is below moves.

import { type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import { Segmented } from "../Segmented";
import { type Column, type Row, Table } from "../Table";
import { Chart } from "./Chart";
import { type ChartSpec, amount, keysOf } from "./scale";
import "./charts.css";

const VIEWS = [{ key: "chart", label: "Chart" }, { key: "table", label: "Table" }] as const;

/** The chart's numbers as a table: a row a category or row, a column a series, every value with its unit. */
export function tableOf(spec: ChartSpec): { columns: Column[]; rows: Row[] } {
  const first: Column = { key: "label", label: spec.heading };
  const unit = spec.unit;
  const keys = keysOf("cats" in spec ? spec.cats : spec.rows.map((r) => r.label));
  switch (spec.form) {
    case "columns": {
      const one = spec.series.length === 1;
      const columns = [first, ...spec.series.map((s, j) => ({ key: `s${j}`, label: s.name, align: "right" as const }))];
      const rows = spec.cats.map((cat, i) => ({
        key: keys[i]!,
        cells: Object.fromEntries([
          ["label", spec.hollow?.index === i ? `${cat} (${spec.hollow.note})` : cat],
          ...spec.series.map((s, j) => [`s${j}`, amount(s.values[i] ?? 0, unit)]),
        ]),
      }));
      return { columns: one ? [first, { ...columns[1]!, label: spec.series[0]!.name }] : columns, rows };
    }
    case "line":
      return {
        columns: [first, { key: "v", label: spec.title, align: "right" }],
        rows: spec.cats.map((cat, i) => ({ key: keys[i]!, cells: { label: cat, v: amount(spec.values[i] ?? 0, unit) } })),
      };
    case "bars":
    case "dots": {
      const notes = spec.rows.some((r) => r.note);
      return {
        columns: [first, { key: "v", label: spec.title, align: "right" }, ...(notes ? [{ key: "note", label: "Note" }] : [])],
        rows: spec.rows.map((r, i) => ({
          key: keys[i]!,
          cells: { label: r.label, v: amount(r.value, unit), ...(notes ? { note: r.note ?? "" } : {}) },
        })),
      };
    }
    case "stacked":
      return {
        columns: [first, ...spec.series.map((name, j) => ({ key: `s${j}`, label: name, align: "right" as const })),
                  { key: "total", label: "In all", align: "right" }],
        rows: spec.rows.map((r, i) => ({
          key: keys[i]!,
          cells: Object.fromEntries([
            ["label", r.label],
            ...spec.series.map((_, j) => [`s${j}`, amount(r.parts[j] ?? 0, unit)]),
            ["total", amount(r.parts.reduce((a, b) => a + b, 0), unit)],
          ]),
        })),
      };
  }
}

/** Whether a chart has no category or row to draw. */
export function nothing(spec: ChartSpec): boolean {
  return spec.form === "columns" || spec.form === "line" ? spec.cats.length === 0 : spec.rows.length === 0;
}

export interface ChartPanelProps {
  readonly spec: ChartSpec;
  /** The line under the title: the unit, and what the chart counts ("Postings, on a log scale: ..."). */
  readonly sub: string;
  /** The panel's heading level: 2 on a page of panels, 3 inside a section. */
  readonly level?: 2 | 3;
  /** What the table says when the chart has nothing in it. */
  readonly empty?: string;
  /** A control of the page's beside the Chart and Table switch, as Activity's 14 or 30 days. */
  readonly tools?: ReactNode;
  /** The table behind the chart, when it is more than the chart's own numbers: Insights' kinds grid, every kind
   * against every pile, each pile's count a button (issue 484). It holds every number the chart draws. */
  readonly table?: ReactNode;
  /** The table takes its own height, never scrolling inside the chart's box (Insights, issue 1075). */
  readonly grow?: boolean;
}

export function ChartPanel({ spec, sub, level = 3, empty = "Nothing to show yet.", tools, table: own,
                            grow = false }: ChartPanelProps) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [height, setHeight] = useState<number | null>(null);
  const body = useRef<HTMLDivElement>(null);
  const id = useId();
  const Heading = level === 2 ? "h2" : "h3";
  const table = view === "table" && own === undefined ? tableOf(spec) : null;

  const change = (key: string) => {
    if (key === "table" && body.current && !grow) setHeight(Math.round(body.current.getBoundingClientRect().height));
    setView(key === "table" ? "table" : "chart");
  };
  useLayoutEffect(() => {
    if (view === "chart") setHeight(null);
  }, [view]);

  return (
    <section className="chart-panel" aria-labelledby={`${id}-t`} data-chart-panel={spec.title}>
      <div className="chart-hd">
        <div className="chart-titles">
          <Heading id={`${id}-t`}>{spec.title}</Heading>
          <p className="unit-line">{sub}</p>
        </div>
        <div className="chart-tools">
          {tools}
          <Segmented label={`Show ${spec.title} as`} items={VIEWS} value={view} onChange={change} />
        </div>
      </div>
      <div ref={body} className="chart-bd" style={view === "table" && height ? { height } : undefined}>
        {view === "table" ? (
          <div key="table" className={`chart-table chart-fade${grow ? " grow" : ""}`} role="region" tabIndex={grow ? undefined : 0}
               aria-label={`${spec.title}, as a table`}>
            {table ? <Table label={spec.title} columns={table.columns} rows={table.rows} empty={empty} /> : own}
          </div>
        ) : (
          // Keyed apart, so each is a new node and fades in, never the other's node with its fade long over. A chart
          // with nothing to draw says so in its words, the table's empty line (issue 484).
          <div key="chart" className="chart-fade">
            {nothing(spec) ? <p className="chart-empty" data-chart-empty="">{empty}</p> : <Chart spec={spec} />}
          </div>
        )}
      </div>
    </section>
  );
}
