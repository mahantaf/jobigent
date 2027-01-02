// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise; docs/console/workspace.md). The
// Revise tab (the plan's E6, §4.3, §17.3): Your change, Fixes to send with their ticks (Python's defaults, or as the user
// last sent them from this page), Other changes you can make (the rows whose projection lowers the score, each with
// why the user might want it), the projected score and Gaps; then Revise, asked first through the Ask with its range, or
// "Free" and why for a structural revise, its question saying when it replaces a revised page already waiting. Ask
// for fixes in its two forms, its progress while it runs, GET /api/applications/{application_id}/fixes read every 3 s
// until the fixes land. A refused send comes back above the box, "Your change was not made" and the route's sentence,
// the user's words still in it, with Tailor again when that is the way out; so does a change the tailor couldn't follow
// (`change_refused`). When the refusal is that a revise already runs, the tab reads that state at once, so the reason
// and the user's words in their box show under the progress, and stay the user's until the user sends them (issue 2323): the box after a
// change of tab too, and the reason only until that revise ends (issue 2364), or, when it ended before the tab was
// read again, a toast in its place (issue 2392), which says to send it again only when the tab still takes a change
// (issue 2405). A send that may have gone through shows its sentence alone, with no "Your change was not made". The user's
// ticks and the user's words are the page's own state, kept while the rows stay the same, so a refresh moves no tick and no
// typed text.

import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, SAMPLE_WRITE, inSample } from "../../api/client";
import { queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Job, unknownProgress } from "../../kit/Progress";
import { toast } from "../../kit/Toast";
import { READ_ONLY, type Read } from "./model";
import { pageScore } from "./review";
import {
  ASK_GO, ASK_LINE, ASK_NOT_SEND, ASK_NOT_SEND_LINE, ASK_SEND, ASKED, ASKING, CHANGE_HINT, CHANGE_LABEL,
  CHANGE_PLACEHOLDER, FIXES_HEAD, FREE, FREE_SAID, type Fixes, GAPS_HEAD, NO_PAGE, NOT_MADE, OTHER_HEAD, OTHER_LINE,
  PROJECTED_HEAD, QUEUED, RAN_OUT, REMEMBERED, type Refusal, type Row, RUNNING, RUNNING_OUT, SEND, SEND_AGAIN, STILL_GOES,
  TICKS_DIFFER, WHY_WANT, askFixesTitle, askForm, askLines, askTitle, cantRun, nothingSent, nothingToTick, reviseBody, rowsKey,
  rowsOf, stateOf, structural, takesWords, ticked, ticksDiffer, ticksOf, waitingLine,
} from "./revise";
import { TailorAsk } from "./TailorAsk";

/** The user's ticks and words per application, kept while the rows they were made on stay the same, so changing tab or a
 * refresh never loses them. `refused`: the route refused these words, so new rows never replace them. */
const KEPT = new Map<number, { key: string; ticks: boolean[]; change: string; refused?: boolean }>();

function useKept(id: number, fixes: Fixes) {
  const key = rowsKey(fixes);
  const [kept, setKept] = useState(() => {
    const was = KEPT.get(id);
    if (was !== undefined && was.key === key) return was;
    return was?.refused ? { ...was, key, ticks: ticksOf(fixes) } : { key, ticks: ticksOf(fixes), change: fixes.change ?? "" };
  });
  const now = kept.key === key ? kept : { ...kept, key, ticks: ticksOf(fixes) };
  useEffect(() => {
    KEPT.set(id, now);
    if (now !== kept) setKept(now);
  }, [id, now, kept]);
  return {
    ticks: now.ticks, change: now.change, refused: now.refused === true,
    tick: (at: number, on: boolean) => setKept({ ...now, ticks: now.ticks.map((t, i) => (i === at ? on : t)) }),
    write: (change: string) => setKept({ ...now, change }),
    refuse: (refused: boolean) => setKept((k) => ({ ...k, refused })),
  };
}

