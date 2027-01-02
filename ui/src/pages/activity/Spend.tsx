// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md). Spend: today's
// budget with the overdraft beside the limit, the calls made and the reset in the user's hour; an application's median; Credit
// left, drawn only when the API sends `credit`; the backlog as one sentence; Spent each day, a column a day for the
// last 14 days or 30 in dollars, the day's limit a dashed line and today outlined, its table behind the chart kit's
// switch; and the cost table for 7 or 30 days, each step's postings, total, the average and the median of a posting,
// and what the question quoted, so the quote and the bill read on one line. A part whose read fails says so in its
// place, and the rest stands.

import { Link } from "react-router";
import { resetWords } from "../../frame/words";
import { ChartPanel } from "../../kit/charts";
import { Fold } from "../../kit/Fold";
import { Segmented } from "../../kit/Segmented";
import { Table } from "../../kit/Table";
import {
  type ActivityRead, COST_WINDOWS, type Costs, DAILY_WINDOWS, type Daily, applicationWords, backlogWords, cents, costRows,
  costTotal, creditSince, creditWords, dailySpec, dailySub, todayWords,
} from "./model";

/** The Insights tab that holds the piles of postings not read yet, by kind of role, as Tonight's Not read yet links. */
const PILES = "/insights/kinds";

/** A part's state: its reply, or the sentence its read failed with, or neither while it is out. */
export interface Read<T> {
  readonly data: T | undefined;
  readonly failed: string | null;
}

function Missing({ name, failed }: { readonly name: string; readonly failed: string | null }) {
  return failed
    ? <p className="ac-said" role="alert" data-failed={name}>{`${name}: ${failed}`}</p>
    : <p className="ac-note" aria-busy="true" data-loading={name}>{`${name}: loading.`}</p>;
}

function Today({ activity }: { readonly activity: ActivityRead }) {
  const t = todayWords(activity.budget);
  const reset = resetWords(activity.budget.resets_at);
  return (
    <div className="tn-panel ac-stat" data-stat="today">
      <h3>Today</h3>
      <p className="ac-big" data-today="">{t.spent}</p>
      {t.overdraft ? <p className="ac-note" data-overdraft="">{t.overdraft}</p> : null}
      <p className="ac-note" data-calls="">{t.calls}</p>
      {reset ? <p className="ac-note" data-reset="">{reset}</p> : null}
    </div>
  );
}

function Application({ costs }: { readonly costs: Costs }) {
  const median = costs.application.median;
  return (
    <div className="tn-panel ac-stat" data-stat="application">
      <h3>One application, triage to page</h3>
      {median !== null ? <p className="ac-big" data-median="">{cents(median)}</p> : null}
      <p className="ac-note">{applicationWords(costs)}</p>
    </div>
  );
}

function CreditLeft({ costs }: { readonly costs: Costs }) {
  const words = creditWords(costs.credit, costs.application.median);
  if (words === null || costs.credit === null) return null;
  return (
    <div className="tn-panel ac-stat" data-stat="credit">
      <h3>Credit left</h3>
      <p className="ac-big" data-credit="">{words.left}</p>
      {words.more ? <p className="ac-note" data-credit-more="">{words.more}</p> : null}
      <p className="ac-note">{creditSince(costs.credit)}</p>
    </div>
  );
}

export interface SpendProps {
  readonly activity: ActivityRead;
  readonly nightBudget: number | null;
  readonly costs: Read<Costs>;
  readonly costDays: number;
  readonly onCostDays: (days: number) => void;
  readonly daily: Read<Daily>;
  readonly dailyDays: number;
  readonly onDailyDays: (days: number) => void;
}

export function Spend({ activity, nightBudget, costs, costDays, onCostDays, daily, dailyDays, onDailyDays }: SpendProps) {
  const c = costs.data;
  const rows = c ? costRows(c) : [];
  return (
    <section className="ac-sec" aria-labelledby="ac-h-spend" data-section="spend">
      <div className="ac-sec-hd"><h2 id="ac-h-spend">Spend</h2></div>
      <div className="ac-stats">
        <Today activity={activity} />
        {c ? <Application costs={c} /> : <div className="tn-panel ac-stat"><Missing name="Costs" failed={costs.failed} /></div>}
        {c ? <CreditLeft costs={c} /> : null}
      </div>
      <div className="ac-backlog" data-section="backlog">
        <h3>Not read yet</h3>
        <p data-backlog="">{backlogWords(activity.backlog, activity.budget, nightBudget)}</p>
        {activity.backlog.waiting ? <Link className="tn-link" to={PILES}>Choose what to read first</Link> : null}
      </div>
      {daily.data ? (
        <ChartPanel spec={dailySpec(daily.data)} sub={dailySub(daily.data)} level={3} empty="No day to show yet."
                    tools={(
                      <Segmented label="Days shown" value={String(dailyDays)} onChange={(k) => onDailyDays(Number(k))}
                                 items={DAILY_WINDOWS.map((d) => ({ key: String(d), label: `${d} days` }))} />
                    )} />
      ) : <div className="chart-panel"><Missing name="Spent each day" failed={daily.failed} /></div>}
      <div className="ac-costs" data-section="costs">
        <div className="ac-sec-hd">
          <h3 id="ac-h-costs">Each step</h3>
          <Segmented label="Cost window" value={String(costDays)} onChange={(k) => onCostDays(Number(k))}
                     items={COST_WINDOWS.map((d) => ({ key: String(d), label: `${d} days` }))} />
        </div>
        {c ? (
          <>
            <Table label={`What each step cost in the last ${c.days} days`} empty={`No model calls in the last ${c.days} days.`}
                   columns={[{ key: "label", label: "Step" }, { key: "postings", label: "Postings", align: "right" },
                             { key: "total", label: "Total", align: "right" },
                             { key: "average", label: "Each, on average", align: "right" },
                             { key: "median", label: "Median", align: "right" },
                             { key: "quoted", label: "What the question quotes", align: "right" }]}
                   rows={rows.map((r) => ({ key: r.key, name: r.label, cells: {
                     label: <span className="ac-step"><b>{r.label}</b><i className="ac-share" aria-hidden="true"
                                                                            style={{ width: `${Math.round(r.share * 100)}%` }} /></span>,
                     postings: r.postings, total: r.total, average: r.average, median: r.median,
                     quoted: <span className="soft">{r.quoted}</span>,
                   } }))} />
            {rows.length ? <p className="ac-note" data-cost-total="">{`All steps: ${costTotal(c)}.`}</p> : null}
            <Fold summary="About the quotes">
              <p>Before a paid job starts, its question shows a range. For the jobs of a step that kept theirs, this
                column gives that range for one job, on average, and what those same jobs cost each, every pass counted,
                so the quote and the bill read on one line.</p>
            </Fold>
          </>
        ) : <Missing name="Costs" failed={costs.failed} />}
      </div>
    </section>
  );
}
