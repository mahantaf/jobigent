// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). An
// application's detail, in the kit's Drawer (the plan's §4.5, §17.3, §17.6): the job title its heading and the company
// under it, then the user's notes on the posting, the kit's note box (issue 700); Sent, with Change date on a day the user
// recorded by hand, the sent links (the page that was sent, the confirmation page, the form as it was filled) and "It
// wasn't sent after all" until an outcome is recorded; Where it stands, its changes newest first, and once turned down
// its Day and note and Undo (issue 2518); How it went out;
// the notes, each with Edit and Delete, Delete asking first; and on a filled form not sent yet, what the form was
// given, its count line, Submit and Record as sent. Every action redraws its row and this detail in place from the
// reply; the drawer stays open, and what the user is typing stays.

import { useState } from "react";
import { Link } from "react-router";
import { send } from "../../api/client";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Drawer } from "../../kit/Drawer";
import { Pill, Tag } from "../../kit/Marks";
import { PostingNotes, describedBy } from "../../kit/Notes";
import { Table } from "../../kit/Table";
import { toast } from "../../kit/Toast";
import { NOT_ADDED, keepUnsent, useUnsent } from "../../kit/unsent";
import { CallChips, Question, RecordDialog, SentDateDialog, OutcomeDialog, type Wrote, said } from "./Dialogs";
import {
  type AppRow, DELETE_LINE, EMPTY, FILLED_LINE, NO_CALL, NO_CHANGES, NO_FIELDS, NO_TRACE, NOT_SENT, type Note, type SentCall,
  TOASTS, UNSENT_LINE, canUndoMark, canUnsend, confirmationAddress, droppedLines, historyLines, isFilled, markOf, outcomeTone, outcomeWord,
  sentCall, sentLine, traceOf, undatedLine, versionWord, writtenWords,
} from "./model";
import { TurnedDownDialog } from "./TurnedDown";

/** A note-route's write: its row redrawn, its toast, or its refusal toasted. */
async function wrote(go: () => Promise<unknown>, done: string, onRow: Wrote): Promise<boolean> {
  try {
    const row = (await go()) as AppRow;
    onRow(row);
    toast(done);
    return true;
  } catch (e) {
    toast(said(e));
    return false;
  }
}

/** Where an application's note being edited is kept until it is saved (issue 2369). */
const editKey = (noteId: number): string => `application-note:${noteId}`;

function NoteItem({ note, onRow, askDelete }: {
  readonly note: Note; readonly onRow: Wrote; readonly askDelete: (note: Note) => void;
}) {
  const draft = useUnsent(editKey(note.id), note.text, () => setEditing(false));
  const [editing, setEditing] = useState(draft.kept);                     // an edit left unsaved opens again as it was
  const [error, setError] = useState<string | null>(null);
  const save = () => {
    if (!draft.text.trim()) {
      setError(EMPTY.edit);
      return;
    }
    void draft.sendOnce((text) => wrote(
      () => send("patch", "/api/notes/{note_id}", { path: { note_id: note.id }, body: { text } }), TOASTS.noteSaved, onRow));
  };
  if (editing) {
    return (
      <li className="ap-note" data-note={note.id}>
        <label className="vh" htmlFor={`ap-edit-${note.id}`}>Edit note</label>
        <textarea id={`ap-edit-${note.id}`} className="input ap-text" rows={4} value={draft.text}
                  aria-invalid={error ? true : undefined} aria-describedby={describedBy(`ap-edit-${note.id}`, draft.kept, error)}
                  onChange={(event) => { draft.type(event.target.value); setError(null); }} />
        {draft.kept ? <span className="soft nb-unsent" id={`ap-edit-${note.id}-unsent`} data-unsent="">{NOT_ADDED}</span> : null}
        {error ? <span className="ap-error" id={`ap-edit-${note.id}-error`} role="alert">{error}</span> : null}
        <div className="ap-acts">
          <Button kind="filled" size="sm" waiting={draft.sending} onClick={save} data-save="">Save</Button>
          <Button kind="quiet" size="sm" onClick={() => { setEditing(false); draft.drop(); setError(null); }}>
            Cancel
          </Button>
        </div>
      </li>
    );
  }
  return (
    <li className="ap-note" data-note={note.id}>
      <p className="ap-note-text">{note.text}</p>
      <div className="ap-note-foot">
        <span className="soft" data-written="">{writtenWords(note)}</span>
        <Button kind="quiet" size="sm" onClick={() => { draft.drop(); setEditing(true); }} data-edit="">Edit</Button>
        <Button kind="quiet" size="sm" onClick={() => askDelete(note)} data-delete="">Delete</Button>
      </div>
    </li>
  );
}

