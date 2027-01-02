// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form, Where the form is;
// docs/console/workspace.md) and §2.7 (Fill this form: a fill the console starts). The Form tab's form line (the plan's
// §4.3 and §17.3), as the classic console's Apply has it. With the extension here: the page Fill the form opens (the
// read's `form_page`), linked, and "Use a different link" folded, which keeps any web link as the application's form
// (PUT /api/applications/{id}/form-link, issue 452) or says the route's refusal, "That is not a web link."; with no
// page to open, why, and the box open; a page off Ashby and Greenhouse that the user didn't choose is searched for its
// Greenhouse form first, and a form found replaces it. Without the extension: the search for the Greenhouse form,
// "Looking for its Greenhouse form…", its line, the box (a pasted link that leads to a Greenhouse form is stored, POST
// /api/postings/{id}/application-link), and "Fill and watch here" disabled until a form is found, then the server's
// fill through the Ask (issue 474). After sending it shows the link with no controls.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { useExtension } from "../../ext/bridge";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Fold } from "../../kit/Fold";
import { toast } from "../../kit/Toast";
import { useFillBar } from "./FillBar";
import { BY_HAND_LINE, WATCH_HERE } from "./fill";
import type { Read } from "./model";

export const WHERE = "Where the form is";
export const LOOKING_LINE = "Looking for its Greenhouse form…";
export const NO_PAGE_LINK = "This posting has no link to open. Paste its application link, or send it yourself and record it.";
export const NO_FORM_FOUND = "No Greenhouse form found for this posting. Paste its application link, or send it yourself and record it.";
export const OTHER_LINK = "Use a different link";
export const LINK_LABEL = "Application link";
export const KEPT = "Kept. Fill the form opens this link.";
export const NO_LINK_KEPT = "No link to the form was kept.";

/** POST /api/postings/{id}/application-link's reply (api.link_view): a Greenhouse form found, or the line saying none. */
export interface LinkView {
  readonly found: boolean;
  readonly url: string | null;
  readonly source: string | null;
  readonly form: string | null;
  readonly line: string | null;
}

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

/** Whether the form line searches for the posting's Greenhouse form: with the extension, only for a page off Ashby and
 * Greenhouse the user didn't choose themselves; without it, whenever the page isn't a Greenhouse form, since the server's fill
 * reads only Greenhouse. A read with no page at all (`form_page` null) has nothing to search from. */
export function searches(read: Pick<Read, "form_page" | "form" | "submitted_at">, extension: boolean): boolean {
  const page = read.form_page;
  if (read.submitted_at !== null || read.form.sent || read.form.gone || page === null) return false;
  return extension ? page.site === "other" && read.form.link === null : page.site !== "greenhouse";
}

function Search({ link, looking, error }: { readonly link: LinkView | null; readonly looking: boolean; readonly error: string | null }) {
  if (looking) return <p className="soft" role="status" data-looking="">{LOOKING_LINE}</p>;
  if (link?.found && link.url) return <p data-found=""><a href={link.url} target="_blank" rel="noopener">{link.form ?? link.url}</a></p>;
  return <p data-form-found-line="">{error ?? link?.line ?? NO_FORM_FOUND}</p>;
}

