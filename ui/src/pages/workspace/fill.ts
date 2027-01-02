// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The fill bar; docs/console/workspace.md).
// The fill bar's table (the plan's §4.3), as plain data and no React: for each state on the extension's path and on the
// server's (issue 474), what produces it, whose turn it is (blue while Proof works, amber when it is the user's, green for a
// moment once recorded), its three rows (the headline, the steps, one detail line) and its buttons, and the header's
// one button while it shows. Every word is here or the API's and the extension's own.

import { EXPECTED } from "../../ext/bridge";
import { type Amount, fillProgress } from "../../kit/Progress";
import { RECORDED } from "../tonight/rows";
import type { HeadButton, Read } from "./model";

/** Each state of the bar on the extension's path, and "asked", the tab closed with no confirmation; then the server's
 * (issue 474): its fill running, the form it filled, a submit queued or running (its line, with Live view), the user's
 * window open on the Mac, and a submit parked in Needs you. */
export type BarState = "opening" | "filled" | "another" | "no_answer" | "refused" | "version" | "recorded" | "asked"
  | "server_filling" | "server_filled" | "submitting" | "window" | "submit_parked";

/** Whose turn it is: Proof's (blue), the user's (amber), or done (green). */
export type Tone = "work" | "yours" | "done";

/** A button of the bar and what it does. */
export type BarDoes = "fill_again" | "ended" | "try_again" | "close" | "went_yes" | "went_no" | "see_form" | "live_view";

export interface BarButton {
  readonly label: string;
  readonly does: BarDoes;
  readonly kind: "filled" | "outlined";
}

export interface BarView {
  readonly state: BarState;
  readonly tone: Tone;
  readonly headline: string;
  /** The one detail line, never empty. */
  readonly detail: string;
  /** The step it stands at, from 0, among STEPS; past the last when every step is done. */
  readonly step: number;
  readonly buttons: readonly BarButton[];
  /** It moves with no amount: Opening and filling's line. */
  readonly moving: boolean;
  /** A submit's fill on the server, how far it is, when the API gives its counts (issue 457, `submit.filled` and
   * `submit.fields`, sent only while a submit runs; issue 491): the line shows it, moving or not. */
  readonly amount?: Amount | null;
}

/** The bar's steps, its middle row. */
export const STEPS = ["Open the form", "Fill it", "You check and submit", "Record as sent"] as const;

export const OPENING = "Opening the form in a new tab and filling it";
export const OPENING_LINE = "Up to 30 seconds.";
export const FILLED_LINE = "Check every field, then click Submit on the form.";
export const ANOTHER = "Opened in a new tab. This site needs your click.";
export const ANOTHER_LINE = "Open the Jobigent extension there and click Fill this form, or press Alt+Shift+F.";
export const NO_ANSWER = "The extension didn't answer.";
export const NO_ANSWER_LINE = "Reload this page and try again.";
export const REFUSED = "The extension couldn't fill it.";
export const REFUSED_LINE = "It gave no reason.";
export const UPDATE_LINE = "Pull ~/jobagent on your Mac, then click Reload on Chrome's Extensions page and reload this page.";
export const RECORDED_LINE = "It is in Applications now.";
export const WENT = "Did it go through?";
export const WENT_LINE = "Check the site or your email for its confirmation.";
// The server's path (issue 474; the plan's §4.3, §4.11 and §17.4).
export const SERVER_FILLING = "Filling the form on the server. It can't be cancelled once it starts.";
export const SERVER_FILLING_LINE = "It stops before Submit. Nothing is sent until you tap Submit yourself.";
export const SERVER_FILLED_LINE = "Check it, type the code Greenhouse emails, and submit it yourself.";
export const SUBMIT_QUEUED = "Submit queued";
export const LIVE_LINE = "Live view shows the form as the server has it. You tap Submit in it.";
export const WINDOW = "Window open on your Mac";
/** A submit queued on a machine with a screen: it goes to a window on the user's Mac, never the live view (issue 1460). */
export const WINDOW_NEXT = "The form opens in a window on your Mac when it starts.";
export const PARKED_LINE = "Settle it in Needs you, on Tonight.";
export const SEE_FORM = "See the form";
export const LIVE_VIEW = "Live view";
/** How long the bar stays green once recorded, before it collapses (moment 6). */
export { RECORDED };
export const GREEN_MS = 1_200;

/** "Filled 18 of 22. Now it is yours.", with the counts only when the API gave them. */
export function filledWords(submit: Pick<Read["submit"], "filled" | "fields">): string {
  return typeof submit.filled === "number" && typeof submit.fields === "number" && submit.fields > 0
    ? `Filled ${submit.filled} of ${submit.fields}. Now it is yours.`
    : "Filled. Now it is yours.";
}

