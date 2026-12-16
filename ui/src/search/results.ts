// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Search's
// results, with no React (the plan's §4.12): the pages, the things to do, the settings and money by name and by words
// such as "spend", the applications and postings of Tonight's read, and last "Search postings for ...". Every word typed
// must be found in an item's name or its words; with nothing typed, the pages, the first applications and two things
// to do. Issue 999: once GET /api/search answers the words on screen, its companies, applications and postings, found
// across everything by company, title and text, take the place of Tonight's rows.

import type { components } from "../api/schema";
import { DESTINATIONS, MORE } from "../frame/nav";

type Tonight = components["schemas"]["Tonight"];
export type Found = components["schemas"]["Search"];

export type Group = "Go to" | "Do" | "Settings and money" | "Companies" | "Pages and applications" | "Postings" | "Search";

/** What an item does when chosen: open an address, open Add on a tab, or one of the frame's own. */
export type Run =
  | { readonly go: string }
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
}

const PAGE_WORDS: Readonly<Record<string, string>> = {
  tonight: "evening queue needs ready today home",
  postings: "found jobs roles list added rules stopped",
  applications: "sent outcome screen interview rejected offer",
  insights: "funnel stats kinds charts piles",
  activity: "spend spent budget cost money credit price running worker night nightly lanes last",
  you: "profile answers facts saved demographics",
  settings: "policy limit knobs models engines poller advanced",
  notifications: "bell alerts unread new needs waiting parked submit messages",   // only what needs him (issue 1084)
};

/** The pages, each by its name and its words. */
export const PAGES: readonly Item[] = [...DESTINATIONS, ...MORE.filter((d) => !DESTINATIONS.includes(d))].map((d) => ({
  group: "Go to" as const, label: d.label, words: PAGE_WORDS[d.part] ?? "", run: { go: d.to },
}));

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

export const SETTINGS: readonly Item[] = [
  { group: "Settings and money", label: "Spent today, the day's limit and cost by step",
    words: "spend spent budget cost money credit price limit ceiling overdraft", run: { go: "/activity" } },
  { group: "Settings and money", label: "Tonight's run: Nightly, its hours and its budget",
    words: "nightly night overnight budget hours window switch half price", run: { go: "/activity" } },
  { group: "Settings and money", label: "The poller: paused or running",
    words: "poller pause paused poll boards", run: { go: "/settings" } },
  { group: "Settings and money", label: "What runs by itself and what it may spend",
    words: "settings policy knobs limit models engines spend", run: { go: "/settings" } },
  { group: "Settings and money", label: "Put the app on your phone",
    words: "install phone iphone home screen app", run: { go: "/settings" } },
  { group: "Settings and money", label: "Saved answers and your profile",
    words: "answers sponsorship salary profile facts", run: { go: "/you" } },
];

function named(row: { readonly company: string | null; readonly title: string | null }): string {
  return [row.company, row.title].filter(Boolean).join(": ") || "A posting";
}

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
      const note = row.review_score !== null ? `page ${row.review_score.toFixed(1)}` : "page";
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
  pending: "pending", screen: "screen", onsite: "onsite", offer: "offer", rejected: "rejected",
};

function counted(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** The whole search's rows as items (issue 999): a company opens its applications when it has some, else its postings,
 * searched by its name; a sent or filled application opens its detail on Applications, any other its workspace's
 * Review tab; a posting opens its drawer on Postings. A row found only in its text says so in its note. */
export function fromSearch(found: Found): { companies: Item[]; pages: Item[]; postings: Item[] } {
  const byText = (matched: string) => (matched === "text" ? " · in its text" : "");
  const companies = found.companies.map((c): Item => ({
    group: "Companies", label: c.name,
    note: c.applications > 0 ? counted(c.applications, "application", "applications") : counted(c.postings, "posting", "postings"),
    run: { go: c.applications > 0 ? `/applications?q=${encodeURIComponent(c.name)}` : `/postings?q=${encodeURIComponent(c.name)}` },
  }));
  const pages = found.applications.map((a): Item => {
    const sent = a.submitted_at !== null;
    const filled = !sent && a.submit_mode === "parked";
    const note = sent ? `sent · ${OUTCOME_WORDS[a.outcome] ?? a.outcome}` : filled ? "filled"
      : a.review_score !== null ? `page ${a.review_score.toFixed(1)}` : "page";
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

/** Whether a reply of GET /api/search answers the words on screen: an older reply, of other words, never shows. */
export function answers(found: Found | undefined, query: string): found is Found {
  return found !== undefined && found.q.trim().toLowerCase() === query.trim().toLowerCase();
}

/** Local items shown before the whole search's rows, at most. */
export const LOCAL_MOST = 6;

/** Whether every word of the query is in the item's name or words. */
export function found(item: Item, query: string): boolean {
  const hay = `${item.label} ${item.words ?? ""} ${item.note ?? ""}`.toLowerCase();
  return query.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

export const MOST = 14;

/** The results for a query: with nothing typed, the pages, the first four applications, then Add a posting and Add a
 * company; else, once the whole search answers these words, the pages, things to do and settings found (at most six),
 * then its companies, applications and postings as it gives them; before it answers, every item found among those and
 * Tonight's rows, at most 14; last, "Search postings for ...". */
export function results(query: string, tonight: Tonight | undefined, everything?: Found): Item[] {
  const { pages, postings } = fromTonight(tonight);
  const q = query.trim();
  if (!q) return [...PAGES.slice(0, DESTINATIONS.length), ...pages.slice(0, 4), ...ACTIONS.slice(0, 2)];
  const local = [...PAGES, ...ACTIONS, ...SETTINGS].filter((item) => found(item, q));
  let all: Item[];
  if (answers(everything, q)) {
    const whole = fromSearch(everything);
    all = [...local.slice(0, LOCAL_MOST), ...whole.companies, ...whole.pages, ...whole.postings];
  } else {
    all = [...local, ...pages.filter((item) => found(item, q)), ...postings.filter((item) => found(item, q))].slice(0, MOST);
  }
  return [...all, { group: "Search", label: `Search postings for "${q}"`, note: "company and title",
                    run: { go: `/postings?q=${encodeURIComponent(q)}` } }];
}
