// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md; issue 1502), in
// jsdom: Settings holds the Nightly switch's budget and window, saved with PUT /api/nightly and never as
// policy.nightly_budget; the three fields the user didn't change are the switch's own at that moment; a raised budget asks
// first; a refusal shows under the row; and a switch never saved says its budget is the profile's.

import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Nightly } from "../src/pages/tonight/model";
import { nightBody, nightSourceWords, raisesNight } from "../src/pages/settings/model";
import { type Page, fixture, open } from "./harness";

const ROW = "[data-knob=nightly_budget]";
let page: Page | null = null;
afterEach(async () => {
  const p = page;
  page = null;
  await p?.close();
});

const field = (label: string) => document.querySelector<HTMLInputElement>(`${ROW} input[aria-label="${label}"]`)!;
const BUDGET = "Most to spend in a night";
const type = (label: string, value: string) => act(async () => {
  fireEvent.change(field(label), { target: { value } });
  fireEvent.blur(field(label));
});
const writes = (p: Page) => p.requests.filter(([m]) => m !== "GET").map(([m, path, body]) => [m, path, body]);
const night = (over: Partial<Nightly>): Nightly => ({ ...fixture<Nightly>("/api/nightly"), ...over });
/** What a save leaves: the route's reply, and Settings' next read with the same switch. */
function saves(p: Page, n: Nightly): void {
  const { tonight: _, ...own } = n;
  p.answer("PUT", "/api/nightly", n);
  p.answer("GET", "/api/settings", { ...fixture<object>("/api/settings"), nightly: own });
}

describe("The night's budget and window in Settings", () => {
  it("shows the switch's own and saves a lower budget and an hour through it, at once", async () => {
    const p = page = await open("/settings");
    await p.until(() => field(BUDGET) !== null);
    expect([field(BUDGET).value, field("The night starts").value, field("The night ends").value])
      .toEqual(["10", "22:00", "07:00"]);
    expect(document.querySelectorAll(ROW).length).toBe(1);
    expect(document.querySelector(`${ROW} [data-night-source]`)!.textContent).toContain("Saved on the Nightly switch");
    saves(p, night({ budget: 6 }));
    await type(BUDGET, "6");
    await p.until(() => writes(p).length === 1);
    expect(writes(p)[0]).toEqual(["PUT", "/api/nightly", { on: true, start: "22:00", end: "07:00", budget: 6 }]);
    await p.until(() => field(BUDGET).value === "6");
    // turned off on another page since: the save of an hour keeps it off, and the newer budget
    p.answer("GET", "/api/nightly", night({ on: false, budget: 7 }));
    saves(p, night({ on: false, budget: 7, end: "08:00" }));
    await type("The night ends", "08:00");
    await p.until(() => writes(p).length === 2);
    expect(writes(p)[1]).toEqual(["PUT", "/api/nightly", { on: false, start: "22:00", end: "08:00", budget: 7 }]);
    await p.until(() => document.querySelector(`${ROW} [data-night-on]`)!.textContent!.startsWith("Nightly is off"));
    await p.until(() => field(BUDGET).value === "7");
  });

  it("asks before a raised budget, and Not now puts it back with nothing sent", async () => {
    const p = page = await open("/settings");
    await p.until(() => field(BUDGET) !== null);
    await type(BUDGET, "25");
    await p.until(() => document.querySelector("dialog[open] h2") !== null);
    expect(document.querySelector("dialog[open] h2")!.textContent).toBe("Raise Most to spend in a night to $25.00?");
    expect(document.querySelector("dialog[open]")!.textContent).toContain("It is $10.00 now.");
    const press = (words: string) => act(async () => {
      fireEvent.click([...document.querySelectorAll("dialog[open] button")].find((b) => b.textContent === words)!);
    });
    await press("Not now");
    await p.until(() => field(BUDGET).value === "10");
    expect(writes(p)).toEqual([]);
    await type(BUDGET, "25");
    await p.until(() => document.querySelector("dialog[open] h2") !== null);
    saves(p, night({ budget: 25 }));
    await press("Raise it");
    await p.until(() => writes(p).length === 1);
    expect(writes(p)[0]).toEqual(["PUT", "/api/nightly", { on: true, start: "22:00", end: "07:00", budget: 25 }]);
    await p.until(() => document.querySelector("dialog[open]") === null && field(BUDGET).value === "25");
  });

  it("says a refusal under the row and goes back to the switch's value", async () => {
    const p = page = await open("/settings");
    await p.until(() => field(BUDGET) !== null);
    await type(BUDGET, "");                                         // on, with no budget: refused before anything is sent
    await p.until(() => document.querySelector(`${ROW} [data-refused]`) !== null);
    expect(document.querySelector(`${ROW} [data-refused]`)!.textContent).toBe("Set a budget for the night first.");
    expect(writes(p)).toEqual([]);
    await p.until(() => field(BUDGET).value === "10");
    const same = "The night must end at another time than it starts.";
    p.answer("PUT", "/api/nightly", { detail: same }, 422);
    await type("The night ends", "22:00");
    await p.until(() => document.querySelector(`${ROW} [data-refused]`)?.textContent === same);
    await p.until(() => field("The night ends").value === "07:00");
  });

  it("says the budget is the profile's while the switch was never saved", async () => {
    const p = page = await open("/settings", (q) => q.answerFixture("GET", "/api/settings", "empty"));
    await p.until(() => field(BUDGET) !== null);
    expect(document.querySelector(`${ROW} [data-night-source]`)!.textContent).toBe(
      "The Nightly switch was never saved, so this is the budget in the profile. It is read only until you save the "
      + "switch, here or on Activity.");
    const never = { on: false, start: "22:00", end: "09:00", budget: null, saved: false };
    expect(nightSourceWords(never, undefined)).toContain("the profile sets no budget");
    expect(nightBody(never, { budget: "5" })).toEqual({ on: false, start: "22:00", end: "09:00", budget: 5 });
    expect([raisesNight(5, 6), raisesNight(5, 5), raisesNight(5, null), raisesNight(null, 5)])
      .toEqual([true, false, false, false]);
  });
});
