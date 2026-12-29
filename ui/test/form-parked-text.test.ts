// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form) and §5 (A quote kept with its job),
// in jsdom: with a text of the form parked in Needs you, its line shows and every button the API would refuse is off,
// a parked fill's Draft one for me among them, while Draft again and Read the form stay on; and Draft again's Ask shows
// and sends the read's own range when the company's notes come first. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { type ReactElement, act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient, queryOptions } from "../src/api/queries";
import { FormTab } from "../src/pages/workspace/FormTab";
import { ParkedAnswers } from "../src/pages/workspace/ParkedAnswers";
import { NOTES_FIRST } from "../src/pages/workspace/form";
import type { Read } from "../src/pages/workspace/model";
import parkedFill from "../sample/applications.{application_id}@form-parked.json";
import parkedJob from "../sample/jobs.{job_id}@form-parked.json";
import fullRead from "../sample/applications.{application_id}@form-full.json";
import pendingRead from "../sample/applications.{application_id}@form-pending.json";
import estimates from "../sample/estimates.json";
import activity from "../sample/activity.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FULL = fullRead as unknown as Read;
const PARKED = { job_id: 9, said: "A form job is waiting in Needs you." };
let root: Root | null = null;
let box: HTMLElement;

function draw(read: Read, el: ReactElement = h(FormTab, { read }), client = makeQueryClient()) {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client }, el)));
}

const off = (mark: string) => [...box.querySelectorAll<HTMLButtonElement>(`[${mark}]`)].map((b) => b.disabled);

afterEach(() => {
  act(() => root?.unmount());
  box.remove();
  vi.unstubAllGlobals();
  document.querySelectorAll("dialog").forEach((d) => d.remove());
});

it("keeps a parked text's line and turns off only what the API refuses", () => {
  const joinable = { ...pendingRead.form.pending, joins: true };
  for (const pending of [null, joinable]) {
    draw({ ...FULL, form: { ...FULL.form, pending, parked: PARKED } } as unknown as Read);
    expect(box.querySelector("[data-parked-text]")?.textContent).toBe(PARKED.said);
    for (const mark of ["data-redraft", "data-use-earlier", "data-remove", "data-add-go"]) {
      expect(off(mark).length, mark).toBeGreaterThan(0);
      expect(off(mark).every(Boolean), mark).toBe(true);
    }
    expect([off("data-draft"), off("data-read-form")]).toEqual([[pending !== null], [pending !== null]]);
    act(() => root?.unmount());
    box.remove();
  }
  draw(FULL);
  expect(off("data-redraft").some(Boolean)).toBe(false);
});

it("turns off Draft one for me beside a parked fill while a text of the form is parked too", () => {
  const fill = parkedFill as unknown as Read;
  for (const [parked, isOff] of [[null, false], [PARKED, true]] as const) {
    const client = makeQueryClient();
    client.setQueryData(queryOptions("job", { jobId: 4807 }).queryKey, parkedJob as never);
    const read = { ...fill, form: { ...fill.form, pending: null, parked } } as unknown as Read;
    draw(read, h(ParkedAnswers, { jobId: 4807, applicationId: 302, company: null, read }), client);
    expect(off("data-draft-one")).toEqual([isOff]);
    act(() => root?.unmount());
    box.remove();
  }
});

it("asks with the read's own range while the company's notes come first, and sends it", async () => {
  const sent: [string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if (init.method === "POST") sent.push([url, JSON.parse(String(init.body))]);
    const answer = url.endsWith("/api/estimates") ? estimates : url.endsWith("/api/activity") ? activity : { ok: true };
    return new Response(JSON.stringify(answer), { status: 200 });
  }));
  const click = async (el: Element | null) => {
    await act(async () => (el as HTMLElement).click());
    for (let i = 0; i < 5; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  };
  const own = { ...estimates.tailor_answer, low: 1.25, high: 2.5 };
  draw({ ...FULL, draft_estimate: own } as unknown as Read);
  await click(box.querySelector("[data-draft]"));
  const ask = document.querySelector("dialog")!;
  expect(ask.querySelector("[data-figure]")?.textContent).toBe("$1.25 to $2.50");
  expect(ask.textContent).toContain(NOTES_FIRST);
  await click(ask.querySelector("[data-go]"));
  expect(sent).toEqual([[expect.stringContaining("/form/draft"), { quoted: { low: 1.25, high: 2.5 } }]]);
});
