// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Button in the plan's six
// kinds (§6.5): filled, the one a view; tonal, a row's or a card's next step; outlined, an optional action; quiet, a
// tertiary one, which takes a border on a phone; ink, for Add; and danger. Colored by what it does (issue 1075): a kind
// is its rank, and its color says what it does, the accent for the view's one step, the safe color for an optional
// step that spends nothing (outlined, the default), the stop color for one that destroys (danger), and the paid color,
// `paid`, for every button that opens the Ask or spends, whatever its rank. Waiting (§4.15): while `waiting`, or while
// the promise its `onClick` returned is still open, it keeps its width (its label stays, unseen), shows a spinner, is
// `aria-busy`, ignores a second click and stays focusable, since it is never `disabled` for it.

import { type ButtonHTMLAttributes, type MouseEvent, type ReactNode, type Ref, useEffect, useRef, useState } from "react";
import "./kit.css";

export const KINDS = ["filled", "tonal", "outlined", "quiet", "ink", "danger"] as const;
export type Kind = (typeof KINDS)[number];

export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick"> {
  readonly kind?: Kind;
  readonly size?: "md" | "sm";
  /** A button holding only an icon: square; its name comes from `aria-label`. */
  readonly icon?: boolean;
  /** Waiting on a request it started (§4.15). */
  readonly waiting?: boolean;
  /** It opens the Ask, or is the Ask's own button: drawn in the paid color at its rank (issue 1075). */
  readonly paid?: boolean;
  /** A promise returned keeps the button waiting until it settles. */
  readonly onClick?: (event: MouseEvent<HTMLButtonElement>) => unknown;
  readonly children?: ReactNode;
  readonly ref?: Ref<HTMLButtonElement>;
}

/** The spinner a waiting button shows; three stepping dots under reduced motion (§7.2). */
export function Spinner() {
  return <span className="spin" aria-hidden="true" />;
}

function isPromise(value: unknown): value is PromiseLike<unknown> {
  return typeof value === "object" && value !== null && typeof (value as { then?: unknown }).then === "function";
}

export function Button({
  kind = "outlined", size = "md", icon = false, waiting = false, paid = false, onClick, className, children, type = "button",
  ref, ...rest
}: ButtonProps) {
  const [pending, setPending] = useState(false);
  const inFlight = useRef(false);                        // set at once, so two clicks in one frame start one request
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const busy = waiting || pending;
  const click = (event: MouseEvent<HTMLButtonElement>) => {
    if (busy || inFlight.current) {
      event.preventDefault();
      return;
    }
    const result = onClick?.(event);
    if (isPromise(result)) {
      inFlight.current = true;
      setPending(true);
      const done = () => {
        inFlight.current = false;
        if (alive.current) setPending(false);
      };
      result.then(done, done);
    }
  };
  const classes = ["btn", kind, size === "sm" ? "sm" : "", icon ? "icon" : "", paid ? "paid" : "", className ?? ""]
    .filter(Boolean).join(" ");
  return (
    <button ref={ref} type={type} className={classes} aria-busy={busy || undefined} data-kind={kind}
            data-paid={paid ? "" : undefined} onClick={click} {...rest}>
      <span className="btn-label">{children}</span>
      {busy ? <Spinner /> : null}
    </button>
  );
}
