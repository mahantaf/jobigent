// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md; issue
// 2075), in jsdom: a row chosen in the bell's menu, or its hover, opens that notification on the Notifications page, in the
// place of one already open there; and a workspace opened from an opened notification goes back to it (issue 1459).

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

async function chosen(at: string, which: "menu" | "peek", state?: object) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(fixture("/api/notifications")), { status: 200 })));
  const bell = document.createElement("button");
  box = document.createElement("div");
  document.body.append(box);
  box.append(bell);
  const mount = document.createElement("div");
  box.append(mount);
  const layer = which === "menu" ? h(BellMenu, { anchor: bell, onClose: () => {} })
    : h(BellPeek, { bell: { current: bell }, onEnter: () => {}, onLeave: () => {}, onClose: () => {} });
  const [pathname = "", search = ""] = at.split("?");
  const router = createMemoryRouter([{ path: "*", element: layer }], { initialEntries: ["/you", { pathname, search, state }], initialIndex: 1 });
  root = createRoot(mount);
  await act(async () => { root!.render(h(QueryClientProvider, { client: makeQueryClient() }, h(RouterProvider, { router }))); });
  await vi.waitFor(() => { if (!document.querySelector("[data-note]")) throw new Error("no rows yet"); });
  await click("[data-note]");
  await vi.waitFor(() => expect(router.state.location.search).toBe("?at=job:4410:0"));
  return router;
}

describe("a row chosen from the bell", () => {
  it.each(["menu", "peek"] as const)("opens that notification on its page, from the %s", async (which) => {
    const router = await chosen("/tonight", which);
    expect(router.state.location.pathname).toBe("/notifications");
    expect(router.state.location.state).toMatchObject({ inPage: false });
    await act(async () => { await router.navigate(-1); });
    expect(router.state.location.pathname).toBe("/tonight");
  });

  it("from the list is closed to the list by Back", async () => {
    const router = await chosen("/notifications", "menu");
    expect(router.state.location.state).toMatchObject({ inPage: true });
    await act(async () => { await router.navigate(-1); });
    expect(router.state.location).toMatchObject({ pathname: "/notifications", search: "" });
  });

  it("takes the place of the one open, so Back never opens that one again", async () => {
    const router = await chosen("/notifications?at=alarm:x", "menu", { inPage: true });
    expect(router.state.location.state).toMatchObject({ inPage: true });
    await act(async () => { await router.navigate(-1); });
    expect(router.state.location.pathname).toBe("/you");
  });
});

describe("a workspace opened from a notification", () => {
  it("goes back to it, with Notifications current", () => {
    const from = "/notifications?at=job:4410:0";
    expect(backOf(from)).toEqual({ to: from, label: "Back to Notifications" });
    expect(currentOf("/page/12/form", from)?.label).toBe("Notifications");
    expect(backOf("/page/7/form")).toEqual({ to: "/page/7/form", label: BACK_TO_PAGE });
    expect(currentOf("/page/12/form", "/page/7/form")).toBeNull();
  });
});
