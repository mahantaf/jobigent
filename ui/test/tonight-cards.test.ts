// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards; docs/console/tonight.md), in
// jsdom: a card that leaves asks for the page again once, whether its fade ends on the page, the user presses Hide during it,
// or the user leaves the page during it. The fade is stood in for, ended by the test. No network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { Needs } from "../src/pages/tonight/Cards";
import { type TonightRead, needKey } from "../src/pages/tonight/model";
import cards from "../sample/tonight@cards.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NEEDS = (cards as unknown as TonightRead).needs.slice(0, 2);
const FIRST = needKey(NEEDS[0]!, 0);
const proto = HTMLElement.prototype as unknown as Record<string, unknown>;

let root: Root;
let box: HTMLElement;
let ended: () => void;                                   // ends the fade
let asks: () => number;                                  // how often the page was asked for again
let clear: () => void;                                   // the API took the first card's action
let gone: string[];

function Tonight() {
  const [leaving, setLeaving] = useState(false);
  const [open, setOpen] = useState(true);
  clear = () => setLeaving(true);
  const shown = NEEDS.map((need, i) => ({ key: needKey(need, i), need, leaving: leaving && i === 0 }))
    .filter((s) => !gone.includes(s.key));
  return h(Needs, { shown, count: 1, filled: { at: "needs" } as never, all: true, onAll: () => {}, open, onOpen: setOpen,
                    onCleared: () => {}, onGone: (key: string) => { gone.push(key); } });
}

beforeEach(() => {
  const fade = new Promise<void>((done) => { ended = done; });
  proto.animate = () => ({ finished: fade });
  gone = [];
  const client = makeQueryClient();
  const spy = vi.spyOn(client, "invalidateQueries");
  asks = () => spy.mock.calls.length;
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root.render(h(QueryClientProvider, { client }, h(MemoryRouter, null, h(Tonight)))));
  act(() => clear());
});
afterEach(() => {
  act(() => root.unmount());
  box.remove();
  delete proto.animate;
});

const end = () => act(async () => { ended(); });

describe("a card that leaves asks for the page again once", () => {
  it("as its fade ends", async () => {
    expect(box.querySelector("[data-leaving]")).not.toBeNull();
    expect(asks()).toBe(0);
    await end();
    expect([gone, asks()]).toEqual([[FIRST], 1]);
  });

  it("at Hide pressed during the fade, and not again as the fade ends", async () => {
    act(() => box.querySelector<HTMLButtonElement>("[data-needs-toggle]")!.click());
    expect([gone, asks()]).toEqual([[FIRST], 1]);
    await end();
    expect([gone, asks()]).toEqual([[FIRST], 1]);
  });

  it("as the fade ends when he left the page during it", async () => {
    act(() => root.render(h("div")));
    expect(asks()).toBe(0);
    await end();
    expect(asks()).toBe(1);
  });
});
