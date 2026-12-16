// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, This week; docs/console/tonight.md). This
// week's two small charts with no React (the plan's §4.1, version 3): the last 7 days of GET /api/stats/daily, dollars
// spent each day against the day's limit and applications sent each day, each with its 7 day total, today outlined
// since it isn't over. The chart kit draws them (`mini` columns).

import type { components } from "../../api/schema";
import { money } from "../../frame/words";
import type { ColumnsSpec } from "../../kit/charts";
import { calendarDay } from "../../kit/time";

export type Daily = components["schemas"]["Daily"];

/** This week is the last 7 of the read's days, today last. */
export const WEEK = 7;

/** The query This week reads: 14 days, the reply Activity's Spent each day reads first, so the two share it. */
export const WEEK_QUERY = { days: 14 } as const;

function lastWeek(d: Daily): Daily["daily"] {
  return d.daily.slice(-WEEK);
}

/** "Nov 23", a UTC day as the API names it. */
export function dayWords(day: string): string {
  return calendarDay(day);
}

function today(days: Daily["daily"]): { index: number; note: string } | undefined {
  const i = days.findIndex((day) => !day.over);
  return i >= 0 ? { index: i, note: "So far: today isn't over" } : undefined;
}

export function spentSpec(d: Daily): ColumnsSpec {
  const days = lastWeek(d);
  const hollow = today(days);
  return {
    form: "columns", title: "Spent each day", unit: "$", heading: "Day", mini: true, height: 62,
    cats: days.map((day) => dayWords(day.day)), series: [{ name: "Spent", values: days.map((day) => day.spent) }],
    ...(hollow ? { hollow } : {}),
    limit: { value: d.ceiling, note: "The day's limit" },
  };
}

export function sentSpec(d: Daily): ColumnsSpec {
  const days = lastWeek(d);
  const hollow = today(days);
  return {
    form: "columns", title: "Applications sent each day", unit: { one: "application", many: "applications" }, heading: "Day",
    mini: true, height: 52,
    cats: days.map((day) => dayWords(day.day)), series: [{ name: "Sent", values: days.map((day) => day.sent) }],
    ...(hollow ? { hollow } : {}),
  };
}

/** The 7 day totals beside the titles: "$18.42", "3 sent". */
export function totals(d: Daily): { spent: string; sent: string } {
  const days = lastWeek(d);
  const spent = days.reduce((a, day) => a + day.spent, 0);
  const sent = days.reduce((a, day) => a + day.sent, 0);
  return { spent: money(spent), sent: `${sent.toLocaleString("en-US")} sent` };
}

/** What the panel says under the spend chart: the dashed line's value. */
export function limitWords(d: Daily): string {
  return `The dashed line is the day's limit, ${money(d.ceiling)}.`;
}
