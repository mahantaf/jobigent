// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). The
// Notifications page, at #/notifications: the plan's §4.14 (issue 477), and since issue 1084 only what needs the user, a page
// at a time. The newest PAGE_SIZE of the last 30 days, from the one read the bell and its menu share (GET
// /api/notifications), so the counts agree; under them how many show of how many, and Show more, which asks for the
// next page with the ones drawn kept in place. Each row opens under itself (Opened.tsx, issue 2075), one at a time, its
// address `#/notifications?at=<id>`: the bell, its preview, Search and a reload land there with it open and in view, and
// Back closes it. Opening marks it read; Mark all as read clears the dots and the bell's count (POST
// /api/notifications/read), every one, past the page too. The rows are keyed by id, so a refresh keeps scroll and focus;
// the opened one stays where it is until the user closes it, though its last item is done and it has left the list. Its chunk
// loads only when it opens.

import { type RefObject, useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useNavigationType } from "react-router";
import { PageLoad } from "../../frame/PageLoad";
import { flash } from "../../frame/PageView";
import { Button } from "../../kit/Button";
import { rowClickOpens } from "../../kit/rowClick";
import { toast } from "../../kit/Toast";
import { Row, useMarkRead, useNotifications } from "../../notifications/Bell";
import {
  ACTIVITY_LINK, CLOSE, EMPTY_HEAD, EMPTY_LINE, HEADING, LEDE, MARK_ALL, MARKED_ALL, NOTHING_UNREAD, type Notification,
  type Notifications, OPEN, PAGE, SHOW_MORE, hasMore, noteAddress, shownWords,
} from "../../notifications/model";
import { type Kept, LEFT_LIST, drawn, keep, readId } from "./model";
import { OpenedNote } from "./Opened";
import "./notifications.css";

/** What a history entry of this page keeps: whether it was opened from the list here, so closing it goes Back to the list,
 * and when the bell or its preview chose it. */
interface Entry {
  readonly inPage?: boolean;
  readonly chosen?: number;
}

/** Brings the notification an address opened into view once it is drawn, with focus on its button and one flash, unless
 * the user has done something since, a key, a press or a scroll. Back to where a page was left keeps the page's own scroll; one
 * the user opened from the list here moves nothing but a row partly off the screen. */
function useArrival(at: string, row: RefObject<HTMLLIElement | null>, his: RefObject<string | null>): () => void {
  const nav = useNavigationType();
  const { state } = useLocation();
  const chosen = (state as Entry | null)?.chosen;
  const [ready, setReady] = useState(false);
  const acted = useRef(false);
  const back = useRef(nav === "POP");
  useEffect(() => {
    acted.current = false;
    const act = () => {
      acted.current = true;
    };
    const own = ["keydown", "pointerdown", "wheel", "touchstart"] as const;
    for (const kind of own) window.addEventListener(kind, act, { capture: true, passive: true });
    return () => {
      for (const kind of own) window.removeEventListener(kind, act, true);
    };
  }, [chosen]);
  useEffect(() => {
    if (!ready) return undefined;
    if (his.current === at) {
      his.current = null;
      row.current?.querySelector(".note")?.scrollIntoView({ block: "nearest" });
      return undefined;
    }
    const timer = window.setInterval(() => {
      if ((document.getElementById("view")?.dataset.phase ?? "showing") !== "showing") return;
      window.clearInterval(timer);
      const place = row.current;
      const left = back.current && window.scrollY > 0;
      back.current = false;
      if (place === null || acted.current || left) return;
      const box = place.getBoundingClientRect();
      if (box.top < 0 || box.bottom > window.innerHeight) place.scrollIntoView({ block: "start" });
      place.querySelector<HTMLElement>("[data-open]")?.focus({ preventScroll: true });
      flash(place);
    }, 50);
    return () => window.clearInterval(timer);
  }, [ready, chosen, at, row, his]);
  return useCallback(() => setReady(true), []);
}

interface NoteProps {
  readonly n: Notification;
  readonly now: Date;
  /** The address's id while this one is open. */
  readonly at: string | null;
  readonly his: RefObject<string | null>;
  readonly onToggle: () => void;
}

function OpenNote({ n, at, his, row, region, title }: { readonly n: Notification; readonly at: string;
                                                         readonly his: RefObject<string | null>;
                                                         readonly row: RefObject<HTMLLIElement | null>;
                                                         readonly region: string; readonly title: string }) {
  const ready = useArrival(at, row, his);
  const mark = useMarkRead();
  const marked = useRef<string | null>(null);              // once each, so a refused write isn't sent again by itself
  useEffect(() => {
    if (n.read || marked.current === n.id) return;
    marked.current = n.id;
    mark.mutate([n.id]);
  }, [n.read, n.id, mark]);
  return <OpenedNote from={noteAddress(at)} id={readId(at, n.id)} title={n.title_said} labelledBy={title} region={region} onReady={ready} />;
}

