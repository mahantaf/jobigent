// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Fold: what most evenings
// don't need, behind its summary line, in the browser's own <details>, so Enter and Space open it with no script; the
// chevron turns in 200 ms. The summary is 40 px tall on a phone (§9).

import type { ReactNode } from "react";
import "./kit.css";

export interface FoldProps {
  readonly summary: ReactNode;
  readonly children: ReactNode;
  readonly open?: boolean;
  readonly onToggle?: (open: boolean) => void;
}

export function Fold({ summary, children, open, onToggle }: FoldProps) {
  return (
    <details className="fold" open={open} onToggle={(event) => onToggle?.(event.currentTarget.open)}>
      <summary>{summary}</summary>
      <div className="fold-body">{children}</div>
    </details>
  );
}
