// Implements docs/architecture.md §6 (Proof, the new interface: Routes not served yet; Sample data), issue 460: the
// planned list and the queries marked planned agree, none planned since issue 487, and a served route's failures are
// its own (a planned route's 404 is ui/test/planned-404-487.test.ts's); in sample mode every read answers from its
// fixture and sends nothing, a variant is chosen by `?sample=<variant>`, and a write changes nothing.

import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, SAMPLE_WRITE, fixtureName, get, inSample, send } from "../src/api/client";
import { PLANNED, plannedBy } from "../src/api/planned";
import { QUERIES } from "../src/api/queries";

function answering(status: number, body: unknown): string[] {
  const urls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify(body), { status });
  }));
  return urls;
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

function at(search: string) {
  window.history.replaceState(null, "", `/next/${search}`);
}

afterEach(() => {
  at("");
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("a planned route", () => {
  it("names the issue that serves it, and every planned query is in planned.ts", () => {
    expect(plannedBy("/api/tonight", "get")).toBeNull();          // served since issue 409, connected by issue 487
    expect(plannedBy("/api/estimates", "get")).toBeNull();        // its ranges served since issue 410
    expect(plannedBy("/api/alarms", "get")).toBeNull();
    for (const q of Object.values(QUERIES)) {
      if ("planned" in q) expect(plannedBy(q.path, "get")).toBe(q.planned);
    }
    expect(Object.keys(PLANNED).every((path) => path.startsWith("/api/"))).toBe(true);
  });

  it("a served route's 404 and its other failures are its own refusals", async () => {
    answering(404, { detail: "No such application." });
    expect((await failure(get("/api/applications/{application_id}/cost", { path: { application_id: 4 } }))).message)
      .toBe("No such application.");
    answering(409, { detail: "Busy." });
    expect((await failure(get("/api/tonight"))).message).toBe("Busy.");
  });

  it("answers from the API once it is served", async () => {
    answering(200, { needs: [] });
    const reply = await get("/api/tonight");
    expect(reply.needs).toEqual([]);
  });
});

describe("sample mode", () => {
  it("holds only with ?sample in the built app, or under npm run dev", () => {
    expect(inSample()).toBe(false);
    at("?sample");
    expect(inSample()).toBe(true);
    at("");
    vi.stubEnv("MODE", "development");
    expect(inSample()).toBe(true);
  });

  it("names each route's fixture by its path", () => {
    expect(fixtureName("/api/applications/{application_id}/cost")).toBe("applications.{application_id}.cost");
    expect(fixtureName("/api/meta")).toBe("meta");
  });

  it("answers every read from its fixture and sends nothing", async () => {
    const urls = answering(200, { build: "from the API", screen: false });
    at("?sample");
    expect(await get("/api/meta")).toEqual({ build: null, screen: true });
    const live = await get("/api/applications/{application_id}/live", { path: { application_id: 9 } });
    expect(live.state).toBe("live");
    expect((await get("/api/tonight")).ready.length).toBeGreaterThan(0);
    expect(urls).toEqual([]);
  });

  it("takes the variant ?sample=<variant> names, else the route's own", async () => {
    answering(200, {});
    at("?sample=empty");
    expect(await get("/api/alarms")).toEqual([]);
    expect(await get("/api/meta")).toEqual({ build: null, screen: true });
    at("?sample=error");
    expect((await failure(get("/api/activity"))).status).toBe(500);
  });

  it("answers a write with one sentence, sends nothing and changes nothing", async () => {
    const urls = answering(200, { job_id: 1 });
    at("?sample");
    const before = await get("/api/alarms");
    const e = await failure(send("put", "/api/nightly", { body: { on: false } }));
    expect(e.message).toBe(SAMPLE_WRITE);
    expect(SAMPLE_WRITE).toBe("Sample data: nothing was sent.");
    (before as unknown[]).length = 0;                      // a page changing its copy changes no fixture
    expect(await get("/api/alarms")).toHaveLength(2);
    expect(urls).toEqual([]);
  });

  it("never reads a fixture without it", async () => {
    const urls = answering(200, { build: "abc", screen: false });
    expect(await get("/api/meta")).toEqual({ build: "abc", screen: false });
    expect(urls).toEqual(["/api/meta"]);
  });
});
