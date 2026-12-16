// Implements docs/architecture.md §6 (Proof, the new interface: The contract): Vitest for the TypeScript that has no
// page yet, in jsdom, from ui/test/; tests/test_vitest_406.py runs it once a run, offline, so the one suite covers it.

import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["test/**/*.test.ts"],
  },
});
