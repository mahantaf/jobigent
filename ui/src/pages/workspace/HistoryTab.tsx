// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, History; docs/console/workspace.md). The
// History tab (the plan's §4.3 and §17.3): how the page was built, each pass in plain sentences with the check's own
// line one click away (a job from before the sentences shows that line alone), which page stands; what it cost so far,
// a table of what each step cost beside what it was quoted (§4.9), each step opening to its prompts (issue 931); Tailor again, through the Ask; and Drop, with why
// and a note, no reason chosen for the user, then an Undo toast that restores it. After sending it is read only.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { toast } from "../../kit/Toast";
import {
  CHOOSE_REASON, DROP_LINE, DROP_REASONS, DROPPED_LINE, type Line, READ_ONLY, type Read, WAIT_FOR_JOB, builtWords,
  costHeading, droppable, dropped, droppedWords, dropTitle, moving, passLines, passReview, restoredWords,
} from "./model";
import { CostTable } from "./CostTable";
import { TailorAsk } from "./TailorAsk";

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

function Lines({ lines }: { readonly lines: readonly Line[] }) {
  return (
    <ul className="ws-lines">
      {lines.map((l, i) => (
        <li key={i}>
          {l.original !== null ? (
            <details className="ws-orig">
              <summary>{l.said}</summary>
              <code data-original="">{l.original}</code>
            </details>
          ) : <span data-said="">{l.said}</span>}
        </li>
      ))}
    </ul>
  );
}

/** How the page was built: the job's passes, read when the tab opens. */
function Built({ read }: { readonly read: Read }) {
  const built = read.built;
  const job = useQuery({ ...queryOptions("job", { jobId: built?.job_id ?? 0 }), enabled: built !== null });
  if (built === null) {
    return <p className="soft" data-built="none">{read.has_page ? "No record of how this page was built." : "No page has been built yet."}</p>;
  }
  if (job.data === undefined) {
    if (job.error) {
      return (
        <p className="ws-said stop" role="alert" data-built="error">
          {job.error.message} <Button kind="outlined" size="sm" onClick={() => void job.refetch()}>Try again</Button>
        </p>
      );
    }
    return (
      <div aria-busy="true" data-built="loading">
        <p className="vh" role="status">Loading.</p>
        {[64, 48, 56].map((w) => <span key={w} className="skel" style={{ width: `${w}%` }} aria-hidden="true" />)}
      </div>
    );
  }
  const shown = job.data.shown;
  return (
    <div data-built="shown">
      <p className="xs soft">{builtWords(built)}</p>
      {shown === null || shown.passes.length === 0 ? <p className="soft">This job kept no passes.</p> : (
        <ol className="ws-passes">
          {shown.passes.map((pass, i) => {
            const { lines, read: notes } = passLines(pass);
            const review = passReview(pass);
            return (
              <li key={i} data-pass={i + 1}>
                <p className="ws-pass-hd">{pass.headline}</p>
                {lines.length ? <Lines lines={lines} /> : null}
                {notes.length ? (
                  <ul className="ws-lines ws-read">
                    {notes.map((n, j) => typeof n === "string" ? <li key={j}>{n}</li> : (
                      <li key={j}>{n.said}<ul>{n.items.map((x, k) => <li key={k}>{x}</li>)}</ul></li>
                    ))}
                  </ul>
                ) : null}
                {review ? <p className="xs" data-pass-review="">{review}</p> : null}
              </li>
            );
          })}
        </ol>
      )}
      {shown?.landed ? <p className="ws-landed" data-landed="">{shown.landed}</p> : null}
    </div>
  );
}

/** What it cost so far: each step beside what it was quoted, each opening to its prompts (CostTable.tsx). */
function CostBlock({ read }: { readonly read: Read }) {
  return (
    <div className="ws-block" data-cost="">
      <h2 className="h-block">{costHeading(read.cost)}</h2>
      <CostTable cost={read.cost} className="ws-cost" />
    </div>
  );
}

/** Drop's question: why, from the closed list with none chosen, and the user's note. */
function DropDialog({ read, open, onClose }: { readonly read: Read; readonly open: boolean; readonly onClose: () => void }) {
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const restore = async () => {
    try {
      const reply = await send("patch", "/api/postings/{posting_id}", { path: { posting_id: read.posting_id }, body: { state: "triaged" } });
      toast(restoredWords(read.company, reply));
      void afterAction(client);
    } catch (e) {
      toast(said(e));
    }
  };
  const drop = async () => {
    if (reason === "") {
      setError(CHOOSE_REASON);
      return;
    }
    try {
      await send("put", "/api/applications/{application_id}/call", {
        path: { application_id: read.id },
        body: { call: "dropped", reason: reason as (typeof DROP_REASONS)[number][0], note: note.trim() || null },
      });
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE) {          // sample mode: nothing was sent
        onClose();
        toast(SAMPLE_WRITE);
        return;
      }
      setError(said(e));
      return;
    }
    onClose();
    setReason("");
    setNote("");
    toast(droppedWords(read.company), { action: { label: "Undo", run: () => void restore() }, undo: true });
    void afterAction(client);
  };
  return (
    <Dialog open={open} onClose={onClose} title={dropTitle(read.company)} error={error} onEdit={() => setError(null)}
            data-k="drop" footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Keep it</Button>
                <Button kind="danger" onClick={drop} data-go="">Drop</Button>
              </>
            )}>
      <p className="dlg-line">{DROP_LINE}</p>
      <Field as="select" label="Why" value={reason} onChange={setReason}
             options={[{ value: "", label: "Choose a reason" }, ...DROP_REASONS.map(([value, label]) => ({ value, label }))]} />
      <Field as="textarea" label="Note (optional)" value={note} onChange={setNote} rows={3} placeholder="In your own words" />
    </Dialog>
  );
}

export function HistoryTab({ read }: { readonly read: Read }) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [dropping, setDropping] = useState(false);
  const sent = read.submitted_at !== null;
  const busy = moving(read);
  const restore = async () => {
    try {
      const reply = await send("patch", "/api/postings/{posting_id}", { path: { posting_id: read.posting_id }, body: { state: "triaged" } });
      toast(restoredWords(read.company, reply));
      void afterAction(client);
    } catch (e) {
      toast(said(e));
    }
  };
  return (
    <div className="ws-tab-body" data-tab-body="history">
      <div className="ws-block">
        <h2 className="h-block">How the page was built</h2>
        <Built read={read} />
      </div>
      <CostBlock read={read} />
      {sent ? <p className="soft" data-read-only="">{READ_ONLY}</p> : dropped(read) ? (
        <p className="ws-said" data-dropped="">{DROPPED_LINE} <Button kind="outlined" size="sm" onClick={restore}>Restore</Button></p>
      ) : (
        <div className="ws-row" data-history-actions="">
          <Button kind="outlined" onClick={() => setAsking(true)} disabled={busy !== null}
                  title={busy !== null ? WAIT_FOR_JOB : undefined} data-tailor-again="">Tailor again</Button>
          {droppable(read) ? <Button kind="danger" onClick={() => setDropping(true)} data-drop="">Drop this application</Button> : null}
          <TailorAsk read={read} open={asking} onClose={() => setAsking(false)} />
          <DropDialog read={read} open={dropping} onClose={() => setDropping(false)} />
        </div>
      )}
    </div>
  );
}
