// Implements docs/architecture.md §6 (Proof, the new interface: The frame, The spend meter). The spend meter in its
// three forms, one for each width: the rail's meter (1100 px and wider), the ring in the icon rail (761 to 1099 px)
// and the pill in the phone's top bar (760 px and narrower), each from GET /api/activity's `budget` and each a link to
// Activity. Before the read lands each holds its place and shows no number, never a 0 first; a read that fails before
// any landed says the client's sentence in the meter's place; a later failure keeps the last figure. A figure that
// changes changes at once and flashes once.

import type { CSSProperties } from "react";
import { useRef } from "react";
import { Link } from "react-router";
import { type Budget, WARN_AT, money, overdraftWords, resetWords, share, spentWords } from "./words";

export interface SpendProps {
  readonly budget: Budget | undefined;
  /** The client's sentence when the read failed and none has landed yet. */
  readonly failed: string | null;
}

/** The figure's class: `fl` (one flash) when it differs from the figure drawn before it, nothing the first time. */
function useFlash(value: string): string {
  const seen = useRef<string | null>(null);
  const changed = seen.current !== null && seen.current !== value;
  seen.current = value;
  return changed ? "fl" : "";
}

function Figure({ value }: { value: string }) {
  const flash = useFlash(value);
  return (
    <b key={value} className={`figure ${flash}`.trim()} data-figure="">
      {value}
    </b>
  );
}

/** The rail's meter: spent today of the day's limit, the bar, the overdraft beside it, and when the day resets. */
export function SpendCard({ budget, failed }: SpendProps) {
  if (budget === undefined) {
    return (
      <div className="meter-card waiting" data-spend="card" aria-busy={failed === null}>
        {failed !== null && <span className="xs soft">{failed}</span>}
      </div>
    );
  }
  const pct = share(budget);
  const over = overdraftWords(budget);
  const reset = resetWords(budget.resets_at);
  return (
    <Link to="/activity" className="meter-card" data-spend="card">
      <span className="xs soft">Spent today</span>
      <span className="amount">
        <Figure value={money(budget.spent)} /> of {money(budget.ceiling)}
      </span>
      <span className={`meter${pct >= WARN_AT ? " warn" : ""}`} aria-hidden="true">
        <i style={{ "--v": `${pct}%` } as CSSProperties} />
      </span>
      {over !== null && <span className="xs soft" data-spend="overdraft">{over}</span>}
      {reset !== null && <span className="xs soft" data-spend="reset">{reset}</span>}
    </Link>
  );
}

function named(budget: Budget): string {
  const reset = resetWords(budget.resets_at);
  const over = overdraftWords(budget);
  return [`${spentWords(budget)}.`, over, reset].filter((part) => part !== null).join(" ");
}

/** The icon rail's ring: the amount inside, the share of the day's limit around it. */
export function SpendRing({ budget, failed }: SpendProps) {
  if (budget === undefined) {
    return (
      <div className="ring waiting" data-spend="ring">
        {failed !== null && <span className="vh">{failed}</span>}
      </div>
    );
  }
  const pct = share(budget);
  const name = named(budget);
  return (
    <Link to="/activity" className={`ring${pct >= WARN_AT ? " warn" : ""}`} style={{ "--v": pct } as CSSProperties}
          aria-label={name} title={name} data-spend="ring">
      <Figure value={money(budget.spent)} />
    </Link>
  );
}

/** The phone's pill: the amount, in the top bar. */
export function SpendPill({ budget, failed }: SpendProps) {
  if (budget === undefined) {
    return (
      <div className="spendpill waiting" data-spend="pill">
        {failed !== null && <span className="vh">{failed}</span>}
      </div>
    );
  }
  const pct = share(budget);
  return (
    <Link to="/activity" className={`spendpill${pct >= WARN_AT ? " warn" : ""}`} aria-label={named(budget)}
          data-spend="pill">
      <Figure value={money(budget.spent)} />
    </Link>
  );
}
