// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). The Postings page,
// at #/postings and #/postings/:id: the plan's R2 (§4.2, §4.15, §7.1 moment 16, §12.5, §17.1 and §17.5). Four tabs,
// All first, Found for you, Added by you, Stopped by rules (the plan's R3 fills the last), the tab last used remembered, and
// a posting opened from elsewhere opened on All when it is selected, else on the tab its `added_by` names, on the page that holds it. One read a view,
// GET /api/postings, the server filtering, sorting, paging and counting: on open, on focus when older than 30 s, after
// an action, never on a timer (queries.ts); a reply to an older ask is dropped. Its heading draws at once; while the
// first read is out the table's box holds grey rows; while another tab, filter, sort, search or page loads, the old rows
// of the same tab stay with the edge bar, or on a tab with none yet, grey rows in the same box, so the table's place
// holds. A refresh never moves scroll, focus, an open fold, an open menu or typed text: rows are keyed, and the search
// box, the folds and the ticks are the page's own state, never the read's. The posting's drawer (issue 479) opens over
// the list while the address names a posting, so a reload reopens it; a posting opened from a row of this page keeps
// the tab as it is, and one opened from elsewhere opens on its tab as above. Closing it goes back to #/postings and
// focus to the row that opened it. Stopped by rules is Rules.tsx's (issue 479). Has a note (issue 700) is kept in the
// address, `#/postings?note=1`, one for both list tabs, and opening or closing a drawer keeps it. Search's "Search
// postings for ..." opens #/postings?q=<words>: the words go in the box and the read at once (issue 476). A search that
// matches nothing says where else its words are found (Elsewhere.tsx, issue 1922), whose links name a tab and a view in
// the address, `?q=&tab=&view=archived`: that tab opens on those words alone. A search on All that finds something says
// over the table how many archived postings match too (ArchivedToo, issue 1930). Back, Forward and a reload bring the
// tab, its words, filters, order, page and size back as the list was left (left.ts, frame/left.ts, issue 2373).

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { get } from "../../api/client";
import { queryOptions } from "../../api/queries";
import { HELD_MS, leftOn, useLeft } from "../../frame/left";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { readAgainMs } from "../../kit/BatchWait";
import { TailorSelected } from "../../kit/TailorSelected";
import { Segmented } from "../../kit/Segmented";
import { Toaster, toast } from "../../kit/Toast";
import { ArchiveSelected, TriageAll, TriageSelected } from "./Actions";
import { ArchivedToo, Elsewhere } from "./Elsewhere";
import { type Left, type TabState, arrived, fresh, leftUnder, wordsLeft } from "./left";
import { type Arrival, type ListTab, arrivalOf, arrives } from "./places";
import { PostingDrawer } from "./PostingDrawer";
import { RulesTab } from "./Rules";
import {
  type Filters, FROM_ROW, NO_FILTERS, NOTE_PARAM, SIZES, TABS, type Tab, emptyWords, filtersOn,
  filtersQuery, isTab, lastPollWords, listQuery, matchable, nightReads, pagesOf, rangeWords, rememberTab, rememberedTab, searchedFor, skippedCount,
  type PostingRow, type PostingsPage, type PostingsQuery, tabOf,
} from "./model";
import { PostingsTable, takesTick } from "./Table";
import { Toolbar } from "./Toolbar";
import "./postings.css";

const ALL_LINE = "Every posting, whether it's new, in the queue, tailored or sent. A search finds the skipped ones too; the archived ones are under Archived.";

/** The search's wait: the words are asked for 220 ms after the last keystroke (§6). */
export const SEARCH_WAIT_MS = 220;

/** Whether tonight's run reads a posting: GET /api/nightly, the switch alone and never Tonight's whole page, under its own key, `nightlyState`, never Tonight's, so
 * Tonight's first visit still shows its grey blocks (issue 798). */
function useNightly(): { on: boolean; nightPoller: boolean } | null {
  const tonight = useQuery({ ...queryOptions("nightlyState"), refetchInterval: false, refetchOnWindowFocus: false,
                             refetchOnMount: false, staleTime: 60_000 });
  const n = tonight.data;
  return useMemo(() => (n ? { on: n.on, nightPoller: n.tonight.night_poller } : null), [n]);
}

function fromRow(state: unknown): boolean {
  return typeof state === "object" && state !== null && (state as { from?: unknown }).from === FROM_ROW.from;
}

/** Postings' addresses: the list, and a posting's drawer over it. */
function onPostings(path: string): boolean {
  return path === "/postings" || path.startsWith("/postings/");
}

