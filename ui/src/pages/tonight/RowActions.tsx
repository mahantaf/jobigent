// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md). A row's
// controls (the plan's E3, §4.1 and §17.2): its one next-step button, Tailor and Review asking first through the Ask
// with the range (Tailor with the version to start from), Compare the pages and Revise opening that tab of its
// workspace, and Fill the form, with the extension here, opening the form in a new tab and filling it there as the
// extension's Fill this form does, reading Filling until the extension answers, its line toasted (issue 1011); with
// no extension, or no page to open, it opens the Form tab; Skip, then a toast with Restore; and the row menu: The
// review's comments in a dialog on a reviewed page (Comments.tsx, issue 998), See the form, Record as sent, Download
// the CV (issue 1092), Archive (issue 1091, which took The posting and The job page out: a click on the row opens its
// drawer, and Job page is a button on the row), and Cancel
// last on a row with a pending job, with its question (the billed line only for a running job), Keep it running and
// Cancel job, "Stopping" once asked, and its two toasts. A refusal outside a dialog toasts its sentence; inside
// Cancel's question it shows above its buttons.

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useId, useState } from "react";
import { useNavigate } from "react-router";
import { SAMPLE_WRITE, UNREACHABLE, get, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Icon } from "../../frame/icons";
import { Ask } from "../../kit/Ask";
import { Button, type Kind } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Menu, type MenuEntry } from "../../kit/Menu";
import { toast } from "../../kit/Toast";
import { fill, hereOf, mark } from "../../ext/bridge";
import { NO_ANSWER, REFUSED } from "../workspace/fill";
import { CommentsDialog } from "./Comments";
import { type Row, type RowView } from "./model";
import { downloadCv } from "../postings/links";
import { ARCHIVED, ARCHIVE_HOVER, anywayWords, knockoutWords, nameOf } from "../postings/model";
import {
  CANCEL_BILLED, type Cancelable, ENTRY_WORDS, FROM_TONIGHT, LET_CHOOSE, REVIEW_LINE,
  REVIEW_QUEUED, STOPPING_HINT,
  TAILOR_LINE, TAILOR_QUEUED, VERSION_LABEL, VERSIONS, cancelTitle, cancelledWords, menuOf, reviewTitle, stepOf,
  tailorBody, tailorTitle,
} from "./rows";
import { SentOnDialog } from "./SentOn";

export function said(error: unknown): string {
  return error instanceof Error && error.message ? error.message : UNREACHABLE;
}

/** What the page lends its rows: Skip, the jobs the user asked to stop, and moment 5's bookkeeping. */
export interface Rows {
  readonly skip: (row: Row) => Promise<void>;
  /** Jobs the user asked to stop, "Stopping" in their menus until the read says so. */
  readonly asked: ReadonlySet<number>;
  readonly stop: (job: number) => void;
  readonly onGone: (key: string) => void;
  readonly onArrived: (id: number) => void;
}

const NONE: Rows = {
  skip: async () => {}, asked: new Set(), stop: () => {}, onGone: () => {}, onArrived: () => {},
};

export const RowsContext = createContext<Rows>(NONE);

export function useRows(): Rows {
  return useContext(RowsContext);
}

// --------------------------------------------------------------- the next step

/** The row's Fill the form while the extension opens and fills (issue 1011). */
export const ROW_FILLING = "Filling";
/** Its toast once the extension filled it with no line of its own. */
export const ROW_FILLED = "Filled in a new tab. Check every field, then click Submit on the form.";

/** Fill the form from a row with the extension here (issue 1011): the page the workspace's fill opens, read from the
 * application, opened in a new tab and filled there; null when there is no page to open, so the row opens the Form
 * tab. Its toast: the extension's line, or why it didn't fill. */
export async function fillFromRow(application: number): Promise<string | null> {
  const read = await get("/api/applications/{application_id}", { path: { application_id: application } });
  const url = read.form_page?.url ?? null;
  if (url === null) return null;
  const out = await fill(application, url);
  if (out.kind === "no_answer") return NO_ANSWER;
  return out.line ?? (out.ok ? ROW_FILLED : REFUSED);
}

export function NextStep({ row, view, kind }: { readonly row: Row; readonly view: RowView; readonly kind: Kind }) {
  const navigate = useNavigate();
  const step = stepOf(row, view);
  const [asking, setAsking] = useState<"tailor" | "review" | "anyway" | null>(null);
  const [open, setOpen] = useState(false);
  const [version, setVersion] = useState<string>(row.variant ?? "");
  const [filling, setFilling] = useState(false);
  const client = useQueryClient();
  const id = useId();
  if (view.button === null || step === null) return null;
  const click = () => {
    if (step.does === "open" && view.button === "Fill the form" && row.application_id !== null
        && hereOf(mark()).kind === "here") {             // the extension here: open the form and fill it (issue 1011)
      if (filling) return;                                 // one click, one tab
      setFilling(true);
      const to = step.to;
      void fillFromRow(row.application_id).then((line) => {
        if (line === null) navigate(to, FROM_TONIGHT);     // no page to open: Where the form is, in its tab
        else toast(line);
      }, (e: unknown) => toast(said(e))).finally(() => {
        setFilling(false);
        void afterAction(client);
      });
      return;
    }
    if (step.does === "open") {
      navigate(step.to, FROM_TONIGHT);
      return;
    }
    setVersion(row.variant ?? "");
    setAsking(step.does);
    setOpen(true);
  };
  const anyway = anywayWords(row);                       // past a knockout, or past the user's own posting's skip (issue 1678)
  const versions = (
    <label htmlFor={id} className="tn-version">
      {VERSION_LABEL}{" "}
      <select id={id} className="input" value={version} onChange={(e) => setVersion(e.target.value)}>
        {row.variant ? null : <option value="">{LET_CHOOSE}</option>}
        {VERSIONS.map(([v, words]) => <option key={v} value={v}>{`${v}, ${words}`}</option>)}
      </select>
    </label>
  );
  return (
    <>
      <Button kind={kind} paid={step.does !== "open"} size="sm" onClick={click} disabled={filling} data-step=""
              title={step.does === "anyway" ? [anyway.hover, ...knockoutWords(row)].join(": ") : undefined}>
        {filling ? ROW_FILLING : view.button}
      </Button>
      {asking === "tailor" ? (
        <Ask open={open} onClose={() => setOpen(false)} action="tailor" body={tailorBody(row, version)}
             title={tailorTitle(row)} go="Tailor" lines={[TAILOR_LINE, versions]} data-k="ask"
             onDone={() => toast(TAILOR_QUEUED)} />
      ) : null}
      {asking === "anyway" ? (
        <Ask open={open} onClose={() => setOpen(false)} action="tailor-anyway" values={{ posting_id: row.id }}
             title={`Tailor ${nameOf(row)} anyway?`} go="Tailor anyway" lines={[anyway.line, ...knockoutWords(row)]}
             data-k="ask" onDone={() => toast(anyway.queued)} />
      ) : null}
      {asking === "review" ? (
        <Ask open={open} onClose={() => setOpen(false)} action="review" body={{ posting_id: row.id }}
             title={reviewTitle(row)} go="Review" lines={[REVIEW_LINE]} data-k="ask"
             onDone={() => toast(REVIEW_QUEUED)} />
      ) : null}
    </>
  );
}

