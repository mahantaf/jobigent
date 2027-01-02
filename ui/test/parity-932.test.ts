// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, the workspace and Add; docs/console/parity.md,
// What is missing, F2; issue 932), in jsdom: what the classic console did on Tonight's row, in the workspace and in
// Add that Proof lacked. The check word after the fit and No score; "Asking for fixes"; a submit's line and Live view on
// its row; the knockout and Tailor anyway; Skip beside a tailor in motion; Record as sent asking the day; the Priority
// tag's hover and a listed company's page with no server fill; the tailor's warning; the night that takes nothing and
// Turn it on; the chain's line with the tailor's estimate; Revise on a page with no review; Cancel last in the
// workspace's menu and Postings' Cancel asking Tonight's question; the form search's waiting line and a failed
// search's sentence; and Remove on a question the user added. Recorded fixtures, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { act, createElement as h, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import { CHAIN_LINE, chainLine } from "../src/add/rules";
import { PRIORITY_HOVER } from "../src/kit/Marks";
import { currentToast } from "../src/kit/Toast";
import { LaneSection } from "../src/pages/tonight/Lanes";
import {
  ASKING_FIXES, type Lane, NIGHT_POLLER_ON, type Nightly, type Row, TAILOR_ANYWAY, type TonightRead, checkWord,
  nightNothing, rowView,
} from "../src/pages/tonight/model";
import { type Drawn } from "../src/pages/tonight/moves";
import { NightNothing } from "../src/pages/tonight/NightlyRun";
import { LIVE_OPENS, RowsContext, type Rows } from "../src/pages/tonight/RowActions";
import { cancelTitle, skippable, stepOf, today } from "../src/pages/tonight/rows";
import { Header, pageCancelable } from "../src/pages/workspace/Header";
import { type Fill, useFill } from "../src/pages/workspace/FillBar";
import { BY_HAND_LINE, WATCH_HERE, byHandHead, headWithFill } from "../src/pages/workspace/fill";
import { FormLine, LOOKING_LINE } from "../src/pages/workspace/FormLine";
import { FormTab } from "../src/pages/workspace/FormTab";
import { type Read, headOf } from "../src/pages/workspace/model";
import { CHANGE_LABEL, FIXES_HEAD, nothingToTick, stateOf, takesWords } from "../src/pages/workspace/revise";
import { ReviseTab } from "../src/pages/workspace/ReviseTab";
import full from "../sample/tonight.json";
import actions from "../sample/tonight@actions.json";
import working from "../sample/applications.{application_id}@working.json";
import fillSearch from "../sample/applications.{application_id}@fill-search.json";
import fillGreenhouse from "../sample/applications.{application_id}@fill-greenhouse.json";
import submitQueued from "../sample/applications.{application_id}@submit-queued.json";
import formFull from "../sample/applications.{application_id}@form-full.json";
import noReview from "../sample/applications.{application_id}@revise-no-review.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const READ = actions as unknown as TonightRead;
const FULL = full as unknown as TonightRead;
const R = (x: unknown) => x as unknown as Read;

function rowOf(read: TonightRead, id: number): Row {
  for (const lane of ["ready", "almost", "moving", "to_tailor", "to_look"] as const) {
    const row = read[lane].find((r) => r.id === id);
    if (row) return row;
  }
  throw new Error(`no row ${id}`);
}

let root: Root | null = null;
let box: HTMLElement | null = null;
let where = "";
let state: unknown = null;

function Where() {
  const location = useLocation();
  where = location.pathname;
  state = location.state;
  return null;
}

function draw(element: ReactElement, rows: Partial<Rows> = {}): HTMLElement {
  box = document.createElement("div");
  box.id = "view";
  document.body.append(box);
  root = createRoot(box);
  const value: Rows = { skip: async () => {}, asked: new Set(), stop: () => {}, onGone: () => {}, onArrived: () => {}, ...rows };
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(MemoryRouter, { initialEntries: ["/tonight"] },
                             h(RowsContext.Provider, { value }, element), h(Where)))));
  return box;
}

function lane(name: Lane, rows: readonly Row[], value: Partial<Rows> = {}): HTMLElement {
  const drawn: Drawn[] = rows.map((row) => ({ key: String(row.id), row, leaving: false, arriving: false, landed: false }));
  return draw(h(LaneSection, { lane: name, rows: drawn, filled: { at: "add" }, jobs: new Map() }), value);
}

