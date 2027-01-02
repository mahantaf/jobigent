// Implements docs/architecture.md §6 (Proof, the new interface: The workspace; docs/console/workspace.md). The
// workspace, at #/page/:applicationId/:tab: the plan's E4 (§4.3, §3, §7.1 moments 2 and 3, §17.3). One read, GET
// /api/applications/{application_id}, on open, on focus and after an action, and every 3 s only while one of its jobs
// runs or a fill is open (§12.5); a reload reopens the same tab. The header (Header.tsx); the page (Paper.tsx), at
// 1280 px and wider 1.3 parts to the pane's 1 and never under 640 px, from 1100 to 1279 px 58%, and below 1100 px the
// pane's first tab at full width up to 900 px; the pane, which sticks and scrolls by itself, with Review, Revise, Form,
// Posting and History (and Compare while a revised page waits); Review draws the review, whichever engine made it
// (ReviewTab.tsx, issue 469); Revise turns the fixes and the user's words into a revised page (ReviseTab.tsx, issue 470);
// Compare sets the two pages side by side, built from the pages (CompareTab.tsx, issue 471); Form draws the writer's
// marks (FormTab.tsx, issue 713) and where the form is (FormLine.tsx, issue 472); under the header, the fill bar on the
// extension's path (FillBar.tsx, issue 472), whose state is held here, so the read is asked every 3 s while it is open
// and a send recorded elsewhere turns it green. Changing tab replaces the
// address, so Back still leaves the workspace; `1` to `5` change tab, `[` and `]` open the previous and next application in Tonight's order,
// and Esc goes back. Moment 3: on previous and next the header and the pane slide 16 px and fade in over 200 ms, and
// the paper only fades. Back returns to the page it came from, which restores its scroll and focus (moment 2,
// PageView). The read is keyed, its tabs and open folds are the page's own state, so a refresh moves nothing. The
// highlight (HighlightProvider.tsx, issue 475) is held here, around the page column and the pane, its proofs read from the
// review's card and the page view; below 1100 px its sheet's "Show it on the page" opens the page's tab.

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { queryOptions } from "../../api/queries";
import { type Key, useKeys } from "../../frame/keys";
import { focusHeading } from "../../frame/PageView";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Tabs } from "../../kit/Segmented";
import { Toaster, toast } from "../../kit/Toast";
import { layers } from "../../kit/layers";
import { useOwnScroll } from "../../kit/ownScroll";
import { CompareTab } from "./CompareTab";
import { FillBar, FillContext, useFill } from "./FillBar";
import { Header } from "./Header";
import { FormTab } from "./FormTab";
import { HistoryTab } from "./HistoryTab";
import { proofsOf } from "./highlight";
import { HighlightProvider } from "./HighlightProvider";
import {
  type AnyTab, NARROW_PX, type Neighbour, PHONE_PX, type Read, addressOf, backOf, headingOf, pageKey, runningOrFilling,
  stepTo, tabOf, tabOfKey, tabsOf,
} from "./model";
import { Paper } from "./Paper";
import { PostingTab } from "./PostingTab";
import { ReviewTab } from "./ReviewTab";
import { cardOf } from "./review";
import { ReviseTab } from "./ReviseTab";
import { dropAllKept } from "./form";
import "./workspace.css";

/** Where the pane stands beside the page and scrolls on its own (issue 998). */
const BESIDE = `(min-width: ${NARROW_PX}px)`;

export const KEYS = {
  tabs: "Review, Revise, Form, Posting, History",
  step: "The previous and the next application in Tonight's order",
  back: "Back to the page you came from",
} as const;

/** Whether a media query holds, followed as it changes. */
function useMedia(query: string): boolean {
  const read = () => typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [holds, setHolds] = useState(read);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const list = window.matchMedia(query);
    const change = () => setHolds(list.matches);
    change();
    list.addEventListener("change", change);
    return () => list.removeEventListener("change", change);
  }, [query]);
  return holds;
}

/** An application's heading, its title (issue 1460), from Tonight's read already in the query client, so it is right at
 * once. */
function useKnownName(applicationId: number): string | null {
  const client = useQueryClient();
  return useMemo(() => {
    // Any of Tonight's reads, its sort and words in the key since issue 1081.
    for (const [, tonight] of client.getQueriesData<Record<string, unknown>>({ queryKey: ["tonight"] })) {
      if (!tonight) continue;
      for (const lane of ["needs", "ready", "almost", "moving"]) {
        const rows = tonight[lane];
        if (!Array.isArray(rows)) continue;
        const hit = rows.find((r: { application_id?: unknown }) => r.application_id === applicationId) as
          { title?: string | null; company?: string | null } | undefined;
        const heading = hit === undefined ? null : headingOf(hit);
        if (heading !== null) return heading;
      }
    }
    return null;
  }, [client, applicationId]);
}

