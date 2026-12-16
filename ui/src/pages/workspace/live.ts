// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The live view; docs/console/workspace.md)
// and §2.7 (On a machine with no screen: the live view). The live view's rules as plain functions, no React (issue
// 474; the plan's §4.11 and §17.4, as the classic console's panel has them): Submit's question and its exact text on a
// machine with no screen, with a screen, and with the extension; the panel's page area as the viewport Submit is sent
// with, at most 1,280 px wide; a tap scaled from the shown picture to the page's pixels; a scroll of four fifths of the
// page's height; the picture's address, which changes only when the frame counter moves; what each state says; and how
// each ending is told. Every word is here or the API's (`state_said`, `reason_said`).

import { address } from "../../api/client";
import type { components } from "../../api/schema";
import { localTime } from "../../kit/time";

export type Live = components["schemas"]["Live"];
export type Viewport = components["schemas"]["Viewport"];

// ---- Submit's question
export const LIVE_ASK = "Fills the form on the server and shows it here, live. Check it, type the code Greenhouse emails, "
  + "and tap Submit in it. It stays open for up to 20 minutes, and other jobs wait until you finish.";
export const WINDOW_ASK = "The form opens in a window on your Mac, filled. You check it, answer what's left, click Submit "
  + "application and type the code Greenhouse emails you.";
export const BROWSER_ASK = "Opens the form in a new tab and fills it there. You check it, type the code Greenhouse emails, "
  + "and click Submit on the form.";
export const UPDATE_EXTENSION = "Update the extension: pull ~/jobagent on your Mac, then click Reload on Chrome's "
  + "Extensions page.";
export const NOTHING_LEFT = "Nothing is left for you but the submit.";
export const LEFT_FOR_YOU = "Left for you";
export const OPEN_LIVE = "Open the live view";
export const OPEN_FORM = "Open the form";
export const SUBMIT_TOAST = "Opening the form on your Mac.";
export const BROWSER_TOAST = "Opening the form in a new tab.";
export const NO_EXTENSION_ANSWER = "The extension didn't answer. Reload this page and try again.";

export function submitTitle(company: string | null): string {
  return company ? `Submit: ${company}` : "Submit";
}

export function submittedTitle(company: string | null): string {
  return company ? `Submitted: ${company}` : "Submitted";
}

// ---- the server's fill, through the Ask
export const FILL_LINES = [
  "The form is filled on the server from your profile and saved answers, and it stops before Submit. It can't be "
    + "cancelled once it starts.",
  "Then you open the live view to check it and submit.",
] as const;
export const FILL_GO = "Fill the form";

export function fillTitle(read: { readonly company: string | null; readonly title: string | null }): string {
  if (read.title && read.company) return `Fill the form for ${read.title} at ${read.company}?`;
  return read.company ? `Fill the form for ${read.company}?` : "Fill the form?";
}

// ---- the panel
/** The panel's page area is at most this wide and this tall (apply.LIVE_MAX_WIDTH and LIVE_MAX_HEIGHT). */
export const MAX = { width: 1280, height: 2000 } as const;
/** GET .../live every half second while the panel is open (queries.ts's `live`). */
export const POLL_MS = 500;
export const KEYS = ["Tab", "Backspace", "Enter"] as const;
/** A scroll moves four fifths of the page's height. */
export const SCROLL_SHARE = 0.8;

export const SAYS: Readonly<Record<Exclude<Live["state"], "live" | "ended">, string>> = {
  queued: "Waiting for the worker to finish its current job.",
  filling: "Filling the form on the server.",
};
/** Done ended it before the form was shown, so nothing could have been sent: no question. */
export const UNSEEN: Readonly<Record<string, string>> = {
  cancelled: "Submit cancelled: it never started.",
  closed: "Ended before the form was shown. Nothing was sent.",
};
export const STOPPED = "The submit stopped before the live view: it is waiting in Needs you.";
export const NO_DISPLAY = "Filled on the server before the live view existed. Dismiss this, then submit it again.";
export const NOTHING_RUNS = "No submit is running.";
export const WENT = "Did it go through?";
export const WENT_YES = "It was submitted";
export const WENT_NO = "It wasn't";
export const TEXT_LABEL = "Text to type";
export const TEXT_HINT = "Text for the field you last tapped";
export const SAMPLE_PICTURE = "Sample data holds no picture of the form.";
export const SUBMITTED_SENT = "Recorded as sent. It is in Applications now.";

/** The page area's size in CSS pixels, which Submit is sent with and the server's page opens at. */
export function viewportOf(width: number, height: number): Viewport {
  return { width: Math.max(1, Math.min(MAX.width, Math.floor(width))),
           height: Math.max(1, Math.min(MAX.height, Math.floor(height))) };
}

/** A tap on the shown picture, in the page's CSS pixels: scaled from the shown size to the page's, inside it. */
export function pointOf(clientX: number, clientY: number, rect: { left: number; top: number; width: number; height: number },
                        page: Viewport): { x: number; y: number } {
  const x = Math.floor((clientX - rect.left) * page.width / Math.max(1, rect.width));
  const y = Math.floor((clientY - rect.top) * page.height / Math.max(1, rect.height));
  return { x: Math.min(page.width - 1, Math.max(0, x)), y: Math.min(page.height - 1, Math.max(0, y)) };
}

/** A scroll's `dy`: four fifths of the page's height, up (-1) or down (1). */
export function scrollOf(page: Viewport, way: -1 | 1): number {
  return way * Math.max(1, Math.round(page.height * SCROLL_SHARE));
}

/** The picture's address for a frame: it changes only when the counter moves, so a new picture is asked only then. */
export function frameAddress(applicationId: number, frame: number | null): string {
  return `${address("/api/applications/{application_id}/live/frame", { application_id: applicationId })}?n=${frame ?? 0}`;
}

/** The confirmation's picture. */
export function confirmationAddress(applicationId: number): string {
  return address("/api/applications/{application_id}/screenshot", { application_id: applicationId }, { kind: "confirmation" });
}

/** "Open until 8:10 PM", in the browser's time zone; null with no end. */
export function untilWords(endsAt: string | null, timeZone?: string): string | null {
  const at = localTime(endsAt, { hour: "numeric", minute: "2-digit" }, timeZone);
  return at === null ? null : `Open until ${at}`;
}

/** How the panel shows a state of GET .../live: waiting with its line, live with the picture, or how it ended. */
export type Shown =
  | { readonly kind: "waiting"; readonly line: string }
  | { readonly kind: "live" }
  | { readonly kind: "confirmed" }
  | { readonly kind: "unseen"; readonly line: string }
  | { readonly kind: "ask" }
  | { readonly kind: "stopped"; readonly line: string };

export function shownOf(live: Pick<Live, "state" | "state_said" | "reason" | "reason_said" | "ask">): Shown {
  if (live.state === "live") return { kind: "live" };
  if (live.state !== "ended") return { kind: "waiting", line: live.state_said ?? SAYS[live.state] };
  if (live.reason === "confirmed") return { kind: "confirmed" };
  if (!live.ask && live.reason !== null && live.reason in UNSEEN) {
    return { kind: "unseen", line: live.reason_said ?? UNSEEN[live.reason]! };
  }
  if (live.ask) return { kind: "ask" };
  if (live.reason === "no_display") return { kind: "stopped", line: NO_DISPLAY };
  return { kind: "stopped", line: live.reason ? STOPPED : NOTHING_RUNS };
}
