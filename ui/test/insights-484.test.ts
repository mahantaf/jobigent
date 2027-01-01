// Implements docs/architecture.md §6 (Proof, the new interface: Insights; issue 484), in jsdom: each of Insights'
// charts built from the fixtures (the funnel on its log axis with each stage's share of the step above, the weeks
// oldest first with a quiet week as zeros, days to send, the outcomes, how pages went out with the drop reasons, the
// breakdown by each split, and the four kinds charts), each chart's table holding its chart's numbers, the five rates
// with "Good answers: N of M" and "Turned down: N of M", a pile's question in words and its price, a mark with an action
// as a button, and This week's two small charts and totals on Tonight.

import { fireEvent, render } from "@testing-library/react";
import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { QUERIES } from "../src/api/queries";
import { Chart, draw, sentence, tableOf } from "../src/kit/charts";
import { pileQuote } from "../src/kit/paid";
import {
  type Funnel, type RoleStats, SPLITS, daysSpec, notRead, outcomesSpec, pagesWeekSpec, pileLines, pileName, pileQuery,
  pileTitle, postingsWeekSpec, queuedWords, rates, readSpec, rulesSpec, sentSpec, skippedWords, splitSpec, splitWords,
  stagesSpec, tabOf, unreadSpec, weeksOf, wentOutSpec, wentOutSub,
} from "../src/pages/insights/model";
import { sentSpec as weekSent, spentSpec, totals } from "../src/pages/tonight/thisweek-model";
import funnelJson from "../sample/funnel.json";
import emptyFunnel from "../sample/funnel@empty.json";
import kindsJson from "../sample/stats.kinds.json";
import forecast from "../sample/triage-all.json";
import daily from "../sample/stats.daily.json";

const FUNNEL = funnelJson as unknown as Funnel;
const KINDS = kindsJson as unknown as RoleStats;

/** Each mark's sentence as the chart draws it, at a width, and the table's rows as the panel shows them. */
function marks(spec: Parameters<typeof draw>[0]): string[] {
  const out: string[] = [];
  const walk = (node: unknown): void => {
    if (Array.isArray(node)) return node.forEach(walk);
    if (node && typeof node === "object" && "props" in node) {
      const props = (node as { props: Record<string, unknown> }).props;
      if (typeof props.head === "string" && typeof props.rest === "string") out.push(sentence(props.head, props.rest));
      walk(props.children);
    }
  };
  walk(draw(spec, 600).body);
  return out;
}

function tableRows(spec: Parameters<typeof tableOf>[0]): string[][] {
  const t = tableOf(spec);
  return t.rows.map((r) => t.columns.map((c) => String(r.cells[c.key] ?? "")));
}

