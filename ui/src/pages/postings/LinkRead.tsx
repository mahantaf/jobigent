// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Postings and the posting drawer;
// docs/console/tonight.md, docs/console/postings.md) and §5 (A link is saved first; issues 1705 and 1706). A link the user
// added is in the user's queue before anything reads its page. While its page isn't read its row carries `link_read`, and
// Tonight, Postings and the drawer draw it here, alike: "Reading the page" while a read is on its way; else a Failed
// tag with the API's reason, Retry, which reads the page again, and Paste the description, a box for the text with the
// title and the company only where the posting has none. A row with no title goes by its link, never a made-up title.
// The drawer's link control is here too: Add its link on a posting the user pasted, Change its link on any other the user added.
// No model call starts here but the triage an add had already asked for, which the reply tells.

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import type { components } from "../../api/schema";
import { afterAction } from "../../api/queries";
import { ASK_LINE, NEED_NAMES } from "../../add/rules";
import { Button, type Kind } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { Tag } from "../../kit/Marks";
import { toast } from "../../kit/Toast";
import { saidOf } from "./model";
import "./links.css";

export type LinkState = components["schemas"]["LinkRead"];

/** What a saved link's row gives: its own two names, null until the user or its page gives them. */
export interface SavedLink {
  readonly id: number;
  readonly title: string | null;
  readonly company: string | null;
  readonly archived_at: string | null;
  readonly link_read?: LinkState;
}

export const FAILED = "Failed";
export const RETRY = "Retry";
export const RETRY_HOVER = "Read the page again";
export const READ_AGAIN = "Reading the page again.";
export const PASTE = "Paste the description";
export const PASTE_HOVER = "The page's text, pasted by you, in place of the read";
export const NEED_TEXT = "Paste the job description first.";
export const ADD_LINK = "Add its link";
export const CHANGE_LINK = "Change its link";
export const LINK_LINE = "The posting, its page and its applications stay as they are. Fill the form opens the new link.";
export const LINK_SAVED = "Its link is saved.";

