// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md; issue 476, moved out of the
// browser by issue 1109), in jsdom on the page harness (ui/test/harness.ts), Add mounted as the frame mounts it: the
// address that opens Add on its tab with its link and name; each tab's requests and refusals, nothing sent when one is
// refused; Tonight sent with no question and Now asked first with the price; a posting the poller found asked first from
// the API's 409; the 409's matches with Add anyway, Move to front and Unarchive; a reply whose triage was already
// pending; Tonight's option from Activity's night, off, with no budget and unread; the poller paused; and the draft kept
// until an add takes it. What only a browser shows, the Add button in the rail and the top bar and focus back on it, the
// phone's sheet, motion check 10, nothing sideways and axe, stays in tests/ui/test_add.py.
//
// The replies of POST /api/ingest, /api/companies, /api/poll, /api/tailor and the link's check have no model in the
// contract (schema.ts types them `unknown`), so ui/sample/ can hold only their refusals; their successes are REPLIES
// below, each the shape §5 gives (docs/console/add.md, Fixtures).

import { afterEach, describe, expect, it } from "vitest";
import { type Page, button, click, fill, open } from "./harness";

type Json = Record<string, any>;              // eslint-disable-line @typescript-eslint/no-explicit-any
const CHOSEN_TAB = "[data-k=add] [role=tablist][aria-label='What to add'] [role=tab][aria-selected=true]";
const LONG_JD = "Build and run the services behind our product. ".repeat(6) + "Requirements: Python, SQL and five years of backend work.";
const HINT = "[data-pane=posting] .field .hint";
const URL_FIELD = "[data-pane=posting] input[type=url]";
const LINK = "https://job-boards.greenhouse.io/northwind/jobs/7712";

const CHECKS: Record<string, Json> = {
  posting: { kind: "posting", kind_said: null, ats: "greenhouse" },
  board: { kind: "board", kind_said: "That's a company's job board, not one posting. Use Add company to follow it.", ats: "greenhouse" },
  linkedin: { kind: "linkedin", ats: null,
              kind_said: "LinkedIn can't be read. Paste the job description too, or use the company's link behind Apply." },
  other: { kind: "other", kind_said: "This site can't be read. Paste the job description too.", ats: null },
};
const READ = { state: "reading", said: "Reading the page", reason: null, field: null, job_id: 501, link: LINK };
const REPLIES: Record<string, Json> = {
  pasted: { job_id: null, posting_id: 77, created: true, blocked: null, when: null },
  link: { job_id: 501, posting_id: 78, created: true, when: "now", link_read: READ },
  "link-tonight": { job_id: 502, posting_id: 78, created: true, when: "tonight", tonight: "2026-11-24T06:00:00Z", link_read: READ },
  waiting: { job_id: 90, posting_id: 38, created: false, pending: "waiting", when: "now",
             pending_said: "Already being triaged: it waits for the night's batch." },
  lift: { job_id: 92, pending: "queued" },
  company: { job_id: 93 },
  poll: { job_id: 94 },
  tailor: { job_id: 95, posting_id: 79, created: true },
};

let p: Page | null = null;
afterEach(() => {
  p?.close();
  p = null;
  window.localStorage.clear();
});

async function adding(tab = "posting", setup: (p: Page) => void = () => {}, extra = ""): Promise<Page> {
  p = await open(`/tonight?add=${tab}${extra}`, setup, "[data-k=add] .dlg-head");
  return p;
}

const said = (selector: string) => (document.querySelector(selector)?.textContent ?? "").trim();
const fields = () => [...document.querySelectorAll<HTMLInputElement>("[data-fields] input")];
const sentTo = (page: Page, method: string, path: string) => page.sent(method, path).map(([, , body]) => body as Json);
const hour = new Date("2026-11-24T06:00:00Z").toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });

async function checked(page: Page, kind: string, url: string, line?: string): Promise<void> {
  page.answer("GET", "/api/ingest/check", CHECKS[kind]);
  await fill(URL_FIELD, url);
  if (line !== undefined) await page.until(() => said(HINT) === line);
}

async function toast(page: Page): Promise<string> {
  await page.until(() => document.querySelector("[data-toasts] .toast") !== null);
  return said("[data-toasts] .toast:last-child");
}

async function gone(page: Page, selector: string): Promise<void> {
  await page.until(() => document.querySelector(selector) === null);
}