/** A posting opened from elsewhere, `#/postings/:id`: the list asked with `open` over every posting tells its tab. One
 * opened from a row of this page is where it is already, and so is one the user comes Back to. True while its place isn't
 * known: the ask is out, or it failed. */
function useOpened(id: number | null, here: boolean, onTab: (tab: ListTab) => void): boolean {
  const told = useRef<number | null>(null);
  const [placed, setPlaced] = useState<number | null>(null);
  useEffect(() => {
    if (id === null || told.current === id) return;
    told.current = id;
    if (here) {
      setPlaced(id);
      return;
    }
    const controller = new AbortController();
    get("/api/postings", { query: { open: id, size: 25, hide_skip_blocked: true }, signal: controller.signal })
      .then((page) => {
        setPlaced(id);
        const row = page.rows.find((r) => r.id === id);
        if (row) onTab(tabOf(row));
        else toast("That posting isn't in the table, even with no filters.");
      })
      .catch(() => {});
    return () => controller.abort();
  }, [id, here, onTab]);
  return id !== null && !here && placed !== id;
}

export function Component() {
  const params = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [search, setSearch] = useSearchParams();
  const noted = search.get(NOTE_PARAM) === "1";          // Has a note lives in the address, one for both tabs
  const setNoted = useCallback((on: boolean) => {
    setSearch((was) => {
      const next = new URLSearchParams(was);
      if (on) next.set(NOTE_PARAM, "1");
      else next.delete(NOTE_PARAM);
      return next;
    }, { replace: true, preventScrollReset: true });
  }, [setSearch]);
  const openId = params.id !== undefined && /^\d+$/.test(params.id) ? Number(params.id) : null;
  // Search's words (issue 476), and an Elsewhere link's tab and view with them (issue 1922).
  const arrival = arrivalOf(search);
  const searched = arrival.q;
  const arrivalKey = JSON.stringify(arrival);
  // Search's words open a list tab (All when Stopped by rules was the last) with them in the box, asked at once.
  // What this entry of the history was left with (issue 2373), read before the first drawing.
  const readLeft = (value: unknown) => leftUnder(value, arrival);
  const [left] = useState(() => readLeft(leftOn(location)));
  const [tab, setTabState] = useState<Tab>(() => {
    if (left !== null) return left.tab;
    const last = rememberedTab();
    if (searched && arrival.tab !== null) return arrival.tab;
    return searched && last === "rules" ? "all" : last;
  });
  const [states, setStates] = useState<Record<ListTab, TabState>>(
    () => left?.states ?? ({ all: arrived("all", arrival), poller: arrived("poller", arrival), you: arrived("you", arrival) }));
  const seeded = useRef(arrivalKey);
  const followed = useRef(location.key);                           // the last Elsewhere link followed, by its place
  const [ticked, setTicked] = useState<ReadonlySet<number>>(new Set());
  const [foldOpen, setFoldOpen] = useState(left?.foldOpen ?? false);
  const [moreOpen, setMoreOpen] = useState(left?.moreOpen ?? false);
  const [opening, setOpening] = useState<number | null>(null);      // asked with `open` until its page lands
  const [marked, setMarked] = useState<number | null>(left?.marked ?? null);        // the row opened from elsewhere, kept marked
  const [tries, setTries] = useState(0);
  const [still, setStill] = useState(false);

  const setTab = useCallback((next: Tab) => {
    setTabState(next);
    rememberTab(next);
    setTicked(new Set());
  }, []);
  // One search over both list tabs: the words in the box go with the user to the other tab (§6).
  const carryWords = useCallback((from: ListTab, to: ListTab) => {
    setStates((was) => {
      const { typed, filters: { q } } = was[from];
      if (was[to].typed === typed && was[to].filters.q === q) return was;
      return { ...was, [to]: { ...was[to], typed, filters: searchedFor(was[to].filters, q), page: 1 } };
    });
  }, []);
  // New words from Search while Postings is open: each list tab starts again from them.
  useEffect(() => {
    const again = arrives(location.state) && location.key !== followed.current;
    if (!searched) {                                                // Forward to a searched address applies it again
      if (onPostings(location.pathname)) seeded.current = arrivalKey;
      return;
    }
    if (arrivalKey === seeded.current && !again) return;
    seeded.current = arrivalKey;
    if (again) followed.current = location.key;
    const at = JSON.parse(arrivalKey) as Arrival;
    setStates((was) => ({ all: { ...arrived("all", at), size: was.all.size },
                          poller: { ...arrived("poller", at), size: was.poller.size },
                          you: { ...arrived("you", at), size: was.you.size } }));
    setTabState((was) => at.tab ?? (was === "rules" ? "all" : was));
    setTicked(new Set());
  }, [searched, arrivalKey, location.key, location.state, location.pathname]);
  const shownTab = useRef(tab);                                    // read at the reply: a tab change never cancels the ask
  shownTab.current = tab;
  const onOpenedTab = useCallback((named: ListTab) => {
    const t = shownTab.current === "all" ? "all" : named;           // All holds it already
    setTab(t);
    setStates((was) => ({ ...was, [t]: { ...fresh(t), size: was[t].size } }));
    setOpening(openId);
  }, [setTab, openId]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const cameBack = useMemo(() => readLeft(leftOn(location)) !== null, [location.key, location.pathname, location.search]);   // as the entry was when the user got here
  const seeking = useOpened(openId, fromRow(location.state) || cameBack, onOpenedTab);
  const jumped = useRef(left === null ? "" : wordsLeft(left));   // the words whose first reply may open the other tab: had
  // Nothing is kept while a posting opened from elsewhere has no place yet, so a reload looks for it again.
  const under = useRef(arrivalKey);                                // what the entry before this one named
  const readBack = (value: unknown) => leftUnder(value, arrival, under.current === arrivalKey ? states : null);
  useLeft<Left>(onPostings, opening === null && !seeking ? { tab, states, foldOpen, moreOpen, marked } : null, readBack, (was) => {
    jumped.current = wordsLeft(was);
    // the ticks end with the list they were made on; Back out of a drawer is the same list
    if (JSON.stringify([was.tab, was.states]) !== JSON.stringify([tab, states])) setTicked(new Set());
    setTabState(was.tab);
    setStates(was.states);
    setFoldOpen(was.foldOpen);
    setMoreOpen(was.moreOpen);
    setMarked(was.marked);
    setOpening(null);
  });
  useEffect(() => {                                                // after useLeft, which reads the one before
    under.current = arrivalKey;
  }, [arrivalKey]);

  // The drawer closes to the list, and focus goes to the row that opened it when the drawer's own return found none.
  const closeDrawer = useCallback(() => {
    const id = openId;
    navigate({ pathname: "/postings", search: location.search });
    window.setTimeout(() => {
      const active = document.activeElement;
      if (id === null || (active !== null && active !== document.body)) return;
      document.querySelector<HTMLElement>(`[data-row="${id}"] .ps-title, [data-open-posting="${id}"]`)?.focus();
    }, 260);
  }, [navigate, openId, location.search]);

  const listTab: ListTab | null = tab === "rules" ? null : tab;
  const kept = listTab ? states[listTab] : null;
  const state = useMemo(() => (kept ? { ...kept, filters: { ...kept.filters, note: noted } } : null), [kept, noted]);
  const update = useCallback((change: Partial<TabState>, keepPage = false) => {
    if (listTab === null) return;
    setStates((was) => ({ ...was, [listTab]: { ...was[listTab], ...change, ...(keepPage ? {} : { page: 1 }) } }));
    if (!keepPage) setTicked(new Set());
  }, [listTab]);

  // The search: typed text is the box's own, asked for 220 ms after the last keystroke. The timer reads the tab as it
  // is when it fires, never the filters it was set under: a reset in between (a posting opened from elsewhere, which
  // empties the box) is kept, and a timer whose words are no longer in the box asks nothing (issue 1086).
  const typed = state?.typed ?? "";
  useEffect(() => {
    if (listTab === null || state === null || typed === state.filters.q) return undefined;
    const timer = setTimeout(() => {
      setStates((was) => {
        const now = was[listTab];
        if (now.typed !== typed || now.filters.q === typed) return was;
        return { ...was, [listTab]: { ...now, filters: searchedFor(now.filters, typed), page: 1 } };
      });
      setTicked(new Set());
    }, SEARCH_WAIT_MS);
    return () => clearTimeout(timer);
  }, [typed, state, listTab]);

  const query: PostingsQuery | null = listTab && state
    ? listQuery(listTab, state.filters, state.order, state.page, state.size, opening) : null;
  const read = useQuery({
    ...queryOptions("postings", { query: (query ?? {}) as Record<string, string | number | boolean> }),
    enabled: query !== null,
    gcTime: HELD_MS,
    refetchInterval: (query) => readAgainMs((query.state.data?.rows ?? []).map((r) => r.pending_job)),   // issue 2456
    refetchIntervalInBackground: false,
    // the same tab's old rows stay while its next ask is out; another tab's never stand in for this one's
    placeholderData: (previous, previousQuery) => {
      const was = (previousQuery?.queryKey[1] ?? {}) as PostingsQuery;
      return previous !== undefined && was.added_by === query?.added_by ? keepPreviousData(previous) : undefined;
    },
  });
  const page: PostingsPage | undefined = read.data;
  const nightly = useNightly();
  useQuery(queryOptions("estimates"));   // the price beside Review on a row not reviewed, out with the list (issue 2066)
  const night = useCallback((row: PostingRow) => nightReads(row, nightly), [nightly]);

  // The ticks are the table's own: a tick whose row left the page goes with it.
  useEffect(() => {
    if (!page || read.isPlaceholderData) return;
    const here = new Set(page.rows.map((r) => r.id));
    setTicked((was) => {
      const kept = [...was].filter((id) => here.has(id));
      return kept.length === was.size ? was : new Set(kept);
    });
  }, [page, read.isPlaceholderData]);

  // A posting opened from elsewhere: once the page holding it is here, its row is marked and scrolled to, once; the
  // page it landed on becomes the tab's own and `open` is never asked again, so paging, sorting and later refreshes
  // are the tab's as before and never move the scroll.
  useEffect(() => {
    if (opening === null || !page || read.isPlaceholderData || read.isFetching) return;
    if (page.opened === false) toast("That posting isn't in the table, even with no filters.");
    else document.querySelector(`[data-row="${opening}"]`)?.scrollIntoView({ block: "center" });
    setMarked(page.opened === false ? null : opening);
    setOpening(null);
    update({ page: page.page }, true);
  }, [opening, page, read.isPlaceholderData, read.isFetching, update]);

  const waiting = page === undefined && query !== null && (read.isFetching || read.error === null);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((n) => n + 1);
    void read.refetch();
  };

  const rows = page?.rows ?? [];
  const tickedRows = rows.filter((r) => ticked.has(r.id));
  const clearTicks = () => setTicked(new Set());
  const counts = page?.counts;
  // The filters the counts on screen were read with: while a new ask is out, still the last read's (issue 1459).
  const filters = state?.filters ?? NO_FILTERS;
  const readWith = useRef<Filters>(NO_FILTERS);
  useEffect(() => {
    if (page && !read.isPlaceholderData) readWith.current = filters;
  }, [page, read.isPlaceholderData, filters]);
  const countedWith = read.isPlaceholderData ? readWith.current : filters;
  // Another tab's count is counted under this tab's filters, so it shows only while there are none (issue 1459), or none
  // but the search, whose words go to that tab with the user, and none of that tab's own.
  const besidesWords = (f: Filters) => filtersOn({ ...f, q: "" }) > 0;
  const uncounted = (t: ListTab) => besidesWords(filters) || besidesWords(countedWith) || filters.q.trim() !== countedWith.q.trim()
    || (filters.q.trim() !== "" && besidesWords(states[t].filters));
  const other: ListTab | null = listTab === "you" ? "poller" : listTab === "poller" ? "you" : null;
  // A search that finds nothing here and something under the other tab opens that tab: on the first reply to its words
  // alone, so a row the user archives never moves the user, and the user can still go back to the empty one.
  const words = filters.q.trim();
  const settled = page !== undefined && !read.isPlaceholderData && !read.isFetching;
  const found = page !== undefined && !read.isPlaceholderData && words !== "" && page.total === 0 && other !== null
    && !uncounted(other) && (counts?.added_by[other] ?? 0) > 0 ? other : null;
  const elsewhere = settled ? found : null;
  const leaving = found !== null && jumped.current !== words;  // about to open that tab: Elsewhere's line would ask for nobody
  const lastList = useRef<ListTab>(listTab ?? "all");          // the list tab last shown, through Stopped by rules too
  if (listTab !== null) lastList.current = listTab;
  useEffect(() => {
    if (words === "") jumped.current = "";
    if (!settled || jumped.current === words) return;
    jumped.current = words;                                      // these words have had their first reply
    if (elsewhere === null || listTab === null) return;
    carryWords(listTab, elsewhere);
    setTabState(elsewhere);
    setTicked(new Set());
  }, [settled, elsewhere, listTab, words, carryWords]);
  const tabCount = (t: Tab): number | null => {
    if (t === "rules" || !counts || !state || state.filters.view !== "live") return null;
    if (t !== listTab && uncounted(t)) return null;
    return t === "all" ? (counts.added_by.poller ?? 0) + (counts.added_by.you ?? 0) : counts.added_by[t] ?? 0;
  };
  const loading = read.isPlaceholderData ? "again" : page === undefined && read.error === null ? "first" : false;
  const pages = page ? pagesOf(page) : 1;

  let body = null;
  if (listTab === null) {
    body = <RulesTab />;
  } else if (state !== null) {
    const failedFirst = page === undefined && read.error !== null && !read.isFetching;
    body = (
      <div className="ps-body" data-tab-body={listTab}>
        <Toolbar tab={listTab} typed={state.typed} onType={(text) => update({ typed: text }, true)}
                 filters={state.filters} onFilters={(filters) => {
                   if (filters.note !== noted) setNoted(filters.note);
                   update({ filters: matchable({ ...filters, note: false }) });
                 }}
                 counts={counts}
                 skipped={filters.view === "archived" ? null : skippedCount(counts, countedWith.view)} order={state.order} onOrder={(order) => update({ order })}
                 foldOpen={foldOpen} onFold={setFoldOpen} moreOpen={moreOpen} onMore={setMoreOpen}
                 actions={(
                   <>
                     <TriageSelected rows={tickedRows} onDone={clearTicks} />
                     <TailorSelected ids={tickedRows.map((r) => r.id)} onDone={clearTicks} />
                     <ArchiveSelected rows={tickedRows} onDone={clearTicks} />
                     <TriageAll n={page?.triage_all ?? 0} filters={filtersQuery(listTab, state.filters)} />
                   </>
                 )} />
        {listTab === "all" && filters.view === "live" && words !== "" && page !== undefined && page.total > 0
          ? <ArchivedToo q={words} /> : null}
        {read.error && page !== undefined ? (
          <p className="ps-said" role="alert" data-refresh-error="">
            {`${read.error.message} The rows below are from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        {failedFirst ? (
          <p className="ps-said" role="alert" data-page-error="">
            {read.error?.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : (
          <PostingsTable rows={rows} filters={state.filters} order={state.order} onOrder={(order) => update({ order })}
                         ticked={ticked} onTick={(id, on) => setTicked((was) => {
                           const next = new Set(was);
                           if (on) next.add(id);
                           else next.delete(id);
                           return next;
                         })}
                         onTickAll={(on) => setTicked(on ? new Set(rows.filter(takesTick).map((r) => r.id)) : new Set())}
                         mine={listTab === "all"} night={night} loading={loading} empty={emptyWords(state.filters)} opened={marked} />
        )}
        {page?.total === 0 && state.filters.q.trim() && !leaving && !read.isPlaceholderData && !read.error
          ? <Elsewhere q={state.filters.q} /> : null}
        {still ? (
          <p className="ps-said" role="status" data-still="">
            {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
          </p>
        ) : null}
        {page && page.total > 0 ? (
          <div className="ps-foot" data-pager="">
            <span data-range="">{rangeWords(page)}</span>
            <span className="ps-grow" />
            <Button kind="quiet" size="sm" disabled={page.page <= 1}
                    onClick={() => update({ page: page.page - 1 }, true)} data-prev="">Previous</Button>
            <span className="ps-pageno">{`Page ${page.page} of ${pages}`}</span>
            <Button kind="quiet" size="sm" disabled={page.page >= pages}
                    onClick={() => update({ page: page.page + 1 }, true)} data-next="">Next</Button>
            <label className="vh" htmlFor="ps-size">Rows a page</label>
            <select id="ps-size" className="input ps-size" value={state.size}
                    onChange={(e) => update({ size: Number(e.target.value) })}>
              {SIZES.map((s) => <option key={s} value={s}>{`${s} a page`}</option>)}
            </select>
          </div>
        ) : null}
      </div>
    );
  }

  const poll = tab === "poller" || tab === "all" ? lastPollWords(page) : null;
  return (
    <div className="ps-page">
      <h1>Postings</h1>
      {tab === "all" ? <p className="ps-lede" data-all-line="">{ALL_LINE}</p> : null}
      <p className="ps-lede" data-last-poll="">{poll ?? (tab === "you" ? "The postings you added, from a link or pasted." : "\u00a0")}</p>
      <div className="ps-tabs">
        <Segmented label="Which postings" value={tab}
                   items={TABS.map((t) => ({ key: t.key, label: t.label, count: tabCount(t.key) }))}
                   onChange={(key) => {
                     if (!isTab(key)) return;
                     if (key !== "rules" && key !== lastList.current) carryWords(lastList.current, key);
                     setTab(key);
                     if (openId !== null) navigate({ pathname: "/postings", search: location.search });
                     setOpening(null);
                     setMarked(null);
                   }} />
      </div>
      {body}
      <PostingDrawer id={openId} onClose={closeDrawer} />
      <Toaster />
    </div>
  );
}
