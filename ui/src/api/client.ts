// Implements docs/architecture.md §6 (Proof, the new interface: The contract). The one fetch: the only file under
// ui/src/ that calls it, asking only for paths under /api/ on its own origin, every reply typed from schema.ts, or from
// planned.ts for a route or field not served yet. Every POST, PUT, PATCH and DELETE sends Content-Type
// application/json, with a body or with {}. A refusal becomes one sentence; a planned route that answers 404 says it isn't connected yet; a
// request nothing answered at all says the server can't be reached and asks whether Tailscale is on (issue 486); a 500
// says something broke and is noted, since the API answered it and logged it (issue 1913); a write that either happened
// to, or that a proxy answered for the API with a 502 or 504 (issue 2392), may have gone through, so it says to look
// first and the page's data is read again (issue 2378); and
// anything else that fails says the API isn't answering; nothing falls back to sample data. In sample mode, `?sample`
// in the built app's address or `npm run dev`, it sends nothing: every read answers from its fixture under ui/sample/,
// loaded as a lazy chunk only then, and every write says nothing was sent (§6, Sample data). A page's PDF is the one
// read that isn't JSON (getPdf, issue 468): asked with the browser's cache revalidating, so an unchanged page comes back
// as a 304 from the API and its bytes from the cache; sample mode holds no PDF and says so.

import { plannedBy, type Planned } from "./planned";
import type { paths } from "./schema";

/** What a failure says when the reply is none of the API's, as a proxy's 502 while the API is down (§6). */
export const UNREACHABLE = "The API isn't answering.";
/** What a 500 says: the API answered, and its log has the error (§5, The error log; issue 1913). The API's own words,
 * said here too for a 500 that carries none. */
export const BROKE = "Something broke while loading this. Try again; it is noted.";
/** What a write's 500 says: it may have gone through before the error (issue 2378). The API's own words too. */
export const BROKE_WRITE = "Something broke, so this may not have been done. Look before you press it again; it is noted.";
/** What a request says when nothing answered it at all, status 0: from the phone, Tailscale is off (§6, The installable
 * app; the plan's §10.1). */
export const NO_SERVER = "Can't reach the server. Is Tailscale on?";
/** What a write whose connection dropped, or that a proxy answered for the API, adds after its line: the API may have
 * done it (issues 2378 and 2392). */
export const MAYBE_DONE = "It may have gone through: look before you press it again.";
/** What a planned route says while the API answers it 404: its issue hasn't merged (§6, Routes not served yet). */
export const NOT_CONNECTED = "This part isn't connected to the API yet.";
/** What every write says in sample mode, where nothing is sent and nothing changes (§6, Sample data). */
export const SAMPLE_WRITE = "Sample data: nothing was sent.";
/** What a page's PDF says in sample mode, which holds no PDF (§6, Sample data). */
export const SAMPLE_NO_PDF = "Sample data holds no PDF, so the page is shown as its text.";
/** The status of a failure in sample mode, where nothing was asked: never 0, which is a server nothing answered from
 * (issue 1458). */
export const SAMPLE_STATUS = -1;
const ROOT = "/api/";
const WHERE = new Set(["body", "query", "path", "header", "cookie"]);   // where a 422 says a field was, not the field

type Method = "get" | "post" | "put" | "patch" | "delete";
type Write = Exclude<Method, "get">;
type SchemaWith<M extends Method> = { [P in keyof paths]: paths[P] extends Record<M, unknown> ? P : never }[keyof paths];
type PlannedWith<M extends Method> = { [P in keyof Planned]: Planned[P] extends Record<M, unknown> ? P : never }[keyof Planned];
type Operation<P, M extends Method> = P extends keyof paths ? paths[P] extends Record<M, infer O> ? O : never : never;
type PlannedOp<P, M extends Method> = P extends keyof Planned ? Planned[P] extends Record<M, infer O> ? O : never : never;
type IsPlanned<P, M extends Method> = [PlannedOp<P, M>] extends [never] ? false : true;
type Parameters<O> = O extends { parameters: infer X } ? X : object;
type JsonOf<X> = X extends { content: { "application/json": infer J } } ? J : never;
type Field<O, K extends "path" | "query" | "body"> = O extends Record<K, infer X> ? X : never;

