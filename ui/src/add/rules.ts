// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md). Add's rules and words, with
// no React: the four tabs; the address that opens Add on a tab with a link in it (`?add=posting&url=...`,
// `?add=company&name=...&url=...`); the line under the link from `GET /api/ingest/check`; what is refused before
// anything is sent (the classic console's checks, §5's table); "When the model reads it", Tonight from Activity's night
// or Now; the replies of `POST /api/ingest` read as one toast or one line in the dialog; the 409's list of matches; the
// draft kept in this browser while it is typed. The replies of the Add routes have no model in the contract
// (`schema.ts` types them `unknown`), so their shapes are typed here from §5, each field read with care.

import type { components } from "../api/schema";
import { money } from "../frame/words";
import { type Estimate, durationWords, fromWords, quoteOf } from "../kit/paid";
import { localTime } from "../kit/time";

export type Night = components["schemas"]["Night"];

export const TABS = [
  { key: "posting", label: "Posting" },
  { key: "company", label: "Company" },
  { key: "paste", label: "Paste a description" },
  { key: "poll", label: "Poll" },
] as const;
export type Tab = (typeof TABS)[number]["key"];

/** The filled button's words on each tab. */
export const GO: Readonly<Record<Tab, string>> = {
  posting: "Add the posting",
  company: "Add the company",
  paste: "Tailor",
  poll: "Run the poll now",
};

export function isTab(value: unknown): value is Tab {
  return TABS.some((t) => t.key === value);
}

// --------------------------------------------------------------- the address

/** What `?add=...` asks for: the tab, and the link and name it carries. */
export interface Opening {
  readonly tab: Tab;
  readonly url: string;
  readonly name: string;
}

/** Add's address in a location's search: `?add=posting&url=<link>`, `?add=company&name=<company>&url=<link>`, and
 * `?add=paste` or `?add=poll`; null when it names no tab. */
export function readAddress(search: string): Opening | null {
  const params = new URLSearchParams(search);
  const tab = params.get("add");
  if (!isTab(tab)) return null;
  return { tab, url: params.get("url") ?? "", name: params.get("name") ?? "" };
}

/** The search with Add's own parameters taken out, as `?` plus the rest, or "" when nothing is left. */
export function withoutAdd(search: string): string {
  const params = new URLSearchParams(search);
  for (const key of ["add", "url", "name"]) params.delete(key);
  const rest = params.toString();
  return rest ? `?${rest}` : "";
}

/** The search that opens Add on `tab`, keeping whatever else the address holds. */
export function addSearch(search: string, tab: Tab): string {
  const params = new URLSearchParams(withoutAdd(search));
  params.set("add", tab);
  return `?${params}`;
}

// --------------------------------------------------------------- the link's check

export type CheckKind = "posting" | "board" | "linkedin" | "other" | "invalid";

/** `GET /api/ingest/check`'s reply (§5): the link's kind, its words, and its board for a posting or a board. */
export interface LinkCheck {
  readonly kind: CheckKind;
  readonly kind_said: string | null;
  readonly ats: string | null;
}

/** Each board a posting's link is read from, by the name the API's own message gives it (`api.BOARD_NAMES`). */
export const BOARD_NAMES: Readonly<Record<string, string>> = {
  greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", ycombinator: "YC", eightfold: "Eightfold", amazon: "Amazon",
  google: "Google", apple: "Apple", meta: "Meta", workday: "Workday", ibm: "IBM", shopify: "Shopify",
  salesforce: "Salesforce", snap: "Snap", successfactors: "SuccessFactors", talentbrew: "TalentBrew",
  oraclecloud: "Oracle", phenom: "Phenom",
};

/** The API's lines for a link Add can't read alone (`plain.CHECK_LINES`), used when a reply carries none. */
export const CHECK_LINES: Readonly<Record<Exclude<CheckKind, "posting">, string>> = {
  board: "That's a company's job board, not one posting. Use Add company to follow it.",
  linkedin: "LinkedIn can't be read. Paste the job description too, or use the company's link behind Apply.",
  other: "This site can't be read. Paste the job description too.",
  invalid: "A link starts with http:// or https://.",
};
export const KEPT_LINE = "The link is kept for reference. Triage reads your text.";
export const LINK_HINT = "Greenhouse, Lever and Ashby links work on their own. For any other site, paste the whole posting too.";

const KINDS: readonly CheckKind[] = ["posting", "board", "linkedin", "other", "invalid"];