/** Which way the parts slide on previous and next (moment 3): from the right for next, from the left for previous. */
type Swap = "l" | "r" | null;

function Workspace({ read, shownFor, tab, narrow, phone, swap, onSwapped, setTab, back, open }: {
  readonly read: Read; readonly shownFor: number; readonly tab: AnyTab; readonly narrow: boolean; readonly phone: boolean; readonly swap: Swap;
  readonly onSwapped: () => void; readonly setTab: (tab: AnyTab) => void;
  readonly back: { readonly label: string; readonly go: () => void }; readonly open: (to: Neighbour, way: "l" | "r") => void;
}) {
  const navigate = useNavigate();
  const key = pageKey(read);
  const sent = read.form.sent;
  useEffect(() => {
    if (sent) dropAllKept(read.id);                       // once sent, nothing typed on its Form tab is left to save
  }, [sent, read.id]);
  const paper = (
    <Paper applicationId={shownFor} pageKey={key} page={read.page} variant={read.variant} company={read.company} phone={phone} />
  );
  const outside = read.outside_said ? (                          // sent with no page, answers or cost here (issue 2516)
    <div className="ws-nopage" data-outside=""><h2 className="h-pane">{read.outside_said}</h2></div>
  ) : null;
  const noPage = outside ?? (!read.has_page ? (
    <div className="ws-nopage" data-no-page="">
      <h2 className="h-pane">{read.jobs.some((j) => j.kind === "tailor_resume" && (j.state === "running" || j.state === "queued"))
        ? "The page is being built" : "No page yet"}</h2>
      <p className="soft">It shows here once it passes every check: truth against your facts, clarity, AI tells and the PDF itself.</p>
    </div>
  ) : null);
  const body = (t: string): ReactNode => {
    if (outside !== null && t !== "posting") return outside;
    switch (t) {
      case "page": return noPage ?? paper;
      case "review": return <ReviewTab read={read} openTab={setTab} />;
      case "revise": return <ReviseTab read={read} />;
      case "form": return <FormTab read={read} />;
      case "posting": return <PostingTab read={read} />;
      case "history": return <HistoryTab read={read} />;
      case "compare": return <CompareTab read={read} phone={phone} />;
      default: return null;
    }
  };
  const slide = swap === null ? "" : ` ws-swap-${swap}`;
  const proofs = useMemo(() => proofsOf(cardOf(read.review), read.page), [read.review, read.page]);
  const showPage = useCallback(() => setTab("page"), [setTab]);
  const pane = useOwnScroll(BESIDE);
  return (
    <HighlightProvider applicationId={shownFor} proofs={proofs} page={read.page} narrow={narrow} showPage={showPage}>
      <div key={`h${shownFor}`} className={`ws-head-wrap${slide}`} onAnimationEnd={onSwapped}>
        <Header read={read} back={back} openTab={setTab} openNext={(to) => open(to, "r")}
                openPosting={() => navigate(`/postings/${read.posting_id}`)} />
        <FillBar />
      </div>
      <div className="ws-body">
        {narrow ? null : (
          <div key={`p${shownFor}`} className={`ws-page${swap === null ? "" : " ws-swap-x"}`} data-page-column="">
            {noPage ?? paper}
          </div>
        )}
        <div key={`a${shownFor}`} ref={pane} className={`ws-pane${slide}`} data-pane="">
          <Tabs label="About this application" items={tabsOf(narrow, read.revised !== null, tab)} value={tab}
                onChange={(t) => setTab(t as AnyTab)}>
            {body}
          </Tabs>
        </div>
      </div>
    </HighlightProvider>
  );
}

