// Implements docs/architecture.md §6 (Proof, the new interface: Applications, The workspace; docs/console/applications.md).
// A company's no, marked from a row, a row's detail, the ticked rows and the job's own page (issue 2518): the small
// dialog with its day, today unless the user changes it and never before the send, and an optional note; the same over several
// rows, one day for all, each named before it is pressed and each recorded on its own; and Undo, which takes the mark
// back to the outcome before it. Each ticked row is read again before it is marked, so a day recorded elsewhere since the
// list was read stays, and the toast offers Undo only where it puts back what the mark replaced (issue 2562), saying how
// many of several it leaves turned down (issue 2566). A refusal shows above the buttons, or for several rows beside the
// row it refused.

import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { SAMPLE_WRITE, send } from "../../api/client";
import { queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { toast } from "../../kit/Toast";
import { today } from "../tonight/rows";
import { DateField, type Wrote, attempt } from "./Dialogs";
import {
  type AppPage, type AppRow, DEFAULT_ORDER, EMPTY, type Mark, NOTE_LIMIT, NOTE_TOO_LONG, SIZES, TOASTS, beforeSent, dateValue,
  keptWords, markOf, markedWords, nameOf, newlyMarked, noChange, pageQuery, undoRestores,
} from "./model";

const DAY_LABEL = "Turned down on";

function record(id: number, date: string, note?: string) {
  return attempt(() => send("patch", "/api/applications/{application_id}", {
    path: { application_id: id }, body: { outcome: "turned_down", date, ...(note === undefined ? {} : { note }) },
  }) as Promise<AppRow>);
}

/** One application's row as it stands now, null when the API has none by its id. */
async function rowNow(client: QueryClient, id: number): Promise<AppRow | null> {
  const query = pageQuery({ q: "", outcome: null, order: DEFAULT_ORDER, page: 1, size: SIZES[0] }, id);
  const { opened } = await client.fetchQuery({ ...queryOptions("applications", { query }), staleTime: 0, gcTime: 0 }) as AppPage;
  return opened?.id === id ? opened : null;
}

/** The marks taken back, each on its own: each row that went back given to `put`, then `done`, and one toast, the API's
 * own words for one, each refusal beside its company. */
export async function undoMarks(rows: readonly Pick<AppRow, "id" | "company">[], put: Wrote, done: () => void): Promise<void> {
  const refused: string[] = [];
  let last: AppRow | null = null;
  for (const row of rows) {
    const got = await attempt(() => send("post", "/api/applications/{application_id}/outcome/undo",
                                         { path: { application_id: row.id } }) as Promise<AppRow>);
    if (got.ok) {
      last = got.reply;
      put(got.reply);
    } else if (got.sample) {
      toast(SAMPLE_WRITE);
      return;
    } else refused.push(rows.length === 1 ? got.said : `${row.company ?? "No company"}: ${got.said}`);
  }
  const went = rows.length - refused.length;
  if (rows.length === 1) toast(refused[0] ?? last?.said ?? "Undone.");
  else toast([refused.length ? `Undone: ${went} of ${rows.length}.` : `Undone: ${went} applications.`, ...refused].join(" "));
  done();
}

export function TurnedDownDialog({ of, open, onClose, wrote, undo }: {
  readonly of: Mark; readonly open: boolean; readonly onClose: () => void; readonly wrote: Wrote;
  readonly undo: (row: AppRow) => unknown;
}) {
  const [day, setDay] = useState(today());
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setDay(of.since !== null ? dateValue(of.since) : today());
    setNote(of.note ?? "");
    setError(null);
  }, [open]);                                           // its values start over each time it opens
  const sent = dateValue(of.submitted_at);
  const save = async () => {
    const words = note.trim();
    if (!day) return setError(EMPTY.turned);
    if (sent && day < sent) return setError(beforeSent(of.submitted_at));
    if (words.length > NOTE_LIMIT) return setError(NOTE_TOO_LONG);
    const got = await record(of.id, day, words || of.already ? words : undefined);   // an empty note clears the one on record
    if (!got.ok) {
      if (!got.sample) return setError(got.said);
      onClose();
      return toast(SAMPLE_WRITE);
    }
    const { reply } = got;
    onClose();
    wrote(reply);
    if (newlyMarked(of, reply)) {
      toast(markedWords([of], 1), undoRestores(of, reply) ? { undo: true, action: { label: "Undo", run: () => void undo(reply) } } : {});
    } else toast(reply.changed === false ? noChange("turned_down") : TOASTS.outcomeSaved);
  };
  return (
    <Dialog open={open} onClose={onClose} title={`Turned down: ${of.company ?? "this application"}`} error={error}
            onEdit={() => setError(null)} data-k="turned-down"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">{of.already ? "Save" : "Mark turned down"}</Button>
              </>
            )}>
      {of.title ? <p className="dlg-line">{of.title}</p> : null}
      <DateField label={DAY_LABEL} value={day} onChange={setDay} min={sent || undefined} />
      <Field as="textarea" label="Note" rows={2} value={note} onChange={setNote} hint="Optional. What they said, in a line." />
    </Dialog>
  );
}

