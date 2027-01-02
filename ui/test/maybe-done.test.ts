// Implements docs/architecture.md §6 (Proof, the new interface: The one fetch; The workspace, Revise; Applications), in
// jsdom: a write a proxy answered for the API may have gone through, as a dropped connection may; no words beside such a
// failure say it wasn't done; and a refused Revise's "a revise is running" doesn't stand once a read says none runs,
// though the tab never saw it run. Recorded fixtures, no network.

import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { type ReactElement, act, createElement as h } from "react";
import { type Root, createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, BROKE_WRITE, MAYBE_DONE, UNREACHABLE, send } from "../src/api/client";
import { makeQueryClient, queryOptions } from "../src/api/queries";
import { clearToasts, currentToast } from "../src/kit/Toast";
import { RecordDialog } from "../src/pages/applications/Dialogs";
import { NOT_MADE, RAN_OUT, SEND_AGAIN } from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import type { Read } from "../src/pages/workspace/model";
import main from "../sample/applications.{application_id}@revise-fixes.json";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const RUNS = "This page can't be revised: a revise of this page is running.";
const WORDS = "Lead with the deploy tool.";

let root: Root;
let box: HTMLElement;
let client = makeQueryClient();
let stop = () => {};
let id = 23920;                                              // each test's own application: words are kept per page

const draw = (el: ReactElement) => act(() => root.render(h(QueryClientProvider, { client }, el)));

beforeEach(() => {
  id += 1;
  client = makeQueryClient();
  clearToasts();
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
});

afterEach(() => {
  act(() => root.unmount());
  stop();
  stop = () => {};
  client.clear();
  box.remove();
  vi.unstubAllGlobals();
});

/** fetch where each write answers as `writes` says, and the application's own read as `reads` does. */
function api(writes: (url: string) => Response, reads: () => Response = () => answer({ ...main, id })) {
  const asked: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    asked.push(`${init.method} ${url}`);
    if (init.method !== "GET") return writes(url);
    if (url.endsWith("/cost")) return answer({ steps: [] });
    return url === `/api/applications/${id}` ? reads() : answer({});
  }));
  return asked;
}

/** The Revise tab over its application's read, asked as the workspace asks it, the user's words sent. */
async function revise(): Promise<void> {
  const observer = new QueryObserver(client, queryOptions("application", { applicationId: id }));
  const show = () => {
    const read = observer.getCurrentResult().data as unknown as Read | undefined;
    if (read !== undefined) root.render(h(QueryClientProvider, { client }, h(ReviseTab, { read })));
  };
  stop = observer.subscribe(show);
  await settle();
  act(() => {
    const area = box.querySelector<HTMLTextAreaElement>("[data-change] textarea")!;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area, WORDS);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  });
  act(() => box.querySelector<HTMLButtonElement>("[data-send-revise]")!.click());
  await settle();
  act(() => document.querySelector<HTMLButtonElement>("dialog[data-k=ask] [data-go]")!.click());
  await settle();
}

const words = () => box.querySelector<HTMLTextAreaElement>("[data-change] textarea")!.value;

describe("a write a proxy answered for the API", () => {
  const press = () => send("post", "/api/applications/{application_id}/sent", { path: { application_id: id }, body: { date: "2026-12-30" } })
    .then(() => null, (e: unknown) => e as ApiError);

  it.each([502, 504])("says it may have gone through on a %s, and reads the page again", async (status) => {
    const asked = api(() => new Response("<html>Bad Gateway</html>", { status }));
    stop = new QueryObserver(client, queryOptions("application", { applicationId: id })).subscribe(() => {});
    await settle();
    asked.length = 0;
    const e = await press();
    await settle();
    expect([e!.message, e!.status, e!.maybeDone]).toEqual([`${UNREACHABLE} ${MAYBE_DONE}`, status, true]);
    expect(asked).toEqual([`POST /api/applications/${id}/sent`, `GET /api/applications/${id}`]);
  });
});

describe("words beside a write that may have gone through", () => {
  it("Revise shows its sentence with no denial over it", async () => {
    api(() => answer({ detail: BROKE_WRITE }, 500));
    await revise();
    expect(box.querySelector("[data-reason]")!.textContent).toBe(BROKE_WRITE);
    expect(box.textContent).not.toContain(NOT_MADE);
    expect(words()).toBe(WORDS);
  });

  it.each([[500, BROKE_WRITE, false], [409, "Already set.", true]])(
    "Record as sent: how it went out, on a %s", async (status, detail, denied) => {
      const row = { id, company: "Larkspur Health", title: "Engineer" };
      api((url) => (url.endsWith("/call") ? answer({ detail }, status) : answer(row)));
      draw(h(RecordDialog, { row: row as never, open: true, onClose: () => {}, wrote: () => {}, unsend: () => {} }));
      await settle();
      act(() => document.querySelector<HTMLButtonElement>("dialog[data-k=record] [data-go]")!.click());
      await settle();
      expect(currentToast()!.text).toContain(detail);
      expect(currentToast()!.text.includes("wasn't saved")).toBe(denied);
    });
});

describe("a Revise refused because one ran, which this tab never saw", () => {
  it("is said to have ended when the read after the refusal has none, his words kept", async () => {
    api(() => answer({ detail: RUNS }, 409));
    await revise();
    expect(box.querySelector("[data-not-made]")).toBeNull();
    expect(currentToast()!.text).toBe(`${RAN_OUT} ${SEND_AGAIN}`);
    expect(words()).toBe(WORDS);
  });

  it("goes at the first read that lands, when the one after the refusal failed", async () => {
    let down = false;
    api(() => { down = true; return answer({ detail: RUNS }, 409); },
        () => (down ? answer({}, 500) : answer({ ...main, id })));
    await revise();
    expect(box.querySelector("[data-reason]")!.textContent).toBe(RUNS);
    down = false;
    await act(async () => { await client.refetchQueries({ queryKey: ["applications", "one"] }); });
    await settle();
    expect(box.querySelector("[data-not-made]")).toBeNull();
    expect(words()).toBe(WORDS);
  });
});
