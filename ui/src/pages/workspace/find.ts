// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Compare; docs/console/workspace.md).
// A printed bullet found in the page's PDF, as issue 449's decision measured it: its printed text matched against the
// characters of pdf.js's text layer in order, every page joined, both sides read by compare.ts's `normal`; a bullet is
// found when that string occurs exactly once, and its boxes are its characters' client rects, grouped by line, each
// line's box on the sheet its characters are on, in CSS pixels from the sheet's top left. A bullet not found whole and
// once gets no box: no box is ever guessed. Compare's marks (findMarks) and the workspace's highlight (findBullets,
// issue 475) find their bullets this one way, so the two agree.

import { changedSpans, findOnce, normal, type PageMark } from "./compare";

/** A box on a sheet: which sheet (from 0), and its place and size in CSS pixels from the sheet's top left. */
export interface Box {
  readonly sheet: number;
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

/** What is found for one mark: the bullet's line boxes, and the boxes of its changed words. */
export interface Found {
  readonly at: number;
  readonly mark: PageMark["mark"];
  readonly lines: Box[];
  readonly words: Box[];
}

interface Char {
  readonly node: Text;
  readonly offset: number;
}

/** Every character of the sheets' text layers as the match reads it, with the text node and offset it came from. */
function layerText(sheets: readonly HTMLElement[]): { text: string; chars: Char[] } {
  let text = "";
  const chars: Char[] = [];
  for (const sheet of sheets) {
    const layer = sheet.querySelector(".textLayer");
    if (layer === null) continue;
    const walk = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode() as Text | null; node !== null; node = walk.nextNode() as Text | null) {
      const read = normal(node.data);
      text += read.text;
      for (const offset of read.from) chars.push({ node, offset });
    }
  }
  return { text, chars };
}

/** The line boxes of the characters from `start` to `end` (the match's characters), each on its sheet. */
function boxes(chars: readonly Char[], start: number, end: number, sheets: readonly HTMLElement[]): Box[] {
  const first = chars[start];
  const last = chars[end - 1];
  if (first === undefined || last === undefined) return [];
  const range = document.createRange();
  range.setStart(first.node, first.offset);
  range.setEnd(last.node, Math.min(last.node.data.length, last.offset + 1));
  const frames = sheets.map((s) => s.getBoundingClientRect());
  const lines: { sheet: number; left: number; top: number; right: number; bottom: number }[] = [];
  for (const r of Array.from(range.getClientRects())) {
    if (r.width < 0.5 || r.height < 0.5) continue;
    const mid = r.top + r.height / 2;
    const sheet = frames.findIndex((f) => mid >= f.top && mid <= f.bottom);
    if (sheet < 0) continue;
    const f = frames[sheet]!;
    const line = lines.find((l) => l.sheet === sheet && Math.abs(l.top + (l.bottom - l.top) / 2 - (mid - f.top)) < r.height / 2);
    if (line) {
      line.left = Math.min(line.left, r.left - f.left);
      line.right = Math.max(line.right, r.right - f.left);
      line.top = Math.min(line.top, r.top - f.top);
      line.bottom = Math.max(line.bottom, r.bottom - f.top);
    } else {
      lines.push({ sheet, left: r.left - f.left, top: r.top - f.top, right: r.right - f.left, bottom: r.bottom - f.top });
    }
  }
  return lines.map((l) => ({ sheet: l.sheet, left: l.left, top: l.top, width: l.right - l.left, height: l.bottom - l.top }));
}

/** Each mark's boxes on the drawn sheets of one page, for the marks whose bullet is found whole and once. */
export function findMarks(sheets: readonly HTMLElement[], marks: readonly { mark: PageMark; text: string | null }[]): Found[] {
  const hay = layerText(sheets);
  const out: Found[] = [];
  for (const { mark, text } of marks) {
    if (text === null) continue;
    const needle = normal(text).text;
    const start = findOnce(hay.text, needle);
    if (start === null) continue;
    const lines = boxes(hay.chars, start, start + needle.length, sheets);
    if (lines.length === 0) continue;
    const words = changedSpans(mark.runs).flatMap(([a, b]) => boxes(hay.chars, start + a, start + b, sheets));
    out.push({ at: mark.at, mark: mark.mark, lines, words });
  }
  return out;
}

/** Each printed bullet's line boxes on the drawn sheets of the page, by its key, for the bullets found whole and once
 * (the highlight, issue 475). A key printed twice keeps its first find. */
export function findBullets(sheets: readonly HTMLElement[], bullets: readonly { key: string; text: string | null }[]): Map<string, Box[]> {
  const hay = layerText(sheets);
  const out = new Map<string, Box[]>();
  for (const { key, text } of bullets) {
    if (text === null || out.has(key)) continue;
    const needle = normal(text).text;
    const start = findOnce(hay.text, needle);
    if (start === null) continue;
    const lines = boxes(hay.chars, start, start + needle.length, sheets);
    if (lines.length > 0) out.set(key, lines);
  }
  return out;
}
