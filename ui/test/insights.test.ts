// Implements docs/architecture.md §6 (Proof, the new interface: Insights; docs/console/insights.md), in jsdom on the page
// harness (ui/test/harness.ts): a bar of Not read yet while its question is out (issue 1463): busy, a second press
// ignored, and its answer dropped when the user picks another source meanwhile.

import { act, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { type Page, click, hold, open } from "./harness";

const BAR = "[data-chart-panel='Not read yet, by kind'] .mark[data-mark=Backend]";
const ASK = "/api/triage-all";

let p: Page | null = null;
afterEach(() => { p?.close(); p = null; });

/** A click on the bar: an SVG group has no click() of its own in jsdom. */
const press = (page: Page) => act(() => { fireEvent.click(page.$(BAR)); });

describe("a bar of Not read yet while its question is out", () => {
  it("is busy, ignores a second press, and asks once", async () => {
    p = await open("/insights/kinds", () => {}, BAR);
    const page = p;
    const release = hold("GET", ASK);
    press(page);
    await page.until(() => page.$(BAR).getAttribute("aria-busy") === "true");
    press(page);
    expect(page.asked("GET", ASK)).toBe(1);
    release();
    await page.until(() => page.all("dialog[data-k=pile]").length === 1);
    expect(page.$(BAR).hasAttribute("aria-busy")).toBe(false);
    expect(page.asked("GET", ASK)).toBe(1);
  });

  it("asks nothing about the earlier source's pile once he picks another, and the new one's bar asks", async () => {
    p = await open("/insights/kinds", () => {}, BAR);
    const page = p;
    const release = hold("GET", ASK);
    press(page);
    await page.until(() => page.$(BAR).getAttribute("aria-busy") === "true");
    await click([...page.$("[role=tablist][aria-label=Postings]").querySelectorAll<HTMLElement>("[role=tab]")].at(-1)!);
    await page.until(() => !page.$(BAR).hasAttribute("aria-busy"));
    release();
    await page.idle();
    expect(page.all("dialog[data-k=pile]")).toHaveLength(0);
    press(page);
    await page.until(() => page.all("dialog[data-k=pile]").length === 1);
    const asked = page.requests.filter(([, path]) => path.startsWith(ASK)).map(([, path]) => path);
    expect(asked).toHaveLength(2);
    expect(asked[0]).not.toContain("added_by");
    expect(asked[1]).toContain("added_by=");
  });
});
