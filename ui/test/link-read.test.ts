// Implements docs/architecture.md §6 (Proof, the new interface: Tonight and Postings; docs/console/tonight.md; issue
// 1706): a saved link whose page isn't read: its view on Tonight, its name, what its dialogs send and what they say, and
// which posting has the drawer's link control. Recorded fixtures, no network.

import { describe, expect, it } from "vitest";
import {
  ADD_LINK, CHANGE_LINK, type LinkState, NEED_TEXT, describedWords, descriptionBody, linkControl, readFailed, titleOf,
} from "../src/pages/postings/LinkRead";
import { NEED_NAMES } from "../src/add/rules";
import { notRead } from "../src/pages/postings/model";
import { type Row, type TonightRead, filledAt, isEmpty, rowView } from "../src/pages/tonight/model";
import full from "../sample/tonight.json";

const read = full as unknown as TonightRead;
const state = (s: "reading" | "failed"): LinkState => ({ state: s, said: "why", reason: null, field: null, job_id: 5,
                                                         link: "https://jobs.example.com/a/1/" });
const link = (s: "reading" | "failed", more: Partial<Row> = {}): Row => ({
  ...read.to_tailor[0]!, id: 9101, title: null, company: null, state: "discovered", triage_verdict: null, triage_score: null,
  awaits_triage: false, archived_at: null, resume_path: null, pending_job: null, link_read: state(s), ...more }) as Row;
const only = (row: Row): TonightRead => ({ ...read, needs: [], ready: [], almost: [], to_tailor: [], to_look: [], moving: [row] });

describe("a saved link whose page isn't read", () => {
  it("offers no step of a read posting's, and goes by its link until it has a title", () => {
    for (const s of ["reading", "failed"] as const) {
      expect(rowView(link(s))).toMatchObject({ at: 0, button: null, next: null, queued: null });
      expect(notRead({ ...link(s), triage_pending: null })).toBe(false);
    }
    expect(titleOf(link("failed"))).toBe("jobs.example.com/a/1");
    expect([titleOf(link("failed", { title: "AI Engineer" })), titleOf({ title: null })]).toEqual(["AI Engineer", null]);
  });

  it("makes a failed one's Retry the page's filled button when nothing else is to act on", () => {
    expect(filledAt(only(link("failed")))).toEqual({ at: "row", lane: "moving", id: 9101 });
    expect([isEmpty(only(link("failed"))), isEmpty(only(link("reading")))]).toEqual([false, true]);
    expect(filledAt({ ...read, moving: [link("failed")] })).not.toMatchObject({ lane: "moving" });
    expect(readFailed(link("failed", { archived_at: "2026-12-24T00:00:00Z" }))).toBe(false);
  });

  it("asks for the names it lacks and sends only those", () => {
    const none = { title: null, company: null };
    expect(descriptionBody(none, " ", "T", "C")).toBe(NEED_TEXT);
    expect(descriptionBody(none, "text", "T", "")).toBe(NEED_NAMES);
    expect(descriptionBody(none, " text ", "T", "C")).toEqual({ jd_text: "text", title: "T", company_name: "C" });
    expect(descriptionBody({ title: "T", company: "C" }, "text", "", "")).toEqual({ jd_text: "text" });
  });

  it("says what a saved description did", () => {
    expect(describedWords({ job_id: null, blocked: "hard stop: U.S. Person" })).toBe("Description saved, blocked: hard stop: U.S. Person");
    expect(describedWords({ job_id: 4, blocked: null })).toBe("Description saved. Its triage is queued.");
    expect(describedWords({ job_id: null, blocked: null })).toMatch(/^Description saved\. Not triaged yet/);
  });
});

describe("the drawer's link control", () => {
  it("is on every posting he added whose page is read, and on none of the poller's", () => {
    const p = { added_by: "you", archived_at: null, url: "pasted:ab12" };
    expect([linkControl(p), linkControl({ ...p, url: "https://x.test/1" })]).toEqual([ADD_LINK, CHANGE_LINK]);
    expect([linkControl({ ...p, added_by: "poller" }), linkControl({ ...p, archived_at: "2026-12-24T00:00:00Z" }),
            linkControl({ ...p, link_read: state("failed") })]).toEqual([null, null, null]);
  });
});
