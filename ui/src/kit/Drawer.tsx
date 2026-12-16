// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). Drawer (the
// plan's §4 and §9): a panel from the right, 680 px at most and the whole width on a phone, over a light scrim that
// leaves the list beside it readable and starts past the rail. Its header and foot stay put and its body scrolls. It
// traps focus, takes focus to its heading as it opens, Escape or a click on the scrim closes it, and focus goes back
// to what opened it, or to the page's heading when that is gone. `aside` sits beside the heading, before Close: the
// posting drawer's Open full page (issue 892). In over 280 ms, out in 200 ms, 40 px of travel times
// `--m`. Drawn as the browser's `<dialog open>` with aria-modal, so the frame's single keys stay off while it shows.

import { type ReactNode, useId } from "react";
import { createPortal } from "react-dom";
import { Button } from "./Button";
import { focusInto } from "./layers";
import { useLayer } from "./useLayer";
import "./overlays.css";

export interface DrawerProps {
  readonly open: boolean;
  readonly onClose: () => void;
  /** Its heading. */
  readonly title: ReactNode;
  /** A line under the heading. */
  readonly sub?: ReactNode;
  /** Beside the heading, before Close (issue 892). */
  readonly aside?: ReactNode;
  readonly children?: ReactNode;
  readonly footer?: ReactNode;
  readonly "data-k"?: string;
}

export const DRAWER_OUT_MS = 200;

function toHeading(root: HTMLElement): void {
  const heading = root.querySelector<HTMLElement>(".dlg-head h2");
  if (heading !== null) heading.focus({ preventScroll: true });
  else focusInto(root);
}

export function Drawer({ open, onClose, title, sub, aside, children, footer, "data-k": k }: DrawerProps) {
  const id = useId();
  const { phase, ref } = useLayer<HTMLDialogElement>({ open, onClose, leaveMs: DRAWER_OUT_MS, trap: true,
                                                       focus: toHeading });
  if (phase === "closed") return null;
  const leaving = phase === "leaving";
  return createPortal(
    <div className={`ov-wrap drawer-wrap${leaving ? " out" : ""}`} inert={leaving} data-layer="drawer">
      <div className="scrim light" onClick={onClose} aria-hidden="true" />
      <dialog ref={ref} open className="drawer" aria-modal="true" aria-labelledby={`${id}-t`} data-k={k}>
        <div className="dlg-head">
          <div className="grow">
            <h2 id={`${id}-t`} tabIndex={-1}>{title}</h2>
            {sub !== undefined && <p className="drawer-sub">{sub}</p>}
          </div>
          {aside}
          <Button kind="quiet" icon aria-label="Close" onClick={onClose}>
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </Button>
        </div>
        <div className="drawer-body">{children}</div>
        {footer !== undefined && <div className="dlg-foot">{footer}</div>}
      </dialog>
    </div>,
    document.body,
  );
}
