// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Compare; docs/console/workspace.md). The
// Compare tab, at #/page/:applicationId/compare (the plan's E7, §4.4, §7.1 moment 13, §17.3), from GET
// /api/applications/{application_id}/compare (issue 451), built from the two pages, never from the fixes: the count
// line and both scores, the revised one marked projected while no review has read it, and the classic console's
// measured and projected lines; What changed on the page, found by comparing the two, one row a change, pointing at a
// row outlining that bullet on both pages, its bullet folding open to its full text (before and after of a rewording);
// What you asked for, each fix and the user's words Done, or Not done with why; Keep current and Use revised; then the pages
// (ComparePages.tsx). The reply is asked on open, on focus once it is 30 s old, and again for a new revised page (its
// job is in the key); a refresh keeps every fold, the view, the switch and the row pointed at.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, get, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Pill } from "../../kit/Marks";
import { Segmented } from "../../kit/Segmented";
import { toast } from "../../kit/Toast";
import {
  ASKED_HEAD, type Asked, CHANGED_HEAD, type Change, type Compare, KEEP, KEPT, LEGEND, MARK_TONE, MARK_WORDS,
  NO_REVISED, NOTHING_CHANGED, PAGES_HEAD, SHOW_LABEL, USE, USED, USED_PAGE, type View, VIEWS, runsOn,
} from "./compare";
import { ComparePages } from "./ComparePages";
import { type Read, pageKey } from "./model";

/** How the user last chose to show the pages; side by side to begin with (the plan's `compareView`). */
let VIEW: View = "side";

/** What Compare's reply is kept under: the application, and the revised page's job, so a new revised page asks again. */
export function compareKey(applicationId: number, jobId: number): readonly unknown[] {
  return ["applications", "compare", applicationId, jobId];
}

function Runs({ change, side }: { readonly change: Change; readonly side: "current" | "revised" }) {
  const runs = runsOn(change.runs, side) ?? [];
  return (
    <>
      {runs.map((r, i) => {
        const text = `${i > 0 ? " " : ""}${r.text}`;
        if (r.kind === "same") return <span key={i}>{text}</span>;
        return r.kind === "removed" ? <del key={i} className="cmp-w">{text}</del> : <ins key={i} className="cmp-w">{text}</ins>;
      })}
    </>
  );
}

/** One change: its mark, its sentence, and its bullet folded to its full text. */
function ChangeRow({ change, at, on, point }: {
  readonly change: Change; readonly at: number; readonly on: boolean; readonly point: (at: number | null) => void;
}) {
  return (
    <li className={`cmp-chg${on ? " cmp-on" : ""}`} tabIndex={0} data-change-row={at} data-mark={change.mark}
        onMouseEnter={() => point(at)} onMouseLeave={() => point(null)}
        onFocus={() => point(at)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) point(null); }}>
      <span className="cmp-chg-hd"><Pill tone={MARK_TONE[change.mark]}>{MARK_WORDS[change.mark]}</Pill></span>
      <div className="cmp-chg-body">
        <p data-said="">{change.said}</p>
        {change.text !== null ? (
          <details className="ws-orig" data-bullet-fold="">
            <summary className="xs">The bullet</summary>
            {change.runs?.length ? (
              <>
                <p className="quote"><b>Before: </b><Runs change={change} side="current" /></p>
                <p className="quote"><b>After: </b><Runs change={change} side="revised" /></p>
              </>
            ) : <p className="quote">{change.text}</p>}
          </details>
        ) : null}
      </div>
    </li>
  );
}

function AskedRow({ row }: { readonly row: Asked }) {
  const done = row.status === "done";
  return (
    <li className="cmp-asked" data-asked={row.status} data-asked-kind={row.kind}>
      <span><Pill tone={done ? "go" : "stop"}>{row.status_said}</Pill></span>
      <div className="cmp-chg-body">
        <p>{row.kind === "words" ? <>Your change: <span className="quote">{`"${row.said}"`}</span></> : row.said}</p>
        {row.serves ? <p className="soft xs">{row.serves}</p> : null}
        <p className={done ? "soft" : undefined} data-why="">{done ? row.why : <><b>Why not: </b>{row.why}</>}</p>
      </div>
    </li>
  );
}

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