/** "Filled 18 of 22 on the server. Now it is yours.", with the counts only when the API gave them (F4). */
export function serverFilledWords(submit: Pick<Read["submit"], "filled" | "fields">): string {
  return typeof submit.filled === "number" && typeof submit.fields === "number" && submit.fields > 0
    ? `Filled ${submit.filled} of ${submit.fields} on the server. Now it is yours.`
    : "Filled on the server. Now it is yours.";
}

/** What is left for the user: the extension's own line when it gave one, else what the API says is left. */
function leftWords(line: string | null, left: readonly string[]): string {
  if (line) return line;
  return left.length ? `Left for you: ${left.join("; ")}.` : FILLED_LINE;
}

/** The extension's click line past its headline, which the bar already says. */
function anotherWords(line: string | null): string {
  if (!line) return ANOTHER_LINE;
  const rest = line.startsWith(ANOTHER.slice(0, -1)) ? line.slice(ANOTHER.length).replace(/^[\s:]+/, "") : line;
  return rest ? rest.charAt(0).toUpperCase() + rest.slice(1) : ANOTHER_LINE;
}

const CLOSE: BarButton = { label: "Close", does: "close", kind: "outlined" };
const SEE: BarButton = { label: SEE_FORM, does: "see_form", kind: "outlined" };
const TRY: BarButton = { label: "Try again", does: "try_again", kind: "filled" };

/** The bar for a state: its tone, its three rows and its buttons, as the plan's §4.3 lists them. `line` is the
 * extension's line or a refusal's sentence; `version` the mark when it differs from EXPECTED. */
export function barOf(state: BarState, read: Pick<Read, "submit">, line: string | null = null,
                      version: string | null = null): BarView {
  switch (state) {
    case "opening":
      return { state, tone: "work", headline: OPENING, detail: OPENING_LINE, step: 1, buttons: [], moving: true };
    case "filled":
      return { state, tone: "yours", headline: filledWords(read.submit), detail: leftWords(line, read.submit.left), step: 2,
               buttons: [{ label: "Fill again", does: "fill_again", kind: "outlined" },
                         { label: "I didn't submit", does: "ended", kind: "outlined" }], moving: false };
    case "another":
      return { state, tone: "yours", headline: ANOTHER, detail: anotherWords(line), step: 1,
               buttons: [{ label: "I didn't submit", does: "ended", kind: "outlined" }], moving: false };
    case "no_answer":
      return { state, tone: "yours", headline: NO_ANSWER, detail: NO_ANSWER_LINE, step: 0, buttons: [TRY, CLOSE],
               moving: false };
    case "refused":
      return { state, tone: "yours", headline: REFUSED, detail: line ?? REFUSED_LINE, step: 0, buttons: [TRY, CLOSE],
               moving: false };
    case "version":
      return { state, tone: "yours", headline: versionWords(version), detail: UPDATE_LINE, step: 0, buttons: [CLOSE],
               moving: false };
    case "recorded":
      return { state, tone: "done", headline: RECORDED, detail: RECORDED_LINE, step: STEPS.length, buttons: [], moving: false };
    case "asked":
      return { state, tone: "yours", headline: WENT, detail: [line, WENT_LINE].filter(Boolean).join(" "), step: 3,
               buttons: [{ label: "It wasn't", does: "went_no", kind: "outlined" },
                         { label: "It was sent", does: "went_yes", kind: "filled" }], moving: false };
    case "server_filling":                                // no Cancel: the API refuses one once it starts; and no count,
      return { state, tone: "work", headline: SERVER_FILLING, detail: SERVER_FILLING_LINE,   // which comes only on a submit
               step: 1, buttons: [], moving: true };
    case "server_filled":
      return { state, tone: "yours", headline: serverFilledWords(read.submit),
               detail: read.submit.left.length ? leftWords(null, read.submit.left) : SERVER_FILLED_LINE, step: 2,
               buttons: [SEE], moving: false };
    case "submitting": {                                  // queued: Proof's turn; running: the form is the user's in the live view
      if (read.submit.screen) {                           // its form goes to a window, and once it runs the state is window
        return { state, tone: "work", headline: read.submit.line ?? SUBMIT_QUEUED, detail: WINDOW_NEXT, step: 2, buttons: [],
                 moving: true };
      }
      const running = read.submit.waiting !== null;
      const { amount } = fillProgress(read.submit);       // the submit's fill, how far, once its form is read (issue 491)
      return { state, tone: running ? "yours" : "work", headline: read.submit.line ?? SUBMIT_QUEUED,
               detail: amount ? `${amount.now} of ${amount.of} fields filled. ${LIVE_LINE}` : LIVE_LINE,
               step: 2, buttons: [{ label: LIVE_VIEW, does: "live_view", kind: "filled" }], moving: !running, amount };
    }
    case "window":
      return { state, tone: "yours", headline: WINDOW, detail: read.submit.line ?? WINDOW, step: 2, buttons: [],
               moving: false };
    case "submit_parked":
      return { state, tone: "yours", headline: read.submit.line ?? PARKED_LINE, detail: PARKED_LINE, step: 2,
               buttons: [CLOSE], moving: false };
  }
}

