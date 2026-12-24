// Implements docs/architecture.md §6 (Proof, the new interface: The contract), in jsdom: `settle` (ui/test/settle.ts)
// waits on its own test's replies alone, so one read after its test ended can't hang the next (issue 1563).

import { describe, expect, it } from "vitest";
import { answer, settle } from "./settle";

let left: Response | null = null;

describe("settle", () => {
  it("leaves a reply unread as this test ends", () => {
    left = answer({ a: 1 });
    expect(left.status).toBe(200);
  });

  it("ends when a reply of the test before is read during this one", async () => {
    expect(await left!.json()).toEqual({ a: 1 });
    await settle();
  });

  it("waits for a reply of its own until it is read", async () => {
    const reply = answer({ b: 2 });
    let settled = false;
    const wait = settle().then(() => { settled = true; });
    await new Promise((next) => setTimeout(next, 40));
    expect(settled).toBe(false);
    await reply.json();
    await wait;
    expect(settled).toBe(true);
  });
});
