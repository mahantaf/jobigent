// Implements docs/architecture.md §6 (Proof, the new interface: The frame). The frame around every page, at each width
// of the plan's §3 and §10: the rail, 236 px, at 1100 px and wider; the icon rail, 68 px, with the spend as a ring from
// 761 to 1099 px; and at 760 px and narrower the top bar (the wordmark, the spend pill, and the places the bell, search
// and Add take) with the bottom tab bar (Tonight, Postings, Applications, Insights, More). The seven destinations with
// the current one marked; the Sample data badge beside the wordmark in sample mode; the skip link; what runs now in
// one line; the extension's line (Extension.tsx, issue 472); the theme; the keys list (`?`); and the page itself, through the page-change state machine (PageView).
// Above every page, when the API serves a newer build, "A new version is ready." with Reload; at the top edge of the
// page column, the bar that shows while a request has waited 150 ms (Busy, the plan's §4.15), or while the router loads
// a page's code. `starting`: drawn by the router before the app's first page has loaded (issue 670), so the frame and
// its bar show at once instead of an empty window. For the app on the user's phone
// (issue 486, The installable app): Reload in More, since an app has no reload button, and a link to another site opens
// in a browsing context of its own, the phone's browser sheet, so Proof stays where it was. Issue 476: the Add button,
// ink, in the rail and the top bar, opening Add (ui/src/add/) through its address; Search, in the rail with its key and
// in the top bar, and Ctrl K or Cmd K, opening Search and jump (ui/src/search/); and the frame's own Toaster, drawn on a
// page that holds none, so their toasts show on every page. Issue 477: the bell, in the rail under Search and in the
// top bar, with the count of new ones, and its menu, opened by a click or N (ui/src/notifications/). Issue 1923: how long
// the user waits for each page and search, timed (Waits). Issue 2420: the paid question that outlives its row (AskHost).

