// Implements docs/architecture.md §6 (Proof, the new interface: The one fetch), issue 2378: a write that fails with a 500
// or a dropped connection may have gone through, so its words say to look first and the page's data is read again; a
// read keeps its line and asks nothing again, and nothing is ever sent twice.

import { QueryObserver, type QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, BROKE, BROKE_WRITE, MAYBE_DONE, NO_SERVER, UNREACHABLE, get, refusal, send } from "../src/api/client";
import { makeQueryClient, queryOptions } from "../src/api/queries";

const ALARMS = "GET /api/alarms";
let asked: string[];
let client: QueryClient;
let stop: () => void;

/** fetch where the page's own read, the alarms, always works, and everything else does what `fails` does. */
function api(fails: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit) => {
    const what = `${init.method} ${url}`;
    asked.push(what);
    return what === ALARMS ? Promise.resolve(new Response("{}", { status: 200 })) : fails();
  }));
}

const answers = (status: number, body: string) => () => Promise.resolve(new Response(body, { status }));
const drops = () => Promise.reject(new TypeError("Failed to fetch"));
const read = () => get("/api/activity");
const write = () => send("post", "/api/applications/{application_id}/sent",
                         { path: { application_id: 4 }, body: { date: "2026-12-30" } });

/** What failed, once a page showing the alarms has drawn, and what was asked from the press on. */
async function press(go: () => Promise<unknown>): Promise<{ error: ApiError; after: string[] }> {
  stop = new QueryObserver(client, queryOptions("alarms")).subscribe(() => {});
  await vi.waitFor(() => expect(client.isFetching()).toBe(0));
  asked = [];
  const error = await go().then(() => null, (e: unknown) => e);
  if (!(error instanceof ApiError)) throw new Error("it didn't fail as an ApiError");
  await new Promise((resolve) => setTimeout(resolve, 0));
  return { error, after: asked };
}

beforeEach(() => {
  asked = [];
  stop = () => {};
  client = makeQueryClient();
});

afterEach(() => {
  stop();
  client.clear();
  vi.unstubAllGlobals();
});

describe("a 500", () => {
  it("on a write says to look first, in the API's words or with none, and reads the page again", async () => {
    expect(BROKE_WRITE).toBe("Something broke, so this may not have been done. Look before you press it again; it is noted.");
    api(answers(500, JSON.stringify({ detail: BROKE_WRITE, error_id: "3f9a1c2e" })));
    const { error, after } = await press(write);
    expect([error.message, error.status, error.data]).toEqual([BROKE_WRITE, 500, { error_id: "3f9a1c2e" }]);
    expect(after).toEqual(["POST /api/applications/4/sent", ALARMS]);
    api(answers(500, "Internal Server Error"));
    expect((await write().catch((e: unknown) => e) as ApiError).message).toBe(BROKE_WRITE);
  });

  it("on a read keeps its line and asks nothing again", async () => {
    api(answers(500, "Internal Server Error"));
    const { error, after } = await press(read);
    expect([error.message, after]).toEqual([BROKE, ["GET /api/activity"]]);
    expect(refusal(500, undefined).message).toBe(BROKE);
  });
});

describe("a dropped connection", () => {
  it("on a write adds that it may have gone through, and reads the page again", async () => {
    expect(MAYBE_DONE).toBe("It may have gone through: look before you press it again.");
    api(drops);
    const { error, after } = await press(write);
    expect([error.message, error.status]).toEqual([`${NO_SERVER} ${MAYBE_DONE}`, 0]);
    expect(after).toEqual(["POST /api/applications/4/sent", ALARMS]);
  });

  it("on a write whose reply was cut off says the same after its own line", async () => {
    api(answers(200, '{"id": 4, "sta'));
    const { error, after } = await press(write);
    expect(error.message).toBe(`${UNREACHABLE} ${MAYBE_DONE}`);
    expect(after).toEqual(["POST /api/applications/4/sent", ALARMS]);
  });

  it("on a read keeps its line and asks nothing again", async () => {
    api(drops);
    const { error, after } = await press(read);
    expect([error.message, after]).toEqual([NO_SERVER, ["GET /api/activity"]]);
  });
});

it("a refusal, which did nothing, and Proof's own report of a wait read nothing again", async () => {
  api(answers(409, JSON.stringify({ detail: "Already sent." })));
  const { error, after } = await press(write);
  expect([error.message, after]).toEqual(["Already sent.", ["POST /api/applications/4/sent"]]);
  api(drops);
  asked = [];
  await send("post", "/api/waited", { body: { page: "postings", kind: "open", ms: 3400, server_ms: 300,
                                             download_ms: 2800, rest_ms: 300, bytes: 3300000 } }).catch(() => undefined);
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(asked).toEqual(["POST /api/waited"]);
});
