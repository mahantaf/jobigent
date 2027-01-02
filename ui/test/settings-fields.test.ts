// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md), in jsdom on the page
// harness (ui/test/harness.ts): a field the user went into and didn't type in shows a newer value as it lands and saves
// nothing when the user leaves it, in the night's row and in a knob's; one the user is typing in keeps the user's text and saves it.

import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { SettingRow, SettingsRead } from "../src/pages/settings/model";
import type { Nightly } from "../src/pages/tonight/model";
import { type Page, click, fill, fixture, open } from "./harness";

const NIGHT = "[data-knob=nightly_budget]";
const DAY = "[data-knob=daily_cost_ceiling] input";
let page: Page | null = null;
afterEach(async () => {
  const p = page;
  page = null;
  await p?.close();
});

const ends = () => document.querySelector<HTMLInputElement>(`${NIGHT} input[aria-label="The night ends"]`)!;
const day = () => document.querySelector<HTMLInputElement>(DAY)!;
const into = (el: HTMLElement) => act(async () => { el.focus(); });
const out = (el: HTMLElement) => act(async () => { el.blur(); });

/** Settings as changed elsewhere: the night ends at 08:00, the day's limit is `limit`. */
function newer(limit: number): SettingsRead {
  const read = fixture<SettingsRead>("/api/settings");
  const groups = read.groups.map((g) => ({ ...g, rows: g.rows.map((r) =>
    ("knob" in r && (r as SettingRow).knob === "daily_cost_ceiling" ? { ...r, value: limit } : r)) }));
  return { ...read, groups, nightly: { ...read.nightly, end: "08:00" } } as SettingsRead;
}

/** A newer read lands while focus stays where it is: the reply to another knob's save draws the whole page. */
async function lands(p: Page, read: SettingsRead): Promise<void> {
  p.answer("GET", "/api/settings", read);
  p.answer("PUT", "/api/settings/{knob}", read);
  await click("[data-knob=poller_paused] [role=switch]");
  await p.until(() => p.sent("PUT").length > 0);
  await p.idle();
}

describe("a field he went into and didn't type in", () => {
  it("shows the newer hour, and leaving it saves nothing", async () => {
    const p = page = await open("/settings");
    await p.until(() => ends() !== null);
    await into(ends());
    await lands(p, newer(12));
    expect(document.activeElement).toBe(ends());
    expect(ends().value).toBe("08:00");
    await out(ends());
    await p.idle();
    expect(p.sent("PUT", "/api/nightly")).toEqual([]);
  });

  it("shows a knob's newer value, and leaving it saves nothing", async () => {
    const p = page = await open("/settings");
    await p.until(() => day() !== null);
    await into(day());
    await lands(p, newer(7));
    expect(day().value).toBe("7");
    await out(day());
    await p.idle();
    expect(p.sent("PUT", "/api/settings/daily_cost_ceiling")).toEqual([]);
  });
});

describe("a field he is typing in", () => {
  it("keeps his text over a newer read and saves it as he leaves; Escape puts the newer value back", async () => {
    const p = page = await open("/settings");
    await p.until(() => ends() !== null);
    await into(ends());
    await fill(ends(), "06:30");
    await lands(p, newer(12));
    expect(ends().value).toBe("06:30");
    p.answer("PUT", "/api/nightly", { ...fixture<Nightly>("/api/nightly"), end: "06:30" });
    await out(ends());
    await p.until(() => p.sent("PUT", "/api/nightly").length === 1);
    expect(p.sent("PUT", "/api/nightly")[0]![2]).toMatchObject({ end: "06:30" });
    await p.idle();
    await into(day());
    await fill(day(), "3");
    await act(async () => { fireEvent.keyDown(day(), { key: "Escape" }); });
    expect(day().value).toBe("12");
    await out(day());
    await p.idle();
    expect(p.sent("PUT", "/api/settings/daily_cost_ceiling")).toEqual([]);
  });
});
