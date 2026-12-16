// Implements docs/architecture.md §6 (Proof, the new interface: The fill bar, The live view; issue 474), in jsdom: the
// fill bar's server rows of the plan's §4.3 from the read alone, with the header's button beside each; and the live
// view's rules of §17.4: the viewport Submit is sent with, a tap scaled to the page's pixels, a scroll of four fifths
// of the page's height, a picture asked only when the counter moves, and what each state and ending says.

import { describe, expect, it } from "vitest";
import {
  LIVE_LINE, OPEN_FILLED, PARKED_LINE, SERVER_FILLED_LINE, SERVER_FILLING, SERVER_FILLING_LINE, WATCH_HERE, WINDOW,
  barOf, fromRead, headWithFill, serverFilledWords, watching,
} from "../src/pages/workspace/fill";
import {
  LIVE_ASK, MAX, NOTHING_RUNS, NO_DISPLAY, SAYS, STOPPED, UNSEEN, fillTitle, frameAddress, pointOf, scrollOf, shownOf,
  untilWords, viewportOf,
} from "../src/pages/workspace/live";
import { headOf, type Read } from "../src/pages/workspace/model";
import greenhouse from "../sample/applications.{application_id}@fill-greenhouse.json";
import filling from "../sample/applications.{application_id}@server-filling.json";
import filled from "../sample/applications.{application_id}@server-filled.json";
import screen from "../sample/applications.{application_id}@server-filled-screen.json";
import queued from "../sample/applications.{application_id}@submit-queued.json";
import running from "../sample/applications.{application_id}@submit-live.json";
import window from "../sample/applications.{application_id}@submit-window.json";
import parked from "../sample/applications.{application_id}@submit-parked.json";
import live from "../sample/applications.{application_id}.live.json";
import liveQueued from "../sample/applications.{application_id}.live@queued.json";
import liveFilling from "../sample/applications.{application_id}.live@filling.json";
import confirmed from "../sample/applications.{application_id}.live@confirmed.json";
import cancelled from "../sample/applications.{application_id}.live@cancelled.json";
import closed from "../sample/applications.{application_id}.live@closed.json";
import asked from "../sample/applications.{application_id}.live@asked.json";
import stopped from "../sample/applications.{application_id}.live@stopped.json";
import noDisplay from "../sample/applications.{application_id}.live@no-display.json";

const R = (x: unknown) => x as unknown as Read;
type L = Parameters<typeof shownOf>[0];

describe("the fill bar's server rows (the plan's §4.3)", () => {
  it("Filling on the server: blue, moving with no count (the API sends one only on a submit), no Cancel, the read asked every 3 s", () => {
    expect(fromRead(R(filling))).toBe("server_filling");
    const v = barOf("server_filling", R(filling));
    expect(v.tone).toBe("work");
    expect(v.headline).toBe(SERVER_FILLING);
    expect(v.headline).toBe("Filling the form on the server. It can't be cancelled once it starts.");
    expect(v.detail).toBe(SERVER_FILLING_LINE);
    expect(v.amount ?? null).toBeNull();
    expect(v.buttons).toEqual([]);
    expect(v.moving).toBe(true);
    expect(watching("server_filling")).toBe(true);
    expect(headWithFill(headOf(R(filling)), R(filling), "server_filling", false)).toMatchObject([{ label: "Filling", disabled: true }]);
  });

  it("Filled on the server: amber, the counts only when the API gives them, what is left, See the form", () => {
    expect(fromRead(R(filled))).toBe("server_filled");
    const v = barOf("server_filled", R(filled));
    expect(v.tone).toBe("yours");
    expect(v.headline).toBe("Filled on the server. Now it is yours.");
    expect(serverFilledWords({ filled: 18, fields: 22 })).toBe("Filled 18 of 22 on the server. Now it is yours.");
    expect(v.detail).toBe("Left for you: Security code from your email; I agree to the privacy policy.");
    expect(barOf("server_filled", R({ ...filled, submit: { ...filled.submit, left: [] } })).detail).toBe(SERVER_FILLED_LINE);
    expect(v.buttons.map((b) => [b.label, b.does])).toEqual([["See the form", "see_form"]]);
    expect(watching("server_filled")).toBe(false);                      // nothing moves by itself: no timer
  });

  it("the header: Submit in the live view, Submit with a screen, Open the filled form with the extension", () => {
    expect(headWithFill(headOf(R(filled)), R(filled), "server_filled", false).map((b) => [b.label, b.does]))
      .toEqual([["Submit in the live view", { does: "submit" }]]);
    expect(headWithFill(headOf(R(screen)), R(screen), "server_filled", false).map((b) => [b.label, b.does]))
      .toEqual([["Submit", { does: "submit" }]]);
    expect(headWithFill(headOf(R(filled)), R(filled), "server_filled", true).map((b) => [b.label, b.does]))
      .toEqual([[OPEN_FILLED, { does: "open_filled" }]]);
  });

  it("with no extension, Fill the form is Fill and watch here, the server's fill", () => {
    expect(headWithFill(headOf(R(greenhouse)), R(greenhouse), null, false).map((b) => [b.label, b.does]))
      .toEqual([[WATCH_HERE, { does: "server_fill" }]]);
    expect(WATCH_HERE).toBe("Fill and watch here");
    expect(fillTitle(R(greenhouse))).toMatch(/^Fill the form for .+ at Larkspur Health\?$/);
  });

  it("a submit queued or running: its line with Live view; with a screen, Window open on your Mac; parked, Needs you", () => {
    expect(fromRead(R(queued))).toBe("submitting");
    const q = barOf("submitting", R(queued));
    expect([q.tone, q.headline, q.detail, q.moving]).toEqual(["work", "Submit queued", LIVE_LINE, true]);
    expect(q.buttons.map((b) => [b.label, b.does])).toEqual([["Live view", "live_view"]]);
    expect(fromRead(R(running))).toBe("submitting");
    const r = barOf("submitting", R(running));
    expect([r.tone, r.headline]).toEqual(["yours", running.submit.line]);
    expect([r.detail, r.amount]).toEqual([`20 of 22 fields filled. ${LIVE_LINE}`, { now: 20, of: 22 }]);   // issue 491
    expect(q.amount ?? null).toBeNull();                                // queued: no form read yet, no count
    expect(r.buttons.map((b) => b.label)).toEqual(["Live view"]);
    expect(fromRead(R(window))).toBe("window");
    const w = barOf("window", R(window));
    expect([w.headline, w.detail, w.buttons]).toEqual([WINDOW, window.submit.line, []]);
    expect(WINDOW).toBe("Window open on your Mac");
    expect(fromRead(R(parked))).toBe("submit_parked");
    const p = barOf("submit_parked", R(parked));
    expect([p.headline, p.detail]).toEqual(["Submit is waiting in Needs you", PARKED_LINE]);
    expect(p.buttons.map((b) => b.label)).toEqual(["Close"]);
    expect(watching("submitting") && watching("window") && !watching("submit_parked")).toBe(true);
  });
});

