// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, Notes on a posting;
// issue 700). The user's notes on a posting, wherever a posting expands: NoteMark, the small note icon beside a posting's title
// in every postings table, muted and the text's own size, never a tag or a pill, its hover and accessible name "Has a
// note" with the first line of the newest note when the row carries it; and PostingNotes, the note box under the
// title: the user's notes newest first, each with when the user wrote it, Add note, Edit and Delete. An empty note is never sent.
// Delete hides the note at once with an Undo toast for its 7 s; the DELETE is sent when the toast's life ends, or at
// once when the box goes (the drawer closes, the page changes) or the tab is closed or reloaded (issue 1462), so Undo
// brings back the same note with its own time.
// A new note and an edit keep their unsaved text in this browser until added, saved, cancelled or cleared, shown again
// with "Not added yet.", and each is sent once however often its button is clicked (unsent.ts, issue 2369).
// Each write's reply, the posting's notes, redraws the box in place, and every list is asked again so its icon follows.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { send } from "../api/client";
import { afterAction } from "../api/queries";
import type { components } from "../api/schema";
import { Button } from "./Button";
import { LIFE, clearToasts, toast } from "./Toast";
import "./kit.css";
import { localTime } from "./time";
import { NOT_ADDED, keepUnsent, useUnsent } from "./unsent";

type PostingNote = components["schemas"]["PostingNote"];

/** A note as the box draws it: a posting's own, or one an application lists as written on its posting. */
export type BoxNote = PostingNote & { readonly written_on?: "application" | "posting" };

export const NOTE_WORDS = {
  has: "Has a note",
  empty: "Write a note first.",
  emptyEdit: "A note needs some text.",
  added: "Note added.",
  saved: "Note saved.",
  deleted: "Note deleted.",
  back: "The note is back.",
  none: "No notes yet.",
} as const;

/** A note's first line, trimmed; null when it has none. */
export function firstLine(text: string | null | undefined): string | null {
  const line = (text ?? "").trim().split("\n")[0]?.trim() ?? "";
  return line ? line : null;
}

/** The icon's hover and accessible name: "Has a note", with the newest note's first line when it is known. */
export function noteMarkLabel(first: string | null | undefined): string {
  const line = firstLine(first);
  return line ? `${NOTE_WORDS.has}: ${line}` : NOTE_WORDS.has;
}

function at(stamp: string, timeZone?: string): string {
  return localTime(stamp, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }, timeZone) ?? stamp;
}

/** "Written Nov 27, 6:20 PM", and " · edited ..." once edited. */
export function writtenOn(note: Pick<PostingNote, "created_at" | "edited_at">, timeZone?: string): string {
  return `Written ${at(note.created_at, timeZone)}${note.edited_at ? ` · edited ${at(note.edited_at, timeZone)}` : ""}`;
}

/** The note icon beside a posting's title: muted, the text's own size, its words on hover and to a screen reader. */
export function NoteMark({ first }: { readonly first?: string | null | undefined }) {
  const label = noteMarkLabel(first);
  return (
    <span className="note-mark" role="img" aria-label={label} title={label} data-note-mark="">
      <svg viewBox="0 0 16 16" width="1em" height="1em" aria-hidden="true" focusable="false">
        <path d="M3.5 2.5h6l3 3v8h-9z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
        <path d="M5.5 7.5h5M5.5 10h3.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
      </svg>
    </span>
  );
}

type Reply = { readonly notes: PostingNote[] };

/** The lines under a note box that describe it: Not added yet, and what is wrong. */
export function describedBy(id: string, kept: boolean, error: string | null): string | undefined {
  return [kept ? `${id}-unsent` : "", error ? `${id}-error` : ""].filter(Boolean).join(" ") || undefined;
}

/** A refusal's own sentence, or the error's. */
function said(e: unknown): string {
  return e instanceof Error && e.message ? e.message : "That didn't go through.";
}

/** Where a posting's note being edited is kept. */
const editKey = (noteId: number): string => `posting-note:${noteId}`;

function NoteItem({ note, postingId, onReply, onDelete }: {
  readonly note: BoxNote; readonly postingId: number; readonly onReply: (r: Reply) => void;
  readonly onDelete: (note: BoxNote) => void;
}) {
  const draft = useUnsent(editKey(note.id), note.text, () => setEditing(false));
  const [editing, setEditing] = useState(draft.kept);                     // an edit left unsaved opens again as it was
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const save = () => {
    if (!draft.text.trim()) {
      setError(NOTE_WORDS.emptyEdit);
      return;
    }
    void draft.sendOnce(async (text) => {
      try {
        onReply(await send("put", "/api/postings/{posting_id}/notes/{note_id}",
                           { path: { posting_id: postingId, note_id: note.id }, body: { text } }));
      } catch (e) {
        toast(said(e));
        return false;
      }
      toast(NOTE_WORDS.saved);
      return true;
    });
  };
  if (editing) {
    return (
      <li className="nb-note" data-pnote={note.id}>
        <label className="vh" htmlFor={id}>Edit note</label>
        <textarea id={id} className="input nb-text" rows={4} value={draft.text}
                  aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, draft.kept, error)}
                  onChange={(event) => { draft.type(event.target.value); setError(null); }} data-pnote-text="" />
        {draft.kept ? <span className="soft nb-unsent" id={`${id}-unsent`} data-unsent="">{NOT_ADDED}</span> : null}
        {error ? <span className="nb-error" id={`${id}-error`} role="alert">{error}</span> : null}
        <div className="nb-acts">
          <Button kind="filled" size="sm" waiting={draft.sending} onClick={save} data-pnote-save="">Save</Button>
          <Button kind="quiet" size="sm" onClick={() => { setEditing(false); draft.drop(); setError(null); }}
                  data-pnote-cancel="">Cancel</Button>
        </div>
      </li>
    );
  }
  return (
    <li className="nb-note" data-pnote={note.id}>
      <p className="nb-note-text">{note.text}</p>
      <div className="nb-note-foot">
        <span className="soft" data-pnote-written="">{writtenOn(note)}</span>
        <Button kind="quiet" size="sm" onClick={() => { draft.drop(); setEditing(true); }} data-pnote-edit="">Edit</Button>
        <Button kind="quiet" size="sm" onClick={() => onDelete(note)} data-pnote-delete="">Delete</Button>
      </div>
    </li>
  );
}

