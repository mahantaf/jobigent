// Implements docs/architecture.md §6 (Proof, the new interface: The contract, The query client). The queries: one
// entry per route the frame (the bell's notifications too), Tonight, Activity, Insights, the workspace, Applications,
// Postings (its drawer and Stopped by rules too) and You read, as plain
// data: its key, its path, when it refreshes, from the plan's table, and `planned` with the issue that serves it while
// its route is in planned.ts. Below the table, the one query client built from it with TanStack Query: each entry's
// timer, while-visible, wait-for-last, on-open, on-focus and after-action rules, a route's query (the days of a window,
// Postings' and Applications' filters, sort and page) in its key, a late reply dropped, and one place that asks again after an action.

import { type Mutation, MutationCache, QueryClient, type QueryKey } from "@tanstack/react-query";
import { get, type GetPath, onMaybeDone, type Reply } from "./client";

/** Where a query's timer runs: always, on Activity or Tonight only, while an ask for fixes runs, while the live view is
 * open, while one of the application's jobs runs or a fill is open, or while an item of the opened notification is worked
 * on. The page that reads it says whether it holds. */
export type While = "always" | "activity" | "tonight" | "asking-fixes" | "live-open" | "running-or-filling" | "item-working";

export interface Query {
  /** Its key in the query client; a route of one application or job adds its id after it. */
  readonly key: readonly string[];
  readonly path: GetPath;
  /** Its timer, in milliseconds, or null for none. */
  readonly everyMs: number | null;
  /** Where the timer runs, or null with no timer. */
  readonly while: While | null;
  /** The timer asks only while the tab is visible. */
  readonly whileVisible: boolean;
  /** The timer never asks while the last one waits. */
  readonly waitForLast: boolean;
  /** It is asked when its page or panel opens. */
  readonly onOpen: boolean;
  /** On focus: asked every time, only when older than staleMs, or not at all. */
  readonly onFocus: "always" | "stale" | "never";
  readonly staleMs: number | null;
  /** It is asked again after an action of the user's. */
  readonly afterAction: boolean;
  /** The issue that serves its route, while the route is in planned.ts. */
  readonly planned?: number;
}

const ON_DEMAND = { everyMs: null, while: null, whileVisible: false, waitForLast: false, onOpen: true,
                    onFocus: "stale", staleMs: 30_000, afterAction: true } as const;

