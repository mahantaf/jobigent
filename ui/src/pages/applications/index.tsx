// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). The
// Applications page, at #/applications: the plan's R4 (§4.5, §12.5, §17.3 and §17.6). One read, GET /api/applications,
// on open, on focus when older than 30 s and after an action, never on a timer. Two lists: Filled but not submitted,
// the forms the filler filled and parked, each with Record as sent; and Sent, newest first, with the outcome chips,
// each row's Outcome button; a role with a note of his on its posting has the kit's muted note icon after it (issue
// 700). A row opens its detail (Detail.tsx). Every route that answers with the application
// redraws its row and the open detail in place from the reply, and a row keeps its place while the page is open, so
// nothing jumps; the read is keyed, so a refresh keeps scroll, focus, an open fold, an open menu and typed text. Issue
// 999: a find box over both lists (company or role), the Sent list sorted by its headers (Sort by on a phone) and shown
// a page at a time; `#/applications?q=<words>` fills the box and `?open=<id>` opens that application's detail, as
// Search and jump opens it.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { send } from "../../api/client";
import { QUERIES, afterAction, queryOptions } from "../../api/queries";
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
import {
  type AppRow, DEFAULT_ORDER, FILLED_LINE, FIND_HINT, FIND_LABEL, OUTCOMES, type Order, type Outcome, SIZES, SORT_CHOICES,
  type Size, type SortKey, ariaSort, clicked, counts, isFilled, keepOrder, lede, matches, noneFound, noteCell, outcomeTone,
  outcomeWord, pageOf, replaced, sentCell, sentSorted, sinceWords, unsentWords, versionWord,
} from "./model";
import "../tonight/tonight.css";
import "./applications.css";

const KEY = QUERIES.applications.key;