/** The ticked rows marked, one day for all. Each row's own rules are the API's, so a day before one row's send refuses
 * that row and no other; `done` is given why each refused one was. One turned down since the list was read is left as it
 * is, since marking it again would change its day. */
export function TurnedDownAll({ rows, open, onClose, put, undo, done }: {
  readonly rows: readonly AppRow[]; readonly open: boolean; readonly onClose: () => void; readonly put: Wrote;
  readonly undo: (rows: readonly AppRow[]) => void; readonly done: (why: ReadonlyMap<number, string>) => void;
}) {
  const client = useQueryClient();
  const [day, setDay] = useState(today());
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setDay(today());
    setError(null);
  }, [open]);
  const save = async () => {
    if (!day) return setError(EMPTY.turned);
    const marked: AppRow[] = [];
    const fresh: AppRow[] = [];
    const why = new Map<number, string>();
    let kept = 0;
    for (const listed of rows) {
      const read = await attempt(() => rowNow(client, listed.id));
      if (!read.ok) {
        why.set(listed.id, read.said);                  // what it has now isn't known, so nothing is written over it
        continue;
      }
      const row = read.reply ?? listed;
      if (row.outcome === "turned_down") {
        put(row);
        kept += 1;
        continue;
      }
      const got = await record(row.id, day);
      if (got.ok) {
        put(got.reply);
        marked.push(got.reply);
        if (newlyMarked(markOf(row), got.reply) && undoRestores(row, got.reply)) fresh.push(got.reply);
      } else if (got.sample) {
        onClose();
        return toast(SAMPLE_WRITE);
      } else why.set(row.id, got.said);
    }
    onClose();
    done(why);
    const left = marked.length - fresh.length;          // marked, but not put back by the toast's Undo
    const words = [marked.length ? markedWords(marked, rows.length - kept) : why.size ? "None was marked. Each one says why." : "",
                   fresh.length && left ? `Undo leaves ${left} of them turned down.` : "",
                   kept ? keptWords(kept) : ""].filter(Boolean).join(" ");
    toast(words, fresh.length
      ? { undo: true, action: { label: "Undo", run: () => undo(fresh) } } : {});
  };
  const n = rows.length;
  return (
    <Dialog open={open} onClose={onClose} title={n === 1 ? "Mark 1 application turned down" : `Mark ${n} applications turned down`}
            error={error} onEdit={() => setError(null)} data-k="turned-down-all"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">{`Mark turned down (${n})`}</Button>
              </>
            )}>
      <ul className="ap-lines" data-names="">{rows.map((r) => <li key={r.id}>{nameOf(r)}</li>)}</ul>
      <DateField label={DAY_LABEL} value={day} onChange={setDay} />
    </Dialog>
  );
}
