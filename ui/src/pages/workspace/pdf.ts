// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The page; docs/console/workspace.md).
// The page in pdf.js (issue 449's decision): pdfjs-dist 4.10.38's legacy build, loaded by a dynamic import only here,
// in the workspace's own chunk's import, never by index.html; its worker imported with Vite's `?url`, so it lands under
// assets/ with its hash and loads from there; pdf.js loaded with `isEvalSupported: false`. A page's PDF is asked once
// and kept: the bytes of each page on screen are kept by its key, so moving between tabs, widths or Read full screen
// never asks again; a read that changes the page asks again, and the browser's cache revalidates it (a 304 when it
// is unchanged). Each page is drawn as one canvas and one text layer.

import { getPdf } from "../../api/client";

type Lib = typeof import("pdfjs-dist");
export type Doc = import("pdfjs-dist").PDFDocumentProxy;

let lib: Promise<Lib> | null = null;

/** pdf.js, loaded the first time a page is drawn. */
export function pdfjs(): Promise<Lib> {
  if (lib === null) {
    lib = Promise.all([
      import("pdfjs-dist/legacy/build/pdf.min.mjs") as Promise<Lib>,
      import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url"),
    ]).then(([loaded, worker]) => {
      loaded.GlobalWorkerOptions.workerSrc = worker.default;
      return loaded;
    });
    lib.catch(() => { lib = null; });
  }
  return lib;
}

const kept = new Map<string, Promise<ArrayBuffer>>();

/** The page's PDF, asked once for each key and kept; a failed ask is forgotten, so Retry asks again. */
export function pdfBytes(applicationId: number, key: string): Promise<ArrayBuffer> {
  const id = `${applicationId}:${key}`;
  let bytes = kept.get(id);
  if (bytes === undefined) {
    for (const old of kept.keys()) if (old.startsWith(`${applicationId}:`)) kept.delete(old);   // one page an application
    bytes = getPdf("/api/applications/{application_id}/resume", { path: { application_id: applicationId } });
    kept.set(id, bytes);
    bytes.catch(() => kept.delete(id));
  }
  return bytes;
}

const revisedKept = new Map<number, Promise<ArrayBuffer>>();

/** The revised page waiting, GET /api/jobs/{job_id}/revised/resume, asked once for each revise job and kept; a failed
 * ask is forgotten. client.ts's getPdf is typed for the application's page alone, so its path is passed through it as
 * that one's: the request fills the path's values by name either way. */
export function revisedBytes(jobId: number): Promise<ArrayBuffer> {
  let bytes = revisedKept.get(jobId);
  if (bytes === undefined) {
    type Asked = Parameters<typeof getPdf>;
    bytes = getPdf("/api/jobs/{job_id}/revised/resume" as Asked[0],
                   { path: { job_id: jobId } } as unknown as Asked[1]);
    revisedKept.set(jobId, bytes);
    bytes.catch(() => revisedKept.delete(jobId));
  }
  return bytes;
}

/** The document, opened from a copy of the kept bytes (pdf.js takes the buffer it is given). */
export async function openDoc(bytes: ArrayBuffer): Promise<Doc> {
  const pdf = await pdfjs();
  return pdf.getDocument({ data: new Uint8Array(bytes.slice(0)), isEvalSupported: false }).promise;
}

/** One page drawn into `box` at `width` CSS pixels: its canvas at the screen's density and its text layer above it. A
 * newer draw of the same box stops this one. */
export async function drawPage(doc: Doc, n: number, box: HTMLElement, width: number, stale: () => boolean): Promise<void> {
  const pdf = await pdfjs();
  const page = await doc.getPage(n);
  if (stale()) return;
  const scale = width / page.getViewport({ scale: 1 }).width;
  const view = page.getViewport({ scale });
  const dense = page.getViewport({ scale: scale * Math.min(2, window.devicePixelRatio || 1) });
  const canvas = document.createElement("canvas");
  canvas.width = Math.floor(dense.width);
  canvas.height = Math.floor(dense.height);
  canvas.style.width = `${Math.floor(view.width)}px`;
  canvas.style.height = `${Math.floor(view.height)}px`;
  canvas.setAttribute("aria-hidden", "true");
  const context = canvas.getContext("2d");
  if (context === null) return;
  await page.render({ canvasContext: context, viewport: dense }).promise;
  if (stale()) return;
  const text = document.createElement("div");
  text.className = "textLayer";
  const layer = new pdf.TextLayer({ textContentSource: page.streamTextContent(), container: text, viewport: view });
  await layer.render();
  if (stale()) return;
  box.style.setProperty("--scale-factor", String(scale));
  box.style.width = `${Math.floor(view.width)}px`;
  box.style.height = `${Math.floor(view.height)}px`;
  box.replaceChildren(canvas, text);
}
