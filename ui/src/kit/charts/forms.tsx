// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). The five forms of the
// plan's §6.6, drawn as SVG at the chart's real width with no library: columns (one series or several side by side),
// horizontal bars, stacked horizontal bars, dots on a log axis, and a line. One axis a chart, from zero but the funnel's
// log axis; bars at most 34 px thick with 4 px rounded value ends and 2 px between neighbours; hairline grid lines; no
// frame; text in the text tokens, never a series color. Each mark is a `Mark`: reachable with Tab, read out as a
// sentence, its number shown on hover, focus or a tap (Chart.tsx). Row labels take up to 46% of the width and a longer
// one is cut with an ellipsis; axis text that would collide is thinned, and the first and last stay inside the chart.

import { type ReactNode } from "react";
import {
  BAR_MOST, type BarsSpec, type ChartSpec, type ColumnsSpec, type DotsSpec, END_RADIUS, GAP, LABEL_SHARE, type LineSpec,
  MINI_HIGH, MINI_LOW, type StackedSpec, amount, cut, figure, keysOf, lower, measure, tick, ticks,
} from "./scale";
import { Mark } from "./Mark";

/** What a form draws at a width: its height and its SVG's children. */
export interface Drawn {
  readonly height: number;
  readonly body: ReactNode;
}

const ROW = 30;               // px a row of bars
const BAR = 16;               // px: a horizontal bar's thickness
const DOT_ROW = 46;           // px a row of the log axis
const PAD = 4;
const LEAST = 2;              // px: the shortest hollow mark, so its dashed outline shows at zero (issue 1463)

/** A column from the baseline up, its value end rounded. */
function column(x: number, top: number, width: number, base: number, cls: string): ReactNode {
  const h = base - top;
  if (h <= 0 || width <= 0) return null;
  const r = Math.min(END_RADIUS, width / 2, h);
  return <path className={cls} d={`M${x},${base} V${top + r} Q${x},${top} ${x + r},${top} H${x + width - r} Q${x + width},${top} ${x + width},${top + r} V${base} Z`} />;
}

/** A bar from the axis to the right, its value end rounded when `end`, else square (a part inside a stack). */
function bar(x: number, y: number, width: number, height: number, cls: string, end = true): ReactNode {
  if (width <= 0) return null;
  if (!end) return <rect className={cls} x={x} y={y} width={width} height={height} />;
  const r = Math.min(END_RADIUS, height / 2, width);
  return <path className={cls} d={`M${x},${y} H${x + width - r} Q${x + width},${y} ${x + width},${y + r} V${y + height - r} Q${x + width},${y + height} ${x + width - r},${y + height} H${x} Z`} />;
}

/** The sentence after a mark's number: its notes, then what it is. */
function rest(...parts: (string | undefined)[]): string {
  return parts.filter((p): p is string => !!p).join(". ");
}

/** Where each category's axis label goes, or none: thinned so no two touch, each kept inside the chart. */
function catLabels(cats: readonly string[], keys: readonly string[], centers: readonly number[], band: number, width: number, mini: boolean,
                   y: number): ReactNode[] {
  const widths = cats.map(measure);
  const out: ReactNode[] = [];
  const n = cats.length;
  if (mini) {
    if (n === 0) return out;
    out.push(<text key="first" className="l" x={centers[0]! - band / 2 + 1} y={y} textAnchor="start">{cats[0]}</text>);
    if (n > 1) out.push(<text key="last" className="l" x={centers[n - 1]! + band / 2 - 1} y={y} textAnchor="end">{cats[n - 1]}</text>);
    return out;
  }
  const step = Math.max(1, Math.ceil((Math.max(0, ...widths) + 8) / Math.max(1, band)));
  for (let i = 0; i < n; i += step) {
    const half = widths[i]! / 2;
    const x = Math.min(Math.max(centers[i]!, half + 1), width - half - 1);
    out.push(<text key={`label-${keys[i]}`} className="l" x={x} y={y} textAnchor="middle">{cats[i]}</text>);
  }
  return out;
}

/** The room a column of row labels takes: what the longest needs, at least 72 px, at most 46% of the width. */
function labelRoom(labels: readonly string[], width: number): number {
  return Math.round(Math.min(width * LABEL_SHARE, Math.max(72, Math.max(0, ...labels.map(measure)) + 18)));
}

