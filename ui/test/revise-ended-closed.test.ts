// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Revise), in jsdom: a Revise refused
// because one ran, which ended by the read after it and left the page closed to sending, isn't told to send again
// (issue 2405). Recorded fixtures, no network.

import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { makeQueryClient, queryOptions } from "../src/api/queries";
import { clearToasts, currentToast } from "../src/kit/Toast";
import type { Read } from "../src/pages/workspace/model";
import { RAN_OUT, SEND_AGAIN } from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import closed from "../sample/applications.{application_id}@revise-closed.json";
import open from "../sample/applications.{application_id}@revise-fixes.json";
import { answer, settle } from "./settle";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const id = 24050;
const RUNS = "This page can't be revised: a revise of this page is running.";

afterEach(() => vi.unstubAllGlobals());

it("a tab the ended revise left closed says why, and its toast asks for no other send", async () => {
  let refused = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if (init.method !== "GET") {
      refused = true;
      return answer({ detail: RUNS }, 409);
    }
    return answer(url === `/api/applications/${id}` ? { ...(refused ? closed : open), id } : {});
  }));
  clearToasts();
  const client = makeQueryClient();
  const box = document.body.appendChild(document.createElement("div"));
  const root = createRoot(box);
  const observer = new QueryObserver(client, queryOptions("application", { applicationId: id }));
  const stop = observer.subscribe(() => {
    const read = observer.getCurrentResult().data as unknown as Read | undefined;
    if (read !== undefined) root.render(h(QueryClientProvider, { client }, h(ReviseTab, { read })));
  });
  await settle();
  act(() => box.querySelector<HTMLButtonElement>("[data-send-revise]")!.click());      // the ticks it starts with
  await settle();
  act(() => document.querySelector<HTMLButtonElement>("dialog[data-k=ask] [data-go]")!.click());
  await settle();

  expect(box.querySelector("[data-cant-run]")).not.toBeNull();
  expect(box.querySelector("[data-send-revise]")).toBeNull();
  expect(currentToast()!.text).toContain(RAN_OUT);
  expect(currentToast()!.text).not.toContain(SEND_AGAIN);

  act(() => root.unmount());
  stop();
  client.clear();
  box.remove();
});
