// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md). The Activity page,
// at #/activity: the plan's R5 (§4.7, §12.5, §17.2). Working now and Nightly side by side, Spend, and Last finished.
// Four reads, each a query of queries.ts: GET /api/activity and GET /api/nightly every 5 s while the page is open and
// the tab visible, never while the last one waits, on focus and after an action; GET /api/costs and GET
// /api/stats/daily on open, on focus when older than 30 s and after an action, each window its own reply. Its heading
// draws at once; while the first read of GET /api/activity is out each section shows grey rows; a first read that fails
// says the client's sentence with Try again, never a fixture; a later read that fails keeps what was drawn and says so
// above it; any other read that fails says so in its own part's place. Everything is keyed, so a refresh keeps scroll,
// focus, an open fold, an open menu, typed text and a pinned highlight.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { queryOptions } from "../../api/queries";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Table } from "../../kit/Table";
import { Toaster } from "../../kit/Toast";
import type { Nightly } from "../tonight/model";
import { NightlyPanel } from "./Night";
import { Spend } from "./Spend";
import { WorkingNow } from "./Working";
import { type ActivityRead, type RecentJob, finished } from "./model";
import "../tonight/tonight.css";
import "./activity.css";

function LastFinished({ recent }: { readonly recent: readonly RecentJob[] }) {
  const rows = recent.map((j) => finished(j));
  return (
    <section className="ac-sec" aria-labelledby="ac-h-finished" data-section="finished">
      <div className="ac-sec-hd"><h2 id="ac-h-finished">Last finished</h2></div>
      <Table label="Last finished" empty="No job has finished yet."
             columns={[{ key: "when", label: "Finished" }, { key: "what", label: "Job" }, { key: "posting", label: "Posting" },
                       { key: "took", label: "Took", align: "right" }]}
             rows={rows.map((r) => ({ key: r.key, name: `${r.what}, ${r.when}`, cells: {
               when: <time title={r.whenFull}>{r.when}</time>,
               what: <>{r.priority ? <span className="tag prio">{`Priority ${r.priority}`}</span> : null}{r.what}</>,
               posting: r.posting, took: r.took,
             } }))} />
    </section>
  );
}

function Loading() {
  const lines = (n: number) => Array.from({ length: n }, (_, j) => (
    <span key={j} className="skel" style={{ width: `${[62, 84, 70, 48][j % 4]}%` }} />
  ));
  return (
    <div className="ac-body" aria-busy="true" data-skeleton="">
      <p className="vh" role="status">Loading.</p>
      <div className="ac-grid" aria-hidden="true">
        <div className="tn-panel"><div className="tn-panel-bd">{lines(8)}</div></div>
        <div className="tn-panel"><div className="tn-panel-bd">{lines(8)}</div></div>
      </div>
      <div className="ac-stats" aria-hidden="true">
        {[0, 1, 2].map((i) => <div key={i} className="tn-panel"><div className="tn-panel-bd">{lines(3)}</div></div>)}
      </div>
    </div>
  );
}

function failure(error: Error | null): string | null {
  return error ? error.message : null;
}

function Page({ activity, now }: { readonly activity: ActivityRead; readonly now: Date }) {
  const [costDays, setCostDays] = useState(7);
  const [dailyDays, setDailyDays] = useState(14);
  const nightly = useQuery(queryOptions("nightly", { active: true }));
  // The window drawn stays until the one the user picked lands, so nothing on the page moves meanwhile (issue 1463).
  const costs = useQuery({ ...queryOptions("costs", { query: { days: costDays } }), placeholderData: keepPreviousData });
  const daily = useQuery({ ...queryOptions("daily", { query: { days: dailyDays } }), placeholderData: keepPreviousData });
  const n: Nightly | null = nightly.data ?? null;
  return (
    <div className="ac-body page-in" data-page="">
      <div className="ac-grid">
        <WorkingNow activity={activity} />
        <NightlyPanel nightly={n} failed={n ? null : failure(nightly.error)} night={activity.night} now={now}
          companies={activity.night_companies} />
      </div>
      <Spend activity={activity} nightBudget={n ? n.budget : activity.night.budget}
             costs={{ data: costs.data, failed: costs.data ? null : failure(costs.error) }}
             costDays={costDays} onCostDays={setCostDays}
             daily={{ data: daily.data, failed: daily.data ? null : failure(daily.error) }}
             dailyDays={dailyDays} onDailyDays={setDailyDays} />
      <LastFinished recent={activity.recent} />
    </div>
  );
}

export function Component() {
  const query = useQuery(queryOptions("activity", { active: true }));
  const read: ActivityRead | undefined = query.data;
  const waiting = read === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => setNow(new Date()), [query.dataUpdatedAt]);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((t) => t + 1);
    void query.refetch();
  };
  let body: ReactNode;
  if (read !== undefined) {
    body = (
      <>
        {query.error ? (
          <p className="ac-said" role="alert" data-refresh-error="">
            {`${query.error.message} What shows below is from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <Page activity={read} now={now} />
      </>
    );
  } else if (!waiting && query.error) {
    body = (
      <p className="ac-said" role="alert" data-page-error="">
        {query.error.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
      </p>
    );
  } else {
    body = (
      <>
        <Loading />
        {still ? (
          <p className="ac-said" role="status" data-still="">
            {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
          </p>
        ) : null}
      </>
    );
  }
  return (
    <div className="tn-page ac-page">
      <h1>Activity</h1>
      <p className="ac-lede">What is running, what the night did, and what it all cost. Times are yours.</p>
      {body}
      <Toaster />
    </div>
  );
}
