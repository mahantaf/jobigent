// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). The Postings
// table (the plan's R2, §4.2, §4.15, §7.1 moment 16 and §17.5): Tick, Company, Role, Fit, Why, Verdict, State, Added,
// Updated, Link, the row's Triage and Tailor and its menu (Tailor anyway on a knockout or a rejected skip, its "knockout" tag beside the
// company, and the check's word after the fit: "unchecked", "Nothing to check" or "Check off", issue 931), each row two lines high and keyed, so a refresh keeps scroll,
// focus, an open menu and the ticks. A row being triaged or tailored says so under State, with the working mark, and one whose job
// waits for a batch how long under Why, with Now (issues 2079 and 2456).
// Sorting is the server's: a header's click asks for its order, its arrow and
// aria-sort following what is on screen. Where the width isn't there Link folds away first, then Updated,
// then Added (the posting's drawer holds them, issue 2370), and the dates' sorts are in Sort by. At 860 px and narrower
// each row is a card: company, tags and fit; role and
// location; one line of why; verdict and actions. While the first read is out the table's own box holds grey rows of
// the final height, and the rows fade in there; while another page, sort, filter or tab loads, the rows stay and a
// 2 px bar runs on the box's top edge. A row's role opens the posting's drawer (issue 479), and so does a click
// anywhere else on the row but its tick box, its links and its buttons, which follows the role's link (issue 859).
// The row's Job page, CV and Questions are buttons under its actions (issues 1091 and 1092, Robin's review of Dec 6,
// items 3, 9 and 11; RowLinks), and the page's review under the fit ("page 72.3, revise", item 6). Issue 1081, the
// same review's items 19, 20 and 17: every sortable header marked as one, a faint arrow on those not in use; Select all
// in the Tick column's header (and above the cards on a phone), the rows of this page only; and every cell's text
// wrapping inside its own column. A link whose page isn't read yet has its state in Why, with Retry and Paste the
// description once its read failed, in place of Triage and Tailor (LinkRead.tsx, issue 1706). State says
// where the posting is in plain words, linked to its page, or to its application once sent (issue 1930). A page with no
// review says "not reviewed" under the fit and has Review and its price with the row's actions (issue 2066).

import { type ReactNode, useRef } from "react";
import { Link, useLocation } from "react-router";
import { Fit, Pill, Tag, type Tone, PRIORITY_HOVER } from "../../kit/Marks";
import { NoteMark } from "../../kit/Notes";
import { followTitle } from "../../kit/rowClick";
import { RowBatchWait } from "../../kit/BatchWait";
import { EdgeBar } from "../../kit/Table";
import { NotReviewed } from "../tonight/NotReviewed";
import { RowLinks } from "./RowLinks";
import { ClosedTag } from "./OpenCheck";
import { LinkReadActions, LinkReadLine, titleOf } from "./LinkRead";
import { pageReviewWords } from "./links";
import { NightCancelButton, RestoreButton, RowMenu, TailorAnywayButton, TailorButton, TriageButton, UnarchiveButton } from "./Actions";
import {
  COLUMNS, type Filters, FROM_ROW, type Order, type PostingRow, type PostingSort, RULE_TAGS, VERDICT_WORDS, ariaSort,
  checkWord, clicked, fullDate,
  knockoutWords, linksOf, nightTailor, notRead, offersAnyway, settled, shortDate, stateLink, stateWords, tailorsAnyway, whyOf, workingWord,
} from "./model";

/** A click anywhere on a row follows its role's link (issue 859). */
const OPEN_ROW = followTitle("a[data-open-posting]");

/** Select all's name: the rows on this page, never the whole list (issue 1081). */
export const SELECT_ALL = "Select all on this page";

/** A row that takes a tick: not applied, not sent, not archived (§6, issue 211). */
export function takesTick(row: PostingRow): boolean {
  return !settled(row) && row.archived_at === null;
}

const TONE: Readonly<Record<string, Tone>> = { apply: "go", consider: "accent", skip: "stop", blocked: "stop" };

