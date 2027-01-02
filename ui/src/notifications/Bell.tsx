// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). The
// bell and its menu, the plan's §4.14 and moments 17 and 18 (issue 477). The bell sits in the rail under Search and in
// the phone's top bar, with the count of new ones from GET /api/notifications' `unread`; when the count goes up it
// changes at once and flashes once, and nothing else moves: no toast, focus where it was. A click or N opens the menu,
// anchored to the bell, over the page, moving nothing: the six newest, each with its glyph, title, detail and time and a
// dot while unread, and "See all notifications". Focus goes to the first row; Up and Down move, wrapping, Home and End
// go to the ends, and Tab stays inside; Escape or a click outside closes it and focus goes back to the bell. Choosing a
// row opens it in place on the Notifications page (`?at=<id>`), which marks it read (issue 2075). The one
// read, `notifications` in queries.ts, is the bell's, the menu's and the page's, so their counts agree; it lists a page,
// PAGE_SIZE of them, and the page asks for more (issue 1084). Hovering the bell with a mouse shows the latest few over
// the page, with "See all notifications" at its foot (issue 1085): it moves no focus and nothing else, and goes when the
// pointer leaves both the bell and it.

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type KeyboardEvent, type ReactNode, type RefObject, useCallback, useEffect, useLayoutEffect, useRef, useState,
} from "react";
import { createPortal } from "react-dom";
import { type NavigateOptions, useLocation, useNavigate } from "react-router";
import { send } from "../api/client";
import { QUERIES, queryOptions } from "../api/queries";
import { Icon } from "../frame/icons";
import { Button } from "../kit/Button";
import { Tag } from "../kit/Marks";
import { toast } from "../kit/Toast";
import { useLayer } from "../kit/useLayer";
import {
  GLYPH, HEADING, MENU_EMPTY, MENU_SIZE, NEW, NOTHING_TO_DO, type Notification, type Notifications, PAGE, PEEK_SIZE, SEE_ALL,
  arrived, bellLabel, countWords, fullTime, limitOf, markedRead, newWords, noteAddress, timeWords,
} from "./model";
import "./notifications.css";

export const BELL_OUT_MS = 90;
/** How long the pointer rests on the bell before the latest few show, and how long they stay once it leaves. */
export const PEEK_IN_MS = 250;
export const PEEK_OUT_MS = 200;
const GAP = 8;
const EDGE = 8;
const KEY = QUERIES.notifications.key;

/** The one read of the notifications, `pages` pages of them: on open, every 30 s while the tab is visible, on focus
 * and after an action. The bell, its menu and the page's first page share one key; a later page keeps the rows drawn
 * while it is read. */
export function useNotifications(pages = 1) {
  return useQuery({ ...queryOptions("notifications", { query: { limit: limitOf(pages) } }), placeholderData: keepPreviousData });
}

/** Marks notifications read, these ids or every one listed: drawn at once in the cached reply, put back if the write
 * is refused, whose sentence then shows in a toast; the read after every action then confirms it (queries.ts). */
export function useMarkRead() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (ids: readonly string[] | "all") =>
      send("post", "/api/notifications/read", { body: ids === "all" ? { all: true } : { ids: [...ids] } }),
    onMutate: async (ids) => {
      await client.cancelQueries({ queryKey: KEY });   // every page held (issue 1084)
      const before = client.getQueriesData<Notifications>({ queryKey: KEY });
      for (const [key, reply] of before) {
        if (reply !== undefined) client.setQueryData<Notifications>(key, markedRead(reply, ids));
      }
      return { before };
    },
    onError: (error, _ids, context) => {
      for (const [key, reply] of context?.before ?? []) client.setQueryData(key, reply);
      toast(error instanceof Error && error.message ? error.message : String(error));
    },
  });
}

/** Whether the count drawn is one that went up: a new one arrived, so it flashes once. Kept for that count, so a
 * render for anything else never cuts the flash short; the count's element is drawn anew for each count. */
function useArrived(unread: number | undefined): boolean {
  const seen = useRef<number | undefined>(undefined);
  const flashed = useRef<number | undefined>(undefined);
  if (arrived(seen.current, unread)) flashed.current = unread;
  else if (unread !== seen.current) flashed.current = undefined;
  if (unread !== undefined) seen.current = unread;
  return unread !== undefined && flashed.current === unread;
}

/** Whether the latest few show: after the pointer rests PEEK_IN_MS on the bell, a mouse's only, and until it has been
 * off both the bell and them for PEEK_OUT_MS; never while the menu is open. */
function usePeek(open: boolean) {
  const [peek, setPeek] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const later = useCallback((on: boolean, ms: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setPeek(on), ms);
  }, []);
  const stay = useCallback(() => window.clearTimeout(timer.current), []);
  const leave = useCallback(() => later(false, PEEK_OUT_MS), [later]);
  const enter = useCallback((pointer: string) => {
    if (pointer === "mouse") later(true, PEEK_IN_MS);
  }, [later]);
  const shut = useCallback(() => {
    window.clearTimeout(timer.current);
    setPeek(false);
  }, []);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (open) shut();
  }, [open, shut]);
  return { peek: peek && !open, enter, leave, stay, shut };
}

