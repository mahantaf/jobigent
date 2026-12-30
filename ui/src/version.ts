// Implements docs/architecture.md §6. "A new version is ready.": the built app asks GET /api/meta once a minute while
// its tab is visible, again when the window gets focus, and at once when a chunk fails to load (Vite's
// vite:preloadError), and reports a newer build. A chunk that failed says nothing by itself: with the connection gone
// every one does (issue 2365; frame/files.ts tells the two apart for a page). Under `npm run dev` it sends no request at
// all. It asks through the one client, on the timer queries.ts gives GET /api/meta.

import { useEffect, useState } from "react";
import { get } from "./api/client";
import { QUERIES } from "./api/queries";
import { BUILD } from "./build";

export const EVERY_MS = QUERIES.meta.everyMs;

/** True once the API serves another build than this one; it stays true until a reload. */
export function useNewVersion(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (import.meta.env.DEV) return undefined;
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
    let asking = false;                                  // in sample mode the answer is a chunk too, and can fail as one
    const onFailed = () => {
      if (asking) return;
      asking = true;
      void ask().finally(() => { asking = false; });
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener("vite:preloadError", onFailed);
    return () => {
      gone = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("vite:preloadError", onFailed);
    };
  }, []);
  return ready;
}