export const QUERIES = {
  activity: { key: ["activity"], path: "/api/activity", everyMs: 5_000, while: "activity", whileVisible: true,
              waitForLast: true, onOpen: true, onFocus: "always", staleMs: null, afterAction: true },
  fixes: { key: ["applications", "fixes"], path: "/api/applications/{application_id}/fixes", everyMs: 3_000,
           while: "asking-fixes", whileVisible: false, waitForLast: true, onOpen: true, onFocus: "never", staleMs: null,
           afterAction: false },
  live: { key: ["applications", "live"], path: "/api/applications/{application_id}/live", everyMs: 500,
          while: "live-open", whileVisible: false, waitForLast: true, onOpen: true, onFocus: "never", staleMs: null,
          afterAction: false },
  meta: { key: ["meta"], path: "/api/meta", everyMs: 60_000, while: "always", whileVisible: true, waitForLast: false,
          onOpen: false, onFocus: "always", staleMs: null, afterAction: false },
  alarms: { key: ["alarms"], path: "/api/alarms", ...ON_DEMAND },
  estimates: { key: ["estimates"], path: "/api/estimates", ...ON_DEMAND },
  costs: { key: ["costs"], path: "/api/costs", ...ON_DEMAND },
  cost: { key: ["applications", "cost"], path: "/api/applications/{application_id}/cost", ...ON_DEMAND },
  tonight: { key: ["tonight"], path: "/api/tonight", everyMs: 5_000, while: "tonight", whileVisible: true,
             waitForLast: true, onOpen: true, onFocus: "always", staleMs: null, afterAction: true },
  // Postings' read of tonight's run, under a key of its own so Tonight's first visit is never already cached (issue 798).
  nightlyState: { key: ["tonight", "nightly-state"], path: "/api/nightly", everyMs: 5_000, while: "tonight",
                  whileVisible: true, waitForLast: true, onOpen: true, onFocus: "always", staleMs: null, afterAction: true },
  nightly: { key: ["nightly"], path: "/api/nightly", everyMs: 5_000, while: "activity", whileVisible: true,
             waitForLast: true, onOpen: true, onFocus: "always", staleMs: null, afterAction: true },
  daily: { key: ["stats", "daily"], path: "/api/stats/daily", ...ON_DEMAND },
  funnel: { key: ["funnel"], path: "/api/funnel", ...ON_DEMAND },
  kinds: { key: ["stats", "kinds"], path: "/api/stats/kinds", ...ON_DEMAND },
  profile: { key: ["you", "profile"], path: "/api/you/profile", ...ON_DEMAND },
  answers: { key: ["answers"], path: "/api/answers", ...ON_DEMAND },
  facts: { key: ["you", "facts"], path: "/api/you/facts", ...ON_DEMAND },
  applications: { key: ["applications", "list"], path: "/api/applications/page", ...ON_DEMAND },   // a page (issue 1817)
  settings: { key: ["settings"], path: "/api/settings", ...ON_DEMAND },             // Settings (issue 483)
  application: { key: ["applications", "one"], path: "/api/applications/{application_id}", everyMs: 3_000,
                 while: "running-or-filling", whileVisible: false, waitForLast: true, onOpen: true, onFocus: "always",
                 staleMs: null, afterAction: true },
  job: { key: ["jobs", "one"], path: "/api/jobs/{job_id}", ...ON_DEMAND },
  // The bell, its menu and the Notifications page, one read for all three, so their counts agree (issue 477).
  notifications: { key: ["notifications"], path: "/api/notifications", everyMs: 30_000, while: "always",
                   whileVisible: true, waitForLast: true, onOpen: true, onFocus: "always", staleMs: null,
                   afterAction: true },
  // One of them opened in place on the Notifications page (issue 2075); a key of its own, since `notifications`' holds lists.
  notification: { key: ["notification"], path: "/api/notifications/{notification_id}", everyMs: 3_000, while: "item-working",
                  whileVisible: true, waitForLast: true, onOpen: true, onFocus: "always", staleMs: null, afterAction: true },
  // Postings' list (issue 492), the posting's drawer and Stopped by rules (issue 479).
  postings: { key: ["postings"], path: "/api/postings", ...ON_DEMAND },
  posting: { key: ["postings", "one"], path: "/api/postings/{posting_id}", ...ON_DEMAND },
  postingCost: { key: ["postings", "cost"], path: "/api/postings/{posting_id}/cost", ...ON_DEMAND },
  gate1: { key: ["gate-1"], path: "/api/gate-1", ...ON_DEMAND },
  // Search and jump's one search across the console, its words in the key; asked as the user types, never again by itself
  // (issue 999).
  search: { key: ["search"], path: "/api/search", everyMs: null, while: null, whileVisible: false, waitForLast: false,
            onOpen: true, onFocus: "never", staleMs: null, afterAction: false },
} as const satisfies Record<string, Query>;

export type QueryName = keyof typeof QUERIES;

// --------------------------------------------------------------- the query client

/** The writes whose own request has landed, answered or refused: a write stays pending while the refresh after it
 * runs (`afterAction`, awaited), and the top bar counts the write only up to here (issue 858, frame/Busy.tsx). */
const landed = new WeakSet<Mutation<unknown, unknown, unknown>>();

/** Whether a write's own request has landed, though the refresh after it may still be on its way. */
export function writeLanded(mutation: Mutation<unknown, unknown, unknown>): boolean {
  return landed.has(mutation);
}

/** The one query client. Every reply is kept by key; nothing retries by itself, since the next timer or focus asks
 * again; and every action settled, through any mutation, asks again for each query whose entry says so, as does every
 * write that failed and may have gone through, a mutation or not (issue 2378). */
