// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). A chart: one of the
// five forms drawn to its box's width and drawn again when the width changes, its box's height reserved before the
// width is known, so nothing moves when it lands; a legend above the plot for two or more series, in the order the
// marks are drawn; and the chart's one tooltip, the value with its unit first, then what it is, on hover, keyboard
// focus or a tap. Keyed by its numbers (the plan's §6.6): a refresh whose numbers are the same draws nothing again, so
// its nodes stay and an open tooltip stays open.

import { memo, useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { draw, heightOf } from "./forms";
import { Legend, legendOf } from "./Legend";
import { type Opened, TipContext, type Tips } from "./Mark";
import { type ChartSpec, remeasure, signature } from "./scale";
import "./charts.css";

export interface ChartProps {
  readonly spec: ChartSpec;
}

interface Tip {
  readonly id: string;
  readonly head: string;
  readonly rest: string;
  readonly by: Opened;
  readonly at: Element;
}

/** The tooltip, placed above its mark inside the chart's box, or below it when there is no room above. */
function Tooltip({ tip, box }: { readonly tip: Tip; readonly box: HTMLDivElement | null }) {
  const own = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = own.current;
    if (!el || !box) return;
    const outer = box.getBoundingClientRect();
    const mark = (tip.at.querySelector(".hit") ?? tip.at).getBoundingClientRect();
    const size = el.getBoundingClientRect();
    const left = Math.max(0, Math.min(outer.width - size.width, mark.left - outer.left + mark.width / 2 - size.width / 2));
    let top = mark.top - outer.top - size.height - 6;
    if (mark.top - size.height - 6 < 0) top = mark.bottom - outer.top + 6;
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(top)}px`;
    el.classList.add("on");
  });
  return (
    <div ref={own} className="chart-tip" aria-hidden="true" data-tip={tip.id}>
      <b>{tip.head}</b>
      {tip.rest ? <span>{tip.rest}</span> : null}
    </div>
  );
}

function Drawing({ spec }: ChartProps) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [fonts, setFonts] = useState(0);
  const [tip, setTip] = useState<Tip | null>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const read = () => setWidth(Math.floor(el.clientWidth));
    read();
    const watch = typeof ResizeObserver === "function" ? new ResizeObserver(read) : null;
    watch?.observe(el);
    let live = true;
    void document.fonts?.ready.then(() => {
      if (!live) return;
      remeasure();                                       // the labels' widths change once the font lands
      setFonts(1);
    });
    return () => {
      live = false;
      watch?.disconnect();
    };
  }, []);

  const tips = useMemo<Tips>(() => ({
    show: (id, head, rest, by, at) => setTip({ id, head, rest, by, at }),
    hide: (id, by) => setTip((now) => (!now || (id !== null && now.id !== id) || (by !== null && !by.includes(now.by)) ? now : null)),
  }), []);

  const drawn = useMemo(() => (width > 0 ? draw(spec, width) : null), [spec, width, fonts]);
  const height = drawn?.height ?? heightOf(spec);
  const legend = legendOf(spec);
  const closeOnScroll = useCallback(() => setTip((now) => (now && now.by === "pointer" ? null : now)), []);

  return (
    <div className="chart" data-form={spec.form} data-mini={spec.form === "columns" && spec.mini ? "" : undefined}>
      {legend.length >= 2 ? <Legend items={legend} /> : null}
      <div ref={box} className="chart-box" style={{ height }} onScroll={closeOnScroll}>
        {drawn ? (
          <TipContext.Provider value={tips}>
            <svg viewBox={`0 0 ${width} ${drawn.height}`} width={width} height={drawn.height} role="group"
                 aria-label={spec.title}>
              {drawn.body}
            </svg>
          </TipContext.Provider>
        ) : null}
        {tip && tip.at.isConnected ? <Tooltip tip={tip} box={box.current} /> : null}
      </div>
    </div>
  );
}

/** A chart, drawn again only when its numbers or words change. */
export const Chart = memo(Drawing, (a, b) => a.spec === b.spec || signature(a.spec) === signature(b.spec));
