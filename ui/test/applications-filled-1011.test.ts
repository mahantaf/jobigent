// Implements docs/architecture.md §6 (Proof, the new interface: Applications; issue 1011), in jsdom: an unsent form
// filled in the user's browser, its tab open or "Did it go through?" asked, stays in Applications' filled list.

import { describe, expect, it } from "vitest";
import { type AppRow, isFilled } from "../src/pages/applications/model";
import rows from "../sample/applications.json";

describe("Applications' filled list", () => {
  const unsent = (rows as unknown as AppRow[]).find((r) => r.submitted_at === null && r.submit_mode !== "parked")
    ?? { ...(rows as unknown as AppRow[])[0], submitted_at: null, submit_mode: null };
  const base = { ...unsent, submitted_at: null, submit_mode: null,
                 submit: { ...unsent.submit, browser: null, ask: null } } as AppRow;

  it("holds a form filled in his browser, its tab open or its question asked", () => {
    expect(isFilled(base)).toBe(false);
    expect(isFilled({ ...base, submit: { ...base.submit, browser: "filled" } })).toBe(true);
    expect(isFilled({ ...base, submit: { ...base.submit, ask: "timed_out" } })).toBe(true);
    expect(isFilled({ ...base, submit: { ...base.submit, ask: "closed" } })).toBe(true);
    expect(isFilled({ ...base, submit_mode: "parked" })).toBe(true);
    expect(isFilled({ ...base, submitted_at: "2026-12-05T20:11:54Z", submit: { ...base.submit, browser: "filled" } })).toBe(false);
  });
});
