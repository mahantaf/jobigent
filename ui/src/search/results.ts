// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Search's
// results, with no React (the plan's §4.12). What the page knows: the pages and their tabs, the things to do, the
// places for money, every setting (settings.ts names them), and Tonight's rows; and what the server found, GET
// /api/search's companies, applications and postings (issue 999) and its groups, everything else the user keeps, each row with
// the piece of text it was found in (issue 1911). One function, `match`, says how well a name answers
// the words typed, for the page's items and the server's rows alike (issue 1896): exactly, by its start, by a word's
// start, by its initials, inside it, by another word it is known by, or with a letter or two wrong. `find` puts the best
// over all kinds first, then the rest in groups, at most five a group, and last "Search postings for ...".

import type { components } from "../api/schema";
import { DESTINATIONS, MORE } from "../frame/nav";
import { TABS as POSTINGS_TABS, type Tab as PostingsTab } from "../pages/postings/model";

type Tonight = components["schemas"]["Tonight"];
export type Found = components["schemas"]["Search"];

export type Group = "Go to" | "Do" | "Settings and money" | "Companies" | "Pages and applications" | "Postings"
  | "Resume pages" | "Saved answers" | "Notes" | "Stories and topics" | "Profile, facts and bullets" | "Notifications"
  | "Failed and waiting jobs" | "Company pages" | "Search";

/** What an item does when chosen: open an address, one of Postings' tabs with it, open Add on a tab, or one of the
 * frame's own. */
export type Run =
  | { readonly go: string; readonly tab?: PostingsTab }
  | { readonly add: "posting" | "company" | "paste" | "poll" }
  | { readonly frame: "theme" | "keys" | "bell" };

export interface Item {
  readonly group: Group;
  readonly label: string;
  /** More words it is found by. */
  readonly words?: string;
  /** A short note on its right: a page's step, a posting's verdict. */
  readonly note?: string;
  readonly run: Run;
  /** The server's row it is, where its address doesn't say: a note and its application open the same place. */
  readonly id?: string;
  /** Its second line: the piece of its text that holds the words, or the state that was asked. */
  readonly said?: string;
  /** Found by a word that names its state: "turned down", "sent last week". */
  readonly byState?: boolean;
}

const PAGE_WORDS: Readonly<Record<string, string>> = {
  tonight: "evening queue needs ready today home",
  postings: "found jobs roles list added rules stopped",
  applications: "sent outcome screen interview turned down rejected rejection offer",
  insights: "funnel stats kinds charts piles",
  activity: "spend spent budget cost money credit price running worker night nightly lanes last",
  you: "profile answers facts saved demographics",
  settings: "policy limit knobs models engines poller advanced",
  notifications: "bell alerts unread new needs waiting parked submit messages",   // only what needs the user (issue 1084)
};

/** Insights' tabs, as ui/src/pages/insights/model.ts names them; its module isn't loaded for them. */
export const INSIGHTS_TABS = [{ key: "funnel", label: "Funnel" }, { key: "kinds", label: "By kind of role" }] as const;

/** The pages, each by its name and its words. */
export const PAGES: readonly Item[] = [...DESTINATIONS, ...MORE.filter((d) => !DESTINATIONS.includes(d))].map((d) => ({
  group: "Go to" as const, label: d.label, words: PAGE_WORDS[d.part] ?? "", run: { go: d.to },
}));

/** The pages' tabs. Postings keeps its tab in the browser, not in its address, so its run names the tab too. */
export const PAGE_TABS: readonly Item[] = [
  ...POSTINGS_TABS.map((t): Item => ({ group: "Go to", label: `Postings: ${t.label}`, words: "tab",
                                       run: { go: "/postings", tab: t.key } })),
  ...INSIGHTS_TABS.map((t): Item => ({ group: "Go to", label: `Insights: ${t.label}`, words: "tab",
                                       run: { go: `/insights/${t.key}` } })),
];

