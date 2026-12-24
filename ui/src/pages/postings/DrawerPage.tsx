// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; docs/console/postings.md
// and tonight.md). The posting drawer's two blocks for a posting with a page (issue 1092, Robin's review of Dec 6, items
// 9 and 11), wherever the drawer opens: **Your CV**, the page tailored for the posting with its review in plain words,
// opened as a PDF in a new tab or downloaded; and **Form questions**, the form's questions and their drafts read from
// the workspace's own read, GET /api/applications/{id} (its `form`, no timer: on open, on focus and after an action),
// each question with its draft or his edit, "Not drafted yet." for none, the questions left to him under Yours to do,
// and the Form tab one click away. A row's Questions opens the drawer at this block, scrolled to and focused.

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { queryOptions } from "../../api/queries";
import type { Read } from "../workspace/model";
import { NOT_DRAFTED, YOURS_TO_DO, asked, drafts, headLine } from "../workspace/form";
import { CV_HOVER, DOWNLOAD_CV, cvHref, pageReviewWords } from "./links";

export const CV_TITLE = "Your CV";
export const CV_LINE = "The page tailored for this posting.";
export const OPEN_CV = "Open the CV";
export const FORM_TITLE = "Form questions";
export const FORM_LOADING = "Reading the form questions.";
export const FORM_FAILED = "The form questions couldn't be read. Reload to try again.";
export const OPEN_FORM = "Open the Form tab";

/** Your CV: the page, its review, Open the CV and Download the CV. */
export function CvBlock({ applicationId, score, verdict }: { readonly applicationId: number; readonly score: number | null;
                                                            readonly verdict: string | null }) {
  const review = pageReviewWords(score, verdict);
  return (
    <section className="pd-block" data-part="cv">
      <h3 className="pd-h">{CV_TITLE}</h3>
      <p className="pd-line">{CV_LINE}{review ? <span className="soft">{` Its review: ${review}.`}</span> : null}</p>
      <div className="pd-cv-acts">
        <a className="btn outlined sm" href={cvHref(applicationId)} target="_blank" rel="noopener noreferrer"
           title={CV_HOVER} data-cv-open="">{OPEN_CV}</a>
        <a className="btn outlined sm" href={cvHref(applicationId)} download="" data-cv-download="">{DOWNLOAD_CV}</a>
      </div>
    </section>
  );
}

/** The text a drafted question shows: his edit when he made one, else the draft, else null. */
function answerOf(q: { text?: string | null; edit?: { text?: string | null } | null }): string | null {
  return q.edit?.text ?? q.text ?? null;
}

/** Form questions: what the form asks and what is drafted, read-only; the Form tab edits them. `focus` is the press of a
 * row's Questions that asked for it, its address's own key, or null: each press comes here once, the drawer already open
 * or not (issue 1611). */
export function FormQuestions({ applicationId, from, focus }: { readonly applicationId: number; readonly from: string;
                                                               readonly focus: string | null }) {
  const read = useQuery(queryOptions("application", { applicationId }));
  const box = useRef<HTMLElement>(null);
  const done = useRef<string | null>(null);
  const data: Read | undefined = read.data;
  useEffect(() => {                                       // a row's Questions: here once a press, after the drawer's own focus
    if (focus === null || done.current === focus || (data === undefined && read.error === null)) return undefined;
    done.current = focus;
    const timer = window.setTimeout(() => {
      const el = box.current;
      if (el === null) return;
      el.scrollIntoView({ block: "start" });
      el.querySelector<HTMLElement>("h3")?.focus({ preventScroll: true });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [focus, data, read.error]);
  let body;
  if (data === undefined) {
    body = read.error ? <p className="pd-line soft" data-form-failed="">{FORM_FAILED}</p>
      : <p className="pd-line soft" role="status">{FORM_LOADING}</p>;
  } else {
    const written = drafts(data);
    const mine = [...asked(data.form.flags), ...asked(data.form.yours)];
    body = (
      <>
        <p className="pd-line soft" data-form-line="">{headLine(data.form)}</p>
        {written.length ? (
          <ol className="pd-qs" data-form-drafted="">
            {written.map((q) => {
              const answer = answerOf(q);
              return (
                <li key={q.name} data-question="">
                  <span className="pd-q">{q.label}{q.required ? <span className="pd-sub-in">{" · required"}</span> : null}</span>
                  {answer ? <span className="pd-a quote">{answer}</span>
                    : <span className="pd-sub">{q.state === "manual" ? YOURS_TO_DO : NOT_DRAFTED}</span>}
                </li>
              );
            })}
          </ol>
        ) : null}
        {mine.length ? (
          <div data-form-yours="">
            <p className="pd-line"><b>{YOURS_TO_DO}</b></p>
            <ul className="pd-list">
              {mine.map((q, i) => <li key={`${q.label}-${i}`}>{q.label}{q.required ? " · required" : ""}</li>)}
            </ul>
          </div>
        ) : null}
        <p className="pd-line">
          <Link to={`/page/${applicationId}/form`} state={{ from }} data-open-form="">{OPEN_FORM}</Link>
        </p>
      </>
    );
  }
  return (
    <section ref={box} className="pd-block" data-part="form" aria-labelledby={`pd-form-${applicationId}`}>
      <h3 className="pd-h" id={`pd-form-${applicationId}`} tabIndex={-1}>{FORM_TITLE}</h3>
      {body}
    </section>
  );
}