export interface TableProps {
  readonly rows: readonly PostingRow[];
  readonly filters: Filters;
  readonly order: Order;
  readonly onOrder: (order: Order) => void;
  readonly ticked: ReadonlySet<number>;
  readonly onTick: (id: number, on: boolean) => void;
  /** Select all: every row on the page that takes a tick, ticked, or none (issue 1081). */
  readonly onTickAll: (on: boolean) => void;
  readonly night: (row: PostingRow) => boolean;
  /** Whether a posting he added says so: on All, where both kinds are. */
  readonly mine: boolean;
  /** "first" while no rows are here yet, "again" while another page, sort, filter or tab loads. */
  readonly loading: "first" | "again" | false;
  readonly empty: string;
  /** A posting opened from elsewhere: its row is marked. */
  readonly opened: number | null;
  readonly skeletonRows?: number;
}

function Header({ label, sort, order, onOrder }: { label: string; sort: PostingSort | undefined; order: Order;
                                                   onOrder: (o: Order) => void }) {
  if (!sort) return <>{label}</>;
  const now = ariaSort(order, sort);
  return (
    <button type="button" className="ps-sort" onClick={() => onOrder(clicked(order, sort))} data-sort={sort}
            title={`Sort by ${label.toLowerCase()}`}>
      {label}
      {now === "none" ? <span className="ps-sort-idle" aria-hidden="true">{" ↕"}</span>
        : <span aria-hidden="true">{now === "ascending" ? " ▲" : " ▼"}</span>}
    </button>
  );
}

function Skeleton({ count }: { count: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, r) => (
        <tr key={`skel-${r}`} className="ps-row skel-row" aria-hidden="true" data-skel="">
          <td className="c-tick" />
          {COLUMNS.map((c, i) => (
            <td key={c.key} className={c.folds ? `ps-fold-${c.key}` : undefined}>
              <span className="skel" style={{ width: `${[72, 58, 66, 49, 61][(r + i) % 5]}%` }} />
            </td>
          ))}
          <td className="ps-acts" />
        </tr>
      ))}
    </>
  );
}

/** A posting's page that waits unreviewed: neither sent nor reviewed. */
function unreviewed(row: PostingRow): boolean {
  return row.page_application_id !== null && !row.sent && row.review_score === null;
}

/** Whether Review would be taken: POST /api/review refuses a page whose posting isn't tailored any more, as one that left
 * its board, and one whose review is parked on Tonight (issue 2146). */
function takesReview(row: PostingRow): boolean {
  return unreviewed(row) && row.state === "tailored" && row.archived_at === null && row.pending_job === null && !row.review_parked;
}

function Actions({ row, filters, name }: { row: PostingRow; filters: Filters; name: string }) {
  const { search } = useLocation();
  let buttons: ReactNode = null;
  if (row.archived_at !== null) buttons = <UnarchiveButton row={row} />;
  else if (filters.view === "dropped" && row.state === "rejected") buttons = <RestoreButton row={row} />;
  else if (row.link_read) buttons = <LinkReadActions row={row} />;
  else if (nightTailor(row)) buttons = <><TailorButton row={row} now /><NightCancelButton row={row} /></>;   // issue 945
  else if (notRead(row)) {
    buttons = <><TriageButton row={row} /><TailorButton row={row} />{tailorsAnyway(row) ? <TailorAnywayButton row={row} /> : null}</>;
  } else if (offersAnyway(row)) buttons = <TailorAnywayButton row={row} />;
  return (
    <>
      <div className="ps-act-row">
        {buttons}
        {takesReview(row)
          ? <NotReviewed posting={row.id} company={row.company} said={false} /> : null}
        <RowMenu row={row} />
      </div>
      <div className="ps-act-links"><RowLinks url={row.url} applicationId={row.page_application_id} name={name}
                drawer={{ pathname: `/postings/${row.id}`, search, state: FROM_ROW }} /></div>
    </>
  );
}

