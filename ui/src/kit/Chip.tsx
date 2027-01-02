// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Chip: a filter the user turns
// on and off (`aria-pressed`), with its count beside its words in the second ink. A count of zero isn't drawn, except
// on the pressed chip, so the user can see why the list is empty. Chips: a row of them under a label.

import type { ReactNode } from "react";
import "./kit.css";

export interface ChipProps {
  readonly pressed: boolean;
  readonly onPress: (pressed: boolean) => void;
  readonly children: ReactNode;
  readonly count?: number | null;
  readonly disabled?: boolean;
}

/** Whether a chip draws its count: any count but zero, and zero too on the pressed one. */
export function drawsCount(count: number | null | undefined, pressed: boolean): boolean {
  return count !== null && count !== undefined && (count !== 0 || pressed);
}

export function Chip({ pressed, onPress, children, count, disabled = false }: ChipProps) {
  return (
    <button type="button" className="chip" aria-pressed={pressed} disabled={disabled} onClick={() => onPress(!pressed)}>
      {children}
      {drawsCount(count, pressed) ? <span className="n">{count}</span> : null}
    </button>
  );
}

export function Chips({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div className="chips" role="group" aria-label={label}>
      <span className="chip-label" aria-hidden="true">{label}</span>
      {children}
    </div>
  );
}
