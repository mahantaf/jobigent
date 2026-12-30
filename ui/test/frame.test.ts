// Implements docs/architecture.md §6 (Proof, the new interface: The frame, the build's line; issue 330, moved out of the
// browser by issue 1109), in jsdom: `useNewVersion` asks GET /api/meta nothing as the page loads, asks on focus and once
// a minute and when a chunk fails to load, holds while the API answers this build, no build or nothing, and turns once it
// answers another build (issue 2365). The line it shows, its Reload, and the page's own origin are drawn in a
// browser, tests/ui/test_frame.py.

import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const THIS_BUILD = "aaaaaaaaaaaa";
(globalThis as { __PROOF_BUILD__?: string }).__PROOF_BUILD__ = THIS_BUILD;
vi.stubEnv("DEV", false);                              // the built app's behaviour: in development it asks nothing
const { EVERY_MS, useNewVersion } = await import("../src/version");

let root: Root | null = null;
let box: HTMLElement | null = null;
let meta: unknown = { build: THIS_BUILD, screen: true };
let asked = 0;

function Probe() {
  return h("p", { "data-ready": String(useNewVersion()) });
}

const ready = () => box!.querySelector("p")!.dataset.ready === "true";

async function turn(): Promise<void> {
  for (let i = 0; i < 5; i++) await act(async () => { await Promise.resolve(); });
}

async function focus(): Promise<void> {
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await turn();
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  asked = 0;
  meta = { build: THIS_BUILD, screen: true };
  vi.stubGlobal("fetch", vi.fn(async () => {
    asked += 1;
    return new Response(JSON.stringify(meta), { status: 200 });
  }));
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(Probe)));
});

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

afterAll(() => vi.unstubAllEnvs());

describe("the build's line", () => {
  it("asks nothing as the page loads", async () => {
    await turn();
    expect(asked).toBe(0);
    expect(ready()).toBe(false);
  });

  it("holds while the API answers this build, no build or nothing, each asked on focus", async () => {
    for (const answer of [{ build: null, screen: true }, { build: THIS_BUILD, screen: false }, { screen: true }]) {
      meta = answer;
      await focus();
      expect(ready()).toBe(false);
    }
    expect(asked).toBe(3);
  });

  it("turns on focus once the API answers another build", async () => {
    meta = { build: "000000000000", screen: true };
    await focus();
    expect(asked).toBe(1);
    expect(ready()).toBe(true);
  });

  it("asks once a minute, and turns when the minute's ask finds another build", async () => {
    await act(async () => { vi.advanceTimersByTime(EVERY_MS! - 1_000); });
    await turn();
    expect(asked).toBe(0);
    await act(async () => { vi.advanceTimersByTime(1_000); });
    await turn();
    expect(asked).toBe(1);
    expect(ready()).toBe(false);                          // the same build: no line
    meta = { build: "000000000000", screen: true };
    await act(async () => { vi.advanceTimersByTime(EVERY_MS!); });
    await turn();
    expect(asked).toBe(2);
    expect(ready()).toBe(true);
  });

  it("asks at once when a chunk fails to load, and turns only for another build", async () => {
    const fail = async () => {
      await act(async () => { window.dispatchEvent(new Event("vite:preloadError")); });
      await turn();
    };
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await fail();                                         // the connection is gone: no newer build is claimed
    expect(ready()).toBe(false);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(meta), { status: 200 })));
    await fail();
    expect(ready()).toBe(false);
    meta = { build: "000000000000", screen: true };
    await fail();
    expect(ready()).toBe(true);
  });
});
