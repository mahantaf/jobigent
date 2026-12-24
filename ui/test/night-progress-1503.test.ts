// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Tonight's run; docs/console/tonight.md; issue
// 1503), in jsdom: the night's batch requests, what is reserved, and the jobs deferred, until when and why, in words;
// on Tonight and on Activity while the run is on, and nowhere once it is over or the switch is off.

import { afterEach, describe, expect, it } from "vitest";
import { type Nightly, type TonightRead, deferredLines, requestsLine } from "../src/pages/tonight/model";
import running from "../sample/nightly@running.json";
import { type Page, fixture, open } from "./harness";

const NIGHT = running as unknown as Nightly;
const HELD = "109 jobs are deferred until a batch's answers come in. Requests still to read hold the rest of the night's "
  + "budget. Their answers free it, and the night goes on as far as the budget allows.";
let page: Page | null = null;
afterEach(async () => {
  const p = page;
  page = null;
  await p?.close();
});

const texts = (selector: string) => [...document.querySelectorAll(selector)].map((e) => e.textContent);

describe("the night's progress in words", () => {
  it("counts the batch requests and what is reserved", () => {
    expect(requestsLine(NIGHT.tonight)).toBe("62 batch requests read, 8 to read. $1.28 reserved for those to read.");
    expect(requestsLine({ requests: { read: 1, to_read: 0 }, reserved: 0 }))
      .toBe("1 batch request read, none to read. Nothing is reserved.");
    expect(requestsLine({ requests: { read: 0, to_read: 0 }, reserved: 0 })).toBe("No batch request sent yet. Nothing is reserved.");
    expect(requestsLine({})).toBeNull();
  });

  it("says how many jobs are deferred, until when and why", () => {
    expect(deferredLines(NIGHT.tonight)).toEqual([HELD]);
    const until = { reason: "nightly_budget", said: "Why.", jobs: 1467, until: "2026-12-08T00:30:00Z" };
    expect(deferredLines({ deferred: [until, { ...until, jobs: 1 }] }, "America/Los_Angeles"))
      .toEqual(["1,467 jobs are deferred until Dec 7, 4:30 PM. Why.", "1 job is deferred until Dec 7, 4:30 PM. Why."]);
    expect(deferredLines({ deferred: [] })).toEqual(["No job is deferred."]);
    expect(deferredLines({})).toEqual([]);
  });
});

describe("where it shows", () => {
  const read = (tonight: Nightly): TonightRead => ({ ...fixture<TonightRead>("/api/tonight"), tonight });

  it("Tonight draws it while the run is on, and not once it is over or off", async () => {
    const p = page = await open("/tonight", (q) => q.answer("GET", "/api/tonight", read(NIGHT)));
    await p.until(() => document.querySelector("[data-section=run] [data-night-run]") !== null);
    expect(texts("[data-night-words]")).toEqual(["Round 2 of 3 batches. 41 of about 150 postings read. $2.74 of $10.00 spent."]);
    expect(document.querySelector("[data-night-run] [role=progressbar]")!.getAttribute("aria-valuenow")).toBe("41");
    expect(texts("[data-night-requests], [data-night-deferred]")).toEqual([requestsLine(NIGHT.tonight), HELD]);
  });

  it("Tonight draws none of it with no run on", async () => {
    const p = page = await open("/tonight");
    await p.until(() => document.querySelector("[data-section=run]") !== null);
    expect(document.querySelector("[data-night-run]")).toBeNull();
  });

  it("Activity draws the same lines under its bar, once", async () => {
    const p = page = await open("/activity", (q) => q.answer("GET", "/api/nightly", NIGHT));
    await p.until(() => document.querySelector("[data-night-run]") !== null);
    expect(document.querySelectorAll("[data-night-run]").length).toBe(1);
    expect(texts("[data-night-requests], [data-night-deferred]")).toEqual([requestsLine(NIGHT.tonight), HELD]);
  });
});