function PostingLine({ row, filters, ticked, onTick, night, mine, opened }: {
  row: PostingRow; filters: Filters; ticked: boolean; onTick: (id: number, on: boolean) => void;
  night: (row: PostingRow) => boolean; mine: boolean; opened: boolean;
}) {
  const why = whyOf(row, night(row));
  const said = <span className={`ps-why-text ${why.kind}`} title={why.whole ?? why.text}>{why.text}</span>;
  const { search } = useLocation();                    // the address's Has a note stays as the drawer opens
  const title = titleOf(row);
  const name = [row.company, title].filter(Boolean).join(", ") || `Posting ${row.id}`;
  const tickable = takesTick(row);
  const rule = row.decided_by === "gate_1" && row.gate_1_reason ? RULE_TAGS[row.gate_1_reason] ?? null : null;
  const classes = ["ps-row", ticked ? "ticked" : "", rule && row.triage_verdict === "skip" ? "dim" : "",
                   opened ? "opened" : ""].filter(Boolean).join(" ");
  const links = linksOf(row);
  const where = stateWords(row, filters.view === "dropped");
  const working = workingWord(row) !== null;
  const goes = stateLink(row, filters.view === "dropped");
  const word = checkWord(row);
  const knocked = knockoutWords(row);
  const review = pageReviewWords(row.review_score, row.review_verdict)
    ?? (unreviewed(row) ? "not reviewed" : null);
  const fit = (
    <>
      <Fit value={row.triage_score} />
      {word ? <span className="ps-check" data-check-word="">{word}</span> : null}
      {review ? <span className="ps-review" data-review="" title="The newest page's review">{review}</span> : null}
    </>
  );
  return (
    <tr className={classes} data-k={`p-${row.id}`} data-row={row.id} onClick={OPEN_ROW}>
      <td className="c-tick">
        {tickable ? (
          <label className="tick">
            <input type="checkbox" checked={ticked} aria-label={`Tick ${name}`}
                   onChange={(e) => onTick(row.id, e.target.checked)} />
          </label>
        ) : null}
      </td>
      <td className="ps-co">
        <span className="ps-co-name">{row.company ?? "No company"}</span>
        {row.by_hand_priority !== undefined ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${row.by_hand_priority}`}</span> : null}
        {mine && row.added_by === "you" ? <Tag title="You added this posting">you</Tag> : null}
        {rule ? <Tag title="The rule that skipped it, with no model call">{rule}</Tag> : null}
        {knocked.length ? <Tag title={knocked.join(" · ")}>knockout</Tag> : null}
        <span className="ps-card-fit">{fit}</span>
      </td>
      <td className="ps-role">
        <span className="ps-title-line">
          <Link to={{ pathname: `/postings/${row.id}`, search }} state={FROM_ROW} className="ps-title"
                title={title ?? undefined} data-open-posting={row.id}>{title ?? "No title"}</Link>
          {row.note_count > 0 ? <NoteMark first={row.note_first} /> : null}
          <ClosedTag p={row} />
        </span>
        <span className="ps-loc">{row.location ?? "No location"}</span>
      </td>
      <td className="ps-fit">{fit}</td>
      <td className="ps-why">
        {row.link_read ? <LinkReadLine row={row} />
          : why.kind === "pending" ? <RowBatchWait row={row} fallback={said} short />
            : <>{said}<RowBatchWait row={row} short /></>}
      </td>
      <td className="ps-verdict">
        {row.triage_verdict ? <Pill tone={TONE[row.triage_verdict] ?? "plain"}>{VERDICT_WORDS[row.triage_verdict]}</Pill> : null}
      </td>
      <td className={working ? "ps-state working" : "ps-state"}>
        {working ? <i className="dot busy" aria-hidden="true" /> : null}
        {goes ? <Link to={goes} state={{ from: `/postings${search}` }} aria-label={`${where}: ${name}`} data-state-link="">{where}</Link>
          : where}
      </td>
      <td className="ps-date ps-fold-added" title={fullDate(row.first_seen)}>{shortDate(row.first_seen)}</td>
      <td className="ps-date ps-fold-updated" title={[fullDate(row.last_activity_at), row.last_activity_said].filter(Boolean).join(": ")}>
        {shortDate(row.last_activity_at)}
      </td>
      <td className="ps-link ps-fold-link">
        {links.map((l, i) => (
          <span key={i} className="ps-link-one">
            {l.href ? <a href={l.href} target="_blank" rel="noopener noreferrer" title={l.title}>{l.label}</a>
              : <span title={l.title}>{l.label}</span>}
          </span>
        ))}
      </td>
      <td className="ps-acts"><Actions row={row} filters={filters} name={name} /></td>
    </tr>
  );
}

/** Select all: checked when every row on the page that takes a tick is ticked, mixed when some are. */
function SelectAll({ rows, ticked, onTickAll, id }: { rows: readonly PostingRow[]; ticked: ReadonlySet<number>;
                                                     onTickAll: (on: boolean) => void; id: string }) {
  const tickable = rows.filter(takesTick);
  const on = tickable.filter((r) => ticked.has(r.id)).length;
  const all = tickable.length > 0 && on === tickable.length;
  return (
    <input type="checkbox" id={id} checked={all} disabled={tickable.length === 0} aria-label={SELECT_ALL}
           ref={(el) => {
             if (el) el.indeterminate = on > 0 && !all;
           }}
           onChange={(e) => onTickAll(e.target.checked)} data-select-all="" />
  );
}

export function PostingsTable({ rows, filters, order, onOrder, ticked, onTick, onTickAll, night, mine, loading, empty, opened,
                                skeletonRows = 6 }: TableProps) {
  const skeleton = loading === "first" && rows.length === 0;
  const wasSkeleton = useRef(false);
  const landing = useRef(false);
  if (skeleton) landing.current = false;
  else if (wasSkeleton.current) landing.current = true;
  wasSkeleton.current = skeleton;
  return (
    <div className="tblwrap ps-wrap" aria-busy={loading !== false || undefined} data-table="">
      <EdgeBar on={loading === "again"} label="Loading postings" />
      {skeleton ? <p className="vh" role="status">Loading postings.</p> : null}
      {!skeleton && rows.length > 0 ? (
        <label className="ps-selall" htmlFor="ps-selall-card">
          <SelectAll rows={rows} ticked={ticked} onTickAll={onTickAll} id="ps-selall-card" />
          <span>Select all</span>
        </label>
      ) : null}
      {!skeleton && rows.length === 0 ? <p className="tbl-empty" data-empty="">{empty}</p> : (
        <table className="tbl ps-tbl" aria-label="Postings">
          <thead>
            <tr>
              <th className="c-tick" scope="col">
                <span className="vh">Ticked</span>
                {skeleton ? null : (
                  <label className="tick" title={SELECT_ALL}>
                    <SelectAll rows={rows} ticked={ticked} onTickAll={onTickAll} id="ps-selall" />
                  </label>
                )}
              </th>
              {COLUMNS.map((c) => (
                <th key={c.key} scope="col" className={[c.folds ? `ps-fold-${c.key}` : "", `ps-h-${c.key}`].filter(Boolean).join(" ")}
                    aria-sort={c.sort ? ariaSort(order, c.sort) : undefined}>
                  <Header label={c.label} sort={c.sort} order={order} onOrder={onOrder} />
                </th>
              ))}
              <th className="ps-acts" scope="col"><span className="vh">Actions</span></th>
            </tr>
          </thead>
          <tbody className={landing.current ? "landing" : undefined}>
            {skeleton ? <Skeleton count={skeletonRows} /> : rows.map((row) => (
              <PostingLine key={row.id} row={row} filters={filters} ticked={ticked.has(row.id)} onTick={onTick}
                           night={night} mine={mine} opened={opened === row.id} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