function stubFetch(reply: (url: string, method: string) => [number, unknown] = () => [200, { ok: true }]) {
  const sent: [string, string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    sent.push([url, method, init.body === undefined ? undefined : JSON.parse(String(init.body))]);
    const [status, body] = reply(url, method);
    return new Response(JSON.stringify(body), { status });
  }));
  return sent;
}

async function settle(): Promise<void> {
  for (let i = 0; i < 8; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
}

function buttons(el: ParentNode): string[] {
  return [...el.querySelectorAll<HTMLButtonElement>("button")].map((b) => b.textContent!.trim());
}

function click(el: ParentNode, label: string): void {
  const button = [...el.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent!.trim() === label);
  if (!button) throw new Error(`no button ${label}: ${buttons(el).join(", ")}`);
  act(() => button.click());
}

const posts = (sent: [string, string, unknown][]) => sent.filter(([, m]) => m !== "GET");

afterEach(() => {
  act(() => root?.unmount());
  box?.remove();
  document.querySelectorAll("[data-layer], dialog, [role=menu]").forEach((el) => el.remove());
  root = null;
  box = null;
  vi.unstubAllGlobals();
});

// --------------------------------------------------------------- Tonight's row

describe("Tonight's row", () => {
  it("says the check word after the fit and after No score, and No score for a model's reply with none", () => {
    const base = rowOf(READ, 1311);
    expect(checkWord({ unchecked_because: "nothing_to_check", evidence_read: "unchecked" })).toBe("Nothing to check");
    expect(checkWord({ unchecked_because: "off", evidence_read: "unchecked" })).toBe("Check off");
    expect(checkWord({ unchecked_because: null, evidence_read: "unchecked" })).toBe("unchecked");
    expect(checkWord({ unchecked_because: null, evidence_read: "checked" })).toBeNull();
    const rows: Row[] = [
      { ...base, id: 1, triage_score: 74, unchecked_because: null, evidence_read: "unchecked" },
      { ...base, id: 2, triage_score: null, unchecked_because: "nothing_to_check", evidence_read: "unchecked" },
      { ...base, id: 3, triage_score: 80, unchecked_because: "off", evidence_read: null },
      { ...base, id: 4, triage_score: 81, unchecked_because: null, evidence_read: "checked" },
    ];
    const el = lane("to_tailor", rows);
    const at = (id: number) => el.querySelector<HTMLElement>(`[data-row="${id}"] .tn-trk`)!.textContent!;
    expect(at(1)).toContain("74%");
    expect(at(1)).toMatch(/unchecked$/);
    expect(at(2)).toBe("No score Nothing to check");
    expect(at(3)).toMatch(/80% Check off$/);
    expect(el.querySelector(`[data-row="4"] [data-check]`)).toBeNull();
    const page = lane("almost", [{ ...rowOf(READ, 1203), unchecked_because: "nothing_to_check", triage_score: null }]);
    expect(page.querySelector("[data-fit]")!.textContent).toBe("No score Nothing to check");
  });

  it("words a review that only asks for the page's fixes as Asking for fixes", () => {
    const base = rowOf(READ, 1211);
    const row: Row = { ...base, review_job_asking: true, review_job_overnight: false, review_job_state: "running",
                      pending_job: { ...base.pending_job!, state: "running" } };
    const busy = rowView(row).busy!;
    expect(JSON.stringify(busy)).toContain(ASKING_FIXES);
    expect(JSON.stringify(busy)).not.toContain("Reviewing");
    expect(JSON.stringify(rowView({ ...row, review_job_asking: false }).busy)).toContain("Reviewing");
  });

  it("a submit queued or running shows its line and Live view, which opens the workspace's live view", () => {
    const row: Row = { ...rowOf(READ, 1202), submit_said: "Submit queued", submit_live: true };
    const view = rowView(row);
    expect(view.queued).toBe("Submit queued");
    expect(view.live).toBe(true);
    expect(view.button).toBeNull();
    const el = lane("moving", [row]);
    expect(el.querySelector("[data-queued]")!.textContent).toBe("Submit queued");
    act(() => el.querySelector<HTMLButtonElement>("[data-live-view]")!.click());
    expect(where).toBe(`/page/${row.application_id}/form`);
    expect(state).toEqual(LIVE_OPENS);
    expect(rowView(rowOf(READ, 1202)).live).toBeUndefined();
  });

  it("offers Live view only while there is one to see: none for a submit parked, or in a window on his Mac", () => {
    for (const said of ["Submit is waiting in Needs you", "A window is open on your Mac."]) {
      const row: Row = { ...rowOf(READ, 1202), submit_said: said, submit_live: false };
      expect(rowView(row).queued).toBe(said);
      expect(rowView(row).live).toBe(false);
      const el = lane("moving", [row]);
      expect(el.querySelector("[data-queued]")!.textContent).toBe(said);
      expect(el.querySelector("[data-live-view]")).toBeNull();
      act(() => root!.unmount());
      box!.remove();
    }
  });

  it("a knockout: its tag with each reason on hover, and Tailor anyway asking first", async () => {
    stubFetch(() => [200, {}]);
    const knockout = { items: [{ why: "Needs 8 years", quote: "8+ years of Go" }], skipped: null };
    const row: Row = { ...rowOf(READ, 1311), knockout, state: "triaged" };
    expect(rowView(row).button).toBe(TAILOR_ANYWAY);
    expect(stepOf(row, rowView(row))).toEqual({ does: "anyway" });
    expect(rowView({ ...row, knockout: { ...knockout, skipped: "2026-12-01" } }).button).toBe("Tailor");
    const el = lane("to_tailor", [row]);
    expect(el.querySelector("[data-knockout] .tag")!.textContent).toBe("knockout");
    expect(el.querySelector<HTMLElement>("[data-knockout] .tag")!.title).toBe('Needs 8 years: "8+ years of Go"');
    expect(buttons(el)).toContain("Skip");
    click(el, TAILOR_ANYWAY);
    await settle();
    const ask = document.querySelector<HTMLElement>("[data-k=ask]")!;
    expect(ask.querySelector("h2")!.textContent).toBe("Tailor Halcyon Freight, " + row.title + " anyway?");
    expect(ask.textContent).toContain('Needs 8 years: "8+ years of Go"');
  });

  it("offers Skip beside a tailor queued, waiting for the night or running, as beside Tailor", () => {
    const running = rowOf(READ, 1207);
    expect(skippable(rowView(running), running)).toBe(true);
    const queued: Row = { ...running, tailor_job_state: "queued", pending_job: { ...running.pending_job!, state: "queued" } };
    expect(skippable(rowView(queued), queued)).toBe(true);
    const night: Row = { ...queued, pending_job: { ...queued.pending_job!, night: true, night_said: "Waiting for the night run" } };
    expect(skippable(rowView(night), night)).toBe(true);
    expect(skippable(rowView(rowOf(READ, 1213)), rowOf(READ, 1213))).toBe(false);   // a triage, not a tailor
    expect(skippable(rowView(rowOf(READ, 1203)), rowOf(READ, 1203))).toBe(false);   // a page
    const skipped: number[] = [];
    const el = lane("moving", [running, queued].map((r, i) => ({ ...r, id: 900 + i })),
                    { skip: async (r) => { skipped.push(r.id); } });
    for (const id of [900, 901]) {
      act(() => el.querySelector<HTMLButtonElement>(`[data-row="${id}"] [data-skip]`)!.click());
    }
    expect(skipped).toEqual([900, 901]);
  });

  it("Record as sent from a row asks the day, today by default, and sends the day chosen", async () => {
    const sent = stubFetch(() => [200, {}]);
    const el = lane("ready", [rowOf(READ, 1209)]);
    act(() => el.querySelector<HTMLButtonElement>("[data-row='1209'] [data-k=row-menu]")!.click());
    act(() => document.querySelector<HTMLElement>("[role=menu] [data-item=record]")!.click());
    await settle();
    const dialog = document.querySelector<HTMLElement>("[data-k=sent-on]")!;
    expect(dialog.querySelector("h2")!.textContent).toBe("Record as sent: Meridian Rail");
    const day = dialog.querySelector<HTMLInputElement>("input[type=date]")!;
    expect(day.value).toBe(today());
    expect(posts(sent)).toEqual([]);                      // nothing goes before the user's click
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(day, "2026-12-01");
      day.dispatchEvent(new Event("input", { bubbles: true }));
    });
    click(dialog, "Record as sent");
    await settle();
    expect(posts(sent)).toEqual([["/api/applications/309/sent", "POST", { date: "2026-12-01" }]]);
    expect(currentToast()?.text).toBe("Recorded as sent.");
  });

  it("the Priority tag says what the by-hand list means on hover, and a listed company's page row offers Questions", () => {
    const listed = rowOf(FULL, 1202);
    expect(listed.by_hand_priority).toBe(1);
    const el = lane("ready", [listed]);
    const tag = el.querySelector<HTMLElement>(".tag.prio")!;
    expect(tag.textContent).toBe("Priority 1");
    expect(tag.title).toBe(PRIORITY_HOVER);
    expect(PRIORITY_HOVER).toBe("On your by-hand list: you apply yourself; its form questions are drafted, and the pipeline "
      + "never fills its form");
    expect(el.querySelector("[data-row='1202'] .tn-links")!.textContent).toContain("Questions");
  });

  it("draws the tailor's warning where the row's review shows, whole, as text", () => {
    const warning = "The page runs <b>long</b> & one bullet is cut.";
    const el = lane("almost", [{ ...rowOf(READ, 1203), tailor_warning: warning }, { ...rowOf(READ, 1210), tailor_warning: null }]);
    const line = el.querySelector<HTMLElement>("[data-row='1203'] [data-warning]")!;
    expect(line.textContent).toBe(`Warning: ${warning}`);
    expect(line.title).toBe(warning);
    expect(line.querySelector("b")).toBeNull();
    expect(el.querySelector("[data-row='1210'] [data-warning]")).toBeNull();
  });
});

