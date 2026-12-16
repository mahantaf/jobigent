// Implements docs/architecture.md §6 (Proof, the new interface: Postings and Tonight's rows; docs/console/postings.md,
// docs/console/tonight.md). A row's links as buttons, on Postings and on Tonight alike: Job page (issue 1091,
// JobPage.tsx), the posting's own site in a new tab, never for a pasted posting; and, on a posting with a page (issue
// 1092, Robin's review of Dec 6, items 9 and 11), CV, the page tailored for the posting as a PDF in a new tab, and
// Questions, the posting's drawer opened at its Form questions block. Each is a link, so a click on it never opens the
// row.

import { Link } from "react-router";
import { JobPageButton, jobPageOf } from "./JobPage";
import { CV, CV_HOVER, FORM_PART, QUESTIONS, QUESTIONS_HOVER, cvHref } from "./links";
import "../../kit/kit.css";
import "./links.css";

export interface RowLinksProps {
  readonly url: string;
  /** The posting's newest application with a page, or null with none. */
  readonly applicationId: number | null;
  /** Where the posting's drawer opens, and the state it carries; Questions adds the Form part to it. */
  readonly drawer: { readonly pathname: string; readonly search?: string; readonly state: object };
  /** Its accessible names say whose links they are. */
  readonly name: string;
}

export function RowLinks({ url, applicationId, drawer, name }: RowLinksProps) {
  if (jobPageOf(url) === null && applicationId === null) return null;
  return (
    <span className="row-links" data-row-links="">
      <JobPageButton url={url} name={name} />
      {applicationId !== null ? (
        <>
          <a className="btn outlined sm row-link" href={cvHref(applicationId)} target="_blank" rel="noopener noreferrer"
             title={CV_HOVER} aria-label={name ? `${CV}: ${name}` : CV} data-link="cv">
            <span className="btn-label">{CV}</span>
          </a>
          <Link className="btn outlined sm row-link" to={{ pathname: drawer.pathname, search: drawer.search ?? "" }}
                state={{ ...drawer.state, part: FORM_PART }} title={QUESTIONS_HOVER}
                aria-label={name ? `${QUESTIONS}: ${name}` : QUESTIONS} data-link="questions">
            <span className="btn-label">{QUESTIONS}</span>
          </Link>
        </>
      ) : null}
    </span>
  );
}
