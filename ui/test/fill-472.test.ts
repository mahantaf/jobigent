// Implements docs/architecture.md §6 (Proof, the new interface: The extension's bridge, The fill bar; issue 472), in
// jsdom: the bridge with a fake extension posting messages into the page (an answer, a refusal, a timeout with its
// `aborted` post, a reply from another origin, window or application ignored, `start` and its `started`); the mark and
// the exact version, equal to extension/manifest.json's; and the fill bar's table of the plan's §4.3, row by row, with
// the header's button beside each. No network: fetch is a stub that records what is sent.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EXPECTED, LIMIT_MS, fill, hereOf, mark, reached, start } from "../src/ext/bridge";
import {
  ANOTHER, ANOTHER_LINE, NO_ANSWER, NO_ANSWER_LINE, OPENING, RECORDED, REFUSED, UPDATE_LINE, WENT, WENT_LINE, barOf,
  fromRead, headWithFill, recordsNow, versionWords, watching,
} from "../src/pages/workspace/fill";
import { searches } from "../src/pages/workspace/FormLine";
import { headOf, type Read } from "../src/pages/workspace/model";
import base from "../sample/applications.{application_id}.json";
import filled from "../sample/applications.{application_id}@fill-filled.json";
import greenhouse from "../sample/applications.{application_id}@fill-greenhouse.json";
import other from "../sample/applications.{application_id}@fill-other.json";
import search from "../sample/applications.{application_id}@fill-search.json";
import sent from "../sample/applications.{application_id}@fill-sent.json";
import went from "../sample/applications.{application_id}@went-through.json";

const R = (x: unknown) => x as unknown as Read;
const CLICK_HERE = "Opened in a new tab. This site needs your click: open the Jobigent extension there and click Fill this form, or press Alt+Shift+F.";
let posted: { url: string; method: string; body: unknown }[] = [];
let heard: Record<string, unknown>[] = [];
let extension: ((m: Record<string, unknown>) => void) | null = null;

/** The extension's side: it hears what the page posts and answers into the page from the page's own origin. */
function onPosted(event: MessageEvent) {
  const m = event.data as Record<string, unknown>;
  if (!m || typeof m.jobagent !== "string" || !["fill", "start"].includes(m.jobagent)) return;
  heard.push(m);
  extension?.(m);
}

function reply(data: Record<string, unknown>, { origin = window.location.origin, source = window as unknown } = {}) {
  window.dispatchEvent(new MessageEvent("message", { data, origin, source: source as Window }));
}

