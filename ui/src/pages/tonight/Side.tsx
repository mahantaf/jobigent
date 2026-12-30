// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, the side column; docs/console/tonight.md).
// Beside the list (the plan's §4.1): Tonight's run (NightlyRun.tsx); Not read yet, how many postings wait for the model,
// what reading them all costs at the triage median and how many nights that is at tonight's budget, and "Choose what
// to read first", a link to Insights' piles; Working now, each lane's worker and triage slot in its own line, a running
// tailor as its pass of three, any other running job as a moving bar with no amount (§4.15). Watch, under them, is
// Watch.tsx's. "Spent today" isn't repeated here.

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { queryOptions } from "../../api/queries";
import { Bar, Segments, tailorProgress } from "../../kit/Progress";
import { type RunningJob, type TonightRead, type Working, backlogWords } from "./model";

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

/** The jobs in a batch in one line, from the frame's GET /api/activity, never asked again (issue 2456); none, nothing. */
function InBatch() {
  const said = useQuery({ ...queryOptions("activity"), enabled: false }).data?.batch?.said;
  if (!said) return null;
  return (
    <li data-in-batch="">
      <span className="dot busy" aria-hidden="true" />
      <span className="tn-lane-said">{said}</span>
    </li>
  );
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
            <InBatch />
          </ul>
        )}
      </div>
    </section>
  );
}