/** A route Proof can read, and one it can write to with each method: served (schema.ts) or planned (planned.ts). */
export type GetPath = SchemaWith<"get"> | PlannedWith<"get">;
export type WritePath<M extends Write> = SchemaWith<M> | PlannedWith<M>;
/** A route's reply when it succeeds: planned.ts's while the route or a field of it is planned, else its 200 in
 * schema.ts. */
export type Reply<P, M extends Method = "get"> = IsPlanned<P, M> extends true
  ? PlannedOp<P, M> extends { reply: infer R } ? R : never
  : Operation<P, M> extends { responses: { 200: infer R } } ? JsonOf<R> : never;
type SchemaAsk<P, M extends Method> =
  (Parameters<Operation<P, M>> extends { path: infer X } ? { path: X } : { path?: never }) &
  (Parameters<Operation<P, M>> extends { query?: infer Q } ? { query?: Q } : { query?: never }) &
  (M extends Write ? { body?: Operation<P, M> extends { requestBody?: infer B } ? JsonOf<B> : never } : { body?: never });
type PlannedAsk<P, M extends Method> =
  ([Field<PlannedOp<P, M>, "path">] extends [never] ? { path?: never } : { path: Field<PlannedOp<P, M>, "path"> }) &
  ([Field<PlannedOp<P, M>, "query">] extends [never] ? { query?: never } : { query?: Field<PlannedOp<P, M>, "query"> }) &
  ([Field<PlannedOp<P, M>, "body">] extends [never] ? { body?: never } : { body?: Field<PlannedOp<P, M>, "body"> });
/** What a request names besides its path: its path's values, its query, and for a write its body; `keepalive` for one
 * sent as the page goes, which the browser finishes after it (issue 1462). */
export type Ask<P, M extends Method = "get"> = { signal?: AbortSignal; keepalive?: boolean } &
  (IsPlanned<P, M> extends true ? PlannedAsk<P, M> : SchemaAsk<P, M>);

/** A request that failed: its one sentence, the status (0 when nothing answered, SAMPLE_STATUS in
 * sample mode), a refusal's other keys, and whether it is a write that may have gone through all the same, so words
 * beside its sentence never say it wasn't done (issue 2392). */
export class ApiError extends Error {
  readonly status: number;
  readonly data: Readonly<Record<string, unknown>>;
  maybeDone = false;