function Notes({ row, onRow }: { readonly row: AppRow; readonly onRow: Wrote }) {
  const draft = useUnsent(`application-new:${row.id}`);
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Note | null>(null);
  const add = () => {
    if (!draft.text.trim()) {
      setError(EMPTY.note);
      return;
    }
    void draft.sendOnce((text) => wrote(
      () => send("post", "/api/applications/{application_id}/notes", { path: { application_id: row.id }, body: { text } }),
      TOASTS.noteAdded, onRow));
  };
  const remove = async (): Promise<string | null> => {
    if (deleting === null) return null;
    try {
      onRow(await send("post", "/api/notes/{note_id}/delete", { path: { note_id: deleting.id } }) as AppRow);
    } catch (e) {
      return said(e);
    }
    keepUnsent(editKey(deleting.id), null);
    toast(TOASTS.noteDeleted);
    return null;
  };
  const id = `ap-new-${row.id}`;
  return (
    <section className="ap-block" aria-labelledby={`${id}-h`} data-block="notes">
      <h3 id={`${id}-h`}>Notes</h3>
      <label className="vh" htmlFor={id}>New note</label>
      <textarea id={id} className="input ap-text" rows={3} placeholder="Write a note" value={draft.text}
                aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, draft.kept, error)}
                onChange={(event) => { draft.type(event.target.value); setError(null); }} data-new-note="" />
      {draft.kept ? <span className="soft nb-unsent" id={`${id}-unsent`} data-unsent="">{NOT_ADDED}</span> : null}
      {error ? <span className="ap-error" id={`${id}-error`} role="alert">{error}</span> : null}
      <div className="ap-acts">
        <Button kind="outlined" size="sm" waiting={draft.sending} onClick={add} data-add-note="">Add note</Button>
      </div>
      {row.notes.length ? (
        <ul className="ap-notes">
          {row.notes.map((n) => <NoteItem key={n.id} note={n} onRow={onRow} askDelete={setDeleting} />)}
        </ul>
      ) : null}
      <Question open={deleting !== null} onClose={() => setDeleting(null)} title="Delete this note?" lines={[DELETE_LINE]}
                go="Delete" danger run={remove} data-k="delete-note" />
    </section>
  );
}

function HowItWentOut({ row, onRow }: { readonly row: AppRow; readonly onRow: Wrote }) {
  const current = sentCall(row);
  const choose = (call: SentCall | null) => wrote(
    () => send("put", "/api/applications/{application_id}/call", { path: { application_id: row.id }, body: { call } }),
    call === null ? TOASTS.callCleared : TOASTS.callSaved, onRow);
  const dropped = droppedLines(row);
  return (
    <section className="ap-block" aria-labelledby={`ap-call-${row.id}`} data-block="call">
      <h3 id={`ap-call-${row.id}`}>How it went out</h3>
      {row.submitted_at === null ? (
        dropped !== null ? (
          <>
            <p data-dropped="">{dropped.reason}</p>
            {dropped.note ? <p className="ap-quote" data-drop-note="">{dropped.note}</p> : null}
          </>
        ) : <p className="soft" data-not-sent="">{NOT_SENT}</p>
      ) : (
        <>
          {current === null ? <p className="soft" data-no-call="">{NO_CALL}</p> : null}
          <div className="ap-acts">
            <CallChips value={current} onChoose={(c) => choose(c)} />
            {current !== null ? <Button kind="quiet" size="sm" onClick={() => choose(null)} data-clear="">Clear</Button> : null}
          </div>
        </>
      )}
    </section>
  );
}