/** The bell: the rail's, with its name beside it, or the top bar's, an icon. Its count holds its own place, so a count
 * that shows, changes or goes moves nothing else. A mouse resting on it shows the latest few (BellPeek). */
export function Bell({ where, open, onToggle }: { readonly where: "rail" | "top"; readonly open: boolean;
                                                  readonly onToggle: (bell: HTMLButtonElement) => void }) {
  const { data } = useNotifications();
  const unread = data?.unread;
  const flash = useArrived(unread);
  const shown = countWords(unread);
  const bell = useRef<HTMLButtonElement | null>(null);
  const { peek, enter, leave, stay, shut } = usePeek(open);
  const count = (
    <span className="bell-n" aria-hidden={where === "top" || undefined} data-count="">
      {shown !== null ? <b key={`${unread}`} className={flash ? "fl" : undefined}>{shown}</b> : null}
    </span>
  );
  // The top bar's is an icon, named by its label; the rail's is named by what it shows, its words and its count, so
  // its name holds what is seen ("Notifications, 3 new").
  return (
    <>
      <button ref={bell} type="button" className={where === "rail" ? "rail-bell" : "btn quiet icon top-bell"} data-bell={where}
              aria-label={where === "top" ? bellLabel(unread) : undefined} aria-haspopup="dialog" aria-expanded={open}
              aria-keyshortcuts="N" title={`${HEADING} (N)`}
              onPointerEnter={(event) => enter(event.pointerType)} onPointerLeave={leave}
              onClick={(event) => {
                shut();
                onToggle(event.currentTarget);
              }}>
        <Icon name="bell" />
        {where === "rail" ? (
          <>
            <span className="t">{HEADING}</span>
            {shown !== null ? <span className="vh">, </span> : null}
            {count}
            {shown !== null ? <span className="vh"> new</span> : null}
          </>
        ) : count}
      </button>
      {peek ? <BellPeek bell={bell} onEnter={stay} onLeave={leave} onClose={shut} /> : null}
    </>
  );
}

/** Where a layer anchored to a bell goes: beside the rail's, its top on the bell's; under the top bar's, its right edge
 * on the bell's; kept inside the window. */
function place(layer: HTMLElement, bell: HTMLElement): void {
  const a = bell.getBoundingClientRect();
  const m = layer.getBoundingClientRect();
  const beside = bell.dataset.bell === "rail";
  let top = beside ? a.top : a.bottom + GAP;
  if (top + m.height > window.innerHeight - EDGE) top = Math.max(EDGE, window.innerHeight - m.height - EDGE);
  const left = beside ? a.right + GAP : a.right - m.width;
  layer.style.top = `${top}px`;
  layer.style.left = `${Math.min(Math.max(EDGE, left), window.innerWidth - m.width - EDGE)}px`;
}

/** Choosing a notification: it closes what showed it and opens it in place on the Notifications page, which marks it read
 * (issue 2075). From that page it takes the place of the one open, so Back still closes it to the list. */
function useOpenNotification(onClose: () => void) {
  const navigate = useNavigate();
  const { pathname, search, state } = useLocation();
  const go = (where: string, options?: NavigateOptions) => {
    onClose();
    window.setTimeout(() => navigate(where, options), 0);
  };
  const choose = (n: Notification) => {
    const here = pathname === PAGE;
    const one = here && new URLSearchParams(search).has("at");
    const inPage = one ? (state as { inPage?: boolean } | null)?.inPage === true : here;
    go(noteAddress(n.id), { replace: one, state: { inPage, chosen: Date.now() } });
  };
  return { go, choose };
}

/** The latest few, shown while a mouse rests on the bell (issue 1085): over the page where the menu opens, moving no
 * focus; a row opens it on the page, and "See all notifications" the page. */
