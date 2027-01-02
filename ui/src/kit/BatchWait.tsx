// Implements docs/architecture.md §6 (Proof, the new interface: The kit, A job waiting for its batch; docs/console/kit.md;
// issues 2079 and 2456). A job waiting for a batch at half price (§2.1, Batches, day and night) is working, and says so
// wherever a page shows it: the working mark, and the API's line, "Triaging, in a batch: sent 1 minute ago, usually 2 to
// 4", or its short one where the row says the work beside it; the rest on hover; and Now, which asks through the Ask with
// its kind's full price, Ask for fixes' own price and name for a review that is one (`asking`, issues 2497 and 2500), whose
// line opens with "Fixes", not "Reviewing", as the classic console's does (issue 2504), sends POST
// /api/jobs/{job_id}/now and toasts the reply's words, and stays open when the line goes (AskHost, issue 2420). Once the user
// pressed it there is no Now.
// `BatchWaitLine` draws a job already read. `RowBatchWait` draws a listed posting's from its row, whose `pending_job` holds
// the same `batch`, so a list asks nothing for its rows, and its own read is asked again while a job on it moves
// (`readAgainMs`); `BatchWait` reads GET /api/jobs/{job_id}, for the workspace alone.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { components } from "../api/schema";
import { queryOptions } from "../api/queries";
import { openAsk } from "./AskHost";
import { Button } from "./Button";
import type { PaidKind } from "./paid";
import { toast } from "./Toast";
import "./batchwait.css";

type Schemas = components["schemas"];
export type BatchState = Schemas["BatchWait"];
export type WaitingJob = Pick<Schemas["Job"], "id" | "kind" | "state" | "kind_said" | "kind_title_said" | "posting" | "batch">
  /** true on a review that is Revise's Ask for fixes, which has its own estimate. */
  & Pick<Schemas["PendingJob"], "asking">;

/** How often a read that shows a moving job is asked again, as Tonight and Activity are. */
export const MOVING_MS = 5_000;

/** A job that will end by itself soon: running, in a batch, or queued for a worker and not for the night. */
export function moves(job: Pick<Schemas["PendingJob"], "state" | "night"> | null | undefined): boolean {
  return !!job && (job.state === "running" || job.state === "waiting" || (job.state === "queued" && !job.night));
}

/** When a read that shows jobs is asked again: false while none of them moves. */
export function readAgainMs(jobs: readonly (Pick<Schemas["PendingJob"], "state" | "night"> | null | undefined)[]): number | false {
  return jobs.some(moves) ? MOVING_MS : false;
}

export function BatchWaitLine({ job, batch, short = false }: { readonly job: WaitingJob; readonly batch: BatchState;
                                                                /** The short line, where the work is said beside it. */
                                                                readonly short?: boolean }) {
  const client = useQueryClient();
  const what = `the ${job.asking ? "fixes" : job.kind_said ?? "job"}${job.posting?.company ? ` for ${job.posting.company}` : ""}`;
  const line = job.asking ? batch.line.replace(/^Reviewing\b/, "Fixes") : batch.line;
  const ask = () => openAsk({
    action: "now", kind: job.asking ? "review_fixes" : job.kind as PaidKind, values: { job_id: job.id }, title: `Go on with ${what} now?`,
    lines: [batch.said], go: "Now", "data-k": "ask-now",
    onDone: (reply) => {
      toast((reply as Schemas["JobNow"]).said);
      void client.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  return (
    <div className="batch-wait" data-batch-wait={job.id}>
      <span className="batch-said" title={short ? `${line}. ${batch.said}` : batch.said}>
        <i className="dot busy" aria-hidden="true" />
        {short ? batch.short : line}
      </span>
      {batch.can_go ? (
        <Button kind="outlined" paid size="sm" onClick={ask} aria-label={`Now: ${what}`} data-batch-now="">Now</Button>
      ) : null}
    </div>
  );
}

/** A listed posting's job waiting for a batch, from its row; `fallback`, what the row says of it already, for one that
 * waits for none. */
export function RowBatchWait({ row, fallback = null, short = false }: {
  readonly row: { readonly company: string | null; readonly title: string | null; readonly id: number;
                  readonly pending_job: Schemas["PendingJob"] | null };
  readonly fallback?: ReactNode;
  readonly short?: boolean;
}) {
  const job = row.pending_job;
  if (job === null || job.state !== "waiting" || !job.batch) return <>{fallback}</>;
  return <BatchWaitLine job={{ ...job, posting: { id: row.id, title: row.title, company: row.company } }} batch={job.batch}
                        short={short} />;
}

/** One waiting job by its id; `fallback`, what the page says of it already, until it is read and once it waits no more. */
export function BatchWait({ jobId, fallback = null }: { readonly jobId: number; readonly fallback?: ReactNode }) {
  const read = useQuery({ ...queryOptions("job", { jobId }), refetchIntervalInBackground: false,
                          refetchInterval: MOVING_MS });
  const job = read.data;
  if (job === undefined || job.state !== "waiting" || !job.batch) return <>{fallback}</>;
  // the job's own read has no `asking`: its payload says it, as db.pending_job reads it for a row
  return <BatchWaitLine job={{ ...job, asking: job.kind === "review_resume" && !!job.payload?.["fixes_only"] }}
                        batch={job.batch} />;
}