/** The sent links: the page that was sent, or that it was sent outside Jobigent with none (issue 2516), drawn as the kit's tonal button, as Submit is, opening its workspace's Page
 * tab (issue 999); the confirmation page; the form as it was filled. */
function SentLinks({ row, openConfirmation }: { readonly row: AppRow; readonly openConfirmation: () => void }) {
  const confirmation = row.submit.confirmation_page;
  const stored = confirmationAddress(row);
  return (
    <ul className="ap-links" data-links="">
      <li>
        {row.outside_said ? <span className="soft" data-outside="">{row.outside_said}</span> : (
          <Link className="btn tonal sm" to={`/page/${row.id}/page`} state={{ from: "/applications" }} data-link="page">
            <span className="btn-label">The page that was sent</span>
          </Link>
        )}
      </li>
      {confirmation !== null ? (
        <li><Button kind="quiet" size="sm" onClick={openConfirmation} data-link="confirmation">The confirmation page</Button></li>
      ) : stored !== null ? (
        <li><a href={stored} target="_blank" rel="noopener" data-link="confirmation">The confirmation page</a></li>
      ) : null}
      {row.screenshot_path !== null ? (
        <li><a href={`/api/applications/${row.id}/screenshot`} target="_blank" rel="noopener" data-link="form">
          The form as it was filled</a></li>
      ) : null}
    </ul>
  );
}

function Trace({ row }: { readonly row: AppRow }) {
  const trace = traceOf(row);
  if (trace === null) return <p className="soft" data-no-trace="">{NO_TRACE}</p>;
  return (
    <>
      <p data-count-line="">{trace.line}</p>
      <Table label="What the form was given" empty={NO_FIELDS}
             columns={[{ key: "question", label: "Question" }, { key: "answer", label: "Answer" }, { key: "from", label: "From" }]}
             rows={trace.rows.map((t, i) => ({ key: `${i}`, name: t.question, cells: {
               question: t.question, answer: t.answer ?? <span className="soft">Left for you</span>, from: t.from } }))} />
    </>
  );
}

export interface DetailProps {
  readonly row: AppRow | null;
  readonly open: boolean;
  readonly onClose: () => void;
  readonly onRow: Wrote;
  readonly unsend: (row: AppRow) => Promise<string | null>;
  /** Record's Undo toast: the record undone with no question, its refusal toasted. */
  readonly undo: (row: AppRow) => void;
  /** Turned down taken back: the outcome goes to the change before it (issue 2518). */
  readonly undoMark: (row: AppRow) => unknown;
}

