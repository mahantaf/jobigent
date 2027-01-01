// Implements docs/architecture.md §6 (Proof, the new interface: Insights; docs/console/insights.md). The Funnel tab,
// chart first (decision 9, the plan's §4.6): From found to answered on its log axis, the five rates as figures,
// Postings each week and Pages each week as columns, Days from found to sent as a line, Where sent applications stand
// and How pages went out as bars, and Tailored, sent and answered broken down by verdict, version, source or site. Each
// chart in its panel with its title, the line naming its unit and the Chart and Table switch. From GET /api/funnel
// alone.

import { useState } from "react";
import { ChartPanel } from "../../kit/charts";
import { Segmented } from "../../kit/Segmented";
import { Table } from "../../kit/Table";
import {
  DAYS_SUB, type Funnel, OUTCOMES_SUB, PAGES_WEEK_SUB, POSTINGS_WEEK_SUB, SPLITS, STAGES, STAGES_SUB, type Split,
  daysSpec, daysWords, goodAnswers, outcomesSpec, pagesWeekSpec, postingsWeekSpec, rates, splitSpec, splitSub, splitWords, stagesSpec,
  weeksOf, wentOutSpec, wentOutSub,
} from "./model";

function Rates({ funnel }: { readonly funnel: Funnel }) {
  return (
    <section className="in-rates" aria-labelledby="in-h-rates" data-section="rates">
      <h2 id="in-h-rates" className="vh">The five rates</h2>
      {rates(funnel).map((r) => (
        <div key={r.key} className="in-rate" data-rate={r.key}>
          <span className="in-rate-fig" data-figure="">{r.figure}</span>
          <span className="in-rate-name">{r.name}</span>
          <span className="in-rate-said">{r.said}</span>
        </div>
      ))}
    </section>
  );
}

function pages(n: number): string {
  return `${n} ${n === 1 ? "page" : "pages"}`;
}

/** The breakdown's table: the chart's three columns, and beside them the turned down, the postings found and
 * triaged and the days to send, as the classic console's four tables gave them. */
function SplitTable({ funnel, split }: { readonly funnel: Funnel; readonly split: Split }) {
  const heading = SPLITS.find((s) => s.key === split)!.heading;
  return (
    <Table label={`Tailored, sent and answered, ${SPLITS.find((s) => s.key === split)!.label.toLowerCase()}`}
           empty="No posting yet."
           columns={[{ key: "label", label: heading }, ...STAGES.map((s) => ({ key: s.key, label: s.label, align: "right" as const })),
                     { key: "good", label: "Good answers", align: "right" }, { key: "turned_down", label: "Turned down", align: "right" },
                     { key: "days", label: "Days to send", align: "right" }]}
           rows={funnel.splits[split].map((r) => ({
             key: r.key,
             cells: { label: splitWords(split, r.key), added: r.added.toLocaleString("en-US"),
                      triaged: r.triaged.toLocaleString("en-US"), tailored: pages(r.tailored), sent: pages(r.sent),
                      good: pages(goodAnswers(r.outcomes)), turned_down: pages(r.outcomes.turned_down),
                      days: daysWords(r.days_to_send) },
           }))} />
  );
}

export function FunnelTab({ funnel }: { readonly funnel: Funnel }) {
  const [split, setSplit] = useState<Split>("verdict");
  const weeks = weeksOf(funnel);
  return (
    <div className="in-tab" data-tab="funnel">
      <ChartPanel grow spec={stagesSpec(funnel)} sub={STAGES_SUB} level={2} />
      <Rates funnel={funnel} />
      <section className="in-sec" aria-labelledby="in-h-weeks" data-section="weeks">
        <div className="in-sec-hd">
          <h2 id="in-h-weeks">Each week</h2>
          <p className="in-note">Each step counted in the week it happened, Monday first.</p>
        </div>
        <div className="in-grid">
          <ChartPanel grow spec={postingsWeekSpec(weeks)} sub={POSTINGS_WEEK_SUB} empty="No posting found yet." />
          <ChartPanel grow spec={pagesWeekSpec(weeks)} sub={PAGES_WEEK_SUB} empty="No page tailored yet." />
          <ChartPanel grow spec={daysSpec(weeks)} sub={DAYS_SUB} empty="No application sent yet." />
          <ChartPanel grow spec={outcomesSpec(funnel)} sub={OUTCOMES_SUB} />
        </div>
      </section>
      <section className="in-sec" aria-labelledby="in-h-split" data-section="split">
        <div className="in-sec-hd"><h2 id="in-h-split">Broken down</h2></div>
        <div className="in-grid">
          <ChartPanel grow spec={splitSpec(funnel, split)} sub={splitSub(split)} empty="No posting yet."
                      table={<SplitTable funnel={funnel} split={split} />}
                      tools={<Segmented label="Broken down by" value={split} onChange={(k) => setSplit(k as Split)}
                                        items={SPLITS.map((s) => ({ key: s.key, label: s.label }))} />} />
          <ChartPanel grow spec={wentOutSpec(funnel)} sub={wentOutSub(funnel)} />
        </div>
      </section>
    </div>
  );
}
