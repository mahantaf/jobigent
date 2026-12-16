// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; issue 1011), in jsdom:
// a row's Fill the form with the extension here reads the application's form page and asks the extension to open it in
// a new tab and fill it (the bridge's `fill`), toasting its line, or opens the Form tab when there is no page.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fillFromRow, ROW_FILLED } from "../src/pages/tonight/RowActions";
import { NO_ANSWER } from "../src/pages/workspace/fill";

const GH = "https://job-boards.greenhouse.io/acme/jobs/42";
let asked: string[] = [];
let heard: Record<string, unknown>[] = [];
let formUrl: string | null = GH;
let line: string | null = "Filled 2 of 2. Check everything, then click Submit.";

function onPosted(event: MessageEvent) {
  const m = event.data as Record<string, unknown>;
  if (!m || m.jobagent !== "fill") return;
  heard.push(m);
  if (line !== "silent")
    window.dispatchEvent(new MessageEvent("message", { data: { jobagent: "filling", application: m.application, ok: true, line },
                                                       origin: window.location.origin, source: window }));
}

beforeEach(() => {
  asked = [];
  heard = [];
  formUrl = GH;
  line = "Filled 2 of 2. Check everything, then click Submit.";
  window.addEventListener("message", onPosted);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    asked.push(String(url));
    return new Response(JSON.stringify({ id: 5, form_page: { url: formUrl, site: formUrl ? "greenhouse" : "other" } }),
                        { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});

afterEach(() => {
  window.removeEventListener("message", onPosted);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a row's Fill the form", () => {
  it("opens the form page in a new tab through the extension and says its line", async () => {
    const said = await fillFromRow(5);
    expect(asked.some((u) => u.endsWith("/api/applications/5"))).toBe(true);
    expect(heard).toEqual([{ jobagent: "fill", application: 5, url: GH }]);
    expect(said).toBe("Filled 2 of 2. Check everything, then click Submit.");
  });

  it("says it filled with no line of the extension's own", async () => {
    line = null;
    expect(await fillFromRow(5)).toBe(ROW_FILLED);
  });

  it("opens the Form tab when there is no page to open, asking the extension nothing", async () => {
    formUrl = null;
    expect(await fillFromRow(5)).toBeNull();
    expect(heard).toEqual([]);
  });

  it("says the extension didn't answer after the bridge's wait", async () => {
    line = "silent";
    vi.useFakeTimers();
    const said = fillFromRow(5);
    await vi.advanceTimersByTimeAsync(31_000);
    expect(await said).toBe(NO_ANSWER);
  });
});
