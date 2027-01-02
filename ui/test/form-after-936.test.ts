// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; docs/console/workspace.md; issue
// 936), in jsdom: Add and draft's Ask while the form's draft waits for its batch. A draft whose request is still to be
// sent takes the user's questions at no extra call; one whose request was already sent drafts them after it, one call with
// the range. No network.

import { describe, expect, it } from "vitest";
import {
  ADD_AFTER_BATCH, ADD_CONFIRM, ADD_JOINS, addLines, joins, joinsAfter,
} from "../src/pages/workspace/form";
import type { Read } from "../src/pages/workspace/model";
import pendingRead from "../sample/applications.{application_id}@form-pending.json";

const RUNNING = pendingRead as unknown as Read;
const withPending = (pending: object | null) => ({ ...RUNNING, form: { ...RUNNING.form, pending } }) as unknown as Read;
const said = "Waiting for the batch's answer to draft the form.";
const UNSENT = withPending({ job_id: 7, state: "waiting", joins: true, asked: false, said });
const SENT = withPending({ job_id: 7, state: "waiting", joins: true, asked: true, said });
const WOKEN = withPending({ job_id: 7, state: "queued", joins: true, asked: true, said: "Queued." });

describe("Add and draft while the draft waits for its batch (issue 936)", () => {
  it("joins a request not yet sent at no extra call", () => {
    expect([joins(UNSENT), joinsAfter(UNSENT)]).toEqual([true, false]);
    expect(addLines(UNSENT)).toEqual([ADD_JOINS]);
  });

  it("drafts them after a request already sent or answered, one call", () => {
    for (const read of [SENT, WOKEN]) {
      expect([joins(read), joinsAfter(read)]).toEqual([true, true]);
      expect(addLines(read)).toEqual([ADD_AFTER_BATCH]);
    }
    expect(ADD_AFTER_BATCH).toContain("one model call");
    expect(ADD_AFTER_BATCH).not.toContain("asked again");
  });

  it("asks its own call while the draft runs", () => {
    expect(joinsAfter(RUNNING)).toBe(false);
    expect(addLines(RUNNING)).toEqual([ADD_CONFIRM]);
  });
});
