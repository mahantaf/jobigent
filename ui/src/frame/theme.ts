// Implements docs/architecture.md §6 (Proof, the new interface: The frame, The theme). The system's theme holds until
// the user picks Light or Dark; the user's pick is kept per browser in localStorage under `proof-theme`, every read and write
// wrapped, since a private window or a full disk refuses them, and it sets `data-theme` on <html>, which tokens.css
// reads, and the two `theme-color` tags of index.html, so the phone's status bar matches the top bar in the user's pick (the
// installable app, issue 486). A change is a 150 ms cross-fade of the whole page through the View Transitions API where the browser has it
// (120 ms under reduced motion), and an instant change where it hasn't; nothing changes place either way.

import { useEffect, useState } from "react";
import { flushSync } from "react-dom";

export type Theme = "light" | "dark";
export const KEY = "proof-theme";
const DARK = "(prefers-color-scheme: dark)";

/** The user's pick, or null while the system's holds (nothing kept, something else kept, or storage refused). */
export function readPick(storage: Pick<Storage, "getItem"> | null = safeStorage()): Theme | null {
  try {
    const kept = storage?.getItem(KEY);
    return kept === "light" || kept === "dark" ? kept : null;
  } catch {
    return null;
  }
}

/** Keeps the user's pick; false when the browser refused it (the theme still changes for this page). */
export function writePick(theme: Theme, storage: Pick<Storage, "setItem"> | null = safeStorage()): boolean {
  try {
    if (storage === null) return false;
    storage.setItem(KEY, theme);
    return true;
  } catch {
    return false;
  }
}

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function systemTheme(): Theme {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK).matches ? "dark" : "light";
}

/** The top bar's color in each theme, which the status bar takes: index.html's two `theme-color` tags. */
export const BAR_COLOR: Readonly<Record<Theme, string>> = { light: "#F6F8FA", dark: "#171D28" };

/** Sets both `theme-color` tags to the user's pick's bar color, or each back to its own color scheme's while none holds. */
export function applyBarColor(pick: Theme | null, doc: Document = document): void {
  doc.querySelectorAll('meta[name="theme-color"]').forEach((tag) => {
    const own: Theme = (tag.getAttribute("media") ?? "").includes("dark") ? "dark" : "light";
    tag.setAttribute("content", BAR_COLOR[pick ?? own]);
  });
}

/** Sets `data-theme` from the user's pick, or removes it so the system's holds, and the status bar's color with it. */
export function applyPick(pick: Theme | null, root: HTMLElement = document.documentElement): void {
  if (pick === null) root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", pick);
  applyBarColor(pick, root.ownerDocument);
}

/** The theme on screen now: the user's pick, else the system's. */
export function shownTheme(root: HTMLElement = document.documentElement): Theme {
  const set = root.getAttribute("data-theme");
  return set === "light" || set === "dark" ? set : systemTheme();
}

type Listener = () => void;
const listeners = new Set<Listener>();

function tell(): void {
  for (const listener of listeners) listener();
}

/** Switches to the other theme and keeps it: a cross-fade where the browser has view transitions. `onSwap` runs
 * inside the swap, so whatever React draws for the new theme is in the transition's new picture. */
export function switchTheme(onSwap?: () => void): Theme {
  const next: Theme = shownTheme() === "dark" ? "light" : "dark";
  const swap = () => {
    applyPick(next);
    writePick(next);
    flushSync(() => {
      tell();
      onSwap?.();
    });
  };
  const doc = document as Document & { startViewTransition?: (update: () => void) => unknown };
  if (typeof doc.startViewTransition === "function") doc.startViewTransition(swap);
  else swap();
  return next;
}

/** The theme on screen, kept current: the user's pick, the system's while the user hasn't picked, and a pick made in another tab. */
export function useTheme(): Theme {
  const [theme, setTheme] = useState<Theme>(shownTheme);
  useEffect(() => {
    const update = () => setTheme(shownTheme());
    listeners.add(update);
    const media = typeof window.matchMedia === "function" ? window.matchMedia(DARK) : null;
    media?.addEventListener("change", update);
    const onStorage = (event: StorageEvent) => {
      if (event.key !== KEY) return;
      applyPick(readPick());
      update();
    };
    window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(update);
      media?.removeEventListener("change", update);
      window.removeEventListener("storage", onStorage);
    };
  }, []);
  return theme;
}