/** A reply of `GET /api/ingest/check`, read with care; null when it isn't one. */
export function readCheck(reply: unknown): LinkCheck | null {
  if (reply === null || typeof reply !== "object") return null;
  const r = reply as Record<string, unknown>;
  if (!KINDS.includes(r.kind as CheckKind)) return null;
  return { kind: r.kind as CheckKind, kind_said: typeof r.kind_said === "string" ? r.kind_said : null,
           ats: typeof r.ats === "string" ? r.ats : null };
}

/** The line under the link: a posting's board, read with no description; a board's, LinkedIn's and another site's
 * own line, or, with a description in, that the link is kept and the text is read. */
export function checkLine(check: LinkCheck | null, hasText: boolean): string {
  if (check === null) return LINK_HINT;
  if (check.kind === "posting") {
    const board = (check.ats && BOARD_NAMES[check.ats]) || "Board";
    return `${board} posting: read from the board, no description needed.${hasText ? " Your pasted text won't be used." : ""}`;
  }
  if (hasText && (check.kind === "linkedin" || check.kind === "other")) return KEPT_LINE;
  return check.kind_said ?? CHECK_LINES[check.kind];
}

/** Company, Title and Location show when a description is in and the link isn't a posting's. */
export function wantsFields(check: LinkCheck | null, url: string, text: string): boolean {
  if (!text.trim()) return false;
  if (!url.trim()) return true;
  return check === null || check.kind !== "posting";
}

// --------------------------------------------------------------- refused before sending

export const JD_MIN = 200;                                // characters, as the API checks them (§5)
export const NOTHING = "Paste a link, a job description, or both.";
export const NEED_NAMES = "Company and Title are needed with a pasted description.";
export const TOO_SHORT = "Paste the whole posting, qualifications included.";
export const NEED_COMPANY = "Type the company's name.";
export const NOT_A_LINK = "A link starts with http:// or https://.";

export interface PostingForm {
  readonly url: string;
  readonly text: string;
  readonly company: string;
  readonly title: string;
  readonly location: string;
}

/** `POST /api/ingest`'s body, less `when` and `confirm`: a posting's link alone, or a pasted description. */
export interface IngestBody {
  url?: string;
  jd_text?: string;
  company_name?: string;
  title?: string;
  location?: string;
  allow_duplicate?: boolean;
}

/** The Posting tab's body, or the sentence that refuses it before anything is sent: nothing entered; a board or an
 * invalid link; a LinkedIn or other link with no description; a description without Company or Title, or under 200
 * characters. `check` is the link's, asked again by the caller when it is stale. */
export function postingBody(form: PostingForm, check: LinkCheck | null, anyway: boolean): IngestBody | string {
  const url = form.url.trim();
  const text = form.text.trim();
  if (!url && !text) return NOTHING;
  if (url && check !== null && (check.kind === "board" || check.kind === "invalid")) return CHECK_LINES[check.kind];
  if (url && check !== null && check.kind === "posting") return { url };
  if (!text) return check === null ? NOTHING : CHECK_LINES[check.kind as "linkedin" | "other"];
  const company = form.company.trim();
  const title = form.title.trim();
  if (!company || !title) return NEED_NAMES;
  if (text.length < JD_MIN) return TOO_SHORT;
  const body: IngestBody = { jd_text: text, company_name: company, title };
  if (url) body.url = url;
  if (form.location.trim()) body.location = form.location.trim();
  if (anyway) body.allow_duplicate = true;
  return body;
}

export interface PasteForm {
  readonly text: string;
  readonly company: string;
  readonly title: string;
  readonly location: string;
  /** "" to let the tailor choose, else A to E. */
  readonly variant: string;
}

/** `POST /api/tailor`'s body from the Paste a description tab, or the sentence that refuses it. */
export function pasteBody(form: PasteForm): Record<string, string> | string {
  const text = form.text.trim();
  const company = form.company.trim();
  const title = form.title.trim();
  if (!company || !title) return NEED_NAMES;
  if (text.length < JD_MIN) return TOO_SHORT;
  const body: Record<string, string> = { jd_text: text, company_name: company, title };
  if (form.location.trim()) body.location = form.location.trim();
  if (form.variant) body.variant = form.variant;
  return body;
}

