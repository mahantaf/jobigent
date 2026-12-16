// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Posting; docs/console/workspace.md). The
// Posting tab (the plan's §4.3): the verdict, the fit, the reason, what the role actually is, the flags in words, where
// it is, the job page, and the posting's stored text in the serif face, quoted from the document.

import { Link } from "react-router";
import { Fit, Pill, type Tone } from "../../kit/Marks";
import { unescaped } from "../../kit/plain";
import type { Read } from "./model";

const VERDICTS: Record<string, [string, Tone]> = {
  apply: ["Apply", "go"], consider: ["Consider", "wait"], skip: ["Skip", "stop"], blocked: ["Blocked", "stop"],
};
const PASTED = "pasted:";

/** The posting's own site; none for a pasted posting. */
export function jobPage(url: string): string | null {
  return !url.startsWith(PASTED) && /^https?:\/\//i.test(url) ? url : null;
}

export function PostingTab({ read }: { readonly read: Read }) {
  const p = read.posting;
  const verdict = p.verdict !== null ? VERDICTS[p.verdict] : undefined;
  const site = jobPage(p.url);
  const places = p.locations.length ? p.locations : p.location ? [p.location] : [];
  return (
    <div className="ws-tab-body" data-tab-body="posting">
      <div className="ws-row">
        {verdict ? <Pill tone={verdict[1]}>{verdict[0]}</Pill> : <Pill>Not read yet</Pill>}
        <Fit value={p.fit} />
        {site !== null ? <a href={site} target="_blank" rel="noopener noreferrer" className="xs">The job page</a> : null}
      </div>
      {p.reason ? <p data-reason="">{p.reason}</p> : null}
      {p.rationale && p.rationale !== p.reason ? <p className="soft" data-rationale="">{p.rationale}</p> : null}
      {p.role ? (
        <div className="ws-block">
          <h2 className="h-block">What the role actually is</h2>
          <p data-role="">{p.role}</p>
        </div>
      ) : null}
      {p.flags_said.length ? (
        <div className="ws-block">
          <h2 className="h-block">Flags</h2>
          <ul className="ws-flags" data-flags="">{p.flags_said.map((f) => <li key={f}><Pill>{f}</Pill></li>)}</ul>
        </div>
      ) : null}
      {places.length ? (
        <div className="ws-block">
          <h2 className="h-block">Where</h2>
          <p data-where="">{places.join("; ")}</p>
        </div>
      ) : null}
      <div className="ws-block">
        <h2 className="h-block">The posting, as stored</h2>
        {p.jd_text ? <div className="ws-jd quote" data-jd="" tabIndex={0} role="region" aria-label="The posting's text">{unescaped(p.jd_text)}</div>
          : <p className="soft">This posting has no stored text.</p>}
      </div>
      <p className="xs"><Link to={`/postings/${p.id}`}>Open the posting</Link></p>
    </div>
  );
}
