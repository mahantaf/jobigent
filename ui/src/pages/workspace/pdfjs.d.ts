// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The page). The legacy build issue 449
// decided ships its types beside the modern build's: its minified file is the same library.

declare module "pdfjs-dist/legacy/build/pdf.min.mjs" {
  export * from "pdfjs-dist";
}
