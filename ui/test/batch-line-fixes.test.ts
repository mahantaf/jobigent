// Implements docs/architecture.md §6 (Proof, the new interface: The kit, A job waiting for its batch; issue 2504): the
// line of a waiting review that is Revise's Ask for fixes says the fixes, shown whole or, for the short line, on hover.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { RowBatchWait } from "../src/kit";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const REST = ", in a batch: sent 1 minute ago";
const JOB = {
  id: 9, kind: "review_resume", kind_said: "review", kind_title_said: "Review", state: "waiting", stopping: false,
  night: false, night_said: null,
  batch: { since: "2026-10-25T23:20:00Z", sent: true, night: false, can_go: true, said: "In a batch now.",
           line: `Reviewing${REST}`, short: "Sent 1 minute ago" },
} as const;

let root: Root | undefined;
afterEach(() => {
  act(() => root?.unmount());
  document.body.innerHTML = "";
});

function said(asking: boolean, short: boolean): HTMLElement {
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const row = { id: 4, company: "Quillon", title: "Engineer", pending_job: { ...JOB, asking } };
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(RowBatchWait, { row, short }))));
  return document.querySelector<HTMLElement>(".batch-said")!;
}

it.each([[true, "Fixes"], [false, "Reviewing"]])("with asking %s, the line opens with %s", (asking, word) => {
  expect(said(asking, false).textContent).toBe(word + REST);
});

it.each([[true, "Fixes"], [false, "Reviewing"]])("with asking %s, the short line's hover opens with %s", (asking, word) => {
  expect(said(asking, true).title.startsWith(word + REST)).toBe(true);
});