export function Detail({ row, open, onClose, onRow, unsend, undo, undoMark }: DetailProps) {
  const [dialog, setDialog] = useState<"outcome" | "turned" | "date" | "record" | "unsend" | "confirmation" | null>(null);
  if (row === null) return null;
  const version = row.outside_said ? null : versionWord(row.variant);   // no version of the user's went out (issue 2516)
  const filled = isFilled(row);
  const undated = undatedLine(row);
  const history = historyLines(row);
  const close = () => setDialog(null);
  return (
    <>
      <Drawer open={open} onClose={onClose} data-k="application"
              title={row.title ?? "No title"}
              sub={<>{row.company ?? "No company"}{version ? <> <Tag title={`Resume ${version}`}>{version}</Tag></> : null}</>}>
        <div className="ap-detail" data-detail={row.id}>
          {row.posting_id !== null ? (
            <PostingNotes key={row.posting_id} postingId={row.posting_id} notes={row.posting_notes}
                          heading="Notes on the posting" />
          ) : null}
          <section className="ap-block" aria-labelledby={`ap-sent-${row.id}`} data-block="sent">
            <h3 id={`ap-sent-${row.id}`}>Sent</h3>
            <p className="ap-acts">
              <span data-sent-line="">{sentLine(row)}</span>
              {row.submit_mode === "manual" && row.submitted_at !== null ? (
                <Button kind="quiet" size="sm" onClick={() => setDialog("date")} data-change-date="">Change date</Button>
              ) : null}
            </p>
            {row.submitted_at !== null ? <SentLinks row={row} openConfirmation={() => setDialog("confirmation")} /> : null}
            {canUnsend(row) ? (
              <p><Button kind="quiet" size="sm" onClick={() => setDialog("unsend")} data-unsend="">It wasn't sent after all</Button></p>
            ) : null}
          </section>
          {filled ? (
            <section className="ap-block" aria-labelledby={`ap-filled-${row.id}`} data-block="filled">
              <h3 id={`ap-filled-${row.id}`}>Filled but not submitted</h3>
              <p>{FILLED_LINE}</p>
              <div className="ap-acts">
                <Link className="btn tonal sm" to={`/page/${row.id}/form`} state={{ from: "/applications" }} data-submit="">
                  <span className="btn-label">Submit</span>
                </Link>
                <Button kind="outlined" size="sm" onClick={() => setDialog("record")} data-record="">Record as sent</Button>
                {row.screenshot_path !== null ? (
                  <a href={`/api/applications/${row.id}/screenshot`} target="_blank" rel="noopener" data-screenshot="">
                    See the form as it was filled</a>
                ) : null}
              </div>
              <Trace row={row} />
            </section>
          ) : null}
          {row.submitted_at !== null ? (
            <section className="ap-block" aria-labelledby={`ap-stands-${row.id}`} data-block="stands">
              <h3 id={`ap-stands-${row.id}`}>Where it stands</h3>
              <div className="ap-acts">
                <Pill tone={outcomeTone(row.outcome)}>{outcomeWord(row.outcome)}</Pill>
                <Button kind="outlined" size="sm" onClick={() => setDialog("outcome")} data-change-outcome="">
                  Change the outcome
                </Button>
                {row.outcome === "turned_down" ? (
                  <Button kind="quiet" size="sm" onClick={() => setDialog("turned")} data-change-mark="">Day and note</Button>
                ) : null}
                {canUndoMark(row) ? (
                  <Button kind="quiet" size="sm" onClick={() => undoMark(row)} data-undo-mark="">Undo</Button>
                ) : null}
              </div>
              {undated !== null ? <p data-undated="">{undated}</p> : null}
              {history.length ? (
                <ul className="ap-lines" data-history="">{history.map((h, i) => <li key={i}>{h}</li>)}</ul>
              ) : undated === null ? <p className="soft" data-no-changes="">{NO_CHANGES}</p> : null}
            </section>
          ) : null}
          <HowItWentOut row={row} onRow={onRow} />
          <Notes key={row.id} row={row} onRow={onRow} />
          {!filled && row.fill !== null ? (
            <details className="fold" data-fold="trace">
              <summary>What the form was given</summary>
              <div className="fold-body"><Trace row={row} /></div>
            </details>
          ) : null}
        </div>
      </Drawer>
      <OutcomeDialog row={row} open={dialog === "outcome"} onClose={close} wrote={onRow} undo={undoMark} />
      <TurnedDownDialog of={markOf(row)} open={dialog === "turned"} onClose={close} wrote={onRow} undo={undoMark} />
      <SentDateDialog row={row} open={dialog === "date"} onClose={close} wrote={onRow} />
      <RecordDialog row={row} open={dialog === "record"} onClose={close} wrote={onRow} unsend={undo} />
      <Question open={dialog === "unsend"} onClose={close} title={`${row.company ?? "This application"} wasn't sent?`}
                lines={[UNSENT_LINE]} go="It wasn't sent" run={() => unsend(row)} data-k="unsend" />
      <Dialog open={dialog === "confirmation"} onClose={close} title="The confirmation page" width="wide" data-k="confirmation"
              footer={<Button kind="outlined" onClick={close}>Close</Button>}>
        {row.submit.confirmation_page?.url ? <p className="dlg-line soft">{row.submit.confirmation_page.url}</p> : null}
        <div className="ap-quote" data-confirmation="">
          {(row.submit.confirmation_page?.lines ?? []).map((line, i) => <p key={i}>{line}</p>)}
        </div>
      </Dialog>
    </>
  );
}