describe("the funnel", () => {
  it("draws the stages on the log axis, each with its share of the step above, a good answer apart from turned down, and its table holds them", () => {
    const spec = stagesSpec(FUNNEL);
    expect(spec.rows.map((r) => [r.label, r.value])).toEqual([["Found", 2614], ["Triaged", 1873], ["Tailored", 36],
                                                              ["Sent", 9], ["Good answer", 3], ["Turned down", 1]]);
    expect(spec.rows.map((r) => r.note ?? "")).toEqual(["", "71.7% of the step above", "1.9% of the step above",
                                                        "25.0% of the step above", "33.3% of sent", "11.1% of sent"]);
    expect(marks(spec)[2]).toBe("36 postings. 1.9% of the step above. Tailored.");
    expect(tableRows(spec)[2]).toEqual(["Tailored", "36 postings", "1.9% of the step above"]);
    expect(stagesSpec(emptyFunnel as unknown as Funnel).rows.every((r) => r.note === undefined)).toBe(true);
  });

  it("gives the five rates, good answers and turned down each N of M, and None yet with no share", () => {
    expect(rates(FUNNEL).map((r) => [r.name, r.figure, r.said])).toEqual([
      ["Consider pages sent", "25%", "2 of 8 consider pages tailored."],
      ["Pages changed before sending", "50%", "3 of 6 sent pages where you said how it went out."],
      ["Changed because of a review fix", "33%", "2 of 6. 3 sent pages don't say how they went out yet."],
      ["Good answers", "3 of 9", "Sent applications that got a screen, an onsite or an offer."],
      ["Turned down", "1 of 9", "Sent applications the company said no to."],
    ]);
    expect(rates(emptyFunnel as unknown as Funnel).map((r) => r.figure)).toEqual(["None yet", "None yet", "None yet", "0 of 0", "0 of 0"]);
  });

  it("puts the weeks oldest first, a quiet week as zeros, and each week chart's table holds its numbers", () => {
    const weeks = weeksOf(FUNNEL);
    expect(weeks.map((w) => w.week)).toEqual(["2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"]);
    expect(weeks[1]).toMatchObject({ added: 0, sent: 0, days_to_send: null });
    const postings = postingsWeekSpec(weeks);
    expect(postings.cats).toEqual(["Oct 19", "Oct 26", "Nov 2", "Nov 9", "Nov 16", "Nov 23"]);
    expect(marks(postings)[0]).toBe("853 postings found, 507 postings triaged. Oct 19.");
    expect(tableRows(postings)[0]).toEqual(["Oct 19", "853 postings", "507 postings"]);
    const pages = pagesWeekSpec(weeks);
    expect(pages.series.map((s) => s.name)).toEqual(["Tailored", "Sent", "Any answer"]);
    expect(tableRows(pages)[4]).toEqual(["Nov 16", "12 pages", "4 pages", "2 pages"]);
    const days = daysSpec(weeks);
    expect(days.cats).toEqual(["Nov 2", "Nov 9", "Nov 16", "Nov 23"]);           // a week that sent none is left out
    expect(marks(days)).toEqual(["6 days. Nov 2.", "4.5 days. Nov 9.", "3.5 days. Nov 16.", "2 days. Nov 23."]);
    expect(tableRows(days).map((r) => r[1])).toEqual(["6 days", "4.5 days", "3.5 days", "2 days"]);
    expect(weeksOf(emptyFunnel as unknown as Funnel)).toEqual([]);
  });

  it("draws the outcomes and how pages went out, a zero still shown, the drop reasons in the subtitle", () => {
    const out = outcomesSpec(FUNNEL);
    expect(out.rows.map((r) => [r.label, r.value])).toEqual([["Pending", 5], ["Screen", 2], ["Onsite", 1], ["Offer", 0], ["Turned down", 1]]);
    expect(marks(out)[3]).toBe("0 applications. Offer.");
    const went = wentOutSpec(FUNNEL);
    expect(went.rows.map((r) => r.label)).toEqual(["Sent as is", "Sent after Revise with the review's fixes",
                                                   "Sent after my own changes, no review fix", "Dropped", "Not said yet"]);
    expect(went.rows.map((r) => r.value)).toEqual([3, 2, 1, 2, 30]);
    expect(wentOutSub(FUNNEL)).toBe("Pages. Dropped because: the role, on a closer read 1; the posting closed 1.");
    expect(wentOutSub(emptyFunnel as unknown as Funnel)).toBe("Pages. None was dropped.");
  });

  it("breaks down by each split in words, its marks and table the same numbers", () => {
    for (const s of SPLITS) {
      const spec = splitSpec(FUNNEL, s.key);
      expect(spec.heading).toBe(s.heading);
      const rows = tableRows(spec);
      expect(rows.length).toBe(FUNNEL.splits[s.key].length);
      marks(spec).forEach((m, i) => expect(m).toBe(`${rows[i]![1]} tailored, ${rows[i]![2]} sent, ${rows[i]![3]} good answers. ${rows[i]![0]}.`));
    }
    expect(splitSpec(FUNNEL, "verdict").cats).toEqual(["Not triaged", "Skip", "Apply", "Consider", "Blocked"]);
    expect(splitWords("variant", "none")).toBe("No version");
    expect(splitWords("variant", "B")).toBe("Version B");
    expect(splitWords("source", "manual")).toBe("Added by you");
    expect(splitWords("site", "greenhouse")).toBe("Greenhouse");
    expect(splitWords("site", "smartrecruiters")).toBe("Smartrecruiters");
  });

  it("opens Funnel for an address it doesn't know", () => {
    expect(tabOf("funnel")).toBe("funnel");
    expect(tabOf("kinds")).toBe("kinds");
    expect(tabOf("stats")).toBeNull();
    expect(tabOf(undefined)).toBeNull();
  });
});

