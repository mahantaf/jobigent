// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md), issue 2146: a row
// whose review the route would refuse, its posting gone from its board or its review parked, says "not reviewed" and
// offers no Review. In jsdom, no network.

import { QueryClientProvider } from "@tanstack/react-query";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import { makeQueryClient } from "../src/api/queries";
import type { PostingRow } from "../src/pages/postings/model";
import { PostingsTable, type TableProps } from "../src/pages/postings/Table";
import postings from "../sample/postings.json";

const PAGE = (postings as unknown as { rows: PostingRow[] }).rows.find((r) => r.id === 1408)!;
const BARE: PostingRow = { ...PAGE, review_score: null, review_verdict: null };

function drawn(row: PostingRow): string {
  const props = { rows: [row], filters: {}, order: { key: "fit", dir: "desc" }, onOrder: () => {}, ticked: new Set<number>(),
                  onTick: () => {}, onTickAll: () => {}, night: () => false, mine: false, loading: false, empty: "",
                  opened: null } as unknown as TableProps;
  return renderToStaticMarkup(h(QueryClientProvider, { client: makeQueryClient() },
                                h(MemoryRouter, null, h(PostingsTable, props))));
}

it.each([
  ["takes one", BARE, true],
  ["left its board", { ...BARE, state: "expired" }, false],
  ["has its review parked", { ...BARE, review_parked: true }, false],
])("a page not reviewed whose posting %s", (_, row, offered) => {
  const html = drawn(row as PostingRow);
  expect(html.includes("data-review-ask")).toBe(offered);
  expect(html).toContain("not reviewed");
});