describe("the live view's rules (the plan's §17.4)", () => {
  it("Submit's question on a machine with no screen, word for word", () => {
    expect(LIVE_ASK).toBe("Fills the form on the server and shows it here, live. Check it, type the code Greenhouse emails, "
      + "and tap Submit in it. It stays open for up to 20 minutes, and other jobs wait until you finish.");
  });

  it("the viewport is the panel's page area, at most 1,280 px wide and 2,000 tall", () => {
    expect(viewportOf(1600.7, 900.2)).toEqual({ width: MAX.width, height: 900 });
    expect(viewportOf(358.9, 2400)).toEqual({ width: 358, height: MAX.height });
    expect(viewportOf(0, 0)).toEqual({ width: 1, height: 1 });
  });

  it("a tap is scaled from the shown picture to the page's pixels, inside it", () => {
    const page = { width: 1280, height: 900 };
    expect(pointOf(10 + 160, 50 + 112.5, { left: 10, top: 50, width: 320, height: 225 }, page)).toEqual({ x: 640, y: 450 });
    expect(pointOf(9999, -5, { left: 0, top: 0, width: 320, height: 225 }, page)).toEqual({ x: 1279, y: 0 });
  });

  it("a scroll moves four fifths of the page's height", () => {
    expect(scrollOf({ width: 1280, height: 900 }, 1)).toBe(720);
    expect(scrollOf({ width: 390, height: 601 }, -1)).toBe(-481);
  });

  it("a new picture only when the counter moves", () => {
    expect(frameAddress(302, 12)).toBe("/api/applications/302/live/frame?n=12");
    expect(frameAddress(302, 12)).toBe(frameAddress(302, 12));
    expect(frameAddress(302, 13)).not.toBe(frameAddress(302, 12));
  });

  it("queued, filling and live are said; each ending is told", () => {
    expect(shownOf(liveQueued as L)).toEqual({ kind: "waiting", line: SAYS.queued });
    expect(shownOf({ ...(liveFilling as L), state_said: null })).toEqual({ kind: "waiting", line: SAYS.filling });
    expect(shownOf(live as L)).toEqual({ kind: "live" });
    expect(shownOf(confirmed as L)).toEqual({ kind: "confirmed" });
    expect(shownOf(cancelled as L)).toEqual({ kind: "unseen", line: "Submit cancelled: it never started." });
    expect(shownOf({ ...(closed as L), reason_said: null })).toEqual({ kind: "unseen", line: UNSEEN.closed });
    expect(UNSEEN.closed).toBe("Ended before the form was shown. Nothing was sent.");
    expect(shownOf(asked as L)).toEqual({ kind: "ask" });
    expect(shownOf(stopped as L)).toEqual({ kind: "stopped", line: STOPPED });
    expect(STOPPED).toContain("waiting in Needs you");
    expect(shownOf(noDisplay as L)).toEqual({ kind: "stopped", line: NO_DISPLAY });
    expect(shownOf({ ...(stopped as L), reason: null })).toEqual({ kind: "stopped", line: NOTHING_RUNS });
  });

  it("when it closes, in the browser's time", () => {
    expect(untilWords("2026-11-23T20:10:00Z", "UTC")).toBe("Open until 8:10 PM");
    expect(untilWords(null)).toBeNull();
  });
});
