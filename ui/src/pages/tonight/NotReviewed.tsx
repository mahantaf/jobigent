// Implements docs/architecture.md §6 (Proof, the new interface: Tonight and The workspace; docs/console/tonight.md; issue
// 2019, Robin, Dec 28: "review only when I ask"). A page lands with no review and is ready, since it passed every check.
// Where its score would stand it says "Not reviewed", with Review and its price beside it: a Tonight row, the
// workspace's Review tab, the posting's drawer and its row on Postings (issue 2066). Review asks first through the Ask, as every paid action does.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { quoteOf } from "../../kit/paid";
import { toast } from "../../kit/Toast";
import { REVIEW_LINE, REVIEW_QUEUED, reviewTitle } from "./rows";
import "./notreviewed.css";

export const NOT_REVIEWED = "Not reviewed";

/** Review and its price, from GET /api/estimates; no price while none is known. `said` puts "Not reviewed" before them. */
export function NotReviewed({ posting, company, said = true }: {
  readonly posting: number; readonly company: string | null; readonly said?: boolean;
}) {
  const estimates = useQuery({ ...queryOptions("estimates"), refetchOnMount: false });   // the page's own read; the Ask reads it again
  const [open, setOpen] = useState(false);
  const price = quoteOf(estimates.data?.review_resume).figure;
  return (
    <div className="nr" data-not-reviewed="">
      {said ? <span>{NOT_REVIEWED}</span> : null}
      <Button kind="outlined" paid size="sm" onClick={() => setOpen(true)} data-review-ask="">Review</Button>
      {price !== "" ? <span className="soft xs" data-review-price="">{price}</span> : null}
      <Ask open={open} onClose={() => setOpen(false)} action="review" body={{ posting_id: posting }}
           title={reviewTitle({ company })} go="Review" lines={[REVIEW_LINE]} onDone={() => toast(REVIEW_QUEUED)} data-k="ask" />
    </div>
  );
}
