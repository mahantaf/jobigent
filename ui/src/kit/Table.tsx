// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Table: rows by key in a
// panel. On a phone (760 px and narrower) each row is a card titled by its first cell, every other cell under it with
// its column's name (the plan's §17.7). A row the user can open is in the Tab order, opens on a click anywhere on it but its
// tick box, its links and its buttons, never one that ends a text selection (rowClick.ts, issue 859), or Enter, and draws its
// focus ring inside its edge (§9); a ticked row keeps its color under the pointer. A table with no rows shows its one
// line, never a lone header. Loading (§4.15, moments 16 and 22): `loading="first"` with no rows to show draws grey rows
// the height of real ones inside the table's own box, and the rows fade in there; `loading="again"` keeps the old rows
// where they are, by key, so typed text, focus and scroll hold, with a 2 px bar on the box's top edge until the new
// rows land. A column that sorts (issue 999) has its header as a button, its arrow and aria-sort following what is on
// screen; on a phone, where the header is hidden, the page offers its own Sort by.

import { type KeyboardEvent, type ReactNode, useEffect, useRef } from "react";
import "./kit.css";
import { rowClickOpens } from "./rowClick";
import "./progress.css";

export interface Column {
  readonly key: string;
  readonly label: string;
  readonly align?: "left" | "right";
  /** A column that sorts: its order on screen, "none" while another column orders the rows (issue 999). */
  readonly sort?: "ascending" | "descending" | "none";
  /** Its header clicked. */
  readonly onSort?: () => void;
}

/** A column's header: its label, or with onSort a button with the arrow of its order. */
function Head({ column }: { readonly column: Column }) {
  if (!column.onSort) return <>{column.label}</>;
  return (
    <button type="button" className="th-sort" onClick={column.onSort} data-sort={column.key}>
      {column.label}
      {column.sort === "ascending" ? <span aria-hidden="true"> ▲</span>
        : column.sort === "descending" ? <span aria-hidden="true"> ▼</span> : null}
    </button>
  );
}

export interface Row {
  readonly key: string;
  readonly cells: Readonly<Record<string, ReactNode>>;
  /** The row's name where words are needed (its tick box's name); its first cell's text by default. */
  readonly name?: string;
}

export interface TableProps {
  /** What the table lists, read out as its name. */
  readonly label: string;
  readonly columns: readonly Column[];
  readonly rows: readonly Row[];
  /** The one line an empty table shows, in the user's words: "Nothing was sent this week." */
  readonly empty: string;
  readonly onOpen?: (key: string) => void;
  /** The keys of the ticked rows; given with onTick, each row has a tick box. */
  readonly ticked?: ReadonlySet<string>;
  readonly onTick?: (key: string, ticked: boolean) => void;
  /** Loading: "first" while it has no rows to show yet, "again" while a new tab, filter, sort, search or page loads. */
  readonly loading?: "first" | "again" | false;
  /** How many grey rows a first load draws. */
  readonly skeletonRows?: number;
}

function nameOf(row: Row, first: Column | undefined): string {
  if (row.name) return row.name;
  const cell = first ? row.cells[first.key] : null;
  return typeof cell === "string" || typeof cell === "number" ? String(cell) : row.key;
}

/** The 2 px bar on a table's top edge while it loads again: moving, no amount; there only while it runs. */
export function EdgeBar({ on, label }: { readonly on: boolean; readonly label: string }) {
  return on ? (
    <div className="edgebar" role="progressbar" aria-label={label} data-edge="">
      <i />
    </div>
  ) : null;
}

function Skeleton({ label, columns, count, ticks }: { label: string; columns: readonly Column[]; count: number;
                                                      ticks: boolean }) {
  return (
    <div className="tblwrap" aria-busy="true" data-skeleton="">
      <p className="vh" role="status">{`Loading ${label.toLowerCase()}.`}</p>
      <div className="tblscroll">
        <table className="tbl cards" aria-label={label}>
          <thead>
            <tr>
              {ticks ? <th className="c-tick"><span className="vh">Ticked</span></th> : null}
              {columns.map((c) => <th key={c.key} scope="col" className={c.align === "right" ? "r" : undefined}>{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: count }, (_, r) => (
              <tr key={r} className="skel-row" aria-hidden="true">
                {ticks ? <td className="c-tick" /> : null}
                {columns.map((c, i) => (
                  <td key={c.key} className={i === 0 ? "first" : undefined}>
                    <span className="skel" style={{ width: `${[72, 58, 66, 49, 61][(r + i) % 5]}%` }} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Table({ label, columns, rows, empty, onOpen, ticked, onTick, loading = false, skeletonRows = 3 }: TableProps) {
  const skeleton = rows.length === 0 && loading === "first";
  const wasSkeleton = useRef(false);
  const landing = useRef(false);                         // the rows that replace the grey ones fade in
  if (skeleton) landing.current = false;
  else if (wasSkeleton.current) landing.current = true;
  useEffect(() => {
    wasSkeleton.current = skeleton;
  });
  if (skeleton) {
    return <Skeleton label={label} columns={columns} count={skeletonRows} ticks={Boolean(onTick)} />;
  }
  if (rows.length === 0) {
    return (
      <div className="tblwrap" role="group" aria-label={label} aria-busy={loading === "again" || undefined}>
        <EdgeBar on={loading === "again"} label={`Loading ${label.toLowerCase()}`} />
        <p className="tbl-empty">{empty}</p>
      </div>
    );
  }
  const ticks = Boolean(onTick);
  const first = columns[0];
  const open = (key: string) => onOpen?.(key);
  const enter = (event: KeyboardEvent<HTMLTableRowElement>, key: string) => {
    if (event.target !== event.currentTarget) return;    // a key on a control inside the row is the control's
    if (event.key === "Enter") {
      event.preventDefault();
      open(key);
    }
  };
  return (
    <div className="tblwrap" aria-busy={loading === "again" || undefined} data-rows="">
      <EdgeBar on={loading === "again"} label={`Loading ${label.toLowerCase()}`} />
      <div className="tblscroll">
        <table className="tbl cards" aria-label={label}>
          <thead>
            <tr>
              {ticks ? <th className="c-tick"><span className="vh">Ticked</span></th> : null}
              {columns.map((c) => (
                <th key={c.key} scope="col" className={c.align === "right" ? "r" : undefined} aria-sort={c.onSort ? c.sort : undefined}>
                  <Head column={c} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody className={landing.current ? "landing" : undefined}>
            {rows.map((row) => {
              const isTicked = ticked?.has(row.key) ?? false;
              const classes = [onOpen ? "click" : "", isTicked ? "ticked" : ""].filter(Boolean).join(" ");
              return (
                <tr key={row.key} data-key={row.key} className={classes || undefined} tabIndex={onOpen ? 0 : undefined}
                    onClick={onOpen ? (event) => {
                      if (rowClickOpens(event)) open(row.key);
                    } : undefined}
                    onKeyDown={onOpen ? (event) => enter(event, row.key) : undefined}>
                  {ticks ? (
                    <td className="c-tick">
                      <label className="tick">
                        <input type="checkbox" checked={isTicked} aria-label={`Tick ${nameOf(row, first)}`}
                               onChange={(event) => onTick?.(row.key, event.target.checked)} />
                      </label>
                    </td>
                  ) : null}
                  {columns.map((c, i) => (
                    <td key={c.key} className={[i === 0 ? "first" : "", c.align === "right" ? "r" : ""].filter(Boolean).join(" ") || undefined}
                        data-l={i === 0 ? undefined : c.label}>
                      {row.cells[c.key] ?? null}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
