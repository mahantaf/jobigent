// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). The Postings
// toolbar (the plan's R2, §4.2 and §17.5): the search, whose words are asked for 220 ms after the last keystroke;
// Archived, Skipped by rules with its count (`counts.skipped`, issue 931) and Dropped by you, one at a time; the verdict chips with their counts, a zero not drawn
// but the pressed one; More filters, every other facet's values with their counts, company largest first and the first
// 10 until expanded, a pressed value always shown with its count even at 0; Clear; and Sort by, which stands for the
// headers on a phone and for a folded date's under 1280 px. On a phone the chips and More filters fold into
// "Filters (2 on)", which stays open once opened, whatever a refresh does. Beside the views, Has a note (issue 700).
// Over the verdict chips, Where it is (issue 1930): a chip a state, in plain words, with its count (`counts.state`).

import { type ReactNode, useId, useState } from "react";
import { Chip } from "../../kit/Chip";
import {
  ARCHIVE_HOVER, FACETS, type FacetGroup, type Filters, HAS_NOTE, HAS_NOTE_HOVER, NO_FILTERS, type Order, type PostingCounts, SORT_BY, type Tab,
  type View, choices, filtersOn, moreOn, placeChips,
  sortValue, verdictChips,
} from "./model";

export interface ToolbarProps {
  readonly tab: Exclude<Tab, "rules">;
  readonly typed: string;
  readonly onType: (text: string) => void;
  readonly filters: Filters;
  readonly onFilters: (f: Filters) => void;
  readonly counts: PostingCounts | undefined;
  /** Skipped by rules' count, or null for none (`skippedCount`). */
  readonly skipped: number | null;
  readonly order: Order;
  readonly onOrder: (o: Order) => void;
  /** Triage selected, Tailor selected, Archive selected and Triage all, on the right. */
  readonly actions: ReactNode;
  /** The phone's Filters fold: open once opened. */
  readonly foldOpen: boolean;
  readonly onFold: (open: boolean) => void;
  readonly moreOpen: boolean;
  readonly onMore: (open: boolean) => void;
}

const VIEWS: readonly { readonly view: View; readonly label: string; readonly hover: string }[] = [
  { view: "archived", label: "Archived", hover: ARCHIVE_HOVER },
  { view: "skipped", label: "Skipped by rules", hover: "The postings a free rule skipped with no model call" },
  { view: "dropped", label: "Dropped by you", hover: "What you skipped or dropped, each with Restore" },
];

/** The row of chips that says where each posting is (issue 1930). */
const WHERE = "Where it is";