/** What the route's 409 says when a revise already runs (`plain.REFUSED_WORDS`, revise_running): it sends no code. */
const REVISE_RUNS = "a revise of this page is running";

/** The fixes of the page's read, asked again after a refusal and landed, when they say no revise runs; else null. A
 * failed read stays invalidated. */
function noneRuns(client: QueryClient, id: number): Fixes | null {
  const state = client.getQueryState<Read>(queryOptions("application", { applicationId: id }).queryKey);
  if (state?.data === undefined || state.isInvalidated || state.data.fixes.revising != null) return null;
  return state.data.fixes;
}

/** One row: its tick, what it does and where, the bullet folded to its full text (both bullets of a swap, before and
 * after of a rewrite), why, and its projected effect. */
function FixLine({ item, on, onTick }: { readonly item: Row; readonly on: boolean; readonly onTick: (on: boolean) => void }) {
  const { row, at } = item;
  return (
    <li className="rv-fix" data-fix-row={at} data-lowers={item.lowers || undefined}>
      <label className="rs-tick">
        <input type="checkbox" checked={on} onChange={(e) => onTick(e.target.checked)} data-tick={at} />
        <span><b>{row.do}</b>{row.where ? <span className="soft">{` ${row.where}`}</span> : null}</span>
      </label>
      {row.full.length ? (
        <details className="ws-orig rv-bullet" data-bullet="">
          <summary className="quote">{row.bullet || row.full[0]!.text}</summary>
          {row.full.map((x, j) => <p key={j} className="quote">{x.label ? <b>{`${x.label}: `}</b> : null}{x.text}</p>)}
        </details>
      ) : row.bullet ? <p className="quote">{row.bullet}</p> : null}
      {row.why ? <p className="soft">{item.lowers ? <><b>{WHY_WANT}</b>{` ${row.why}`}</> : row.why}</p> : null}
      {row.effect ? <p className="xs" data-effect="">{`Expected effect: ${row.effect}`}</p> : null}
    </li>
  );
}

function Refused({ said, tailorAgain, maybeDone = false, onTailor, sent }: {
  readonly said: string; readonly tailorAgain: boolean; readonly maybeDone?: boolean; readonly onTailor: () => void; readonly sent: boolean;
}) {
  const at = useRef<HTMLDivElement>(null);
  useEffect(() => {                                   // a send just refused: in sight, so it never seems lost (issue #65)
    if (sent) at.current?.scrollIntoView?.({ block: "nearest" });
  }, [sent, said]);
  return (
    <div className="ws-said-block" role="alert" data-not-made="" ref={at}>
      {maybeDone ? null : <p className="ws-said stop"><b>{NOT_MADE}</b></p>}
      <p data-reason="">{said}</p>
      {tailorAgain ? (
        <div className="ws-row"><Button kind="outlined" paid size="sm" onClick={onTailor} data-tailor-again="">Tailor again</Button></div>
      ) : null}
    </div>
  );
}

