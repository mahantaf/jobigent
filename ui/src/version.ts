// Implements docs/architecture.md §6. "A new version is ready.": the built app asks GET /api/meta once a minute while
// its tab is visible, and again when the window gets focus, and reports a newer build, or a chunk that failed to load
// (Vite's vite:preloadError). Under `npm run dev` it sends no request at all. It asks through the one client, on the
// timer queries.ts gives GET /api/meta.

import { useEffect, useState } from "react";
import { get } from "./api/client";
import { QUERIES } from "./api/queries";
import { BUILD } from "./build";

export const EVERY_MS = QUERIES.meta.everyMs;

/** True once the API serves another build than this one, or a chunk failed to load; it stays true until a reload. */
export function useNewVersion(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const stale = () => setReady(true);
    window.addEventListener("vite:preloadError", stale);
    if (import.meta.env.DEV) {
      return () => window.removeEventListener("vite:preloadError", stale);
    }
    let gone = false;
    const ask = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const { build } = await get(QUERIES.meta.path);
        if (!gone && typeof build === "string" && build !== BUILD) setReady(true);
      } catch {
        // an API that is restarting answers nothing; the next minute asks again
      }
    };
    const timer = window.setInterval(ask, EVERY_MS);
    const onFocus = () => void ask();
    window.addEventListener("focus", onFocus);
    return () => {
      gone = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("vite:preloadError", stale);
    };
  }, []);
  return ready;
}
