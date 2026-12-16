// Implements docs/architecture.md §6 (Proof, the new interface: Postings and Tonight's rows; docs/console/postings.md,
// docs/console/tonight.md). The row's Job page (issue 1091, Robin's review of Dec 6, item 3: "I want the job page to
// appear as a button in a posting row instead of in the … button"): the posting on its own site in a new tab, the kit's
// small outlined button on a link, on Postings and Tonight alike; none for a pasted posting, which has no site. It is
// a link, so a click on it never opens the row.

import "./jobpage.css";

/** A pasted posting's url starts so: it has no job page. */
const PASTED = "pasted:";

export const JOB_PAGE = "Job page";
export const JOB_PAGE_HOVER = "The posting on its own site, in a new tab";

/** The posting's own site, or null for a pasted posting or anything that isn't a web link. */
export function jobPageOf(url: string | null | undefined): string | null {
  return url && !url.startsWith(PASTED) && /^https?:\/\//i.test(url) ? url : null;
}

/** The button, or nothing when the posting has no site; `name` says whose it is to a screen reader. */
export function JobPageButton({ url, name }: { readonly url: string | null | undefined; readonly name: string }) {
  const site = jobPageOf(url);
  if (site === null) return null;
  return (
    <a className="btn outlined sm row-job-page" href={site} target="_blank" rel="noopener noreferrer"
       title={JOB_PAGE_HOVER} aria-label={name ? `${JOB_PAGE}: ${name}` : JOB_PAGE} data-link="job-page">
      <span className="btn-label">{JOB_PAGE}</span>
    </a>
  );
}