export function BellPeek({ bell, onEnter, onLeave, onClose }: {
  readonly bell: RefObject<HTMLButtonElement | null>; readonly onEnter: () => void; readonly onLeave: () => void;
  readonly onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const read = useNotifications();
  const { go, choose } = useOpenNotification(onClose);
  useLayoutEffect(() => {
    if (ref.current !== null && bell.current !== null) place(ref.current, bell.current);
  });
  const now = new Date();
  const list = read.data?.notifications.slice(0, PEEK_SIZE) ?? [];
  const pill = newWords(read.data?.unread);
  return createPortal(
    <div ref={ref} className="bell-pop bell-peek" role="dialog" aria-label="The latest notifications" data-peek=""
         onPointerEnter={onEnter} onPointerLeave={onLeave}>
      <div className="bell-head">
        <h2>{HEADING}</h2>
        {pill !== null ? <span className="bell-new">{pill}</span> : null}
      </div>
      {list.length > 0 ? (
        <div className="bell-list">
          {list.map((n) => (
            <button key={n.id} type="button" className={`note${n.read ? "" : " unread"}`} tabIndex={-1}
                    onClick={() => choose(n)} data-note={n.id}>
              <Row n={n} now={now} />
            </button>
          ))}
        </div>
      ) : (
        <p className="bell-said" data-said="">{read.data !== undefined ? MENU_EMPTY : <span className="skel" aria-hidden="true" />}</p>
      )}
      <div className="bell-foot">
        <Button kind="outlined" size="sm" tabIndex={-1} onClick={() => go("/notifications")} data-all="">{SEE_ALL}</Button>
      </div>
    </div>,
    document.body,
  );
}

/** One notification as a row: its glyph, its title with a dot while unread, "Nothing to do" on one that asks nothing of
 * the user, its detail, and its time, with the page's Open under it. */
export function Row({ n, now, end, titleId }: { readonly n: Notification; readonly now: Date; readonly end?: ReactNode;
                                               readonly titleId?: string }) {
  return (
    <>
      <span className={`note-g k-${n.kind}`} aria-hidden="true"><Icon name={GLYPH[n.kind]} /></span>
      <span className="note-text">
        <span className="note-title">
          <b id={titleId}>{n.title_said}</b>
          {!n.read ? <><i className="note-dot" aria-hidden="true" /><span className="vh"> {NEW}</span></> : null}
          {n.acts === false ? <> <Tag>{NOTHING_TO_DO}</Tag></> : null}
        </span>
        <span className="note-body">{n.body_said}</span>
      </span>
      <span className="note-side">
        <time className="note-at" dateTime={n.at} title={fullTime(n.at)}>{timeWords(n.at, now)}</time>
        {end}
      </span>
    </>
  );
}

function buttons(root: HTMLElement): HTMLButtonElement[] {
  return [...root.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")];
}

/** The menu, anchored to the bell that opened it: beside the rail's, under the top bar's. */
export function BellMenu({ anchor, onClose }: { readonly anchor: HTMLElement | null; readonly onClose: () => void }) {
  const open = anchor !== null;
  const last = useRef<HTMLElement | null>(null);
  if (anchor !== null) last.current = anchor;
  const read = useNotifications();
  const { go, choose } = useOpenNotification(onClose);
  const { phase, ref } = useLayer<HTMLDivElement>({
    open, onClose, leaveMs: BELL_OUT_MS, trap: true,
    focus: (root) => buttons(root)[0]?.focus({ preventScroll: true }),
  });

  useLayoutEffect(() => {
    if (phase !== "open") return;
    if (ref.current !== null && last.current !== null) place(ref.current, last.current);
  }, [phase, ref]);

  // A click outside closes it, focus back on the bell; so does a change of the window's width.
  useLayoutEffect(() => {
    if (phase !== "open") return;
    const outside = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (ref.current?.contains(target) || last.current?.contains(target)) return;
      onClose();
    };
    let width = window.innerWidth;
    const resized = () => {
      if (window.innerWidth !== width) onClose();
      width = window.innerWidth;
    };
    document.addEventListener("click", outside, true);
    window.addEventListener("resize", resized);
    return () => {
      document.removeEventListener("click", outside, true);
      window.removeEventListener("resize", resized);
    };
  }, [phase, ref, onClose]);

  if (phase === "closed") return null;

  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const root = ref.current;
    if (root === null) return;
    const list = buttons(root);
    const at = list.indexOf(document.activeElement as HTMLButtonElement);
    let to: number | null = null;
    if (event.key === "ArrowDown") to = (at + 1) % list.length;
    else if (event.key === "ArrowUp") to = (at - 1 + list.length) % list.length;
    else if (event.key === "Home") to = 0;
    else if (event.key === "End") to = list.length - 1;
    if (to === null) return;
    event.preventDefault();
    list[to]?.focus();
  };

  const now = new Date();
  const list = read.data?.notifications.slice(0, MENU_SIZE) ?? [];
  const pill = newWords(read.data?.unread);
  let said: string | null = null;
  if (read.data === undefined) said = read.error ? read.error.message : null;
  else if (list.length === 0) said = MENU_EMPTY;
  return createPortal(
    <div ref={ref} className={`bell-pop${phase === "leaving" ? " out" : ""}`} role="dialog" aria-label={HEADING}
         inert={phase === "leaving"} onKeyDown={keys} data-layer="menu" data-k="bell">
      <div className="bell-head">
        <h2>{HEADING}</h2>
        {pill !== null ? <span className="bell-new">{pill}</span> : null}
      </div>
      {list.length > 0 ? (
        <div role="menu" aria-label="The newest notifications" className="bell-list">
          {list.map((n) => (
            <button key={n.id} type="button" role="menuitem" className={`note${n.read ? "" : " unread"}`}
                    onClick={() => choose(n)} data-note={n.id}>
              <Row n={n} now={now} />
            </button>
          ))}
        </div>
      ) : (
        <p className="bell-said" role={read.error && read.data === undefined ? "alert" : undefined} data-said="">
          {said ?? <span className="skel" aria-hidden="true" />}
        </p>
      )}
      <div className="bell-foot">
        <Button kind="outlined" size="sm" onClick={() => go("/notifications")} data-all="">{SEE_ALL}</Button>
      </div>
    </div>,
    document.body,
  );
}
