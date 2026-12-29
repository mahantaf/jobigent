// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions, the keys; docs/console/tonight.md;
// issue 2271), in jsdom on the page harness: the keys Tonight puts in the list `?` draws, and that they leave with it.

import { act, createElement as h } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it } from "vitest";
import { type Key, useKeyList } from "../src/frame/keys";
import { KEYS } from "../src/pages/tonight/keys";
import { type Page, open } from "./harness";

let p: Page | null = null;
let root: Root | null = null;
let listed: readonly Key[] = [];

/** Reads what the frame's `?` list draws from; the harness draws a page without the frame. */
function List() {
  listed = useKeyList();
  return null;
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  p?.close();
  p = null;
});

it("Tonight's four keys are in the ? list with their words while it is open, and leave with it", async () => {
  root = createRoot(document.createElement("div"));
  act(() => root!.render(h(List)));
  const before = listed;                                     // the list's own key
  p = await open("/tonight");
  const own = listed.filter((key) => !before.includes(key));
  expect(own.map((key) => [key.shown, key.does])).toEqual([
    [["J", "K"], KEYS.move], [["Enter"], KEYS.open], [["Shift", "Enter"], KEYS.step], [["E"], KEYS.skip],
  ]);
  expect(own.every((key) => key.does.trim())).toBe(true);
  await p.go("/you");
  await p.until(() => listed.length === before.length);
  await p.idle();
});