export function Component() {
  const params = useParams();
  const applicationId = Number(params.applicationId);
  const location = useLocation();
  const navigate = useNavigate();
  const narrow = useMedia(`(max-width: ${NARROW_PX - 1}px)`);
  const phone = useMedia(`(max-width: ${PHONE_PX}px)`);
  const tab = tabOf(params.tab, narrow);
  const from = (location.state as { from?: unknown } | null)?.from;
  const known = useKnownName(applicationId);
  const [filling, setFilling] = useState(false);          // the fill bar is open: the read is asked every 3 s
  useQuery(queryOptions("estimates"));   // the price beside Review on a page with none, out with the read (issue 2019)
  const query = useQuery({
    ...queryOptions("application", { applicationId, active: true }),
    refetchInterval: (q) => (filling || runningOrFilling(q.state.data as Read | undefined) ? 3_000 : false),
    placeholderData: keepPreviousData,
    enabled: Number.isInteger(applicationId),
  });
  const shown = query.data as Read | undefined;           // a placeholder is the last application's, until this lands
  const settled = shown !== undefined && !query.isPlaceholderData;

  // ---- moment 3: the parts slide once the next read lands
  const [swap, setSwap] = useState<Swap>(null);
  const pending = useRef<Swap>(null);
  const [drawnId, setDrawnId] = useState<number | null>(null);
  const refocus = useRef(false);
  useLayoutEffect(() => {
    if (!settled || applicationId === drawnId) return;
    if (drawnId !== null && pending.current !== null) {
      setSwap(pending.current);
      refocus.current = true;
    }
    setDrawnId(applicationId);
    pending.current = null;
  }, [settled, applicationId, drawnId]);
  useLayoutEffect(() => {                                 // the new application's heading, once it is drawn
    if (!refocus.current) return;
    refocus.current = false;
    window.scrollTo(0, 0);
    focusHeading();
  }, [drawnId]);

  const keep = location.state;
  const setTab = useCallback((t: AnyTab) => {
    navigate(addressOf(applicationId, t), { replace: true, state: keep });
  }, [applicationId, keep, navigate]);
  const openForm = useCallback(() => setTab("form"), [setTab]);
  const fill = useFill(settled ? shown : undefined, applicationId, openForm);
  useEffect(() => setFilling(fill.watching), [fill.watching]);
  const open = useCallback((to: Neighbour, way: "l" | "r") => {
    pending.current = way;
    navigate(addressOf(to.application_id, tab === "page" ? "page" : tab), { replace: true, state: keep });
  }, [keep, navigate, tab]);
  const back = useMemo(() => {
    const where = backOf(from);
    const go = () => {
      const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
      if (typeof from === "string" && idx > 0) navigate(-1);
      else navigate(where.to);
    };
    return { label: where.label, go };
  }, [from, navigate]);

  // ---- the keys
  const latest = useRef({ read: shown, setTab, open, back });
  latest.current = { read: shown, setTab, open, back };
  const keys = useMemo<readonly Key[]>(() => [
    { shown: ["1", "5"], does: KEYS.tabs, keys: ["1", "2", "3", "4", "5"], run: (event) => {
      const t = tabOfKey(event.key);
      if (t !== null) latest.current.setTab(t);
    } },
    { shown: ["[", "]"], does: KEYS.step, keys: ["[", "]"], run: (event) => {
      const now = latest.current.read;
      if (now === undefined) return;
      const to = stepTo(now, event.key === "]" ? "next" : "previous");
      if (typeof to === "string") toast(to);
      else latest.current.open(to, event.key === "]" ? "r" : "l");
    } },
    { shown: ["Esc"], does: KEYS.back, keys: ["Escape"], run: () => {
      if (layers().length === 0) latest.current.back.go();
    } },
  ], []);
  useKeys(keys);

  // ---- the heading keeps focus when the read lands and the page is drawn in its place (moment 21)
  const landed = shown !== undefined;
  useLayoutEffect(() => {
    if (landed && (document.activeElement === null || document.activeElement === document.body)) focusHeading();
  }, [landed]);

  // ---- loading and failing
  const waiting = shown === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((n) => n + 1);
    void query.refetch();
  };

  if (shown !== undefined) {
    return (
      <div className="ws" data-workspace={applicationId} data-settled={settled || undefined}>
        {query.error ? (
          <p className="ws-said stop" role="alert" data-refresh-error="">
            {`${query.error.message} The page below is from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <div className="page-in" data-page="">
          <FillContext.Provider value={fill}>
            <Workspace read={shown} shownFor={settled ? applicationId : drawnId ?? applicationId} tab={tab} narrow={narrow} phone={phone} swap={swap} onSwapped={() => setSwap(null)}
                       setTab={setTab} back={back} open={open} />
          </FillContext.Provider>
        </div>
        <Toaster />
      </div>
    );
  }
  return (
    <div className="ws" data-workspace="">
      <div className="ws-head">
        <div className="ws-top">
          <Button kind="quiet" size="sm" className="ws-back" onClick={back.go} data-back="">
            <span aria-hidden="true">←</span> {back.label}
          </Button>
        </div>
        <h1 className="ws-title">{known ?? "The page"}</h1>
      </div>
      {!waiting && query.error ? (
        <p className="ws-said stop" role="alert" data-page-error="">
          {query.error.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
        </p>
      ) : (
        <div className="ws-body" aria-busy="true" data-skeleton="">
          <p className="vh" role="status">Loading.</p>
          {narrow ? null : <div className="ws-page"><div className="ws-sheet skel-sheet" aria-hidden="true" /></div>}
          <div className="ws-pane" aria-hidden="true">
            {[60, 82, 70, 48, 66].map((w) => <span key={w} className="skel" style={{ width: `${w}%` }} />)}
          </div>
          {still ? (
            <p className="ws-said" role="status" data-still="">
              {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
            </p>
          ) : null}
        </div>
      )}
      <Toaster />
    </div>
  );
}
