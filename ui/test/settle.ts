// Implements docs/architecture.md §6 (Proof, the new interface: The contract), in jsdom: a stubbed fetch's reply that
// counts as in flight until the client has read it, and the wait on every one. A reply's body is read, and React Query
// draws it, on later turns of the page's tasks, so a count of promise turns could end before a price was on the page
// (issue 1498).

import { act } from "react";
import { afterEach } from "vitest";

/** This test's replies not read yet. Each test has its own set, so a reply read after its own test ended is not counted
 * out of the next one's (issue 1563). */
let inFlight = new Set<Response>();

afterEach(() => { inFlight = new Set(); });

/** A stubbed fetch's reply, in flight from the ask until its body is read as JSON, as the client reads each one. */
export function answer(body: unknown, status = 200): Response {
  const reply = new Response(JSON.stringify(body), { status });
  const read = reply.json.bind(reply);
  reply.json = () => read().finally(() => { inFlight.delete(reply); });
  inFlight.add(reply);
  return reply;
}

/** Waits until no reply is in flight and none was asked for over three turns of the page's tasks, as the page
 * harness's `idle`: each has landed and drawn. On real timers only. */
export async function settle(): Promise<void> {
  for (let quiet = 0; quiet < 3;) {
    await act(async () => { await new Promise((next) => setTimeout(next, 0)); });
    quiet = inFlight.size === 0 ? quiet + 1 : 0;
  }
}