  constructor(message: string, status: number, data: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** A 422's first entry as "<field>: <message>", the field being its location past where it was (body, query ...). */
function firstError(errors: unknown[]): string | null {
  const first = errors[0];
  if (!isObject(first) || typeof first.msg !== "string") return null;
  const loc = Array.isArray(first.loc) ? first.loc.map(String) : [];
  const field = (loc.length > 1 && WHERE.has(loc[0] ?? "") ? loc.slice(1) : loc).join(".");
  return field ? `${field}: ${first.msg}` : first.msg;
}

/** The one sentence for a reply that isn't a success: a string `detail` as it is; a dict's `message`, the rest of the
 * dict kept as `data` (confirm, postings, way_out); a 422's list by its first entry; a 500 with none of these, BROKE,
 * or BROKE_WRITE for a write; anything else, UNREACHABLE. A 500's `error_id`, the id its line in the API's log has, is kept as `data`. */
export function refusal(status: number, body: unknown, method: Method = "get"): ApiError {
  const detail = isObject(body) ? body.detail : undefined;
  const noted = isObject(body) && typeof body.error_id === "string" ? { error_id: body.error_id } : {};
  if (typeof detail === "string" && detail) return new ApiError(detail, status, noted);
  if (isObject(detail) && typeof detail.message === "string") {
    const { message, ...rest } = detail;
    return new ApiError(message as string, status, rest);
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const said = firstError(detail);
    if (said !== null) return new ApiError(said, status);
  }
  return new ApiError(status !== 500 ? UNREACHABLE : method === "get" ? BROKE : BROKE_WRITE, status, noted);
}

/** The address a request asks for: its path's values filled in, each encoded, and its query; always under /api/. */
export function address(path: string, values?: Record<string, unknown>, query?: Record<string, unknown>): string {
  const filled = path.replace(/\{([a-z_]+)\}/g, (_, name: string) => {
    const value = values?.[name];
    if (value === undefined || value === null) throw new Error(`${path} needs its ${name}`);
    return encodeURIComponent(String(value));
  });
  if (!filled.startsWith(ROOT) || filled.includes("//") || /\/\.\.?(\/|$)/.test(filled)) {
    throw new Error(`Proof asks only for paths under ${ROOT} on its own origin, not ${filled}`);
  }
  const pairs = Object.entries(query ?? {}).filter(([, v]) => v !== undefined && v !== null);
  return pairs.length ? `${filled}?${new URLSearchParams(pairs.map(([k, v]) => [k, String(v)]))}` : filled;
}

// --------------------------------------------------------------- sample mode (§6, Sample data)

/** Every fixture under ui/sample/, each loaded as a chunk of its own only when sample mode first reads it. */
const FIXTURES = import.meta.glob<unknown>("../../sample/*.json", { import: "default" });
const SAMPLE_DIR = "../../sample/";
const REFUSAL = "$refusal";                            // a fixture standing for a refusal: {"$refusal": {status, body}}

/** Sample mode: `npm run dev`, or the built app with `?sample` in its address. The frame shows the Sample data badge
 * while it holds; without it no fixture is ever read. */
export function inSample(): boolean {
  return import.meta.env.MODE === "development" || new URLSearchParams(window.location.search).has("sample");
}

/** A fixture's name for a route: its path past /api/, each / a dot, as "applications.{application_id}.cost". */
export function fixtureName(path: string): string {
  return path.slice(ROOT.length).split("/").join(".");
}

/** The variant that is one thing's own reply, named by its id: "alarm:empty_board:41" is "alarm-empty-board-41" (issue
 * 2075); null for a route of no one thing. */
export function variantOf(values: Record<string, unknown> | undefined): string | null {
  const ids = Object.values(values ?? {});
  return ids.length ? ids.map((id) => String(id).toLowerCase().replace(/[^a-z0-9]+/g, "-")).join("-") : null;
}

/** A read in sample mode: the fixture of the variant `?sample=<variant>` names when there is one, else the one the
 * thing's id names, else the route's own; a copy, so nothing a page does changes it. A write sends nothing and says so. */
async function fromSample(method: Method, path: string, values?: Record<string, unknown>): Promise<unknown> {
  if (method !== "get") throw new ApiError(SAMPLE_WRITE, SAMPLE_STATUS);
  const name = fixtureName(path);
  const variant = new URLSearchParams(window.location.search).get("sample");
  const load = [variant, variantOf(values)].map((v) => (v ? FIXTURES[`${SAMPLE_DIR}${name}@${v}.json`] : undefined))
    .find((found) => found !== undefined) ?? FIXTURES[`${SAMPLE_DIR}${name}.json`];
  if (load === undefined) throw new ApiError(`Sample data holds no reply for GET ${path}.`, SAMPLE_STATUS);
  const data = structuredClone(await load());
  if (isObject(data) && REFUSAL in data) {
    const { status, body } = data[REFUSAL] as { status: number; body: unknown };
    throw answered(method, path, status, body);
  }
  return data;
}

/** A reply that isn't a success, as one sentence: a planned route's 404 says it isn't connected yet. */
function answered(method: Method, path: string, status: number, body: unknown): ApiError {
  if (status === 404 && plannedBy(path, method) !== null) return new ApiError(NOT_CONNECTED, 404);
  return refusal(status, body, method);
}

// --------------------------------------------------------------- a write that may have gone through (issue 2378)

const PROXY = new Set([502, 504]);                     // tailscale serve's own, when the API died or was too slow (issue 2392)
const BY_ITSELF = "/api/waited";                       // Proof's own report of a wait: no press of the user's, nothing to look at
let readAgain: (() => void) | null = null;

/** What reads the page's data again after a write that may have gone through: the query client's afterAction, set by
 * makeQueryClient, so it holds for every write, through a mutation or not. */
export function onMaybeDone(run: () => void): void {
  readAgain = run;
}

/** A write's failure that leaves it unknown whether it was done: the page's data is read again, then it is thrown. */
function maybeDone(path: string, error: ApiError): ApiError {
  error.maybeDone = true;
  if (path !== BY_ITSELF) readAgain?.();
  return error;
}

/** A dropped connection as one sentence: a read's is its line alone, a write's adds the doubt. */
function dropped(method: Method, path: string, line: string, status: number): ApiError {
  return method === "get" ? new ApiError(line, status) : maybeDone(path, new ApiError(`${line} ${MAYBE_DONE}`, status));
}

async function request(method: Method, path: string, ask: { path?: unknown; query?: unknown; body?: unknown; keepalive?: boolean;
                                                             signal?: AbortSignal }, pdf = false): Promise<unknown> {
  if (inSample()) {
    if (pdf) throw new ApiError(SAMPLE_NO_PDF, SAMPLE_STATUS);
    return fromSample(method, path, ask.path as Record<string, unknown> | undefined);
  }
  const url = address(path, ask.path as Record<string, unknown> | undefined, ask.query as Record<string, unknown> | undefined);
  const headers: Record<string, string> = { Accept: pdf ? "application/pdf" : "application/json" };
  // A PDF revalidates: the browser sends its ETag and a 304 gives back the bytes it kept (the plan's B18).
  const init: RequestInit = { method: method.toUpperCase(), headers, cache: pdf ? "no-cache" : "no-store",
                              credentials: "same-origin" };
  if (method !== "get" && method !== "delete") {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(ask.body ?? {});
  }
  if (ask.signal) init.signal = ask.signal;
  if (ask.keepalive) init.keepalive = true;
  let reply: Response;
  try {
    reply = await fetch(url, init);
  } catch (e) {
    if (ask.signal?.aborted) throw e;                  // the caller let go of it: no sentence to show
    throw dropped(method, path, NO_SERVER, 0);
  }
  if (pdf && reply.ok) {
    try {
      return await reply.arrayBuffer();
    } catch (e) {
      if (ask.signal?.aborted) throw e;
      throw new ApiError(UNREACHABLE, reply.status);
    }
  }
  let body: unknown;
  try {
    body = await reply.json();
  } catch {
    body = undefined;
  }
  const its = isObject(body) && "detail" in body;      // the API's own words, never a proxy's
  if (method !== "get" && PROXY.has(reply.status) && !its) throw dropped(method, path, UNREACHABLE, reply.status);
  if (!reply.ok) {
    const error = answered(method, path, reply.status, body);
    throw method !== "get" && reply.status === 500 ? maybeDone(path, error) : error;
  }
  if (body === undefined) throw dropped(method, path, UNREACHABLE, reply.status);   // cut off on its way back
  return body;
}

/** GET a route Proof reads; its reply typed from schema.ts, or from planned.ts while it is planned. */
export function get<P extends GetPath>(path: P, ...ask: object extends Ask<P> ? [Ask<P>?] : [Ask<P>]): Promise<Reply<P>> {
  return request("get", path, ask[0] ?? {}) as Promise<Reply<P>>;
}

/** POST, PUT, PATCH or DELETE a route: POST, PUT and PATCH with Content-Type application/json and a body, {} when none
 * is given; DELETE with no body. */
export function send<M extends Write, P extends WritePath<M>>(method: M, path: P,
                                                              ...ask: object extends Ask<P, M> ? [Ask<P, M>?] : [Ask<P, M>]): Promise<Reply<P, M>> {
  return request(method, path, ask[0] ?? {}) as Promise<Reply<P, M>>;
}

/** A page's PDF as bytes: the application's page, or a revised page waiting (issue 468). */
export function getPdf(path: "/api/applications/{application_id}/resume", ask: { path: { application_id: number };
                                                                               signal?: AbortSignal }): Promise<ArrayBuffer> {
  return request("get", path, ask, true) as Promise<ArrayBuffer>;
}
