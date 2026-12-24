// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md; issue
// 1459), in jsdom: a workspace opened from the bell's menu, or its hover, is told the page he was on, so that page stays
// the current destination and the workspace's back returns to it, as Search does; from another workspace, back says it
// goes to the page he came from, and no destination is current.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { currentOf } from "../src/frame/nav";
import { BellMenu, BellPeek } from "../src/notifications/Bell";
import { BACK_TO_PAGE, backOf } from "../src/pages/workspace/model";
import { click, fixture } from "./harness";

let root: Root | null = null;
let box: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

async function opened(at: string, which: "menu" | "peek") {
  const data = fixture<{ notifications: { link: string; read: boolean }[] }>("/api/notifications");
  data.notifications[0] = { ...data.notifications[0]!, link: "#/page/12/review", read: true };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(data), { status: 200 })));
  const bell = document.createElement("button");
  box = document.createElement("div");
  document.body.append(box);
  box.append(bell);
  const mount = document.createElement("div");
  box.append(mount);
  const layer = which === "menu" ? h(BellMenu, { anchor: bell, onClose: () => {} })
    : h(BellPeek, { bell: { current: bell }, onEnter: () => {}, onLeave: () => {}, onClose: () => {} });
  const router = createMemoryRouter([{ path: "*", element: layer }], { initialEntries: [at] });
  root = createRoot(mount);
  await act(async () => { root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(RouterProvider, { router }))); });
  await vi.waitFor(() => { if (!document.querySelector("[data-note]")) throw new Error("no rows yet"); });
  await click("[data-note]");
  await vi.waitFor(() => expect(router.state.location.pathname).toBe("/page/12/review"));
  return router.state.location;
}

describe("a workspace opened from the bell", () => {
  it.each(["menu", "peek"] as const)("keeps the page he was on as its own, from the %s", async (which) => {
    const { pathname, state } = await opened("/tonight", which);
    expect(state).toEqual({ from: "/tonight" });
    expect(currentOf(pathname, state.from)?.label).toBe("Tonight");
  });

  it("is Notifications' when he was there", async () => {
    expect((await opened("/notifications", "menu")).state).toEqual({ from: "/notifications" });
  });

  it("from another workspace goes back to it, and says so rather than Tonight", async () => {
    const { pathname, state } = await opened("/page/7/form", "menu");
    expect(backOf(state.from)).toEqual({ to: "/page/7/form", label: BACK_TO_PAGE });
    expect(currentOf(pathname, state.from)).toBeNull();
  });
});
