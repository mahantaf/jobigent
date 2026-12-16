// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Search and jump
// (the plan's §4.12): opened with Ctrl K or Cmd K, from the rail's Search, or from the top bar's on a phone, where it
// is full screen with the input at the top, so it never chases the keyboard. The input is a combobox over one list of
// results in groups (results.ts); Up and Down move through them, Enter runs one, a click runs it, Escape closes it and
// focus goes back where it was. It reads Tonight's one read when it opens, for the applications and postings, and,
// 220 ms after the last keystroke, GET /api/search for the words typed: every company, application and posting found
// by company, title and text, in place of Tonight's rows once it answers those words (issue 999). While it is out a
// line says so; a search that fails says the client's sentence and keeps what was found on the page.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type KeyboardEvent, useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router";
import { queryOptions } from "../api/queries";
import { useOpenAdd } from "../add/Add";
import { switchTheme } from "../frame/theme";
import { useLayer } from "../kit/useLayer";
import { type Item, answers, results } from "./results";
import "../kit/overlays.css";
import "./search.css";

export const SEARCH_OUT_MS = 120;
/** The whole search is asked this long after the last keystroke (issue 999), as Postings' box waits. */
export const SEARCH_WAIT_MS = 220;
export const SEARCHING = "Searching every posting and application.";

export function SearchHost({ open, onClose, onKeys, onBell }: { readonly open: boolean; readonly onClose: () => void;
                                                                readonly onKeys: () => void; readonly onBell: () => void }) {
  const id = useId();
  const { phase, ref } = useLayer<HTMLDivElement>({
    open, onClose, leaveMs: SEARCH_OUT_MS, trap: true,
    focus: (root) => root.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true }),
  });
  const tonight = useQuery({ ...queryOptions("tonight"), enabled: open });
  const [query, setQuery] = useState("");
  const [asked, setAsked] = useState("");
  const [at, setAt] = useState(0);
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(query.trim()), SEARCH_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [query]);
  const everything = useQuery({ ...queryOptions("search", { query: { q: asked } }), enabled: open && asked !== "",
                                placeholderData: keepPreviousData });
  const navigate = useNavigate();
  const location = useLocation();
  const openAdd = useOpenAdd();

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setAsked("");
    setAt(0);
  }, [open]);

  useEffect(() => {
    if (open) document.querySelector("[data-k=search] [role=option][aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  });

  if (phase === "closed") return null;
  const items = results(query, tonight.data, everything.data);
  const typed = query.trim();
  const status = !typed ? null
    : everything.isError && !answers(everything.data, typed) ? `${everything.error.message}`
      : !answers(everything.data, typed) ? SEARCHING : null;
  const chosen = Math.min(at, Math.max(0, items.length - 1));

  const run = (item: Item | undefined) => {
    if (item === undefined) return;
    onClose();
    const what = item.run;
    window.setTimeout(() => {
      if ("go" in what) navigate(what.go, what.go.startsWith("/page/") ? { state: { from: location.pathname } } : undefined);
      else if ("add" in what) openAdd(what.add);
      else if (what.frame === "theme") switchTheme();
      else if (what.frame === "bell") onBell();
      else onKeys();
    }, 0);
  };

  const key = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setAt(Math.min(items.length - 1, chosen + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setAt(Math.max(0, chosen - 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      run(items[chosen]);
    }
  };

  const groups: { name: string; items: { item: Item; index: number }[] }[] = [];
  items.forEach((item, index) => {
    const last = groups[groups.length - 1];
    if (last && last.name === item.group) last.items.push({ item, index });
    else groups.push({ name: item.group, items: [{ item, index }] });
  });

  return createPortal(
    <div className={`ov-wrap pal-wrap${phase === "leaving" ? " out" : ""}`} inert={phase === "leaving"} data-layer="dialog">
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <div ref={ref} className="palette" role="dialog" aria-modal="true" aria-label="Search and jump" data-k="search">
        <div className="pal-q">
          <svg className="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <label className="vh" htmlFor={`${id}-q`}>Search and jump</label>
          <input id={`${id}-q`} value={query} autoComplete="off" spellCheck={false} enterKeyHint="go"
                 placeholder="A company, a role, a setting, or something to do" role="combobox" aria-expanded="true"
                 aria-controls={`${id}-l`} aria-autocomplete="list"
                 aria-activedescendant={items.length ? `${id}-o${chosen}` : undefined}
                 onChange={(event) => { setQuery(event.target.value); setAt(0); }} onKeyDown={key} />
          <button type="button" className="btn quiet sm pal-close" onClick={onClose}>Close</button>
          <kbd className="pal-esc" aria-hidden="true">Esc</kbd>
        </div>
        <p className="pal-status" role="status" data-searching="">{status ?? ""}</p>
        <div id={`${id}-l`} role="listbox" aria-label="Results" className="pal-list">
          {groups.map((group) => (
            <div key={group.name} role="group" aria-labelledby={`${id}-g-${group.name.replace(/\W+/g, "")}`}>
              <div className="pal-grp" id={`${id}-g-${group.name.replace(/\W+/g, "")}`}>{group.name}</div>
              {group.items.map(({ item, index }) => (
                <div key={`${item.label}:${index}`} id={`${id}-o${index}`} role="option" aria-selected={index === chosen}
                     className="pal-opt" onMouseMove={() => { if (index !== chosen) setAt(index); }}
                     onClick={() => run(item)} data-option={item.label}>
                  <span className="clip">{item.label}</span>
                  {item.note ? <span className="pal-note">{item.note}</span> : null}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );
}
