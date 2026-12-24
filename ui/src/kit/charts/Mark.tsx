// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). One mark of a chart:
// a group in the Tab order, read out as a sentence, its number first ("811 postings. 3.0% of the step above. Read by
// the model."), with a hit area larger than the mark. Hover, keyboard focus or a tap shows the chart's one tooltip for
// it (Chart.tsx); Escape or leaving hides it, and leaving a hovered mark brings back the focused one's. A mark with an
// action (issue 484: a bar of Insights' Not read yet sends its pile) is a button: its sentence ends with what it does,
// and a click, a tap, Enter or Space does it.

import { type KeyboardEvent, type PointerEvent, type ReactNode, createContext, useContext } from "react";

export type Opened = "pointer" | "focus" | "tap";

export interface Tips {
  show(id: string, head: string, rest: string, by: Opened, at: Element): void;
  /** Hides the tooltip if it is `id`'s (any mark's with null) and was opened one of the ways `by` names (any way with
   * null). */
  hide(id: string | null, by: readonly Opened[] | null): void;
}

export const TipContext = createContext<Tips | null>(null);

/** The sentence a mark is read out as: its number with its unit, then what it is, each part ending in a stop. */
export function sentence(head: string, rest: string): string {
  return [head, rest].filter(Boolean).map((p) => (/[.?!]$/.test(p) ? p : p + ".")).join(" ");
}

export interface MarkProps {
  readonly id: string;
  /** The value with its unit: "811 postings". */
  readonly head: string;
  /** What it is, after the number: "3.0% of the step above. Read by the model". */
  readonly rest: string;
  readonly children: ReactNode;
  /** What the mark does when pressed, and its words at the end of its sentence ("Send this pile to the model."). */
  readonly act?: MarkAct;
}

export interface MarkAct {
  readonly words: string;
  readonly run: () => void;
  /** What it asked for is still out: the mark says so, as a busy button does. */
  readonly busy?: boolean;
}

export function Mark({ id, head, rest, children, act }: MarkProps) {
  const tips = useContext(TipContext);
  const show = (by: Opened) => (e: { currentTarget: Element }) => tips?.show(id, head, rest, by, e.currentTarget);
  return (
    <g className={act ? "mark act" : "mark"} tabIndex={0} role={act ? "button" : "img"}
       aria-label={act ? `${sentence(head, rest)} ${act.words}` : sentence(head, rest)} aria-busy={act?.busy || undefined} data-mark={id}
       onPointerEnter={(e: PointerEvent<SVGGElement>) => { if (e.pointerType === "mouse") show("pointer")(e); }}
       onPointerLeave={(e: PointerEvent<SVGGElement>) => { if (e.pointerType === "mouse") tips?.hide(id, ["pointer"]); }}
       onFocus={show("focus")}
       onBlur={() => tips?.hide(id, ["focus", "tap"])}
       onClick={(e) => { show("tap")(e); act?.run(); }}
       onKeyDown={(e: KeyboardEvent<SVGGElement>) => {
         if (e.key === "Escape") tips?.hide(null, null);
         else if (act && (e.key === "Enter" || e.key === " ")) {
           e.preventDefault();
           act.run();
         }
       }}>
      {children}
    </g>
  );
}
