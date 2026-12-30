// Implements docs/architecture.md §6 (Proof, the new interface: The frame, The kit, Postings), issue 2456: a job whose
// request is in a batch is working. With no browser: the frame's line and when its read is asked again, a Postings row's
// State and its short Why, and when a list of jobs is read again.

import { describe, expect, it } from "vitest";
import activity from "../sample/activity.json";
import postings from "../sample/postings.json";
import { type Activity, anyMoves, frameLine } from "../src/frame/words";
import { MOVING_MS, readAgainMs } from "../src/kit/BatchWait";
import { type PostingRow, stateLink, stateWords, whyOf, workingWord } from "../src/pages/postings/model";

const held = activity as unknown as Activity;
const still = <T extends { running: unknown; state: unknown; claimable: number }>(w: T): T => ({ ...w, running: [], state: "idle", claimable: 0 });
const idle: Activity = { ...held, worker: still(held.worker), fetch_worker: still(held.fetch_worker), triage_workers: held.triage_workers.map(still) };
const none: Activity["batch"] = { ...held.batch, waiting: 0, said: null, jobs: [] };

describe("the frame's line", () => {
  it("says the jobs in a batch while nothing runs, with a busy dot", () => {
    expect(frameLine(idle)).toEqual({ words: "Triaging 2, in a batch: sent 12 minutes ago, usually 11 to 18", dot: "busy" });
  });
  it("counts them beside what runs", () => {
    expect(frameLine(held)).toEqual({ words: "Tailor: Northwind Labs, and 2 in a batch", dot: "busy" });
    expect(frameLine({ ...held, batch: none }).words).toBe("Tailor: Northwind Labs");
  });
  it("says nothing runs only when nothing does, and a stopped worker first", () => {
    expect(frameLine({ ...idle, batch: none })).toEqual({ words: "Nothing is running.", dot: "on" });
    expect(frameLine({ ...idle, worker: { ...idle.worker, alive: false } })).toEqual({ words: "Nothing runs: the worker is stopped.", dot: "off" });
  });
  it("is read again while something runs, is in a batch or could be claimed", () => {
    expect(anyMoves(undefined)).toBe(false);
    expect(anyMoves(idle)).toBe(true);
    expect(anyMoves({ ...idle, batch: none })).toBe(false);
    expect(anyMoves({ ...idle, batch: none, worker: { ...idle.worker, claimable: 1 } })).toBe(true);
    expect(anyMoves({ ...held, batch: none })).toBe(true);
  });
});

describe("a Postings row being worked on", () => {
  const row = postings.rows.find((r) => r.triage_pending === "running") as unknown as PostingRow;
  const job = row.pending_job!;
  const doing = (kind: string, state: string, night = false): PostingRow =>
    ({ ...row, page_application_id: 7, pending_job: { ...job, kind, state, night } }) as PostingRow;
  it("says triaging or tailoring, running or in a batch, and links nowhere", () => {
    for (const state of ["running", "waiting"]) {
      expect(stateWords(doing("triage_posting", state))).toBe("triaging");
      expect(stateWords(doing("tailor_resume", state))).toBe("tailoring");
      expect(stateLink(doing("tailor_resume", state))).toBeNull();
    }
  });
  it("keeps its state for a queued job, and for one that leaves the posting where it is", () => {
    expect(workingWord(doing("triage_posting", "queued"))).toBeNull();
    expect(workingWord(doing("review_resume", "running"))).toBeNull();
    expect(workingWord({ pending_job: null })).toBeNull();
  });
  it("has a short Why, the whole kept for the hover", () => {
    const whole = "Triage queued: it runs when the worker reaches it.";
    expect(whyOf({ ...row, triage_pending: "queued", triage_pending_said: whole } as PostingRow, false))
      .toEqual({ text: "Triage queued.", kind: "pending", whole });
    expect(whyOf({ ...row, triage_pending_said: "Being triaged now." } as PostingRow, false).text).toBe("Being triaged now.");
  });
});

describe("when jobs are read again", () => {
  it("is every 5 s while one runs, is in a batch or is queued for now", () => {
    for (const state of ["running", "waiting", "queued"] as const) expect(readAgainMs([null, { state, night: false }])).toBe(MOVING_MS);
    expect(readAgainMs([null, undefined, { state: "queued", night: true }, { state: "held", night: false }])).toBe(false);
  });
});
