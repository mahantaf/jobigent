// Implements docs/architecture.md §6 (Proof, the new interface: You; docs/console/you.md), in jsdom on the page harness
// (ui/test/harness.ts), issue 2395: a refusal of This is wrong's note that lands once the dialog that sent it is closed,
// opened again or gone with the page is still told to the user.

import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { currentToast } from "../src/kit/Toast";
import { type Page, click, hold, open } from "./harness";

const NOTES = "/api/you/notes";
const WRONG = "[data-wrong='profile:identity.phone']";
const DIALOG = "dialog[data-k=wrong]";
const REFUSED = "This note can't be kept now.";

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; window.localStorage.clear(); });

/** The user's note sent and its dialog closed while it is on its way; what it gives lets the refusal land. */
async function sentThenClosed(): Promise<[Page, () => void]> {
  p = await open("/you", () => {}, WRONG);
  const page = p;
  page.answer("POST", NOTES, { detail: REFUSED }, 409);
  const release = hold("POST", NOTES);
  await click(WRONG);
  act(() => { fireEvent.change(page.$(`${DIALOG} textarea`), { target: { value: "The area code changed." } }); });
  await click(`${DIALOG} [data-go]`);
  await click(`${DIALOG} [aria-label=Close]`);
  await page.until(() => page.all(DIALOG).length === 0);
  return [page, release];
}

describe("a refusal that lands after This is wrong was closed", () => {
  it("is said when the item is open again, his text still there", async () => {
    const [page, release] = await sentThenClosed();
    await click(WRONG);
    await page.until(() => page.all(DIALOG).length === 1);
    release();
    await page.until(() => currentToast()?.text === REFUSED);
    expect((page.$(`${DIALOG} textarea`) as HTMLTextAreaElement).value).toBe("The area code changed.");
    expect(page.$(`${DIALOG} [data-go]`).getAttribute("aria-busy")).toBeNull();
  });

  it("is said with no dialog open", async () => {
    const [page, release] = await sentThenClosed();
    release();
    await page.until(() => currentToast()?.text === REFUSED);
  });

  it("is said on another page", async () => {
    const [page, release] = await sentThenClosed();
    await page.go("/activity");
    await page.until(() => page.all(WRONG).length === 0);
    release();
    await page.until(() => currentToast()?.text === REFUSED);
  });
});
