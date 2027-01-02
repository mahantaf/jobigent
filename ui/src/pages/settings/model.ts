// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md). Settings' words and
// arithmetic, with no React: each knob's name in plain words (no double negative: "Nightly poll", on, is
// policy.poller_paused off), what a control's text means as the JSON PUT /api/settings/{knob} takes, which change raises
// a limit and so asks first, what one call of a prompt is likely to cost on another model from the price list, and
// today's spend by step, which adds up to the frame's figure to the cent.

import type { components } from "../../api/schema";
import { money } from "../../frame/words";
import { type Nightly, type NightlyIn, nightlyBody, windowWords } from "../tonight/model";

type Schemas = components["schemas"];
export type SettingsRead = Schemas["Settings"];
export type SettingRow = Schemas["SettingRow"];
export type ModelRow = Schemas["ModelRow"];
export type SettingChange = Schemas["SettingChange"];
export type SettingsNight = Schemas["NightlySwitch"];
export type GroupKey = Schemas["SettingGroup"]["key"];

/** The knob a switch turns the other way round, so its words never say "not": "Nightly poll", on, is a pause off. */
export const INVERTED: ReadonlySet<string> = new Set(["poller_paused"]);

/** Each knob's name on the page, where its own name isn't plain words. A knob not here shows its plain line or its key. */
export const NAMES: Readonly<Record<string, string>> = {
  poller_paused: "Nightly poll",
  poll_triage: "Triage what a poll finds",
  night_poller: "Triage the poller's postings at night",
  add_triage: "Triage a posting you add",
  jev_before_triage: "Jev reads a posting before triage",
  title_read: "Read titles with Jev and Haiku",
  evidence_check: "Check the evidence after triage",
  review_in_tailor: "Review inside the tailor loop",
  fixes_mode: "Write a review's fixes",
  batch: "Overnight calls wait for the batch",
  day_batch: "Half price: calls wait a few minutes for a batch",
  daily_cost_ceiling: "Most to spend in a day",
  console_overdraft: "Most the console may spend past it",
  nightly_budget: "Most to spend in a night",
  tailors_per_minute: "Most tailors started a minute",
  credit_amount: "Your credit",
  credit_since: "Credit counted from",
};

/** The line under a switch turned the other way round, in its own sense. */
export const LINES: Readonly<Record<string, string>> = {
  poller_paused: "The poller fetches new postings from every board each day, and Run poll now fetches them at once.",
};

/** A choice's words, where the bare value isn't plain. */
const CHOICE_WORDS: Readonly<Record<string, Readonly<Record<string, string>>>> = {
  add_triage: { now: "Now", tonight: "Tonight", never: "Never" },
  fixes_mode: { ask: "When you ask", auto: "On every page" },
};

/** The knobs in dollars, said as money. */
export const DOLLARS: ReadonlySet<string> = new Set(["daily_cost_ceiling", "console_overdraft", "nightly_budget",
                                                     "credit_amount"]);
/** The limits: raising one, or removing it, asks first (the plan's §4.8). */
export function isLimit(knob: string): boolean {
  return ["daily_cost_ceiling", "console_overdraft", "nightly_budget", "tailors_per_minute"].includes(knob)
    || knob.startsWith("token_ceiling.");
}

const CELLS = ["models", "effort", "thinking", "max_tokens"] as const;
export type Cell = (typeof CELLS)[number];
export const MODEL_CELLS: readonly Cell[] = CELLS;
export const CELL_NAMES: Readonly<Record<Cell, string>> = { models: "Model", effort: "Effort", thinking: "Thinking",
                                                            max_tokens: "Most tokens a reply" };

/** A knob's name on the page. */
export function nameOf(row: SettingRow): string {
  const named = NAMES[row.knob];
  if (named !== undefined) return named;
  const [block, entry] = row.knob.split(".");
  if (block === "token_ceiling" && entry) return `Tokens one job may use: ${entry.replaceAll("_", " ")}`;
  if (block === "cache_ttl" && entry) return `Cache life: ${entry.replaceAll("_", " ")}`;
  return row.plain ?? row.knob.replaceAll("_", " ");
}

/** What it does, in its own sense for a switch turned round. */
export function lineOf(row: SettingRow): string {
  return LINES[row.knob] ?? row.line;
}

