// Implements docs/architecture.md §6. The build id vite.config.ts computed from the sources and embedded in the bundle,
// the same id it writes to build.json beside index.html, which GET /api/meta reads.

declare const __PROOF_BUILD__: string;

export const BUILD: string = __PROOF_BUILD__;
