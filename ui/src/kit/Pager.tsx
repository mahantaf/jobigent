// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Pager (issue 999): under
// a table that holds more rows than a page, "Rows 1 to 25 of 50", Previous, "Page 1 of 2", Next and the rows a page to
// choose from. Previous on the first page and Next on the last are disabled; the page holds what it is given.

import { useId } from "react";
import { Button } from "./Button";
import "./kit.css";

export interface PagerProps {
  /** What the table lists, for the pager's name: "Sent". */
  readonly label: string;
  /** "Rows 1 to 25 of 50". */
  readonly range: string;
  readonly page: number;
  readonly pages: number;
  readonly size: number;
  readonly sizes: readonly number[];
  readonly onPage: (page: number) => void;
  readonly onSize: (size: number) => void;
}

export function Pager({ label, range, page, pages, size, sizes, onPage, onSize }: PagerProps) {
  const id = useId();
  return (
    <nav className="pager" aria-label={`${label}: pages`} data-pager="">
      <span data-range="">{range}</span>
      <span className="pager-grow" />
      <Button kind="quiet" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)} data-prev="">Previous</Button>
      <span className="pager-no" data-pageno="">{`Page ${page} of ${pages}`}</span>
      <Button kind="quiet" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)} data-next="">Next</Button>
      <label className="vh" htmlFor={`${id}-size`}>Rows a page</label>
      <select id={`${id}-size`} className="input pager-size" value={size} onChange={(e) => onSize(Number(e.target.value))}
              data-size="">
        {sizes.map((s) => <option key={s} value={s}>{`${s} a page`}</option>)}
      </select>
    </nav>
  );
}
