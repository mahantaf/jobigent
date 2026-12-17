// Implements docs/architecture.md §6 (Proof, the new interface: Postings, Tonight's rows and the posting drawer) and
// §2.3 (Is it still open, issue 1278): what the night's open check found, beside the posting. A posting it found closed
// carries a "closed" tag with its date, in the queue and on Postings beside the title and in the drawer beside the
// verdict; the drawer also says the check's last read in words. An open or unknown read draws nothing on a row.

import { Tag } from "../../kit/Marks";
import { shortDate } from "./model";

type Checked = {
  readonly open_result: "open" | "closed" | "unknown" | null;
  readonly open_checked_at: string | null;
  readonly closed_at: string | null;
  readonly open_unknowns: number;
  readonly state?: string;
};

export const CLOSED_TAG = "closed";

/** The check's last read in words, or null before the first (§2.3). */
export function openCheckWords(p: Checked, now: Date = new Date()): string | null {
  if (p.open_result === null || p.open_checked_at === null) return null;
  if (p.open_result === "closed") {
    const kept = p.state === "applied" ? " You applied, so it stays as it is." : "";
    return `Closed: the open check found it gone on ${shortDate(p.closed_at ?? p.open_checked_at, now)}.${kept}`;
  }
  if (p.open_result === "open") return `Still open when checked on ${shortDate(p.open_checked_at, now)}.`;
  const times = p.open_unknowns > 1 ? ` (${p.open_unknowns} nights in a row)` : "";
  return `The open check couldn't tell whether it is open on ${shortDate(p.open_checked_at, now)}${times}.`;
}

/** The "closed" tag with its date, or nothing while the posting isn't found closed. */
export function ClosedTag({ p }: { readonly p: Checked }) {
  if (p.open_result !== "closed") return null;
  return (
    <span data-closed="">
      <Tag title={openCheckWords(p) ?? ""}>{`${CLOSED_TAG} ${shortDate(p.closed_at ?? p.open_checked_at)}`}</Tag>
    </span>
  );
}