export function makeQueryClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, networkMode: "always", refetchOnReconnect: false },
      mutations: { retry: false, networkMode: "always" },
    },
    mutationCache: new MutationCache({
      onSuccess: (_data, _variables, _result, mutation) => void landed.add(mutation),
      onError: (_error, _variables, _result, mutation) => void landed.add(mutation),
      onSettled: () => afterAction(client),
    }),
  });
  onMaybeDone(() => void afterAction(client));
  return client;
}

/** The one place that asks again after an action: every query whose entry has afterAction, open ones at once (an
 * answer still on its way is dropped), closed ones the next time they open. */
export function afterAction(client: QueryClient): Promise<void> {
  const keys = Object.values(QUERIES).filter((q) => q.afterAction).map((q) => q.key.join("/"));
  return client.invalidateQueries({ predicate: (query) => keys.includes(keyOf(query.queryKey)) });
}

function keyOf(queryKey: QueryKey): string {
  return queryKey.filter((part) => typeof part === "string").join("/");
}

type Opened = { [N in QueryName]: (typeof QUERIES)[N]["onOpen"] extends true ? N : never }[QueryName];

export interface Reading {
  /** Whether the entry's `while` holds now: Activity open, an ask for fixes running, the live view open ... */
  readonly active?: boolean;
  /** A route of one application: its id. */
  readonly applicationId?: number;
  /** A route of one job: its id. */
  readonly jobId?: number;
  /** A route of one posting: its id (issue 479). */
  readonly postingId?: number;
  /** A route of one notification: its id, a word such as "job:12:0" (issue 2075). */
  readonly notificationId?: string;
  /** The route's query, as a window's days or GET /api/postings' filters, sort and page: sent with it and kept in its
   * key, so each is its own reply. */
  readonly query?: Readonly<Record<string, string | number | boolean | undefined>>;
}

/** A query's options for useQuery or a QueryObserver, from its entry: asked on open, its timer only while `active`
 * holds (and the tab is visible where the entry says so), never a second ask while one waits, on focus as the entry
 * says, and a reply that comes back after a newer ask began is dropped (its request is aborted). GET /api/meta, which
 * asks nothing on open, is version.ts's own. */
export function queryOptions<N extends Opened>(name: N, reading: Reading = {}) {
  const q: Query = QUERIES[name];
  const param = q.path.includes("{application_id}") ? "application_id" : q.path.includes("{job_id}") ? "job_id"
    : q.path.includes("{posting_id}") ? "posting_id" : q.path.includes("{notification_id}") ? "notification_id" : null;
  const id = param === "application_id" ? reading.applicationId : param === "job_id" ? reading.jobId
    : param === "posting_id" ? reading.postingId : param === "notification_id" ? reading.notificationId : undefined;
  if (param !== null && id === undefined) {
    throw new Error(`${q.path} needs its ${param.replace(/_id$/, "")}'s id`);
  }
  const ids = param === null ? [] : [typeof id === "string" ? { id } : id];   // a key's words name its entry (keyOf)
  const active = q.while === "always" || reading.active === true;
  const query = reading.query && Object.keys(reading.query).length ? reading.query : undefined;
  return {
    queryKey: [...q.key, ...ids, ...(query ? [query] : [])] as QueryKey,
    queryFn: ({ signal }: { signal: AbortSignal }) => (param !== null
      ? get(q.path as "/api/applications/{application_id}/cost", { path: { [param]: id } as unknown as { application_id: number }, signal })
      : query
        ? get(q.path as "/api/costs", { query: query as { days?: number }, signal })
        : get(q.path as "/api/alarms", { signal })) as Promise<Reply<(typeof QUERIES)[N]["path"]>>,
    refetchInterval: (active && q.everyMs !== null ? q.everyMs : false) as number | false,
    refetchIntervalInBackground: !q.whileVisible,
    refetchOnMount: "always" as const,
    refetchOnWindowFocus: q.onFocus === "always" ? ("always" as const) : q.onFocus === "stale",
    staleTime: q.onFocus === "stale" && q.staleMs !== null ? q.staleMs : 0,
  };
}
