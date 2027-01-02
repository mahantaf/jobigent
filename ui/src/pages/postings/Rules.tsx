// Implements docs/architecture.md §6 (Proof, the new interface: Postings, Stopped by rules; docs/console/postings.md).
// The Stopped by rules tab (the plan's R3, §4.2 and §17.5): what gate 1 decided with no model call, from GET
// /api/gate-1, in its groups, each folded with its total and what its rule tests: the latest 50, Show more asking that
// group's next 50 after the last one shown, and each row with Send to the model through the Ask, or "Sent to the model"
// once the user has. The panel is read on open, on focus when older than 30 s and after an action, never on a timer; a refresh
// keeps every open fold, the rows Show more brought and focus, since the folds and the later pages are this tab's own.
// A click anywhere on a row but its links and Send to the model opens its drawer, as its title does (issue 859).

import { PRIORITY_HOVER } from "../../kit/Marks";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation } from "react-router";
import { get } from "../../api/client";
import { queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { followTitle } from "../../kit/rowClick";
import { toast } from "../../kit/Toast";
import { GROUPS, groupSummary, joined } from "./drawer";
import { SendToModel } from "./PostingDrawer";
import {
  FROM_ROW, type Gate1Group, type Gate1Page, type Gate1Panel, type Gate1Row, fullDate, linksOf, saidOf, shortDate,
} from "./model";

interface More {
  readonly rows: readonly Gate1Row[];
  readonly next: string | null;
}

/** A click anywhere on a row follows its title's link (issue 859). */
const OPEN_ROW = followTitle("a[data-open-posting]");

function RuleRow({ row }: { row: Gate1Row }) {
  const { search } = useLocation();                    // the address's words stay, so Back is the same list (issue 2409)
  const links = linksOf(row);
  const sent = row.state === "discovered";
  return (
    <li className="pr-row" data-rule-row={row.id} onClick={OPEN_ROW}>
      <div className="pr-main">
        <span className="pr-co">{row.company ?? "No company"}</span>
        {row.by_hand_priority !== undefined ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${row.by_hand_priority}`}</span> : null}
        <Link to={{ pathname: `/postings/${row.id}`, search }} state={FROM_ROW} className="pr-title" data-open-posting={row.id}>
          {row.title ?? "No title"}
        </Link>
        <span className="pr-loc">{row.location ?? "No location"}</span>
        <span className="pr-why">{row.triage_rationale ?? ""}</span>
      </div>
      <div className="pr-side">
        <span className="pr-date" title={fullDate(row.triage_at)}>{shortDate(row.triage_at)}</span>
        {links.map((l, i) => (l.href
          ? <a key={i} href={l.href} target="_blank" rel="noopener noreferrer" title={l.title}>{l.label}</a>
          : <span key={i} title={l.title}>{l.label}</span>))}
        {sent ? <span className="pr-sent" data-sent="">Sent to the model</span> : <SendToModel row={row} />}
      </div>
    </li>
  );
}

function Group({ group, label, line, rows, total, next, open, onToggle }: {
  group: Gate1Group; label: string; line: string; rows: readonly Gate1Row[]; total: number; next: string | null;
  open: boolean; onToggle: (open: boolean) => void;
}) {
  const [more, setMore] = useState<More | null>(null);
  const [asking, setAsking] = useState(false);
  const shown = more ? joined(rows, more.rows) : rows;
  const after = more ? more.next : next;
  const showMore = async () => {
    if (after === null) return;
    setAsking(true);
    try {
      const page = await get("/api/gate-1", { query: { group, after } }) as Gate1Page;
      setMore({ rows: [...(more?.rows ?? []), ...(page.rows ?? [])], next: page.next ?? null });
    } catch (e) {
      toast(saidOf(e, "The next rows didn't load."));
    } finally {
      setAsking(false);
    }
  };
  return (
    <details className="fold pr-group" open={open} onToggle={(e) => onToggle(e.currentTarget.open)} data-group={group}>
      <summary><span data-group-summary="">{groupSummary(label, total)}</span></summary>
      <div className="fold-body">
        <p className="pr-line">{line}</p>
        {shown.length ? (
          <ul className="pr-rows">{shown.map((r) => <RuleRow key={r.id} row={r} />)}</ul>
        ) : <p className="pr-line soft">Nothing stopped here.</p>}
        {after !== null ? (
          <p className="pr-line">
            <span>{`Showing ${shown.length.toLocaleString("en-US")} of ${total.toLocaleString("en-US")}.`}</span>{" "}
            <Button kind="outlined" size="sm" waiting={asking} onClick={() => void showMore()} data-more={group}>Show more</Button>
          </p>
        ) : null}
      </div>
    </details>
  );
}

export function RulesTab() {
  const read = useQuery(queryOptions("gate1"));
  const [open, setOpen] = useState<ReadonlySet<Gate1Group>>(new Set());   // the tab's own: a refresh never folds one
  const panel = read.data as Gate1Panel | undefined;
  if (panel === undefined || !("totals" in panel)) {
    if (read.error) {
      return (
        <p className="ps-said" role="alert" data-page-error="">
          {read.error.message} <Button kind="outlined" size="sm" onClick={() => void read.refetch()}>Try again</Button>
        </p>
      );
    }
    return <p className="ps-said" role="status" data-rules-loading="">Loading what the rules stopped.</p>;
  }
  const all = GROUPS.reduce((n, g) => n + (panel.totals[g.key] ?? 0), 0);
  return (
    <div className="ps-body pr-body" data-tab-body="rules">
      <p className="ps-lede" data-rules-lede="">
        {all === 0 ? "No rule has stopped a posting."
          : `${all.toLocaleString("en-US")} postings the free rules stopped, none read by a model. Send one to the model when a rule was wrong.`}
      </p>
      {GROUPS.map((g) => (
        <Group key={g.key} group={g.key} label={g.label} line={g.line} rows={panel[g.key] ?? []}
               total={panel.totals[g.key] ?? 0} next={panel.next[g.key] ?? null} open={open.has(g.key)}
               onToggle={(on) => setOpen((was) => {
                 if (on === was.has(g.key)) return was;
                 const next = new Set(was);
                 if (on) next.add(g.key);
                 else next.delete(g.key);
                 return next;
               })} />
      ))}
    </div>
  );
}
