// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The header; docs/console/workspace.md). A
// company's no on the job's own page (issue 2518): on a sent page the header's Turned down, which opens Applications' own
// dialog; once marked, "Turned down Dec 8", its note, Change and Undo. The workspace's read gives the outcome alone, so the
// day and the note come from the application's row, GET /api/applications/page with `open`, asked only for a marked one.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { afterAction, queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Pill } from "../../kit/Marks";
import {
  type AppPage, type AppRow, DEFAULT_ORDER, type Mark, SIZES, canUndoMark, dayWords, markOf, pageQuery,
} from "../applications/model";
import { TurnedDownDialog, undoMarks } from "../applications/TurnedDown";
import type { Read } from "./model";

/** The header's two parts: `acts`, beside "Sent Nov 20", and `below`, the note, a failed read and the dialog. */
export function useTurnedDown(read: Read): { readonly acts: ReactNode; readonly below: ReactNode } {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const marked = read.submitted_at !== null && read.outcome === "turned_down";
  const list = useQuery({
    ...queryOptions("applications", { query: pageQuery({ q: "", outcome: null, order: DEFAULT_ORDER, page: 1, size: SIZES[0] }, read.id) }),
    enabled: marked,
  });
  if (read.submitted_at === null) return { acts: null, below: null };
  const opened = (list.data as AppPage | undefined)?.opened;
  const row = marked && opened?.id === read.id && opened.outcome === "turned_down" ? opened : null;   // a read from before the mark says nothing
  const of: Mark = row !== null ? markOf(row)
    : { id: read.id, company: read.company, title: read.title, submitted_at: read.submitted_at, outcome: read.outcome, already: marked, since: null, note: null };
  const again = () => void afterAction(client);
  const undo = (r: Pick<AppRow, "id" | "company">) => undoMarks([r], () => {}, again);
  const day = row !== null ? dayWords(row.outcome_since) : null;
  const acts = marked ? (
    <>
      <span data-turned-down=""><Pill tone="stop">{day !== null ? `Turned down ${day}` : "Turned down"}</Pill></span>
      {row !== null ? <Button kind="quiet" size="sm" onClick={() => setOpen(true)} data-change-mark="">Change</Button> : null}
      {row !== null && canUndoMark(row) ? <Button kind="quiet" size="sm" onClick={() => undo(row)} data-undo-mark="">Undo</Button> : null}
    </>
  ) : <Button kind="outlined" onClick={() => setOpen(true)} data-turned-down-go="">Turned down</Button>;
  const below = (
    <>
      {of.note ? <p className="ws-mark-note" data-mark-note="">{of.note}</p> : null}
      {marked && row === null && list.error ? (
        <p className="ws-said" role="alert" data-mark-error="">
          {`Its day and note couldn't be read. ${list.error.message}`}{" "}
          <Button kind="outlined" size="sm" onClick={() => void list.refetch()}>Try again</Button>
        </p>
      ) : null}
      <TurnedDownDialog of={of} open={open} onClose={() => setOpen(false)} wrote={again} undo={undo} />
    </>
  );
  return { acts, below };
}
