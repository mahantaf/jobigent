// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; docs/console/workspace.md) and
// §2.7 (rule 2: an answer comes from the user's profile, the user's saved answers or the user's own words). The Form tab's rules as plain
// functions, no React (the plan's E9, §4.3, §4.1, §4.13 and §17.3; issue 473): the form's head line, where it was read
// from and when; which question goes in Yours to do and which in Written answers to read; a draft's live count against
// its limit, in words, characters and sentences; whether Redraft and Use the earlier draft are offered and whether
// they wait; the parked fill's questions from its job; a question's close wording and its saved answer, offered and
// never applied; what the folded parts list; and what the user typed and didn't save, kept in this browser (issue 2368). Every word is the API's or this file's.

import type { ParkedField, WrittenQuestion } from "../../api/planned";
import type { components } from "../../api/schema";
import type { Read } from "./model";
import { localTime } from "../../kit/time";

// --------------------------------------------------------------- the words

export const YOURS_TO_DO = "Yours to do";
export const WRITTEN = "Written answers to read";
export const FROM_SAID = "Answered from what you already said";
export const FILLED = "Everything that gets filled";
export const ADD_TITLE = "Add your own questions";
export const PENDING_LINE = "Reading or drafting the form…";
export const EARLIER_PAGE = "Written for an earlier page.";
export const EDIT_LINE = "Edit each draft before you send it, if only one sentence.";
export const NOT_DRAFTED = "Not drafted yet.";
export const DIDNT_PASS = "Didn't pass:";
export const FLAGGED_LINE = "Still reads as a model wrote it, after the edit passes:";
export const ASKS_ABOUT = "The form asks about:";
export const FOR_YOU = "For you";
export const FOR_YOU_LINE = "The fill leaves these to you: answer them in the form, or here when a fill stops on them.";
export const AT_SUBMIT = "Yours at submit";
export const AT_SUBMIT_LINE = "Only the form takes these, when you submit: a consent is yours alone to give.";
export const NOTHING_TO_DO = "Nothing is waiting for you on this form.";
export const NO_WRITTEN = "No written answers yet.";
export const EARLIER = "The earlier draft";
export const USE_EARLIER = "Use the earlier draft";
export const EARLIER_BACK = "The earlier draft is back.";
export const REDRAFT_NOTE_MAX = 500;                  // the user's note, at most (tailor.NOTE_CHARS)
export const NOTE_LONG = `Your note is at most ${REDRAFT_NOTE_MAX} characters.`;
export const NOTE_LABEL = "Your note for this answer (optional)";
export const DRAFT_CONFIRM = "This makes one model call, on Opus, and replaces the drafts.";
// The company's notes come before the draft, a call of their own, inside the price shown (issue 2187).
export const NOTES_FIRST = "The notes on the company may be made first: one more call, counted in the price.";
export const REDRAFT_CONFIRM =
  "This makes one model call, on Opus, and replaces this draft; the one it replaces stays as the earlier draft.";
export const ADD_HELP = "A question the form asks that isn't listed here, or one you want answered anyway: one per line. " +
  "Only these are drafted; every other draft stays.";
export const ADD_CONFIRM =
  "This makes one model call, on Opus, and drafts only the questions you add; every other draft stays as it is.";
// While the form's draft hasn't started, the user's questions join it (issue 893): no call of their own.
export const ADD_JOINS = "The form's draft hasn't been sent yet: your questions join it and are drafted with the rest " +
  "when it runs, at no extra call. Every other draft stays as it is.";
export const ADD_JOINS_FREE = "No call of their own: the waiting draft drafts them.";
// Its batch request already went out without them (issue 936): that answer is used as asked, then theirs is one call.
export const ADD_AFTER_BATCH = "The form's draft was already sent in its batch without your questions: that answer is " +
  "used as it is, and once it is in, your questions are drafted on their own, one model call. Every other draft stays " +
  "as it is.";
export const NO_ADDED = "Write at least one question, one per line.";
export const NO_QUESTIONS = "Paste at least one question, one per line.";
export const PASTE_LABEL = "The form's questions";
export const COVER_TICK = "The form has a cover letter field";
export const REQUIRED_TICK = "Required on the form";
export const READING = "Reading the form.";
export const DRAFTING = "Drafting the answers.";
export const REDRAFTING = "Redrafting the answer.";
export const REMOVED = "Removed.";
export const SAVE_EDIT = "Save your edit";
export const EDIT_SAVED = "Your edit is saved";
export const ADDED_BY_YOU = "added by you";
export const KEPT_WORDING = "Kept. Your saved answer answers this wording from now on.";
export const USE_IT = "Use it here too";
export const ANSWER_FIRST = "Answer at least one question first.";
export const DRAFT_ONE = "Draft one for me";
export const SAVE_ANSWERS = "Save answers";
export const REFERS = "From the posting:";
export const PARKED_LINE = "The fill stopped on these. Answer them and it runs again with your answers.";
export const PARKED_LOADING = "Reading the questions the fill stopped on…";