/** "This page works with extension 1.8, and this browser has 1.7." */
export function versionWords(version: string | null): string {
  return `This page works with extension ${EXPECTED}, and this browser has ${version ?? "another version"}.`;
}

const MOVING = new Set(["queued", "running", "held", "waiting"]);

/** What the bar shows from the read alone, with no fill of this page's open: a tab closed with no confirmation asks
 * "Did it go through?", a form the user's browser filled is the user's to check; then the server's path (issue 474): a submit still
 * to finish, queued or running (with a screen and running, the user's window on the Mac) or parked in Needs you; the server's
 * fill running, a fill_application job in motion that isn't a submit; the form it filled, the read's next step being
 * Submit; anything else, nothing. A sent page shows none. */
export function fromRead(read: Pick<Read, "submit" | "submitted_at"> & Partial<Pick<Read, "jobs" | "next_step">>): BarState | null {
  if (read.submitted_at !== null) return null;
  const submit = read.submit;
  if (submit.ask) return "asked";
  if (submit.browser === "filled") return "filled";
  if (submit.pending === "needs_input") return "submit_parked";
  if (submit.pending !== null && MOVING.has(submit.pending)) {
    return submit.screen && submit.waiting !== null ? "window" : "submitting";
  }
  if ((read.jobs ?? []).some((j) => j.kind === "fill_application" && MOVING.has(j.state))) return "server_filling";
  if (read.next_step === "submit") return "server_filled";
  return null;
}

/** While the bar shows one of these, the header's one button is Record as sent: the form is open in the user's browser. */
export function recordsNow(state: BarState | null): boolean {
  return state === "filled" || state === "another";
}

/** Whether the bar is open in a state that waits on the extension or on the user, so the read is asked every 3 s for a
 * send recorded elsewhere (the plan's §14, item 3). A form the server filled and a submit parked wait on nothing that
 * moves by itself, so they ask nothing on a timer (§12.5). */
export function watching(state: BarState | null): boolean {
  return state !== null && state !== "recorded" && state !== "server_filled" && state !== "submit_parked";
}

export const WATCH_HERE = "Fill and watch here";
/** A listed company's page (issue 932; the classic Apply dialog's APPLY_HINT_BY_HAND): the server never fills its form. */
export const BY_HAND_LINE = "On your by-hand list: you apply yourself, and the extension's Fill this form can fill it in "
  + "your browser. Record as sent records an application you sent yourself; the posting moves to applied.";

/** A listed company's page offers no server fill (issue 932; api.refuse_by_hand): its "Fill and watch here" is Record
 * as sent. Any other page's buttons as they are. */
export function byHandHead(buttons: readonly HeadButton[], read: Pick<Read, "by_hand_priority">): HeadButton[] {
  if (read.by_hand_priority === undefined) return [...buttons];
  return buttons.map((b) => (b.does.does === "server_fill" ? { ...b, label: "Record as sent", does: { does: "record" } } : b));
}
export const OPEN_FILLED = "Open the filled form";

/** The header's buttons while the bar shows (the plan's §4.3): Filling, disabled, while the extension opens and fills;
 * Record as sent while the form is open in the user's browser; Fill the form, with the extension here (any version: an old
 * one's click says to update it), is the fill itself, and with none it is "Fill and watch here", the server's fill
 * (issue 474); a form the server filled is Submit, after its question, the live view's with no screen, or with the
 * extension here "Open the filled form", which posts `start` after its question. */
export function headWithFill(buttons: readonly HeadButton[], read: Pick<Read, "next_step" | "submitted_at">,
                             state: BarState | null, extension: boolean): HeadButton[] {
  if (read.submitted_at !== null) return [...buttons];
  if (state === "opening") return [{ label: "Filling", kind: "filled", does: { does: "none" }, disabled: true }];
  if (recordsNow(state)) return [{ label: "Record as sent", kind: "filled", does: { does: "record" }, disabled: false }];
  if (read.next_step === "submit") {
    return buttons.map((b) => (b.kind !== "filled" ? b : extension ? { ...b, label: OPEN_FILLED, does: { does: "open_filled" } }
      : { ...b, does: { does: "submit" } }));
  }
  if (read.next_step !== "fill") return [...buttons];
  return buttons.map((b) => (b.kind !== "filled" ? b : extension ? { ...b, does: { does: "fill" } }
    : { ...b, label: WATCH_HERE, does: { does: "server_fill" } }));
}
