// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; docs/console/workspace.md; issue
// 893), in jsdom: Add and draft while the form's draft hasn't started. The form job's line by its state, Add and draft
// enabled while a queued, held or batch-waiting draft can take the user's questions and disabled while one runs, its Ask's
// line saying they join that draft, and every other button still waiting. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { FormTab } from "../src/pages/workspace/FormTab";
import {
  ADD_AFTER_BATCH, ADD_CONFIRM, ADD_JOINS, PENDING_LINE, addLines, busy, joins, pendingLine,
} from "../src/pages/workspace/form";
import type { Read } from "../src/pages/workspace/model";
import pendingRead from "../sample/applications.{application_id}@form-pending.json";

const RUNNING = pendingRead as unknown as Read;
const withPending = (pending: object | null) => ({ ...RUNNING, form: { ...RUNNING.form, pending } }) as unknown as Read;
const HELD = withPending({ job_id: 4890, state: "held", joins: true, said: "Waiting for tonight's batch." });
const WAITING = withPending({ job_id: 4890, state: "waiting", joins: true, asked: true,
                              said: "Waiting for the batch's answer to draft the form." });

let root: Root | null = null;
let box: HTMLElement | null = null;

function tab(read: Read): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(FormTab, { read }))));
  return box;
}

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
});

describe("the form's rules while a draft waits (issue 893)", () => {
  it("joins only a draft that hasn't started, and says the job's state", () => {
    expect([busy(RUNNING), joins(RUNNING), pendingLine(RUNNING)]).toEqual([true, false, PENDING_LINE]);
    expect([busy(HELD), joins(HELD), pendingLine(HELD)]).toEqual([true, true, "Waiting for tonight's batch."]);
    expect(pendingLine(withPending(null))).toBeNull();
  });

  it("asks to join the waiting draft, and says one whose batch request was sent drafts them after it", () => {
    expect(addLines(RUNNING)).toEqual([ADD_CONFIRM]);
    expect(addLines(HELD)).toEqual([ADD_JOINS]);
    expect(addLines(WAITING)).toEqual([ADD_AFTER_BATCH]);   // its request was sent (issue 936)
    expect(ADD_JOINS).toContain("at no extra call");
  });
});

describe("the Form tab while a draft waits (issue 893)", () => {
  it("offers Add and draft while a held draft waits, and keeps every other button waiting", () => {
    const el = tab(HELD);
    expect(el.querySelector("[data-pending]")!.textContent).toBe("Waiting for tonight's batch.");
    expect((el.querySelector("[data-add-go]") as HTMLButtonElement).disabled).toBe(false);
    expect((el.querySelector("[data-read-form]") as HTMLButtonElement).disabled).toBe(true);
  });

  it("keeps Add and draft waiting while the draft runs", () => {
    const el = tab(RUNNING);
    expect(el.querySelector("[data-pending]")!.textContent).toBe(PENDING_LINE);
    expect((el.querySelector("[data-add-go]") as HTMLButtonElement).disabled).toBe(true);
  });
});
