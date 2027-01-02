// Implements docs/architecture.md §6 (Proof, the new interface: The frame; issue 461): the frame's words worked out
// from GET /api/activity (the spend, the overdraft, the reset in the user's words, what runs now), the user's theme kept per browser
// with every read and write wrapped, and the keys: `?` opens the list, single keys are off while a field has focus.

import { afterEach, describe, expect, it, vi } from "vitest";
import { LIST_KEY, addKeys, handleKey, singleKeysOn, typing } from "../src/frame/keys";
import { KEY, applyPick, readPick, shownTheme, writePick } from "../src/frame/theme";
import { money, overdraftWords, resetWords, share, spentWords, workingDot, workingWords, type Worker } from "../src/frame/words";

const worker: Worker = {
  state: "running", alive: true, claimable: 3, last_started_at: null, paused_until: null, lane: "main", log: "w.log",
  running: [{ id: 1, kind: "tailor_resume", kind_said: "tailor", kind_title_said: "Tailor",
              posting: { id: 7, title: "Software Engineer", company: "Northwind Labs" }, started_at: null, seconds: 4,
              cancel_requested_at: null, company: "Northwind Labs" }],
};

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

describe("the spend's words", () => {
  it("says dollars with cents and the share of the day's limit, a spend past it full", () => {
    expect(money(3.2749)).toBe("$3.27");
    expect(money(0)).toBe("$0.00");
    expect(share({ spent: 3.27, ceiling: 10 })).toBe(33);
    expect(share({ spent: 12, ceiling: 10 })).toBe(100);
    expect(share({ spent: 0, ceiling: 0 })).toBe(0);
    expect(share({ spent: 1, ceiling: 0 })).toBe(100);
    expect(spentWords({ spent: 3.27, ceiling: 10 })).toBe("Spent today: $3.27 of $10.00");
  });

  it("puts the overdraft beside the limit only when there is one", () => {
    expect(overdraftWords({ overdraft: 3 })).toBe("Plus $3.00 for what you start yourself.");
    expect(overdraftWords({ overdraft: 0 })).toBeNull();
  });

  it("says when the day resets, in UTC and in his own time zone", () => {
    expect(resetWords("2026-11-24T00:00:00Z", "America/Los_Angeles")).toBe(
      "The day starts at 00:00 UTC, which is 4:00 PM for you.");
    expect(resetWords("2026-11-24T00:00:00Z", "Asia/Lanternfish")).toBe(
      "The day starts at 00:00 UTC, which is 3:30 AM for you.");
    expect(resetWords("2026-11-24T00:00:00Z", "UTC")).toBe("The day starts at 00:00 UTC, which is 12:00 AM for you.");
    expect(resetWords("not a time")).toBeNull();
  });
});

describe("what runs now", () => {
  it("names the job and its company, or why nothing runs", () => {
    expect(workingWords(worker)).toBe("Tailor: Northwind Labs");
    expect(workingDot(worker)).toBe("busy");
    const idle = { ...worker, state: "idle" as const, running: [] };
    expect(workingWords(idle)).toBe("Nothing is running.");
    expect(workingDot(idle)).toBe("on");
    const paused = { ...idle, state: "paused" as const, paused_until: "2026-11-24T05:00:00Z" };
    expect(workingWords(paused, "America/Los_Angeles")).toBe("Paused until 9:00 PM.");
    expect(workingWords({ ...paused, paused_until: null })).toBe("Paused.");
    expect(workingDot(paused)).toBe("off");
    expect(workingWords({ ...worker, alive: false })).toBe("Nothing runs: the worker is stopped.");
    expect(workingWords({ ...worker, state: "stopped", running: [] })).toBe("Nothing runs: the worker is stopped.");
    const bare = { ...worker, running: [{ ...worker.running[0]!, posting: null, company: null }] };
    expect(workingWords(bare)).toBe("Tailor");
  });
});

describe("the theme", () => {
  it("keeps his pick, and reads only light or dark", () => {
    const kept = new Map<string, string>();
    const storage = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
    expect(readPick(storage)).toBeNull();
    expect(writePick("dark", storage)).toBe(true);
    expect(kept.get(KEY)).toBe("dark");
    expect(readPick(storage)).toBe("dark");
    kept.set(KEY, "purple");
    expect(readPick(storage)).toBeNull();
  });

  it("wraps every read and write: a browser that refuses storage keeps the system's theme", () => {
    const refusing = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("full"); } };
    expect(readPick(refusing)).toBeNull();
    expect(writePick("light", refusing)).toBe(false);
    expect(readPick(null)).toBeNull();
    expect(writePick("light", null)).toBe(false);
  });

  it("sets data-theme from his pick and follows the system's until he picks", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("dark"), addEventListener() {}, removeEventListener() {} }));
    expect(shownTheme()).toBe("dark");
    applyPick("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(shownTheme()).toBe("light");
    applyPick(null);
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(shownTheme()).toBe("dark");
  });
});

describe("the keys", () => {
  const press = (key: string, target: EventTarget = document.body, init: KeyboardEventInit = {}) => {
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init });
    Object.defineProperty(event, "target", { value: target });
    return event;
  };

  it("opens the list on ?, and runs a page's key while the page holds it", () => {
    const open = vi.fn();
    expect(handleKey(press("?"), open)).toBe(true);
    expect(open).toHaveBeenCalledTimes(1);
    const run = vi.fn();
    const remove = addKeys([{ shown: ["J"], does: "Next item", keys: ["j", "J"], run }]);
    expect(handleKey(press("j"), open)).toBe(true);
    expect(run).toHaveBeenCalledTimes(1);
    remove();
    expect(handleKey(press("j"), open)).toBe(false);
    expect(LIST_KEY.shown).toEqual(["?"]);
  });

  it("turns single keys off while a field has focus, a dialog is open, or Ctrl, Cmd or Alt is held", () => {
    const input = document.createElement("input");
    const area = document.createElement("textarea");
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    document.body.append(input, area, editable);
    expect(typing(input) && typing(area)).toBe(true);
    expect(typing(document.createElement("button"))).toBe(false);
    const open = vi.fn();
    expect(handleKey(press("?", input), open)).toBe(false);
    expect(handleKey(press("?", area), open)).toBe(false);
    expect(singleKeysOn(press("?", document.body, { ctrlKey: true }))).toBe(false);
    expect(singleKeysOn(press("?", document.body, { metaKey: true }))).toBe(false);
    expect(singleKeysOn(press("?", document.body, { altKey: true }))).toBe(false);
    const dialog = document.createElement("dialog");
    dialog.setAttribute("open", "");
    document.body.append(dialog);
    expect(singleKeysOn(press("?"))).toBe(false);
    dialog.remove();
    expect(singleKeysOn(press("?"))).toBe(true);
    expect(open).not.toHaveBeenCalled();
  });
});
