// Implements docs/architecture.md §6 (Proof, the new interface: You; docs/console/you.md). The You page's words and
// the little it works out, with no React: each item's name for its "This is wrong" note (the API's `profile:<key>`,
// `answer:<id>`, `project:<id>` and `fact:<id>`), a value as it is drawn, a note's date, and the notes beside an item,
// the read's own and the ones the user just kept, one each.

import type { components } from "../../api/schema";
import { localTime } from "../../kit/time";

export type ProfileField = components["schemas"]["ProfileField"];
export type SavedAnswer = components["schemas"]["SavedAnswer"];
export type LedgerProject = components["schemas"]["LedgerProject"];
export type LedgerFact = components["schemas"]["LedgerFact"];
export type ItemNote = components["schemas"]["ItemNote"];

/** An item on the page as the notes route names it, and its name in words for the dialog's title. */
export interface Item {
  readonly item: string;
  readonly said: string;
}

export const profileItem = (f: ProfileField): Item => ({ item: `profile:${f.key}`, said: `Your ${f.label.toLowerCase()}` });
export const answerItem = (a: SavedAnswer): Item => ({
  item: `answer:${a.id}`, said: a.question ? `Your saved answer to "${a.question}"` : "This saved answer",
});
export const projectItem = (p: LedgerProject): Item => ({ item: `project:${p.id}`, said: p.name ?? `Project ${p.id}` });
export const factItem = (f: LedgerFact): Item => ({ item: `fact:${f.id}`, said: `Fact ${f.id}` });

export const WRONG = "This is wrong";
export const NOTE_LABEL = "What is wrong";
export const NOTE_HINT = "Kept beside the item and shown in Watch until you clear it. Nothing in config/ changes.";
export const KEEP = "Keep the note";
export const KEPT = "Note kept. It shows in Watch until you clear it.";
export const BLANK = "A note needs some text.";
export const PROFILE_HEAD = "Profile";
export const PROFILE_LINE = "Each field the forms are answered with.";
export const ANSWERS_HEAD = "Saved answers";
export const ANSWERS_LINE = "The answers forms get, and where each came from.";
export const FACTS_HEAD = "Facts";
export const FACTS_LINE = "Each project in the ledger, the facts the pages are built from.";
export const NO_PROJECTS = "The ledger holds no project.";
export const NO_FACTS = "No facts recorded.";
export const NONE = "None";

export const dialogTitle = (item: Item): string => `What is wrong with ${item.said.charAt(0).toLowerCase()}${item.said.slice(1)}?`;

/** A value as a form gets it: a list joined with commas. */
export function valueWords(value: ProfileField["value"]): string {
  return Array.isArray(value) ? value.join(", ") : value ?? "";
}

/** Where a saved answer was last used: the API's words, but for a use on no application, which the API words with
 * its stored time; that one reads "Last used Nov 18, 1:00 PM.", in the browser's time zone (or `timeZone`). */
export function lastUsedWords(a: Pick<SavedAnswer, "last_used" | "last_used_said">, timeZone?: string): string {
  const used = a.last_used;
  if (used === null || used.application_id !== null) return a.last_used_said;
  const at = localTime(used.at, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone);
  return at === null ? "Last used." : `Last used ${at}.`;
}

/** A note's day: "Nov 24", in the browser's time zone (or `timeZone`, for a test). */
export function noteDay(ts: string, timeZone?: string): string {
  return localTime(ts, { month: "short", day: "numeric" }, timeZone) ?? ts;
}

export const bulletsWords = (n: number): string => (n === 0 ? "No bullets in the bank" : n === 1 ? "1 bullet in the bank"
  : `${n} bullets in the bank`);
export const wordingsWords = (n: number): string => (n === 1 ? "Also confirmed for 1 other wording" :
  `Also confirmed for ${n} other wordings`);
export const limitWords = (n: number): string => `At most ${n.toLocaleString("en-US")} characters`;

/** A note the user kept on this visit, and when its reply landed, by this browser's clock. */
export interface KeptNote {
  readonly note: ItemNote;
  readonly at: number;
}

/** The kept notes a part's last read, landed at `readAt`, came before: a read that landed since holds each note the user
 * hasn't cleared, so a kept note it lacks was cleared in Watch, and none is kept past it (issue 1463). */
export function stillKept(kept: readonly KeptNote[] = [], readAt: number): ItemNote[] {
  return kept.filter((k) => k.at >= readAt).map((k) => k.note);
}

/** The notes beside an item: the read's own, then any the user kept since that the read doesn't hold yet, oldest first. */
export function notesOf(read: readonly ItemNote[], kept: readonly ItemNote[] = []): ItemNote[] {
  const ids = new Set(read.map((n) => n.id));
  return [...read, ...kept.filter((n) => !ids.has(n.id))];
}
