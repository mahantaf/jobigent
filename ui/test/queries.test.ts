// Implements docs/architecture.md §6 (Proof, the new interface: The contract): the queries' table, as the plan gives it.

import { describe, expect, it } from "vitest";
import { QUERIES } from "../src/api/queries";

describe("the queries", () => {
  it("are one per route the frame, Tonight, Activity, Insights, the workspace, Applications, Postings, You and Settings read, each under /api/", () => {
    expect(Object.values(QUERIES).map((q) => q.path).sort()).toEqual([
      "/api/activity", "/api/alarms", "/api/answers", "/api/applications/page",
      "/api/applications/{application_id}", "/api/applications/{application_id}/cost",
      "/api/applications/{application_id}/fixes", "/api/applications/{application_id}/live", "/api/costs",
      "/api/estimates", "/api/funnel", "/api/gate-1", "/api/jobs/{job_id}", "/api/meta", "/api/nightly", "/api/nightly",
      "/api/notifications", "/api/notifications/{notification_id}", "/api/postings",
      "/api/postings/{posting_id}", "/api/postings/{posting_id}/cost", "/api/search", "/api/settings",
      "/api/stats/daily", "/api/stats/kinds", "/api/tonight", "/api/you/facts", "/api/you/profile"]);
    // the bell's, its menu's and the Notifications page's one read, issue 477; the workspace's two, issue 468; Insights'
    // two, 484; Applications', 480; Postings', 478, and its own read of /api/nightly under a key of its own, 798; You's
    // three, 485; the drawer's two and Stopped by rules', 479; Settings', 483; Search's, 999
    for (const q of Object.values(QUERIES)) expect(q.path.startsWith("/api/")).toBe(true);
    expect(new Set(Object.values(QUERIES).map((q) => q.key.join("/"))).size).toBe(Object.keys(QUERIES).length);
  });

  it("say waitForLast on every timer the query client runs, since it always skips a tick while an ask is out", () => {
    const timed = Object.values(QUERIES).filter((q) => q.everyMs !== null);
    // GET /api/meta is version.ts's own interval, which doesn't wait: the one timed entry that asks nothing on open
    expect(timed.filter((q) => !q.onOpen)).toEqual([QUERIES.meta]);
    expect(timed.filter((q) => q.onOpen && !q.waitForLast)).toEqual([]);
    expect(QUERIES.meta.waitForLast).toBe(false);
  });

  it("refresh as the plan's table says", () => {
    expect(QUERIES.activity).toMatchObject({ everyMs: 5_000, while: "activity", whileVisible: true, waitForLast: true,
                                             onFocus: "always", afterAction: true });
    expect(QUERIES.fixes).toMatchObject({ everyMs: 3_000, while: "asking-fixes" });
    expect(QUERIES.live).toMatchObject({ everyMs: 500, while: "live-open" });
    expect(QUERIES.meta).toMatchObject({ everyMs: 60_000, onFocus: "always", onOpen: false });
    expect(QUERIES.tonight).toMatchObject({ everyMs: 5_000, while: "tonight", whileVisible: true, waitForLast: true,
                                            onFocus: "always", afterAction: true });
    expect("planned" in QUERIES.tonight).toBe(false);                 // served, connected by issue 487
    expect(QUERIES.nightly).toMatchObject({ everyMs: 5_000, while: "activity", whileVisible: true, waitForLast: true,
                                            onFocus: "always", afterAction: true });   // Activity's night bar (issue 482)
    expect(QUERIES.application).toMatchObject({ everyMs: 3_000, while: "running-or-filling", waitForLast: true,
                                                onOpen: true, onFocus: "always", afterAction: true });
    expect(QUERIES.notification).toMatchObject({ everyMs: 3_000, while: "item-working", whileVisible: true, waitForLast: true,
                                                 onOpen: true, onFocus: "always", afterAction: true });   // one opened (2075)
    expect("planned" in QUERIES.application || "planned" in QUERIES.job).toBe(false);   // connected by issue 489
    expect(Object.values(QUERIES).filter((q) => "planned" in q)).toEqual([]);     // nothing planned since issue 1611
    for (const q of [QUERIES.alarms, QUERIES.estimates, QUERIES.costs, QUERIES.cost, QUERIES.daily, QUERIES.job,
                     QUERIES.funnel, QUERIES.kinds,     // Insights' two (issue 484)
                     QUERIES.applications,              // Applications' (issue 480)
                     QUERIES.postings,                  // Postings' (issue 478)
                     QUERIES.posting, QUERIES.postingCost, QUERIES.gate1,   // the drawer and Stopped by rules (479)
                     QUERIES.profile, QUERIES.answers,
                     QUERIES.facts]) {                  // You's three (issue 485)
      expect(q).toMatchObject({ everyMs: null, onOpen: true, onFocus: "stale", staleMs: 30_000, afterAction: true });
    }
  });
});
