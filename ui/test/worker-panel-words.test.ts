// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md), in jsdom on the page
// harness: Working now opens with what is out in batches, above every lane, a worker with nothing to claim is free
// meanwhile, a stopped one still says so, and with nothing out the lanes say idle as before.

import { afterEach, describe, expect, it } from "vitest";
import { type Worker, stateWord, workerLine } from "../src/pages/activity/model";
import { type Page, open } from "./harness";

const READY = "#view [data-page]";
const OUT = "2 jobs are in the night's batch at half price, sent 11:20 AM";
const FREE = "Free: 2 jobs are in a batch";

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

describe("while jobs are in a batch", () => {
  it("the panel opens with what is out, and an idle worker is free", async () => {
    p = await open("/activity", () => {}, READY);
    expect(p.text("[data-batches-out]")).toBe(OUT);
    const lanes = p.$("[data-section=working] .ac-lanes");
    expect(p.$("[data-batches-out]").compareDocumentPosition(lanes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(lanes.textContent).not.toContain(OUT);
    const fetchLane = p.$("[data-worker=fetch]");
    expect(fetchLane.querySelector("[data-line]")!.textContent).toBe(FREE);
    expect(fetchLane.textContent).not.toMatch(/idle/i);
  });

  it("only a worker that runs and has nothing to claim is free", () => {
    const idle = { state: "idle", alive: true, lane: "fetch", claimable: 0, running: [], paused_until: null } as unknown as Worker;
    expect([stateWord(idle, FREE), workerLine(idle, "UTC", FREE)]).toEqual(["free", FREE]);
    expect([stateWord(idle, null), workerLine(idle, "UTC", null)]).toEqual(["idle", "Idle: nothing to claim."]);
    expect(stateWord({ ...idle, alive: false }, FREE)).toBe("not running");
    expect(workerLine({ ...idle, alive: false }, "UTC", FREE)).toBe("No worker process is running, and there is nothing to claim.");
    expect(stateWord({ ...idle, state: "paused" }, FREE)).toBe("paused");
  });
});

it("with nothing out, no line opens the panel", async () => {
  p = await open("/activity", (pg) => { pg.answerFixture("GET", "/api/activity", "empty"); }, READY);
  expect(p.all("[data-batches-out]")).toHaveLength(0);
  expect(p.$("[data-section=working]").textContent).toContain("Idle: nothing to claim.");
});