/** A value as words: "none" for nothing, a list joined, money for a dollar knob, a token count with its commas. */
export function valueWords(knob: string, value: unknown): string {
  if (value === null || value === undefined) return "none";
  if (Array.isArray(value)) return value.length ? value.map((v) => valueWords("", v)).join(", ") : "none";
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${k}: ${valueWords("", v)}`).join("; ");
  }
  if (typeof value === "number" && DOLLARS.has(knob)) return money(value);
  if (typeof value === "number" && knob.startsWith("token_ceiling.")) return `${value.toLocaleString("en-US")} tokens`;
  if (typeof value === "boolean") return value ? "on" : "off";
  return String(value);
}

/** A choice's words in a menu. */
export function choiceWords(knob: string, choice: unknown): string {
  const block = knob.split(".")[0] ?? knob;
  if (typeof choice === "string") return CHOICE_WORDS[block]?.[choice] ?? choice;
  return valueWords(knob, choice);
}

/** The choices a menu offers: the row's, with the value in force first when it is none of them. */
export function choicesOf(row: SettingRow): unknown[] {
  const choices = row.choices ?? [];
  return choices.some((c) => c === row.value) ? choices : [row.value, ...choices];
}

/** What a typed control says, as the JSON the route takes; a word for an int that isn't one is sent as typed, so the
 * start check's words refuse it. */
export function parsed(row: SettingRow, text: string): unknown {
  const t = text.trim();
  if (row.kind === "int" || row.kind === "number") return t === "" ? null : Number.isFinite(Number(t)) ? Number(t) : t;
  if (row.kind === "list") return t.split(",").map((x) => x.trim()).filter(Boolean);
  if (row.kind === "word_or_int" && /^\d+$/.test(t)) return Number(t);
  return t === "" ? null : t;
}

/** What a typed control shows for a value. */
export function shown(row: SettingRow): string {
  if (row.value === null || row.value === undefined) return "";
  if (Array.isArray(row.value)) return row.value.join(", ");
  return String(row.value);
}

/** Whether a change raises a limit: a higher number, or none in place of one (no limit at all). */
export function raises(row: SettingRow, next: unknown): boolean {
  if (!isLimit(row.knob)) return false;
  const was = row.value;
  if (typeof was !== "number") return false;
  if (next === null) return true;
  return typeof next === "number" && next > was;
}

/** The question a raised limit asks: "Raise Most to spend in a day to $500.00?" */
export function raiseQuestion(row: SettingRow, next: unknown): string {
  return next === null ? `Remove ${nameOf(row)}?` : `Raise ${nameOf(row)} to ${valueWords(row.knob, next)}?`;
}

// --------------------------------------------------------------- the night: the Nightly switch's budget and window (issue 1502)

/** The knob whose place the night's control takes: read only while the switch was never saved. */
export const NIGHT_KNOB = "nightly_budget";

/** One field of the night's control, as the user typed it. */
export type NightPatch = Partial<Readonly<Record<"start" | "end" | "budget", string>>>;

export function budgetText(budget: number | null): string {
  return budget === null ? "" : String(budget);
}

/** The body that changes one field and keeps the other three as the switch has them now, or the refusing sentence. */
export function nightBody(now: SettingsNight, patch: NightPatch): NightlyIn | string {
  return nightlyBody(now.on, patch.start ?? now.start, patch.end ?? now.end, patch.budget ?? budgetText(now.budget));
}

/** A higher budget asks first; none in place of one doesn't, since a night with no budget runs nothing. */
export function raisesNight(was: number | null, next: number | null | undefined): next is number {
  return was !== null && next !== null && next !== undefined && next > was;
}

/** What the reply of PUT /api/nightly leaves in Settings' own read. */
export function nightOf({ on, start, end, budget, saved }: Nightly): SettingsNight {
  return { on, start, end, budget, saved };
}

export function nightSavedWords(n: SettingsNight): string {
  const budget = n.budget === null ? "no budget" : `up to ${money(n.budget)}`;
  return `The night is saved: ${windowWords(n)}, ${budget}.${n.on ? "" : " Nightly is off."}`;
}

/** Whose budget it is: the switch's once it was saved, else the policy's, and where that comes from. */
export function nightSourceWords(n: SettingsNight, row: SettingRow | undefined): string {
  if (n.saved) return "Saved on the Nightly switch. The budget in the profile isn't read any more.";
  const from = n.budget === null ? "and the profile sets no budget"
    : row?.source === "console" ? "so this is the budget set here before" : "so this is the budget in the profile";
  return `The Nightly switch was never saved, ${from}. It is read only until you save the switch, here or on Activity.`;
}

/** Each change in plain words: "Most to spend in a day saved: $12.00." */
export function savedWords(row: SettingRow, value: unknown): string {
  if (row.kind === "bool") {
    const on = INVERTED.has(row.knob) ? value !== true : value === true;
    return `${nameOf(row)} is ${on ? "on" : "off"}.`;
  }
  return `${nameOf(row)} saved: ${choiceWords(row.knob, value)}.`;
}

// --------------------------------------------------------------- a changed model's estimate

export type Prices = Readonly<Record<string, Readonly<Record<string, number>>>>;

/** The price list, from the read only group's `prices` row; {} when it isn't a map. */
export function pricesOf(read: SettingsRead): Prices {
  for (const group of read.groups) {
    for (const row of group.rows) {
      if ("knob" in row && row.knob === "prices" && row.value !== null && typeof row.value === "object") {
        return row.value as Prices;
      }
    }
  }
  return {};
}

/** How many times one model's rates are another's: the mean over the rates both list. Null when either is missing. */
export function rateRatio(prices: Prices, from: string, to: string): number | null {
  const a = prices[from];
  const b = prices[to];
  if (!a || !b) return null;
  const keys = Object.keys(a).filter((k) => typeof a[k] === "number" && a[k]! > 0 && typeof b[k] === "number");
  if (!keys.length) return null;
  return keys.reduce((sum, k) => sum + b[k]! / a[k]!, 0) / keys.length;
}

/** A dollar figure small enough to need its fourth place: $0.0042; else money. */
export function cost(dollars: number): string {
  return dollars > 0 && dollars < 0.01 ? `$${dollars.toFixed(4)}` : money(dollars);
}

/** What one call of a prompt is likely to cost on the new model: its average over seven days, scaled by the price
 * list's rates. A figure and its sentence, or a sentence alone when nothing can be worked out. */
export function modelEstimate(row: ModelRow, prices: Prices, next: unknown): { figure: string; line: string } {
  const now = typeof row.models.value === "string" ? row.models.value : null;
  if (typeof next !== "string") {
    return { figure: "", line: "None takes away the console's model for this prompt: the file's, or the default, runs it." };
  }
  if (row.spend.calls <= 0) {
    return { figure: "", line: `No estimate: ${row.prompt} made no call in the last 7 days.` };
  }
  const each = row.spend.week / row.spend.calls;
  const ratio = now === null ? null : rateRatio(prices, now, next);
  if (ratio === null) {
    return { figure: "", line: `No estimate: the price list doesn't name both ${now ?? "the model in force"} and ${next}.` };
  }
  const calls = `${row.spend.calls} ${row.spend.calls === 1 ? "call" : "calls"}`;
  return {
    figure: `About ${cost(each * ratio)}`,
    line: `An estimate, for one call of ${row.prompt} on ${next}: its average over the last 7 days, ${cost(each)} a `
      + `call on ${now} over ${calls}, at the price list's rates.`,
  };
}

