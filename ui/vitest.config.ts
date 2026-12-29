// Implements docs/architecture.md §6 (Proof, the new interface: The contract): Vitest in jsdom, from ui/test/: the
// TypeScript with no page, and each page on ui/test/harness.ts (issue 1109); tests/ui/test_contract_types_406.py runs it
// once a run, offline, so the one suite covers it.

import { availableParallelism } from "node:os";
import { defineConfig } from "vitest/config";

// Vitest alone starts a process for every core but one, a test file each, as if the machine were its own. In the whole
// suite it is one test among the other workers', and on a server of 112 cores its 52 processes took each other's time
// until a test ran out of its 5 s (issue 1498). Eight take a few seconds longer; a smaller machine keeps Vitest's own count.
const PROCESSES = Math.min(8, Math.max(1, availableParallelism() - 1));

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["test/**/*.test.ts"],
    maxWorkers: PROCESSES,
  },
});
