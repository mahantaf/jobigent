// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Track, an application's
// stations from Found to Sent (the prototype's js/core.js): done stations filled, the current one in the accent, or in
// the waiting color while it waits for the user (`hold`). On a row it is the dots with the current step in words under it;
// `full`, every step named. Moment 7 (§7.1): when it advances, the line to the new station fills left to right in
// 280 ms, then that station's dot grows from 60% to 115% to 100% in 180 ms; under reduced motion it changes at once.

import { useLayoutEffect, useRef, useState } from "react";
import "./kit.css";

export const STAGES = ["Found", "Triaged", "Tailored", "Reviewed", "Filled", "Sent"] as const;

export interface TrackProps {
  /** The current station's index in `steps`; the last one means every station is done. */
  readonly at: number;
  readonly steps?: readonly string[];
  /** The current station waits for the user. */
  readonly hold?: boolean;
  /** Every step named under its dot, for a page's header; on rows only the current one is. */
  readonly full?: boolean;
}

function stateOf(i: number, at: number, last: number, hold: boolean): "done" | "now" | "hold" | "" {
  if (i < at || (i === at && at === last && !hold)) return "done";
  if (i === at) return hold ? "hold" : "now";
  return "";
}

export function Track({ at, steps = STAGES, hold = false, full = false }: TrackProps) {
  const last = steps.length - 1;
  const current = Math.max(0, Math.min(last, at));
  const before = useRef(current);
  const [pop, setPop] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (current > before.current) setPop(current);
    before.current = current;
  }, [current]);
  const word = steps[current] ?? "";
  const label = `Stage: ${word}, ${current + 1} of ${steps.length}${hold ? ", waiting for you" : ""}`;
  const dots = (
    <ol className={full ? "track full" : "track"} aria-label={full ? label : undefined} aria-hidden={full ? undefined : true}>
      {steps.map((step, i) => {
        const state = stateOf(i, current, last, hold);
        const classes = [state, pop === i ? "pop" : ""].filter(Boolean).join(" ");
        return (
          <li key={step} className={classes || undefined} aria-current={i === current ? "step" : undefined}
              onAnimationEnd={() => setPop(null)}>
            <span className="dot" />
            <span className="line" />
            <span className="step">{step}</span>
          </li>
        );
      })}
    </ol>
  );
  if (full) return dots;
  const tone = stateOf(current, current, last, hold);
  return (
    <span className="trackbox">
      {dots}
      <span className={tone === "done" ? "track-word" : `track-word ${tone}`}>
        <span className="vh">{`Stage ${current + 1} of ${steps.length}: `}</span>
        {word}
        {hold ? <span className="vh">, waiting for you</span> : null}
      </span>
    </span>
  );
}
