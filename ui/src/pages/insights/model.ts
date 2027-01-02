// Implements docs/architecture.md §6 (Proof, the new interface: Insights; docs/console/insights.md). Insights' charts
// and words with no React: every chart of the plan's §4.6 as a chart kit spec, built from GET /api/funnel and GET
// /api/stats/kinds alone, the five rates as figures, the kinds grid's rows, and a pile's question in words. Every
// number is the reply's; nothing is invented, and a chart's table is built from the same spec as the chart, so the two
// can't disagree.

import type { components } from "../../api/schema";
import type { BarsSpec, ColumnsSpec, DotsSpec, LineSpec, StackedSpec, Unit } from "../../kit/charts";
import { calendarDay } from "../../kit/time";

type Schemas = components["schemas"];
export type Funnel = Schemas["Funnel"];
export type FunnelWeek = Schemas["FunnelWeek"];
export type SplitRow = Schemas["SplitRow"];
export type RoleStats = Schemas["RoleStats"];
export type KindRow = Schemas["KindRow"];

const POSTINGS: Unit = { one: "posting", many: "postings" };
const PAGES: Unit = { one: "page", many: "pages" };
const APPLICATIONS: Unit = { one: "application", many: "applications" };
const DAYS: Unit = { one: "day", many: "days" };

/** The two tabs, by their address under #/insights/. */
export const TABS = [{ key: "funnel", label: "Funnel" }, { key: "kinds", label: "By kind of role" }] as const;
export type Tab = (typeof TABS)[number]["key"];

export function tabOf(param: string | undefined): Tab | null {
  return TABS.some((t) => t.key === param) ? (param as Tab) : null;
}

// --------------------------------------------------------------- the funnel

/** The four stages before an answer, as the funnel names them. "Triaged" counts gate 1's free rules as well as the
 * model's reads. An answer is two numbers, never one (issue 2518): `goodAnswers` and the turned down. */
export const STAGES = [
  { key: "added", label: "Found" }, { key: "triaged", label: "Triaged" }, { key: "tailored", label: "Tailored" },
  { key: "sent", label: "Sent" },
] as const;

/** The sent applications that got a good answer: a screen, an onsite or an offer. */
export function goodAnswers(o: Schemas["Outcomes"]): number {
  return o.screen + o.onsite + o.offer;
}

/** "3.0%": a share with one decimal. */
export function percent(part: number, whole: number): string {
  return `${((part / whole) * 100).toFixed(1)}%`;
}

/** From found to answered: a dot a stage on the log axis, its share of the step above under its label; then a good answer
 * and turned down, each its own dot and its share of what was sent. */
export function stagesSpec(f: Funnel): DotsSpec {
  const t = f.total;
  return {
    form: "dots", title: "From found to answered", unit: POSTINGS, heading: "Stage",
    rows: [
      ...STAGES.map((s, i) => {
        const above = i ? t[STAGES[i - 1]!.key] : 0;
        return { label: s.label, value: t[s.key], ...(i && above ? { note: `${percent(t[s.key], above)} of the step above` } : {}) };
      }),
      ...([["Good answer", goodAnswers(t.outcomes)], ["Turned down", t.outcomes.turned_down]] as const).map(([label, value]) => (
        { label, value, ...(t.sent ? { note: `${percent(value, t.sent)} of sent` } : {}) })),
    ],
  };
}

export const STAGES_SUB = "Postings, on a log scale: each gridline is ten times the one before. The count is beside each "
  + "dot. Triaged counts what the free rules stopped as well as what the model read. A good answer is a screen, an onsite "
  + "or an offer.";

/** One of the five rates: its figure, its name, and what it counts. */
export interface Rate {
  readonly key: string;
  readonly figure: string;
  readonly name: string;
  readonly said: string;
}

function share(x: number | null): string {
  return x === null ? "None yet" : `${Math.round(x * 100)}%`;
}

