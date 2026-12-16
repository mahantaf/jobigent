// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; The workspace, History;
// docs/console/postings.md), issue 931, the parity audit's F1: with no browser, the evidence check's line and its reading
// of each part, a brief reply's why, a part quoted outside its item, the check's two lists, the drawer's two loss lines,
// the check's word after a row's fit, a knockout's words and Tailor anyway, and a cost step opened to its prompts.

import { describe, expect, it } from "vitest";
import type { PostingDetail } from "../src/api/planned";
import {
  checkLine, checkLists, knownWhy, lossLines, rulingOf, tableRows,
} from "../src/pages/postings/drawer";
import { checkWord, knockoutWords, tailorsAnyway } from "../src/pages/postings/model";
import { COST_FAILED, type Cost, callsWords, stepLines, thinkingWords } from "../src/pages/workspace/model";
import base from "../sample/postings.{posting_id}.json";
import checked from "../sample/postings.{posting_id}@checked.json";
import off from "../sample/postings.{posting_id}@check-off.json";
import jobs from "../sample/postings.{posting_id}.cost@jobs.json";

const BASE = base as unknown as PostingDetail;
const CHECKED = checked as unknown as PostingDetail;

describe("the evidence check in the drawer", () => {
  it("says its line: checked with its model and prompt hash, why it is unchecked, off, nothing to check, waiting", () => {
    expect(checkLine(CHECKED)).toBe("Evidence check: checked · claude-haiku-5-5 a1b2c3d4e5f60718");
    expect(checkLine(off as unknown as PostingDetail)).toBe("Evidence check: Check off");
    expect(checkLine(BASE)).toBe("Evidence check: unchecked: the reply lists no requirements");
    expect(checkLine({ ...BASE, unchecked_because: "nothing_to_check", unchecked_because_said: "Nothing to check" }))
      .toBe("Evidence check: Nothing to check");
    expect(checkLine({ ...BASE, evidence_read: "pending", unchecked_because: null, unchecked_because_said: null }))
      .toBe("Evidence check: waiting for its check");
    expect(checkLine({ ...BASE, evidence_read: null })).toBeNull();
  });

  it("reads each part: agrees, lowered, not checked or not asked, with the check's why, and nothing before it ran", () => {
    const rows = tableRows(CHECKED);
    expect(rows[0]!.parts.map((p) => p.ruling)).toEqual(["Agrees", "not asked"]);
    expect(rows[0]!.parts[0]!.checkWhys).toEqual(["The fact names the Python services by name."]);
    expect(rows[1]!.ruling).toBe("Agrees");                          // a reply from before step 5f, read on its row
    expect(rows[1]!.checkWhys).toEqual(["The fact names PostgreSQL."]);
    expect(rows[2]!.ruling).toBe("Lowered from met to partial");
    expect(rows[2]!.status).toBe("partial");
    expect(rows[3]!.ruling).toBe("not asked");
    expect(rows[4]!.ruling).toBe("Not checked");
    expect(tableRows(BASE).every((r) => r.ruling === null && r.parts.every((p) => p.ruling === null))).toBe(true);
    expect(rulingOf({ p: 1, status: "met", ruling: "missing", credit: 0, first_credit: 1 }, "met", true))
      .toBe("Lowered from met to missing");
  });

  it("says a brief reply's why from its status and facts, never an empty cell", () => {
    const rows = tableRows(CHECKED);
    expect(rows[3]!.why).toBe("Missing, citing no fact.");
    expect(rows[4]!.why).toBe("Partial, on 1 cited fact.");
    expect(rows[2]!.why).toBe("Designed the partner REST API.");      // the reply's own, when it gives one
    expect(knownWhy("met", 3)).toBe("Met, on 3 cited facts.");
    expect(knownWhy(undefined, 0)).toBe("Unread, citing no fact.");
  });

  it("marks a part quoted outside its item, in the words the score account uses", () => {
    const rows = tableRows(CHECKED);
    expect(rows[5]!.mark).toBe("Counted as missing: its quote isn't in its item.");
    const lost = lossLines(CHECKED.score_account)!;
    expect(lost.lines.find((l) => l.text.startsWith("Experience with Terraform"))!.text)
      .toBe("Experience with Terraform, weight 1: counted as missing: its quote isn't in its item");
    expect(lost.after).toEqual(["Before the check the fit was 85."]);
    expect(rows.slice(0, 5).every((r) => r.mark === null)).toBe(true);
  });

  it("lists what the check also found, no such row and no such part, and what triage left out", () => {
    const { found, left } = checkLists(CHECKED);
    expect(found.map((f) => f.name)).toEqual(["Experience with event streaming (Kafka or similar)", "no such row", "no such part"]);
    expect(found[0]!.evidence).toEqual([{ id: "LM9", project: "northwind", text: "ran the nightly export queue that fed the partners' reports" }]);
    expect(found[0]!.note).toBe("The nightly export queue is close to streaming.");
    expect(found[1]!.note).toBe("A row the reply never had. (none of its evidence counts; 1 cited fact the block never printed)");
    expect(found[2]!.evidence).toEqual([{ id: "candidate.md", project: null, text: "the candidate summary" }]);
    expect(left.map((l) => [l.name, l.note])).toEqual([
      ["On-call for the payments services", "required · experience. The posting asks for a week on call each month."],
      ["Experience with Rust", "preferred · technical · its quote is not in the posting. Named under nice to have."],
    ]);
    expect(checkLists(BASE)).toEqual({ found: [], left: [] });
  });
});

