// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md). Working now: each
// lane and each triage slot by its name, its state, and its job; a running job's line with Cancel last, through its
// question (the billed line, Keep it running and Cancel job, its refusal above its buttons), "Stopping" once asked and
// no Cancel for a running form fill; a worker that looks stopped and why, with its log file's name; the night's batch
// line under the main lane, and the jobs it counts, each with Now, once he opens them (issue 2079); and the submit window's note.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, get, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { BatchWaitLine, type WaitingJob, readAgainMs } from "../../kit/BatchWait";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Pill, type Tone, PRIORITY_HOVER } from "../../kit/Marks";
import { toast } from "../../kit/Toast";
import { CANCEL_BILLED, STOPPING_HINT, cancelledWords } from "../tonight/rows";
import {
  type ActivityRead, type RunningJob, type Worker, NOT_STOPPED, batchLine, cancelTitle, claimLine, laneDoes, laneName,
  logLine, looksStopped, postingWords, runningLine, stateWord, workerKey, workerLine, workers,
} from "./model";

const TONE: Record<string, Tone> = { running: "accent", idle: "plain", paused: "wait", stopped: "stop", "not running": "stop" };

function said(error: unknown): string {
  return error instanceof Error && error.message ? error.message : UNREACHABLE;
}

interface LaneProps {
  readonly worker: Worker;
  readonly asked: ReadonlySet<number>;
  readonly onCancel: (job: RunningJob) => void;
  readonly extra?: readonly string[];
}

function Lane({ worker: w, asked, onCancel, extra = [] }: LaneProps) {
  const word = stateWord(w);
  const line = workerLine(w);
  const log = logLine(w);
  return (
    <li className="ac-lane" data-worker={workerKey(w)} data-state={w.state} data-stopped={looksStopped(w) || undefined}>
      <div className="ac-lane-hd">
        <span className={w.state === "running" ? "dot busy" : looksStopped(w) ? "dot stop" : w.state === "paused" ? "dot wait" : "dot"}
              aria-hidden="true" />
        <b className="ac-lane-name">{laneName(w)}</b>
        <Pill tone={TONE[word] ?? "plain"}>{word}</Pill>
      </div>
      <p className="ac-lane-does">{laneDoes(w)}</p>
      {w.running.length ? (
        <ul className="ac-jobs">
          {w.running.map((j) => {
            const stopping = j.cancel_requested_at !== null || asked.has(j.id);
            return (
              <li key={j.id} data-job={j.id}>
                {j.by_hand_priority ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${j.by_hand_priority}`}</span> : null}
                <span className="ac-job-said">{runningLine(j)}</span>
                {NOT_STOPPED.has(j.kind) ? null : stopping
                  ? <span className="ac-stopping" title={STOPPING_HINT}>Stopping</span>
                  : <Button kind="quiet" size="sm" onClick={() => onCancel(j)} data-cancel={j.id}>Cancel</Button>}
              </li>
            );
          })}
        </ul>
      ) : null}
      {line ? <p className="ac-lane-line" data-line="">{line}</p> : null}
      {log ? <p className="ac-log" data-log="">{log}</p> : null}
      <p className="ac-claim">{claimLine(w)}</p>
      {extra.map((x) => <p key={x} className="ac-claim" data-extra="">{x}</p>)}
    </li>
  );
}

/** The most waiting jobs drawn: a night's backlog can hold a thousand. */
const WAITING_SHOWN = 25;

/** The jobs waiting for a batch, each with its line and Now (issue 2079): read once he opens them, and again while they are open (issue 2420),
 * at the slow pace when none waits. */
function WaitingJobs() {
  const [open, setOpen] = useState(false);
  const read = useQuery<readonly WaitingJob[]>({ queryKey: ["jobs", "waiting"], enabled: open, refetchOnMount: "always",
                          refetchInterval: (query) => readAgainMs((query.state.data ?? []).map((j) => j.batch)) || 60_000,
                          queryFn: ({ signal }) => get("/api/jobs", { query: { state: "waiting" }, signal }) as Promise<readonly WaitingJob[]> });
  const jobs = (read.data ?? []).filter((j) => j.batch);
  return (
    <details className="fold ac-waiting" onToggle={(e) => setOpen(e.currentTarget.open)} data-waiting-jobs="">
      <summary>The jobs waiting for a batch</summary>
      <div className="fold-body">
        {read.data === undefined ? <p className="ac-note" role="status">{read.error ? read.error.message : "Reading them."}</p>
          : jobs.length === 0 ? <p className="ac-note">None waits now.</p> : (
            <ul className="ac-jobs">
              {jobs.slice(0, WAITING_SHOWN).map((j) => (
                <li key={j.id} data-job={j.id}>
                  <span className="ac-job-said">{[j.kind_title_said, j.posting ? postingWords({ posting: j.posting, company: null }) : ""].filter(Boolean).join(": ")}</span>
                  <BatchWaitLine job={j} batch={j.batch!} />
                </li>
              ))}
            </ul>
          )}
        {jobs.length > WAITING_SHOWN ? <p className="ac-note">{`The newest ${WAITING_SHOWN} of ${jobs.length.toLocaleString("en-US")}.`}</p> : null}
      </div>
    </details>
  );
}

export function WorkingNow({ activity }: { readonly activity: ActivityRead }) {
  const client = useQueryClient();
  const [asked, setAsked] = useState<ReadonlySet<number>>(new Set());
  const [job, setJob] = useState<RunningJob | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = (j: RunningJob) => {
    setError(null);
    setJob(j);
    setOpen(true);
  };
  const cancel = async () => {
    if (job === null) return;
    setError(null);
    try {
      await send("post", "/api/jobs/{job_id}/cancel", { path: { job_id: job.id } });
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE) {       // sample mode: nothing was sent
        setOpen(false);
        toast(e.message);
        return;
      }
      setError(said(e));
      return;
    }
    const id = job.id;
    setAsked((was) => new Set(was).add(id));
    setOpen(false);
    toast(cancelledWords(true));
    void afterAction(client);
  };
  const batch = batchLine(activity.batch);
  return (
    <section className="tn-panel ac-panel" aria-labelledby="ac-h-working" data-section="working">
      <div className="tn-panel-hd">
        <h2 id="ac-h-working">Working now</h2>
        <span className="ac-note">Checked every 5 seconds</span>
      </div>
      <div className="tn-panel-bd">
        <ul className="ac-lanes">
          {workers(activity).map((w) => (
            <Lane key={workerKey(w)} worker={w} asked={asked} onCancel={ask}
                  extra={w.lane === "main" && batch ? [batch] : []} />
          ))}
        </ul>
        {batch ? <WaitingJobs /> : null}
        {activity.submit_window ? <p className="ac-warn" data-submit-window="">{activity.submit_window}</p> : null}
      </div>
      <Dialog open={open} onClose={() => setOpen(false)} title={job ? cancelTitle(job) : ""} error={error}
              onEdit={() => setError(null)} data-k="cancel"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setOpen(false)}>Keep it running</Button>
                  <Button kind="danger" onClick={cancel} data-go="">Cancel job</Button>
                </>
              )}>
        <p className="dlg-line" data-billed="">{CANCEL_BILLED}</p>
      </Dialog>
    </section>
  );
}
