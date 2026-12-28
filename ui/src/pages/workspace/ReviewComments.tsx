// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; docs/console/workspace.md, The
// review's comments). The review's comments in short, for a panel or a dialog away from the workspace (issue 998,
// Robin, Dec 6, items 14 and 24): the score and the verdict with what it means, the flags the review raised, the top
// fixes with where each goes and why, and the gaps; with no review, "Not reviewed" and its line. Every word is
// the API's or review.ts's, the same the Review tab draws; the Review tab keeps all of it, the requirements and the
// highlight included.

import { Pill, Tag } from "../../kit/Marks";
import { unescaped } from "../../kit/plain";
import { NOT_REVIEWED } from "../tonight/NotReviewed";
import type { Read } from "./model";
import "./comments.css";
import { NOT_REVIEWED_LINE, cardOf, gapsOf, pageScore, topFixes, verdictOf } from "./review";

/** What the drawer and Tonight's dialog say of a page with no review. */
export const NO_COMMENTS = `${NOT_REVIEWED}. ${NOT_REVIEWED_LINE}`;

/** `level`, its headings' level: 4 under a drawer's block, 3 in a dialog whose title is the h2. */
export function ReviewComments({ read, level = 4 }: { readonly read: Read; readonly level?: 3 | 4 }) {
  const H = level === 3 ? "h3" : "h4";
  const review = read.review;
  if (review === null) return <p className="soft rc-none" data-comments="none">{NO_COMMENTS}</p>;
  const card = cardOf(review);
  const score = card?.score ?? review.score ?? null;
  const verdict = verdictOf(card?.verdict ?? review.verdict ?? null);
  const fixes = card !== null ? topFixes(card, read).top : [];
  const gaps = card !== null ? gapsOf(card, read) : [];
  return (
    <div className="rc" data-comments="">
      <div className="rc-head">
        {score !== null ? <span className="rc-score" data-comment-score="">{pageScore(score)}</span> : null}
        {verdict ? <Pill tone={verdict.tone}>{verdict.said}</Pill> : null}
      </div>
      {verdict ? <p className="rc-line" data-comment-means="">{verdict.means}</p> : null}
      {review.flags_said.length ? (
        <div className="rc-flags" data-comment-flags="">
          {review.flags_said.map((f) => <Tag key={f}>{unescaped(f)}</Tag>)}
        </div>
      ) : null}
      {fixes.length ? (
        <div data-comment-fixes="">
          <H className="rc-h">Top fixes</H>
          <ol className="rc-list">
            {fixes.map((f, i) => (
              <li key={i} data-comment-fix={i}>
                <b>{f.do}</b>{f.where ? <span className="soft">{` ${f.where}`}</span> : null}
                {f.bullet ? <span className="rc-sub quote">{f.bullet}</span> : null}
                {f.why ? <span className="rc-sub soft">{f.why}</span> : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {gaps.length ? (
        <div data-comment-gaps="">
          <H className="rc-h">Gaps</H>
          <ul className="rc-list">{gaps.map((g, i) => <li key={i}>{g}</li>)}</ul>
        </div>
      ) : null}
    </div>
  );
}