export const NOT_SAVED = "Not saved yet.";
export const CANCEL_TEXT = "Cancel";
export const CHANGED_SINCE = "The answer here changed since you began";

/** "Answered 2. The fill runs again.", as the classic console says it. */
export function answeredWords(n: number): string {
  return `Answered ${n}. The fill runs again.`;
}

// --------------------------------------------------------------- the form's questions as the view gives them

/** A drafted question as the Form tab reads it: `WrittenQuestion`, and `his`, a question the user added (issue 741). */
export type Draft = WrittenQuestion & { his?: boolean };

/** A question of `flags`, `yours` or `at_submit`: its label, options, whether required, the line under a question aimed
 * at AI tools, and `name` with `his` for one the user added. */
export interface Asked {
  readonly label: string;
  readonly options?: readonly string[];
  readonly required?: boolean;
  readonly note?: string;
  readonly name?: string;
  readonly his?: boolean;
}

/** One question of the form view's `suggestions` (issue 454): its saved answer, or one close to it. */
export interface Suggested {
  readonly label: string;
  readonly group: "yours" | "drafted";
  readonly saved_answer: { answer_id: number; answer: string | null; said: string } | null;
  readonly suggestion: { answer_id: number; question: string; answer: string | null; wording: string; said: string } | null;
}

export function drafts(read: Read): Draft[] {
  return (read.form.drafted ?? []) as unknown as Draft[];
}

export function asked(list: readonly unknown[] | undefined): Asked[] {
  return (list ?? []) as Asked[];
}

export function suggestions(read: Pick<Read, "form">): Suggested[] {
  return ((read.form.suggestions ?? []) as unknown as Suggested[]).filter((s) => s && typeof s.label === "string");
}

/** The suggestion of a question, by its label. */
export function suggestionOf(read: Pick<Read, "form">, label: string): Suggested | null {
  return suggestions(read).find((s) => s.label === label) ?? null;
}

// --------------------------------------------------------------- the head line

/** "Nov 28, 9:12 AM": a stored time (SQLite's UTC, or ISO) in the browser's time zone; null when it can't be read. */
export function timeWords(at: string | null | undefined, timeZone?: string): string | null {
  return localTime(at, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone);
}

/** The form's first line: "Read from its page Nov 28, 9:12 AM: <the line>", or the line alone for a form not read. */
export function headLine(form: Read["form"], timeZone?: string): string {
  const at = timeWords(form.read_at, timeZone);
  if (form.source && form.source !== "not_read" && form.source_said && at) return `${form.source_said} ${at}: ${form.line}`;
  return form.line;
}

// --------------------------------------------------------------- the sections

/** Whether the application can still be changed here: unsent, and its posting not closed. */
export function open(read: Pick<Read, "form">): boolean {
  return !read.form.sent && !read.form.gone;
}

/** A form job still to finish: every button that starts one, and Redraft and Use the earlier draft, wait for it. */
export function busy(read: Pick<Read, "form">): boolean {
  return read.form.pending !== null && read.form.pending !== undefined;
}

/** Draft again's lines: what it does, and that the company's notes may come first while the read prices them. */
export function draftLines(read: Pick<Read, "draft_estimate">): string[] {
  return read.draft_estimate ? [DRAFT_CONFIRM, NOTES_FIRST] : [DRAFT_CONFIRM];
}

/** What a change of one answer waits for (Redraft, Use the earlier draft, Remove): a form job still to finish, or a text
 * of the form parked in Needs you, which the API refuses them for. Draft again, Read the form and the paste wait only
 * for `busy` (issue 2187). */
export function held(read: Pick<Read, "form">): boolean {
  return busy(read) || Boolean(read.form.parked);
}

/** Add and draft waits as they do, but joins a form job that hasn't started. */
export function addHeld(read: Pick<Read, "form">): boolean {
  return Boolean(read.form.parked) || (busy(read) && !joins(read));
}

/** The parked text's line, as the API words it; null with none. */
export function parkedLine(read: Pick<Read, "form">): string | null {
  return read.form.parked?.said ?? null;
}

