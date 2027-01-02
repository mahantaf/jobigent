// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Search and jump
// (the plan's §4.12; issue 1896): opened over the page with Ctrl K or Cmd K, from the rail's
// Search, or from the top bar's on a phone, where it is full screen with the input at the top. Its results
// change as the user types (results.ts): the best match first, then the rest by kind. The input is a combobox over
// them: Up and Down move, with Cmd or Ctrl a group at a time, Enter or a click opens, with Cmd or Ctrl in a new tab,
// and Escape clears the words, then closes, focus going back where it was. Before the user types, the last five things the user
// opened from here (kept.ts), or the pages. It reads Tonight and the settings when it opens and waits for neither, and,
// 220 ms after the last keystroke, GET /api/search for the words typed (issue 999). While that is out a line under the
// input says so and what the page found stays; its rows then join under the groups, and the best match changes only
// if the user hasn't moved the choice. A read that fails says the client's sentence there.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type KeyboardEvent, type MouseEvent, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate, useNavigationType } from "react-router";
import { queryOptions } from "../api/queries";
import { useOpenAdd } from "../add/Add";
import { addSearch } from "../add/rules";
import { Icon } from "../frame/icons";
import { switchTheme } from "../frame/theme";
import { useLayer } from "../kit/useLayer";
import { rememberTab } from "../pages/postings/model";
import { arriveAt, placeIn } from "./arrive";
import { KindIcon } from "./KindIcon";
import { type Kept, NOTHING_KEPT, chosenFor, readKept, withChoice, writeKept } from "./kept";
import { type Held, type Item, type Row, type Section, TOP, answers, find } from "./results";
import "../kit/overlays.css";
import "./search.css";

export const SEARCH_OUT_MS = 120;
/** The whole search is asked this long after the last keystroke (issue 999), as Postings' box waits. */
export const SEARCH_WAIT_MS = 220;
export const SEARCHING = "Searching every posting and application.";
export const NO_SETTINGS = "The settings can't be searched now.";

type MakeSettings = (typeof import("./settings"))["fromSettings"];

/** Settings opened at one setting or You at one item, from here or in a new tab; not by Back, which returns to where the user
 * left the page. */
function useArrival(): void {
  const { pathname, search, key } = useLocation();
  const back = useNavigationType() === "POP";
  const first = useRef(key);
  const left = useRef(false);
  useEffect(() => {
    if (key !== first.current) left.current = true;
    const place = placeIn(pathname, search);
    return place === null || (back && left.current) ? undefined : arriveAt(place);
  }, [pathname, search, key, back]);
}

