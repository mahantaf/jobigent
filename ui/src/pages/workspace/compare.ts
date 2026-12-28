// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Compare; docs/console/workspace.md).
// Compare's rules as plain functions, no React (the plan's E7, §4.4, §7.1 moment 13, §17.3): the reply's types from
// schema.ts (GET /api/applications/{application_id}/compare, issue 451); each change's mark on each page, found by its
// place (section, role, place from 1), never from a fix; a reworded bullet's changed words on each page; the
// matching rule of issue 449's decision, by which a bullet is found in the PDF's text layer; and the tab's words. Every
// sentence about the pages is the API's (`count_said`, `scores_said`, `measured`, `notes`, each change's `said`, each
// asked row's `said`, `status_said` and `why`) or this file's.

import type { components } from "../../api/schema";
import type { PageView } from "./model";

type Schemas = components["schemas"];
export type Compare = Schemas["Compare"];
export type Change = Schemas["PageMark"];
export type Asked = Schemas["Asked"];
export type Run = Schemas["WordRun"];
export type MarkKind = Change["mark"];
export type Side = "current" | "revised";

export const CHANGED_HEAD = "What changed on the page, found by comparing the two";
export const ASKED_HEAD = "What you asked for";
export const PAGES_HEAD = "The pages";
export const SHOW_LABEL = "How to show the pages";
export const WHICH_LABEL = "Which page";
export const SWITCH_LINE = "Same place on both, so what changed blinks.";
export const LEGEND = "Green is new. Red struck through leaves. Blue moved. Changed words are marked inside a reworded bullet.";
export const NOTHING_CHANGED = "Nothing changed on the page.";
export const USE = "Use revised";
export const KEEP = "Keep current";
export const USED = "The revised page is your page now. Its score is projected until a review reads it.";
export const KEPT = "Kept the current page. The revised one is discarded.";
export const OPEN_TAB = "Open in a new tab";
/** Use revised on a page with no projected score: the model pass's, with a review or without (issue 2019). */
export const USED_PAGE = "The revised page is your page now.";
/** plain.NO_REVISED, word for word: with no revised page waiting there is nothing to ask the route for. */
export const NO_REVISED = "No revised page is waiting for this application, so there is nothing to compare.";
export const NOT_FOUND = "Not marked on this page: its words weren't found once in the PDF's text. The list has it.";

/** A mark's name on its row, and the pill's tone. */
export const MARK_WORDS: Record<MarkKind, string> = {
  added: "Added", removed: "Removed", moved: "Moved", reworded: "Reworded",
};
export const MARK_TONE: Record<MarkKind, "go" | "stop" | "accent" | "wait"> = {
  added: "go", removed: "stop", moved: "accent", reworded: "wait",
};

export const SIDE_WORDS: Record<Side, string> = { current: "The current page", revised: "The revised page" };

/** How the pages show: side by side, or one page in one place switched between Current and Revised (moment 13). */
export type View = "side" | "one";
export const VIEWS: { key: View; label: string }[] = [
  { key: "side", label: "Side by side" }, { key: "one", label: "One page, switch" },
];
/** The cross-fade of One page, switch (moment 13). */
export const SWITCH_MS = 160;

// --------------------------------------------------------------- the scores

/** "81.2", "84.0 projected", or "not reviewed": a page's score as its caption says it. */
export function scoreWords(s: { score: number | null; projected: boolean }): string {
  if (s.score === null) return "not reviewed";
  return `${s.score.toFixed(1)}${s.projected ? " projected" : ""}`;
}

/** The Current and Revised switch's two labels, each with its page's score. */
export function sideLabels(c: Pick<Compare, "scores">): Record<Side, string> {
  return { current: `Current ${scoreWords(c.scores.current)}`, revised: `Revised ${scoreWords(c.scores.revised)}` };
}

// --------------------------------------------------------------- the marks on each page

/** Where a bullet prints on a page: its section, its role's line and its place under it from 1. */
export function placeKey(section: string, role: string, place: number): string {
  return JSON.stringify([section, role, place]);
}

/** One change's mark on one page: which change (its index in the reply), its kind, and its words on this page. */
export interface PageMark {
  readonly at: number;
  readonly mark: MarkKind;
  /** The bullet's runs as this page prints them: `same` and this page's own (`removed` on the current page, `added`
   * on the revised one); null when its words didn't change. */
  readonly runs: readonly Run[] | null;
}

/** The places under one role where a bank ID prints, in order. */
function placesOf(page: PageView, section: string, role: string, key: string): number[] {
  const out: number[] = [];
  for (const s of page.sections) {
    if (s.section !== section) continue;
    for (const r of s.roles) {
      if (r.role === role) r.bullets.forEach((b, i) => { if (b.key === key) out.push(i + 1); });
    }
  }
  return out;
}

