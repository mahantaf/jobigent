// Implements docs/architecture.md §6 (Proof, the new interface: Insights; docs/console/insights.md). The By kind of
// role tab, chart first (decision 9, the plan's §4.6): Read by the model, by kind, stacked by verdict; Not read yet, by
// kind, hollow bars, each a button that sends that pile to the model through the Ask with its price; Stopped by rules,
// by kind; and Tailored and sent, by kind. The table behind each is the full grid, every kind against every pile, each
// pile's count a button. From GET /api/stats/kinds, the source the user picks its own reply; a pile's question from GET
// /api/triage-all, then POST /api/triage-all through the Ask.

import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { ApiError, UNREACHABLE } from "../../api/client";
import { Ask } from "../../kit/Ask";
import { ChartPanel } from "../../kit/charts";
import { Fold } from "../../kit/Fold";
import { type PileForecast, pileQuestion, pileQuote } from "../../kit/paid";
import { Segmented } from "../../kit/Segmented";
import { Table } from "../../kit/Table";
import { toast } from "../../kit/Toast";
import {
  EMPTY_PILE, type Group, type KindRow, NONE_TO_MODEL, type Pile, READ_SUB, RULES_SUB, type RoleStats, SENT_SUB, SOURCES,
  type Source, UNREAD_SUB, notRead, pileLines, pileName, pileQuery, pileTitle, queuedWords, readSpec, rulesSpec, sentSpec,
  skippedWords, unreadSpec,
} from "./model";

interface Asking {
  readonly pile: Pile;
  readonly forecast: PileForecast;
  readonly name: string;
}

function said(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : UNREACHABLE;
}

/** A pile's key: "backend/all" for a bar, "backend/senior" or "all/all" for a count of the grid. */
function pileId(pile: Pile): string {
  return `${pile.kind?.key ?? "all"}/${pile.group ?? "all"}`;
}

/** A pile's question: GET /api/triage-all for it, then the Ask with its price, or a toast when the pile is empty. One
 * question at a time: a press while one is out is ignored, and one still out when the user picks another source is dropped,
 * since its pile is no longer the one the user sees (issue 1463). */
function usePile(stats: RoleStats, source: Source) {
  const [asking, setAsking] = useState<Asking | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const out = useRef<symbol | null>(null);
  useEffect(() => () => {
    out.current = null;
    setBusy(null);
  }, [source]);
  const ask = useCallback(async (pile: Pile) => {
    if (out.current !== null) return;
    const mine = Symbol();
    out.current = mine;
    setBusy(pileId(pile));
    try {
      const forecast = await pileQuestion(pileQuery(pile, source));
      if (out.current !== mine) return;
      if (forecast.postings === 0) {
        toast(EMPTY_PILE);
        return;
      }
      setAsking({ pile, forecast, name: pileName(pile, stats.groups) });
      setOpen(true);
    } catch (e) {
      if (out.current === mine) toast(said(e));
    } finally {
      if (out.current === mine) {
        out.current = null;
        setBusy(null);
      }
    }
  }, [source, stats.groups]);
  const latest = useRef(ask);
  latest.current = ask;
  /** Stable, so a chart whose numbers didn't change keeps its marks and still asks for the pile the user sees now. */
  const askKind = useCallback((kind: KindRow) => void latest.current({ kind, group: null }), []);
  const dialog = asking ? (
    <Ask open={open} onClose={() => setOpen(false)} action="triage-all" data-k="pile"
         title={pileTitle(asking.forecast)} lines={pileLines(asking.forecast, asking.name)} go="Triage"
         body={{ posting_ids: asking.forecast.posting_ids }}
         {...(asking.forecast.model === 0 ? { free: NONE_TO_MODEL } : {})}
         price={(estimate) => pileQuote(estimate, asking.forecast.model)} {...(asking.forecast.model > 1 ? { many: "total" as const } : {})}
         onDone={(reply) => toast(queuedWords(reply))} />
  ) : null;
  return { ask, askKind, busy, dialog };
}

function PileButton({ n, pile, label, busy, onAsk }: { readonly n: number; readonly pile: Pile; readonly label: string;
                                                       readonly busy: boolean; readonly onAsk: (pile: Pile) => void }) {
  if (n === 0) return <>0</>;
  return (
    <button type="button" className="in-pile" aria-label={`${n.toLocaleString("en-US")}: send this pile to the model, ${label}`}
            title="Send this pile to the model. It asks first, with the price." aria-busy={busy || undefined}
            data-pile={pileId(pile)} onClick={() => onAsk(pile)}>
      {n.toLocaleString("en-US")}
    </button>
  );
}

