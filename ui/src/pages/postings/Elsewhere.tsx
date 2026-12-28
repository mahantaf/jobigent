// Implements docs/architecture.md §6 (Proof, the new interface: Postings, Tonight and Applications;
// docs/console/postings.md, "Elsewhere"). The line under a search that matches nothing on its page (issue 1922): how
// many the same words find in each other list, each a link that opens it there (places.ts). It asks only while it
// is drawn, and never says there is none before every list has answered: one that can't be read says so, with Try again, which asks
// the lists that failed once more (issue 2015). ArchivedToo is
// the line of a search on All that does find something (issue 1930): how many archived postings match too, and Show them.

import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { Link } from "react-router";
import { queryOptions } from "../../api/queries";
import type { AppPage } from "../applications/model";
import {
  ARCHIVED_LOOKING, ARRIVE, archivedAddress, archivedMatches, archivedQuery, archivedUnread, countQuery, lookingWords, nowhereWords,
  placesOf, unreadWords,
} from "./places";
import type { PostingsPage } from "./model";
import "./elsewhere.css";

export interface ElsewhereProps {
  /** The words the page's own search has just matched nothing with. */
  readonly q: string;
  /** Applications draws it: its own list is not asked again. */
  readonly onApplications?: boolean;
  /** Tonight's Needs you, which its filter leaves out: how many of its cards hold the words, and what shows them. */
  readonly needs?: { readonly count: number; readonly show: () => void };
}

type Query = Record<string, string | number | boolean>;

export function Elsewhere({ q, onApplications = false, needs }: ElsewhereProps) {
  const live = useQuery(queryOptions("postings", { query: countQuery(q, false) as Query }));
  const archived = useQuery(queryOptions("postings", { query: countQuery(q, true) as Query }));
  const applications = useQuery({ ...queryOptions("applications", { query: { q: q.trim(), page: 1, size: 25 } }),
                                  enabled: !onApplications });
  const reads = onApplications ? [live, archived] : [live, archived, applications];
  const places = placesOf(q, live.data as PostingsPage | undefined, archived.data as PostingsPage | undefined,
                          onApplications ? undefined : applications.data as AppPage | undefined);
  const unread = reads.filter((r) => r.data === undefined && r.error !== null);
  const failed = unread[0]?.error ?? null;
  const waiting = reads.some((r) => r.data === undefined && r.error === null);
  const inNeeds = needs !== undefined && needs.count > 0 ? needs : null;
  const items = [
    ...(inNeeds ? [<button key="needs" type="button" className="linkbtn" onClick={inNeeds.show} data-place="needs">
      {`${inNeeds.count} in Needs you`}</button>] : []),
    ...places.map((p) => <Link key={p.key} to={p.to} state={ARRIVE} data-place={p.key}>{p.said}</Link>),
  ];
  return (
    <p className="elsewhere" role="status" data-found-in={waiting ? "looking" : "done"}>
      {items.length ? (
        <>{`"${q.trim()}" finds `}{items.map((item, i) => <Fragment key={item.key}>{i > 0 ? ", " : ""}{item}</Fragment>)}.</>
      ) : waiting ? lookingWords(q) : failed === null ? nowhereWords(q) : null}
      {failed !== null ? <>{` ${unreadWords(failed.message)} `}
        <button type="button" className="linkbtn" data-ask-again="" onClick={() => unread.forEach((r) => void r.refetch())}>
          Try again</button></> : null}
    </p>
  );
}

/** Under a search on All that finds something: how many archived postings hold the words too, with the link that lists
 * them. It says when it is still asking, when none match and when they can't be read, so its line is there from the start
 * and the table under it never moves (issue 1930). */
export function ArchivedToo({ q }: { readonly q: string }) {
  const { data, error } = useQuery(queryOptions("postings", { query: archivedQuery(q) as Query }));
  const total = (data as PostingsPage | undefined)?.total;
  return (
    <p className="elsewhere" role="status" data-archived-too="">
      {total === undefined ? (error === null ? ARCHIVED_LOOKING : archivedUnread(error.message)) : archivedMatches(total, q)}
      {total ? <>{" "}<Link to={archivedAddress(q)} state={ARRIVE}>Show them</Link></> : null}
    </p>
  );
}