// --------------------------------------------------------------- the night that takes nothing

describe("the night that takes nothing", () => {
  const night = (tonight: Partial<Nightly["tonight"]>, on = true): Nightly =>
    ({ ...FULL.tonight, on, tonight: { ...FULL.tonight.tonight, waiting: 0, postings: 0, poller: 37, night_poller: false, ...tonight } });

  it("its card while on and taking nothing, Turn it on through Settings, and none while the night takes something", async () => {
    expect(nightNothing(night({}))!.turnOn).toBe(true);
    expect(nightNothing(night({ poller: 0 }))!.turnOn).toBe(false);
    expect(nightNothing(night({ postings: 3 }))).toBeNull();
    expect(nightNothing(night({ waiting: 2 }))).toBeNull();
    expect(nightNothing(night({ night_poller: true }))).toBeNull();
    expect(nightNothing(night({}, false))).toBeNull();
    const sent = stubFetch(() => [200, {}]);
    const el = draw(h(NightNothing, { nightly: night({}) }));
    const card = el.querySelector<HTMLElement>("[data-night-nothing]")!;
    expect(card.querySelector("h3")!.textContent).toBe("Tonight takes nothing");
    expect(card.textContent).toContain("the poller's 37 new postings wait for night_poller, which is off.");
    click(card, "Turn it on");
    await settle();
    expect(posts(sent)).toEqual([["/api/settings/night_poller", "PUT", { value: true }]]);
    expect(currentToast()?.text).toBe(NIGHT_POLLER_ON);
    act(() => root!.unmount());
    box!.remove();
    const none = draw(h(NightNothing, { nightly: night({ poller: 0 }) }));
    expect(none.querySelector("[data-night-nothing]")!.textContent).toContain("nothing to take: no posting is waiting.");
    expect(buttons(none)).toEqual([]);
  });
});

