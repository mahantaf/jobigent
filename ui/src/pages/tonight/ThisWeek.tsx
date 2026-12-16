// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, This week; docs/console/tonight.md). This
// week, one small panel in the side column (the plan's §4.1, version 3; decision 9): two charts 7 columns wide, dollars
// spent each day against the day's limit and applications sent each day, each with its 7 day total beside its title
// and each column's number on hover, focus or a tap, and a link to Insights. These are Tonight's only charts. Read from
// GET /api/stats/daily, on open, on focus when older than 30 s and after an action; a read that fails says so in the
// panel's place, never a fixture.

import { Link } from "react-router";
import { Chart } from "../../kit/charts";
import { type Daily, limitWords, sentSpec, spentSpec, totals } from "./thisweek-model";

/** Where the panel links: Insights, where the rest of the numbers are. */
export const INSIGHTS = "/insights/funnel";

/** Its read, `GET /api/stats/daily?days=14`, is the page's, taken with Tonight's so both go out at once (issue 670). */
export function ThisWeek({ daily }: { readonly daily: { readonly data: Daily | undefined; readonly error: Error | null } }) {
  const d = daily.data;
  return (
    <section className="tn-panel" aria-labelledby="tn-h-week" data-section="week">
      <div className="tn-panel-hd"><h3 id="tn-h-week">This week</h3></div>
      <div className="tn-panel-bd">
        {d ? (
          <>
            <div className="tn-week" data-week="spent">
              <p className="tn-week-hd"><span>Spent each day</span><b data-total="">{totals(d).spent}</b></p>
              <Chart spec={spentSpec(d)} />
              <p className="soft tn-week-note">{limitWords(d)}</p>
            </div>
            <div className="tn-week" data-week="sent">
              <p className="tn-week-hd"><span>Applications sent each day</span><b data-total="">{totals(d).sent}</b></p>
              <Chart spec={sentSpec(d)} />
            </div>
            <Link className="tn-link" to={INSIGHTS}>See more on Insights</Link>
          </>
        ) : daily.error ? (
          <p className="soft" role="alert" data-failed="week">{`This week: ${daily.error.message}`}</p>
        ) : (
          <div aria-busy="true" data-week-loading="">
            <span className="skel" style={{ width: "60%" }} />
            <span className="skel tn-week-skel" />
            <span className="skel tn-week-skel" />
          </div>
        )}
      </div>
    </section>
  );
}