function Note({ n, now, at, his, onToggle }: NoteProps) {
  const row = useRef<HTMLLIElement>(null);
  const id = useId();
  const open = at !== null;
  return (
    <li ref={row} className={`note-row${n.read ? "" : " unread"}${open ? " open" : ""}`} data-note={n.id}>
      <div className="note" onClick={(event) => {
        if (rowClickOpens(event)) onToggle();
      }}>
        <Row n={n} now={now} titleId={`${id}-title`}
             end={(
               <Button size="sm" onClick={onToggle} aria-expanded={open} aria-controls={open ? `${id}-open` : undefined}
                       aria-label={`${open ? CLOSE : OPEN}: ${n.title_said}`} data-open="">{open ? CLOSE : OPEN}</Button>
             )} />
      </div>
      {at !== null ? (
        <OpenNote key={at} n={n} at={at} his={his} row={row} region={`${id}-open`} title={`${id}-title`} />
      ) : null}
    </li>
  );
}

/** The one an address names that the list doesn't hold: what became of it, above the list. */
function Left({ at, his, onClose }: { readonly at: string; readonly his: RefObject<string | null>;
                                      readonly onClose: () => void }) {
  const row = useRef<HTMLLIElement>(null);
  const id = useId();
  const ready = useArrival(at, row, his);
  return (
    <li ref={row} className="note-row open" data-note={at} data-left="">
      <div className="note nt-left">
        <span className="note-text"><b id={`${id}-title`} className="note-title">{LEFT_LIST}</b></span>
        <Button size="sm" onClick={onClose} aria-expanded aria-controls={`${id}-open`} aria-label={`${CLOSE}: ${LEFT_LIST}`}
                data-open="">{CLOSE}</Button>
      </div>
      <OpenedNote from={noteAddress(at)} id={at} title={LEFT_LIST} labelledBy={`${id}-title`} region={`${id}-open`} onReady={ready} />
    </li>
  );
}

function List({ data, looking, onMore }: { readonly data: Notifications; readonly looking: boolean;
                                           readonly onMore: () => void }) {
  const navigate = useNavigate();
  const { search, state } = useLocation();
  const at = new URLSearchParams(search).get("at");
  const kept = useRef<Kept | null>(null);
  kept.current = keep(at, data.notifications, kept.current);
  const opened = kept.current;
  const his = useRef<string | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const now = new Date();

  // One past the pages drawn is looked for a page at a time, down to the last.
  const further = at !== null && opened === null && hasMore(data);
  useEffect(() => {
    if (further && !looking) onMore();
  }, [further, looking, onMore]);

  // Closed with focus in what it held: focus goes to its row's button, by the id the row is listed by now, which isn't
  // the address's once an item of its group is fixed (issue 2146).
  const listedAs = opened?.row.id ?? at;
  const before = useRef(listedAs);
  useEffect(() => {
    const was = before.current;
    before.current = listedAs;
    if (was === null || at !== null || (document.activeElement !== null && document.activeElement !== document.body)) return;
    list.current?.querySelector<HTMLElement>(`[data-note="${CSS.escape(was)}"] [data-open]`)?.focus({ preventScroll: true });
  }, [at, listedAs]);

  const entry = state as Entry | null;
  const close = () => {
    if (entry?.inPage) navigate(-1);
    else navigate(PAGE, { replace: true });
  };
  const toggle = (n: Notification) => () => {
    if (opened?.row.id === n.id) {
      close();
      return;
    }
    his.current = n.id;
    navigate(noteAddress(n.id), { replace: at !== null, state: { inPage: at === null || entry?.inPage === true } });
  };

  const left = at !== null && opened === null && !hasMore(data) ? at : null;
  const rows = drawn(data.notifications, opened);
  if (rows.length === 0 && left === null) {
    return (
      <div className="notes-empty" data-empty="">
        <h2>{EMPTY_HEAD}</h2>
        <p>{EMPTY_LINE}</p>
      </div>
    );
  }
  return (
    <ul ref={list} className="notes" aria-label={`${HEADING}: ${data.notifications.length} of ${data.total}`}>
      {left !== null ? <Left key={left} at={left} his={his} onClose={close} /> : null}
      {rows.map((n) => {
        const open = opened !== null && opened.row.id === n.id;
        return <Note key={open ? opened.at : n.id} n={n} now={now} at={open ? opened.at : null} his={his} onToggle={toggle(n)} />;
      })}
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
        <List data={data} looking={more} onMore={onMore} />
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
  const more = useCallback(() => setPages((n) => n + 1), []);
  const read = useNotifications(pages);
  return (
    <PageLoad heading={HEADING} read={read} blocks={[3, 3, 3]}>
      {(data) => <Body data={data} error={read.error} more={read.isPlaceholderData} onMore={more} />}
    </PageLoad>
  );
}