function Company({ row }: { readonly row: AppRow }) {
  const version = versionWord(row.variant);
  return (
    <span className="ap-co">
      {row.by_hand_priority ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${row.by_hand_priority}`}</span> : null}
      <span className="clip" title={row.company ?? undefined}>{row.company ?? "No company"}</span>
      {version ? <Tag title={`Resume ${version}`}>{version}</Tag> : null}
    </span>
  );
}

function Lists({ rows, open, ask, words, setWords }: {
  readonly rows: readonly AppRow[]; readonly open: (id: number) => void;
  readonly ask: (id: number, what: "outcome" | "record") => void;
  readonly words: string; readonly setWords: (words: string) => void;
}) {
  const [filter, setFilter] = useState<Outcome | null>(null);
  const [order, setOrder] = useState<Order>(DEFAULT_ORDER);
  const [size, setSize] = useState<Size>(SIZES[0]);
  const [page, setPage] = useState(1);
  const kept = useRef<{ order: Order; ids: number[] }>({ order, ids: [] });
  // A drawn row keeps its place while the page is open, in the order chosen; a new order sorts every row at once.
  const sortedIds = sentSorted(rows, order);
  kept.current = kept.current.order === order ? { order, ids: keepOrder(kept.current.ids, sortedIds) } : { order, ids: sortedIds };
  const byId = new Map(rows.map((r) => [r.id, r]));
  const sentAll = kept.current.ids.map((id) => byId.get(id)).filter((r): r is AppRow => r !== undefined);
  const sent = sentAll.filter((r) => matches(r, words));
  const filled = rows.filter(isFilled).filter((r) => matches(r, words));
  const shown = filter === null ? sent : sent.filter((r) => r.outcome === filter);
  const paged = pageOf(shown, page, size);
  const n = counts(sent);
  const searching = words.trim() !== "";
  const restart = <T,>(set: (value: T) => void) => (value: T) => {
    set(value);
    setPage(1);
  };
  const sortBy = restart(setOrder);
  const head = (key: SortKey, label: string) => ({ key, label, sort: ariaSort(order, key), onSort: () => sortBy(clicked(order, key)) });
  const choice = SORT_CHOICES.findIndex(([o]) => o.key === order.key && o.dir === order.dir);
  return (
    <>
      <p className="ap-lede">{lede(sentAll.length)}</p>
      <div className="ap-tools" data-tools="">
        <label className="ap-find">
          <span className="vh">{FIND_LABEL}</span>
          <input type="search" className="input" value={words} placeholder={FIND_HINT} autoComplete="off" spellCheck={false}
                 aria-label={FIND_LABEL} onChange={(e) => { setWords(e.target.value); setPage(1); }} data-find="" />
        </label>
        {searching || filter !== null ? (
          <Button kind="quiet" size="sm" onClick={() => { setWords(""); setFilter(null); setPage(1); }} data-clear="">Clear</Button>
        ) : null}
        <label className="ap-sortby" data-sortby="">
          <span>Sort by</span>
          <select className="input" value={choice} onChange={(e) => sortBy(SORT_CHOICES[Number(e.target.value)]![0])}>
            {SORT_CHOICES.map(([, said], i) => <option key={said} value={i}>{said}</option>)}
          </select>
        </label>
      </div>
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
          <h2 id="ap-h-sent">Sent <span className="n">{sent.length}</span></h2>
          {sent.length ? (
            <Chips label="Where it stands">
              {OUTCOMES.filter(([k]) => n[k] > 0 || filter === k).map(([k, said]) => (
                <Chip key={k} pressed={filter === k} count={n[k]} onPress={(on) => { setFilter(on ? k : null); setPage(1); }}>{said}</Chip>
              ))}
            </Chips>
          ) : null}
        </div>
        <Table label="Sent" empty={noneFound(words, filter)} onOpen={(key) => open(Number(key))}
               columns={[head("company", "Company"), head("title", "Role"), head("outcome", "Outcome"), head("sent", "Sent"),
                         { key: "note", label: "Note" }, { key: "act", label: "Change", align: "right" }]}
               rows={paged.rows.map((r) => {
                 const note = noteCell(r);
                 const since = sinceWords(r);
                 return { key: String(r.id), name: `${r.company ?? ""}, ${r.title ?? ""}`, cells: {
                   company: <Company row={r} />, title: <RoleCell row={r} />,
                   outcome: <span className="ap-out"><Pill tone={outcomeTone(r.outcome)}>{outcomeWord(r.outcome)}</Pill>
                     {since ? <span className="soft">{since}</span> : null}</span>,
                   sent: <span className="ap-nowrap">{sentCell(r)}</span>,
                   note: note ? <span className="clip ap-note-cell" title={note.title}>{note.text}</span> : null,
                   act: <Button kind="outlined" size="sm" onClick={() => ask(r.id, "outcome")} data-outcome-row="">Outcome</Button>,
                 } };
               })} />
        {shown.length ? (
          <Pager label="Sent" range={paged.range} page={paged.page} pages={paged.pages} size={size} sizes={SIZES}
                 onPage={setPage} onSize={(s) => { setSize(s as Size); setPage(1); }} />
        ) : null}
      </section>
    </>
  );
}

/** The Role cell: the title, and the note icon after it when he wrote a note on the posting (issue 700). */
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
  const query = useQuery(queryOptions("applications"));
  const rows = query.data as AppRow[] | undefined;
  const [openId, setOpenId] = useState<number | null>(null);
  const [drawn, setDrawn] = useState<number | null>(null);      // the row the drawer draws, kept while it leaves
  const [asking, setAsking] = useState<{ id: number; what: "outcome" | "record"; open: boolean } | null>(null);
  const byId = useMemo(() => new Map((rows ?? []).map((r) => [r.id, r])), [rows]);
  // Search and jump's address (issue 999): `?q=` the words in the find box, `?open=` an application's detail, opened
  // once its row is read and taken off the address when the detail closes.
  const [address, setAddress] = useSearchParams();
  const asked = address.get("q") ?? "";
  const [words, setWords] = useState(asked);
  const seeded = useRef(asked);
  useEffect(() => {
    if (asked === seeded.current) return;
    seeded.current = asked;
    setWords(asked);
  }, [asked]);
  const openParam = address.get("open");
  const opening = openParam !== null && /^\d+$/.test(openParam) ? Number(openParam) : null;
  useEffect(() => {
    if (opening === null || !byId.has(opening)) return;
    setDrawn(opening);
    setOpenId(opening);
  }, [opening, byId]);
  const closeDetail = () => {
    setOpenId(null);
    if (opening !== null) {
      setAddress((was) => {
        const next = new URLSearchParams(was);
        next.delete("open");
        return next;
      }, { replace: true, preventScrollReset: true });
    }
  };

  /** A route's reply: its row redrawn in place, then every read an action changes asked again. */
  const onRow = (row: AppRow) => {
    client.setQueryData<AppRow[]>(KEY, (now) => replaced(now, row));
    void afterAction(client);
  };
  /** "It wasn't sent after all": the record undone, the row gone from Sent; null, or the API's refusal. */
  const unsend = async (row: AppRow): Promise<string | null> => {
    let state: string;
    try {
      state = (await send("post", "/api/applications/{application_id}/unsent", { path: { application_id: row.id } })).state;
    } catch (e) {
      return said(e);
    }
    closeDetail();
    toast(unsentWords(row.company, state));
    await afterAction(client);
    return null;
  };
  const open = (id: number) => {
    setDrawn(id);
    setOpenId(id);
  };
  const detail = drawn !== null ? byId.get(drawn) ?? null : null;
  const askRow = asking !== null ? byId.get(asking.id) ?? null : null;
  const closeAsk = () => setAsking((a) => (a === null ? null : { ...a, open: false }));
  const undo = (r: AppRow) => void unsend(r).then((refused) => { if (refused !== null) toast(refused); });
  return (
    <div className="tn-page ap-page" data-applications="">
      <PageLoad heading="Applications" read={query} blocks={[2, 5, 3]}>
        {(data) => (
          <>
            {query.error ? (
              <p className="ap-said" role="alert" data-refresh-error="">
                {`${query.error.message} What shows below is from the last read.`}{" "}
                <Button kind="outlined" size="sm" onClick={() => void query.refetch()}>Try again</Button>
              </p>
            ) : null}
            <Lists rows={data as AppRow[]} open={open} ask={(id, what) => setAsking({ id, what, open: true })}
                   words={words} setWords={setWords} />
          </>
        )}
      </PageLoad>
      <Detail row={detail} open={openId !== null && detail !== null} onClose={closeDetail} onRow={onRow}
              unsend={unsend} undo={undo} />
      {askRow !== null ? (
        <>
          <OutcomeDialog row={askRow} open={asking?.what === "outcome" && asking.open} onClose={closeAsk} wrote={onRow} />
          <RecordDialog row={askRow} open={asking?.what === "record" && asking.open} onClose={closeAsk} wrote={onRow}
                        unsend={undo} />
        </>
      ) : null}
      <Toaster />
    </div>
  );
}
