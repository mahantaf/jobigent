// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The highlight; docs/console/workspace.md).
// The highlight's rules as plain functions, no React (issue 475, the plan's E11, §4.3 and §9): which printed bullets
// prove each requirement the review lists, and which bullet each fix is about, read from the page view and the
// review's own words, no model call and nothing stored; and, for what is pointed at or pinned, which bullets are marked
// on the page and which requirements and fixes are marked in the pane. A requirement's proof is its quote, `evidence`,
// read as verify/review_score.py's place_found reads it: the quote split on ";" into places, a place split on "..." or
// "…" into pieces, each piece's words found whole and in order inside one printed bullet, words compared without case,
// `×` read as `x` and a thousands comma dropped. A fix's bullet is the full text it names that the page prints (a
// swap's going out, a drop's, a move's), else the bullet its quote names; an add's bullet isn't on the page yet, so it
// marks nothing. Every sentence the highlight says is here.

import type { PageView } from "./model";
import type { Card, CardFix, Requirement } from "./review";

/** What can be pointed at or pinned: a requirement row or a fix in the Review tab, or a bullet on the page. */
export type TargetKind = "requirement" | "fix" | "bullet";
export interface Target {
  readonly kind: TargetKind;
  /** A requirement's list, place and words, a fix's action and bullet, a bullet's key: the same across a refresh that
   * changes nothing of it. */
  readonly id: string;
}

export const sameTarget = (a: Target | null, b: Target | null): boolean =>
  a !== null && b !== null && a.kind === b.kind && a.id === b.id;

// --------------------------------------------------------------- reading a quote, as review_score.py does