export function columnsHeight(s: ColumnsSpec): number {
  return s.mini ? Math.min(MINI_HIGH, Math.max(MINI_LOW, s.height ?? 56)) : (s.height ?? 200);
}

function columns(s: ColumnsSpec, W: number): Drawn {
  const mini = !!s.mini;
  const H = columnsHeight(s);
  const top = Math.max(1, ...s.series.flatMap((x) => x.values), s.limit?.value ?? 0);
  const tk = ticks(top, mini ? 2 : 4);
  const max = tk[tk.length - 1]!;
  const L = mini ? 0 : Math.max(...tk.map((v) => measure(tick(v, s.unit)))) + 8;
  const R = mini ? 0 : 6;
  const T = mini ? 4 : 10;
  const B = mini ? 16 : 25;
  const w = Math.max(1, W - L - R);
  const h = H - T - B;
  const base = T + h;
  const y = (v: number) => base - (v / max) * h;
  const n = Math.max(1, s.cats.length);
  const band = w / n;
  const k = Math.max(1, s.series.length);
  const thick = Math.max(1, Math.min(mini ? 18 : BAR_MOST, (band * 0.7 - GAP * (k - 1)) / k));
  const keys = keysOf(s.cats);
  const centers = s.cats.map((_, i) => L + band * i + band / 2);
  const body: ReactNode[] = [];
  if (!mini) {
    tk.forEach((v) => {
      body.push(<line key={`g${v}`} className="grid" x1={L} x2={W - R} y1={y(v)} y2={y(v)} />);
      body.push(<text key={`t${v}`} className="tk" x={L - 6} y={y(v) + 4} textAnchor="end">{tick(v, s.unit)}</text>);
    });
  }
  body.push(<line key="axis" className="axis" x1={L} x2={W - R} y1={base} y2={base} />);
  s.cats.forEach((cat, i) => {
    const cx = centers[i]!;
    const x0 = cx - (thick * k + GAP * (k - 1)) / 2;
    const hollow = s.hollow?.index === i;
    const head = s.series.length === 1
      ? amount(s.series[0]!.values[i] ?? 0, s.unit)
      : s.series.map((se) => `${amount(se.values[i] ?? 0, s.unit)} ${lower(se.name)}`).join(", ");
    body.push(
      <Mark key={keys[i]} id={keys[i]!} head={head} rest={rest(hollow ? s.hollow!.note : undefined, cat)}>
        <rect className="hit" x={L + band * i + 1} y={T} width={Math.max(1, band - 2)} height={h} rx={4} />
        {s.series.map((se, j) => (
          <g key={se.name}>{column(x0 + j * (thick + GAP), Math.min(y(se.values[i] ?? 0), hollow ? base - LEAST : base), thick, base,
                                   hollow ? "hollow" : s.series.length === 1 ? "s0" : `s${j + 1}`)}</g>
        ))}
      </Mark>,
    );
  });
  if (s.limit && s.limit.value > 0) {
    body.push(<line key="limit" className="limit" x1={L} x2={W - R} y1={y(s.limit.value)} y2={y(s.limit.value)}
                    role="img" aria-label={`${s.limit.note}: ${amount(s.limit.value, s.unit)}`} />);
  }
  body.push(...catLabels(s.cats, keys, centers, band, W, mini, H - (mini ? 3 : 6)));
  return { height: H, body };
}

export function barsHeight(s: BarsSpec): number {
  return PAD + s.rows.length * ROW + PAD;
}

function bars(s: BarsSpec, W: number): Drawn {
  const H = barsHeight(s);
  const L = labelRoom(s.rows.map((r) => r.label), W);
  const R = Math.max(0, ...s.rows.map((r) => measure(figure(r.value, s.unit)))) + 12;
  const w = Math.max(1, W - L - R);
  const max = Math.max(1, ...s.rows.map((r) => r.value));
  const keys = keysOf(s.rows.map((r) => r.label));
  const body: ReactNode[] = [];
  s.rows.forEach((r, i) => {
    const top = PAD + i * ROW;
    const long = r.value > 0 || r.hollow ? Math.max(LEAST, (r.value / max) * w) : 0;
    const words = [
      <text key="l" className="l" x={L - 8} y={top + 18} textAnchor="end">{cut(r.label, L - 12)}</text>,
      <text key="v" className="v" x={L + long + 6} y={top + 18}>{figure(r.value, s.unit)}</text>,
    ];
    // A button holds no words of its own, so its name, its sentence, is all a screen reader hears; its words are drawn
    // over it and let the pointer through (issue 484).
    body.push(
      <Mark key={keys[i]} id={keys[i]!} head={amount(r.value, s.unit)} rest={rest(r.note, r.label)}
            {...(r.act ? { act: r.act } : {})}>
        <rect className="hit" x={0} y={top} width={W} height={ROW - GAP} rx={4} />
        {r.act ? null : words[0]}
        {bar(L, top + (ROW - GAP - BAR) / 2, long, BAR, r.hollow ? "hollow" : "s0")}
        {r.act ? null : words[1]}
      </Mark>,
    );
    if (r.act) body.push(<g key={`words-${keys[i]}`} className="act-words" aria-hidden="true">{words}</g>);
  });
  body.push(<line key="axis" className="axis" x1={L} x2={L} y1={PAD} y2={H - PAD} />);
  return { height: H, body };
}

