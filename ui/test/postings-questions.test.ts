// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; docs/console/postings.md),
// in jsdom: a row's Questions opens the drawer at Form questions, scrolled to and focused, and pressed again while that
// drawer is open brings the user back to it; a refresh of the read alone never does (issue 1611).

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Page, fixture, open } from "./harness";

const FORM = ".drawer [data-part=form]";
const QUESTIONS = "[data-row='1408'] [data-link=questions]";
let page: Page | null = null;

afterEach(() => {
  page?.close();
  page = null;
  vi.restoreAllMocks();
});

describe("Questions on a row", () => {
  it("scrolls to Form questions and focuses it each time it is pressed, the drawer open or not", async () => {
    const p = page = await open("/postings", (s) => {
      s.answer("GET", "/api/postings/1408", { ...fixture<object>("/api/postings/{posting_id}"), id: 1408, page_application_id: 408 });
    });
    const scrolled = vi.spyOn(HTMLElement.prototype, "scrollIntoView");
    const times = () => scrolled.mock.contexts.filter((el) => (el as Element).matches(FORM)).length;
    const heading = () => p.$(`${FORM} h3`);
    act(() => p.$(QUESTIONS).click());
    await p.until(() => times() === 1 && document.activeElement === heading());

    act(() => p.$(".drawer button").focus());
    const asked = p.asked("GET", "/api/applications/408");
    act(() => { window.dispatchEvent(new Event("visibilitychange")); });         // a refresh of the read
    await p.until(() => p.asked("GET", "/api/applications/408") > asked);
    await p.idle();
    expect(document.activeElement).not.toBe(heading());

    act(() => p.$(QUESTIONS).click());
    await p.until(() => document.activeElement === heading());
    expect(times()).toBe(2);
  });
});
