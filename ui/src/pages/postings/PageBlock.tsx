// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; docs/console/postings.md,
// The page). One side panel everywhere (issue 998, Robin, Dec 6, items 14 and 18: "Side panels should be almost
// identical with the one in the tonights page"): a posting with a page shows, in its drawer wherever it opens, what
// its page can do and what its review said. Its next step, the workspace header's one button in the same words
// (model.ts's headOf): Review and Tailor again ask first through the Ask, Record as sent sends its route, and a tab's
// step (Revise, Compare the pages, Fill the form, Submit) opens that tab of the workspace, whose Back returns to the
// page the drawer was over; then Record as sent on an unsent page whose step is another; then the review's comments
// (workspace/ReviewComments.tsx), or on a page with none Review and its price (issue 2019). It reads GET /api/applications/{id} once as the drawer opens and after an action,
// never on a timer.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { toast } from "../../kit/Toast";
import { NotReviewed } from "../tonight/NotReviewed";
import { REVIEW_LINE, REVIEW_QUEUED, reviewTitle } from "../tonight/rows";
import { SentOnDialog } from "../tonight/SentOn";
import { type AnyTab, type HeadButton, type Read, addressOf, headOf } from "../workspace/model";
import { stateOf } from "../workspace/review";
import { ReviewComments } from "../workspace/ReviewComments";
import { TailorAsk } from "../workspace/TailorAsk";

/** What one of the page's buttons does in the drawer: a workspace tab, a question, or Record as sent. */
export type PageDoes = { readonly to: AnyTab } | { readonly ask: "review" | "tailor" } | { readonly record: true };

export interface PageButton {
  readonly label: string;
  readonly kind: "filled" | "outlined";
  readonly does: PageDoes;
}

/** The page's buttons in the drawer, from its next step as the workspace's header words it: a tab's step opens its
 * tab, a question asks, a step that waits on the workspace itself (did it go through) opens the Form tab, and one
 * that only moves on (next, back) or runs (filling, working) gives none; then Record as sent on an unsent page whose
 * step is another. */
export function pageButtons(read: Pick<Read, "next_step" | "next_step_said" | "next" | "has_page" | "submitted_at">): PageButton[] {
  const out: PageButton[] = [];
  for (const b of headOf(read) as HeadButton[]) {
    if (b.disabled) continue;
    const d = b.does;
    const does: PageDoes | null = d.does === "tab" ? { to: d.tab } : d.does === "ask" ? { ask: d.action }
      : d.does === "record" ? { record: true } : d.does === "went" ? { to: "form" } : null;
    if (does !== null) out.push({ label: b.label, kind: b.kind, does });
  }
  if (read.has_page && read.submitted_at === null && read.next_step !== "record") {
    out.push({ label: "Record as sent", kind: "outlined", does: { record: true } });
  }
  return out;
}

export function PageBlock({ applicationId, from }: { readonly applicationId: number; readonly from: string }) {
  const read = useQuery(queryOptions("application", { applicationId }));
  useQuery(queryOptions("estimates"));   // the price beside Review on a page with none, out with the read (issue 2019)
  const navigate = useNavigate();
  const [asking, setAsking] = useState<"review" | "tailor" | null>(null);
  const [open, setOpen] = useState(false);
  const [sentOn, askSentOn] = useState(false);            // Record as sent asks the day (issue 932)
  const r = read.data;
  if (r === undefined) {
    return (
      <section className="pd-block" data-part="page">
        <h3 className="pd-h">The page</h3>
        {read.error ? <p className="pd-line soft" data-page-failed="">The page couldn't be read. Reload to try again.</p>
          : <p className="pd-line soft" role="status">Loading the page.</p>}
      </section>
    );
  }
  const record = () => askSentOn(true);
  const click = (b: PageButton) => {
    const d = b.does;
    if ("to" in d) navigate(addressOf(r.id, d.to), { state: { from } });
    else if ("ask" in d) {
      setAsking(d.ask);
      setOpen(true);
    } else void record();
  };
  const buttons = pageButtons(r);
  return (
    <section className="pd-block" data-part="page">
      <h3 className="pd-h">The page</h3>
      {buttons.length ? (
        <div className="pd-page-acts" data-page-actions="">
          {buttons.map((b) => (
            <Button key={b.label} kind={b.kind === "filled" ? "tonal" : "outlined"} size="sm" onClick={() => click(b)}
                    data-page-act={b.label}>{b.label}</Button>
          ))}
        </div>
      ) : null}
      <p className="pd-h4">The review's comments</p>
      <ReviewComments read={r} />
      {stateOf(r).state === "none" && r.submitted_at === null && r.next_step !== "review_new"
        ? <NotReviewed posting={r.posting_id} company={r.company} said={false} /> : null}
      {asking === "review" ? (
        <Ask open={open} onClose={() => setOpen(false)} action="review" body={{ posting_id: r.posting_id }}
             title={reviewTitle(r)} go="Review" lines={[REVIEW_LINE]} onDone={() => toast(REVIEW_QUEUED)} data-k="ask" />
      ) : null}
      {asking === "tailor" ? <TailorAsk read={r} open={open} onClose={() => setOpen(false)} /> : null}
      <SentOnDialog open={sentOn} onClose={() => askSentOn(false)} application={r.id} company={r.company} />
    </section>
  );
}