export const ACTIONS: readonly Item[] = [
  { group: "Do", label: "Add a posting", words: "new link job description", run: { add: "posting" } },
  { group: "Do", label: "Add a company", words: "new board careers follow search link", run: { add: "company" } },
  { group: "Do", label: "Tailor from a pasted description", words: "paste resume page", run: { add: "paste" } },
  { group: "Do", label: "Run the poll now", words: "poll boards fetch new postings", run: { add: "poll" } },
  { group: "Do", label: "Switch theme", words: "dark light mode", run: { frame: "theme" } },
  { group: "Do", label: "Keyboard shortcuts", words: "keys help", run: { frame: "keys" } },
  // Issue 477: the bell's menu, as N opens it.
  { group: "Do", label: "See the newest notifications", words: "bell alerts unread new notifications menu",
    note: "N", run: { frame: "bell" } },
];

/** The places for money, the app and the user's answers that are no setting of their own. */
export const PLACES: readonly Item[] = [
  { group: "Settings and money", label: "Spent today, the day's limit and cost by step",
    words: "spend spent budget cost money credit price limit ceiling overdraft", run: { go: "/activity" } },
  { group: "Settings and money", label: "Tonight's run: Nightly, its hours and its budget",
    words: "nightly night overnight budget hours window switch half price", run: { go: "/activity" } },
  { group: "Settings and money", label: "Put the app on your phone",
    words: "install phone iphone home screen app", run: { go: "/settings" } },
  { group: "Settings and money", label: "Saved answers and your profile",
    words: "answers sponsorship salary profile facts", run: { go: "/you" } },
];

function named(row: { readonly company: string | null; readonly title: string | null }): string {
  return [row.company, row.title].filter(Boolean).join(": ") || "A posting";
}

/** A page's note while it has no review, in place of its score (issue 2066). */
const NOT_REVIEWED = "not reviewed";

/** Tonight's rows as applications (a row with a page opens its workspace) and postings (the rest open the posting),
 * each once. */
export function fromTonight(tonight: Tonight | undefined): { pages: Item[]; postings: Item[] } {
  if (tonight === undefined) return { pages: [], postings: [] };
  const seen = new Set<number>();
  const pages: Item[] = [];
  const postings: Item[] = [];
  for (const row of [...tonight.ready, ...tonight.almost, ...tonight.moving, ...tonight.to_tailor, ...tonight.to_look]) {
    if (seen.has(row.id)) continue;
    seen.add(row.id);
    const words = [row.location ?? "", row.role_kind ?? ""].join(" ");
    if (row.application_id !== null && row.resume_path !== null) {
      const note = row.review_score !== null ? `page ${row.review_score.toFixed(1)}` : NOT_REVIEWED;
      pages.push({ group: "Pages and applications", label: named(row), words, note,
                   run: { go: `/page/${row.application_id}/review` } });
    } else {
      postings.push({ group: "Postings", label: named(row), words, note: row.triage_verdict ?? "not read yet",
                      run: { go: `/postings/${row.id}` } });
    }
  }
  return { pages, postings };
}

const OUTCOME_WORDS: Readonly<Record<string, string>> = {
  pending: "pending", screen: "screen", onsite: "onsite", offer: "offer", turned_down: "turned down",
};