describe("the address", () => {
  it("opens Add on its tab with the link and the name in it, and Escape takes it out of the address", async () => {
    const page = await adding("posting", (pg) => pg.answer("GET", "/api/ingest/check", CHECKS.posting),
                              `&url=${encodeURIComponent(LINK)}`);
    expect(said(CHOSEN_TAB)).toBe("Posting");
    expect(page.$(URL_FIELD).getAttribute("value") ?? (page.$(URL_FIELD) as HTMLInputElement).value).toBe(LINK);
    await page.until(() => said(HINT).startsWith("Greenhouse posting"));
    await page.go(`/tonight?add=company&name=Ghostco&url=${encodeURIComponent("https://ghost.co/careers")}`);
    await page.until(() => said(CHOSEN_TAB) === "Company");
    const inputs = [...document.querySelectorAll<HTMLInputElement>("[data-pane=company] input")];
    expect([inputs[0]!.value, inputs[1]!.value]).toEqual(["Ghostco", "https://ghost.co/careers"]);
    expect(said("[data-k=add] .dlg-foot [data-go]")).toBe("Add the company");
    await page.go("/tonight?add=poll");
    await page.until(() => said(CHOSEN_TAB) === "Poll");
  });
});

describe("the Posting tab", () => {
  it("the link's check and its lines", async () => {
    const page = await adding();
    expect(said(HINT)).toMatch(/^Greenhouse, Lever and Ashby links work on their own/);
    await checked(page, "posting", "https://example.com/posting", "Greenhouse posting: read from the board, no description needed.");
    for (const kind of ["board", "linkedin", "other"]) await checked(page, kind, `https://example.com/${kind}`, CHECKS[kind]!.kind_said);
    expect(document.querySelectorAll("[data-follow]")).toHaveLength(0);
    await checked(page, "board", "https://job-boards.greenhouse.io/northwind");
    await page.until(() => document.querySelector("[data-follow]") !== null);   // a board: follow it on the Company tab
  });

  // Apart from the lines above: each link checked waits out Add's typing delay, and seven in one test took half its 5 s
  // on an idle machine (issue 1498).
  it("the refusals before anything is sent, and a board's link followed on the Company tab", async () => {
    const page = await adding();
    await checked(page, "linkedin", "https://www.linkedin.com/jobs/view/123", CHECKS.linkedin!.kind_said);
    await click("[data-k=add] [data-go]");                                  // LinkedIn with no text: refused, nothing sent
    await page.until(() => said("[data-k=add] [data-error]") === CHECKS.linkedin!.kind_said);
    await fill("[data-pane=posting] textarea", "Too short.");               // the next key clears it
    await gone(page, "[data-k=add] [data-error]");
    await page.until(() => said(HINT) === "The link is kept for reference. Triage reads your text.");
    expect(fields()).toHaveLength(3);                                        // Company, Title and Location offered
    await click("[data-k=add] [data-go]");
    expect(said("[data-k=add] [data-error]")).toBe("Company and Title are needed with a pasted description.");
    await fill(fields()[0]!, "Northwind Labs");
    await fill(fields()[1]!, "Software Engineer, Platform");
    await click("[data-k=add] [data-go]");
    expect(said("[data-k=add] [data-error]")).toBe("Paste the whole posting, qualifications included.");
    expect(page.sent("POST", "/api/ingest")).toEqual([]);                  // a refused add is never sent
    await checked(page, "board", "https://job-boards.greenhouse.io/northwind");
    await page.until(() => document.querySelector("[data-follow]") !== null);
    await click("[data-follow]");
    expect(said(CHOSEN_TAB)).toBe("Company");
    expect(document.querySelectorAll<HTMLInputElement>("[data-pane=company] input")[1]!.value)
      .toBe("https://job-boards.greenhouse.io/northwind");
  });

  it("a Tonight add is sent with no question and says what happens; the draft goes with it", async () => {
    const page = await adding();
    const tabs = [...document.querySelectorAll<HTMLElement>("[data-k=add] .add-when [role=tab]")];
    await page.until(() => tabs[0]!.textContent === `Tonight, from ${hour}`);
    expect(tabs[0]!.getAttribute("aria-selected")).toBe("true");
    expect(said("[data-when-hint]")).toMatch(/^In the night's batch at half price, inside tonight's \$6\.00\./);
    expect(said("[data-when-hint]")).toContain("checked only for the two hard stops");
    page.answer("POST", "/api/ingest", REPLIES.pasted);
    await checked(page, "other", "https://jobs.example.com/42");
    await fill("[data-pane=posting] textarea", LONG_JD);
    await page.until(() => fields().length === 3);
    await fill(fields()[0]!, "Northwind Labs");
    await fill(fields()[1]!, "Software Engineer, Platform");
    await fill(fields()[2]!, "Remote, US");
    const before = page.asked("GET", "/api/tonight");
    await click("[data-k=add] [data-go]");
    await gone(page, "[data-k=add]");
    expect(document.querySelectorAll("[data-k=add-ask]")).toHaveLength(0);  // a Tonight add asks nothing
    expect(sentTo(page, "POST", "/api/ingest")).toEqual([{ url: "https://jobs.example.com/42", jd_text: LONG_JD.trim(),
      company_name: "Northwind Labs", title: "Software Engineer, Platform", location: "Remote, US", when: "tonight" }]);
    expect(await toast(page)).toMatch(new RegExp(`^Added\\. Tonight's run reads it from ${hour}\\. It shows under In motion on Tonight\\.`));
    await page.until(() => page.asked("GET", "/api/tonight") > before);      // Tonight read again after the add
    await page.go("/tonight?add=posting");                                  // the draft went with the add
    await page.until(() => document.querySelector(URL_FIELD) !== null);
    expect((page.$(URL_FIELD) as HTMLInputElement).value).toBe("");
    page.answer("POST", "/api/ingest", REPLIES["link-tonight"]);
    await checked(page, "posting", LINK);
    await page.until(() => said(HINT).startsWith("Greenhouse"));
    await click("[data-k=add] [data-go]");
    await gone(page, "[data-k=add]");
    expect(sentTo(page, "POST", "/api/ingest").at(-1)).toEqual({ url: LINK, when: "tonight" });
    await page.until(() => said("[data-toasts] .toast").startsWith(`Added. It is read from its board now and triaged tonight from ${hour}.`));
  });

  it("Now asks first with the price, and the choice goes back to Tonight", async () => {
    const page = await adding();
    await checked(page, "posting", LINK);
    await page.until(() => said(HINT).startsWith("Greenhouse"));
    await click([...document.querySelectorAll<HTMLElement>("[data-k=add] .add-when [role=tab]")].find((t) => t.textContent === "Now")!);
    await page.until(() => said("[data-when-hint]") === "Now reads it at once, at the full price. It asks first, with the price.");
    await click("[data-k=add] [data-go]");
    await page.until(() => document.querySelector("[data-k=add-ask] [data-estimate]") !== null);
    expect(said("[data-k=add-ask] h2")).toBe("Add this posting and triage it now?");
    expect(said("[data-k=add-ask] [data-go]")).toBe("Add and triage");
    const words = said("[data-k=add-ask]");
    expect(words).toContain("Triage, then a tailored page and its review if it's worth applying.");
    expect(words).toContain("Today so far: $3.27 of $10.00.");
    expect(page.sent("POST", "/api/ingest")).toEqual([]);                  // Now sends nothing before it asks
    page.answer("POST", "/api/ingest", REPLIES.link);
    await click("[data-k=add-ask] [data-go]");
    await gone(page, "[data-k=add]");
    const [body] = sentTo(page, "POST", "/api/ingest");
    expect(body!.when).toBe("now");
    expect(body!.confirm).toBe("triage_posting");
    expect(body).toHaveProperty("quoted");
    expect(body!.url).toBe(LINK);
    expect(await toast(page)).toBe("Added. It is read from its board now. It shows under In motion on Tonight.Open it");   // its button
    await page.go("/tonight?add=posting");
    await page.until(() => said("[data-k=add] .add-when [role=tab][aria-selected=true]").startsWith("Tonight"));
  });

  it("a posting the poller found asks first, and a pending one keeps its line with Open the posting", async () => {
    const page = await adding();
    page.answerFixture("POST", "/api/ingest", "confirm");
    await checked(page, "posting", LINK);
    await page.until(() => said(HINT).startsWith("Greenhouse"));
    await click("[data-k=add] [data-go]");
    await page.until(() => document.querySelector("[data-k=add-ask] [data-estimate]") !== null);
    expect(said("[data-k=add-ask] h2")).toBe("Triage Northwind Labs: Software Engineer, Platform?");
    expect(said("[data-k=add-ask]")).toContain("Adding it starts a triage, a model call, of a posting the poller found.");
    page.answer("POST", "/api/ingest", REPLIES.waiting);
    await click("[data-k=add-ask] [data-go]");
    await page.until(() => document.querySelector("[data-k=add] [data-add-waiting]") !== null);
    const [first, second] = sentTo(page, "POST", "/api/ingest");
    expect(first).not.toHaveProperty("confirm");
    expect(first!.when).toBe("tonight");
    expect([second!.confirm, second!.when]).toEqual(["triage_posting", "tonight"]);
    expect(said("[data-add-waiting]")).toMatch(/^Already being triaged: it waits for the night's batch\./);
    expect(document.querySelectorAll("[data-k=add]")).toHaveLength(1);    // a pending reply keeps the dialog
    await click(button("Open the posting", page.$("[data-add-waiting]")));
    await page.until(() => page.where() === "/postings/38");
    await gone(page, "[data-k=add]");
  });

  it("the 409's matches: Add anyway, Move to front and Unarchive", async () => {
    const page = await adding();
    page.answerFixture("POST", "/api/ingest", "duplicate");
    await fill("[data-pane=posting] textarea", LONG_JD);
    await page.until(() => fields().length === 3);
    await fill(fields()[0]!, "Northwind Labs");
    await fill(fields()[1]!, "Software Engineer, Platform");
    await click("[data-k=add] [data-go]");
    await page.until(() => document.querySelector("[data-matches]") !== null);
    const words = said("[data-matches]");
    expect(words).toMatch(/^A posting with this company and title is already in your postings\./);
    for (const state of ["triaged, apply", "discovered, untriaged", "triaged, consider, archived"]) expect(words).toContain(state);
    expect(document.querySelectorAll("[data-k=add] [data-error]")).toHaveLength(0);   // the list is the 409's only message
    const buttonsOf = (id: number) => [...document.querySelectorAll(`[data-match='${id}'] button`)].map((b) => b.textContent!.trim());
    expect(buttonsOf(38)).toContain("Move to front");
    expect(buttonsOf(12)).toContain("Unarchive");
    expect(buttonsOf(41)).not.toContain("Move to front");
    await click("[data-anyway]");                                           // Add anyway: once, with allow_duplicate
    await page.until(() => page.sent("POST", "/api/ingest").length === 2);
    await page.until(() => document.querySelectorAll("[data-match]").length === 3);
    const [first, second] = sentTo(page, "POST", "/api/ingest");
    expect(first).not.toHaveProperty("allow_duplicate");
    expect(second!.allow_duplicate).toBe(true);
    page.answer("POST", "/api/postings/{posting_id}/lift", REPLIES.lift);
    await click(button("Move to front", page.$("[data-match='38']")));
    await page.until(() => said("[data-add-waiting]").startsWith("Already in line. It has moved to the front."));
    expect(sentTo(page, "POST", "/api/postings/38/lift")).toEqual([{}]);
    await click("[data-k=add] [data-go]");                                  // the list again, then Unarchive: asked first
    await page.until(() => document.querySelector("[data-matches] [data-match='12']") !== null);
    await click(button("Unarchive", page.$("[data-match='12']")));
    await page.until(() => said("[data-k=add-ask] h2") === "Bring back Northwind Labs: Software Engineer, Platform?");
    page.answer("POST", "/api/postings/{posting_id}/unarchive", { job_id: 96, pending: "queued", posting: {} });
    await click("[data-k=add-ask] [data-go]");
    await gone(page, "[data-k=add]");
    expect(sentTo(page, "POST", "/api/postings/12/unarchive")[0]).toHaveProperty("quoted");
    expect(await toast(page)).toBe("Brought back from the archive; triage queued.");
  });
});

describe("Tonight's option", () => {
  const tabs = () => [...document.querySelectorAll<HTMLButtonElement>("[data-k=add] .add-when [role=tab]")];

  it("Nightly off: Tonight disabled with its line, Now chosen", async () => {
    const page = await adding("posting", (pg) => pg.answerFixture("GET", "/api/activity", "off"));
    await page.until(() => tabs()[0]?.textContent === "Tonight: Nightly is off");
    expect(tabs()[0]!.disabled).toBe(true);
    expect(tabs()[1]!.getAttribute("aria-selected")).toBe("true");
    expect(said("[data-when-hint]")).toMatch(/^Nightly is off\. Turn it on, or choose Now\./);
  });

  it("no budget: its own line", async () => {
    const page = await adding("posting", (pg) => pg.answerFixture("GET", "/api/activity", "nobudget"));
    await page.until(() => tabs()[0]?.textContent === "Tonight: no budget");
    expect(said("[data-when-hint]")).toMatch(/^No nightly budget is set, so nothing runs overnight\. Choose Now\./);
  });

  it("Activity unread: Tonight alone, still chosen, and the API's own refusal above the buttons", async () => {
    const page = await adding("posting", (pg) => pg.answerFixture("GET", "/api/activity", "error"));
    await page.until(() => tabs()[0]?.textContent === "Tonight");
    expect(tabs()[0]!.getAttribute("aria-selected")).toBe("true");
    page.answerFixture("POST", "/api/ingest", "nightly-off");
    await checked(page, "posting", LINK);
    await page.until(() => said(HINT).startsWith("Greenhouse"));
    await click("[data-k=add] [data-go]");
    await page.until(() => said("[data-k=add] [data-error]") === "Nightly is off. Turn it on, or choose Now.");
  });
});

describe("Company, Paste a description, Poll and the draft", () => {
  it("each tab's refusals, its request and its toast", async () => {
    const page = await adding("company");
    await click("[data-k=add] [data-go]");
    expect(said("[data-k=add] [data-error]")).toBe("Type the company's name.");
    const company = () => [...document.querySelectorAll<HTMLInputElement>("[data-pane=company] input")];
    await fill(company()[0]!, "Ramp");
    await fill(company()[1]!, "ramp.com/careers");
    await click("[data-k=add] [data-go]");
    expect(said("[data-k=add] [data-error]")).toBe("A link starts with http:// or https://.");
    await fill(company()[1]!, "");
    page.answer("POST", "/api/companies", REPLIES.company);
    await click("[data-k=add] [data-go]");
    await gone(page, "[data-k=add]");
    expect(sentTo(page, "POST", "/api/companies")).toEqual([{ name: "Ramp" }]);
    expect(await toast(page)).toBe("Added Ramp. Discovery looks for its board next.");

    await page.go("/tonight?add=paste");
    await page.until(() => said("[data-k=add] [data-go]") === "Tailor");
    const pane = page.$("[data-pane=paste]");
    const inputs = [...pane.querySelectorAll<HTMLInputElement>("input")];
    await fill(inputs[0]!, "Kestrel");
    await fill(inputs[1]!, "Backend Engineer");
    await fill(pane.querySelector("textarea")!, LONG_JD);
    await fill(pane.querySelector("select")!, "C");
    await click("[data-k=add] [data-go]");
    await page.until(() => document.querySelector("[data-k=add-ask] [data-estimate]") !== null);
    expect(said("[data-k=add-ask] h2")).toBe("Tailor a page for Kestrel?");
    page.answer("POST", "/api/tailor", REPLIES.tailor);
    await click("[data-k=add-ask] [data-go]");
    await gone(page, "[data-k=add]");
    const [body] = sentTo(page, "POST", "/api/tailor");
    expect({ jd_text: body!.jd_text, company_name: body!.company_name, title: body!.title, variant: body!.variant })
      .toEqual({ jd_text: LONG_JD.trim(), company_name: "Kestrel", title: "Backend Engineer", variant: "C" });
    await page.until(() => said("[data-toasts] .toast") === "Tailoring queued. It shows under In motion on Tonight.");

    await page.go("/tonight?add=poll");
    await page.until(() => said("[data-pane=poll]") === "Ask every board for its postings now. It calls no model, so it is free.");
    page.answer("POST", "/api/poll", REPLIES.poll);
    await click("[data-k=add] [data-go]");
    await gone(page, "[data-k=add]");
    expect(sentTo(page, "POST", "/api/poll")).toEqual([{}]);
    await page.until(() => said("[data-toasts] .toast") === "Poll queued. The boards are read now.");
  });

  it("the Poll tab says the poller is paused and offers Settings", async () => {
    const page = await adding("poll", (pg) => pg.answerFixture("GET", "/api/activity", "paused"));
    await page.until(() => document.querySelector("[data-paused]") !== null);
    expect(said("[data-paused]")).toBe("The poller is paused, so no poll runs and no new posting is found.");
    expect(document.querySelectorAll("[data-k=add] [data-go]")).toHaveLength(0);
    await click(button("Open Settings", page.$("[data-pane=poll]")));
    await page.until(() => page.where() === "/settings");
  });

  it("the draft is kept until an add takes it", async () => {
    const page = await adding();
    await fill("[data-pane=posting] textarea", "The first lines of a posting");
    page.close();
    p = await adding();
    expect((p.$("[data-pane=posting] textarea") as HTMLTextAreaElement).value).toBe("The first lines of a posting");
  });
});
