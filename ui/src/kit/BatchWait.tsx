// Implements docs/architecture.md §6 (Proof, the new interface: The kit, A job waiting for its batch; docs/console/kit.md;
// issue 2079). A job waiting for a batch at half price (§2.1, Batches, day and night), wherever a page shows it: "In a
// batch at half price, sent 3 minutes ago.", counted from when its request was stored, or that it waits for the next
// one; the API's whole sentence on hover; and Now, which asks through the Ask with its kind's full price, sends POST
// /api/jobs/{job_id}/now and toasts the reply's words, and stays open when the line goes (AskHost, issue 2420). Once he pressed it there is no Now, and the line is the API's.
// `BatchWaitLine` draws a job already read. `RowBatchWait` draws a listed posting's from its row, whose `pending_job` holds
// the same `batch`, so a list asks nothing for its rows, and its own read is asked again while one waits (`readAgainMs`,
// issue 2420); `BatchWait` reads GET /api/jobs/{job_id}, for the workspace alone.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import type { components } from "../api/schema";
import { queryOptions } from "../api/queries";
import { openAsk } from "./AskHost";
import { Button } from "./Button";
import type { PaidKind } from "./paid";
import { parseTime } from "./time";
import { toast } from "./Toast";
import "./batchwait.css";

type Schemas = components["schemas"];
export type BatchState = Schemas["BatchWait"];
export type WaitingJob = Pick<Schemas["Job"], "id" | "kind" | "state" | "kind_said" | "kind_title_said" | "posting" | "batch">;

/** How often a waiting job is read again: sooner while no batch holds its request yet. */
const UNSENT_MS = 30_000, SENT_MS = 60_000;

/** When a read that shows waiting jobs is asked again, by what each waits for: false while none waits. */
export function readAgainMs(batches: readonly (BatchState | null | undefined)[]): number | false {
  const waits = batches.filter((b) => b);
  if (!waits.length) return false;
  return waits.every((b) => b!.sent) ? SENT_MS : UNSENT_MS;
}

/** "just now", "1 minute ago", "2 hours ago", "3 days ago"; null when the time can't be read. */
export function agoWords(at: string, now: Date): string | null {
  const when = parseTime(at);
  if (when === null) return null;
  const minutes = Math.floor((now.getTime() - when.getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} ${minutes === 1 ? "minute" : "minutes"} ago`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} ${hours === 1 ? "hour" : "hours"} ago` : `${Math.floor(hours / 24)} days ago`;
}

/** The line of a waiting job. */
export function batchWords(batch: BatchState, now: Date): string {
  if (!batch.can_go) return batch.said;
  if (!batch.sent) return "Waiting for the next batch, at half price.";
  const ago = agoWords(batch.since, now);
  return `In a batch at half price${ago === null ? "" : `, sent ${ago}`}.`;
}

export function BatchWaitLine({ job, batch }: { readonly job: WaitingJob; readonly batch: BatchState }) {
  const [now, setNow] = useState(() => new Date());
  const client = useQueryClient();
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), UNSENT_MS);
    return () => window.clearInterval(timer);
  }, []);
  const what = `the ${job.kind_said ?? "job"}${job.posting?.company ? ` for ${job.posting.company}` : ""}`;
  const ask = () => openAsk({
    action: "now", kind: job.kind as PaidKind, values: { job_id: job.id }, title: `Go on with ${what} now?`,
    lines: [batch.said], go: "Now", "data-k": "ask-now",
    onDone: (reply) => {
      toast((reply as Schemas["JobNow"]).said);
      void client.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  return (
    <div className="batch-wait" data-batch-wait={job.id}>
      <span title={batch.said}>{batchWords(batch, now)}</span>
      {batch.can_go ? (
        <Button kind="outlined" paid size="sm" onClick={ask} aria-label={`Now: ${what}`} data-batch-now="">Now</Button>
      ) : null}
    </div>
  );
}

/** A listed posting's job waiting for a batch, from its row; `fallback`, what the row says of it already, for one that
 * waits for none. */
export function RowBatchWait({ row, fallback = null }: {
  readonly row: { readonly company: string | null; readonly title: string | null; readonly id: number;
                  readonly pending_job: Schemas["PendingJob"] | null };
  readonly fallback?: ReactNode;
}) {
  const job = row.pending_job;
  if (job === null || job.state !== "waiting" || !job.batch) return <>{fallback}</>;
  return <BatchWaitLine job={{ ...job, posting: { id: row.id, title: row.title, company: row.company } }} batch={job.batch} />;
}

/** One waiting job by its id; `fallback`, what the page says of it already, until it is read and once it waits no more. */
export function BatchWait({ jobId, fallback = null }: { readonly jobId: number; readonly fallback?: ReactNode }) {
  const read = useQuery({ ...queryOptions("job", { jobId }), refetchIntervalInBackground: false,
                          refetchInterval: (query) => readAgainMs([query.state.data?.batch]) || UNSENT_MS });
  const job = read.data;
  if (job === undefined || job.state !== "waiting" || !job.batch) return <>{fallback}</>;
  return <BatchWaitLine job={job} batch={job.batch} />;
}
