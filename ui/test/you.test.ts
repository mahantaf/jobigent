// Implements docs/architecture.md §6 (Proof, the new interface: You; docs/console/you.md), in jsdom on the page harness
// (ui/test/harness.ts), issue 1463: This is wrong opened again after a refusal starts without it, the user's text kept; and a
// note the user kept leaves the page once a read that landed since lacks it.

import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { type Page, click, fixture, open } from "./harness";
import { stillKept } from "../src/pages/you/model";

const NOTES = "/api/you/notes";
const PROFILE = "/api/you/profile";
const WRONG = "[data-wrong='profile:identity.phone']";
const DIALOG = "dialog[data-k=wrong]";
const NOTE = { id: 41, note: "The area code changed.", created_at: "2026-11-29T18:00:00Z" };

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

const type = (page: Page, words: string) => act(() => {
  fireEvent.change(page.$(`${DIALOG} textarea`), { target: { value: words } });
});

function profileWith(notes: readonly unknown[]): unknown {
  const read = fixture<{ fields: { key: string; notes: unknown[] }[] }>(PROFILE);
  read.fields.find((f) => f.key === "identity.phone")!.notes = [...notes];
  return read;
}

describe("This is wrong", () => {
  it("opened again on the same item shows no old refusal and keeps his text", async () => {
    p = await open("/you", () => {}, WRONG);
    const page = p;
    page.answer("POST", NOTES, { detail: "A note is at most 4000 characters." }, 422);
    await click(WRONG);
    type(page, "Too long");
    await click(`${DIALOG} [data-go]`);
    await page.until(() => page.text(`${DIALOG} [data-error]`) === "A note is at most 4000 characters.");
    await click(`${DIALOG} [aria-label=Close]`);                            // Cancel drops the user's text (issue 2369)
    await page.until(() => page.all(DIALOG).length === 0);
    await click(WRONG);
    await page.until(() => page.all(DIALOG).length === 1);
    expect(page.all(`${DIALOG} [data-error]`)).toHaveLength(0);
    expect((page.$(`${DIALOG} textarea`) as HTMLTextAreaElement).value).toBe("Too long");
  });

  it("a kept note stays while the read holds it, and goes once a later read lacks it", async () => {
    p = await open("/you", () => {}, WRONG);
    const page = p;
    const shown = "[data-field='identity.phone'] [data-note='41']";
    page.answer("POST", NOTES, { ...NOTE, item: "profile:identity.phone", item_said: "the profile's Phone",
                                 place: "config/profile.yaml", cleared_at: null });
    page.answer("GET", PROFILE, profileWith([NOTE]));
    await click(WRONG);
    type(page, NOTE.note);
    await click(`${DIALOG} [data-go]`);
    await page.until(() => page.asked("GET", PROFILE) === 2);
    await page.idle();
    expect(page.all(shown)).toHaveLength(1);
    // cleared in Watch from another tab: the read after the next action lacks it
    page.answer("GET", PROFILE, profileWith([]));
    page.answer("POST", NOTES, { id: 42, item: "answer:9", item_said: "a saved answer", place: "the answer bank",
                                 note: "Old", created_at: "2026-11-29T18:05:00Z", cleared_at: null });
    await click("[data-wrong='answer:9']");
    await page.until(() => page.all(DIALOG).length === 1);
    type(page, "Old");
    await click(`${DIALOG} [data-go]`);
    await page.until(() => page.asked("GET", PROFILE) === 3);
    await page.until(() => page.all(shown).length === 0);
  });

  it("a kept note shows until a read lands after it", () => {
    const kept = [{ note: NOTE, at: 1000 }];
    expect(stillKept(kept, 900)).toEqual([NOTE]);
    expect(stillKept(kept, 1001)).toEqual([]);
    expect(stillKept(undefined, 1001)).toEqual([]);
  });
});