/** A link as a row with no title shows it: with no https:// and no last slash. */
export function linkWords(link: string): string {
  return link.replace(/^https?:\/\//i, "").replace(/\/$/, "");
}

/** A row's title: its own, else its link while its page isn't read, else null. */
export function titleOf(row: Pick<SavedLink, "title" | "link_read">): string | null {
  return row.title ?? (row.link_read ? linkWords(row.link_read.link) : null);
}

/** Whether a row has a read that failed with something for the user to do: an archived one is only brought back. */
export function readFailed(row: Pick<SavedLink, "archived_at" | "link_read">): boolean {
  return row.link_read?.state === "failed" && row.archived_at === null;
}

/** The pasted description's body, or the sentence that refuses it before anything is sent. */
export function descriptionBody(row: Pick<SavedLink, "title" | "company">, text: string, title: string, company: string):
    { jd_text: string; title?: string; company_name?: string } | string {
  const [jd, t, c] = [text.trim(), title.trim(), company.trim()];
  if (!jd) return NEED_TEXT;
  if ((row.title === null && !t) || (row.company === null && !c)) return NEED_NAMES;
  return { jd_text: jd, ...(row.title === null ? { title: t } : {}), ...(row.company === null ? { company_name: c } : {}) };
}

/** What a saved description did, from its reply: a hard stop, the triage its add had asked for, or it waits for the user's. */
export function describedWords(reply: { readonly job_id: number | null; readonly blocked: string | null }): string {
  if (reply.blocked) return `Description saved, blocked: ${reply.blocked}`;
  return `Description saved. ${reply.job_id !== null ? "Its triage is queued." : ASK_LINE}`;
}

/** The drawer's link control: Add its link on a posting the user pasted with none, Change its link on any other the user added;
 * null for the poller's, an archived one, and a link whose page isn't read yet. */
export function linkControl(p: Pick<SavedLink, "archived_at" | "link_read"> & { readonly added_by: string; readonly url: string }):
    typeof ADD_LINK | typeof CHANGE_LINK | null {
  if (p.added_by !== "you" || p.archived_at !== null || p.link_read) return null;
  return p.url.startsWith("pasted:") ? ADD_LINK : CHANGE_LINK;
}

/** The read's state on a row or in the drawer; nothing on a posting whose page was read. */
export function LinkReadLine({ row }: { readonly row: Pick<SavedLink, "link_read"> }) {
  const read = row.link_read;
  if (!read) return null;
  return (
    <p className="lr-line" data-link-read={read.state} title={read.said}>
      {read.state === "failed" ? <><span className="lr-failed"><Tag>{FAILED}</Tag></span>{" "}</> : null}
      <span className="lr-said">{read.said}</span>
    </p>
  );
}

/** A failed read's two ways on: Retry, and Paste the description with its dialog; none while the page is being read. */
export function LinkReadActions({ row, kind = "tonal" }: { readonly row: SavedLink; readonly kind?: Kind }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  // The two fields hold as the dialog opened: a refresh under it never takes one away while the user types.
  const [asks, setAsks] = useState({ title: false, company: false });
  if (!open && !readFailed(row)) return null;
  const retry = async () => {
    try {
      await send("post", "/api/postings/{posting_id}/read", { path: { posting_id: row.id } });
      toast(READ_AGAIN);
    } catch (e) {
      toast(saidOf(e, UNREACHABLE));
    }
    void afterAction(client);                           // a refusal too: its row changed since this read
  };
  const save = async () => {
    const body = descriptionBody({ title: asks.title ? null : "", company: asks.company ? null : "" }, text, title, company);
    if (typeof body === "string") {
      setError(body);
      return;
    }
    setError(null);
    try {
      const reply = await send("post", "/api/postings/{posting_id}/description", { path: { posting_id: row.id }, body });
      toast(describedWords(reply));
    } catch (e) {
      if (!(e instanceof Error && e.message === SAMPLE_WRITE)) {
        setError(saidOf(e, UNREACHABLE));               // the box keeps the user's text
        return;
      }
      toast(e.message);
    }
    setOpen(false);
    void afterAction(client);
  };
  return (
    <>
      <Button kind={kind} size="sm" title={RETRY_HOVER} onClick={retry} data-act="retry-read">{RETRY}</Button>
      <Button kind="quiet" size="sm" title={PASTE_HOVER} onClick={() => {
        setText("");
        setTitle("");
        setCompany("");
        setError(null);
        setAsks({ title: row.title === null, company: row.company === null });
        setOpen(true);
      }} data-act="paste-description">{PASTE}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={PASTE} error={error} onEdit={() => setError(null)}
              data-k="paste-description"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setOpen(false)}>Cancel</Button>
                  <Button kind="filled" onClick={save} data-go="">Save the description</Button>
                </>
              )}>
        <div className="lr-form">
          <p className="dlg-line">{titleOf(row)}</p>
          {asks.title ? <Field label="Title" value={title} onChange={setTitle} name="title" /> : null}
          {asks.company ? <Field label="Company" value={company} onChange={setCompany} name="company" /> : null}
          <Field as="textarea" label="Job description" rows={9} value={text} onChange={setText} name="description" />
        </div>
      </Dialog>
    </>
  );
}

/** Add its link, or Change its link, in the drawer beside where the posting came from. */
export function LinkControl({ p }: { readonly p: Parameters<typeof linkControl>[0] & { readonly id: number } }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [url, setUrl] = useState("");
  const words = linkControl(p);
  if (words === null) return null;
  const save = async () => {
    setError(null);
    try {
      await send("put", "/api/postings/{posting_id}/link", { path: { posting_id: p.id }, body: { url: url.trim() } });
      toast(LINK_SAVED);
    } catch (e) {
      if (!(e instanceof Error && e.message === SAMPLE_WRITE)) {
        setError(saidOf(e, UNREACHABLE));
        return;
      }
      toast(e.message);
    }
    setOpen(false);
    void afterAction(client);
  };
  return (
    <>
      <Button kind="quiet" size="sm" onClick={() => {
        setUrl(words === CHANGE_LINK ? p.url : "");
        setError(null);
        setOpen(true);
      }} data-act="set-link">{words}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={words} error={error} onEdit={() => setError(null)} data-k="set-link"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setOpen(false)}>Cancel</Button>
                  <Button kind="filled" onClick={save} data-go="">Save the link</Button>
                </>
              )}>
        <div className="lr-form">
          <p className="dlg-line">{LINK_LINE}</p>
          <Field label="The posting's link" type="url" value={url} onChange={setUrl} name="link" />
        </div>
      </Dialog>
    </>
  );
}