// --------------------------------------------------------------- today's spend by step

export interface StepSpend {
  readonly key: string;
  readonly name: string;
  readonly cents: number;
}

/** Today's spend by step, each prompt that spent, the most first, and a last line for what the frame's figure counts
 * that no prompt here names (Jev's decisions), or counts apart (the night's calls, on the night's budget), so the lines
 * add up to the frame's figure to the cent. Null before the frame's figure is known. */
export function stepsToday(models: readonly ModelRow[], spent: number | undefined): StepSpend[] | null {
  if (spent === undefined) return null;
  const steps = models.filter((m) => Math.round(m.spend.today * 100) > 0)
    .map((m) => ({ key: m.prompt, name: m.prompt, cents: Math.round(m.spend.today * 100) }))
    .sort((a, b) => b.cents - a.cents || a.name.localeCompare(b.name));
  const rest = Math.round(spent * 100) - steps.reduce((sum, s) => sum + s.cents, 0);
  if (rest > 0) steps.push({ key: "rest", name: "Jev's decisions and the calls no prompt above names", cents: rest });
  if (rest < 0) steps.push({ key: "rest", name: "Less the night's calls, which the night's budget counts", cents: rest });
  return steps;
}

/** Cents as money, a negative with its minus sign first. */
export function centsWords(cents: number): string {
  return cents < 0 ? `-${money(-cents / 100)}` : money(cents / 100);
}

/** Where a value comes from, as its tag says it. */
export const SOURCE_WORDS: Readonly<Record<SettingRow["source"], string>> = {
  console: "Set here", file: "From the file", default: "Default",
};

/** The file's value a console value hides, as words. */
export function fileWords(row: SettingRow): string {
  return row.file_has ? `The file says ${valueWords(row.knob, row.file)}.` : "The file doesn't set it.";
}
