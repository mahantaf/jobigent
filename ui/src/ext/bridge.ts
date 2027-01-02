// Implements docs/architecture.md §6 (Proof, the new interface: The extension's bridge) and §2.7 (step 9 part three,
// Submit in your own browser; Fill this form: a fill the console starts). The one file of Proof that touches the
// extension's contract, kept exactly as the classic console keeps it (the plan's §14): the mark the extension puts on
// the page (`data-jobagent-filler`, its version), read at click time; the `fill` and `start` messages posted to this
// page's own origin, and their `filling` and `started` replies, taken only from this window and this origin and only
// for the application asked about; the 30 second limit, after which a `start` or a `fill` with no reply posts
// `{event: 'aborted', reason: 'no_answer'}` to POST /api/applications/{id}/browser, so a session the extension starts
// late never asks "Did it go through?"; and one exact version, EXPECTED, equal to extension/manifest.json's. A
// `filling` reply is the fill's final result, not an acknowledgment: it comes after up to 5 s of load, 15 s of waiting
// for the form and the fill. (main.tsx turns the extension's `/#posting=<id>` link into the posting's address.)

import { useEffect, useState } from "react";
import { send } from "../api/client";

/** The extension's version this build of Proof works with: extension/manifest.json's, exactly. */
export const EXPECTED = "1.8";
/** How long a `fill` or a `start` waits for its reply. Not shortened: a fill's reply is its final result. */
export const LIMIT_MS = 30_000;
/** The pages the extension reads and fills with no click of the user's (its host access): Ashby and Greenhouse, over https.
 * Any other page it only opens, for the user's click there. */
export const REACHED = /^https:\/\/(jobs\.ashbyhq\.com|job-boards\.greenhouse\.io|boards\.greenhouse\.io)\//i;

/** The extension's mark on this page, its version, or null with no extension. Read when it is needed, so a page opened
 * before the extension loaded still finds it. */
export function mark(): string | null {
  return document.documentElement.dataset.jobagentFiller || null;
}

/** Whether the extension is here: none, at the version this build expects, or at another (older or newer). */
export type Here =
  | { readonly kind: "none" }
  | { readonly kind: "here"; readonly version: string }
  | { readonly kind: "other"; readonly version: string };

export function hereOf(found: string | null = mark()): Here {
  if (found === null) return { kind: "none" };
  return found === EXPECTED ? { kind: "here", version: found } : { kind: "other", version: found };
}

/** The extension as this page sees it, followed as its mark changes. */
export function useExtension(): Here {
  const [found, setFound] = useState<string | null>(mark);
  useEffect(() => {
    const look = () => setFound(mark());
    look();
    const watch = new MutationObserver(look);
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-jobagent-filler"] });
    window.addEventListener("focus", look);
    return () => {
      watch.disconnect();
      window.removeEventListener("focus", look);
    };
  }, []);
  return hereOf(found);
}

/** What a `fill` or a `start` came to: the reply (`ok` and its line, the panel's or why not), or no reply in 30 s. */
export type Outcome =
  | { readonly kind: "answered"; readonly ok: boolean; readonly line: string | null }
  | { readonly kind: "no_answer" };

/** The `aborted` report the console posts when the extension didn't answer in time; its own failure is ignored. */
async function aborted(applicationId: number): Promise<void> {
  try {
    await send("post", "/api/applications/{application_id}/browser",
               { path: { application_id: applicationId }, body: { event: "aborted", reason: "no_answer" } });
  } catch {
    // nothing to tell the user: the bar already says the extension didn't answer
  }
}

function ask(message: Record<string, unknown>, reply: "filling" | "started", applicationId: number,
             said: (m: Record<string, unknown>) => string | null, limitMs: number): Promise<Outcome> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      window.removeEventListener("message", heard);
      void aborted(applicationId);
      resolve({ kind: "no_answer" });
    }, limitMs);
    function heard(event: MessageEvent) {
      if (event.source !== window || event.origin !== window.location.origin) return;   // only this page's own
      const m = (event.data ?? {}) as Record<string, unknown>;
      if (m.jobagent !== reply || m.application !== applicationId) return;
      clearTimeout(timer);
      window.removeEventListener("message", heard);
      resolve({ kind: "answered", ok: m.ok === true, line: said(m) });
    }
    window.addEventListener("message", heard);
    window.postMessage(message, window.location.origin);
  });
}

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

/** Asks the extension to open `url` in a new tab and fill it for the application: its `filling` reply, `{ok, line}`. */
export function fill(applicationId: number, url: string, limitMs: number = LIMIT_MS): Promise<Outcome> {
  return ask({ jobagent: "fill", application: applicationId, url }, "filling", applicationId, (m) => text(m.line), limitMs);
}

/** Asks the extension to start the session of a form filled on the server and open it: its `started` reply,
 * `{ok, error}`. */
export function start(applicationId: number, limitMs: number = LIMIT_MS): Promise<Outcome> {
  return ask({ jobagent: "start", application: applicationId }, "started", applicationId, (m) => text(m.error), limitMs);
}

/** Whether the extension fills `url` by itself, or only opens it for the user's click there. */
export function reached(url: string): boolean {
  return REACHED.test(url);
}
