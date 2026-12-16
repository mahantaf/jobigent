// Implements docs/architecture.md §6 (Proof, the new interface: Charts; docs/console/charts.md). The kit page's charts
// (issue 481): each of the five forms in its panel with the Chart and Table switch, a legend for two and three series,
// hollow marks, Tonight's two small charts, every form again in a box 358 px wide with labels too long for it, and
// two buttons: one refreshes with the same numbers, as the page's poll does, and one with new numbers. They sit in a
// fold, drawn only once it opens, so the kit page's other tests don't wait on a hundred marks; `?charts` in the
// address opens it from the start.

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { Button, Fold } from "../../kit";
import { Chart, ChartPanel, type ChartSpec } from "../../kit/charts";

const WEEKS = ["Oct 13", "Oct 20", "Oct 27", "Nov 3", "Nov 10", "Nov 17"];
const DAYS = ["Nov 11", "Nov 12", "Nov 13", "Nov 14", "Nov 15", "Nov 16", "Nov 17", "Nov 18", "Nov 19", "Nov 20",
              "Nov 21", "Nov 22", "Nov 23", "Nov 24"];
const POSTINGS = { one: "posting", many: "postings" };
const PAGES = { one: "page", many: "pages" };
const APPLICATIONS = { one: "application", many: "applications" };
const DAYS_UNIT = { one: "day", many: "days" };

/** The numbers each chart draws; `turn` 1 changes some of them. */
function numbers(turn: number) {
  const more = turn % 2 === 1 ? 1 : 0;
  return {
    added: [412, 388, 455, 501, 377, 436 + more * 40],
    read: [96, 120, 88, 140, 131, 152 + more * 18],
    tailored: [9, 12, 7, 14, 11, 13 + more * 3],
    sent: [6, 9, 5, 10, 8, 9 + more * 2],
    answered: [1, 2, 0, 3, 2, 1 + more],
    spend: [3.12, 4.85, 2.4, 6.02, 5.5, 3.9, 4.4, 7.25, 2.1, 3.3, 4.75, 5.9, 6.4, 1.85 + more],
    sentDays: [1, 0, 2, 1, 3, 0, 1, 2, 2, 0, 1, 3, 1, 0 + more],
    daysToSend: [5.5, 4, 4.5, 3, 3.5, 2.5 + more],
  };
}

function specs(turn: number): Record<string, ChartSpec> {
  const n = numbers(turn);
  return {
    weeks: {
      form: "columns", title: "Postings each week", unit: POSTINGS, heading: "Week of", cats: WEEKS,
      series: [{ name: "Added", values: n.added }, { name: "Read by the model", values: n.read }],
    },
    pages: {
      form: "columns", title: "Pages each week", unit: PAGES, heading: "Week of", cats: WEEKS,
      series: [{ name: "Tailored", values: n.tailored }, { name: "Sent", values: n.sent }, { name: "Answered", values: n.answered }],
    },
    spend: {
      form: "columns", title: "Spent each day", unit: "$", heading: "Day", cats: DAYS,
      series: [{ name: "Spent", values: n.spend }], hollow: { index: DAYS.length - 1, note: "So far: today isn't over" },
    },
    unread: {
      form: "bars", title: "Not read yet, by kind", unit: POSTINGS, heading: "Kind",
      rows: [
        { label: "Added by you", value: 4, hollow: true, note: "Not read yet" },
        { label: "Other", value: 212, hollow: true, note: "Not read yet" },
        { label: "Research", value: 37, hollow: true, note: "Not read yet" },
        { label: "Testing and QA", value: 18, hollow: true, note: "Not read yet" },
        { label: "Senior", value: 9 + turn % 2, hollow: true, note: "Not read yet" },
      ],
    },
    kinds: {
      form: "stacked", title: "Read by the model, by kind", unit: POSTINGS, heading: "Kind",
      series: ["Apply", "Consider", "Skip"],
      rows: [
        { label: "Software Engineer", parts: [14, 22, 61] },
        { label: "Machine Learning Engineer", parts: [9, 13, 30] },
        { label: "Backend", parts: [5, 11, 44 + turn % 2] },
        { label: "Research", parts: [2, 4, 19] },
        { label: "Full stack", parts: [0, 3, 12] },
      ],
    },
    funnel: {
      form: "dots", title: "From found to answered", unit: POSTINGS, heading: "Stage",
      rows: [
        { label: "Found", value: 27120 },
        { label: "Past the free rules", value: 6410, note: "23.6% of the step above" },
        { label: "Read by the model", value: 811, note: "12.7% of the step above" },
        { label: "Tailored", value: 66 + turn % 2, note: "8.1% of the step above" },
        { label: "Sent", value: 47, note: "71.2% of the step above" },
        { label: "Answered", value: 9, note: "19.1% of the step above" },
      ],
    },
    days: {
      form: "line", title: "Days from found to sent", unit: DAYS_UNIT, heading: "Week of", cats: WEEKS,
      values: n.daysToSend,
    },
    miniSpend: {
      form: "columns", title: "Spent each day, dollars", unit: "$", heading: "Day", cats: DAYS.slice(-7),
      series: [{ name: "Spent", values: n.spend.slice(-7) }], hollow: { index: 6, note: "So far: today isn't over" },
      mini: true, height: 56,
    },
    miniSent: {
      form: "columns", title: "Applications sent each day", unit: APPLICATIONS, heading: "Day", cats: DAYS.slice(-7),
      series: [{ name: "Sent", values: n.sentDays.slice(-7) }], mini: true, height: 56,
    },
  };
}

