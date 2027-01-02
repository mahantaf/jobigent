// Implements docs/architecture.md §6 (Proof, the new interface: Tonight and Add; docs/console/tonight.md; issue 1678): a
// posting the user added that a rule or triage skipped has Tailor anyway and Skip, a blocked one Skip alone, and an add's toast
// ends with the rule and the queue. Recorded fixtures, no network.

import { describe, expect, it } from "vitest";
import { addedWords, readReply } from "../src/add/rules";
import { type Row, type TonightRead, rowView } from "../src/pages/tonight/model";
import { skippable, stepOf } from "../src/pages/tonight/rows";
import full from "../sample/tonight.json";

const base = (full as unknown as TonightRead).to_tailor[0]!;
const own = (more: Partial<Row>): Row => ({ ...base, added_by: "you", state: "rejected", triage_score: null, archived_at: null,
                                            copy_of: null, knockout: null, pending_job: null, tailor_job_id: null,
                                            tailor_job_state: null, ...more }) as Row;

describe("his own posting a rule skipped", () => {
  it("offers Tailor anyway, asked first, and Skip", () => {
    const row = own({ triage_verdict: "skip" });
    const view = rowView(row);
    expect([view.button, stepOf(row, view), skippable(view, row)]).toEqual(["Tailor anyway", { does: "anyway" }, true]);
  });

  it("offers a blocked one Skip and no tailor", () => {
    const row = own({ triage_verdict: "blocked" });
    const view = rowView(row);
    expect([view.button, view.next, skippable(view, row)]).toEqual([null, null, true]);
  });

  it("ends an add's toast with the rule and the queue", () => {
    const said = "It is in the queue.";
    const words = (reply: object) => addedWords(readReply({ job_id: null, posting_id: 1, created: true, when: null, ...reply }), "now", null);
    expect(words({ blocked: "why", skip_said: said })).toBe(`Added the posting, blocked: why. ${said}`);
    expect(words({ blocked: "why" })).toBe("Added the posting, blocked: why");
    expect(words({ skip_said: `A rule skips it: x. ${said}` })).toMatch(/run\. A rule skips it: x\. It is in the queue\.$/);
  });
});
