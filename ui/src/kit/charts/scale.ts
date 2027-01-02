// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). What the five forms
// share and draw nothing with: the data each takes, its units in words ("811 postings", "$4.20"), the axis's round
// ticks from zero, a label's width as the browser will draw it, a label cut with an ellipsis to its room, and the
// signature that keys a chart by its numbers (the plan's §6.6).

/** A chart's unit: dollars, or a count named in the singular and the plural ("posting", "postings"). */
export type Unit = "$" | { readonly one: string; readonly many: string };

/** One series of columns: its name, the legend's and the tooltip's words, and a value a category. */
export interface Series {
  readonly name: string;
  readonly values: readonly number[];
}

interface Common {
  /** What the chart shows, its name for a screen reader. */
  readonly title: string;
  readonly unit: Unit;
  /** The table's first column: "Week of", "Kind", "Stage". */
  readonly heading: string;
}

/** Columns over categories: one series, or several side by side; `hollow` is the category not over yet ("today"),
 * drawn hollow with a dashed outline, its `note` in its tooltip. `limit`, a value the columns are measured against (the
 * day's limit on Activity's "Spent each day"), is a dashed line across the plot at that value, its `note` its name for
 * a screen reader; the axis reaches it. `mini`: one of Tonight's small charts, 52 to 62 px tall, its first and last
 * category its only axis text. */
export interface ColumnsSpec extends Common {
  readonly form: "columns";
  readonly cats: readonly string[];
  readonly series: readonly Series[];
  readonly hollow?: { readonly index: number; readonly note: string };
  readonly limit?: { readonly value: number; readonly note: string };
  readonly height?: number;
  readonly mini?: boolean;
}

/** Horizontal bars, one series, the value printed at the end of each; a row `hollow` is "not read yet". A row with
 * `act` is a button that does it (issue 484: Not read yet's bar sends its pile), `busy` while what it asked for is out
 * (issue 1463); its `run` is no part of the signature, so a refresh that only builds a new one draws nothing again. */
export interface BarsSpec extends Common {
  readonly form: "bars";
  readonly rows: readonly { readonly label: string; readonly value: number; readonly hollow?: boolean;
                            readonly note?: string; readonly act?: { readonly words: string; readonly run: () => void;
                                                                    readonly busy?: boolean } }[];
}

/** Stacked horizontal bars: the parts of each row's whole, in `series` order, 2 px apart, the total at the end. */
export interface StackedSpec extends Common {
  readonly form: "stacked";
  readonly series: readonly string[];
  readonly rows: readonly { readonly label: string; readonly parts: readonly number[] }[];
}

/** A dot a row on a log axis, the funnel's form, the count beside each dot and a note under its label. */
export interface DotsSpec extends Common {
  readonly form: "dots";
  readonly rows: readonly { readonly label: string; readonly value: number; readonly note?: string }[];
}

/** One line over categories, a dot on each point. */
export interface LineSpec extends Common {
  readonly form: "line";
  readonly cats: readonly string[];
  readonly values: readonly number[];
  readonly height?: number;
}

export type ChartSpec = ColumnsSpec | BarsSpec | StackedSpec | DotsSpec | LineSpec;

export const FORMS = ["columns", "bars", "stacked", "dots", "line"] as const;

/** The plan's §6.6 sizes. */
export const BAR_MOST = 34;           // px: no bar is thicker
export const END_RADIUS = 4;          // px: the rounded value end
export const GAP = 2;                 // px between neighbours
export const LABEL_SHARE = 0.46;      // of the width: the most a row's labels take
export const MINI_LOW = 52;
export const MINI_HIGH = 62;
export const TEXT_PX = 12;            // the type scale's smallest size, every chart's text

/** "811 postings", "1 posting", "$4.20", "$120". */
export function amount(value: number, unit: Unit): string {
  if (unit === "$") return "$" + (Math.abs(value) >= 100 ? Math.round(value).toLocaleString("en-US") : value.toFixed(2));
  return `${value.toLocaleString("en-US")} ${value === 1 ? unit.one : unit.many}`;
}

/** The number alone, as a bar's end or a dot's side prints it: "811", "$4.20". */
export function figure(value: number, unit: Unit): string {
  return unit === "$" ? amount(value, unit) : value.toLocaleString("en-US");
}

/** An axis tick: "$4", "$0.50", "40", "1k". */
export function tick(value: number, unit: Unit): string {
  if (unit === "$") return "$" + (value % 1 ? value.toFixed(2) : String(value));
  return value >= 1000 && value % 1000 === 0 ? `${value / 1000}k` : value.toLocaleString("en-US");
}

/** The step of a round axis: 1, 2 or 5 times a power of ten, at least `raw`. */
export function nice(raw: number): number {
  if (raw <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  const f = raw / power;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * power;
}

/** Round ticks from zero to at least `max`, about `count` steps; the last tick is the axis's end. */
export function ticks(max: number, count: number): number[] {
  const step = nice(max / count);
  const out: number[] = [];
  for (let i = 0; out.length === 0 || out[out.length - 1]! < max - step * 1e-6; i++) out.push(+(i * step).toFixed(6));
  if (out.length === 1) out.push(+step.toFixed(6));
  return out;
}

/** A sentence's first word with a lower first letter, unless it is an acronym: "Read by the model" -> "read by ...". */
export function lower(name: string): string {
  return /^[A-Z][^A-Z]/.test(name) ? name[0]!.toLowerCase() + name.slice(1) : name;
}

let canvas: CanvasRenderingContext2D | null | undefined;

function context(): CanvasRenderingContext2D | null {
  if (canvas !== undefined) return canvas;
  canvas = null;
  if (typeof document === "undefined" || /jsdom/i.test(navigator.userAgent)) return canvas;
  const made = document.createElement("canvas").getContext("2d");
  if (made) {
    const family = getComputedStyle(document.documentElement).getPropertyValue("--sans").trim() || "sans-serif";
    made.font = `650 ${TEXT_PX}px ${family}`;
    canvas = made;
  }
  return canvas;
}

/** Forget the measuring context, so the next measure reads the font again (once the fonts land). */
export function remeasure(): void {
  canvas = undefined;
}

/** A label's width in px as the chart's text draws it, at its heaviest weight, so it never runs past its room; with no
 * canvas (jsdom), 0.62 of the size a character. */
export function measure(text: string): number {
  const ctx = context();
  return ctx ? Math.ceil(ctx.measureText(text).width) : Math.ceil(text.length * TEXT_PX * 0.62);
}

/** `text` whole if it fits `room` px, else cut with an ellipsis to fit. */
export function cut(text: string, room: number): string {
  if (measure(text) <= room) return text;
  let n = text.length - 1;
  while (n > 1 && measure(text.slice(0, n).trimEnd() + "…") > room) n--;
  return text.slice(0, n).trimEnd() + "…";
}

/** A key a category or row, in order: its label, and from a label's second time on, the label with its count, so no two
 * marks share one (issue 1463). A label keeps its key when its place changes, so its node, and the user's focus, stay. */
export function keysOf(labels: readonly string[]): string[] {
  const used = new Set<string>();
  return labels.map((label) => {
    let key = label;
    for (let n = 2; used.has(key); n++) key = `${label} #${n}`;
    used.add(key);
    return key;
  });
}

/** What keys a chart: its numbers and words, so the same numbers draw nothing again (§6.6). */
export function signature(spec: ChartSpec): string {
  return JSON.stringify(spec);
}