/** Each change's place on one page: an added bullet on the revised page only, a removed one on the current page only,
 * a moved one at `from` on the current page and `to` on the revised one, a reworded one at its place on the revised
 * page and, on the current page, where the same bullet prints under the same role (its place there may differ, when a
 * bullet above it came or went). */
export function placeOf(change: Change, side: Side, c: Pick<Compare, "current" | "revised">): string | null {
  switch (change.mark) {
    case "added": return side === "revised" ? placeKey(change.section, change.role, change.place) : null;
    case "removed": return side === "current" ? placeKey(change.section, change.role, change.place) : null;
    case "reworded": {
      if (side === "revised") return placeKey(change.section, change.role, change.place);
      const nth = Math.max(0, placesOf(c.revised, change.section, change.role, change.key).indexOf(change.place));
      const was = placesOf(c.current, change.section, change.role, change.key);
      const at = was[nth] ?? was[0];
      return at === undefined ? null : placeKey(change.section, change.role, at);
    }
    case "moved": {
      const at = side === "current" ? change.from : change.to;
      return at ? placeKey(at.section, at.role, at.place) : null;
    }
  }
  return null;
}

/** A page's runs of a changed bullet: what it prints, the other page's words left out. */
export function runsOn(runs: readonly Run[] | undefined, side: Side): Run[] | null {
  if (!runs || runs.length === 0) return null;
  const other = side === "current" ? "added" : "removed";
  return runs.filter((r) => r.kind !== other);
}

/** Every mark on one page by the place of its bullet. */
export function marksOn(c: Pick<Compare, "changes" | "current" | "revised">, side: Side): Map<string, PageMark> {
  const out = new Map<string, PageMark>();
  c.changes.forEach((change, at) => {
    const place = placeOf(change, side, c);
    if (place !== null) out.set(place, { at, mark: change.mark, runs: runsOn(change.runs, side) });
  });
  return out;
}

/** A page's bullets in print order, each with its place and its mark (or none). */
export function bulletsOf(page: PageView, marks: Map<string, PageMark>):
    { key: string; text: string | null; place: string; mark: PageMark | null }[] {
  const out: { key: string; text: string | null; place: string; mark: PageMark | null }[] = [];
  for (const s of page.sections) {
    for (const r of s.roles) {
      r.bullets.forEach((b, i) => {
        const place = placeKey(s.section, r.role, i + 1);
        out.push({ key: b.key, text: b.text, place, mark: marks.get(place) ?? null });
      });
    }
  }
  return out;
}

/** The changes that have a mark on neither page: none, for any reply the route gives. A test holds it to none. */
export function unmarked(c: Pick<Compare, "changes" | "current" | "revised">): number[] {
  const placed = new Set<number>();
  for (const side of ["current", "revised"] as const) {
    for (const b of bulletsOf(c[side], marksOn(c, side))) if (b.mark !== null) placed.add(b.mark.at);
  }
  return c.changes.map((_, i) => i).filter((i) => !placed.has(i));
}

// --------------------------------------------------------------- finding a bullet in the PDF (issue 449's decision)

/** A string as the match reads it: NFKC, case folded, `×` read as `x`, and everything but ASCII letters and digits
 * dropped. Each character kept says which character of the original it came from. */
export function normal(text: string): { text: string; from: number[] } {
  let out = "";
  const from: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const folded = text[i]!.normalize("NFKC").toLowerCase().replace(/×/g, "x");
    for (const ch of folded) {
      if (/[a-z0-9]/.test(ch)) {
        out += ch;
        from.push(i);
      }
    }
  }
  return { text: out, from };
}

/** Where `needle` occurs in `hay`, when it occurs exactly once; else null (not found, or found more than once). */
export function findOnce(hay: string, needle: string): number | null {
  if (needle.length === 0) return null;
  const first = hay.indexOf(needle);
  if (first < 0 || hay.indexOf(needle, first + 1) >= 0) return null;
  return first;
}

/** The changed words of a bullet as spans of its matched string, start and end, in the match's characters: the runs a
 * page prints in order, `same` passed over, its own runs (`added` or `removed`) kept. */
export function changedSpans(runs: readonly Run[] | null): [number, number][] {
  if (runs === null) return [];
  const out: [number, number][] = [];
  let at = 0;
  for (const r of runs) {
    const n = normal(r.text).text.length;
    if (r.kind !== "same" && n > 0) out.push([at, at + n]);
    at += n;
  }
  return out;
}
