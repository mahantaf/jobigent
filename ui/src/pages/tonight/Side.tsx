// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, the side column; docs/console/tonight.md).
// Beside the list (the plan's §4.1): Tonight's run (NightlyRun.tsx); Not read yet, how many postings wait for the model,
// what reading them all costs at the triage median and how many nights that is at tonight's budget, and "Choose what
// to read first", a link to Insights' piles; Working now, each lane's worker and triage slot in its own line, a running
// tailor as its pass of three, any other running job as a moving bar with no amount (§4.15); and Watch, each alarm the
// API sends opening to what happened and what to do, and its buttons from its `next` (issue 466): Add company opens Add
// through its address, Open Settings opens Settings, and an alarm with no action has none. "Spent today" isn't repeated
// here.

import { Link } from "react-router";
import { Fold } from "../../kit/Fold";
import { Pill } from "../../kit/Marks";
import { Bar, Segments, tailorProgress } from "../../kit/Progress";
import { ActionButtons } from "./Cards";
import { type Alarm, type RunningJob, type TonightRead, type Working, backlogWords } from "./model";

/** The Insights tab that holds the piles of postings not read yet, by kind of role. */
export const PILES = "/insights/kinds";

export function NotReadYet({ backlog }: { readonly backlog: TonightRead["backlog"] }) {
  const words = backlogWords(backlog);
  return (
    <section className="tn-panel" aria-labelledby="tn-h-unread" data-section="unread">
      <div className="tn-panel-hd"><h3 id="tn-h-unread">Not read yet</h3></div>
      <div className="tn-panel-bd">
        <p data-waiting="">{words.waiting}</p>
        {words.cost ? <p className="soft" data-cost="">{words.cost}</p> : null}
        {backlog.waiting ? <Link className="tn-link" to={PILES}>Choose what to read first</Link> : null}
      </div>
    </section>
  );
}

export interface WorkingNowProps {
  readonly working: readonly Working[];
  /** The frame's running jobs by id (GET /api/activity), for a tailor's pass. */
  readonly jobs: ReadonlyMap<number, RunningJob & { kind?: string }>;
}

export function WorkingNow({ working, jobs }: WorkingNowProps) {
  return (
    <section className="tn-panel" aria-labelledby="tn-h-working" data-section="working">
      <div className="tn-panel-hd"><h3 id="tn-h-working">Working now</h3></div>
      <div className="tn-panel-bd">
        {working.length === 0 ? <p className="soft">No worker has reported yet.</p> : (
          <ul className="tn-lanes">
            {working.map((w) => {
              const job = w.job_id !== null ? jobs.get(w.job_id) : undefined;
              const tailor = job?.kind === "tailor_resume" ? tailorProgress(job) : null;
              return (
                <li key={w.worker} data-worker={w.worker} data-state={w.state}>
                  <span className={w.state === "running" ? "dot busy" : w.state === "stopped" ? "dot stop" : "dot"} aria-hidden="true" />
                  <span className="tn-lane-said">{w.said}</span>
                  {w.state === "running" ? (
                    tailor && tailor.amount
                      ? <Segments label={tailor.label} now={tailor.amount.now} of={tailor.amount.of} words={tailor.words} />
                      : <Bar label={`${w.said.split(":")[0]}: working`} />
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}

export function Watch({ watch }: { readonly watch: readonly Alarm[] }) {
  return (
    <section className="tn-panel" aria-labelledby="tn-h-watch" data-section="watch">
      <div className="tn-panel-hd">
        <h3 id="tn-h-watch">Watch</h3>
        {watch.length ? <Pill tone="wait">{watch.length}</Pill> : null}
      </div>
      <div className="tn-panel-bd">
        {watch.length === 0 ? <p className="soft">Nothing to watch.</p> : (
          <ul className="tn-watch">
            {watch.map((alarm, i) => (
              <li key={`${alarm.kind}-${alarm.title}`} data-alarm={alarm.kind} data-k={`alarm-${i}`}>
                <Fold summary={<><span className={alarm.sev === "bad" ? "dot stop" : "dot wait"} aria-hidden="true" />{alarm.title}</>}>
                  <p>{alarm.detail}</p>
                  <p><b>What to do:</b> {alarm.next.said}</p>
                  {alarm.next.actions.length ? <ActionButtons actions={alarm.next.actions} need={null} /> : null}
                </Fold>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