// --------------------------------------------------------------- Skip

/** A submit still to finish (§17.4, issue 932): Live view opens the row's workspace at its form with the live view's
 * panel open, as the fill bar's Live view does, with no second Submit. */
export const LIVE_OPENS = { from: "/tonight", live: true } as const;

export function LiveViewLink({ row }: { readonly row: Row }) {
  const navigate = useNavigate();
  if (row.application_id === null) return null;
  const to = `/page/${row.application_id}/form`;
  return <Button kind="tonal" size="sm" onClick={() => navigate(to, { state: LIVE_OPENS })} data-live-view="">Live view</Button>;
}

export function SkipButton({ row }: { readonly row: Row }) {
  const { skip } = useRows();
  return <Button kind="quiet" size="sm" onClick={() => skip(row)} data-skip="">Skip</Button>;
}

// --------------------------------------------------------------- the row menu

export function RowMenu({ row }: { readonly row: Row }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { asked, stop } = useRows();
  const [cancelling, setCancelling] = useState<Cancelable | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comments, setComments] = useState<number | null>(null);
  const [recording, setRecording] = useState<number | null>(null);   // Record as sent asks the day (issue 932)
  const archive = async () => {
    try {
      await send("post", "/api/postings/{posting_id}/archive", { path: { posting_id: row.id } });
    } catch (e) {
      toast(said(e));
      return;
    }
    toast(ARCHIVED);
    void afterAction(client);
  };
  const items: MenuEntry[] = [];
  for (const entry of menuOf(row, asked)) {
    switch (entry.key) {
      case "comments":
        items.push({ key: entry.key, label: ENTRY_WORDS.comments, onSelect: () => setComments(entry.application) });
        break;
      case "form":
        items.push({ key: entry.key, label: ENTRY_WORDS.form, onSelect: () => navigate(entry.to, FROM_TONIGHT) });
        break;
      case "record":
        items.push({ key: entry.key, label: ENTRY_WORDS.record, onSelect: () => setRecording(entry.application) });
        break;
      case "download-cv":
        items.push({ key: entry.key, label: ENTRY_WORDS["download-cv"], onSelect: () => downloadCv(entry.application) });
        break;
      case "archive":
        if (items.length) items.push("-");
        items.push({ key: entry.key, label: ENTRY_WORDS.archive, title: ARCHIVE_HOVER, onSelect: () => void archive() });
        break;
      case "cancel":
        if (items.length) items.push("-");
        items.push(entry.job.stopping
          ? { key: "stopping", label: "Stopping", onSelect: () => {}, disabled: STOPPING_HINT }
          : { key: entry.key, label: ENTRY_WORDS.cancel, danger: true, onSelect: () => {
            setError(null);
            setCancelling(entry.job);
            setAsking(true);
          } });
    }
  }
  const cancel = async () => {
    if (cancelling === null) return;
    setError(null);
    try {
      await send("post", "/api/jobs/{job_id}/cancel", { path: { job_id: cancelling.id } });
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE) {        // sample mode: nothing was sent
        setAsking(false);
        toast(e.message);
        return;
      }
      setError(said(e));
      return;
    }
    const job = cancelling;
    stop(job.id);
    setAsking(false);
    toast(cancelledWords(job.running));
    void afterAction(client);
  };
  if (!items.length && !asking) return null;            // nothing for the menu to hold: no empty ⋯
  return (
    <>
      <Menu label="More actions" icon button={<Icon name="more" />} items={items} data-k="row-menu" />
      <CommentsDialog application={comments} row={row} onClose={() => setComments(null)} />
      <SentOnDialog open={recording !== null} onClose={() => setRecording(null)} application={recording} company={row.company} />
      <Dialog open={asking} onClose={() => setAsking(false)}
              title={cancelling ? cancelTitle(cancelling, row) : ""} error={error} onEdit={() => setError(null)}
              data-k="cancel"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setAsking(false)}>Keep it running</Button>
                  <Button kind="danger" onClick={cancel} data-go="">Cancel job</Button>
                </>
              )}>
        {cancelling?.running ? <p className="dlg-line" data-billed="">{CANCEL_BILLED}</p> : null}
      </Dialog>
    </>
  );
}