/** A form job that hasn't started (queued, held, or waiting for its batch): Add and draft joins it (issue 893). */
export function joins(read: Pick<Read, "form">): boolean {
  return Boolean(read.form.pending?.joins);
}

/** The form job's line, by its state, as the API words it (issue 893); null with none. */
export function pendingLine(read: Pick<Read, "form">): string | null {
  const p = read.form.pending;
  return p === null || p === undefined ? null : p.said || PENDING_LINE;
}

/** A joined draft whose batch request already went out (issue 936): the user's questions are drafted after it, one call. */
export function joinsAfter(read: Pick<Read, "form">): boolean {
  return joins(read) && Boolean(read.form.pending?.asked);
}

/** Add and draft's confirmation: its own call, the waiting draft it joins (issue 893), or the call after its batch
 * (issue 936). */
export function addLines(read: Pick<Read, "form">): string[] {
  if (!joins(read)) return [ADD_CONFIRM];
  return [joinsAfter(read) ? ADD_AFTER_BATCH : ADD_JOINS];
}

/** Which section a drafted question is drawn in: YC's card above the line, Yours to do (left to the user by the writer, or
 * not drafted and not answered by the user), or Written answers to read (a draft, or the user's own text). */
export function sectionOf(q: Draft): "yc" | "yours" | "written" {
  if (q.standard === "ycombinator") return "yc";
  if (q.state === "manual") return "yours";
  return q.text === null && !q.edit ? "yours" : "written";
}

/** The form's drafted questions by section, each in the form's order. */
export function bySection(read: Read): { yc: Draft[]; yours: Draft[]; written: Draft[] } {
  const out = { yc: [] as Draft[], yours: [] as Draft[], written: [] as Draft[] };
  for (const q of drafts(read)) out[sectionOf(q)].push(q);
  return out;
}

/** Redraft and Use the earlier draft are offered only on an unsent application whose posting is open. */
export function redoes(read: Pick<Read, "form">): boolean {
  return open(read);
}

// --------------------------------------------------------------- the live count against the limit

export type Unit = "words" | "characters" | "sentences";

/** One cap of a limit: its unit, its least (or null) and its most. */
export interface Cap {
  readonly unit: Unit;
  readonly min: number | null;
  readonly max: number;
}

/** The caps a limit line states, as the form view words it ("at most 500 characters", "250 to 300 words", "1 to 2
 * sentences, at most 50 words", "no limit stated, drafted to at most 150 words"). */
export function capsOf(limit: string | null | undefined): Cap[] {
  if (!limit) return [];
  const caps: Cap[] = [];
  const rx = /(?:(\d+) to |at most )?(\d+) (words?|characters?|sentences?)\b/g;
  for (const m of limit.matchAll(rx)) {
    const unit = (m[3]!.endsWith("s") ? m[3] : `${m[3]}s`) as Unit;
    if (caps.some((c) => c.unit === unit)) continue;
    caps.push({ unit, min: m[1] !== undefined ? Number(m[1]) : null, max: Number(m[2]) });
  }
  return caps;
}

/** A text's words, counted as the server counts them: runs of characters between spaces. */
export function wordCount(text: string): number {
  return text.trim() ? text.trim().split(/\s+/).length : 0;
}

