// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md; §5, POST /api/ingest; issue
// 1459): a Tonight add that started no triage says why, in the API's words, ahead of its other line, and never that a
// run will read it. The sentences are api.NOT_STARTED's.

import { afterEach, describe, expect, it } from "vitest";
import { addedWords, readReply, waitingLine } from "../src/add/rules";
import { type Page, button, click, fill, open } from "./harness";

const COPY = "A copy of posting 7, never triaged. Nothing was queued.";
const PAST = "It is tailored, past triage. Nothing was queued.";
const none = (reason: string, said: string) => ({ queued: 0, not_started: { reason, said } });

let p: Page | null = null;
afterEach(() => {
  p?.close();
  p = null;
  window.localStorage.clear();
});

describe("a Tonight add that starts no triage", () => {
  const words = (reply: object) => addedWords(readReply({ job_id: null, posting_id: 38, when: null, ...reply }), "tonight", "10:00 PM");

  it("says the API's reason, first, with what the add did do", () => {
    expect(words({ created: false, ...none("copy", COPY) })).toBe(COPY);
    expect(words({ created: false, ...none("past_triage", PAST) })).toBe(PAST);
    expect(words({ created: true, blocked: "U.S. Person", ...none("blocked", "A hard stop blocks it. Nothing was queued.") }))
      .toBe("A hard stop blocks it. Nothing was queued. Added the posting, blocked: U.S. Person");
    expect(words({ created: false, unarchived: true, ...none("copy", COPY) })).toBe(`${COPY} Brought back from the archive.`);
    expect(words({ created: false, not_started: null })).toBe("Already in your postings.");   // the other lines as before
  });

  it("says it ahead of a pending triage's line", () => {
    const pending = "A triage of it is already pending. Nothing new was queued.";
    const reply = readReply({ job_id: 5, posting_id: 38, created: false, pending: "running", when: "now",
                              pending_said: "Already being triaged.", ...none("pending", pending) });
    expect(waitingLine(reply)).toBe(`${pending} Already being triaged.`);
  });

  it("shows it in the toast", async () => {
    p = await open("/tonight?add=posting", (page) => {
      page.answer("GET", "/api/ingest/check", { kind: "posting", kind_said: null, ats: "greenhouse" });
      page.answer("POST", "/api/ingest", { job_id: null, posting_id: 38, created: false, pending: null, when: null,
                                           ...none("past_triage", PAST) });
    }, "[data-k=add] .dlg-head");
    await fill("[data-pane=posting] input[type=url]", "https://job-boards.greenhouse.io/northwind/jobs/7712");
    await click(button("Add the posting"));
    await p.until(() => p!.all("[data-toast]").length > 0);
    expect(p.text("[data-toast]")).toContain(PAST);
    expect(p.text("[data-toast]")).not.toContain("Already in your postings");
  });
});
