// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md; issue
// 2420). The Ask of something a refresh can take off the page while the user reads it: a waiting job's Now, whose line goes
// once the job runs, and Tailor selected, whose list can empty. `openAsk` asks it from anywhere; the frame's one AskHost
// draws it, outside every row and list, so only the user's answer, Not now or another page closes it.

import { useEffect, useRef, useSyncExternalStore } from "react";
import { useLocation } from "react-router";
import { Ask, type AskProps } from "./Ask";

export type AskSpec = Omit<AskProps, "open" | "onClose">;

interface Asked {
  readonly id: number;
  readonly spec: AskSpec;
  /** false once closed: kept while it fades, until the next one. */
  readonly open: boolean;
}

let asked: Asked | null = null;
const listeners = new Set<() => void>();

function changed(next: Asked | null): void {
  asked = next;
  for (const listener of listeners) listener();
}

/** Asks a paid question, in place of the one open. */
export function openAsk(spec: AskSpec): void {
  changed({ id: (asked?.id ?? 0) + 1, spec, open: true });
}

/** Closes the question `id`, or the one open. One no longer shown closes nothing: its late reply isn't the next one's. */
function closeAsk(id = asked?.id): void {
  if (asked?.open && asked.id === id) changed({ ...asked, open: false });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The question asked by `openAsk`, once in the frame; it goes with its page. */
export function AskHost() {
  const now = useSyncExternalStore(subscribe, () => asked);
  const { pathname } = useLocation();
  const page = useRef(pathname);
  useEffect(() => {
    if (page.current !== pathname) closeAsk();
    page.current = pathname;
  }, [pathname]);
  return now === null ? null : <Ask key={now.id} {...now.spec} open={now.open} onClose={() => closeAsk(now.id)} />;
}