const ANSWER_END = /[.!?]+["'”’)\]]*(?=\s|$)/g;
const NOT_AN_END = /(?:^|[\s(])(?:e\.g|i\.e|etc|vs|approx|Mr|Mrs|Ms|Dr|Inc|Ltd|Jr|Sr|St|No|[A-Za-z](?:\.[A-Za-z])*)$/;

/** A text's sentences, as tailor.sentence_count counts them: a full stop, a question mark or an exclamation mark
 * before a space or the end, never a full stop closing an abbreviation or an initial (U.S.), and text after the last
 * end counts as one more. */
export function sentenceCount(text: string): number {
  let ends = 0;
  let last = 0;
  for (const m of text.matchAll(ANSWER_END)) {
    if (m[0].startsWith(".") && NOT_AN_END.test(text.slice(0, m.index))) continue;
    ends += 1;
    last = m.index! + m[0].length;
  }
  return ends + (text.slice(last).trim() ? 1 : 0);
}

export function countOf(text: string, unit: Unit): number {
  return unit === "words" ? wordCount(text) : unit === "characters" ? text.length : sentenceCount(text);
}

function unitWord(unit: Unit, n: number): string {
  return n === 1 ? unit.slice(0, -1) : unit;
}

/** The live count of a box against its limit, one part a cap: "142 of at most 150 words", "262 of 250 to 300 words";
 * with no cap, the words alone. `over` holds when any cap is broken. */
export function liveCount(text: string, limit: string | null | undefined): { said: string; over: boolean } {
  const caps = capsOf(limit);
  if (!caps.length) {
    const n = wordCount(text);
    return { said: `${n} ${unitWord("words", n)}`, over: false };
  }
  let over = false;
  const parts = caps.map((c) => {
    const n = countOf(text, c.unit);
    if (n > c.max || (c.min !== null && n > 0 && n < c.min)) over = true;
    const span = c.min !== null ? `${c.min} to ${c.max}` : `at most ${c.max}`;
    return `${n} of ${span} ${c.unit}`;
  });
  return { said: parts.join(", "), over };
}

/** A draft's text as its box starts: the user's edit where the user made one, else the draft. */
export function boxText(q: Draft): string {
  return q.edit?.text ?? q.text ?? "";
}

// --------------------------------------------------------------- the parked fill

export type { ParkedField };

/** The parked fill job on the page, or null: the one form job that waits in Needs you for the user's answers. */
export function parkedFill(read: Pick<Read, "jobs">): number | null {
  return read.jobs.find((j) => j.kind === "fill_application" && j.state === "needs_input")?.id ?? null;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

const textOf = (value: unknown): string | null => (typeof value === "string" ? value : null);

/** The fields a parked job asks for, from its `result`: each of `detail.fields`, else the one field it names. The
 * contract leaves `result` open, so it is narrowed here, key by key, and no caller casts it (issue 1460). */
export function parkedFields(job: Pick<components["schemas"]["Job"], "result"> | null | undefined): ParkedField[] {
  const result = job?.result;
  if (!isObject(result)) return [];
  const detail = isObject(result.detail) ? result.detail : {};
  const listed = (Array.isArray(detail.fields) ? detail.fields : [])
    .filter((f): f is ParkedField => isObject(f) && typeof f.name === "string");
  if (listed.length) return listed;
  const name = textOf(result.field);
  if (!name) return [];
  return [{ name, label: textOf(detail.label) ?? name, kind: textOf(detail.kind),
            options: Array.isArray(detail.options) ? detail.options.filter((o) => typeof o === "string") : null,
            why: textOf(detail.why) }];
}

/** Whether a parked field is a written question: one the form drafts, or a box of text. */
export function isWritten(field: ParkedField, read: Read | undefined): boolean {
  if (read && drafts(read).some((q) => q.name === field.name)) return true;
  return field.kind === "textarea";
}

/** The drafted question a parked field is, when it is one: Draft one for me redrafts it, and its limit counts. */
export function draftOf(field: ParkedField, read: Read | undefined): Draft | null {
  return read ? drafts(read).find((q) => q.name === field.name) ?? null : null;
}

/** Yours to do without the questions a parked fill names, which its answers card draws (issue 1129): a question is the
 * same field by its name, else by its label, so none is drawn twice while the fill is parked. */
export function withoutParked<T extends { readonly name?: string | null; readonly label: string }>(
  list: readonly T[], fields: readonly Pick<ParkedField, "name" | "label">[],
): T[] {
  if (!fields.length) return [...list];
  const names = new Set(fields.map((f) => f.name));
  const labels = new Set(fields.map((f) => f.label));
  return list.filter((q) => !(q.name && names.has(q.name)) && !labels.has(q.label));
}

/** The answers Save answers sends: each box the user filled, trimmed, by its field's name; a blank one is left out. */
export function answersOf(values: Readonly<Record<string, string>>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [name, value] of Object.entries(values)) if (value.trim()) out[name] = value.trim();
  return out;
}

// --------------------------------------------------------------- the folded parts

/** What was answered from what the user already said: each question the user's saved answer answers, with its words. */
export function fromSaid(read: Pick<Read, "form">): { label: string; answer: string | null; said: string }[] {
  return suggestions(read).filter((s) => s.saved_answer)
    .map((s) => ({ label: s.label, answer: s.saved_answer!.answer, said: s.saved_answer!.said }));
}

/** Everything that gets filled: the profile's usual fields as a count, then each written question and what fills it. */
export function filledList(read: Read): { usual: string | null; rows: { label: string; by: string }[] } {
  const n = read.form.counts?.usual ?? 0;
  const usual = n ? `${n} usual ${n === 1 ? "field" : "fields"} your profile answers.` : null;
  const rows = drafts(read).filter((q) => q.state !== "manual").map((q) => ({
    label: q.label,
    by: q.edit ? "Your edit." : q.text !== null ? "The draft." : "Nothing yet.",
  }));
  return { usual, rows };
}

// --------------------------------------------------------------- what the user typed and didn't save (issue 2368)

/** Every key of it in this browser: `proof-form.<application>.<box>`. */
export const KEPT_KEY = "proof-form";

/** A box's unsaved text, and what the box held when the user began it, so a saved answer that changed since is seen. */
export interface KeptText {
  readonly text: string;
  readonly base: string;
}

/** Whose boxes they are: an application's id, or `job-<id>` for a parked fill that names no application. */
export type KeptScope = number | string;

/** The box of a question's answer, one wherever the question is drawn. Its label is in it: a new paste names its first
 * question `pasted_1` again, and one question's words never show under another. */
export function answerBox(q: { readonly name: string; readonly label: string }): string {
  return `answer:${q.name}:${q.label}`;
}

/** The box of Redraft's note for a question. */
export function noteBox(q: { readonly name: string; readonly label: string }): string {
  return `note:${q.name}:${q.label}`;
}

export const PASTE_BOX = "paste";
export const PASTE_COVER = "paste-cover";
export const ADD_BOX = "add";
export const ADD_REQUIRED = "add-required";

/** What the browser refused to store, for as long as the app is open. */
const inMemory = new Map<string, string>();
const watchers = new Set<() => void>();
let version = 0;

function browserStore(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function changed(): void {
  version += 1;
  for (const tell of [...watchers]) tell();
}

function changedElsewhere(event: StorageEvent): void {
  if (event.key === null || event.key.startsWith(`${KEPT_KEY}.`)) changed();
}

/** Tells `tell` of each change to the kept texts, another tab's included; returns what stops it. */
export function watchKept(tell: () => void): () => void {
  if (!watchers.size) window.addEventListener("storage", changedElsewhere);
  watchers.add(tell);
  return () => {
    watchers.delete(tell);
    if (!watchers.size) window.removeEventListener("storage", changedElsewhere);
  };
}

export function keptVersion(): number {
  return version;
}

const keyOf = (scope: KeptScope, box: string) => `${KEPT_KEY}.${scope}.${box}`;

/** A box's unsaved text, or null with none. */
export function keptOf(scope: KeptScope, box: string): KeptText | null {
  const key = keyOf(scope, box);
  try {
    const kept: unknown = JSON.parse(inMemory.get(key) ?? browserStore()?.getItem(key) ?? "null");
    return isObject(kept) && typeof kept.text === "string" && typeof kept.base === "string"
      ? { text: kept.text, base: kept.base } : null;
  } catch {
    return null;
  }
}

function keep(scope: KeptScope, box: string, kept: KeptText): void {
  const key = keyOf(scope, box);
  const value = JSON.stringify(kept);
  inMemory.set(key, value);
  try {
    const store = browserStore();
    if (store !== null) {
      store.setItem(key, value);
      inMemory.delete(key);
    }
  } catch {
    // storage refused or full: kept in memory
  }
  changed();
}

function forget(keys: readonly string[]): void {
  for (const key of keys) {
    inMemory.delete(key);
    try {
      browserStore()?.removeItem(key);
    } catch {
      // storage refused: nothing is stored
    }
  }
  if (keys.length) changed();
}

export function dropKept(scope: KeptScope, box: string): void {
  forget([keyOf(scope, box)]);
}

/** The user typed `text` in a box that holds `now` when nothing is unsaved: kept, or dropped once it is `now` again. */
export function typeKept(scope: KeptScope, box: string, text: string, now: string): void {
  if (text === now) dropKept(scope, box);
  else keep(scope, box, { text, base: keptOf(scope, box)?.base ?? now });
}

/** The API took `text` from a box: dropped, unless the user typed on meanwhile, whose text then starts from what was saved. */
export function savedKept(scope: KeptScope, box: string, text: string): void {
  const kept = keptOf(scope, box);
  if (kept === null) return;
  if (kept.text === text) dropKept(scope, box);
  else keep(scope, box, { text: kept.text, base: text });
}

/** Drops every unsaved text of an application: it was sent. */
export function dropAllKept(scope: KeptScope): void {
  const prefix = keyOf(scope, "");
  let stored: string[] = [];
  try {
    stored = Object.keys(browserStore() ?? {});
  } catch {
    // storage refused: only memory holds any
  }
  forget([...new Set([...stored, ...inMemory.keys()])].filter((key) => key.startsWith(prefix)));
}
