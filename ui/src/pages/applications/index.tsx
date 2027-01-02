// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). The
// Applications page, at #/applications: the plan's R4 (§4.5, §12.5, §17.3 and §17.6). One read, GET
// /api/applications/page, which finds, sorts, counts and pages (issue 1817), on open, on a new page, order, chip or
// words, on focus when older than 30 s and after an action, never on a timer. Two lists: Filled but not submitted, the
// forms the filler filled and parked, each with Record as sent; and Sent, newest first, with the outcome chips, each
// row's Outcome button; a role with a note of the user's on its posting has the kit's muted note icon after it (issue 700). A
// row opens its detail (Detail.tsx). Every route that answers with the application redraws its row and the open detail
// in place from the reply, and a row keeps its place while the page is open, so nothing jumps; the read is keyed, so a
// refresh keeps scroll, focus, an open fold, an open menu and typed text. Issue 999: a find box over both lists
// (company or role), the Sent list sorted by its headers (Sort by on a phone) and shown a page at a time;
// `#/applications?q=<words>` fills the box and `?open=<id>` opens that application's detail, as Search and jump opens
// it. Issue 1922: words that match neither list say where else they are found (postings/Elsewhere.tsx). Issue 1817: what was last read stays on screen until the next page arrives or fails. Issue 1913: words or a chip
// whose read fails leave the page, the box and what the user typed, and say so where the rows would be. Issue 2373: Back, Forward
// and a reload bring back the words, the chip, the order, the page and the size (frame/left.ts). Issue 2518: over the
// lists, applied, turned down and no answer yet, each a filter; a sent row's Turned down button; and ticks on sent rows
// with Mark turned down (N), one day for all, the refused ones left ticked with why (TurnedDown.tsx).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { send } from "../../api/client";
import { QUERIES, afterAction, queryOptions } from "../../api/queries";
import { HELD_MS, leftOn, useLeft } from "../../frame/left";
import { PageLoad } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Chip, Chips } from "../../kit/Chip";
import { Pill, Tag, PRIORITY_HOVER } from "../../kit/Marks";
import { NoteMark } from "../../kit/Notes";
import { Pager } from "../../kit/Pager";
import { Table } from "../../kit/Table";
import { Toaster, toast } from "../../kit/Toast";
import { Detail } from "./Detail";
import { OutcomeDialog, RecordDialog, said } from "./Dialogs";
import { TurnedDownAll, TurnedDownDialog, undoMarks } from "./TurnedDown";
import {
  type AppPage, type AppRow, type Left, type Order, type Size, type SortKey, type View, DEFAULT_ORDER, FILLED_LINE,
  FIND_HINT, FIND_LABEL, FIND_WAIT_MS, OUTCOMES, SIZES, SORT_CHOICES, TALLY, ariaSort, clicked, keepPlaces, lede, leftUnder,
  markOf, nameOf, noneFound, noteCell, outcomeTone, outcomeWord, pageQuery, rangeWords, redrawn, rowsOf, sentCell, sinceWords, unsentWords, versionWord,
} from "./model";
import { Elsewhere } from "../postings/Elsewhere";
import "../tonight/tonight.css";
import "./applications.css";

const KEY = QUERIES.applications.key;