export function SearchHost({ open, onClose, onKeys, onBell }: { readonly open: boolean; readonly onClose: () => void;
                                                                readonly onKeys: () => void; readonly onBell: () => void }) {
  const id = useId();
  const [query, setQuery] = useState("");
  const [asked, setAsked] = useState("");
  /** The row the user moved the choice to and the best match then, kept while these words stand; null until the user moves it. */
  const [moved, setMoved] = useState<Held | null>(null);
  const [kept, setKept] = useState<Kept>(NOTHING_KEPT);
  const pointer = useRef<string | null>(null);
  const type = (words: string) => {
    setQuery(words);
    setMoved(null);
  };
  const { phase, ref } = useLayer<HTMLDivElement>({
    open, onClose: () => (query ? type("") : onClose()),                    // Escape: the words first, then the bar
    leaveMs: SEARCH_OUT_MS, trap: true,
    focus: (root) => root.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true }),
  });
  const tonight = useQuery({ ...queryOptions("tonight"), enabled: open });
  const settings = useQuery({ ...queryOptions("settings"), enabled: open });
  const [make, setMake] = useState<{ readonly from: MakeSettings } | "failed" | null>(null);
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(query.trim()), SEARCH_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [query]);
  const everything = useQuery({ ...queryOptions("search", { query: { q: asked } }), enabled: open && asked !== "",
                                placeholderData: keepPreviousData });
  const navigate = useNavigate();
  const location = useLocation();
  const openAdd = useOpenAdd();
  useArrival();

  // Before it is drawn: cleared after, words typed as it opened would go with the last ones.
  useLayoutEffect(() => {
    if (!open) return;
    type("");
    setAsked("");
    pointer.current = null;
    setKept(readKept());
    import("./settings").then((m) => setMake({ from: m.fromSettings }), () => setMake("failed"));
  }, [open]);

  const knobs = useMemo(() => (settings.data !== undefined && make !== null && make !== "failed" ? make.from(settings.data) : []),
                        [settings.data, make]);
  const sections = useMemo(() => find(query, {
    settings: knobs, tonight: tonight.data, everything: everything.data, recent: kept.recent, chosen: chosenFor(kept, query),
    held: moved,
  }), [query, knobs, tonight.data, everything.data, kept, moved]);
  const rows = sections.flatMap((section) => section.rows);
  const chosen = Math.max(0, rows.findIndex((row) => row.key === moved?.to));

  useEffect(() => {
    if (!open) return;
    if (chosen > 0) document.querySelector("[data-k=search] [role=option][aria-selected=true]")?.scrollIntoView({ block: "nearest" });
    else document.querySelector("[data-k=search] [role=listbox]")?.scrollTo?.(0, 0);
  }, [open, chosen, query]);

  if (phase === "closed") return null;
  const typed = query.trim();
  const answered = answers(everything.data, typed);
  const status = !typed ? null
    : everything.isError && !answered ? everything.error.message
      : !answered ? SEARCHING
        : (settings.isError && settings.data === undefined) || make === "failed" ? NO_SETTINGS : everything.data?.indexing ?? null;

  const run = (item: Item | undefined, newTab: boolean) => {
    if (item === undefined) return;
    const next = withChoice(readKept(), query, item);
    writeKept(next);
    onClose();
    const what = item.run;
    if ("go" in what && what.tab !== undefined) rememberTab(what.tab);      // Postings opens on the tab last used
    if (newTab && ("go" in what || "add" in what)) {
      const address = "go" in what ? what.go : `${location.pathname}${addSearch("", what.add)}`;
      window.open(`${window.location.pathname}${window.location.search}#${address}`, "_blank", "noopener");
      return;
    }
    window.setTimeout(() => {
      if ("go" in what) {
        const open = what.tab === undefined ? null
          : document.querySelector<HTMLElement>(`#view .ps-tabs [data-tab="${what.tab}"]`);
        navigate(what.go, what.go.startsWith("/page/") ? { state: { from: location.pathname } } : undefined);
        if (open !== null) {                                                // Postings is on screen: its own tab, pressed
          open.focus();
          open.click();
        }
      } else if ("add" in what) openAdd(what.add);
      else if (what.frame === "theme") switchTheme();
      else if (what.frame === "bell") onBell();
      else onKeys();
    }, 0);
  };

  const move = (row: Row | undefined) => {
    if (row !== undefined) setMoved((was) => ({ to: row.key, top: was?.top ?? topOf(sections) }));
  };
  const jump = (by: 1 | -1) => {
    const at = sections.findIndex((section) => section.rows.includes(rows[chosen]!));
    move(sections[at + by]?.rows[0]);
  };

  const key = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    const held = event.metaKey || event.ctrlKey;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const by = event.key === "ArrowDown" ? 1 : -1;
      if (held) jump(by);
      else move(rows[chosen + by]);
    } else if (event.key === "Enter") {
      event.preventDefault();
      run(rows[chosen]?.item, held);
    }
  };
  // A row drawn or moved under a resting pointer sends the same event as a pointer that moved: only a new place counts.
  const over = (event: MouseEvent, row: Row) => {
    const place = `${event.clientX} ${event.clientY}`;
    const first = pointer.current === null;
    if (pointer.current === place) return;
    pointer.current = place;
    if (!first && row !== rows[chosen]) move(row);
  };

  let index = -1;
  return createPortal(
    <div className={`ov-wrap pal-wrap${phase === "leaving" ? " out" : ""}`} inert={phase === "leaving"} data-layer="dialog">
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <div ref={ref} className="palette" role="dialog" aria-modal="true" aria-label="Search and jump" data-k="search">
        <div className="pal-q">
          <Icon name="search" />
          <label className="vh" htmlFor={`${id}-q`}>Search and jump</label>
          <input id={`${id}-q`} value={query} autoComplete="off" spellCheck={false} enterKeyHint="go"
                 placeholder="A company, a role, a setting, or something to do" role="combobox" aria-expanded="true"
                 aria-controls={`${id}-l`} aria-autocomplete="list" aria-activedescendant={`${id}-o${chosen}`}
                 onChange={(event) => type(event.target.value)} onKeyDown={key} />
          <button type="button" className="btn quiet sm pal-close" onClick={onClose}>Close</button>
          <kbd className="pal-esc" aria-hidden="true">Esc</kbd>
        </div>
        <p className="pal-status" role="status" data-searching="">{status ?? ""}</p>
        <div id={`${id}-l`} role="listbox" aria-label="Results" className="pal-list">
          {sections.map((section, s) => (
            <div key={section.name} role="group" aria-labelledby={`${id}-g${s}`}>
              <div className="pal-grp" id={`${id}-g${s}`} data-all={section.all?.label}
                   onClick={section.all ? (event) => run(section.all, event.metaKey || event.ctrlKey) : undefined}>
                <KindIcon group={section.name} />{section.name}
              </div>
              {section.rows.map((row) => {
                index += 1;
                return (
                  <div key={row.key} id={`${id}-o${index}`} role="option" aria-selected={index === chosen}
                       className={row.item.said ? "pal-opt two" : "pal-opt"} onMouseMove={(event) => over(event, row)}
                       onClick={(event) => run(row.item, event.metaKey || event.ctrlKey)} data-option={row.item.label}>
                    <span className="clip">{row.item.label}</span>
                    {row.item.note ? <span className="pal-note">{row.item.note}</span> : null}
                    {row.item.said ? <span className="pal-said clip">{row.item.said}</span> : null}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** The best match's key, or null when nothing but a search on a page is offered. */
function topOf(sections: readonly Section[]): string | null {
  return sections[0]?.name === TOP ? sections[0].rows[0]?.key ?? null : null;
}
