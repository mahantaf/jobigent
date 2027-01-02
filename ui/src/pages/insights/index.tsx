// Implements docs/architecture.md §6 (Proof, the new interface: Insights; docs/console/insights.md). The Insights
// page, at #/insights/:tab: the plan's R7 (§4.6, §6.6, §12.5, §17.6), chart first (decision 9). Two tabs, Funnel
// (#/insights/funnel) and By kind of role (#/insights/kinds); any other tab opens Funnel. Each tab is one read, a
// query of queries.ts: GET /api/funnel, or GET /api/stats/kinds with the source the user picks, each its own reply; on open,
// on focus when older than 30 s, and after an action, never on a timer. Its heading and tabs draw at once; while the
// first read is out the tab shows grey panels; a first read that fails says the client's sentence with Try again, never
// a fixture; a later read that fails keeps what was drawn and says so above it. Charts are keyed by their numbers and
// the rest by key, so a refresh keeps scroll, focus, an open fold, an open menu, the switches and a pinned tooltip.

import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router";
import { queryOptions } from "../../api/queries";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Segmented } from "../../kit/Segmented";
import { Toaster } from "../../kit/Toast";
import { FunnelTab } from "./Funnel";
import { KindsTab } from "./Kinds";
import { type Source, TABS, type Tab, tabOf } from "./model";
import "../tonight/tonight.css";
import "./insights.css";

function Loading({ panels }: { readonly panels: number }) {
  return (
    <div className="in-tab" aria-busy="true" data-skeleton="">
      <p className="vh" role="status">Loading.</p>
      <div className="in-grid" aria-hidden="true">
        {Array.from({ length: panels }, (_, i) => (
          <div key={i} className="chart-panel in-skel">
            <span className="skel" style={{ width: "40%" }} />
            <span className="skel" style={{ width: "72%" }} />
            <span className="skel in-skel-box" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** A tab's read in its states: loading with grey panels and, past 8 s, Still loading; a first failure with Try again;
 * and a later failure above what was drawn. */
function Read<T>({ query, panels, children }: {
  readonly query: { data: T | undefined; error: Error | null; isFetching: boolean; refetch: () => unknown };
  readonly panels: number;
  readonly children: (data: T) => ReactNode;
}) {
  const waiting = query.data === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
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
  if (query.data !== undefined) {
    return (
      <>
        {query.error ? (
          <p className="in-said" role="alert" data-refresh-error="">
            {`${query.error.message} What shows below is from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <div className="page-in" data-page="">{children(query.data)}</div>
      </>
    );
  }
  if (!waiting && query.error) {
    return (
      <p className="in-said" role="alert" data-page-error="">
        {query.error.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
      </p>
    );
  }
  return (
    <>
      <Loading panels={panels} />
      {still ? (
        <p className="in-said" role="status" data-still="">
          {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
        </p>
      ) : null}
    </>
  );
}

function Funnel() {
  const query = useQuery(queryOptions("funnel"));
  return <Read query={query} panels={4}>{(f) => <FunnelTab funnel={f} />}</Read>;
}

function Kinds() {
  const [source, setSource] = useState<Source>("all");
  const query = useQuery({ ...queryOptions("kinds", { query: { source } }), placeholderData: (last) => last });
  return (
    <Read query={query} panels={4}>
      {(s) => <KindsTab stats={s} source={source} onSource={setSource} />}
    </Read>
  );
}

export function Component() {
  const { tab: param } = useParams();
  const tab = tabOf(param);
  const navigate = useNavigate();
  if (tab === null) return <Navigate to="/insights/funnel" replace />;
  return (
    <div className="tn-page in-page">
      <h1>Insights</h1>
      <div className="in-tabs">
        <Segmented label="Insights" value={tab} onChange={(k) => navigate(`/insights/${k as Tab}`)}
                   items={TABS.map((t) => ({ key: t.key, label: t.label }))} />
      </div>
      {tab === "funnel" ? <Funnel /> : <Kinds />}
      <Toaster />
    </div>
  );
}