function counted(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** Where a company's row leads and what it says. Applications lists what was sent or filled, so a company whose pages were
 * never sent opens its one page, or its postings when it has more: never an empty list. The reply puts
 * sent applications first. */
function companyRow(c: Found["companies"][number], found: Found): Pick<Item, "note" | "run"> {
  const name = encodeURIComponent(c.name);
  if (c.applications === 0) return { note: counted(c.postings, "posting", "postings"), run: { go: `/postings?q=${name}` } };
  const its = found.applications.filter((a) => a.company === c.name);
  if (its.length === 0 || its.some((a) => a.submitted_at !== null || a.submit_mode === "parked")) {
    return { note: counted(c.applications, "application", "applications"), run: { go: `/applications?q=${name}` } };
  }
  return { note: `${counted(c.applications, "page", "pages")}, not sent`,
           run: { go: c.applications === 1 ? `/page/${its[0]!.id}/review` : `/postings?q=${name}` } };
}

const IN_ITS_TEXT = " · in its text";

/** The whole search's rows as items (issue 999): a company opens its applications when one was sent or filled, else its
 * page or its postings (companyRow); a sent or filled application opens its detail on Applications, any other its workspace's
 * Review tab; a posting opens its drawer on Postings. A row found only in its text says so in its note. */
export function fromSearch(found: Found): { companies: Item[]; pages: Item[]; postings: Item[] } {
  const byText = (matched: string) => (matched === "text" ? IN_ITS_TEXT : "");
  const companies = found.companies.map((c): Item => ({
    group: "Companies", label: c.name, ...companyRow(c, found),
  }));
  const pages = found.applications.map((a): Item => {
    const sent = a.submitted_at !== null;
    const filled = !sent && a.submit_mode === "parked";
    const note = sent ? `sent · ${OUTCOME_WORDS[a.outcome] ?? a.outcome}` : filled ? "filled"
      : a.review_score !== null ? `page ${a.review_score.toFixed(1)}` : NOT_REVIEWED;
    return { group: "Pages and applications", label: named(a), note: note + byText(a.matched),
             run: { go: sent || filled ? `/applications?open=${a.id}` : `/page/${a.id}/review` } };
  });
  const postings = found.postings.map((p): Item => ({
    group: "Postings", label: named(p),
    note: (p.verdict ?? "not read yet") + (p.archived ? " · archived" : "") + byText(p.matched),
    run: { go: `/postings/${p.id}` },
  }));
  return { companies, pages, postings };
}

type FoundGroup = Found["groups"][number];
type FoundRow = FoundGroup["rows"][number];

/** The heading each of the reply's groups goes under. */
export const HEADINGS: Readonly<Record<FoundGroup["kind"], Group>> = {
  company: "Companies", application: "Pages and applications", posting: "Postings", answer: "Saved answers", note: "Notes",
  page: "Company pages", resume: "Resume pages", story: "Stories and topics", fact: "Profile, facts and bullets",
  notification: "Notifications", job: "Failed and waiting jobs",
};

/** What a row's text is, on its right, where the heading leaves it open. */
const FIELD_NOTES: Partial<Record<FoundRow["field"], string>> = {
  cover_letter: "cover letter", draft: "form answer", sent: "sent answer", profile: "profile", project: "project",
  fact: "fact", bullet: "bullet", story: "story", topic: "topic",
};

function foundItem(kind: FoundGroup["kind"], row: FoundRow): Item {
  const said = row.snippet.map((piece) => piece.text).join("").trim();
  const label = [row.company, row.title].filter(Boolean).join(": ") || said || HEADINGS[kind];
  const note = FIELD_NOTES[row.field];
  return { group: HEADINGS[kind], label, run: { go: row.open }, ...(note === undefined ? {} : { note }),
           ...(row.kind === "application" || row.kind === "posting" || row.kind === "company" ? {} : { id: `${row.kind} ${row.id}` }),
           ...(said && said !== label ? { said } : {}),
           ...(row.matched === "state" ? { byState: true } : {}) };
}

/** The reply's groups as items (issue 1911). A company, an application or a posting found by its name alone needs no
 * second line; one found by its text or its state shows it. */
export function fromGroups(found: Found): Item[] {
  return found.groups.flatMap(({ kind, rows }) => rows.map((row) => {
    const { said, ...item } = foundItem(kind, row);
    const named = item.id === undefined && (row.matched === "name" || row.matched === "typo");
    return said === undefined || named ? item : { ...item, said };
  }));
}

/** The whole search's rows, each once: those with their outcome, verdict or count take the second line and the place of
 * the same row of the groups, and the groups' others follow; what a word names the state of comes first. */
function everyRow(found: Found): Item[] {
  const { companies, pages, postings } = fromSearch(found);
  const more = new Map(fromGroups(found).map((item) => [keyOf(item), item]));
  const known = [...companies, ...pages, ...postings].map((item): Item => {
    const same = more.get(keyOf(item));
    more.delete(keyOf(item));
    if (same?.said === undefined) return item;
    const note = item.note?.replace(IN_ITS_TEXT, "");               // its second line shows the text
    return { ...item, ...(note === undefined ? {} : { note }), run: same.run, said: same.said, ...(same.byState ? { byState: true } : {}) };
  });
  const all = [...known, ...more.values()];
  return [...all.filter((item) => item.byState), ...all.filter((item) => !item.byState)];
}

/** Whether a reply of GET /api/search answers the words on screen: an older reply, of other words, never shows. */
export function answers(found: Found | undefined, query: string): found is Found {
  return found !== undefined && found.q.trim().toLowerCase() === query.trim().toLowerCase();
}

// --------------------------------------------------------------- how a name answers the words (issue 1896)

/** How a word matches, the best first; a row's is its worst word's. */
export const EXACT = 0;
export const START = 1;
export const WORD_START = 2;
export const INITIALS = 3;
export const INSIDE = 4;
/** By the words it is also found by, a setting's line or a note, not its name. */
export const KNOWN_AS = 5;
export const TYPO = 6;
/** The server found it where the page can't see: in a posting's description or the user's notes. */
export const IN_TEXT = 7;

interface Name {
  /** Lower case, with no accents. */
  readonly text: string;
  readonly words: readonly { readonly from: number; readonly text: string }[];
}

function fold(name: string): Name {
  const text = name.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  return { text, words: [...text.matchAll(/[\p{L}\p{N}]+/gu)].map((w) => ({ from: w.index, text: w[0] })) };
}

/** The words as `match` reads them, one space between: what two searches must share to be the same words. */
export function plainWords(query: string): string {
  return fold(query).text.trim().replace(/\s+/g, " ");
}

/** How many letters are wrong, missing, added or swapped between two words; past `most`, more than `most`. */
export function lettersOff(a: string, b: string, most: number): number {
  if (Math.abs(a.length - b.length) > most) return most + 1;
  let before: number[] = [];
  let last = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i += 1) {
    const row = [i];
    for (let j = 1; j <= b.length; j += 1) {
      let off = Math.min(last[j]! + 1, row[j - 1]! + 1, last[j - 1]! + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) off = Math.min(off, before[j - 2]! + 1);
      row.push(off);
    }
    before = last;
    last = row;
  }
  return last[b.length]!;
}

