// Implements docs/architecture.md §6 (Proof, the new interface: Routes not served yet), issue 487: with nothing planned
// in ui/src/api/planned.ts since issue 487 connected GET /api/tonight and GET /api/estimates, its run-time list stood
// in for here with one planned route, /api/later, so the rule stays held for the next page issue that plans one: a
// planned route that answers 404 says it isn't connected yet, in one line, never a fixture in its place; its other
// failures stay its own; and a served route's 404 is its own refusal.

import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/planned", () => {
  const PLANNED: Record<string, Record<string, number>> = { "/api/later": { get: 900 } };
  return { PLANNED, plannedBy: (path: string, method: string) => PLANNED[path]?.[method] ?? null };
});

const { ApiError, NOT_CONNECTED, get } = await import("../src/api/client");
type Path = Parameters<typeof get>[0];

function answering(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

async function failure(promise: Promise<unknown>): Promise<InstanceType<typeof ApiError>> {
  try {
    await promise;
  } catch (e) {
    if (e instanceof ApiError) return e;
    throw e;
  }
  throw new Error("it succeeded");
}

afterEach(() => vi.unstubAllGlobals());

describe("a planned route", () => {
  it("answering 404 says it isn't connected yet, in one line", async () => {
    answering(404, { detail: "Not Found" });
    const e = await failure(get("/api/later" as Path));
    expect([e.message, e.status]).toEqual([NOT_CONNECTED, 404]);
    expect(NOT_CONNECTED).toBe("This part isn't connected to the API yet.");
  });

  it("its other failures stay its own, and a served route's 404 is its refusal", async () => {
    answering(409, { detail: "Busy." });
    expect((await failure(get("/api/later" as Path))).message).toBe("Busy.");
    answering(404, { detail: "Not Found" });
    expect((await failure(get("/api/tonight"))).message).toBe("Not Found");
  });
});