/** The full grid of version 2: every kind against every pile, the All kinds row last, each pile's count a button. */
function Grid({ stats, onAsk, busy }: { readonly stats: RoleStats; readonly onAsk: (pile: Pile) => void;
                                       readonly busy: string | null }) {
  const groups = stats.groups as readonly { key: Group; label: string }[];
  const pile = (kind: KindRow, group: Group | null, n: number): ReactNode => {
    const p: Pile = { kind: kind.key === "all" ? null : kind, group };
    return <PileButton n={n} pile={p} label={pileName(p, stats.groups)} busy={busy === pileId(p)} onAsk={onAsk} />;
  };
  const row = (k: KindRow) => ({
    key: k.key,
    name: k.label,
    cells: {
      kind: k.key === "all" ? <b>{k.label}</b> : k.label,
      ...Object.fromEntries(groups.map((g) => [`u-${g.key}`, pile(k, g.key, k.untriaged[g.key])])),
      "u-all": pile(k, null, notRead(k)),
      apply: k.triaged.apply.toLocaleString("en-US"),
      consider: k.triaged.consider.toLocaleString("en-US"),
      skip: k.triaged.skip.toLocaleString("en-US"),
      skipped: (() => {
        const n = Object.values(k.gate_1).reduce((a, b) => a + b, 0);
        const rules = skippedWords(k, stats.rules);
        return n && rules.length
          ? <Fold summary={n.toLocaleString("en-US")}><ul className="in-rules">{rules.map((r) => <li key={r}>{r}</li>)}</ul></Fold>
          : n.toLocaleString("en-US");
      })(),
      blocked: k.blocked.toLocaleString("en-US"),
      tailored: k.tailored.toLocaleString("en-US"),
      sent: k.sent.toLocaleString("en-US"),
    },
  });
  return (
    <Table label="Every kind against every pile" empty="No posting yet."
           columns={[{ key: "kind", label: "Kind" },
                     ...groups.map((g) => ({ key: `u-${g.key}`, label: `Not read yet: ${g.label}`, align: "right" as const })),
                     { key: "u-all", label: "Not read yet: in all", align: "right" },
                     { key: "apply", label: "Model: Apply", align: "right" }, { key: "consider", label: "Model: Consider", align: "right" },
                     { key: "skip", label: "Model: Skip", align: "right" }, { key: "skipped", label: "Rules: Skipped", align: "right" },
                     { key: "blocked", label: "Rules: Blocked", align: "right" }, { key: "tailored", label: "Tailored", align: "right" },
                     { key: "sent", label: "Sent", align: "right" }]}
           rows={[...stats.kinds.map(row), row(stats.total)]} />
  );
}

export interface KindsTabProps {
  readonly stats: RoleStats;
  readonly source: Source;
  readonly onSource: (source: Source) => void;
}

export function KindsTab({ stats, source, onSource }: KindsTabProps) {
  const { ask, askKind, busy, dialog } = usePile(stats, source);
  const grid = <Grid stats={stats} onAsk={(p) => void ask(p)} busy={busy} />;
  return (
    <div className="in-tab" data-tab="kinds">
      <div className="in-sec-hd in-kinds-hd">
        <p className="in-note">Every posting not archived, counted now, by the kind of role its title names.</p>
        <Segmented label="Postings" value={source} onChange={(k) => onSource(k as Source)}
                   items={SOURCES.map((s) => ({ key: s.key, label: s.label }))} />
      </div>
      <div className="in-stack">
        <ChartPanel grow spec={readSpec(stats)} sub={READ_SUB} level={2} table={grid} empty="No posting read by the model yet." />
        <ChartPanel grow spec={unreadSpec(stats, askKind, busy?.endsWith("/all") ? busy.slice(0, -"/all".length) : null)} sub={UNREAD_SUB} level={2} table={grid} empty="Every posting has been read." />
        <ChartPanel grow spec={rulesSpec(stats)} sub={RULES_SUB} level={2} table={grid} />
        <ChartPanel grow spec={sentSpec(stats)} sub={SENT_SUB} level={2} table={grid} empty="No page tailored yet." />
      </div>
      {stats.unsure_waiting.said && <p className="in-note" data-unsure="">{stats.unsure_waiting.said}</p>}
      <p className="in-note" data-order="">
        The model reads in this order: the postings you added first, then Other, then Research, then Testing and QA,
        then Senior. A posting whose triage is waiting or running isn't counted as not read yet until it ends.
      </p>
      {dialog}
    </div>
  );
}