export function CompareTab({ read, phone }: { readonly read: Read; readonly phone: boolean }) {
  const client = useQueryClient();
  const jobId = read.revised?.job_id ?? null;
  const [chose, setChose] = useState<{ jobId: number; line: string; which: "use" | "keep" } | null>(null);
  const settled = chose !== null && (jobId === null || jobId === chose.jobId);
  const query = useQuery({
    queryKey: compareKey(read.id, jobId ?? 0),
    queryFn: ({ signal }) => get("/api/applications/{application_id}/compare", { path: { application_id: read.id }, signal }),
    enabled: jobId !== null && !settled,
    staleTime: 30_000, refetchOnMount: "always", refetchOnWindowFocus: true, retry: false,
  });
  const [view, setView] = useState<View>(VIEW);
  const [pointed, setPointed] = useState<number | null>(null);
  const [sending, setSending] = useState(false);
  const line = useRef<HTMLParagraphElement>(null);
  const moved = useRef(false);
  useEffect(() => {                                     // the buttons are gone: focus on the line that says what happened
    if (!settled || !moved.current) return;
    moved.current = false;
    line.current?.focus();
  }, [settled]);

  const choose = async (which: "use" | "keep", job: number) => {
    const used = read.revised?.projected ? USED : USED_PAGE;   // before the read changes: only code's own page is projected
    const line = which === "use" ? used : KEPT;
    setSending(true);
    try {
      await send("post", which === "use" ? "/api/jobs/{job_id}/use-revised" : "/api/jobs/{job_id}/keep-current",
                 { path: { job_id: job } });
    } catch (e) {
      toast(said(e) === SAMPLE_WRITE ? SAMPLE_WRITE : said(e));
      setSending(false);
      return;
    }
    moved.current = true;
    setChose({ jobId: job, line, which });
    setSending(false);
    toast(line);
    void afterAction(client);
  };

  let body;
  if (settled) {
    body = <p className="ws-said" tabIndex={-1} ref={line} data-chose={chose!.which}>{chose!.line}</p>;
  } else if (jobId === null) {
    body = <p className="soft" data-no-revised="">{NO_REVISED}</p>;
  } else if (query.data === undefined) {
    body = query.error ? (
      <p className="ws-said stop" role="alert" data-compare-error="">
        {said(query.error)} <Button kind="outlined" size="sm" onClick={() => void query.refetch()}>Try again</Button>
      </p>
    ) : (
      <div aria-busy="true" data-compare-loading="">
        <p className="vh" role="status">Loading the comparison.</p>
        {[64, 88, 72, 54].map((w) => <span key={w} className="skel" style={{ width: `${w}%` }} />)}
      </div>
    );
  } else {
    const c: Compare = query.data;
    body = (
      <>
        {query.error ? (
          <p className="ws-said stop" role="alert" data-refresh-error="">
            {`${said(query.error)} The comparison below is from the last read.`}
          </p>
        ) : null}
        <div className="rv-head" data-compare-head="">
          <p className="rv-one"><b data-count-said="">{c.count_said}</b></p>
          <p className="rv-one" data-scores-said="">{c.scores_said}</p>
          {c.measured ? <p className="rv-one soft" data-measured="">{c.measured}</p> : null}
          {c.notes.map((n, i) => <p key={i} className="rv-one soft" data-note="">{n}</p>)}
        </div>
        <div className="ws-row" data-choose="">
          <Button kind="outlined" onClick={() => void choose("keep", c.job_id)} disabled={sending} data-keep="">{KEEP}</Button>
          <Button kind="filled" onClick={() => void choose("use", c.job_id)} disabled={sending} data-use="">{USE}</Button>
        </div>
        <section className="ws-block" data-changed="">
          <h2 className="h-block">{CHANGED_HEAD}</h2>
          {c.changes.length ? (
            <ul className="cmp-list">
              {c.changes.map((ch, i) => (
                <ChangeRow key={`${ch.mark}:${ch.key}:${ch.place}:${i}`} change={ch} at={i} on={pointed === i} point={setPointed} />
              ))}
            </ul>
          ) : <p className="soft" data-nothing-changed="">{NOTHING_CHANGED}</p>}
        </section>
        <section className="ws-block" data-asked-for="">
          <h2 className="h-block">{ASKED_HEAD}</h2>
          <ul className="cmp-list">
            {c.asked.map((row, i) => <AskedRow key={`${row.kind}:${row.said}:${i}`} row={row} />)}
          </ul>
        </section>
        <section className="ws-block" data-pages="">
          <h2 className="h-block">{PAGES_HEAD}</h2>
          <p className="xs soft cmp-legend">{LEGEND}</p>
          {phone ? null : (
            <Segmented label={SHOW_LABEL} value={view} onChange={(v) => { VIEW = v as View; setView(v as View); }} items={VIEWS} />
          )}
          <ComparePages compare={c} applicationId={read.id} pageKey={pageKey(read)} view={view} phone={phone} pointed={pointed} />
        </section>
      </>
    );
  }
  return <div className="ws-tab-body" data-tab-body="compare">{body}</div>;
}