describe("by kind of role", () => {
  it("stacks the model's verdicts a kind, the total at the end", () => {
    const spec = readSpec(KINDS);
    expect(spec.series).toEqual(["Apply", "Consider", "Skip"]);
    const backend = spec.rows.find((r) => r.label === "Backend")!;
    expect(backend.parts).toEqual([7, 4, 19]);
    expect(marks(spec).find((m) => m.endsWith("Backend."))).toBe("30 postings. 7 apply, 4 consider, 19 skip. Backend.");
  });

  it("draws not read yet hollow, a bar a kind with any, each a button that asks for its pile", () => {
    const asked: string[] = [];
    const spec = unreadSpec(KINDS, (k) => asked.push(k.key));
    expect(spec.rows.every((r) => r.hollow)).toBe(true);
    expect(spec.rows.map((r) => [r.label, r.value])).toEqual(KINDS.kinds.filter((k) => notRead(k) > 0).map((k) => [k.label, notRead(k)]));
    expect(spec.rows.find((r) => r.label === "Research")!.value).toBe(15);
    spec.rows[0]!.act!.run();
    expect(asked).toEqual(["research"]);
    expect(JSON.stringify(spec)).not.toContain("run");                     // its signature: numbers and words only
  });

  it("counts what the free rules stopped, and leaves the kinds with no page out of tailored and sent", () => {
    const rules = rulesSpec(KINDS);
    expect(rules.rows.length).toBe(KINDS.kinds.length);
    expect(rules.rows.find((r) => r.label === "Other")!.value).toBe(800 + 300 + 900 + 4100 + 889 + 12);
    const sent = sentSpec(KINDS);
    expect(sent.cats).toEqual(KINDS.kinds.filter((k) => k.tailored > 0).map((k) => k.label));
    expect(sent.cats).not.toContain("Quant and trading");
    const general = KINDS.kinds.find((k) => k.key === "general")!;
    expect(skippedWords(general, KINDS.rules)).toEqual(["citizenship or permanent residency 2", "outside the US 300",
                                                        "short-term or contract 90", "off-target title 150",
                                                        "outside your field 60: security 60"]);
  });

  it("asks for a pile by kind, group and source, and words its question and its price", () => {
    const backend = KINDS.kinds.find((k) => k.key === "backend")!;
    expect(pileQuery({ kind: backend, group: "senior" }, "all")).toEqual({ kind: "backend", group: "senior" });
    expect(pileQuery({ kind: backend, group: null }, "you")).toEqual({ kind: "backend", added_by: "you" });
    expect(pileQuery({ kind: null, group: "other" }, "poller")).toEqual({ group: "other", added_by: "poller" });
    expect(pileQuery({ kind: KINDS.total, group: null }, "all")).toEqual({});
    expect(pileName({ kind: backend, group: "qa" }, KINDS.groups)).toBe("Backend, Testing and QA");
    expect(pileName({ kind: null, group: null }, KINDS.groups)).toBe("every kind, every group");
    expect(pileTitle(forecast)).toBe("Triage 128 postings?");
    expect(pileTitle({ postings: 1 })).toBe("Triage 1 posting?");
    expect(pileLines(forecast, "Backend, every group")).toEqual([
      "128 postings not read yet in this pile (Backend, every group), none with a triage in line.",
      "The free rules stop 17 of them: no model reads them.",
      "Read in this order: Other 88, Senior 40.",
    ]);
    expect(pileLines({ ...forecast, gate_1: 1, groups: [] }, "x")[1]).toBe("The free rules stop 1 of them: no model reads it.");
    expect(pileLines({ ...forecast, gate_1: 0 }, "x")[1]).toBe("The free rules stop none of them.");
    expect(pileQuote(forecast.estimate, 111)).toEqual({
      figure: "$1.89 to $3.00", quoted: null,
      line: "111 go to the model, at $0.02 to $0.03 each: the middle half of your last 30 triages." });
    expect(pileQuote({ ...forecast.estimate, n: 0, low: null, high: null }, 3))
      .toEqual({ figure: "", line: "3 go to the model. No cost yet: none has run.", quoted: null });
    expect(pileQuote(undefined, 3).figure).toBe("");
    expect(queuedWords({ queued: 12, job_ids: [], skipped: 0 })).toBe("Queued 12 triages.");
    expect(queuedWords({ queued: 1, job_ids: [], skipped: 2 })).toBe("Queued 1 triage. 2 no longer waiting, left as they are.");
  });

  it("reads on open, on focus when older than 30 s and after an action, never on a timer", () => {
    for (const q of [QUERIES.funnel, QUERIES.kinds]) {
      expect(q).toMatchObject({ everyMs: null, onOpen: true, onFocus: "stale", staleMs: 30_000, afterAction: true });
    }
  });
});

describe("a mark with an action", () => {
  it("is a button read out with what it does, pressed by Enter or Space", () => {
    const run = vi.fn();
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 500 });
    const spec = { form: "bars" as const, title: "Not read yet, by kind", unit: { one: "posting", many: "postings" },
                   heading: "Kind", rows: [{ label: "Backend", value: 12, hollow: true, act: { words: "Send this pile to the model.", run } }] };
    const view = render(createElement(Chart, { spec }));
    const mark = view.container.querySelector<SVGGElement>("[data-mark=Backend]")!;
    expect(mark.getAttribute("role")).toBe("button");
    expect(mark.getAttribute("aria-label")).toBe("12 postings. Backend. Send this pile to the model.");
    fireEvent.keyDown(mark, { key: "Enter" });
    fireEvent.keyDown(mark, { key: " " });
    fireEvent.click(mark);
    expect(run).toHaveBeenCalledTimes(3);
    view.unmount();
    vi.unstubAllGlobals();
  });
});

describe("This week on Tonight", () => {
  it("draws the last 7 days, the spend against the day's limit, today outlined, with each 7 day total", () => {
    const spent = spentSpec(daily as never);
    expect(spent.cats.length).toBe(7);
    expect(spent.mini).toBe(true);
    expect(spent.limit).toEqual({ value: (daily as { ceiling: number }).ceiling, note: "The day's limit" });
    expect(spent.hollow?.index).toBe(6);
    const sent = weekSent(daily as never);
    expect(sent.cats).toEqual(spent.cats);
    const days = (daily as { daily: { spent: number; sent: number }[] }).daily.slice(-7);
    const dollars = days.reduce((a, d) => a + d.spent, 0);
    expect(totals(daily as never)).toEqual({ spent: `$${dollars.toFixed(2)}`, sent: `${days.reduce((a, d) => a + d.sent, 0)} sent` });
    expect(marks(sent).length).toBe(7);
  });
});
