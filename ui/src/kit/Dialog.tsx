// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). Dialog (the
// plan's §4.10, §9 and §17.2): anchored at the top, so it never moves when its content does; 560 px wide, or wider;
// on a phone a sheet of one fixed height from the bottom. Its header stays put and its body scrolls. Its error line
// sits above its buttons and clears on the user's next edit inside it. It traps focus, Escape closes it (one layer: a menu
// open inside it closes first), a click on the scrim closes it, focus goes back to what opened it or to the page's
// heading, and it clears any toast as it opens. It comes in over 200 ms and leaves in 150 ms (moment 11); with `ease`
// its body's height eases over 200 ms when its content changes (moment 10). Drawn as the browser's `<dialog open>`
// with aria-modal, so the frame's single keys stay off while it shows.

import { type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "./Button";
import { clearToasts } from "./Toast";
import { useLayer } from "./useLayer";
import "./overlays.css";

export interface DialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: ReactNode;
  readonly children?: ReactNode;
  /** Its buttons, the filled one last. */
  readonly footer?: ReactNode;
  /** One sentence above its buttons; it clears on the next edit inside the dialog. */
  readonly error?: string | null;
  /** Told when the next edit cleared the error, so the caller can drop it too. */
  readonly onEdit?: () => void;
  readonly width?: "md" | "wide";
  /** The body's height eases when its content changes (the Add dialog's tabs, moment 10). */
  readonly ease?: boolean;
  readonly "data-k"?: string;
}

/** How long a dialog takes to leave (moment 11). */
export const DIALOG_OUT_MS = 150;

function Eased({ children }: { readonly children: ReactNode }) {
  const outer = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  useLayoutEffect(() => {
    const box = inner.current;
    if (box === null || typeof ResizeObserver === "undefined") return;
    setHeight(box.offsetHeight);
    const watch = new ResizeObserver(() => setHeight(box.offsetHeight));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);
  return (
    <div ref={outer} className={`dlg-ease${height === null ? "" : " sized"}`}
         style={height === null ? undefined : { height }} data-ease="">
      <div ref={inner}>{children}</div>
    </div>
  );
}

export function Dialog({ open, onClose, title, children, footer, error = null, onEdit, width = "md", ease = false,
                         "data-k": k }: DialogProps) {
  const id = useId();
  const { phase, ref } = useLayer<HTMLDialogElement>({ open, onClose, leaveMs: DIALOG_OUT_MS, trap: true,
                                                       onOpen: clearToasts });
  const [hidden, setHidden] = useState<string | null>(null);
  if (error === null && hidden !== null) setHidden(null);     // the same sentence set again later shows again
  if (phase === "closed") return null;
  const shown = error !== null && error !== hidden ? error : null;
  const edited = () => {
    if (shown === null) return;
    setHidden(shown);
    onEdit?.();
  };
  const leaving = phase === "leaving";
  return createPortal(
    <div className={`ov-wrap dlg-wrap${leaving ? " out" : ""}`} inert={leaving} data-layer="dialog">
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <dialog ref={ref} open className={`dialog${width === "wide" ? " wide" : ""}`} aria-modal="true"
              aria-labelledby={`${id}-t`} onInput={edited} onChange={edited} data-k={k}>
        <div className="dlg-head">
          <h2 id={`${id}-t`} tabIndex={-1}>{title}</h2>
          <Button kind="quiet" size="sm" icon aria-label="Close" onClick={onClose}>
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </Button>
        </div>
        <div className="dlg-body">{ease ? <Eased>{children}</Eased> : children}</div>
        {shown !== null && <p className="dlg-error" role="alert" data-error="">{shown}</p>}
        {footer !== undefined && <div className="dlg-foot">{footer}</div>}
      </dialog>
    </div>,
    document.body,
  );
}