// --------------------------------------------------------------- Add

describe("Add's chain question", () => {
  it("names the tailor's estimate where there is one, and never a made-up number", () => {
    const tailor = { n: 12, cost: 0.78, low: 0.66, high: 0.9, seconds: 170, noun_said: "tailor", nouns_said: "tailors" };
    expect(chainLine(tailor as never)).toBe(
      `${CHAIN_LINE} The tailor: $0.66 to $0.90, from the middle half of your last 12 tailors. About 3 minutes.`);
    expect(chainLine({ ...tailor, n: 0, low: null, high: null, cost: null, seconds: null } as never)).toBe(CHAIN_LINE);
    expect(chainLine(undefined)).toBe(CHAIN_LINE);
  });
});

// --------------------------------------------------------------- the workspace

function drawPage(element: ReactElement): HTMLElement {
  box = document.createElement("div");
  document.body.append(box);
  root = createRoot(box);
  act(() => root!.render(h(QueryClientProvider, { client: makeQueryClient() },
                           h(MemoryRouter, { initialEntries: ["/page/302/review"] }, element, h(Where)))));
  return box;
}

const headerOf = (read: Read) => h(Header, { read, back: { label: "Tonight", go: () => {} }, openTab: () => {},
                                              openNext: () => {}, openPosting: () => {} });

