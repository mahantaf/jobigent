// Implements docs/architecture.md §6 (Proof, the new interface: The contract): the one fetch, its writes' content
// type, the three shapes of a refusal, and the sentence for an API that doesn't answer.

import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, NO_SERVER, SAMPLE_STATUS, SAMPLE_WRITE, UNREACHABLE, address, get, getPdf, refusal, send } from "../src/api/client";

type Call = { url: string; init: RequestInit };

function answering(status: number, body: unknown): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  }));
  return calls;
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (e) {
    if (e instanceof ApiError) return e;
    throw e;
  }
  throw new Error("it succeeded");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("a read", () => {
  it("asks its own origin for a path under /api/ and returns the reply", async () => {
    const calls = answering(200, { build: "abc", screen: false });
    expect(await get("/api/meta")).toEqual({ build: "abc", screen: false });
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe("/api/meta");
    expect(calls[0]!.init.method).toBe("GET");
    expect(calls[0]!.init.body).toBeUndefined();
  });

  it("fills its path's values, encoded, and its query", async () => {
    const calls = answering(200, {});
    await get("/api/applications/{application_id}/cost", { path: { application_id: 12 } });
    await get("/api/costs", { query: { days: 30 } });
    expect(calls.map((c) => c.url)).toEqual(["/api/applications/12/cost", "/api/costs?days=30"]);
    expect(address("/api/applications/{application_id}/live", { application_id: "a/../b" }))
      .toBe("/api/applications/a%2F..%2Fb/live");
  });

  it("never asks for a path outside /api/", async () => {
    const calls = answering(200, {});
    for (const path of ["/next/x", "https://example.com/api/meta", "//example.com/api/meta", "/api/../next/"]) {
      expect(() => address(path)).toThrow(/only for paths under \/api\//);
    }
    expect(calls).toHaveLength(0);
  });
});

describe("a write", () => {
  it.each(["post", "put", "patch"] as const)("%s sends Content-Type application/json and {} with no body", async (method) => {
    const calls = answering(200, { job_id: 1 });
    const path = method === "post" ? "/api/applications/{application_id}/fill"
      : method === "put" ? "/api/nightly" : "/api/applications/{application_id}";
    // @ts-expect-error each method's path, checked by hand here
    await send(method, path, { path: { application_id: 4 } });
    const headers = calls[0]!.init.headers as Record<string, string>;
    expect(calls[0]!.init.method).toBe(method.toUpperCase());
    expect(headers["Content-Type"]).toBe("application/json");
    expect(calls[0]!.init.body).toBe("{}");
  });

  it("sends its body as JSON", async () => {
    const calls = answering(200, {});
    await send("put", "/api/nightly", { body: { on: true, start: "22:00", end: "09:00", budget: 5 } });
    expect(JSON.parse(calls[0]!.init.body as string)).toEqual({ on: true, start: "22:00", end: "09:00", budget: 5 });
    expect((calls[0]!.init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });
});

describe("a refusal is one sentence", () => {
  it("a string detail, as it is", async () => {
    answering(409, { detail: "This posting is expired." });
    const e = await failure(send("post", "/api/applications/{application_id}/fill", { path: { application_id: 1 } }));
    expect([e.message, e.status, e.data]).toEqual(["This posting is expired.", 409, {}]);
  });

  it("a dict's message, the rest kept for the caller", async () => {
    answering(409, { detail: { message: "Triage it first?", confirm: "triage_posting", postings: [3], way_out: "tailor_again" } });
    const e = await failure(get("/api/alarms"));
    expect(e.message).toBe("Triage it first?");
    expect(e.data).toEqual({ confirm: "triage_posting", postings: [3], way_out: "tailor_again" });
  });

  it("a 422's list, as <field>: <message> for its first entry", async () => {
    answering(422, { detail: [{ type: "missing", loc: ["body", "viewport", "width"], msg: "Field required" },
                              { type: "missing", loc: ["body", "x"], msg: "Another" }] });
    const e = await failure(get("/api/estimates"));
    expect([e.message, e.status]).toEqual(["viewport.width: Field required", 422]);
    expect(refusal(422, { detail: [{ loc: ["query", "days"], msg: "Input should be 7 or 30" }] }).message)
      .toBe("days: Input should be 7 or 30");
  });
});

describe("an API that doesn't answer", () => {
  it("says the server can't be reached when nothing answers (issue 486)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const e = await failure(get("/api/activity"));
    expect([e.message, e.status]).toEqual([NO_SERVER, 0]);
  });

  it.each([[500, "Internal Server Error"], [502, "<html>Bad Gateway</html>"], [404, { other: 1 }], [200, "not json"]])(
    "says so for a %s that is no refusal", async (status, body) => {
      answering(status, body);
      const e = await failure(get("/api/activity"));
      expect(e.message).toBe(UNREACHABLE);
    });

  it("is told apart by its status from a write, or a PDF, that sample mode didn't send (issue 1458)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const write = () => failure(send("put", "/api/nightly", { body: { on: false } }));
    expect((await write()).status).toBe(0);
    vi.stubEnv("MODE", "development");
    const e = await write();
    expect([e.message, e.status]).toEqual([SAMPLE_WRITE, SAMPLE_STATUS]);
    expect((await failure(getPdf("/api/applications/{application_id}/resume", { path: { application_id: 1 } }))).status)
      .toBe(SAMPLE_STATUS);
    expect(SAMPLE_STATUS).not.toBe(0);
  });

  it("never falls back to sample data, and under npm run dev sends nothing: it reads the fixtures (issue 460)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    expect((await failure(get("/api/meta"))).message).toBe(NO_SERVER);
    const calls = answering(200, {});
    vi.stubEnv("MODE", "development");
    expect(await get("/api/meta")).toEqual({ build: null, screen: true });
    expect(calls).toHaveLength(0);
  });
});