function Company({ row }: { readonly row: AppRow }) {
  const version = versionWord(row.variant);
  return (
    <span className="ap-co">
      {row.by_hand_priority ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${row.by_hand_priority}`}</span> : null}
      <span className="clip" title={row.company ?? undefined}>{row.company ?? "No company"}</span>
      {row.outside_said ? <Tag>{row.outside_said}</Tag>                 /* no page of Jobigent's went out (issue 2516) */
        : version ? <Tag title={`Resume ${version}`}>{version}</Tag> : null}
    </span>
  );
}

/** What is on screen: the last page read, the view it answers, and its sent rows in the places they keep. */
interface Shown {
  readonly page: AppPage;
  readonly view: View;
  readonly sent: readonly AppRow[];
}

/** What a row's button, or the ticked rows', opens. */
type What = "outcome" | "record" | "turned";

/** The ticked rows of one view, and why each refused one is still ticked (issue 2518). */
interface Ticks {
  readonly view: string;
  readonly ids: ReadonlySet<number>;
  readonly why: ReadonlyMap<number, string>;
}
const NO_TICKS: Ticks = { view: "", ids: new Set(), why: new Map() };

interface Asking {
  readonly view: View;
  readonly setView: (change: Partial<View>) => void;
  readonly words: string;
  readonly setWords: (words: string) => void;
}

/** The find box, Clear and Sort by, over the lists. */
function Tools({ view, setView, words, setWords }: Asking) {
  const { order, outcome } = view;
  const choice = SORT_CHOICES.findIndex(([o]) => o.key === order.key && o.dir === order.dir);
  return (
    <div className="ap-tools" data-tools="">
      <label className="ap-find">
        <span className="vh">{FIND_LABEL}</span>
        <input type="search" className="input" value={words} placeholder={FIND_HINT} autoComplete="off" spellCheck={false}
               aria-label={FIND_LABEL} onChange={(e) => setWords(e.target.value)} data-find="" />
      </label>
      {words.trim() !== "" || outcome !== null ? (
        <Button kind="quiet" size="sm" onClick={() => { setWords(""); setView({ q: "", outcome: null }); }} data-clear="">Clear</Button>
      ) : null}
      <label className="ap-sortby" data-sortby="">
        <span>Sort by</span>
        <select className="input" value={choice} onChange={(e) => setView({ order: SORT_CHOICES[Number(e.target.value)]![0] })}>
          {SORT_CHOICES.map(([, said], i) => <option key={said} value={i}>{said}</option>)}
        </select>
      </label>
    </div>
  );
}

/** Applied, turned down and no answer yet, over the rows the words find, each a filter of Sent (issue 2518); a zero is
 * drawn, since the line is a count first. Only what was sent is in any of them, so never a skipped job. */
function Tally({ counts, view, setView }: Pick<Asking, "view" | "setView"> & { readonly counts: AppPage["counts"] }) {
  const all = OUTCOMES.reduce((n, [k]) => n + counts[k], 0);
  return (
    <div className="chips" role="group" aria-label="What you sent" data-tally="">
      {TALLY.map(([k, words]) => (
        <Chip key={words} pressed={view.outcome === k} onPress={(on) => setView({ outcome: on ? k : null })}>
          {words} <span className="n">{k === null ? all : counts[k]}</span>
        </Chip>
      ))}
    </div>
  );
}

/** Mark turned down (N), always over the sent rows so a tick moves nothing; the ones refused, each with why. */
function Bulk({ rows, ticks, mark }: { readonly rows: readonly AppRow[]; readonly ticks: Ticks; readonly mark: (rows: readonly AppRow[]) => void }) {
  const ticked = rows.filter((r) => ticks.ids.has(r.id));
  const todo = ticked.filter((r) => r.outcome !== "turned_down");
  const already = ticked.length - todo.length;
  const refused = ticked.filter((r) => ticks.why.has(r.id));
  return (
    <div className="ap-bulk" data-bulk="">
      <div className="ap-acts">
        <Button kind="tonal" size="sm" disabled={todo.length === 0} onClick={() => mark(todo)} data-mark-all="">
          {`Mark turned down (${todo.length})`}
        </Button>
        {already ? <span className="soft" data-already="">{`${already} ticked ${already === 1 ? "is" : "are"} turned down already.`}</span> : null}
      </div>
      {refused.length ? (
        <div role="alert" data-refused="">
          <p className="ap-said">Still ticked:</p>
          <ul className="ap-lines">{refused.map((r) => <li key={r.id}>{`${nameOf(r)}: ${ticks.why.get(r.id)}`}</li>)}</ul>
        </div>
      ) : null}
    </div>
  );
}

/** Words or a chip whose read failed, in the rows' place (issue 1913): the sentence, and Try again. */
function Failed({ said, retry }: { readonly said: string; readonly retry: () => void }) {
  return (
    <p className="ap-said" role="alert" data-results-error="">
      {said} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
    </p>
  );
}

function Lists({ shown, view, setView, open, ask, words, setWords, failed, ticks, onTick, mark }: Asking & {
  readonly shown: Shown;
  readonly open: (id: number) => void; readonly ask: (id: number, what: What) => void;
  readonly ticks: Ticks; readonly onTick: (id: number, on: boolean) => void; readonly mark: (rows: readonly AppRow[]) => void;
  /** Failed, in place of the rows. */
  readonly failed: ReactNode;
}) {
  const { page, sent } = shown;
  const { filled, counts } = page;
  const { order, outcome: filter } = view;
  const found = OUTCOMES.reduce((n, [k]) => n + counts[k], 0);
  const nowhere = shown.view.q !== "" && !found && !filled.length;       // neither list holds the words
  const sameWords = shown.view.q === view.q;              // whether the counts on screen are of the words asked for
  const sortBy = (next: Order) => setView({ order: next });
  const head = (key: SortKey, label: string) => ({ key, label, sort: ariaSort(order, key), onSort: () => sortBy(clicked(order, key)) });
  return (
    <>
      <p className="ap-lede">{lede(page.sent_total)}</p>
      <Tools view={view} setView={setView} words={words} setWords={setWords} />
      {failed !== null && !sameWords ? failed : <>
      <Tally counts={counts} view={view} setView={setView} />
      {filled.length ? (
        <section className="tn-sec" aria-labelledby="ap-h-filled" data-section="filled">
          <div className="tn-sec-hd"><h2 id="ap-h-filled">Filled but not submitted <span className="n">{filled.length}</span></h2></div>
          <Table label="Filled but not submitted" empty="" onOpen={(key) => open(Number(key))}
                 columns={[{ key: "company", label: "Company" }, { key: "title", label: "Role" },
                           { key: "state", label: "Where it is" }, { key: "act", label: "Next", align: "right" }]}
                 rows={filled.map((r) => ({ key: String(r.id), name: `${r.company ?? ""}, ${r.title ?? ""}`, cells: {
                   company: <Company row={r} />, title: <RoleCell row={r} />,
                   state: <span className="soft">{r.morning_call === "dropped" ? r.drop_reason_said ?? "Dropped" : FILLED_LINE}</span>,
                   act: <Button kind="tonal" size="sm" onClick={() => ask(r.id, "record")} data-record-row="">Record as sent</Button>,
                 } }))} />
        </section>
      ) : null}
      <section className="tn-sec" aria-labelledby="ap-h-sent" data-section="sent">
        <div className="tn-sec-hd">
          <h2 id="ap-h-sent">Sent <span className="n">{found}</span></h2>
          {found ? (
            <Chips label="Where it stands">
              {OUTCOMES.filter(([k]) => counts[k] > 0 || filter === k).map(([k, said]) => (
                <Chip key={k} pressed={filter === k} count={counts[k]} onPress={(on) => setView({ outcome: on ? k : null })}>{said}</Chip>
              ))}
            </Chips>
          ) : null}
        </div>
        {failed ?? <>
        {sent.length === 0 && shown.view.q.trim() && !nowhere ? (
          <p className="ap-lede" data-elsewhere="">
            {"Only what you sent is listed here. "}
            <Link to={`/postings?q=${encodeURIComponent(shown.view.q.trim())}`}>{`Look for "${shown.view.q.trim()}" in Postings`}</Link>
          </p>
        ) : null}
        {sent.length ? <Bulk rows={sent} ticks={ticks} mark={mark} /> : null}
        <Table label="Sent" empty={noneFound(shown.view.q, shown.view.outcome)} onOpen={(key) => open(Number(key))}
               ticked={new Set([...ticks.ids].map(String))} onTick={(key, on) => onTick(Number(key), on)}
               columns={[head("company", "Company"), head("title", "Role"), head("outcome", "Outcome"), head("sent", "Sent"),
                         { key: "note", label: "Note" }, { key: "act", label: "Change", align: "right" }]}
               rows={sent.map((r) => {
                 const note = noteCell(r);
                 const since = sinceWords(r);
                 return { key: String(r.id), name: `${r.company ?? ""}, ${r.title ?? ""}`, cells: {
                   company: <Company row={r} />, title: <RoleCell row={r} />,
                   outcome: <span className="ap-out"><Pill tone={outcomeTone(r.outcome)}>{outcomeWord(r.outcome)}</Pill>
                     {since ? <span className="soft">{since}</span> : null}</span>,
                   sent: <span className="ap-nowrap">{sentCell(r)}</span>,
                   note: note ? <span className="clip ap-note-cell" title={note.title}>{note.text}</span> : null,
                   act: (
                     <span className="ap-row-acts">
                       {r.outcome === "turned_down" ? null : (
                         <Button kind="outlined" size="sm" onClick={() => ask(r.id, "turned")} data-turned-row="">Turned down</Button>
                       )}
                       <Button kind="outlined" size="sm" onClick={() => ask(r.id, "outcome")} data-outcome-row="">Outcome</Button>
                     </span>
                   ),
                 } };
               })} />
        {nowhere ? <Elsewhere q={shown.view.q} onApplications /> : null}
        {sent.length ? (
          <Pager label="Sent" range={rangeWords((page.page - 1) * page.size + 1, sent.length, page.total)}
                 page={page.page} pages={page.pages} size={view.size} sizes={SIZES}
                 onPage={(to) => setView({ page: to })} onSize={(size) => setView({ size: size as Size })} />
        ) : null}
        </>}
      </section>
      </>}
    </>
  );
}

/** The Role cell: the title, and the note icon after it when the user wrote a note on the posting (issue 700). */
function RoleCell({ row }: { readonly row: AppRow }) {
  return (
    <span className="ap-role">
      <span className="clip" title={row.title ?? undefined}>{row.title}</span>
      {row.note_count > 0 ? <NoteMark first={row.posting_notes[0]?.text} /> : null}
    </span>
  );
}

export function Component() {
  const client = useQueryClient();
  const [openId, setOpenId] = useState<number | null>(null);
  const [drawn, setDrawn] = useState<number | null>(null);      // the row the drawer draws, kept while it leaves
  const [asking, setAsking] = useState<{ id: number; what: What; open: boolean } | null>(null);
  const [ticks, setTicks] = useState<Ticks>(NO_TICKS);
  const [marking, setMarking] = useState<{ rows: readonly AppRow[]; view: string; open: boolean } | null>(null);   // as they were when the user pressed
  // Search and jump's address (issue 999): `?q=` the words in the find box, `?open=` an application's detail, opened
  // once its row is read and taken off the address when the detail closes.
  const [address, setAddress] = useSearchParams();
  const asked = address.get("q") ?? "";
  const openParam = address.get("open");
  const opening = openParam !== null && /^\d+$/.test(openParam) ? Number(openParam) : null;
  const readLeft = (value: unknown) => leftUnder(value, asked);
  const location = useLocation();
  const [left] = useState(() => readLeft(leftOn(location)));     // as this entry of the history was left (issue 2373)
  const [words, setWords] = useState(left?.words ?? asked);
  const [view, show] = useState<View>(left?.view ?? { q: asked.trim(), outcome: null, order: DEFAULT_ORDER, page: 1, size: SIZES[0] });
  /** A new search, chip, order or size starts again at page 1. */
  const setView = (change: Partial<View>) => show((was) => ({ ...was, page: 1, ...change }));
  const seeded = useRef(asked);
  useEffect(() => {
    if (asked === seeded.current) return;
    seeded.current = asked;
    setWords(asked);
    setView({ q: asked.trim() });
  }, [asked]);
  useLeft<Left>((path) => path === "/applications", { words, view }, readLeft, (was) => {
    setWords(was.words);
    show(was.view);
  });
  useEffect(() => {                                              // typing asks once the user pauses
    const q = words.trim();
    if (q === view.q) return undefined;
    const timer = setTimeout(() => setView({ q }), FIND_WAIT_MS);
    return () => clearTimeout(timer);
  }, [words, view.q]);

  const [carried, setCarried] = useState<number | null>(null);   // an open detail whose row left the page, read with it
  const query = useQuery({ ...queryOptions("applications", { query: pageQuery(view, opening ?? carried) }), gcTime: HELD_MS });
  const data = query.data as AppPage | undefined;
  const [, redraw] = useState(0);
  // Every row read since the page opened, as last read or answered by a route: the open detail's row is here after it
  // leaves the page.
  const known = useRef(new Map<number, AppRow>());
  const landed = useRef<AppPage | undefined>(undefined);
  if (data !== undefined && data !== landed.current) {
    landed.current = data;
    for (const r of rowsOf(data)) known.current.set(r.id, r);
  }
  // What is on screen, kept while the next page is on its way and when it fails. The places are kept (`settled`) once a
  // read of this view has landed, never from an older reply the client held; `moved`, the rows a route answered here.
  const screen = useRef<{ key: string; view: View; page: AppPage; ids: number[]; settled: boolean } | null>(null);
  const moved = useRef(new Set<number>());
  if (data !== undefined) {
    const key = JSON.stringify(view);
    const was = screen.current?.key === key ? screen.current : null;
    if (was === null) moved.current.clear();
    const stays = (id: number) => {
      const row = known.current.get(id);
      return moved.current.has(id) && row !== undefined && row.submitted_at !== null
        && (view.outcome === null || row.outcome === view.outcome);
    };
    const now = data.sent.map((r) => r.id);
    screen.current = { key, view, page: data, settled: was?.settled === true || !query.isFetching,
                       ids: was?.settled ? keepPlaces(was.ids, now, stays, data.page) : now };
  }
  const shown: Shown | undefined = screen.current === null ? undefined : { ...screen.current,
    sent: screen.current.ids.map((id) => known.current.get(id)).filter((r): r is AppRow => r !== undefined) };
  // Words or a chip whose read failed: said where the rows would be. A page, an order or a size that failed, or a refresh,
  // leaves the rows, as they still answer what the user asked to see. A first read that failed with words has no page to keep,
  // but keeps the box.
  const bare = useRef(false);                                     // no page yet, but the box is on screen: it stays
  const askedFor = shown === undefined ? view.q !== "" || bare.current : shown.view.q !== view.q || shown.view.outcome !== view.outcome;
  // It stays said while the view is asked again, until a read lands (issue 1968).
  const broke = useRef<{ readonly view: string; readonly said: string } | null>(null);
  if (data !== undefined) broke.current = null;
  else if (query.error !== null) broke.current = { view: JSON.stringify(view), said: query.error.message };
  const failed = broke.current?.view === JSON.stringify(view) && askedFor
    ? <Failed said={broke.current.said} retry={() => void query.refetch()} /> : null;
  bare.current = shown === undefined && (bare.current || failed !== null);
  useEffect(() => {
    if (opening === null || !known.current.has(opening)) return;
    setDrawn(opening);
    setOpenId(opening);
  }, [opening, data]);
  useEffect(() => {
    if (openId !== null && data !== undefined && !rowsOf(data).some((r) => r.id === openId)) setCarried(openId);
  }, [openId, data]);
  const closeDetail = () => {
    setOpenId(null);
    setCarried(null);
    if (opening !== null) {
      setAddress((was) => {
        const next = new URLSearchParams(was);
        next.delete("open");
        return next;
      }, { replace: true, preventScrollReset: true });
    }
  };

  /** A route's reply: its row redrawn in place. */
  const put = (row: AppRow) => {
    known.current.set(row.id, row);
    moved.current.add(row.id);
    client.setQueriesData<AppPage>({ queryKey: KEY }, (now) => now && redrawn(now, row));
    redraw((n) => n + 1);
  };
  /** The same, then every read an action changes asked again. */
  const onRow = (row: AppRow) => {
    put(row);
    void afterAction(client);
  };
  // ---- ticks and turned down (issue 2518): the ticks are of the view they were made in, so none waits out of sight
  const viewKey = JSON.stringify(view);
  const mine = ticks.view === viewKey ? ticks : NO_TICKS;
  const onTick = (id: number, on: boolean) => setTicks((was) => {
    const now = was.view === viewKey ? was : NO_TICKS;
    const ids = new Set(now.ids);
    const why = new Map(now.why);
    if (on) ids.add(id);
    else ids.delete(id);
    why.delete(id);
    return { view: viewKey, ids, why };
  });
  const undoMark = (...rows: readonly AppRow[]) => undoMarks(rows, put, () => void afterAction(client));
  /** "It wasn't sent after all": the record undone, the row gone from Sent; null, or the API's refusal. */
  const unsend = async (row: AppRow): Promise<string | null> => {
    let state: string;
    try {
      state = (await send("post", "/api/applications/{application_id}/unsent", { path: { application_id: row.id } })).state;
    } catch (e) {
      return said(e);
    }
    moved.current.delete(row.id);
    closeDetail();
    toast(unsentWords(row.company, state));
    await afterAction(client);
    return null;
  };
  const open = (id: number) => {
    setDrawn(id);
    setOpenId(id);
  };
  const detail = drawn !== null ? known.current.get(drawn) ?? null : null;
  const askRow = asking !== null ? known.current.get(asking.id) ?? null : null;
  const closeAsk = () => setAsking((a) => (a === null ? null : { ...a, open: false }));
  const undo = (r: AppRow) => void unsend(r).then((refused) => { if (refused !== null) toast(refused); });
  return (
    <div className="tn-page ap-page" data-applications="">
      <PageLoad heading="Applications" blocks={[2, 5, 3]}
                read={{ data: shown ?? (bare.current ? null : undefined), error: query.error, isFetching: query.isFetching, refetch: query.refetch }}>
        {(on) => on === null ? (
          <>
            <Tools view={view} setView={setView} words={words} setWords={setWords} />
            {failed ?? <p className="ap-said" role="status">Loading</p>}
          </>
        ) : (
          <>
            {query.error && failed === null ? (
              <p className="ap-said" role="alert" data-refresh-error="">
                {`${query.error.message} What shows below is from the last read.`}{" "}
                <Button kind="outlined" size="sm" onClick={() => void query.refetch()}>Try again</Button>
              </p>
            ) : null}
            <Lists shown={on} view={view} setView={setView} open={open} ask={(id, what) => setAsking({ id, what, open: true })}
                   words={words} setWords={setWords} failed={failed} ticks={mine} onTick={onTick}
                   mark={(rows) => setMarking({ rows, view: viewKey, open: true })} />
          </>
        )}
      </PageLoad>
      <Detail row={detail} open={openId !== null && detail !== null} onClose={closeDetail} onRow={onRow}
              unsend={unsend} undo={undo} undoMark={undoMark} />
      {askRow !== null ? (
        <>
          <OutcomeDialog row={askRow} open={asking?.what === "outcome" && asking.open} onClose={closeAsk} wrote={onRow} undo={undoMark} />
          <TurnedDownDialog of={markOf(askRow)} open={asking?.what === "turned" && asking.open} onClose={closeAsk} wrote={onRow}
                            undo={undoMark} />
          <RecordDialog row={askRow} open={asking?.what === "record" && asking.open} onClose={closeAsk} wrote={onRow}
                        unsend={undo} />
        </>
      ) : null}
      {marking !== null ? (
        <TurnedDownAll rows={marking.rows} open={marking.open} onClose={() => setMarking((m) => m && { ...m, open: false })}
                       put={put} undo={(rows) => void undoMark(...rows)} done={(why) => {
                         setTicks({ view: marking.view, ids: new Set(why.keys()), why });
                         void afterAction(client);
                       }} />
      ) : null}
      <Toaster />
    </div>
  );
}
