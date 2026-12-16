// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, History; Postings, The posting drawer;
// docs/console/workspace.md and postings.md). What a page or a posting cost so far, the one table History and the
// posting drawer draw (the plan's §4.9, §17.2 "Cost so far" and §17.7; issue 931): each step, what it cost and what it
// was quoted beside it; each step a fold, its name its summary (with "2 jobs" for a step of several), that opens to its
// jobs and calls and each prompt with its cost, calls and thinking share. On a phone each step is a card titled by its
// name, its cost and quote under it by their column's name.

import type { Cost } from "./model";
import { costRows, stepLines } from "./model";
import "./cost.css";

export function CostTable({ cost, className }: { readonly cost: Cost; readonly className: string }) {
  const rows = costRows(cost);
  if (!rows.length) return null;
  return (
    <table className={`cost-tbl ${className}`}>
      <thead>
        <tr><th scope="col">Step</th><th scope="col" className="r">It cost</th><th scope="col" className="r">It was quoted</th></tr>
      </thead>
      <tbody>
        {rows.map((r, i) => {
          const step = cost.steps[i];
          const lines = step ? stepLines(step) : [];
          return (
            <tr key={r.step} data-step={r.step}>
              <th scope="row">
                <details className="fold cost-step" data-step-fold="">
                  <summary>{r.label}{r.jobs > 1 ? <span className="soft">{` ${r.jobs} jobs`}</span> : null}</summary>
                  <ul className="cost-prompts" data-prompts="">
                    {lines.map((line, j) => <li key={j}>{line}</li>)}
                  </ul>
                </details>
              </th>
              <td className="r" data-l="It cost" data-cost-actual="">{r.cost}</td>
              <td className="r soft" data-l="It was quoted" data-cost-quoted="">{r.quoted}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