describe("the workspace", () => {
  it("Revise on a page with no review is the change box alone, asks first and sends his words", async () => {
    const read = R(noReview);
    expect(read.fixes.refused).toBe("no_review");
    expect(stateOf(read, read.fixes, false)).toEqual({ state: "open" });
    expect(takesWords(read.fixes)).toBe(true);
    expect(nothingToTick(read.fixes)).toBeNull();
    const el = drawPage(h(ReviseTab, { read }));
    expect(el.querySelector("textarea")).not.toBeNull();
    expect(el.textContent).toContain(CHANGE_LABEL);
    expect(el.textContent).not.toContain(FIXES_HEAD);
    expect(el.textContent).not.toContain("Nothing to tick");
    const sent = stubFetch((url) => (url.endsWith("/api/estimates")
      ? [200, { revise_resume: { n: 5, cost: 0.2, low: 0.18, high: 0.25, seconds: 120, noun_said: "revise", nouns_said: "revises" } }]
      : url.endsWith("/api/activity") ? [200, { budget: { spent: 1, ceiling: 10 } }] : [200, { ok: true }]));
    const area = el.querySelector<HTMLTextAreaElement>("textarea")!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area, "Lead with the deploy tool.");
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
    act(() => el.querySelector<HTMLButtonElement>("[data-send-revise]")!.click());
    await settle();
    expect(posts(sent)).toEqual([]);                                 // asked first
    const ask = document.querySelector<HTMLElement>("[data-k=ask], dialog[open]")!;
    click(ask, "Revise");
    await settle();
    const [[path, method, body]] = posts(sent) as [[string, string, Record<string, unknown>]];
    expect([path, method]).toEqual(["/api/revise", "POST"]);
    expect(body.change).toBe("Lead with the deploy tool.");
    expect(body.fixes).toEqual([]);
  });

  it("the menu: Cancel last after a line for the page's job, Tonight's question, Stopping once asked", async () => {
    const read = R(working);
    expect(pageCancelable(read)).toEqual({ id: 41, kind: "review_resume", said: "review", running: true, stopping: false });
    expect(pageCancelable({ jobs: [{ ...read.jobs[0]!, kind: "fill_application", kind_said: "form fill" }] })).toBeNull();
    expect(pageCancelable({ jobs: [] })).toBeNull();
    const sent = stubFetch(() => [200, { id: 41, state: "running" }]);
    const el = drawPage(headerOf(read));
    act(() => el.querySelector<HTMLButtonElement>("[data-k=ws-menu]")!.click());
    const items = [...document.querySelectorAll<HTMLElement>("[role=menu] [role=menuitem]")];
    expect(items.at(-1)!.textContent).toBe("Cancel");
    expect(document.querySelector("[role=menu] [role=separator], [role=menu] hr, [role=menu] .menu-line")).not.toBeNull();
    act(() => items.at(-1)!.click());
    await settle();
    const dialog = document.querySelector<HTMLElement>("[data-k=cancel]")!;
    expect(dialog.querySelector("h2")!.textContent).toBe("Cancel the review job for Larkspur Health?");
    expect(dialog.querySelector("[data-billed]")!.textContent).toBe("The model call already running finishes and is billed.");
    expect(buttons(dialog)).toEqual(expect.arrayContaining(["Keep it running", "Cancel job"]));
    click(dialog, "Cancel job");
    await settle();
    expect(posts(sent)).toEqual([["/api/jobs/41/cancel", "POST", {}]]);
    expect(currentToast()?.text).toBe("Stopping after the current model call.");
    act(() => el.querySelector<HTMLButtonElement>("[data-k=ws-menu]")!.click());
    await settle();
    const last = [...document.querySelectorAll<HTMLElement>("[role=menu]:not(.out) [role=menuitem]")].at(-1)!;
    expect(last.textContent).toBe("Stopping");
    expect(last.getAttribute("aria-disabled")).toBe("true");
  });

  it("Cancel is offered for the job queued beside a running form fill, which no Cancel stops", () => {
    const job = R(working).jobs[0]!;
    const fill = { ...job, id: 50, kind: "fill_application", kind_said: "form fill", state: "running" } as typeof job;
    const review = { ...job, id: 49, state: "queued" } as typeof job;
    const picked = { id: 49, kind: "review_resume", said: "review", running: false, stopping: false };
    expect(pageCancelable({ jobs: [fill, review] })).toEqual(picked);
    expect(pageCancelable({ jobs: [review, fill] })).toEqual(picked);
    expect(pageCancelable({ jobs: [{ ...fill, state: "queued" } as typeof job] })?.id).toBe(50);   // not started: it stops
    expect(pageCancelable({ jobs: [fill] })).toBeNull();
  });

  it("the live view's mark leaves the address's state once it has opened, and the page it came from stays", () => {
    let seen: Fill | null = null;
    const Bar = ({ read }: { read: Read | undefined }) => {
      seen = useFill(read, 302, () => {});
      return null;
    };
    const client = makeQueryClient();
    box = document.createElement("div");
    document.body.append(box);
    root = createRoot(box);
    const at = (read: Read | undefined) => act(() => root!.render(h(QueryClientProvider, { client },
      h(MemoryRouter, { initialEntries: [{ pathname: "/page/302/form", state: LIVE_OPENS }] }, h(Bar, { read }), h(Where)))));
    at(undefined);
    expect(state).toEqual(LIVE_OPENS);                               // not opened yet: the mark waits for the read
    expect(seen!.live).toBeNull();
    at(R(submitQueued));
    expect(seen!.live).toEqual({ open: true, start: false, n: 1 });
    expect(where).toBe("/page/302/form");
    expect(state).toEqual({ from: "/tonight" });
    act(() => root!.unmount());
    root = createRoot(box);
    at(R(submitQueued));                                             // the read already here as the page opens
    expect(seen!.live).toEqual({ open: true, start: false, n: 1 });
    expect(state).toEqual({ from: "/tonight" });
  });

  it("Postings' Cancel asks Tonight's question", () => {
    expect(cancelTitle({ said: "triage" }, { company: "Saltmarsh" })).toBe("Cancel the triage job for Saltmarsh?");
  });

  it("a listed company's page offers no server fill: Record as sent in its place and the by-hand line", () => {
    const read = R(fillGreenhouse);
    const theirs = headWithFill(headOf(read), read, null, false);
    expect(theirs.find((b) => b.kind === "filled")!.label).toBe(WATCH_HERE);
    expect(byHandHead(theirs, read)).toEqual(theirs);
    const listed = { ...read, by_hand_priority: 2 } as Read;
    const mine = byHandHead(theirs, listed).find((b) => b.kind === "filled")!;
    expect(mine.label).toBe("Record as sent");
    expect(mine.does).toEqual({ does: "record" });
    stubFetch(() => [200, {}]);
    const el = drawPage(h(FormLine, { read: listed }));
    expect(el.querySelector("[data-by-hand]")!.textContent).toBe(BY_HAND_LINE);
    expect(buttons(el)).not.toContain(WATCH_HERE);
    act(() => root!.unmount());
    box!.remove();
    const head = drawPage(headerOf(listed));
    expect(buttons(head)).toContain("Record as sent");
    expect(buttons(head)).not.toContain(WATCH_HERE);
  });

  it("the form search: its waiting line while it runs, and a failed search's sentence", async () => {
    let answer: (r: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { answer = resolve; })));
    const el = drawPage(h(FormLine, { read: R(fillSearch) }));
    await settle();
    expect(el.querySelector("[data-looking]")!.textContent).toBe(LOOKING_LINE);
    expect(buttons(el)).toContain(WATCH_HERE);                      // the rest stays usable meanwhile
    await act(async () => answer(new Response(JSON.stringify({ detail: "The board didn't answer. Try again later." }),
                                              { status: 502 })));
    await settle();
    expect(el.querySelector("[data-looking]")).toBeNull();
    expect(el.querySelector("[data-form-found-line]")!.textContent).toBe("The board didn't answer. Try again later.");
    expect(el.querySelector("input[type=url]")).not.toBeNull();      // the box to paste a link in
  });

  it("Remove on a question he added sends its delete and says Removed.", async () => {
    const read = R(formFull);
    const his = (read.form.drafted as unknown as { name: string; label: string; his?: boolean }[]).find((d) => d.his)!;
    const sent = stubFetch(() => [200, {}]);
    const el = drawPage(h(FormTab, { read }));
    const remove = el.querySelector<HTMLButtonElement>(`[data-remove="${his.name}"]`)!;
    expect(remove.getAttribute("aria-label")).toBe(`Remove ${his.label}`);
    await act(async () => remove.click());
    await settle();
    expect(posts(sent)).toEqual([[`/api/applications/${read.id}/form/fields/${his.name}`, "DELETE", undefined]]);
    expect(currentToast()?.text).toBe("Removed.");
  });
});