/** Letters a typed word may have wrong: none under four or with a digit in it, one from four, two from eight. */
export function lettersAllowed(word: string): number {
  return !/^\p{L}{4,}$/u.test(word) ? 0 : word.length < 8 ? 1 : 2;
}

/** Whether a word of the name starts with `typed`. */
function startsWord(name: Name, typed: string): boolean {
  return name.words.some((w) => name.text.startsWith(typed, w.from));
}

function matchWord(name: Name, also: Name, typed: string): number | null {
  if (name.text === typed) return EXACT;
  if (name.text.startsWith(typed)) return START;
  if (startsWord(name, typed)) return WORD_START;
  if (typed.length > 1 && name.words.map((w) => w.text[0]).join("").includes(typed)) return INITIALS;
  if (name.text.includes(typed)) return INSIDE;
  if (startsWord(also, typed)) return KNOWN_AS;
  const allowed = lettersAllowed(typed);
  return allowed > 0 && name.words.some((w) => lettersOff(typed, w.text, allowed) <= allowed) ? TYPO : null;
}

/** How well an item answers the words: the words together where its name is them or starts with them, else each word by
 * itself, the worst one deciding; null when any word isn't found. */
export function match(item: Item, query: string): number | null {
  const typed = plainWords(query);
  if (!typed) return null;
  const name = fold(item.label);
  const also = fold(`${item.words ?? ""} ${item.note ?? ""}`);
  const whole = matchWord(name, also, typed);
  if (whole !== null && whole <= START) return whole;
  let rank = EXACT;
  for (const word of typed.split(" ")) {
    const one = matchWord(name, also, word);
    if (one === null) return null;
    rank = Math.max(rank, one);
  }
  return rank;
}

// --------------------------------------------------------------- what the bar shows

/** What makes two items the same: the application or the posting they open, else their name and what they do. An
 * application opens in its workspace from Tonight and may open on Applications from the server. */
export function keyOf(item: Item): string {
  if (item.id !== undefined) return item.id;
  const go = "go" in item.run ? item.run.go : "";
  const application = /^\/page\/(\d+)\/|^\/applications\?open=(\d+)$/.exec(go);
  if (application) return `application ${application[1] ?? application[2]}`;
  return /^\/postings\/\d+$/.test(go) ? go : `${item.label} ${JSON.stringify(item.run)}`;
}

export interface Row {
  readonly key: string;
  readonly item: Item;
}

export interface Section {
  readonly name: string;
  readonly rows: readonly Row[];
  /** What its heading opens: all of them, on the page that shows them. */
  readonly all?: Item;
}

export const TOP = "Best match";
export const OPENED = "Opened from here";
/** Rows a group shows, at most. */
export const MOST = 5;

