// Implements docs/architecture.md §6 (Proof, the new interface: Activity; docs/console/activity.md). Nightly: Tonight's
// run (NightlyRun.tsx, E1's switch) with its two times and its budget as fields, and its three forms of what tonight
// still takes; while a night runs, its real bar, "Round 2 of 3 batches. 41 of about 150 postings read. $2.74 of $10.00
// spent.", the bar being postings read out of those the budget can reach, with no promise of time; and Last night,
// every line §17.2 keeps; and each company's night's day in words, its triages, what waits and what was archived as
// full (issue 1028).

import { Bar, nightProgress } from "../../kit/Progress";
import { NightlyRun } from "../tonight/NightlyRun";
import type { Nightly } from "../tonight/model";
import { type Night, type NightCompany, lastNight } from "./model";

/** Whether tonight's run is on now: the API sends its progress only then (issue 457). */
export function running(n: Nightly): boolean {
  const t = n.tonight;
  return typeof t.read === "number" || typeof t.round === "number" || typeof t.spent === "number";
}

export function NightBar({ nightly }: { readonly nightly: Nightly }) {
  const p = nightProgress(nightly.tonight);
  return (
    <div className="ac-night-run" data-night-run="">
      <h3>Running now</h3>
      <p data-night-words="">{p.words}</p>
      <Bar label={p.label} amount={p.amount} words={p.words} />
      <p className="ac-note">The bar is postings read out of those the budget can reach. A round's length isn't known
        ahead, so no time is promised.</p>
    </div>
  );
}

/** Each company's night's day, as the API words it (issue 1028): nothing when no company was triaged or archived. */
export function CompaniesBlock({ companies }: { readonly companies: readonly NightCompany[] }) {
  if (!companies.length) return null;
  return (
    <div className="ac-companies" data-section="night-companies">
      <h4>By company</h4>
      <ul className="ac-parked">
        {companies.map((c) => <li key={c.company_id} data-company={c.company_id}>{c.said}</li>)}
      </ul>
    </div>
  );
}

export function LastNightBlock({ night, now, companies = [] }: {
  readonly night: Night; readonly now: Date; readonly companies?: readonly NightCompany[];
}) {
  const n = lastNight(night, now);
  return (
    <div className="ac-last-night" data-section="last-night">
      <h3>{n.heading}</h3>
      <p data-night-line="">{n.line}</p>
      {n.rounds ? <p className="ac-note" data-rounds="">{n.rounds}</p> : null}
      {n.parked.length ? (
        <ul className="ac-parked">
          {n.parked.map((j) => (
            <li key={j.key} data-parked={j.key}>
              {j.priority ? <span className="tag prio">{`Priority ${j.priority}`}</span> : null}
              {j.line}
            </li>
          ))}
        </ul>
      ) : null}
      {n.unreached ? <p className="ac-note" data-unreached="">{n.unreached}</p> : null}
      {n.waiting ? <p className="ac-note" data-waiting="">{n.waiting}</p> : null}
      <CompaniesBlock companies={companies} />
    </div>
  );
}

export interface NightlyPanelProps {
  /** GET /api/nightly, or null while it is out or failed (`failed` says so). */
  readonly nightly: Nightly | null;
  readonly failed: string | null;
  readonly night: Night;
  readonly now: Date;
  /** Activity's `night_companies` (issue 1028). */
  readonly companies?: readonly NightCompany[];
}

export function NightlyPanel({ nightly, failed, night, now, companies = [] }: NightlyPanelProps) {
  return (
    <section className="tn-panel ac-panel" aria-labelledby="ac-h-nightly" data-section="nightly">
      <div className="tn-panel-hd"><h2 id="ac-h-nightly">Nightly</h2></div>
      <div className="tn-panel-bd">
        {nightly ? (
          <>
            <NightlyRun nightly={nightly} hours />
            <p className="ac-note">These hours are the server's own clock.</p>
            {running(nightly) ? <NightBar nightly={nightly} /> : null}
          </>
        ) : failed ? (
          <p role="alert" data-failed="nightly">{`Nightly: ${failed}`}</p>
        ) : (
          <p className="ac-note" aria-busy="true">Nightly: loading.</p>
        )}
        <LastNightBlock night={night} now={now} companies={companies} />
      </div>
    </section>
  );
}