export function FormLine({ read }: { readonly read: Read }) {
  const client = useQueryClient();
  const extension = useExtension();
  const fill = useFillBar();
  const withExtension = extension.kind !== "none";
  const sent = read.submitted_at !== null || read.form.sent;
  const [search, setSearch] = useState<{ for: number; link: LinkView | null; looking: boolean; error: string | null } | null>(null);
  const [typed, setTyped] = useState("");
  const [boxError, setBoxError] = useState<string | null>(null);
  const [using, setUsing] = useState(false);
  const asked = useRef<number | null>(null);
  const searching = searches(read, withExtension);

  useEffect(() => {                                       // once an application: a refresh never asks again
    if (!searching || asked.current === read.id) return;
    asked.current = read.id;
    const id = read.id;
    setSearch({ for: id, link: null, looking: true, error: null });
    send("post", "/api/postings/{posting_id}/application-link", { path: { posting_id: read.posting_id }, body: {} })
      .then((link) => setSearch({ for: id, link: link as LinkView, looking: false, error: null }))
      .catch((e: unknown) => setSearch({ for: id, link: null, looking: false, error: said(e) }));
  }, [searching, read.id, read.posting_id]);
  const mine = search !== null && search.for === read.id ? search : null;
  const found = mine?.link?.found && mine.link.url ? mine.link.url : null;

  const page = read.form_page?.url ?? null;
  if (sent) {
    const kept = read.form.link?.url ?? page;
    return (
      <section className="ws-block ws-where" aria-labelledby="ws-where" data-where="sent">
        <h2 id="ws-where" className="h-block">{WHERE}</h2>
        {kept ? <p data-form-link="">Form: <a href={kept} target="_blank" rel="noopener">{kept}</a></p>
          : <p className="soft" data-form-link="">{NO_LINK_KEPT}</p>}
      </section>
    );
  }

  const use = async () => {
    setUsing(true);
    setBoxError(null);
    try {
      if (withExtension) {
        await send("put", "/api/applications/{application_id}/form-link", { path: { application_id: read.id }, body: { url: typed } });
        toast(KEPT);
      } else {
        const link = await send("post", "/api/postings/{posting_id}/application-link",
                                { path: { posting_id: read.posting_id }, body: { url: typed } }) as LinkView;
        setSearch({ for: read.id, link, looking: false, error: null });
      }
      void afterAction(client);
    } catch (e) {
      setBoxError(said(e) === SAMPLE_WRITE ? SAMPLE_WRITE : said(e));
    } finally {
      setUsing(false);
    }
  };
  const box = (
    <div className="ws-link-box" data-link-box="">
      <Field type="url" label={LINK_LABEL} value={typed} onChange={setTyped} error={boxError}
             placeholder="https://job-boards.greenhouse.io/..." />
      <div className="ws-row">
        <Button kind="outlined" size="sm" onClick={use} disabled={using || !typed.trim()} data-use-link="">Use this link</Button>
      </div>
    </div>
  );

  if (withExtension) {
    const url = read.form.link !== null ? page : found ?? page;   // a link the user kept outranks a form the search found
    return (
      <section className="ws-block ws-where" aria-labelledby="ws-where" data-where="extension">
        <h2 id="ws-where" className="h-block">{WHERE}</h2>
        {mine?.looking ? <p className="soft" role="status" data-looking="">{LOOKING_LINE}</p> : null}
        {url ? <p data-form-link="">Form: <a href={url} target="_blank" rel="noopener">{url}</a></p>
          : mine?.looking ? null : <p data-form-link="">{NO_PAGE_LINK}</p>}
        <div className="ws-row">
          <Button kind="filled" size="sm" onClick={() => fill?.start(url)} disabled={!url || fill?.opening}
                  data-fill-form="">{fill?.opening ? "Filling" : "Fill the form"}</Button>
        </div>
        {url ? <div data-other-link=""><Fold summary={OTHER_LINK}>{box}</Fold></div> : box}
      </section>
    );
  }
  const ready = found !== null || (read.form_page?.site === "greenhouse" && page !== null);
  return (
    <section className="ws-block ws-where" aria-labelledby="ws-where" data-where="server">
      <h2 id="ws-where" className="h-block">{WHERE}</h2>
      {mine !== null ? <Search link={mine.link} looking={mine.looking} error={mine.error} />
        : ready && page ? <p data-found=""><a href={page} target="_blank" rel="noopener">{page}</a></p>
          : <p data-form-found-line="">{NO_FORM_FOUND}</p>}
      {read.by_hand_priority !== undefined ? <p className="soft" data-by-hand="">{BY_HAND_LINE}</p> : (   // never the server's fill (#932)
        <div className="ws-row">
          <Button kind="filled" size="sm" onClick={() => fill?.ask("fill")} disabled={!ready} data-fill-form="">{WATCH_HERE}</Button>
        </div>
      )}
      {ready ? <div data-other-link=""><Fold summary={OTHER_LINK}>{box}</Fold></div> : box}
    </section>
  );
}
