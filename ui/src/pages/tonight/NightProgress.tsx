// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Tonight's run; docs/console/tonight.md; issue
// 1503). The night's progress while its run is on, from GET /api/nightly's `tonight` (§5, Progress): the kit's bar with
// its round, the postings read and the dollars spent; the batch requests read and still to read with what is reserved
// for them; and the jobs put off, until when and why, a line a reason. Activity draws the lines under its own bar.

import { Bar, nightProgress } from "../../kit/Progress";
import { type Nightly, deferredLines, requestsLine } from "./model";

export function NightDetail({ nightly }: { readonly nightly: Nightly }) {
  const requests = requestsLine(nightly.tonight);
  return (
    <>
      {requests === null ? null : <p className="soft" data-night-requests="">{requests}</p>}
      {deferredLines(nightly.tonight).map((line) => <p key={line} className="soft" data-night-deferred="">{line}</p>)}
    </>
  );
}

export function NightProgress({ nightly }: { readonly nightly: Nightly }) {
  const p = nightProgress(nightly.tonight);
  return (
    <div className="tn-night" data-night-run="">
      <p data-night-words="">{p.words}</p>
      <Bar label={p.label} amount={p.amount} words={p.words} />
      <NightDetail nightly={nightly} />
    </div>
  );
}
