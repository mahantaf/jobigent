// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). The
// Notifications page, at #/notifications: the plan's §4.14 (issue 477), and since issue 1084 only what needs him, a page
// at a time. The newest PAGE_SIZE of the last 30 days, from the one read the bell and its menu share (GET
// /api/notifications), so the counts agree; under them how many show of how many, and Show more, which asks for the
// next page with the ones drawn kept in place. Each row has Open, which opens its place and marks it read; Mark all as
// read clears the dots and the bell's count (POST /api/notifications/read), every one, past the page too. Reading one
// changes nothing on Tonight. The rows are keyed by id, so a refresh keeps scroll and focus. Its chunk loads only when
// it opens.

import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { PageLoad } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { toast } from "../../kit/Toast";
import { Row, useMarkRead, useNotifications } from "../../notifications/Bell";
import {
  ACTIVITY_LINK, EMPTY_HEAD, EMPTY_LINE, HEADING, LEDE, MARK_ALL, MARKED_ALL, NOTHING_UNREAD, type Notification,
  type Notifications, OPEN, SHOW_MORE, hasMore, placeOf, shownWords,
} from "../../notifications/model";
import "./notifications.css";

function List({ data }: { readonly data: Notifications }) {
  const navigate = useNavigate();
  const mark = useMarkRead();
  const now = new Date();
  const open = (n: Notification) => {
    if (!n.read) mark.mutate([n.id]);
    const place = placeOf(n.link);
    navigate(place, place.startsWith("/page/") ? { state: { from: "/notifications" } } : undefined);
  };
  if (data.notifications.length === 0) {
    return (
      <div className="notes-empty" data-empty="">
        <h2>{EMPTY_HEAD}</h2>
        <p>{EMPTY_LINE}</p>
      </div>
    );
  }
  return (
    <ul className="notes" aria-label={`${HEADING}: ${data.notifications.length} of ${data.total}`}>
      {data.notifications.map((n) => (
        <li key={n.id} className={`note${n.read ? "" : " unread"}`} data-note={n.id}>
          <Row n={n} now={now}
               end={<Button size="sm" onClick={() => open(n)} aria-label={`${OPEN}: ${n.title_said}`} data-open="">{OPEN}</Button>} />
        </li>
      ))}
    </ul>
  );
}

function Body({ data, error, more, onMore }: { readonly data: Notifications; readonly error: Error | null;
                                              readonly more: boolean; readonly onMore: () => void }) {
  const mark = useMarkRead();
  const markAll = () => mark.mutateAsync("all").then(() => toast(MARKED_ALL), () => undefined);
  return (
    <>
      <p className="lede notes-lede">{LEDE}</p>
      <div className="notes-bar">
        <Link to="/activity">{ACTIVITY_LINK}</Link>
        <Button onClick={markAll} disabled={data.unread === 0} title={data.unread === 0 ? NOTHING_UNREAD : undefined}
                data-mark-all="">
          {MARK_ALL}
        </Button>
      </div>
      <div className="notes-box" data-list="">
        <List data={data} />
      </div>
      {data.total > 0 ? (
        <div className="notes-more" data-more="">
          <p role="status">{shownWords(data)}</p>
          {hasMore(data) ? (
            <Button kind="outlined" size="sm" waiting={more} onClick={onMore} data-show-more="">{SHOW_MORE}</Button>
          ) : null}
        </div>
      ) : null}
      {error !== null ? (
        <p className="page-said" role="alert" data-refresh-error="">
          {`${error.message} What shows above is from the last read.`}
        </p>
      ) : null}
    </>
  );
}

export function Component() {
  const [pages, setPages] = useState(1);
  const read = useNotifications(pages);
  return (
    <PageLoad heading={HEADING} read={read} blocks={[3, 3, 3]}>
      {(data) => <Body data={data} error={read.error} more={read.isPlaceholderData}
                       onMore={() => setPages((n) => n + 1)} />}
    </PageLoad>
  );
}