export interface PostingNotesProps {
  readonly postingId: number;
  /** The posting's notes as the read gave them, newest first. */
  readonly notes: readonly BoxNote[];
  /** Its heading: "Notes", or "Notes on the posting" beside an application's own. */
  readonly heading?: string;
}

/** The note box under a posting's title: another posting's is another box, with its own text. */
export function PostingNotes(props: PostingNotesProps) {
  return <NoteBox key={props.postingId} {...props} />;
}

function NoteBox({ postingId, notes, heading = "Notes" }: PostingNotesProps) {
  const client = useQueryClient();
  const id = useId();
  const draft = useUnsent(`posting-new:${postingId}`);
  const [error, setError] = useState<string | null>(null);
  const [seen, setSeen] = useState(notes);
  const [local, setLocal] = useState<readonly BoxNote[] | null>(null);   // a write's reply, until the next read
  const [hidden, setHidden] = useState<ReadonlySet<number>>(new Set());   // deleted, its Undo still open
  const pending = useRef(new Map<number, number>());                       // a note's id to its DELETE's timer
  if (notes !== seen) {
    setSeen(notes);
    setLocal(null);
  }

  const onReply = (reply: Reply) => {
    setLocal(reply.notes);
    void afterAction(client);
  };

  const commit = (noteId: number, keepalive = false) => {
    pending.current.delete(noteId);
    send("delete", "/api/postings/{posting_id}/notes/{note_id}",
         { path: { posting_id: postingId, note_id: noteId }, keepalive })
      .then((reply) => {
        keepUnsent(editKey(noteId), null);
        onReply(reply);
        setHidden((was) => without(was, noteId));
      })
      .catch((e: unknown) => {
        setHidden((was) => without(was, noteId));
        toast(said(e));
      });
  };
  const commitRef = useRef(commit);
  commitRef.current = commit;

  // The box going (the drawer closed, the page changed) sends what its Undo still held; so does the tab closed or
  // reloaded, where the box never unmounts, its request kept alive past the page.
  useEffect(() => {
    const flush = (keepalive: boolean) => {
      for (const [noteId, timer] of [...pending.current]) {
        window.clearTimeout(timer);
        commitRef.current(noteId, keepalive);
      }
    };
    const onPageHide = () => {
      if (pending.current.size === 0) return;
      flush(true);
      clearToasts();                                     // a page kept for Back would still offer an Undo that is over
    };
    window.addEventListener("pagehide", onPageHide);
    return () => {
      window.removeEventListener("pagehide", onPageHide);
      flush(false);
    };
  }, []);

  const onDelete = (note: BoxNote) => {
    setHidden((was) => new Set(was).add(note.id));
    pending.current.set(note.id, window.setTimeout(() => commitRef.current(note.id), LIFE.undo));
    toast(NOTE_WORDS.deleted, { undo: true, action: { label: "Undo", run: () => {
      const timer = pending.current.get(note.id);
      if (timer === undefined) return;
      window.clearTimeout(timer);
      pending.current.delete(note.id);
      setHidden((was) => without(was, note.id));
      toast(NOTE_WORDS.back);
    } } });
  };

  const add = () => {
    if (!draft.text.trim()) {
      setError(NOTE_WORDS.empty);
      return;
    }
    void draft.sendOnce(async (text) => {
      try {
        onReply(await send("post", "/api/postings/{posting_id}/notes", { path: { posting_id: postingId }, body: { text } }));
      } catch (e) {
        toast(said(e));
        return false;
      }
      toast(NOTE_WORDS.added);
      return true;
    });
  };

  const shown = (local ?? notes).filter((n) => !hidden.has(n.id));
  return (
    <section className="nb" aria-labelledby={`${id}-h`} data-posting-notes={postingId}>
      <h3 id={`${id}-h`} className="nb-h">{heading}</h3>
      {shown.length ? (
        <ul className="nb-notes">
          {shown.map((n) => <NoteItem key={n.id} note={n} postingId={postingId} onReply={onReply}
                                          onDelete={onDelete} />)}
        </ul>
      ) : <p className="soft nb-none" data-pnote-none="">{NOTE_WORDS.none}</p>}
      <label className="vh" htmlFor={id}>New note</label>
      <textarea id={id} className="input nb-text" rows={2} placeholder="Write a note" value={draft.text}
                aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, draft.kept, error)}
                onChange={(event) => { draft.type(event.target.value); setError(null); }} data-pnote-new="" />
      {draft.kept ? <span className="soft nb-unsent" id={`${id}-unsent`} data-unsent="">{NOT_ADDED}</span> : null}
      {error ? <span className="nb-error" id={`${id}-error`} role="alert">{error}</span> : null}
      <div className="nb-acts">
        <Button kind="outlined" size="sm" waiting={draft.sending} onClick={add} data-pnote-add="">Add note</Button>
      </div>
    </section>
  );
}

function without(set: ReadonlySet<number>, id: number): ReadonlySet<number> {
  if (!set.has(id)) return set;
  const next = new Set(set);
  next.delete(id);
  return next;
}