/** The same five forms with labels longer than a phone's room, for the 358 px box. */
function narrow(): ChartSpec[] {
  return [
    { form: "columns", title: "Pages each day, narrow", unit: PAGES, heading: "Day", cats: DAYS,
      series: [{ name: "Tailored", values: [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5, 8, 9, 7] },
               { name: "Sent", values: [2, 1, 3, 0, 4, 6, 1, 4, 3, 2, 4, 5, 6, 5] }] },
    { form: "bars", title: "Not read yet, narrow", unit: POSTINGS, heading: "Kind",
      rows: [{ label: "Senior Machine Learning Infrastructure Engineer", value: 1240 },
             { label: "Staff Software Engineer, Developer Productivity", value: 88, hollow: true },
             { label: "QA", value: 3 }] },
    { form: "stacked", title: "By kind, narrow", unit: POSTINGS, heading: "Kind", series: ["Apply", "Consider", "Skip"],
      rows: [{ label: "Applied Artificial Intelligence Research Engineer", parts: [120, 340, 1610] },
             { label: "Backend", parts: [4, 0, 9] }] },
    { form: "dots", title: "Funnel, narrow", unit: POSTINGS, heading: "Stage",
      rows: [{ label: "Found on every board and search", value: 127120 },
             { label: "Read by the model", value: 811, note: "0.6% of the step above, a long note" },
             { label: "Answered", value: 0 }] },
    { form: "line", title: "Days to send, narrow", unit: DAYS_UNIT, heading: "Day", cats: DAYS,
      values: [12, 9, 14, 8, 7, 6, 9, 5, 4, 6, 3, 4, 2, 1222] },
  ];
}

export function Charts() {
  const [search] = useSearchParams();
  const [open, setOpen] = useState(search.has("charts"));
  return (
    <section className="kit-sec" aria-labelledby="kit-charts" data-k="charts">
      <h2 id="kit-charts">Charts</h2>
      <Fold summary="The five forms, their legends and tables" open={open} onToggle={setOpen}>
        {open ? <Drawn /> : null}
      </Fold>
    </section>
  );
}

function Drawn() {
  const [turn, setTurn] = useState(0);
  const [refreshes, setRefreshes] = useState(0);
  // A refresh builds every spec anew, as a poll's new reply would, with the same numbers.
  const all = useMemo(() => specs(turn), [turn, refreshes]);
  const thin = useMemo(() => narrow(), []);
  return (
    <div className="kit-stack">
      <div className="kit-row">
        <Button kind="outlined" size="sm" data-k="refresh" onClick={() => setRefreshes((n) => n + 1)}>Refresh, same numbers</Button>
        <Button kind="outlined" size="sm" data-k="renumber" onClick={() => setTurn((n) => n + 1)}>New numbers</Button>
        <span className="kit-note" data-k="refreshes">{`Refreshed ${refreshes} ${refreshes === 1 ? "time" : "times"}.`}</span>
      </div>
      <div className="kit-charts">
        <div data-k="chart-weeks"><ChartPanel spec={all.weeks!} sub="Postings added and postings read by the model." /></div>
        <div data-k="chart-pages"><ChartPanel spec={all.pages!} sub="Pages tailored, applications sent, and answers." /></div>
        <div data-k="chart-spend"><ChartPanel spec={all.spend!} sub="Dollars a day, last 14 days. Today is outlined: it isn't over." /></div>
        <div data-k="chart-unread"><ChartPanel spec={all.unread!} sub="Postings that wait for the model, drawn hollow." /></div>
        <div data-k="chart-kinds"><ChartPanel spec={all.kinds!} sub="Postings. Each bar is one kind, split by verdict." /></div>
        <div data-k="chart-funnel"><ChartPanel spec={all.funnel!} sub="Postings, on a log scale: each gridline is ten times the one before." /></div>
        <div data-k="chart-days"><ChartPanel spec={all.days!} sub="Days, at the median, for applications sent that week." /></div>
        <div className="kit-panel kit-minis" data-k="chart-minis">
          <h3 className="kit-h3">Spent each day, dollars</h3>
          <Chart spec={all.miniSpend!} />
          <h3 className="kit-h3">Applications sent each day</h3>
          <Chart spec={all.miniSent!} />
        </div>
      </div>
      <h3 className="kit-h3">At 358 px</h3>
      <div className="kit-panel kit-358" data-k="charts-358">
        {thin.map((spec) => <Chart key={spec.title} spec={spec} />)}
      </div>
    </div>
  );
}