import { useQuery } from "@tanstack/react-query";
import { type MouseEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { AddHost, useOpenAdd } from "../add/Add";
import { inSample } from "../api/client";
import { QUERIES, queryOptions } from "../api/queries";
import { NAME } from "../brand";
import { AskHost } from "../kit/AskHost";
import { Toaster } from "../kit/Toast";
import { Bell, BellMenu } from "../notifications/Bell";
import { KEY_WORDS } from "../notifications/model";
import { SearchHost } from "../search/Search";
import { useNewVersion } from "../version";
import { Guard } from "./Broken";
import { Busy } from "./Busy";
import { ExtensionLine, HowToGet } from "./Extension";
import { READY } from "./files";
import { Icon, Logo } from "./icons";
import { FRAME_KEYS, type Key, handleKey, searchKey, searchKeyWords, useKeyList, useKeys } from "./keys";
import { type Destination, DESTINATIONS, MORE, TABS, currentOf } from "./nav";
import { PageView, focusHeading } from "./PageView";
import { SpendCard, SpendPill, SpendRing } from "./Spend";
import { type Theme, switchTheme, useTheme } from "./theme";
import { Waits } from "./Waits";
import { anyMoves, frameLine } from "./words";

import "./frame.css";

type Line = ReturnType<typeof frameLine>;

/** "Switch to dark theme" while light shows, and the other way round. */
function themeWords(theme: Theme): string {
  return `Switch to ${theme === "dark" ? "light" : "dark"} theme`;
}

/** A link to a destination: marked current on its own addresses; on its own address it scrolls to the top and
 * focuses the heading instead of opening the page again. */
function Go({ to, current, className, children, label, onGo, mark = true }: {
  to: Destination; current: Destination | null; className?: string; children: ReactNode; label?: string;
  onGo?: () => void; mark?: boolean;
}) {
  const here = current?.part === to.part;
  // On its own address it goes to the top; a workspace opened from it is marked current but is another address.
  const onIt = useLocation().pathname.split("/")[1] === to.part;
  const click = (event: MouseEvent) => {
    onGo?.();
    if (!onIt || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    window.scrollTo(0, 0);
    focusHeading();
  };
  return (
    <Link to={to.to} className={className} aria-current={here && mark ? "page" : undefined} aria-label={label}
          onClick={click} data-to={to.part}>
      {children}
    </Link>
  );
}

/** The address of a link to another site a plain click followed, or null: such a link opens in a browsing context of
 * its own (the phone's browser sheet in the installed app), so the page stays where it was. */
export function elsewhere(event: Pick<globalThis.MouseEvent, "target" | "defaultPrevented" | "button" | "metaKey" | "ctrlKey" |
                                    "shiftKey" | "altKey">, here: string = window.location.origin): string | null {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return null;
  const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!(link instanceof HTMLAnchorElement) || link.hasAttribute("download")) return null;
  let url: URL;
  try {
    url = new URL(link.href, window.location.href);
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  return url.origin === here ? null : url.href;
}

function SampleBadge() {
  return inSample() ? (
    <span className="sample-flag" title="Nothing here is live. Every row is sample data.">Sample data</span>
  ) : null;
}

/** What runs now, in one line, with its dot, a link to Activity, which lists it; nothing before the read lands. */
function Working({ line }: { line: Line | undefined }) {
  if (line === undefined) return <p className="rail-status" data-working="" />;
  return (
    <Link to="/activity" className="rail-status" title={line.words} data-working="">
      <i className={`dot ${line.dot}`} aria-hidden="true" />
      <span className="clip">{line.words}</span>
    </Link>
  );
}

/** A dialog of the browser's own (`<dialog>`, modal): Escape and a click outside close it, focus stays inside while
 * it is open and returns to the control that opened it. */
function Sheet({ open, onClose, label, className, children }: { open: boolean; onClose: () => void; label: string;
                                                                 className: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<Element | null>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) return;
    if (open && !dialog.open) {
      opener.current = document.activeElement;
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);
  const closed = () => {
    const back = opener.current;
    opener.current = null;
    onClose();
    if (back instanceof HTMLElement && back.isConnected && document.activeElement === document.body) back.focus({ preventScroll: true });
  };
  return (
    <dialog ref={ref} className={`sheet ${className}`} aria-label={label} onClose={closed}
            onClick={(event) => { if (event.target === ref.current) ref.current?.close(); }}>
      <div className="sheet-body">{children}</div>
    </dialog>
  );
}

function KeysList({ open, onClose }: { open: boolean; onClose: () => void }) {
  const list = useKeyList();
  return (
    <Sheet open={open} onClose={onClose} label="Keyboard shortcuts" className="keys-list">
      <h2 className="h-pane">Keyboard shortcuts</h2>
      <dl className="keys">
        {list.map((key: Key) => (
          <div key={`${key.shown.join(" ")}:${key.does}`}>
            <dt>
              {key.shown.map((part) => (
                <kbd key={part}>{part}</kbd>
              ))}
            </dt>
            <dd>{key.does}</dd>
          </div>
        ))}
      </dl>
      <p className="xs soft">Single keys are off while you type in a field.</p>
      <p className="xs soft">
        <span className="quote">Text set in the serif face</span> is quoted from a document: a posting, your page, or
        your own words.
      </p>
      <form method="dialog" className="sheet-foot">
        <button type="submit" className="btn">Close</button>
      </form>
    </Sheet>
  );
}

function MoreSheet({ open, onClose, current, theme, onKeys, line }: { open: boolean; onClose: () => void;
                                                                         current: Destination | null; theme: Theme;
                                                                         onKeys: () => void; line: Line | undefined }) {
  return (
    <Sheet open={open} onClose={onClose} label="More" className="more">
      <nav aria-label="More pages">
        <ul>
          {MORE.map((d) => (
            <li key={d.part}>
              <Go to={d} current={current} className="more-item" onGo={onClose}>
                <Icon name={d.icon} />
                <span>{d.label}</span>
              </Go>
            </li>
          ))}
        </ul>
      </nav>
      <div className="more-tools">
        <button type="button" className="more-item" onClick={() => switchTheme()}>
          <Icon name={theme === "dark" ? "sun" : "moon"} />
          <span>{themeWords(theme)}</span>
        </button>
        <button type="button" className="more-item" onClick={() => { onClose(); onKeys(); }}>
          <Icon name="help" />
          <span>Keyboard shortcuts</span>
        </button>
        <button type="button" className="more-item" onClick={() => window.location.reload()} data-reload="">
          <Icon name="reload" />
          <span>Reload</span>
        </button>
      </div>
      {line !== undefined && <Link to="/activity" className="xs soft more-working" onClick={onClose}>{line.words}</Link>}
    </Sheet>
  );
}

export function Frame({ starting = false }: { starting?: boolean } = {}) {
  const ready = useNewVersion();
  const location = useLocation();
  const current = currentOf(location.pathname, (location.state as { from?: unknown } | null)?.from);
  const activity = useQuery({
    ...queryOptions("activity"),                     // on Activity always, elsewhere while something moves (issue 2456)
    refetchInterval: (query) => (location.pathname === "/activity" || anyMoves(query.state.data) ? QUERIES.activity.everyMs : false),
  });
  const budget = activity.data?.budget;
  const held = activity.data;
  // a reply without its workers breaks the page that draws them, never the frame around it (issue 2365)
  const line = held?.worker && held.triage_workers ? frameLine(held) : undefined;
  const failed = activity.data === undefined && activity.error ? activity.error.message : null;
  const theme = useTheme();
  const [keysOpen, setKeysOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const openAdd = useOpenAdd();
  // The bell's menu: open while it holds the bell that opened it, the rail's or the top bar's; N opens it from the one
  // on screen, not over another layer.
  const [bellAt, setBellAt] = useState<HTMLElement | null>(null);
  const bellOpen = useRef<HTMLElement | null>(null);
  const closeBell = useCallback(() => {
    bellOpen.current = null;
    setBellAt(null);
  }, []);
  const toggleBell = useCallback((bell?: HTMLElement) => {
    if (bellOpen.current !== null) {
      closeBell();
      return;
    }
    const at = bell ?? [...document.querySelectorAll<HTMLElement>("[data-bell]")].find((b) => b.getClientRects().length > 0);
    if (at === undefined) return;
    if (document.activeElement !== at) at.focus({ preventScroll: true });   // so focus goes back to the bell
    bellOpen.current = at;
    setBellAt(at);
  }, [closeBell]);
  const keys = useMemo(() => {
    const bellKey: Key = {
      shown: ["N"], does: KEY_WORDS, keys: ["n", "N"],
      run: () => {
        if (document.querySelector("[data-layer]:not([data-k=bell])") === null) toggleBell();   // never over another layer
      },
    };
    return [...FRAME_KEYS, bellKey];
  }, [toggleBell]);
  useKeys(keys);
  const [getOpen, setGetOpen] = useState(false);
  const inMore = current !== null && MORE.some((d) => d.part === current.part);

  useEffect(() => {
    const onClick = (event: globalThis.MouseEvent) => {
      const off = elsewhere(event);
      if (off === null) return;
      event.preventDefault();
      window.open(off, "_blank", "noopener");
    };
    document.addEventListener("click", onClick);
    return () => document.removeEventListener("click", onClick);
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (searchKey(event)) {
        if (document.querySelector("dialog[open], [data-layer]") !== null) return;
        event.preventDefault();
        setSearchOpen(true);
        return;
      }
      if (handleKey(event, () => setKeysOpen(true))) event.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="frame" data-starting={starting ? "" : undefined}>
      <a className="skip" href="#main" onClick={(event) => { event.preventDefault(); focusHeading(); }}>
        Skip to the page
      </a>
      <aside className="rail" aria-label={NAME}>
        <div className="rail-brand">
          <Go to={DESTINATIONS[0]!} current={current} className="brand" label={NAME} mark={false}>
            <Logo />
            <span className="brand-word">{NAME}</span>
          </Go>
          <SampleBadge />
        </div>
        <nav className="nav" aria-label="Pages">
          {DESTINATIONS.map((d) => (
            <Go key={d.part} to={d} current={current}>
              <Icon name={d.icon} />
              <span className="t">{d.label}</span>
            </Go>
          ))}
        </nav>
        <div className="slot" data-slot="add">
          <button type="button" className="btn ink rail-add" onClick={() => openAdd("posting")} aria-haspopup="dialog"
                  title="Add a posting, a company, a description, or a poll">
            <Icon name="plus" />
            <span className="t">Add</span>
          </button>
        </div>
        <div className="slot" data-slot="search">
          <button type="button" className="rail-search" onClick={() => setSearchOpen(true)} aria-haspopup="dialog"
                  aria-keyshortcuts="Control+K Meta+K" title={`Search and jump (${searchKeyWords()})`}>
            <Icon name="search" />
            <span className="t">Search</span>
            <kbd className="t" aria-hidden="true">{searchKeyWords()}</kbd>
          </button>
        </div>
        <div className="slot" data-slot="bell">
          <Bell where="rail" open={bellAt?.dataset.bell === "rail"} onToggle={toggleBell} />
        </div>
        <div className="rail-foot">
          <SpendRing budget={budget} failed={failed} />
          <SpendCard budget={budget} failed={failed} />
          <Working line={line} />
          <ExtensionLine onGet={() => setGetOpen(true)} />
          <div className="rail-tools">
            <button type="button" className="btn quiet icon" aria-label={themeWords(theme)} title={themeWords(theme)}
                    onClick={() => switchTheme()} data-theme-switch="">
              <Icon name={theme === "dark" ? "sun" : "moon"} />
            </button>
            <button type="button" className="btn quiet icon" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)"
                    onClick={() => setKeysOpen(true)}>
              <Icon name="help" />
            </button>
          </div>
        </div>
      </aside>
      <div className="column">
        <header className="top">
          <Busy starting={starting} />
          {starting ? null : <Waits />}
          <div className="topbar">
            <Go to={DESTINATIONS[0]!} current={current} className="brand" label={NAME} mark={false}>
              <Logo />
              <span className="brand-word">{NAME}</span>
            </Go>
            <SampleBadge />
            <span className="grow" />
            <SpendPill budget={budget} failed={failed} />
            <div className="slot" data-slot="bell">
              <Bell where="top" open={bellAt?.dataset.bell === "top"} onToggle={toggleBell} />
            </div>
            <div className="slot" data-slot="search">
              <button type="button" className="btn quiet icon" aria-label="Search and jump" aria-haspopup="dialog"
                      onClick={() => setSearchOpen(true)}>
                <Icon name="search" />
              </button>
            </div>
            <div className="slot" data-slot="add">
              <button type="button" className="btn ink icon" aria-label="Add" aria-haspopup="dialog"
                      onClick={() => openAdd("posting")}>
                <Icon name="plus" />
              </button>
            </div>
          </div>
          {ready && (
            <div className="new-version" role="status">
              {READY}{" "}
              <button type="button" onClick={() => window.location.reload()}>
                Reload
              </button>
            </div>
          )}
          <p className="building">
            {NAME} is being built. Until then, use <a href="/">your console</a>.
          </p>
        </header>
        <main id="main">
          <PageView />
        </main>
      </div>
      <nav className="tabbar" aria-label="Pages, below">
        {TABS.map((d) => (
          <Go key={d.part} to={d} current={current}>
            <Icon name={d.icon} />
            <span>{d.label}</span>
          </Go>
        ))}
        <button type="button" aria-haspopup="dialog" aria-expanded={moreOpen} aria-current={inMore ? "page" : undefined}
                onClick={() => setMoreOpen(true)} data-to="more">
          <Icon name="more" />
          <span>More</span>
        </button>
      </nav>
      <MoreSheet open={moreOpen} onClose={() => setMoreOpen(false)} current={current} theme={theme}
                 onKeys={() => setKeysOpen(true)} line={line} />
      <KeysList open={keysOpen} onClose={() => setKeysOpen(false)} />
      <Guard at={location.key}><AddHost /></Guard>
      <Guard at={location.key}>
        <SearchHost open={searchOpen} onClose={() => setSearchOpen(false)} onKeys={() => setKeysOpen(true)}
                    onBell={() => toggleBell()} />
      </Guard>
      <Guard at={location.key}><BellMenu anchor={bellAt} onClose={closeBell} /></Guard>
      <Guard at={location.key}><AskHost /></Guard>
      <Toaster fallback />
      <Sheet open={getOpen} onClose={() => setGetOpen(false)} label="Get the extension" className="get-extension">
        <HowToGet />
        <form method="dialog" className="sheet-foot">
          <button type="submit" className="btn">Close</button>
        </form>
      </Sheet>
    </div>
  );
}
