// Implements docs/architecture.md §6 (Proof, the new interface: The harness; issue 1817), in jsdom: what GET
// /api/applications/page answers for a list of rows, by each request's query, as the route does over the database and
// tests/ui/applications_page.py does for the browser tests: `page.answer("GET", PAGE, paged(rows))`.

import { type AppPage, type AppRow, OUTCOMES, isFilled } from "../src/pages/applications/model";

export const PAGE = "/api/applications/page";
const RANK = new Map(OUTCOMES.map(([k], i) => [k as string, i]));

export function paged(list: readonly unknown[]): (query: URLSearchParams) => AppPage {
  const rows = list as readonly AppRow[];
  return (query) => {
    const words = (query.get("q") ?? "").toLowerCase().split(/\s+/).filter(Boolean);
    const found = rows.filter((r) => words.every((w) => `${r.company ?? ""} ${r.title ?? ""}`.toLowerCase().includes(w)));
    const newest = (a: AppRow, b: AppRow) => (b.submitted_at ?? "").localeCompare(a.submitted_at ?? "") || b.id - a.id;
    const sent = found.filter((r) => r.submitted_at !== null).sort(newest);
    const sort = query.get("sort") ?? "sent";
    const sign = query.get("dir") === "asc" ? 1 : -1;
    const by = (a: AppRow, b: AppRow) => sort === "sent" ? -sign * newest(a, b)
      : sort === "outcome" ? sign * (RANK.get(a.outcome)! - RANK.get(b.outcome)!) || newest(a, b)
        : sign * (a[sort as "company"] ?? "").localeCompare(b[sort as "company"] ?? "", "en", { sensitivity: "base" }) || newest(a, b);
    const kept = sent.filter((r) => [null, r.outcome].includes(query.get("outcome") as AppRow["outcome"] | null)).sort(by);
    const size = Number(query.get("size") ?? 25) as AppPage["size"];
    const pages = Math.max(1, Math.ceil(kept.length / size));
    const page = Math.min(Number(query.get("page") ?? 1), pages);
    return {
      sent: kept.slice((page - 1) * size, page * size), total: kept.length, page, pages, size,
      sent_total: rows.filter((r) => r.submitted_at !== null).length,
      counts: Object.fromEntries(OUTCOMES.map(([k]) => [k, sent.filter((r) => r.outcome === k).length])) as AppPage["counts"],
      filled: found.filter(isFilled), opened: rows.find((r) => String(r.id) === query.get("open")) ?? null,
    };
  };
}