function count(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** The five rates (the pass rule's numbers, #155): three shares, then the good answers and the turned down, each "N of M"
 * of what was sent, so a no never looks like a good answer (issue 2518). */
export function rates(f: Funnel): Rate[] {
  const { consider, changed, answers } = f.headline;
  const uncalled = changed.uncalled
    ? ` ${changed.uncalled === 1 ? "1 sent page doesn't say how it went out" : `${changed.uncalled} sent pages don't say how they went out`} yet.`
    : "";
  return [
    { key: "consider", figure: share(consider.share), name: "Consider pages sent",
      said: `${consider.sent} of ${count(consider.tailored, "consider page", "consider pages")} tailored.` },
    { key: "changed", figure: share(changed.share), name: "Pages changed before sending",
      said: `${changed.changed} of ${count(changed.called, "sent page", "sent pages")} where you said how it went out.` },
    { key: "review", figure: share(changed.review_share), name: "Changed because of a review fix",
      said: `${changed.review_fix} of ${changed.called}.${uncalled}` },
    { key: "good", figure: `${goodAnswers(f.outcomes)} of ${answers.sent}`, name: "Good answers",
      said: "Sent applications that got a screen, an onsite or an offer." },
    { key: "turned_down", figure: `${f.outcomes.turned_down} of ${answers.sent}`, name: "Turned down",
      said: "Sent applications the company said no to." },
  ];
}

/** "Nov 16": a week's Monday, as the API gives it, a local date with no time. */
export function weekLabel(week: string): string {
  return calendarDay(week);
}

/** The weeks oldest first, every week from the first to the last, a week with nothing in it counted as zeros, so the
 * columns are evenly spaced in time. The API sends only weeks with something in them, newest first. */
export function weeksOf(f: Funnel): FunnelWeek[] {
  const given = [...f.weeks].sort((a, b) => a.week.localeCompare(b.week));
  if (given.length === 0) return [];
  const by = new Map(given.map((w) => [w.week, w]));
  const out: FunnelWeek[] = [];
  const day = new Date(`${given[0]!.week}T00:00:00Z`);
  const last = given[given.length - 1]!.week;
  for (let i = 0; i < 520; i++) {
    const key = day.toISOString().slice(0, 10);
    out.push(by.get(key) ?? { week: key, added: 0, triaged: 0, tailored: 0, sent: 0, answered: 0, days_to_send: null });
    if (key >= last) break;
    day.setUTCDate(day.getUTCDate() + 7);
  }
  return out;
}

export function postingsWeekSpec(weeks: readonly FunnelWeek[]): ColumnsSpec {
  return {
    form: "columns", title: "Postings each week", unit: POSTINGS, heading: "Week of",
    cats: weeks.map((w) => weekLabel(w.week)),
    series: [{ name: "Found", values: weeks.map((w) => w.added) }, { name: "Triaged", values: weeks.map((w) => w.triaged) }],
  };
}

export const POSTINGS_WEEK_SUB = "Postings found, and postings triaged, each in the week it happened, Monday first.";

export function pagesWeekSpec(weeks: readonly FunnelWeek[]): ColumnsSpec {
  return {
    form: "columns", title: "Pages each week", unit: PAGES, heading: "Week of",
    cats: weeks.map((w) => weekLabel(w.week)),
    series: [{ name: "Tailored", values: weeks.map((w) => w.tailored) }, { name: "Sent", values: weeks.map((w) => w.sent) },
             { name: "Any answer", values: weeks.map((w) => w.answered) }],
  };
}

/** The API dates an answer by its first change, good or not, and gives no week of either alone. */
export const PAGES_WEEK_SUB = "Pages tailored, applications sent, and answers of any kind, turned down too, each in the week it "
  + "happened.";

/** Days from found to sent: the median a week, only the weeks that sent something. */
export function daysSpec(weeks: readonly FunnelWeek[]): LineSpec {
  const sent = weeks.filter((w) => w.days_to_send !== null);
  return {
    form: "line", title: "Days from found to sent", unit: DAYS, heading: "Week of",
    cats: sent.map((w) => weekLabel(w.week)), values: sent.map((w) => w.days_to_send!),
  };
}

export const DAYS_SUB = "Days, at the median, for the applications sent that week. A week that sent none is left out.";

const OUTCOME_WORDS: Readonly<Record<keyof Schemas["Outcomes"], string>> = {
  pending: "Pending", screen: "Screen", onsite: "Onsite", offer: "Offer", turned_down: "Turned down",
};

export function outcomesSpec(f: Funnel): BarsSpec {
  return {
    form: "bars", title: "Where sent applications stand", unit: APPLICATIONS, heading: "Outcome",
    rows: (Object.keys(OUTCOME_WORDS) as (keyof typeof OUTCOME_WORDS)[]).map((k) => ({ label: OUTCOME_WORDS[k], value: f.outcomes[k] })),
  };
}

export const OUTCOMES_SUB = "Applications. You record these: nothing reads your email.";

const CALLS = ["as_is", "review_fix", "own_change", "dropped"] as const;

/** How pages went out: the user's call on each page, the API's words, and the pages with none yet. */
export function wentOutSpec(f: Funnel): BarsSpec {
  return {
    form: "bars", title: "How pages went out", unit: PAGES, heading: "How",
    rows: [...CALLS.map((c) => ({ label: f.calls_said[c], value: f.calls[c] })), { label: "Not said yet", value: f.calls.none }],
  };
}

function lowerFirst(text: string): string {
  return text ? text[0]!.toLowerCase() + text.slice(1) : text;
}

/** "Pages. Dropped because: the posting closed 1, the role, on a closer read 1." with the reasons that have any. */
export function wentOutSub(f: Funnel): string {
  const reasons = (Object.keys(f.calls.reasons) as (keyof Schemas["DropReasons"])[])
    .filter((r) => f.calls.reasons[r] > 0)
    .map((r) => `${lowerFirst(f.calls.reasons_said[r])} ${f.calls.reasons[r]}`);
  return reasons.length ? `Pages. Dropped because: ${reasons.join("; ")}.` : "Pages. None was dropped.";
}

/** The four breakdowns, each by its switch's words. */
export const SPLITS = [
  { key: "verdict", label: "By verdict", heading: "Verdict", by: "the verdict" },
  { key: "variant", label: "By version", heading: "Version", by: "the resume version" },
  { key: "source", label: "By source", heading: "Source", by: "where the posting came from" },
  { key: "site", label: "By site", heading: "Site", by: "the site that holds the form" },
] as const;
export type Split = (typeof SPLITS)[number]["key"];

const VERDICT_WORDS: Readonly<Record<string, string>> = {
  apply: "Apply", consider: "Consider", skip: "Skip", blocked: "Blocked", untriaged: "Not triaged",
};
const SOURCE_WORDS: Readonly<Record<string, string>> = { poll: "The poll", discovery: "Discovery", manual: "Added by you" };
const SITE_WORDS: Readonly<Record<string, string>> = {
  greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", workday: "Workday", ycombinator: "Y Combinator",
  eightfold: "Eightfold", phenom: "Phenom", oraclecloud: "Oracle Cloud", successfactors: "SuccessFactors",
  talentbrew: "TalentBrew", other: "Other",
};

function capital(text: string): string {
  return text ? text[0]!.toUpperCase() + text.slice(1).replaceAll("_", " ") : text;
}

/** A split's value in words: "Apply", "Version B", "Added by you", "Greenhouse". */
export function splitWords(split: Split, key: string): string {
  switch (split) {
    case "verdict": return VERDICT_WORDS[key] ?? capital(key);
    case "variant": return key === "none" ? "No version" : `Version ${key}`;
    case "source": return SOURCE_WORDS[key] ?? capital(key);
    case "site": return SITE_WORDS[key] ?? capital(key);
  }
}

export function splitSpec(f: Funnel, split: Split): ColumnsSpec {
  const rows = f.splits[split];
  return {
    form: "columns", title: "Tailored, sent and answered", unit: PAGES, heading: SPLITS.find((s) => s.key === split)!.heading,
    cats: rows.map((r) => splitWords(split, r.key)),
    series: [{ name: "Tailored", values: rows.map((r) => r.tailored) }, { name: "Sent", values: rows.map((r) => r.sent) },
             { name: "Good answers", values: rows.map((r) => goodAnswers(r.outcomes)) }],
  };
}

export function splitSub(split: Split): string {
  return `Pages and applications, by ${SPLITS.find((s) => s.key === split)!.by}. The table adds the turned down, the `
    + "postings found and triaged, and the days to send.";
}

/** "4.5 days", "None sent". */
export function daysWords(days: number | null): string {
  return days === null ? "None sent" : count(days, "day", "days");
}

// --------------------------------------------------------------- by kind of role

/** Which postings the kinds count: every one, the poller's, or the user's own; `added_by` is the pile's question's. */
export const SOURCES = [
  { key: "all", label: "Everything", addedBy: null },
  { key: "poller", label: "Found for you", addedBy: "poller" },
  { key: "you", label: "Added by you", addedBy: "you" },
] as const;
export type Source = (typeof SOURCES)[number]["key"];

/** The groups of postings not read yet, in the triage order, from the reply. */
export type Group = keyof Schemas["Untriaged"];

export function notRead(row: KindRow): number {
  return row.untriaged.other + row.untriaged.research + row.untriaged.qa + row.untriaged.senior;
}

export function stopped(row: KindRow): number {
  const g = row.gate_1;
  return g.citizenship + g.outside_us + g.short_term + g.off_target + g.not_engineering + g.off_field;
}

export function readSpec(s: RoleStats): StackedSpec {
  return {
    form: "stacked", title: "Read by the model, by kind", unit: POSTINGS, heading: "Kind",
    series: ["Apply", "Consider", "Skip"],
    rows: s.kinds.filter((k) => k.triaged.apply + k.triaged.consider + k.triaged.skip > 0)
      .map((k) => ({ label: k.label, parts: [k.triaged.apply, k.triaged.consider, k.triaged.skip] })),
  };
}

export const READ_SUB = "Postings. Each bar is one kind, split by the model's verdict.";

/** Not read yet, a hollow bar a kind with any; each bar, `act`, sends that kind's pile, the kind `busy` names marked
 * busy while its question is out. */
export function unreadSpec(s: RoleStats, ask: (kind: KindRow) => void, busy: string | null = null): BarsSpec {
  return {
    form: "bars", title: "Not read yet, by kind", unit: { one: "posting not read yet", many: "postings not read yet" },
    heading: "Kind",
    rows: s.kinds.filter((k) => notRead(k) > 0).map((k) => ({
      label: k.label, value: notRead(k), hollow: true, act: { words: "Send this pile to the model.", run: () => ask(k), ...(busy === k.key ? { busy: true } : {}) },
    })),
  };
}

export const UNREAD_SUB = "Postings that wait for the model. A bar sends that pile to the model: it asks first, with the price.";

export function rulesSpec(s: RoleStats): BarsSpec {
  return {
    form: "bars", title: "Stopped by rules, by kind", unit: { one: "posting stopped by a free rule", many: "postings stopped by a free rule" },
    heading: "Kind",
    rows: s.kinds.map((k) => ({ label: k.label, value: stopped(k) + k.blocked })),
  };
}

export const RULES_SUB = "Postings a free rule stopped, gate 1's skips and the hard stops, with no model call. A title "
  + "outside your field names no kind, so Other is far the longest.";

export function sentSpec(s: RoleStats): ColumnsSpec {
  const kinds = s.kinds.filter((k) => k.tailored > 0);
  return {
    form: "columns", title: "Tailored and sent, by kind", unit: PAGES, heading: "Kind", height: 190,
    cats: kinds.map((k) => k.label),
    series: [{ name: "Tailored", values: kinds.map((k) => k.tailored) }, { name: "Sent", values: kinds.map((k) => k.sent) }],
  };
}

export const SENT_SUB = "Pages. Kinds with no page are left out.";

/** A Skipped cell's rules, "outside the US 3", and the field's families, "outside your field 5: data 2, cloud 3". */
export function skippedWords(row: KindRow, rules: RoleStats["rules"]): string[] {
  return rules.filter((r) => (row.gate_1 as Record<string, number>)[r.key]! > 0).map((r) => {
    const n = (row.gate_1 as Record<string, number>)[r.key]!;
    const fields = r.key === "off_field" && row.fields.length
      ? `: ${row.fields.map((f) => `${f.label.toLowerCase()} ${f.postings}`).join(", ")}` : "";
    return `${r.label} ${n}${fields}`;
  });
}

// --------------------------------------------------------------- a pile's question

/** A pile: a kind (null for every kind) and a group (null for every group). */
export interface Pile {
  readonly kind: KindRow | null;
  readonly group: Group | null;
}

export function pileQuery(pile: Pile, source: Source): { kind?: string; group?: string; added_by?: string } {
  const by = SOURCES.find((s) => s.key === source)!.addedBy;
  return {
    ...(pile.kind && pile.kind.key !== "all" ? { kind: pile.kind.key } : {}),
    ...(pile.group ? { group: pile.group } : {}),
    ...(by ? { added_by: by } : {}),
  };
}

/** "Backend, Senior", "Backend, every group", "every kind, Other". */
export function pileName(pile: Pile, groups: RoleStats["groups"]): string {
  const kind = pile.kind && pile.kind.key !== "all" ? pile.kind.label : "every kind";
  const group = pile.group ? groups.find((g) => g.key === pile.group)?.label ?? pile.group : "every group";
  return `${kind}, ${group}`;
}

export interface Forecast {
  readonly postings: number;
  readonly gate_1: number;
  readonly model: number;
  readonly groups: readonly { readonly label: string; readonly postings: number }[];
}

/** "Triage 12 postings?" */
export function pileTitle(f: Pick<Forecast, "postings">): string {
  return `Triage ${count(f.postings, "posting", "postings")}?`;
}

/** The question's lines: the pile, what the free rules stop, and the order they are read in. */
export function pileLines(f: Forecast, name: string): string[] {
  const order = f.groups.filter((g) => g.postings > 0);
  return [
    `${count(f.postings, "posting", "postings")} not read yet in this pile (${name}), none with a triage in line.`,
    f.gate_1 ? `The free rules stop ${f.gate_1} of them: no model reads ${f.gate_1 === 1 ? "it" : "them"}.`
             : "The free rules stop none of them.",
    ...(order.length ? [`Read in this order: ${order.map((g) => `${g.label} ${g.postings}`).join(", ")}.`] : []),
  ];
}

export const NONE_TO_MODEL = "None goes to the model, so it costs nothing.";
export const EMPTY_PILE = "No posting in this pile waits for the model.";

/** "Queued 12 triages." and those passed over, from POST /api/triage-all's reply. */
export function queuedWords(reply: unknown): string {
  const r = (reply ?? {}) as { queued?: unknown; skipped?: unknown };
  const queued = typeof r.queued === "number" ? r.queued : 0;
  const skipped = typeof r.skipped === "number" ? r.skipped : 0;
  return `Queued ${count(queued, "triage", "triages")}.${skipped ? ` ${skipped} no longer waiting, left as they are.` : ""}`;
}
