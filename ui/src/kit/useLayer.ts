// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). An overlay's
// life in one hook: shown while open and for its leaving time after (its out animation, inert meanwhile), a layer of
// the stack while open, focus moved in when it opens and handed back to its opener when it closes.

import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type Layer, focusInto, openLayer, returnFocus } from "./layers";

export type Phase = "closed" | "open" | "leaving";

export interface LayerOptions {
  readonly open: boolean;
  readonly onClose: () => void;
  /** How long its out animation runs, in milliseconds. */
  readonly leaveMs: number;
  /** Tab stays inside it (dialogs, the drawer). */
  readonly trap: boolean;
  /** Where focus goes when it opens; focusInto's order when not given. */
  readonly focus?: (root: HTMLElement) => void;
  /** Focus goes back to the opener when it closes; a menu closed by a click elsewhere says false. */
  readonly refocus?: () => boolean;
  /** Runs once each time it opens, before focus moves. */
  readonly onOpen?: () => void;
}

export function useLayer<E extends HTMLElement>({ open, onClose, leaveMs, trap, focus, refocus, onOpen }: LayerOptions):
  { phase: Phase; ref: RefObject<E | null> } {
  const [phase, setPhase] = useState<Phase>(open ? "open" : "closed");
  const ref = useRef<E | null>(null);
  const opener = useRef<Element | null>(null);
  const giveBack = useRef(false);
  const close = useRef(onClose);
  close.current = onClose;
  const settings = useRef({ focus, refocus, onOpen });
  settings.current = { focus, refocus, onOpen };

  if (open && phase !== "open") setPhase("open");
  if (!open && phase === "open") setPhase("leaving");

  useLayoutEffect(() => {
    if (phase !== "open") return;
    opener.current = document.activeElement;
    settings.current.onOpen?.();
    const layer: Layer = { element: () => ref.current, close: () => close.current(), trap };
    const off = openLayer(layer);
    const root = ref.current;
    if (root !== null) (settings.current.focus ?? focusInto)(root);
    return () => {
      off();
      const back = settings.current.refocus?.() ?? true;
      const root = ref.current;
      const inside = root !== null && root.contains(document.activeElement);
      giveBack.current = back || inside || document.activeElement === document.body || document.activeElement === null;
    };
  }, [phase, trap]);

  // Focus goes back in the layout phase: React puts focus back where it was once it has changed the page, so a focus
  // moved while it does so wouldn't hold.
  useLayoutEffect(() => {
    if (phase === "open" || !giveBack.current) return;
    giveBack.current = false;
    returnFocus(opener.current);
  }, [phase]);

  // Taken out of the page while open: focus goes back once the page has settled.
  useLayoutEffect(() => () => {
    if (!giveBack.current) return;
    giveBack.current = false;
    const back = opener.current;
    queueMicrotask(() => returnFocus(back));
  }, []);

  useEffect(() => {
    if (phase !== "leaving") return;
    const timer = window.setTimeout(() => setPhase("closed"), leaveMs);
    return () => window.clearTimeout(timer);
  }, [phase, leaveMs]);

  return { phase, ref };
}