beforeEach(() => {
  posted = [];
  heard = [];
  extension = null;
  window.addEventListener("message", onPosted);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    posted.push({ url, method: (init?.method ?? "GET").toUpperCase(), body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});

afterEach(() => {
  window.removeEventListener("message", onPosted);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.jobagentFiller;
});

describe("the bridge", () => {
  it("expects exactly the version extension/manifest.json holds, and reads the mark when asked", () => {
    const text = readFileSync(resolve(__dirname, "../../extension/manifest.json"), "utf-8");
    const manifest = JSON.parse(text.split("\n").filter((l) => !l.startsWith("//")).join("\n"));   // its first line names its section
    expect(EXPECTED).toBe(manifest.version);
    expect(mark()).toBeNull();
    expect(hereOf()).toEqual({ kind: "none" });
    document.documentElement.dataset.jobagentFiller = EXPECTED;
    expect(hereOf()).toEqual({ kind: "here", version: EXPECTED });
    document.documentElement.dataset.jobagentFiller = "1.7";                // an older one, and a newer one
    expect(hereOf()).toEqual({ kind: "other", version: "1.7" });
    expect(hereOf("1.9")).toEqual({ kind: "other", version: "1.9" });
  });

  it("posts fill and takes its filling reply as the fill's final result", async () => {
    extension = (m) => reply({ jobagent: "filling", application: m.application, ok: true, line: "Filled 18 of 22." });
    const out = await fill(12, "https://job-boards.greenhouse.io/larkspur/jobs/1");
    expect(heard).toEqual([{ jobagent: "fill", application: 12, url: "https://job-boards.greenhouse.io/larkspur/jobs/1" }]);
    expect(out).toEqual({ kind: "answered", ok: true, line: "Filled 18 of 22." });
    expect(posted).toEqual([]);                                             // an answer posts nothing
  });

  it("takes a refusal with its line", async () => {
    extension = (m) => reply({ jobagent: "filling", application: m.application, ok: false, line: "No form showed on the page." });
    expect(await fill(12, "https://jobs.ashbyhq.com/x/1")).toEqual({ kind: "answered", ok: false, line: "No form showed on the page." });
  });

  it("ignores a reply from another origin, another window or for another application, and after 30 s posts aborted", async () => {
    vi.useFakeTimers();
    extension = (m) => {
      reply({ jobagent: "filling", application: m.application, ok: true }, { origin: "https://elsewhere.example" });
      reply({ jobagent: "filling", application: m.application, ok: true }, { source: null });
      reply({ jobagent: "filling", application: 99, ok: true });
      reply({ jobagent: "started", application: m.application, ok: true });  // the other message's reply
    };
    let out: unknown = null;
    void fill(12, "https://job-boards.greenhouse.io/larkspur/jobs/1").then((o) => { out = o; });
    await vi.advanceTimersByTimeAsync(LIMIT_MS - 1);
    expect(out).toBeNull();                                                 // the limit is not shortened
    await vi.advanceTimersByTimeAsync(1);
    expect(out).toEqual({ kind: "no_answer" });
    expect(posted).toEqual([{ url: "/api/applications/12/browser", method: "POST", body: { event: "aborted", reason: "no_answer" } }]);
  });

  it("posts start, takes started, and posts aborted when it doesn't come", async () => {
    extension = (m) => reply({ jobagent: "started", application: m.application, ok: false, error: "The form isn't filled." });
    expect(await start(7)).toEqual({ kind: "answered", ok: false, line: "The form isn't filled." });
    expect(heard).toEqual([{ jobagent: "start", application: 7 }]);
    vi.useFakeTimers();
    extension = null;
    let out: unknown = null;
    void start(7).then((o) => { out = o; });
    await vi.advanceTimersByTimeAsync(LIMIT_MS);
    expect(out).toEqual({ kind: "no_answer" });
    expect(posted.at(-1)).toEqual({ url: "/api/applications/7/browser", method: "POST", body: { event: "aborted", reason: "no_answer" } });
  });

  it("knows the pages the extension fills by itself", () => {
    expect(reached("https://job-boards.greenhouse.io/a/jobs/1")).toBe(true);
    expect(reached("https://boards.greenhouse.io/a/jobs/1")).toBe(true);
    expect(reached("https://jobs.ashbyhq.com/a/1")).toBe(true);
    expect(reached("http://job-boards.greenhouse.io/a/jobs/1")).toBe(false);
    expect(reached("https://careers.example.com/apply")).toBe(false);
  });
});

describe("the fill bar's table (the plan's §4.3), row by row", () => {
  const read = R(base);
  const kinds = (v: ReturnType<typeof barOf>) => v.buttons.map((b) => b.label);
  const header = (state: Parameters<typeof headWithFill>[2], r: Read = read, ext = true) =>
    headWithFill(headOf(r), r, state, ext).map((b) => [b.label, b.disabled]);

  it("Opening and filling: blue, its line, no button, and the header reads Filling", () => {
    const v = barOf("opening", read);
    expect([v.tone, v.headline, v.detail, v.moving, kinds(v)]).toEqual(["work", OPENING, "Up to 30 seconds.", true, []]);
    expect(header("opening")).toEqual([["Filling", true]]);
  });

  it("Filled: amber, the counts only when the API gives them, what is left, Fill again and I didn't submit", () => {
    const v = barOf("filled", read, "2 drafts to read and 2 left for you, outlined.");
    expect([v.tone, v.headline, v.detail, kinds(v)]).toEqual(
      ["yours", "Filled. Now it is yours.", "2 drafts to read and 2 left for you, outlined.", ["Fill again", "I didn't submit"]]);
    const counted = barOf("filled", R(filled));
    expect(counted.headline).toBe("Filled 18 of 22. Now it is yours.");
    expect(counted.detail).toBe("Left for you: The code Greenhouse emails you; The consent to its privacy notice.");
    expect(header("filled")).toEqual([["Record as sent", false]]);
    expect(fromRead(R(filled))).toBe("filled");                            // the read's submit.browser filled opens it
  });

  it("Another site: amber, the click line, I didn't submit", () => {
    const v = barOf("another", read, CLICK_HERE);
    expect([v.tone, v.headline, v.detail, kinds(v)]).toEqual(["yours", ANOTHER, ANOTHER_LINE, ["I didn't submit"]]);
    expect(header("another")).toEqual([["Record as sent", false]]);
  });

  it("No answer in 30 s and a refusal: amber, what to do, Try again and Close", () => {
    const none = barOf("no_answer", read);
    expect([none.tone, none.headline, none.detail, kinds(none)]).toEqual(["yours", NO_ANSWER, NO_ANSWER_LINE, ["Try again", "Close"]]);
    const refused = barOf("refused", read, "No form showed on the page.");
    expect([refused.headline, refused.detail, kinds(refused)]).toEqual([REFUSED, "No form showed on the page.", ["Try again", "Close"]]);
  });

  it("Old or newer extension: the update sentence and Close", () => {
    for (const version of ["1.7", "1.9"]) {
      const v = barOf("version", read, null, version);
      expect([v.tone, v.headline, v.detail, kinds(v)]).toEqual(["yours", versionWords(version), UPDATE_LINE, ["Close"]]);
      expect(v.headline).toContain(EXPECTED);
      expect(v.headline).toContain(version);
    }
  });

  it("Recorded elsewhere: green, no button; a sent page opens no bar", () => {
    const v = barOf("recorded", read);
    expect([v.tone, v.headline, kinds(v)]).toEqual(["done", RECORDED, []]);
    expect(fromRead(R(sent))).toBeNull();
    expect(watching("recorded")).toBe(false);
    expect(watching("filled")).toBe(true);
    expect(header("filled", R(sent))).toEqual([["Next: Meridian Rail", false]]); // after sending, the header's own
  });

  it("Tab closed with no confirmation: Did it go through?, It wasn't and It was sent", () => {
    expect(fromRead(R(went))).toBe("asked");
    const v = barOf("asked", R(went), R(went).submit.ask);
    expect([v.tone, v.headline, v.detail, kinds(v)]).toEqual(
      ["yours", WENT, `${R(went).submit.ask} ${WENT_LINE}`, ["It wasn't", "It was sent"]]);
    expect(recordsNow("asked")).toBe(false);
  });

  it("Fill the form is the fill with the extension here, and with none the server's Fill and watch here (issue 474)", () => {
    expect(headWithFill(headOf(read), read, null, true).map((b) => b.does)).toEqual([{ does: "fill" }]);
    expect(headWithFill(headOf(read), read, null, false).map((b) => [b.label, b.does])).toEqual([["Fill and watch here", { does: "server_fill" }]]);
  });
});

describe("where the form is: when it searches for the Greenhouse form", () => {
  it("with the extension only for a page off Ashby and Greenhouse he didn't choose; without it for any page but Greenhouse", () => {
    expect([searches(R(search), true), searches(R(search), false)]).toEqual([true, true]);
    expect([searches(R(greenhouse), true), searches(R(greenhouse), false)]).toEqual([false, false]);
    expect([searches(R(other), true), searches(R(other), false)]).toEqual([false, true]);   // the user's chosen link
    const ashby = { ...R(search), form_page: { url: "https://jobs.ashbyhq.com/larkspur/1", site: "ashby" as const } };
    expect([searches(ashby, true), searches(ashby, false)]).toEqual([false, true]);
    expect([searches(R(sent), true), searches(R(sent), false)]).toEqual([false, false]);    // never after sending
    expect(searches(R(base), false)).toBe(false);                                         // no page to search from
  });
});
