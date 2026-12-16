// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). The legend: drawn
// whenever a chart has two or more series, above the plot, in the order the marks are drawn, each name in the second
// ink beside its series' swatch, never in the series' color. One series has no legend: the title names it.

import type { ChartSpec } from "./scale";

export interface LegendItem {
  /** The series' place in the fixed order, 1 to 3. */
  readonly series: number;
  readonly name: string;
}

/** The legend a chart draws, in the order its marks are drawn: columns side by side left to right, a stack's parts
 * from the axis out. */
export function legendOf(spec: ChartSpec): LegendItem[] {
  if (spec.form === "columns") return spec.series.map((s, i) => ({ series: i + 1, name: s.name }));
  if (spec.form === "stacked") return spec.series.map((name, i) => ({ series: i + 1, name }));
  return [];
}

export function Legend({ items }: { readonly items: readonly LegendItem[] }) {
  return (
    <ul className="legend" aria-label="Legend">
      {items.map((item) => (
        <li key={item.name} data-series={item.series}><i className={`key s${item.series}`} aria-hidden="true" />{item.name}</li>
      ))}
    </ul>
  );
}
