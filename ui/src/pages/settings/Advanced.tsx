// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md). Settings' Advanced
// fold: the models, a row a prompt with its model, effort, thinking and reply limit and its spend today and over seven
// days; today's spend by step, which adds up to the frame's figure; the engines and every other knob; the token limits;
// and the fixed limits, rule 8's caps and the price list, read only.

import { Fold } from "../../kit/Fold";
import { Table } from "../../kit/Table";
import { money } from "../../frame/words";
import { Control, From, Knob, type KnobActions } from "./Knob";
import {
  CELL_NAMES, MODEL_CELLS, type ModelRow, type SettingRow, centsWords, cost, lineOf, nameOf, stepsToday, valueWords,
} from "./model";

function Models({ rows, actions }: { readonly rows: readonly ModelRow[]; readonly actions: KnobActions }) {
  return (
    <div className="set-sub" data-section="models">
      <h3>Models</h3>
      <p className="set-line">The model, effort, thinking and longest reply of each prompt's calls (§3), and what each
        spent today and over the last 7 days. Changing a model asks first, with what a call is likely to cost on it.</p>
      <Table label="Models" empty="No prompt."
             columns={[{ key: "prompt", label: "Prompt" },
                       ...MODEL_CELLS.map((c) => ({ key: c, label: CELL_NAMES[c] })),
                       { key: "today", label: "Today", align: "right" as const },
                       { key: "week", label: "7 days", align: "right" as const }]}
             rows={rows.map((m) => ({
               key: m.prompt, name: m.prompt,
               cells: {
                 prompt: <span className="set-prompt" data-prompt={m.prompt}>{m.prompt}</span>,
                 ...Object.fromEntries(MODEL_CELLS.map((c) => [c, (
                   <span className="set-cell" data-cell={m[c].knob}>
                     <Control row={m[c]} label={`${CELL_NAMES[c]}, ${m.prompt}`} actions={actions} />
                     <From row={m[c]} actions={actions} compact />
                     {actions.keys ? <code className="set-key" data-key="">{m[c].knob}</code> : null}
                     {actions.refused(m[c].knob) !== null
                       ? <span className="set-refused" role="alert" data-refused="">{actions.refused(m[c].knob)}</span> : null}
                   </span>
                 )])),
                 today: <span data-spend-today="">{cost(m.spend.today)}</span>,
                 week: <span title={`${m.spend.calls} calls`}>{cost(m.spend.week)}</span>,
               },
             }))} />
    </div>
  );
}

/** Today's spend by step, adding up to the frame's figure; before the frame's figure lands, a line saying so. */
function Today({ rows, spent }: { readonly rows: readonly ModelRow[]; readonly spent: number | undefined }) {
  const steps = stepsToday(rows, spent);
  return (
    <div className="set-sub" data-section="spend-steps">
      <h3>Spent today, by step</h3>
      {steps === null || spent === undefined ? <p className="set-line">Today's figure isn't in yet.</p> : (
        <>
          <Table label="Spent today, by step" empty="Nothing spent today."
                 columns={[{ key: "step", label: "Step" }, { key: "spent", label: "Today", align: "right" }]}
                 rows={steps.map((s) => ({ key: s.key, name: s.name, cells: {
                   step: s.name, spent: <span data-step-cents={s.cents}>{centsWords(s.cents)}</span>,
                 } }))} />
          <p className="set-total" data-spend-total="">
            Spent today: <b>{money(spent)}</b>, the spend meter's figure. The budget's day is UTC's.
          </p>
        </>
      )}
    </div>
  );
}

function Group({ title, section, rows, actions, line }: {
  readonly title: string; readonly section: string; readonly rows: readonly SettingRow[];
  readonly actions: KnobActions; readonly line?: string;
}) {
  return (
    <div className="set-sub" data-section={section}>
      <h3>{title}</h3>
      {line ? <p className="set-line">{line}</p> : null}
      <div className="set-rows">{rows.map((r) => <Knob key={r.knob} row={r} actions={actions} />)}</div>
    </div>
  );
}

/** Rule 8's caps and the price list, read only: shown, never changed here. */
function Fixed({ rows, actions }: { readonly rows: readonly SettingRow[]; readonly actions: KnobActions }) {
  const prices = rows.find((r) => r.knob === "prices");
  const caps = rows.filter((r) => r.knob !== "prices");
  const list = prices && prices.value !== null && typeof prices.value === "object"
    ? Object.entries(prices.value as Record<string, Record<string, number>>) : [];
  return (
    <div className="set-sub" data-section="fixed">
      <h3>Fixed limits</h3>
      <p className="set-line">Rule 8's caps are fixed by CLAUDE.md, and the prices are Anthropic's published rates, kept
        in the profile: none is changed here.</p>
      <Table label="Fixed limits" empty="No fixed limit."
             columns={[{ key: "name", label: "Limit" }, { key: "value", label: "Value", align: "right" },
                       { key: "line", label: "What it is" }]}
             rows={caps.map((r) => ({ key: r.knob, name: nameOf(r), cells: {
               name: <>{nameOf(r)}{actions.keys ? <code className="set-key" data-key="">{r.knob}</code> : null}</>,
               value: <span data-value="">{valueWords(r.knob, r.value)}</span>, line: lineOf(r),
             } }))} />
      {prices ? (
        <>
          <h4>Prices, dollars a million tokens{actions.keys ? <code className="set-key" data-key="">prices</code> : null}</h4>
          <Table label="Prices" empty="The profile lists no price."
                 columns={[{ key: "model", label: "Model" }, { key: "input", label: "Input", align: "right" },
                           { key: "output", label: "Output", align: "right" },
                           { key: "cache_write", label: "Cache write", align: "right" },
                           { key: "cache_read", label: "Cache read", align: "right" }]}
                 rows={list.map(([model, rates]) => ({ key: model, name: model, cells: {
                   model, input: money(rates.input ?? 0), output: money(rates.output ?? 0),
                   cache_write: money(rates.cache_write ?? 0), cache_read: money(rates.cache_read ?? 0),
                 } }))} />
        </>
      ) : null}
    </div>
  );
}

export function Advanced({ models, other, tokens, fixed, spent, actions }: {
  readonly models: readonly ModelRow[]; readonly other: readonly SettingRow[]; readonly tokens: readonly SettingRow[];
  readonly fixed: readonly SettingRow[]; readonly spent: number | undefined; readonly actions: KnobActions;
}) {
  return (
    <section className="set-sec" aria-labelledby="set-h-advanced" data-section="advanced">
      <Fold summary={<h2 id="set-h-advanced">Advanced</h2>}>
        <Models rows={models} actions={actions} />
        <Today rows={models} spent={spent} />
        <Group title="Engines and the rest" section="other" rows={other} actions={actions}
               line="The engines, modes and thresholds, each applying at the next job or request." />
        <Group title="Token limits" section="tokens" rows={tokens} actions={actions}
               line="Tokens all model calls in one job may use, by job kind. Raising one asks first." />
        <Fixed rows={fixed} actions={actions} />
      </Fold>
    </section>
  );
}
