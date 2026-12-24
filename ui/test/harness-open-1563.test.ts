// Implements docs/architecture.md §6 (Proof, the new interface: The harness), in jsdom: a page whose first wait runs out
// is closed by `open` itself (ui/test/harness.ts), so the test after it starts clean (issue 1563).

import { expect, it, vi } from "vitest";
import { open } from "./harness";

it("a page that never draws what it waits for is closed, and the wait's own error is thrown", async () => {
  const unstub = vi.spyOn(vi, "unstubAllGlobals");
  await expect(open("/you", () => {}, "#never", 50)).rejects.toThrow(/^waited 50 ms for /);
  expect(unstub).toHaveBeenCalledTimes(1);
  expect(document.body.children).toHaveLength(0);
  const p = await open("/you");
  expect(p.all("#view")).toHaveLength(1);
  p.close();
});