export function ReviseTab({ read }: { readonly read: Read }) {
  const client = useQueryClient();
  const [asked, setAsked] = useState(false);
  const watching = asked || read.fixes.asking_fixes != null;
  const live = useQuery({ ...queryOptions("fixes", { applicationId: read.id, active: watching }), enabled: watching });
  const fixes: Fixes = live.data !== undefined && watching ? live.data : read.fixes;
  const landed = watching && live.data !== undefined && !live.data.asking_fixes;
  useEffect(() => {                                   // the fixes landed: stop reading them, and read the page again
    if (!landed) return;
    setAsked(false);
    void client.invalidateQueries({ queryKey: ["applications", "one", read.id] });
  }, [landed, client, read.id]);

  const { ticks, change, refused, tick, write, refuse } = useKept(read.id, fixes);
  const [sending, setSending] = useState(false);
  const [asking, setAsking] = useState(false);
  const [tailoring, setTailoring] = useState(false);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const [empty, setEmpty] = useState<string | null>(null);

  useEffect(() => {                                   // a refused send: the question closes, its sentence goes above the box
    if (!sending) return undefined;
    return client.getMutationCache().subscribe((event) => {
      if (event.type !== "updated" || event.action.type !== "error") return;
      const e = event.mutation.state.error;
      if (e instanceof ApiError && e.message === SAMPLE_WRITE && inSample()) return;
      const why = e instanceof Error ? e.message : String(e);
      const ended = why.includes(REVISE_RUNS) ? noneRuns(client, read.id) : null;
      if (ended) toast(takesWords(ended) ? `${RAN_OUT} ${SEND_AGAIN}` : RAN_OUT);   // it ended before the read after it
      else setRefusal({ said: why, tailorAgain: e instanceof ApiError && e.data.way_out === "tailor_again",
                        maybeDone: e instanceof ApiError && e.maybeDone });
      refuse(true);
      setSending(false);
    });
  }, [sending, client, read.id]);

  const revising = fixes.revising != null;
  const ran = useRef(revising);
  useEffect(() => {                                   // that revise ended: a refusal because it ran is over, the user's words stay
    if (ran.current && !revising) setRefusal((r) => (r?.said.includes(REVISE_RUNS) ? null : r));
    ran.current = revising;
  }, [revising]);
  const { dataUpdatedAt } = useQuery({ ...queryOptions("application", { applicationId: read.id }), enabled: false });
  useEffect(() => {                                   // the same, when this tab never saw that revise running (issue 2392)
    if (refusal?.said.includes(REVISE_RUNS) && noneRuns(client, read.id)) setRefusal(null);
  }, [refusal, dataUpdatedAt, client, read.id]);

  const state = stateOf(read, fixes, asked);
  const { send, other } = useMemo(() => rowsOf(fixes), [fixes]);
  const chosen = ticked(fixes, ticks);
  const free = structural(chosen, change);
  const rows = ticks.filter(Boolean).length;
  const words = takesWords(fixes);
  const ticking = (fixes.rows ?? []).length > 0;
  const form = askForm(fixes);

  const changeBox = (
    <div className="ws-block" data-change="">
      <Field as="textarea" label={CHANGE_LABEL} value={change} rows={3} placeholder={CHANGE_PLACEHOLDER} hint={CHANGE_HINT}
             onChange={(v) => { write(v); setEmpty(null); }} />
    </div>
  );
  const refusedBox = (said: Refusal | null) => said
    ? <Refused said={said.said} tailorAgain={said.tailorAgain} maybeDone={said.maybeDone === true} onTailor={() => setTailoring(true)} sent={refusal !== null} /> : null;

  const tailorAsk = <TailorAsk read={read} open={tailoring} onClose={() => setTailoring(false)} />;
  const body = (inner: ReactNode) => (
    <div className="ws-tab-body" data-tab-body="revise" data-revise={state.state}>{inner}{tailorAsk}</div>
  );

  switch (state.state) {
    case "sent": return body(<p className="soft" data-read-only="">{READ_ONLY}</p>);
    case "no_page": return body(<p className="soft">{NO_PAGE}</p>);
    case "revising":
      return body(
        <div data-revising="">
          <Job progress={unknownProgress(RUNNING, "Revising")} />
          <p className="soft xs">{RUNNING_OUT}</p>
          {refusal || refused ? <>{refusedBox(refusal)}{changeBox}</> : null}
        </div>,
      );
    case "closed":
      return body(
        <div className="ws-said-block" data-cant-run="">
          <p>{cantRun(fixes)}</p>
          {fixes.way_out === "tailor_again" ? (
            <div className="ws-row"><Button kind="outlined" paid size="sm" onClick={() => setTailoring(true)} data-tailor-again="">Tailor again</Button></div>
          ) : null}
        </div>,
      );
    default:
      break;
  }

  const go = () => {
    if (rows === 0 && change.trim() === "") {
      setEmpty(nothingSent(fixes, ticking));
      return;
    }
    setEmpty(null);
    setRefusal(null);
    setSending(true);
  };
  const said = refusal ?? (fixes.change_refused ? { said: fixes.change_refused, tailorAgain: false } : null);
  const projection = fixes.projection;
  const waiting = waitingLine(fixes);
  const nothing = nothingToTick(fixes);

  return body(
    <>
      {state.state === "asking" ? (
        <div data-asking-fixes="">
          <Job progress={unknownProgress(ASKING, "Asking for fixes")} />
        </div>
      ) : null}
      {waiting ? <p className="ws-said" data-waiting="">{waiting}</p> : null}
      {refusedBox(said)}
      {words ? changeBox : null}
      {form !== null && state.state !== "asking" ? (
        <div className="ws-said-block" data-ask-fixes={form}>
          <p>{form === "send" ? ASK_SEND : ASK_NOT_SEND}</p>
          <div className="ws-row">
            <Button kind="tonal" paid size="sm" onClick={() => setAsking(true)} data-ask-for-fixes="">{ASK_GO}</Button>
            <span className="soft xs">{STILL_GOES}</span>
          </div>
        </div>
      ) : null}
      {nothing ? <p className="soft" data-nothing-to-tick="">{nothing}</p> : null}
      {send.length ? (
        <div className="ws-block" data-row="send">
          <h3 className="h-block">{FIXES_HEAD}</h3>
          <ol className="rv-fixes">
            {send.map((item) => <FixLine key={item.at} item={item} on={ticks[item.at] === true} onTick={(on) => tick(item.at, on)} />)}
          </ol>
          {fixes.remembered ? <p className="soft xs" data-remembered="">{REMEMBERED}</p> : null}
        </div>
      ) : null}
      {other.length ? (
        <div className="ws-block" data-row="other">
          <h3 className="h-block">{OTHER_HEAD}</h3>
          <p className="soft xs">{OTHER_LINE}</p>
          <ol className="rv-fixes">
            {other.map((item) => <FixLine key={item.at} item={item} on={ticks[item.at] === true} onTick={(on) => tick(item.at, on)} />)}
          </ol>
        </div>
      ) : null}
      {projection ? (
        <div className="ws-block" data-row="projected">
          <h3 className="h-block">{PROJECTED_HEAD}</h3>
          <p className="rv-score" data-projected-score="">{pageScore(projection.score, true)}</p>
          {fixes.projection_said ? <p className="soft">{fixes.projection_said}</p> : null}
          {ticksDiffer(fixes, ticks) ? <p className="soft xs" data-ticks-differ="">{TICKS_DIFFER}</p> : null}
        </div>
      ) : null}
      {(fixes.gap_lines ?? []).length ? (
        <div className="ws-block" data-row="gaps">
          <h3 className="h-block">{GAPS_HEAD}</h3>
          <ul className="ws-lines">{fixes.gap_lines!.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </div>
      ) : null}
      {words || ticking ? (
        <div className="ws-block">
          <div className="ws-row">
            <Button kind="filled" paid={!free} onClick={go} data-send-revise="">{SEND}</Button>
            {free ? <span className="soft xs" data-free="">{FREE_SAID}</span> : null}
          </div>
          {empty ? <p className="ws-said stop" role="alert" data-nothing-sent="">{empty}</p> : null}
        </div>
      ) : null}
      <Ask open={sending} onClose={() => setSending(false)} action="revise" body={reviseBody(read, fixes, ticks, change)}
           title={askTitle(read)} go={SEND} lines={askLines(fixes, rows, change)} {...(free ? { free: FREE } : {})}
           onDone={() => { refuse(false); toast(QUEUED); }} data-k="ask" />
      <Ask open={asking} onClose={() => setAsking(false)} action="review" kind="review_fixes"
           body={{ posting_id: read.posting_id, fixes_only: true }} title={askFixesTitle(read)} go={ASK_GO}
           lines={[form === "not-send" ? ASK_NOT_SEND_LINE : ASK_LINE]}
           onDone={() => {
             client.removeQueries({ queryKey: ["applications", "fixes", read.id] });   // an earlier ask's reply says nothing now
             toast(ASKED);
             setAsked(true);
           }} data-k="ask-fixes" />
    </>,
  );
}
