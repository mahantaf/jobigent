// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). The chart kit, the
// plan's F5: five SVG forms with no library, the number behind every mark, the legend, and the Chart and Table switch,
// so no page draws its own chart.

export { Chart, type ChartProps } from "./Chart";
export { ChartPanel, tableOf, type ChartPanelProps } from "./ChartPanel";
export { draw, heightOf, type Drawn } from "./forms";
export { Legend, legendOf, type LegendItem } from "./Legend";
export { Mark, sentence, type MarkProps } from "./Mark";
export {
  BAR_MOST, END_RADIUS, FORMS, GAP, LABEL_SHARE, MINI_HIGH, MINI_LOW, amount, cut, figure, measure, nice, signature, tick,
  ticks, type BarsSpec, type ChartSpec, type ColumnsSpec, type DotsSpec, type LineSpec, type Series, type StackedSpec,
  type Unit,
} from "./scale";
