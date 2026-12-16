// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). The small marks of the
// plan's §6.5, from the prototype's css/app.css and js/core.js: Pill, a state in a word, in one of the meaning colors;
// Tag, a flag beside it, outlined; and Fit, "fit 86%" with its bar, green at 65 and over and amber under 55.

import type { CSSProperties, ReactNode } from "react";
import "./kit.css";

/** A listed company's Priority tag's hover, wherever the tag shows (the classic console's PRIORITY_HOVER, issue 932). */
export const PRIORITY_HOVER = "On your by-hand list: you apply yourself; its form questions are drafted, and the pipeline "
  + "never fills its form";

export const TONES = ["plain", "go", "wait", "stop", "accent", "line"] as const;
export type Tone = (typeof TONES)[number];

export function Pill({ tone = "plain", children }: { readonly tone?: Tone; readonly children: ReactNode }) {
  return <span className={tone === "plain" ? "pill" : `pill ${tone}`}>{children}</span>;
}

export function Tag({ children, title }: { readonly children: ReactNode; readonly title?: string }) {
  return <span className="tag" title={title}>{children}</span>;
}

export const FIT_HIGH = 65;                             // at or over: green
export const FIT_LOW = 55;                              // under: amber, the triage's skip line (rule 1)

/** "fit 86%": the share a posting's requirements are met, computed in Python, never given by the model. */
export function Fit({ value }: { readonly value: number | null | undefined }) {
  if (value === null || value === undefined) return null;
  const n = Math.max(0, Math.min(100, Math.round(value)));
  const band = n >= FIT_HIGH ? "fit hi" : n < FIT_LOW ? "fit lo" : "fit";
  return (
    <span className={band} style={{ "--v": `${n}%` } as CSSProperties}>
      <span className="unit">fit</span>{" "}
      <i aria-hidden="true" />
      {`${n}%`}
    </span>
  );
}