function MoreFilters({ filters, onFilters, counts }: Pick<ToolbarProps, "filters" | "onFilters" | "counts">) {
  const [allCompanies, setAllCompanies] = useState(false);
  const press = (group: FacetGroup, value: string, on: boolean) => {
    const facets = { ...filters.facets };
    if (on) facets[group] = value;
    else delete facets[group];
    onFilters({ ...filters, facets });
  };
  return (
    <div className="ps-more-body" data-more="">
      {FACETS.map((facet) => {
        const { shown, more } = choices(facet.group, counts, filters.facets[facet.group], allCompanies);
        if (!shown.length) return null;
        return (
          <div key={facet.group} className="chips" role="group" aria-label={facet.label} data-facet={facet.group}>
            <span className="chip-label" aria-hidden="true">{facet.label}</span>
            {shown.map((c) => (
              <Chip key={c.value} pressed={c.pressed} count={c.count} onPress={(on) => press(facet.group, c.value, on)}>
                {c.label}
              </Chip>
            ))}
            {facet.group === "company" && (more > 0 || allCompanies) ? (
              <button type="button" className="linkbtn" onClick={() => setAllCompanies(!allCompanies)} data-companies="">
                {allCompanies ? "Show the first 10" : `Show all ${(more + shown.length).toLocaleString("en-US")}`}
              </button>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function Chips(props: ToolbarProps) {
  const { filters, onFilters, counts, moreOpen, onMore } = props;
  const on = filtersOn(filters) - (filters.q.trim() ? 1 : 0) - (filters.view === "live" ? 0 : 1) - (filters.note ? 1 : 0);
  const more = moreOn(filters);
  const places = placeChips(counts, filters.facets.state);
  const place = (value: string, pressed: boolean) => {
    const { state: _, ...facets } = filters.facets;
    onFilters({ ...filters, facets: pressed ? { ...facets, state: value } : facets });
  };
  return (
    <>
      <div className="chips ps-places" role="group" aria-label={WHERE} data-places="">
        <span className="chip-label" aria-hidden="true">{WHERE}</span>
        {places.map((c) => (
          <Chip key={c.value} pressed={c.pressed} count={c.count} onPress={(p) => place(c.value, p)}>{c.label}</Chip>
        ))}
      </div>
      <div className="chips" role="group" aria-label="Verdict" data-verdicts="">
        <span className="chip-label" aria-hidden="true">Verdict</span>
        {verdictChips(counts, filters.verdict).map((c) => (
          <Chip key={c.value} pressed={c.pressed} count={c.count}
                onPress={(p) => onFilters({ ...filters, verdict: p ? c.value as Filters["verdict"] : null })}>
            {c.label}
          </Chip>
        ))}
        <button type="button" className="chip" aria-expanded={moreOpen} onClick={() => onMore(!moreOpen)} data-more-button="">
          {`More filters${more ? ` (${more} on)` : ""}`}
        </button>
        {on || filters.q || filters.view !== "live" || filters.note ? (
          <button type="button" className="linkbtn" onClick={() => {
            props.onType("");
            onFilters(NO_FILTERS);
          }} data-clear="">Clear</button>
        ) : null}
      </div>
      {moreOpen ? <MoreFilters filters={filters} onFilters={onFilters} counts={counts} /> : null}
    </>
  );
}

/** Has a note: drawn once the list's reply counts the postings with a note (issue 835), or while it is pressed; kept
 * in the address by the page (issue 700). */
function HasNote({ filters, onFilters, count }: Pick<ToolbarProps, "filters" | "onFilters"> & {
  readonly count: number | undefined;
}) {
  if (count === undefined && !filters.note) return null;
  return (
    <div className="chips" role="group" aria-label="Notes" data-has-note="">
      <span title={HAS_NOTE_HOVER}>
        <Chip pressed={filters.note} count={count ?? null} onPress={(p) => onFilters({ ...filters, note: p })}>{HAS_NOTE}</Chip>
      </span>
    </div>
  );
}

export function SortBy({ order, onOrder }: Pick<ToolbarProps, "order" | "onOrder">) {
  const id = useId();
  return (
    <div className="ps-sortby" data-sortby="">
      <label htmlFor={id}>Sort by</label>
      <select id={id} className="input" value={sortValue(order)}
              onChange={(e) => {
                const found = SORT_BY.find((s) => s.value === e.target.value);
                if (found) onOrder(found.order);
              }}>
        {SORT_BY.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
      </select>
    </div>
  );
}

export function Toolbar(props: ToolbarProps) {
  const { tab, typed, onType, filters, onFilters, actions, foldOpen, onFold } = props;
  const searchId = useId();
  const on = filtersOn(filters) - (filters.q.trim() ? 1 : 0) - (filters.view === "live" ? 0 : 1) - (filters.note ? 1 : 0);
  return (
    <div className="ps-toolbar" data-toolbar="">
      <div className="ps-tools">
        <div className="ps-search">
          <label className="vh" htmlFor={searchId}>Search postings</label>
          <input id={searchId} className="input" type="search" value={typed} onChange={(e) => onType(e.target.value)}
                 placeholder={tab === "you" ? "Company or title" : "Company or words in the title"} data-search="" />
        </div>
        <div className="chips ps-views" role="group" aria-label="Which postings">
          {VIEWS.map((v) => (
            <span key={v.view} title={v.hover}>
              <Chip pressed={filters.view === v.view} count={v.view === "skipped" ? props.skipped : null}
                    onPress={(p) => onFilters({ ...filters, view: p ? v.view : "live", verdict: null })}>{v.label}</Chip>
            </span>
          ))}
        </div>
        <HasNote filters={filters} onFilters={onFilters} count={props.counts?.has_note} />
        <span className="ps-grow" />
        <div className="ps-bulk">{actions}</div>
      </div>
      <details className="fold ps-filters" open={foldOpen} onToggle={(e) => {
        const open = e.currentTarget.open;
        if (open !== foldOpen) onFold(open);
      }} data-filters="">
        <summary>{`Filters${on ? ` (${on} on)` : ""}`}</summary>
        <div className="ps-filters-body"><Chips {...props} /></div>
      </details>
      <div className="ps-chips-wide"><Chips {...props} /></div>
      <SortBy order={props.order} onOrder={props.onOrder} />
    </div>
  );
}
