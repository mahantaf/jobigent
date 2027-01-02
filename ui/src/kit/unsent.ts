// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, A note not added yet;
// issue 2369). The text of a note the user is typing, kept in this browser under its own key until it is added, saved,
// cancelled or cleared by the user, so a box that goes (Escape, a tap outside, another page, a reload) loses nothing; and its
// one send at a time, known to the whole page, so a box closed and opened again while its note is on its way is still
// busy and empties when it lands. A browser that refuses storage keeps the text only while the box is open.

import { useLayoutEffect, useRef, useState } from "react";

export const NOT_ADDED = "Not added yet.";
export const UNSENT_KEY = "proof-unsent:";

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** The text kept under `key`; null when there is none, or when it says no more than what is saved already. */
export function readUnsent(key: string, saved = ""): string | null {
  try {
    const text = storage()?.getItem(UNSENT_KEY + key) ?? null;
    return text === null || !text.trim() || text === saved ? null : text;
  } catch {
    return null;
  }
}

/** Keeps `text` under `key`, or drops what was kept when it is null. */
export function keepUnsent(key: string, text: string | null): void {
  try {
    if (text === null) storage()?.removeItem(UNSENT_KEY + key);
    else storage()?.setItem(UNSENT_KEY + key, text);
  } catch {
    // storage refused: the text lives only while the box is open
  }
}

const onTheWay = new Set<string>();
/** The boxes on screen, each told when a send of `key` starts (null) or ends (what landed, or null when refused). */
const boxes = new Set<(key: string, landed: string | null) => void>();

function tell(key: string, landed: string | null): void {
  for (const box of [...boxes]) box(key, landed);
}

export interface Unsent {
  readonly text: string;
  /** The box opened with text kept from before, which is still unsent: it says NOT_ADDED. */
  readonly kept: boolean;
  /** Its note is on its way: the button is busy. */
  readonly sending: boolean;
  readonly type: (text: string) => void;
  /** Back to what is saved, nothing kept: Cancel. */
  readonly drop: () => void;
  /** Sends the text through `go`, which says whether it landed; does nothing while one is on its way. */
  readonly sendOnce: (go: (text: string) => Promise<boolean>) => Promise<void>;
}

/** A note box's text, kept under `key`. `saved` is what the note says already, "" for a new one. `onLanded` runs in the
 * box on screen once the text it shows has landed; text the user changed meanwhile stays, still unsent. */
export function useUnsent(key: string, saved = "", onLanded?: () => void): Unsent {
  const [first] = useState(() => readUnsent(key, saved));
  const [text, setText] = useState(first ?? saved);
  const [kept, setKept] = useState(first !== null);
  const [sending, setSending] = useState(() => onTheWay.has(key));
  const now = useRef(text);

  const show = (next: string) => {
    now.current = next;
    setText(next);
    if (!next.trim() || next === saved) setKept(false);
  };
  const landedHere = useRef<() => void>(() => {});
  landedHere.current = () => {
    show(saved);
    setKept(false);
    onLanded?.();
  };

  useLayoutEffect(() => {
    const box = (which: string, landed: string | null) => {
      if (which !== key) return;
      setSending(onTheWay.has(key));
      if (landed !== null && landed === now.current) landedHere.current();
    };
    boxes.add(box);
    setSending(onTheWay.has(key));
    return () => { boxes.delete(box); };
  }, [key]);

  return {
    text, kept, sending,
    type: (next) => {
      show(next);
      keepUnsent(key, next.trim() && next !== saved ? next : null);
    },
    drop: () => {
      show(saved);
      keepUnsent(key, null);
    },
    sendOnce: async (go) => {
      if (onTheWay.has(key)) return;
      const sent = now.current;
      onTheWay.add(key);
      tell(key, null);
      let landed = false;
      try {
        landed = await go(sent);
      } finally {
        onTheWay.delete(key);
        if (landed && readUnsent(key) === sent) keepUnsent(key, null);
        tell(key, landed ? sent : null);
      }
    },
  };
}