/** The groups' order. The page's own come first, so the server's rows, landing late, push none of those down. */
const GROUPS: readonly Group[] = ["Go to", "Do", "Settings and money", "Pages and applications", "Postings", "Companies",
  "Resume pages", "Saved answers", "Notes", "Stories and topics", "Profile, facts and bullets", "Notifications",
  "Failed and waiting jobs", "Company pages"];

export interface Sources {
  /** Every setting, once GET /api/settings has answered. */
  readonly settings?: readonly Item[];
  readonly tonight?: Tonight | undefined;
  readonly everything?: Found | undefined;
  /** The last things opened from here, the newest first. */
  readonly recent?: readonly Item[];
  /** The keys the user chose before for these same words, the newest first. */
  readonly chosen?: readonly string[];
  readonly held?: Held | null;
}

/** Once the user has moved the choice, whatever lands after: the row the user moved to stays shown, and the best match stays it. */
export interface Held {
  readonly to: string;
  readonly top: string | null;
}

function plain(item: Item): Row {
  return { key: keyOf(item), item };
}

function searchFor(what: "postings" | "applications", q: string): Item {
  return { group: "Search", label: `Search ${what} for "${q}"`, note: "company and title",
           run: { go: `/${what}?q=${encodeURIComponent(q)}` } };
}

/** What the bar shows for the words typed. With none: what the user last opened from here, or, with nothing kept, the pages.
 * Else the best match over every kind, then the rest by kind, and last a search on the pages that list them. In a group
 * the page's own rows come first and the server's join under them, each in `match`'s order, then what the user chose before
 * for the same words, then the order they came in. */
export function find(query: string, sources: Sources): Section[] {
  const q = query.trim();
  const { pages, postings } = fromTonight(sources.tonight);
  const own = [...PAGES, ...PAGE_TABS, ...ACTIONS, ...PLACES, ...(sources.settings ?? []), ...pages, ...postings];
  if (!q) {
    if (!sources.recent?.length) return [{ name: "Go to", rows: PAGES.map(plain) }];
    const now = new Map(own.map((item) => [keyOf(item), item]));       // its note as it is now, when the page knows it
    return [{ name: OPENED, rows: sources.recent.map((item) => plain(now.get(keyOf(item)) ?? item)) }];
  }
  const picked = (key: string) => {
    const at = sources.chosen?.indexOf(key) ?? -1;
    return at < 0 ? Number.POSITIVE_INFINITY : at;
  };
  type Ranked = Row & { readonly rank: number };
  const best = (a: Ranked, b: Ranked) => a.rank - b.rank || (picked(a.key) < picked(b.key) ? -1 : picked(a.key) > picked(b.key) ? 1 : 0);
  const ranked = (items: readonly Item[], unmatched: number | null): Ranked[] => items.flatMap((item) => {
    const rank = match(item, q) ?? (item.byState ? KNOWN_AS : unmatched);
    return rank === null ? [] : [{ key: keyOf(item), item, rank }];
  }).sort(best);
  const here = ranked(own, null);
  const known = new Set(here.map((row) => row.key));
  const there = !answers(sources.everything, q) ? []
    : ranked(everyRow(sources.everything), IN_TEXT).filter((row) => !known.has(row.key));
  const all = [...here, ...there];
  const top = all.find((row) => row.key === sources.held?.top) ?? [...all].sort(best)[0];
  const sections: Section[] = top === undefined ? [] : [{ name: TOP, rows: [top] }];
  for (const group of GROUPS) {
    const found = all.filter((row) => row !== top && row.item.group === group);
    if (!found.length) continue;
    const at = found.findIndex((row) => row.key === sources.held?.to);
    const rows = at < MOST ? found.slice(0, MOST) : [...found.slice(0, MOST - 1), found[at]!];
    const list = group === "Postings" ? "postings" as const : group === "Pages and applications" ? "applications" as const : null;
    sections.push({ name: group, rows, ...(list ? { all: searchFor(list, q) } : {}) });
  }
  // The headings' addresses again as rows, so the keys reach them.
  const last = [...(all.some((row) => row.item.group === "Pages and applications") ? [searchFor("applications", q)] : []),
                searchFor("postings", q)];
  return [...sections, { name: "Search", rows: last.map(plain) }];
}