describe("the drawer's two loss lines", () => {
  it("tells no scored row from nothing lost", () => {
    const none = { losses: [], deductions: [], before_check: null, to_check: [] };
    expect(lossLines({ ...none, no_scored: true })!.after).toEqual(["No requirement counts toward the score."]);
    expect(lossLines({ ...none, no_scored: false })!.after).toEqual(["Nothing: every scored row is fully met."]);
    expect(lossLines(null)).toBeNull();
  });
});

describe("a row's check word and its knockout", () => {
  it("says the check's word after the fit, never as waiting", () => {
    expect(checkWord({ evidence_read: "unchecked", unchecked_because: "off" })).toBe("Check off");
    expect(checkWord({ evidence_read: "unchecked", unchecked_because: "nothing_to_check" })).toBe("Nothing to check");
    expect(checkWord({ evidence_read: "unchecked", unchecked_because: "failed" })).toBe("unchecked");
    expect(checkWord({ evidence_read: "pending", unchecked_because: null })).toBeNull();
    expect(checkWord({ evidence_read: "checked", unchecked_because: null })).toBeNull();
  });

  it("names a knockout's must-haves and offers Tailor anyway until it is skipped", () => {
    expect(knockoutWords(CHECKED)).toEqual(['It asks for 8+ years; your record shows 6: "8+ years building backend services"']);
    expect(tailorsAnyway(CHECKED)).toBe(true);
    expect(tailorsAnyway({ ...CHECKED, knockout: { ...CHECKED.knockout, skipped: "2026-12-01T10:00:00Z" } })).toBe(false);
    expect(tailorsAnyway({ ...CHECKED, archived_at: "2026-12-01T10:00:00Z" })).toBe(false);
    expect(tailorsAnyway({ ...CHECKED, state: "tailored" })).toBe(false);
    expect(tailorsAnyway(BASE)).toBe(false);
    expect(knockoutWords(BASE)).toEqual([]);
  });
});

describe("a cost step opened to its prompts", () => {
  it("names its jobs and calls, then each prompt with its thinking share, and nothing for a prompt with no count", () => {
    const steps = (jobs as unknown as Cost).steps;
    expect(stepLines(steps[0]!)).toEqual([
      "2 jobs, 3 calls",
      "Read the posting: $0.17 · 2 calls · 50% of output was thinking",
      "List the requirements: $0.02 · 1 call",
    ]);
    expect(stepLines(steps[1]!)).toEqual(["1 call", "Check the evidence: $0.00 · 1 call"]);
    expect(callsWords(1, 0)).toBe("0 calls");
    expect(thinkingWords(null)).toBe("");
    expect(thinkingWords(0.333)).toBe(" · 33% of output was thinking");
  });

  it("says a cost that can't be read in a fixed line, with no path", () => {
    expect(COST_FAILED).toBe("Cost so far: it couldn't be read. Reload to try again.");
    expect(COST_FAILED).not.toMatch(/\/api\//);
  });
});
