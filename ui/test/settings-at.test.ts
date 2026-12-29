// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md; issue 2076), in jsdom:
// `#/settings?at=<knob>` for the settings Watch's and Notifications' buttons name: the row found, its fold opened, its
// control focused; and a knob the page doesn't have moving nothing.

import { afterEach, expect, it, vi } from "vitest";
import { arriveAt, placeIn } from "../src/search/arrive";
import { type Page, open } from "./harness";

let p: Page | null = null;
let stop = () => {};
afterEach(() => {
  stop();
  p?.close();
  p = null;
  vi.unstubAllGlobals();
});

async function arrive(knob: string): Promise<Page> {
  p = await open(`/settings?at=${knob}`);
  await p.until(() => p!.$("[data-knob]"));
  vi.stubGlobal("CSS", { escape: (s: string) => s });
  stop = arriveAt(placeIn("/settings", `?at=${knob}`)!);
  return p;
}

for (const [knob, folded] of [["poller_paused", false], ["daily_cost_ceiling", false], ["jev_unsure_per_night", true]] as const) {
  it(`opens at ${knob}${folded ? ", its fold opened" : ""}`, async () => {
    const page = await arrive(knob);
    await page.until(() => document.activeElement?.closest(`[data-knob="${knob}"]`) !== null
      && document.activeElement !== document.body);
    expect(page.$("[data-section=advanced] details").hasAttribute("open")).toBe(folded);
  });
}

it("opens Settings as ever at a knob it doesn't have", async () => {
  const page = await arrive("no_such_knob");
  await new Promise((done) => setTimeout(done, 300));
  expect(document.activeElement).toBe(document.body);
  expect(page.$("[data-section=advanced] details").hasAttribute("open")).toBe(false);
});