const STACK_TOP = 18;

export function stackedHeight(s: StackedSpec): number {
  return STACK_TOP + s.rows.length * ROW + PAD;
}

function stacked(s: StackedSpec, W: number): Drawn {
  const H = stackedHeight(s);
  const totals = s.rows.map((r) => r.parts.reduce((a, b) => a + b, 0));
  const tk = ticks(Math.max(1, ...totals), 4);
  const max = tk[tk.length - 1]!;
  const L = labelRoom(s.rows.map((r) => r.label), W);
  const R = Math.max(measure(tick(max, s.unit)) / 2, ...totals.map((t) => measure(figure(t, s.unit)))) + 12;
  const w = Math.max(1, W - L - R);
  const x = (v: number) => L + (v / max) * w;
  const keys = keysOf(s.rows.map((r) => r.label));
  const body: ReactNode[] = [];
  tk.forEach((v) => {
    body.push(<line key={`g${v}`} className="grid" x1={x(v)} x2={x(v)} y1={STACK_TOP} y2={H - PAD} />);
    body.push(<text key={`t${v}`} className="tk" x={x(v)} y={12} textAnchor="middle">{tick(v, s.unit)}</text>);
  });
  s.rows.forEach((r, i) => {
    const top = STACK_TOP + i * ROW;
    const y0 = top + (ROW - GAP - BAR) / 2;
    const last = r.parts.reduce((at, v, j) => (v > 0 ? j : at), -1);
    let at = L;
    const pieces: ReactNode[] = [];
    r.parts.forEach((v, j) => {
      if (v <= 0) return;
      const long = Math.max(2, (v / max) * w);
      pieces.push(<g key={j}>{bar(at, y0, j === last ? long : Math.max(1, long - GAP), BAR, `s${j + 1}`, j === last)}</g>);
      at += long;
    });
    const parts = r.parts.map((v, j) => `${figure(v, s.unit)} ${lower(s.series[j] ?? "")}`).join(", ");
    body.push(
      <Mark key={keys[i]} id={keys[i]!} head={amount(totals[i]!, s.unit)} rest={rest(parts, r.label)}>
        <rect className="hit" x={0} y={top} width={W} height={ROW - GAP} rx={4} />
        <text className="l" x={L - 8} y={top + 18} textAnchor="end">{cut(r.label, L - 12)}</text>
        {pieces}
        <text className="v" x={at + 6} y={top + 18}>{figure(totals[i]!, s.unit)}</text>
      </Mark>,
    );
  });
  body.push(<line key="axis" className="axis" x1={L} x2={L} y1={STACK_TOP} y2={H - PAD} />);
  return { height: H, body };
}

const DOTS_TOP = 20;

export function dotsHeight(s: DotsSpec): number {
  return DOTS_TOP + s.rows.length * DOT_ROW;
}