const WORD = /[\p{L}\p{N}](?:[\p{L}\p{N}]|[#+])*/gu;
const THOUSANDS = /(?<=\d),(?=\d{3}(?!\d))/g;
const GAP = /\.{3,}|…/;
const PLACES = ";";

/** Text as the quote check reads it: its words, case gone, `×` read as `x`, a thousands comma gone. Case goes by upper
 * then lower, which reads `ß` as "ss" and the ligature `ﬁ` as "fi", as Python's casefold does and lower alone doesn't. */
export function words(text: string): string[] {
  return text.replace(/×/g, "x").replace(THOUSANDS, "").toUpperCase().toLowerCase().match(WORD) ?? [];
}

/** Do the pieces appear in `reading` whole and in order, each after the last? */
function inOrder(pieces: readonly string[][], reading: readonly string[]): boolean {
  let start = 0;
  for (const piece of pieces) {
    const n = piece.length;
    let found = -1;
    for (let i = start; i <= reading.length - n; i++) {
      if (piece.every((w, j) => reading[i + j] === w)) { found = i; break; }
    }
    if (found < 0) return false;
    start = found + n;
  }
  return true;
}

/** One place of a quote found inside one bullet's words. */
export function placeIn(place: string, bullet: readonly string[]): boolean {
  const pieces = place.split(GAP).map(words).filter((w) => w.length > 0);
  return pieces.length > 0 && inOrder(pieces, bullet);
}

/** A quote's places, each with words. */
export function placesOf(quote: string): string[] {
  return quote.split(PLACES).filter((p) => words(p).length > 0);
}

// --------------------------------------------------------------- the proofs

/** Every printed bullet in print order: its key and text. A bullet the bank no longer holds has no text. */
export function printed(page: PageView | null): { key: string; text: string | null }[] {
  const out: { key: string; text: string | null }[] = [];
  for (const s of page?.sections ?? []) for (const r of s.roles) for (const b of r.bullets) out.push({ key: b.key, text: b.text });
  return out;
}

/** The bullets whose words hold one of the quote's places, in print order. */
export function quotedBullets(quote: string, page: PageView | null): string[] {
  const places = placesOf(quote);
  if (places.length === 0) return [];
  const out: string[] = [];
  for (const b of printed(page)) {
    if (b.text === null || out.includes(b.key)) continue;
    const read = words(b.text);
    if (places.some((p) => placeIn(p, read))) out.push(b.key);
  }
  return out;
}

const same = (a: string, b: string) => words(a).join(" ") === words(b).join(" ");

/** The bullets a fix is about that the page prints: its full texts the page prints, else what its quote names. */
export function fixBullets(fix: Pick<CardFix, "do" | "full" | "bullet">, page: PageView | null): string[] {
  const all = printed(page).filter((b) => b.text !== null);
  const full = fix.full.flatMap((f) => all.filter((b) => same(b.text!, f.text)).map((b) => b.key));
  if (fix.full.length > 0) return [...new Set(full)];
  return quotedBullets(fix.bullet, page);
}

export type List = "required" | "preferred";

/** `i`, the row's place in its list: two requirements with the same words are two rows. */
export const requirementId = (list: List, q: Pick<Requirement, "requirement">, i: number): string => `${list}:${i}:${q.requirement}`;
export const fixId = (f: Pick<CardFix, "do" | "bullet">): string => `${f.do}:${f.bullet}`;

/** What proves what on this page. */
export interface Proofs {
  /** A requirement's id to the bullets that prove it, in print order; only those with one. */
  readonly requirements: ReadonlyMap<string, readonly string[]>;
  /** A fix's id to the printed bullets it is about; only those with one. */
  readonly fixes: ReadonlyMap<string, readonly string[]>;
  /** A bullet's key to the requirements it proves. */
  readonly byBullet: ReadonlyMap<string, readonly string[]>;
  /** A bullet's key to its printed text. */
  readonly text: ReadonlyMap<string, string>;
}

export const NO_PROOFS: Proofs = { requirements: new Map(), fixes: new Map(), byBullet: new Map(), text: new Map() };

/** The proofs of a review's requirements and fixes on the page the read holds. A requirement the review places
 * anywhere but a bullet proves through no bullet. */
export function proofsOf(card: Card | null, page: PageView | null): Proofs {
  if (card === null || page === null) return NO_PROOFS;
  const requirements = new Map<string, string[]>();
  const byBullet = new Map<string, string[]>();
  for (const [list, rows] of [["required", card.required], ["preferred", card.preferred]] as const) {
    for (const [i, q] of rows.entries()) {
      if (q.where !== "a bullet" || !q.evidence) continue;
      const keys = quotedBullets(q.evidence, page);
      if (keys.length === 0) continue;
      const id = requirementId(list, q, i);
      requirements.set(id, keys);
      for (const k of keys) byBullet.set(k, [...(byBullet.get(k) ?? []), id]);
    }
  }
  const fixes = new Map<string, string[]>();
  for (const f of card.fixes) {
    const keys = fixBullets(f, page);
    if (keys.length > 0) fixes.set(fixId(f), keys);
  }
  const text = new Map<string, string>();
  for (const b of printed(page)) if (b.text !== null && !text.has(b.key)) text.set(b.key, b.text);
  return { requirements, fixes, byBullet, text };
}

/** The bullets a target marks on the page. */
export function bulletsOf(target: Target | null, proofs: Proofs): readonly string[] {
  if (target === null) return [];
  switch (target.kind) {
    case "requirement": return proofs.requirements.get(target.id) ?? [];
    case "fix": return proofs.fixes.get(target.id) ?? [];
    default: return proofs.byBullet.has(target.id) ? [target.id] : [];   // a bullet that proves nothing marks nothing
  }
}

/** What a target marks: its bullets on the page, and in the pane the requirements a bullet proves, or the row itself. */
export interface Marks {
  readonly bullets: ReadonlySet<string>;
  readonly requirements: ReadonlySet<string>;
  readonly fixes: ReadonlySet<string>;
}

export function marksOf(target: Target | null, proofs: Proofs): Marks {
  const bullets = new Set(bulletsOf(target, proofs));
  const requirements = new Set<string>();
  const fixes = new Set<string>();
  if (target?.kind === "requirement" && bullets.size > 0) requirements.add(target.id);
  if (target?.kind === "fix" && bullets.size > 0) fixes.add(target.id);
  if (target?.kind === "bullet") for (const id of proofs.byBullet.get(target.id) ?? []) requirements.add(id);
  return { bullets, requirements, fixes };
}

// --------------------------------------------------------------- the words

export const HINT_WIDE = "Point at a requirement or a fix to mark its bullet on the page. Click or press Enter to keep it marked.";
export const HINT_NARROW = "Tap a requirement or a fix to read the bullet that proves it.";
export const SHEET_REQUIREMENT = "The bullet that proves it";
export const SHEET_REQUIREMENTS = "The bullets that prove it";
export const SHEET_FIX = "The bullet this fix is about";
export const SHOW_ON_PAGE = "Show it on the page";
export const NOT_MARKED = "Its words weren't found once in the PDF's text, so it isn't marked on the page.";
export const PINNED = "Marked on the page until you pick another. Click it again to clear it.";

/** The sheet's title for a target and its bullets. */
export function sheetTitle(kind: TargetKind, n: number): string {
  if (kind === "fix") return SHEET_FIX;
  return n === 1 ? SHEET_REQUIREMENT : SHEET_REQUIREMENTS;
}
