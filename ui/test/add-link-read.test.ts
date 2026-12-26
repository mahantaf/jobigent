// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md; §5, Response shapes, A link not
// read yet): the reply's `link_read` alone tells a link whose page is being read from a triage.

import { describe, expect, it } from "vitest";
import { addedWords, readReply } from "../src/add/rules";

const READ = { state: "reading", said: "Reading the page", reason: null, field: null, job_id: 5, link: "https://jobs.example.com/1" };
const words = (more: object) => addedWords(readReply({ job_id: 5, posting_id: 7, when: "now", ...more }), "now", null, "UTC");

describe("a link whose page isn't read", () => {
  it("says its page is read, new, known or brought back, and never that a triage is queued", () => {
    const motion = "It shows under In motion on Tonight.";
    const night = { when: "tonight", tonight: "2026-11-24T06:00:00Z" };
    expect(words({ created: true, link_read: READ })).toBe(`Added. It is read from its board now. ${motion}`);
    expect(words({ created: false, link_read: READ })).toBe(`Already saved. Reading the page again. ${motion}`);
    expect(words({ created: false, link_read: READ, ...night }))
      .toBe(`Already saved. Reading the page again. It is triaged tonight from 6:00 AM. ${motion}`);
    expect(words({ created: false, unarchived: true, untriaged: false, link_read: READ }))
      .toBe(`Brought back from the archive. Reading the page again. ${motion}`);
  });

  it("keeps a known posting's own line when the reply has no link_read", () => {
    expect(words({ created: false })).toBe("Already in your postings, triage queued.");
  });
});