/** `POST /api/companies`'s body, or the sentence that refuses it. */
export function companyBody(name: string, url: string): { name: string; url?: string } | string {
  if (!name.trim()) return NEED_COMPANY;
  const link = url.trim();
  if (link && !/^https?:\/\//i.test(link)) return NOT_A_LINK;
  return link ? { name: name.trim(), url: link } : { name: name.trim() };
}

/** The versions the tailor may start from (`config/latex/cv-variants.md`). */
export const VARIANTS = [
  { value: "", label: "Let the tailor choose" },
  { value: "A", label: "A, Developer tools" },
  { value: "B", label: "B, AI applications" },
  { value: "C", label: "C, Backend" },
  { value: "D", label: "D, Quant" },
  { value: "E", label: "E, Research" },
] as const;

// --------------------------------------------------------------- When the model reads it

export const NIGHTLY_OFF = "Nightly is off. Turn it on, or choose Now.";
export const NO_NIGHT = "No nightly budget is set, so nothing runs overnight. Choose Now.";

export type When = "tonight" | "now";

/** Tonight's option, from Activity's night: "Tonight" alone while the night isn't known (not read yet, or its read
 * failed); disabled with its own line while Nightly is off or has no budget; else "Tonight, from 10:00 PM". */
export interface TonightOption {
  readonly enabled: boolean;
  readonly label: string;
  /** Why it can't be chosen, its hover and its line. */
  readonly why: string | null;
  /** The hint while it is chosen. */
  readonly hint: string;
}

/** A time's local hour, "10:00 PM"; null when it can't be read. */
export function clock(at: string | null | undefined, timeZone?: string): string | null {
  return localTime(at, { hour: "numeric", minute: "2-digit" }, timeZone);
}

export function tonightOption(night: Pick<Night, "on" | "budget" | "next_start"> | undefined, timeZone?: string): TonightOption {
  const half = "In the night's batch at half price";
  if (night === undefined) return { enabled: true, label: "Tonight", why: null, hint: `${half}, inside tonight's budget.` };
  if (!night.on) return { enabled: false, label: "Tonight: Nightly is off", why: NIGHTLY_OFF, hint: NIGHTLY_OFF };
  if (night.budget === null) return { enabled: false, label: "Tonight: no budget", why: NO_NIGHT, hint: NO_NIGHT };
  const hour = clock(night.next_start, timeZone);
  return { enabled: true, label: hour ? `Tonight, from ${hour}` : "Tonight", why: null,
           hint: `${half}, inside tonight's ${money(night.budget)}.` };
}

export const NOW_HINT = "Now reads it at once, at the full price. It asks first, with the price.";
/** The same while half price is on (issue 2420): the question it opens has both prices, the batch's first. */
export const NOW_HINT_HALF = "Now asks first, with two prices: in a batch at half price, or at once at the full price.";
export const FREE_LINE = "Adding it is free: a posting you add is checked only for the two hard stops.";

// --------------------------------------------------------------- the replies

/** `POST /api/ingest`'s reply (§5): a link saved, its page still to read (`link_read`), a pasted posting written, or a known one,
 * lifted, brought back from the archive, or left as it is; with what will happen, `when`, and `tonight` its start. */
export interface AddReply {
  readonly job_id: number | null;
  readonly posting_id: number | null;
  readonly created: boolean | null;
  readonly blocked: string | null;
  readonly pending: string | null;
  readonly pending_said: string | null;
  readonly unarchived: boolean;
  readonly untriaged: boolean | null;
  readonly when: When | null;
  readonly tonight: string | null;
  /** Why a Tonight add started no triage, in the API's words (`not_started.said`, issue 1017); null when it started one. */
  readonly not_started: string | null;
  /** Why a rule skips the posting, and that it is in the queue, in the API's words (issue 1678); null when none does. */
  readonly skip_said: string | null;
  /** The posting is a link whose page isn't read yet: the API sends `link_read` for one, and for no other (issue 1747). */
  readonly link_read: boolean;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function int(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function readReply(reply: unknown): AddReply {
  const r = reply !== null && typeof reply === "object" ? reply as Record<string, unknown> : {};
  const none = r.not_started !== null && typeof r.not_started === "object" ? r.not_started as Record<string, unknown> : {};
  return {
    job_id: int(r.job_id), posting_id: int(r.posting_id),
    created: typeof r.created === "boolean" ? r.created : null,
    blocked: text(r.blocked), pending: text(r.pending), pending_said: text(r.pending_said),
    unarchived: r.unarchived === true, untriaged: typeof r.untriaged === "boolean" ? r.untriaged : null,
    when: r.when === "now" || r.when === "tonight" ? r.when : null, tonight: text(r.tonight),
    not_started: text(none.said), skip_said: text(r.skip_said),
    link_read: r.link_read !== null && typeof r.link_read === "object",
  };
}

/** A posting whose triage was already pending, by that job's state (`plain.WAITING_LINES`). */
export const WAITING_LINES: Readonly<Record<string, string>> = {
  queued: "Already in line. It has moved to the front.",
  running: "Already being triaged.",
  needs_input: "Already parked in Needs you. It runs first once answered.",
  waiting: "Already being triaged: it waits for the night's batch.",
};

export const IN_MOTION = "It shows under In motion on Tonight.";
export const ASK_LINE = "Not triaged yet: triage runs when you ask for it, or in tonight's run.";

/** The line a reply with `pending` keeps in the dialog: why a Tonight add started none, when it says so, then the API's
 * words, or tonight's hour for one that waits for it. */
export function waitingLine(reply: Pick<AddReply, "pending" | "pending_said" | "when" | "tonight"> & Partial<Pick<AddReply, "not_started">>,
                            timeZone?: string): string {
  const hour = reply.when === "tonight" ? clock(reply.tonight, timeZone) : null;
  const waits = hour && reply.pending === "queued" ? `It runs tonight from ${hour}.`
    : reply.pending_said ?? (reply.pending ? WAITING_LINES[reply.pending] ?? `Already ${reply.pending}.` : "");
  return [reply.not_started, waits].filter(Boolean).join(" ");
}

/** The toast of a Tonight add that started no triage: the API's reason first, then what the add did do, if anything:
 * the posting written or brought back from the archive, with its hard stop. It never says a run will read it. */
function notStartedWords(reply: AddReply): string {
  let did: string | null = null;
  if (reply.unarchived) did = `Brought back from the archive${reply.blocked ? `; blocked: ${reply.blocked}` : "."}`;
  else if (reply.created === true) did = `Added the posting${reply.blocked ? `, blocked: ${reply.blocked}` : "."}`;
  return [reply.not_started, did].filter(Boolean).join(" ");
}

/** The toast once an add is in, with no posting number (§6): what will actually happen, from the reply. A new posting
 * of the user's own waits untriaged (§5), so with Tonight chosen it is the night's run that reads it, from `nightHour`. When a
 * rule skips it, the API's `skip_said` follows: why, and that it is in the queue (issue 1678). */
export function addedWords(reply: AddReply, chosen: When, nightHour: string | null, timeZone?: string): string {
  const line = happensWords(reply, chosen, nightHour, timeZone);
  return !reply.skip_said ? line : `${line.replace(/\.$/, "")}. ${reply.skip_said}`;
}

function happensWords(reply: AddReply, chosen: When, nightHour: string | null, timeZone?: string): string {
  if (reply.not_started !== null) return notStartedWords(reply);
  const hour = reply.when === "tonight" ? clock(reply.tonight, timeZone) : null;
  if (reply.link_read) {                                         // a link: its page is read now, then triaged as `when` says
    if (reply.created) return `Added. It is read from its board now${hour ? ` and triaged tonight from ${hour}` : ""}. ${IN_MOTION}`;
    const again = `${reply.unarchived ? "Brought back from the archive." : "Already saved."} Reading the page again.`;
    return `${again}${hour ? ` It is triaged tonight from ${hour}.` : ""} ${IN_MOTION}`;
  }
  if (reply.unarchived) {
    if (reply.blocked) return `Brought back from the archive; blocked: ${reply.blocked}`;
    if (reply.untriaged) return `Brought back from the archive. ${ASK_LINE}`;
    if (hour) return `Brought back from the archive. It runs tonight from ${hour}.`;
    return reply.job_id !== null ? "Brought back from the archive; triage queued." : "Brought back from the archive; it stays expired.";
  }
  if (reply.blocked) return `Added the posting, blocked: ${reply.blocked}`;
  if (hour) return `Added. It runs tonight from ${hour}: triage, then a tailored page if it's worth applying.`;
  if (reply.created === false) return `Already in your postings${reply.job_id !== null ? ", triage queued." : "."}`;
  if (reply.when === "now") return `Added. The model is reading it now. ${IN_MOTION}`;
  if (chosen === "tonight" && reply.created === true) {
    return `Added. Tonight's run reads it${nightHour ? ` from ${nightHour}` : ""}. ${IN_MOTION}`;
  }
  return `Added the posting. ${ASK_LINE}`;
}

// --------------------------------------------------------------- the 409s

/** A posting the duplicate check found (`db.postings_like`). */
export interface Match {
  readonly id: number;
  readonly company: string;
  readonly title: string;
  readonly state: string;
  readonly triage_verdict: string | null;
  readonly added_by: "you" | "poller";
  readonly archived: boolean;
  readonly pending: string | null;
  /** The posting it copies (issue 194), or null: a copy is never triaged (issue 1129). */
  readonly copy_of: number | null;
}

/** The 409's matches, read with care; null when the refusal holds none. */
export function readMatches(data: Readonly<Record<string, unknown>>): Match[] | null {
  if (!Array.isArray(data.postings)) return null;
  return data.postings.filter((p): p is Record<string, unknown> => p !== null && typeof p === "object")
    .map((p) => ({
      id: int(p.id) ?? 0, company: text(p.company) ?? "", title: text(p.title) ?? "", state: text(p.state) ?? "",
      triage_verdict: text(p.triage_verdict), added_by: p.added_by === "poller" ? "poller" as const : "you" as const,
      archived: p.archived === true, pending: text(p.pending), copy_of: int(p.copy_of),
    }))
    .filter((m) => m.id > 0);
}

/** A match in a few words: its state, its verdict (or "untriaged"), and "archived" when it is. */
export function matchWords(match: Match): string {
  return [match.state, match.triage_verdict ?? "untriaged", ...(match.archived ? ["archived"] : [])].join(", ");
}

/** Unarchive of a match asks first when it would triage again: a posting the poller found that isn't expired and
 * isn't a copy, which `bring_back` never triages (issue 1129). */
export function unarchiveAsks(match: Pick<Match, "added_by" | "state"> & { readonly copy_of?: number | null }): boolean {
  return match.added_by === "poller" && match.state !== "expired" && (match.copy_of ?? null) === null;
}

/** The paid question's posting, from a 409 that asks first (`confirm: "triage_posting"`). */
export interface Asked {
  readonly id: number;
  readonly company: string;
  readonly title: string;
}

export function readAsked(data: Readonly<Record<string, unknown>>): Asked | null {
  if (data.confirm !== "triage_posting") return null;
  const p = data.posting !== null && typeof data.posting === "object" ? data.posting as Record<string, unknown> : {};
  return { id: int(p.id) ?? 0, company: text(p.company) ?? "", title: text(p.title) ?? "" };
}

/** The question's lines: naming the whole chain. */
export const CHAIN_LINE = "Triage, then a tailored page if it's worth applying.";
/** The chain's line with the tailor's estimate where one exists, as the Ask prices a tailor (kit/paid.quoteOf): "The
 * tailor: $0.66 to $0.90, from the middle half of your last 12 tailors. About 3 minutes."; with no tailor run yet, the
 * line alone, never a made-up number (issue 932; the classic console's chainLines). */
export function chainLine(tailor: Estimate | undefined): string {
  const quote = quoteOf(tailor);
  if (tailor === undefined || quote.quoted === null) return CHAIN_LINE;
  const time = durationWords(tailor.seconds);
  return `${CHAIN_LINE} The tailor: ${quote.figure}, from ${fromWords(tailor)}.${time ? ` ${time}` : ""}`;
}
export const NOW_LINE = "Now reads it at once at the full price, not in tonight's batch at half price.";

// --------------------------------------------------------------- the draft

export const DRAFT_KEY = "proof-add-draft";

export interface Draft {
  readonly posting: PostingForm;
  readonly paste: PasteForm;
  readonly company: { readonly name: string; readonly url: string };
}

export const EMPTY_DRAFT: Draft = {
  posting: { url: "", text: "", company: "", title: "", location: "" },
  paste: { text: "", company: "", title: "", location: "", variant: "" },
  company: { name: "", url: "" },
};

function strings<T extends object>(shape: T, value: unknown): T {
  const v = value !== null && typeof value === "object" ? value as Record<string, unknown> : {};
  return Object.fromEntries(Object.keys(shape).map((k) => [k, typeof v[k] === "string" ? v[k] : ""])) as T;
}

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** The draft kept in this browser, or an empty one; a browser that refuses storage keeps none. */
export function readDraft(storage: Pick<Storage, "getItem"> | null = safeStorage()): Draft {
  try {
    const raw = storage?.getItem(DRAFT_KEY);
    if (!raw) return EMPTY_DRAFT;
    const v = JSON.parse(raw) as Record<string, unknown>;
    return { posting: strings(EMPTY_DRAFT.posting, v.posting), paste: strings(EMPTY_DRAFT.paste, v.paste),
             company: strings(EMPTY_DRAFT.company, v.company) };
  } catch {
    return EMPTY_DRAFT;
  }
}

/** Keeps the draft, or drops it when nothing is typed. */
export function writeDraft(draft: Draft, storage: Pick<Storage, "setItem" | "removeItem"> | null = safeStorage()): void {
  const typed = [draft.posting, draft.paste, draft.company].some((part) =>
    Object.entries(part).some(([k, v]) => k !== "variant" && typeof v === "string" && v.trim() !== ""));
  try {
    if (typed) storage?.setItem(DRAFT_KEY, JSON.stringify(draft));
    else storage?.removeItem(DRAFT_KEY);
  } catch {
    // storage refused: the draft lives only while the dialog is open
  }
}
