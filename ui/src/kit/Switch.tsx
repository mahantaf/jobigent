// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Switch, on Radix's
// Switch: a button with role="switch" and `aria-checked`, its words beside it as its label, Space and Enter turning
// it as a button does. Off it is --line-strong, on the accent; its knob slides 16 px in 200 ms, at once under reduced
// motion. The button is the target, 40 px tall on a phone (§9), with the track drawn inside it.

import * as Radix from "@radix-ui/react-switch";
import { type ReactNode, useId } from "react";
import "./kit.css";

export interface SwitchProps {
  readonly checked: boolean;
  readonly onChange: (checked: boolean) => void;
  /** Its words, beside it; clicking them turns it too. */
  readonly children: ReactNode;
  readonly disabled?: boolean;
}

export function Switch({ checked, onChange, children, disabled = false }: SwitchProps) {
  const id = useId();
  return (
    <span className="switch-row">
      <Radix.Root id={id} className="switch" checked={checked} onCheckedChange={onChange} disabled={disabled}
                  aria-labelledby={`${id}-words`} />
      <label htmlFor={id} id={`${id}-words`}>{children}</label>
    </span>
  );
}
