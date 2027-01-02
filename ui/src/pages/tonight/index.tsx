// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md). The Tonight page, at
// #/tonight, and #/ opens it: the plan's E1, Tonight reading (§4.1, §2, §8, §12.5, §17.2). One read, GET /api/tonight,
// every 5 s while the page is open, the tab visible and the window focused, never while the last one waits, once on
// focus and after an action (queries.ts). Its heading draws at once; while the first read is out each section shows
// grey rows of its final height; a read that fails before any landed says the client's sentence ("Something broke while
// loading this. Try again; it is noted." when the API fails, "Can't reach the server. Is Tailscale on?" with Retry when
// nothing answers at all, issue 486) with Try again, never a fixture; a
// later read that fails keeps the rows and says so above them; a section that can't be drawn says so in its place with
// Try again. Rows are keyed, so a refresh keeps scroll, focus, an open fold and what the user typed. Issue 467 adds the rows'
// actions: Skip hides a row at once and its toast offers Restore; a row a read moves changes section (moment 5, moves.ts);
// focus on a row a read moved follows it; and the keys (keys.ts). Issue 484 adds This week to the side column
// (ThisWeek.tsx), from GET /api/stats/daily, read with Tonight's (issue 670). A row opens the posting's drawer over the
// page at #/tonight/posting/:id (issue 892): Tonight stays behind it with its scroll, Back or Close closes it, a reload
// reopens it, and focus goes back to the row that opened it. Issue 1085: Needs you sits under Ready to send and Almost
// ready, closed with its count until the user opens it, and stays as the user left it while the page is open. Issue 1081 sorts and
// filters the lanes' rows (arrange.ts): the queue's order, the fit or the review best first, kept in this browser, and
// words in the company or title, both asked of GET /api/tonight, which arranges each lane on the server; the rows on
// screen stay while the next read is out. Words or an order whose read fails leave the page, the box and the words, and
// say so where the rows would be, until a read of them lands (issue 1913). Words that match no row say where else they are found, Needs you's cards
// first (postings/Elsewhere.tsx, issue 1922). Back, Forward and a reload bring back the words and the order the lanes were
// left with (frame/left.ts, issue 2373).

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Component as ReactComponent, type ErrorInfo, type ReactNode, Suspense, useCallback, useEffect, useMemo, useRef,
  useState,
} from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { NO_SERVER, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { HELD_MS, leftOn, useLeft } from "../../frame/left";
import { lazyPart } from "../../frame/files";
import { PageHeading, STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { useOwnScroll } from "../../kit/ownScroll";
import { Toaster, toast } from "../../kit/Toast";
import { dateWords } from "../../kit/time";
import { Needs, type Shown } from "./Cards";
import { useTonightKeys } from "./keys";
import {
  FILTER_HINT, FILTER_LABEL, FILTER_WAIT_MS, type Left, ORDERS, SORT_LABEL, type TonightOrder, isOrder, leftOf, needsHolding, noMatchWords, rememberOrder,
  rememberedOrder, tonightQuery,
} from "./arrange";
import { Elsewhere } from "../postings/Elsewhere";
import { EmptyQueue, LaneSection } from "./Lanes";
import { useFocusMemory, useMoves } from "./moves";
import { type Rows, RowsContext, said } from "./RowActions";
import { OPENED_HERE, openTo, openedHere, restoredWords, skippedWords } from "./rows";
import { NightNothing, NightlyRun } from "./NightlyRun";
import { NotReadYet, WorkingNow } from "./Side";
import { ThisWeek } from "./ThisWeek";
import { type Daily, WEEK_QUERY } from "./thisweek-model";
import {
  type Need, type Row, type RunningJob, type TonightRead, filledAt, headline, isEmpty, needKey, nextRunWords,
} from "./model";
import { Watch } from "./Watch";
import "./tonight.css";

type WeekRead = { readonly data: Daily | undefined; readonly error: Error | null };
type Jobs = ReadonlyMap<number, RunningJob & { kind?: string }>;

/** Whether this window has focus, followed as it changes: Tonight's timer runs only while it does (§12.5). */
function useFocused(): boolean {
  const [focused, setFocused] = useState(() => typeof document.hasFocus !== "function" || document.hasFocus());
  useEffect(() => {
    const on = () => setFocused(true);
    const off = () => setFocused(false);
    window.addEventListener("focus", on);
    window.addEventListener("blur", off);
    return () => {
      window.removeEventListener("focus", on);
      window.removeEventListener("blur", off);
    };
  }, []);
  return focused;
}

/** The frame's running jobs from its own GET /api/activity, read from the query client without asking again. */
function useRunning(): Jobs {
  const activity = useQuery({ ...queryOptions("activity"), enabled: false });
  const kept = useRef<{ key: string; jobs: Jobs }>({ key: "", jobs: new Map() });
  return useMemo(() => {
    const out = new Map<number, RunningJob & { kind?: string }>();
    const a = activity.data;
    if (a) {
      for (const worker of [a.worker, a.fetch_worker, ...a.triage_workers]) {
        for (const job of worker.running) out.set(job.id, job);
      }
    }
    // The same jobs at the same pass keep the same map, so a read of the spend alone redraws no row.
    const key = [...out].map(([id, j]) => `${id}:${j.kind ?? ""}:${j.pass ?? ""}/${j.passes ?? ""}`).join(",");
    if (key !== kept.current.key) kept.current = { key, jobs: out };
    return kept.current.jobs;
  }, [activity.data]);
}

/** The cards the API took an action on: each leaves (moment 4) and is drawn until it has, even when a newer read no
 * longer holds it, then is gone; a key a read no longer holds is forgotten once its card has left, so a job that parks
 * again later shows again. `visible` is what still needs the user, for the count and the one filled button. */
function useClearing(needs: readonly Need[]) {
  const [leaving, setLeaving] = useState<ReadonlyMap<string, { need: Need; at: number }>>(new Map());
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const keyed = useMemo(() => needs.map((need, i) => ({ key: needKey(need, i), need })), [needs]);
  useEffect(() => {
    const held = new Set(keyed.map((k) => k.key));
    setGone((was) => {
      const kept = [...was].filter((key) => held.has(key));
      return kept.length === was.size ? was : new Set(kept);
    });
  }, [keyed]);
  const keyedRef = useRef(keyed);
  keyedRef.current = keyed;
  const onCleared = useCallback((key: string) => {
    const at = keyedRef.current.findIndex((k) => k.key === key);
    const need = keyedRef.current[at]?.need;
    if (need === undefined) return;
    setLeaving((was) => new Map(was).set(key, { need, at }));
  }, []);
  const onGone = useCallback((key: string) => {
    setGone((was) => new Set(was).add(key));
    setLeaving((was) => {
      const next = new Map(was);
      next.delete(key);
      return next;
    });
  }, []);
  const shown: Shown[] = keyed.filter((k) => !gone.has(k.key)).map((k) => ({ ...k, leaving: leaving.has(k.key) }));
  for (const [key, { need, at }] of leaving) {                // a leaving card a newer read no longer holds
    if (!keyed.some((k) => k.key === key)) shown.splice(Math.min(at, shown.length), 0, { key, need, leaving: true });
  }
  const visible = keyed.filter((k) => !gone.has(k.key) && !leaving.has(k.key)).map((k) => k.need);
  return { shown, visible, onCleared, onGone };
}

/** A section that can't be drawn says so in its place, with Try again, and the rest of the page stands. */
interface PartProps {
  readonly name: string;
  readonly retry: () => void;
  /** When the read it draws landed: a newer read draws the section again. */
  readonly version: number;
  readonly children: ReactNode;
}

class Part extends ReactComponent<PartProps, { readonly failed: string | null; readonly version: number }> {
  state = { failed: null as string | null, version: this.props.version };

  static getDerivedStateFromProps(props: PartProps, state: { failed: string | null; version: number }) {
    return state.version === props.version ? null : { failed: null, version: props.version };
  }

  static getDerivedStateFromError(error: unknown) {
    return { failed: error instanceof Error ? error.message : String(error) };
  }

  componentDidCatch(_error: unknown, _info: ErrorInfo) {}

  render() {
    if (this.state.failed === null) return this.props.children;
    return (
      <div className="tn-failed" role="alert" data-failed={this.props.name}>
        <p>{`${this.props.name} couldn't be shown.`}</p>
        <Button kind="outlined" size="sm" onClick={this.props.retry}>Try again</Button>
      </div>
    );
  }
}

/** Grey rows of the final height, in each section's place, while the first read is out; the heading says Loading
 * beside it (PageHeading, issue 670). */
function Loading() {
  const rows = (n: number) => Array.from({ length: n }, (_, i) => (
    <li key={i} className="tn-item skel-item" aria-hidden="true">
      <span className="skel" style={{ width: "62%" }} /><span className="skel" style={{ width: "38%" }} />
    </li>
  ));
  return (
    <div className="tonight" aria-busy="true" data-skeleton="">
      <div className="tn-main">
        <div className="tn-head" aria-hidden="true"><span className="skel" style={{ width: "22%" }} /><span className="skel tn-skel-big" style={{ width: "70%" }} /><span className="skel" style={{ width: "54%" }} /></div>
        {[2, 3, 2].map((n, i) => (
          <section className="tn-sec" key={i} aria-hidden="true">
            <div className="tn-sec-hd"><span className="skel" style={{ width: 140 }} /></div>
            <ul className="tn-list">{rows(n)}</ul>
          </section>
        ))}
      </div>
      <aside className="tn-side" aria-hidden="true">
        {[3, 3, 4, 4, 2].map((n, i) => (
          <div className="tn-panel" key={i}>
            <div className="tn-panel-bd">{Array.from({ length: n }, (_, j) => <span key={j} className="skel" style={{ width: `${[60, 82, 70, 48][j % 4]}%` }} />)}</div>
          </div>
        ))}
      </aside>
    </div>
  );
}

/** Skip and Restore, and the jobs the user asked to stop: what the page lends its rows. A skipped row is hidden at once and
 * leaves (moment 4); Restore shows it again, back where it was, and it lands (moment 5). */
function useRowActions(read: TonightRead) {
  const client = useQueryClient();
  const [hidden, setHidden] = useState<ReadonlySet<number>>(new Set());
  const [asked, setAsked] = useState<ReadonlySet<number>>(new Set());
  const change = useCallback((id: number, on: boolean) => setHidden((was) => {
    if (was.has(id) === on) return was;
    const next = new Set(was);
    if (on) next.add(id);
    else next.delete(id);
    return next;
  }), []);
  useEffect(() => {                                       // a row the read no longer holds needs no hiding
    const held = new Set(LANE_ROWS(read).map((row) => row.id));
    setHidden((was) => {
      const kept = [...was].filter((id) => held.has(id));
      return kept.length === was.size ? was : new Set(kept);
    });
  }, [read]);
  const restore = useCallback(async (row: Row) => {
    let reply: unknown;
    try {
      reply = await send("patch", "/api/postings/{posting_id}", { path: { posting_id: row.id }, body: { state: "triaged" } });
    } catch (e) {
      toast(said(e));
      return;
    }
    change(row.id, false);
    toast(restoredWords(row, reply));
    void afterAction(client);
  }, [change, client]);
  const skip = useCallback(async (row: Row) => {
    try {
      await send("patch", "/api/postings/{posting_id}", { path: { posting_id: row.id }, body: { state: "rejected" } });
    } catch (e) {
      toast(said(e));                                     // a button outside a dialog toasts its refusal (§17.2)
      return;
    }
    change(row.id, true);
    toast(skippedWords(row), { action: { label: "Restore", run: () => void restore(row) }, undo: true });
    void afterAction(client);
  }, [change, client, restore]);
  const stop = useCallback((job: number) => setAsked((was) => new Set(was).add(job)), []);
  return { hidden, skip, asked, stop };
}

function LANE_ROWS(read: TonightRead): Row[] {
  return [...read.ready, ...read.almost, ...read.moving, ...read.to_tailor, ...read.to_look];
}

/** The lanes' sort and filter (issue 1081): a select of the three orders and the words, over the lanes. */
function Arrange({ order, onOrder, words, onWords }: { readonly order: TonightOrder; readonly onOrder: (o: TonightOrder) => void;
                                                     readonly words: string; readonly onWords: (w: string) => void }) {
  return (
    <div className="tn-arrange" data-arrange="">
      <label htmlFor="tn-order">
        {SORT_LABEL}
        <select id="tn-order" className="input" value={order} data-order=""
                onChange={(e) => {
                  if (isOrder(e.target.value)) onOrder(e.target.value);
                }}>
          {ORDERS.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </label>
      <label htmlFor="tn-filter">
        {FILTER_LABEL}
        <input id="tn-filter" className="input" type="search" placeholder={FILTER_HINT} value={words} autoComplete="off"
               onChange={(e) => onWords(e.target.value)} data-filter="" />
      </label>
    </div>
  );
}

interface Arranging {
  readonly order: TonightOrder;
  readonly onOrder: (o: TonightOrder) => void;
  readonly words: string;
  readonly onWords: (w: string) => void;
  /** The words the lanes on screen were read with, or "" while a read with others is out. */
  readonly answered: string;
}

/** Where the side column stands beside the list and scrolls on its own (issue 998). */
const BESIDE = "(min-width: 1280px)";

function Page({ read: raw, retry, now, version, week, arranging, failed }: {
  readonly read: TonightRead; readonly retry: () => void; readonly now: Date; readonly version: number;
  readonly week: WeekRead; readonly arranging: Arranging;
  /** Why the rows the user asked for couldn't be read: said in their place (issue 1913). */
  readonly failed: string | null }) {
  const jobs = useRunning();
  const [all, setAll] = useState(false);
  const [needsOpen, setNeedsOpen] = useState(false);       // closed until the user opens it (issue 1085)
  const actions = useRowActions(raw);
  const side = useOwnScroll(BESIDE);
  const moves = useMoves(raw, actions.hidden);
  const read = moves.read;
  const rows = useMemo<Rows>(() => ({ skip: actions.skip, asked: actions.asked, stop: actions.stop, onGone: moves.onGone,
                                      onArrived: moves.onArrived }),
                             [actions.skip, actions.asked, actions.stop, moves.onGone, moves.onArrived]);
  useFocusMemory();
  const navigate = useNavigate();
  const lanesRef = useRef(read);
  lanesRef.current = read;
  const open = useCallback((item: HTMLElement) => {
    const row = LANE_ROWS(lanesRef.current).find((r) => String(r.id) === item.dataset.row);
    if (row) navigate(openTo(row), OPENED_HERE);
  }, [navigate]);
  useTonightKeys(open);
  const clearing = useClearing(read.needs);
  const found = filledAt(clearing.visible.length === read.needs.length ? read : { ...read, needs: clearing.visible }, jobs,
                         needsOpen);
  const filledKey = JSON.stringify(found);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const filled = useMemo(() => found, [filledKey]);       // the same place keeps the same value: the lanes skip a redraw
  const filtering = arranging.words.trim() !== "";
  const showNeeds = useCallback(() => {                   // every card, so the one the words name is drawn
    setNeedsOpen(true);
    setAll(true);
    window.setTimeout(() => {
      const heading = document.querySelector<HTMLElement>("#view [data-section=needs] h2");
      heading?.focus({ preventScroll: true });
      heading?.scrollIntoView({ block: "start" });
    }, 0);
  }, []);
  const empty = isEmpty(read) && !filtering && failed === null;   // words that match nothing leave the lanes, not an empty queue
  const lanesHold = LANE_ROWS(read).length > 0;
  const words = headline(read);
  return (
    <RowsContext.Provider value={rows}>
    <div className="tonight">
      <div className="tn-main">
        <Part name="The headline" retry={retry} version={version}>
          <div className="tn-head" data-section="headline">
            <p className="tn-date">{dateWords(now)}</p>
            {empty && read.needs.length === 0 ? (
              <p className="tn-sum"><span data-sentence="needs">Nothing needs you tonight.</span></p>
            ) : (
              <p className="tn-sum">
                <span data-sentence="needs" className={words.needsNone ? "dim" : undefined}>{words.needs}</span>{" "}
                <span data-sentence="ready" className={words.readyNone ? "dim" : undefined}>{words.ready}</span>
              </p>
            )}
            {empty && read.needs.length === 0 ? <p className="tn-night" data-next-run="">{nextRunWords(read.tonight, now)}</p> : null}
            <p className="tn-night" data-night="">
              {read.headline.night_said} <Link to="/activity">See the night on Activity</Link>
            </p>
          </div>
        </Part>
        {!empty ? <Arrange {...arranging} /> : null}
        {failed !== null ? (
          <p className="tn-said" role="alert" data-results-error="">
            {failed} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : filtering && !lanesHold ? <p className="tn-nomatch" role="status" data-no-match="">{noMatchWords(arranging.words)}</p> : null}
        {failed === null && arranging.answered && !lanesHold ? (
          <Elsewhere q={arranging.answered}
                     needs={{ count: needsHolding(clearing.visible, arranging.answered), show: showNeeds }} />
        ) : null}
        {failed !== null ? null : empty && read.needs.length === 0 ? <EmptyQueue /> : (
          <Part name="Ready to send" retry={retry} version={version}><LaneSection lane="ready" rows={moves.drawn.ready} filled={filled} jobs={jobs} /></Part>
        )}
        {failed === null ? <Part name="Almost ready" retry={retry} version={version}><LaneSection lane="almost" rows={moves.drawn.almost} filled={filled} jobs={jobs} /></Part> : null}
        <Part name="Tonight takes nothing" retry={retry} version={version}><NightNothing nightly={read.tonight} /></Part>
        {clearing.shown.length || read.needs.length ? (
          <Part name="Needs you" retry={retry} version={version}>
            <Needs shown={clearing.shown} count={clearing.visible.length} filled={filled} all={all} onAll={setAll}
                   open={needsOpen} onOpen={setNeedsOpen} onCleared={clearing.onCleared} onGone={clearing.onGone} />
          </Part>
        ) : null}
        {failed === null ? <>
        <Part name="In motion" retry={retry} version={version}><LaneSection lane="moving" rows={moves.drawn.moving} filled={filled} jobs={jobs} /></Part>
        <Part name="Next to tailor" retry={retry} version={version}><LaneSection lane="to_tailor" rows={moves.drawn.to_tailor} filled={filled} jobs={jobs} /></Part>
        <Part name="Worth a look" retry={retry} version={version}>
          <LaneSection lane="to_look" rows={moves.drawn.to_look} count={Math.max(read.to_look_count - (raw.to_look.length - read.to_look.length), read.to_look.length)} filled={filled} jobs={jobs} />
        </Part>
        </> : null}
      </div>
      <aside ref={side} className="tn-side" aria-label="Tonight's run and the workers">
        <Part name="Tonight's run" retry={retry} version={version}><NightlyRun nightly={read.tonight} /></Part>
        <Part name="Not read yet" retry={retry} version={version}><NotReadYet backlog={read.backlog} /></Part>
        <Part name="This week" retry={retry} version={version}><ThisWeek daily={week} /></Part>
        <Part name="Working now" retry={retry} version={version}><WorkingNow working={read.working} jobs={jobs} /></Part>
        <Part name="Watch" retry={retry} version={version}><Watch watch={read.watch} /></Part>
      </aside>
    </div>
    </RowsContext.Provider>
  );
}

/** The posting drawer's own chunk, loaded the first time the address names a posting, so Tonight's first paint never
 * waits for it. */
/** The kit Drawer's 200 ms out (DRAWER_OUT_MS, not imported so its chunk stays lazy too), and a margin. */
const DRAWER_GONE_MS = 260;

const PostingDrawer = lazyPart("pages/postings/PostingDrawer.tsx",
  () => import("../postings/PostingDrawer").then((m) => m.PostingDrawer));

/** The posting's drawer over Tonight while the address names one (issue 892). Close goes Back when a row of this page
 * opened it, else to #/tonight in its place; either way focus goes to the row that opened it once the drawer is gone,
 * without moving the scroll. */
function TonightDrawer() {
  const params = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const id = params.id !== undefined && /^\d+$/.test(params.id) ? Number(params.id) : null;
  const was = useRef<number | null>(id);
  useEffect(() => {
    const closed = was.current;
    was.current = id;
    if (closed === null || id !== null) return undefined;
    const timer = window.setTimeout(() => {
      document.querySelector<HTMLElement>(`#view [data-k="row-${closed}"]`)?.focus({ preventScroll: true });
    }, DRAWER_GONE_MS);
    return () => window.clearTimeout(timer);
  }, [id]);
  const [used, setUsed] = useState(id !== null);         // once loaded it stays, so closing it still animates
  if (id !== null && !used) setUsed(true);
  const here = openedHere(location.state);
  const close = useCallback(() => {
    if (here) navigate(-1);
    else navigate("/tonight", { replace: true });
  }, [here, navigate]);
  return used ? <Suspense fallback={null}><PostingDrawer id={id} onClose={close} from="/tonight" /></Suspense> : null;
}

/** Tonight's addresses: the page, and a posting's drawer over it. */
function onTonight(path: string): boolean {
  return path === "/tonight" || path.startsWith("/tonight/");
}

export function Component() {
  const focused = useFocused();
  const location = useLocation();
  const [left] = useState(() => leftOf(leftOn(location)));     // as this entry of the history was left (issue 2373)
  const [order, setOrderState] = useState<TonightOrder>(() => left?.order ?? rememberedOrder());   // kept in this browser (issue 1081)
  const [words, setWords] = useState(left?.words ?? "");
  const [asked, setAsked] = useState(words);                 // the words once the user stops typing: what the read asks
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(words), FILTER_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [words]);
  const setOrder = useCallback((o: TonightOrder) => {
    setOrderState(o);
    rememberOrder(o);
  }, []);
  useLeft<Left>(onTonight, { order, words }, leftOf, (was) => {
    setOrderState(was.order);
    setWords(was.words);
    setAsked(was.words);
  });
  const query = useQuery({ ...queryOptions("tonight", { active: focused, query: tonightQuery(order, asked) }),
                           gcTime: HELD_MS, placeholderData: keepPreviousData });   // the rows stay while another order or words load
  const answered = query.isPlaceholderData || asked.trim() !== words.trim() ? "" : asked.trim();
  const arranging = useMemo<Arranging>(() => ({ order, onOrder: setOrder, words, onWords: setWords, answered }),
                                       [order, setOrder, words, answered]);
  // This week's read goes out with Tonight's and is handed to its panel, so the top bar runs once for both (issue 670).
  const week = useQuery(queryOptions("daily", { query: WEEK_QUERY }));
  useQuery(queryOptions("estimates"));   // the price beside Review on a page with none, out with them too (issue 2019)
  // The last read that landed, and the ask that failed since: another order's or words' failed read draws the page from
  // the one before, its rows left out, and stays said while it is asked again, not only between two tries (issue 1913).
  const ask = JSON.stringify(tonightQuery(order, asked));
  const landed = useRef<{ readonly read: TonightRead; readonly at: number } | null>(null);
  const broke = useRef<{ readonly ask: string; readonly said: string } | null>(null);
  if (query.data !== undefined && !query.isPlaceholderData) {
    landed.current = { read: query.data, at: query.dataUpdatedAt };
    broke.current = null;
  } else if (query.data === undefined && query.error !== null) {
    broke.current = { ask, said: query.error.message };
  }
  const read: TonightRead | undefined = query.data ?? landed.current?.read;
  const failed = read !== undefined && broke.current?.ask === ask ? broke.current.said : null;
  const readAt = query.dataUpdatedAt || (landed.current?.at ?? 0);
  const waiting = read === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => setNow(new Date()), [readAt]);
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
  let body: ReactNode;
  if (read !== undefined) {
    body = (
      <>
        {query.error && failed === null ? (
          <p className="tn-said" role="alert" data-refresh-error="">
            {`${query.error.message} The rows below are from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <div className="page-in" data-page=""><Page read={read} retry={retry} now={now} version={readAt} week={week} arranging={arranging}
                                                          failed={failed} /></div>
      </>
    );
  } else if (!waiting && query.error) {
    body = (
      <p className="tn-said" role="alert" data-page-error="">
        {query.error.message}{" "}
        <Button kind="outlined" size="sm" onClick={retry}>{query.error.message === NO_SERVER ? "Retry" : "Try again"}</Button>
      </p>
    );
  } else {
    body = (
      <>
        <Loading />
        {still ? (
          <p className="tn-said" role="status" data-still="">
            {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
          </p>
        ) : null}
      </>
    );
  }
  return (
    <div className="tn-page">
      <PageHeading heading="Tonight" waiting={waiting} />
      {body}
      <TonightDrawer />
      <Toaster />
    </div>
  );
}