function dots(s: DotsSpec, W: number): Drawn {
  const H = dotsHeight(s);
  const top = Math.max(1, Math.ceil(Math.log10(Math.max(10, ...s.rows.map((r) => r.value)))));
  const L = labelRoom(s.rows.flatMap((r) => (r.note ? [r.label, r.note] : [r.label])), W);
  const R = Math.max(measure(tick(10 ** top, s.unit)) / 2, ...s.rows.map((r) => measure(figure(r.value, s.unit)) + 12)) + 8;
  const w = Math.max(1, W - L - R);
  const x = (v: number) => L + (v <= 1 ? 0 : (Math.log10(v) / top) * w);
  const body: ReactNode[] = [];
  const keys = keysOf(s.rows.map((r) => r.label));
  let free = -Infinity;                                  // where the last tick label shown ends
  for (let p = 0; p <= top; p++) {
    const v = 10 ** p;
    const half = measure(tick(v, s.unit)) / 2;
    body.push(<line key={`g${p}`} className="grid" x1={x(v)} x2={x(v)} y1={DOTS_TOP} y2={H - 6} />);
    if (x(v) - half < free + 6) continue;                 // every gridline stays; a label that would touch is left out
    free = x(v) + half;
    body.push(<text key={`t${p}`} className="tk" x={x(v)} y={12} textAnchor="middle">{tick(v, s.unit)}</text>);
  }
  s.rows.forEach((r, i) => {
    const y0 = DOTS_TOP + i * DOT_ROW;
    body.push(
      <Mark key={keys[i]} id={keys[i]!} head={amount(r.value, s.unit)} rest={rest(r.note, r.label)}>
        <rect className="hit" x={0} y={y0} width={W} height={DOT_ROW - 4} rx={4} />
        <line className="grid" x1={L} x2={x(r.value)} y1={y0 + 16} y2={y0 + 16} />
        <text className="l" x={L - 12} y={y0 + 20} textAnchor="end">{cut(r.label, L - 16)}</text>
        {r.note ? <text className="tk" x={L - 12} y={y0 + 35} textAnchor="end">{cut(r.note, L - 16)}</text> : null}
        <circle className="pt" cx={x(r.value)} cy={y0 + 16} r={6} />
        <text className="v" x={x(r.value) + 12} y={y0 + 20}>{figure(r.value, s.unit)}</text>
      </Mark>,
    );
  });
  return { height: H, body };
}

export function lineHeight(s: LineSpec): number {
  return s.height ?? 170;
}

function line(s: LineSpec, W: number): Drawn {
  const H = lineHeight(s);
  const tk = ticks(Math.max(1, ...s.values), 3);
  const max = tk[tk.length - 1]!;
  const L = Math.max(...tk.map((v) => measure(tick(v, s.unit)))) + 8;
  const R = 14;
  const T = 12;
  const B = 25;
  const w = Math.max(1, W - L - R);
  const h = H - T - B;
  const n = s.cats.length;
  const inset = Math.min(22, w / Math.max(2, n * 2));
  const x = (i: number) => L + (n <= 1 ? w / 2 : inset + (i * (w - inset * 2)) / (n - 1));
  const y = (v: number) => T + h - (v / max) * h;
  const body: ReactNode[] = [];
  tk.forEach((v) => {
    body.push(<line key={`g${v}`} className="grid" x1={L} x2={W - R} y1={y(v)} y2={y(v)} />);
    body.push(<text key={`t${v}`} className="tk" x={L - 6} y={y(v) + 4} textAnchor="end">{tick(v, s.unit)}</text>);
  });
  body.push(<line key="axis" className="axis" x1={L} x2={W - R} y1={T + h} y2={T + h} />);
  body.push(<polyline key="ln" className="ln" points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />);
  const keys = keysOf(s.cats);
  const band = n <= 1 ? w : (w - inset * 2) / (n - 1);
  s.cats.forEach((cat, i) => {
    const v = s.values[i] ?? 0;
    body.push(
      <Mark key={keys[i]} id={keys[i]!} head={amount(v, s.unit)} rest={cat}>
        <rect className="hit" x={x(i) - Math.min(22, band / 2)} y={T} width={Math.min(44, band)} height={h} rx={4} />
        <circle className="pt" cx={x(i)} cy={y(v)} r={5} />
      </Mark>,
    );
  });
  body.push(...catLabels(s.cats, keys, s.cats.map((_, i) => x(i)), band, W, false, H - 6));
  return { height: H, body };
}

/** A chart's height before its width is known, so its box is reserved and nothing moves when it is drawn. */
export function heightOf(s: ChartSpec): number {
  switch (s.form) {
    case "columns": return columnsHeight(s);
    case "bars": return barsHeight(s);
    case "stacked": return stackedHeight(s);
    case "dots": return dotsHeight(s);
    case "line": return lineHeight(s);
  }
}

export function draw(s: ChartSpec, width: number): Drawn {
  switch (s.form) {
    case "columns": return columns(s, width);
    case "bars": return bars(s, width);
    case "stacked": return stacked(s, width);
    case "dots": return dots(s, width);
    case "line": return line(s, width);
  }
}
