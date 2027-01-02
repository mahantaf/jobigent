// Implements docs/architecture.md §6 (Proof, the new interface: Postings; docs/console/postings.md). What a Postings row
// and the toolbar can do (the plan's R2, §4.2 and §17.5): a row's Triage and Tailor, each asking first through the Ask
// with its range; Tailor anyway on a posting with a knockout, through the Ask (issue 931); Restore on a posting the user dropped; Unarchive on an archived one, through the Ask, which quotes the
// triage it queues for a posting the poller found and says Free for the rest; the row's menu, Download the CV on a
// posting with a page (issue 1092), no The posting and no The job page since issue 1091 (the row opens the posting and
// carries Job page as a button), Set its state (the manual state override, the API's refusal in its own words), Archive with its hover, and
// Cancel its pending job, by its kind; Tailor now and Cancel on a tailor queued for the night run (issue 945);
// and the toolbar's Triage selected (N), Archive selected (N) in one request with each refusal's words and no Undo, and
// Triage all N not read, whose question is GET /api/triage-all's over the same filters, asked through paid.ts's
// pileQuestion. A refusal outside a dialog
// toasts its sentence.

import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, inSample, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Icon } from "../../frame/icons";
import { Ask } from "../../kit/Ask";
import { type PileForecast, pileQuestion } from "../../kit/paid";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Menu, type MenuEntry } from "../../kit/Menu";
import { toast } from "../../kit/Toast";
import { LET_CHOOSE, TAILOR_LINE, VERSION_LABEL, VERSIONS, cancelTitle, restoredWhere, tailorBody } from "../tonight/rows";
import { DOWNLOAD_CV, downloadCv } from "./links";
import {
  type PostingFilters, type PostingRow, ARCHIVED, ARCHIVE_HOVER, NIGHT_CANCELLED, TAILOR_NOW, TAILOR_NOW_HOVER, TAILOR_QUEUED, TRIAGE_HOVER, TRIAGE_LINE, TRIAGE_QUEUED, anywayWords, archivedWords, nameOf, notRead, plural,
  queuedWords, saidOf, settled, triageAllLines, unarchiveFree, unarchivedToast,
} from "./model";

const STATES = ["discovered", "triaged", "queued", "tailored", "applied", "rejected", "expired"] as const;

/** A write's refusal, or in sample mode its one line: either way a toast. */
function toastFailure(e: unknown): void {
  toast(saidOf(e, UNREACHABLE));
}

// --------------------------------------------------------------- a row's buttons

export function TriageButton({ row }: { readonly row: PostingRow }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button kind="outlined" paid size="sm" title={TRIAGE_HOVER} onClick={() => setOpen(true)} data-act="triage">Triage</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="triage" values={{ posting_id: row.id }}
           title={`Triage ${row.title ?? "this posting"}${row.company ? ` at ${row.company}` : ""}?`} go="Triage"
           lines={[TRIAGE_LINE]} onDone={() => toast(TRIAGE_QUEUED)} data-k="ask" />
    </>
  );
}

export function TailorButton({ row, now = false }: { readonly row: PostingRow; readonly now?: boolean }) {
  const [open, setOpen] = useState(false);
  const [version, setVersion] = useState<string>(row.variant ?? "");
  const id = useId();
  const versions = (
    <label htmlFor={id} className="ps-version">
      {VERSION_LABEL}{" "}
      <select id={id} className="input" value={version} onChange={(e) => setVersion(e.target.value)}>
        {row.variant ? null : <option value="">{LET_CHOOSE}</option>}
        {VERSIONS.map(([v, words]) => <option key={v} value={v}>{`${v}, ${words}`}</option>)}
      </select>
    </label>
  );
  return (
    <>
      <Button kind={now ? "outlined" : "quiet"} paid size="sm" title={now ? TAILOR_NOW_HOVER : "Skip the triage and build a page"}
              onClick={() => {
        setVersion(row.variant ?? "");
        setOpen(true);
      }} data-act={now ? "tailor-now" : "tailor"}>{now ? TAILOR_NOW : "Tailor"}</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="tailor" body={tailorBody(row, version)}
           title={`Tailor a page${row.company ? ` for ${row.company}` : ""}?`} go="Tailor" lines={[TAILOR_LINE, versions]}
           onDone={() => toast(TAILOR_QUEUED)} data-k="ask" />
    </>
  );
}

/** Tailor anyway (§2.6, Knockouts): a posting whose knockout the tailor found is tailored with the check skipped, asked
 * first through the Ask with the tailor's range (issue 931); a posting triage skipped is tailored past its skip, the
 * same button and question in that case's words (§5, Tailor a rejected posting; issue 1441). */
export function TailorAnywayButton({ row, size = "sm" }: {
  readonly row: Pick<PostingRow, "id" | "company" | "title" | "state" | "triage_verdict" | "archived_at" | "copy_of">;
  readonly size?: "sm" | "md";
}) {
  const words = anywayWords(row);
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  return (
    <>
      <Button kind="outlined" paid size={size} title={words.hover} onClick={() => setOpen(true)} data-act="anyway">Tailor anyway</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="tailor-anyway" values={{ posting_id: row.id }}
           title={`Tailor ${nameOf(row)} anyway?`} go="Tailor anyway" lines={[words.line]}
           onDone={() => {
             toast(words.queued);
             void afterAction(client);
           }} data-k="ask" />
    </>
  );
}

/** Cancel on a tailor queued for the night run (issue 945): the queued job dismissed at once, nothing running and
 * nothing billed, so no question; the posting goes back to its state before the night queued it, Tailor with it. */
export function NightCancelButton({ row }: { readonly row: PostingRow }) {
  const client = useQueryClient();
  const cancel = async () => {
    const job = row.pending_job;
    if (job === null) return;
    try {
      await send("post", "/api/jobs/{job_id}/cancel", { path: { job_id: job.id } });
    } catch (e) {
      toastFailure(e);
      return;
    }
    toast(NIGHT_CANCELLED);
    void afterAction(client);
  };
  return <Button kind="quiet" size="sm" onClick={() => void cancel()} data-act="night-cancel">Cancel</Button>;
}

export function RestoreButton({ row }: { readonly row: PostingRow }) {
  const client = useQueryClient();
  const restore = async () => {
    let reply: unknown;
    try {
      reply = await send("patch", "/api/postings/{posting_id}", { path: { posting_id: row.id }, body: { state: "triaged" } });
    } catch (e) {
      toastFailure(e);
      return;
    }
    toast(`Restored ${row.company ?? "the posting"}. ${restoredWhere(reply)}`);
    void afterAction(client);
  };
  return <Button kind="tonal" size="sm" onClick={restore} data-act="restore">Restore</Button>;
}

export function UnarchiveButton({ row }: { readonly row: PostingRow }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const free = unarchiveFree(row);
  const queues = free === undefined;                // only a read again is paid, and only it wears the paid color (#1129)
  return (
    <>
      <Button kind="tonal" paid={queues} size="sm" title="Bring it back: read again with today's bank, or kept expired"
              onClick={() => setOpen(true)} data-act="unarchive">Unarchive</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="unarchive" values={{ posting_id: row.id }}
           title={`Bring ${row.company ?? "this posting"} back from the archive?`} go="Unarchive" {...(free === undefined ? {} : { free })}
           lines={[queues ? "It comes back and the model reads it again with today's bank." : "It comes back to the list."]}
           onDone={() => {
             toast(unarchivedToast(row));
             void afterAction(client);
           }} data-k="ask" />
    </>
  );
}

// --------------------------------------------------------------- the row's menu

export function RowMenu({ row }: { readonly row: PostingRow }) {
  const client = useQueryClient();
  const [setting, setSetting] = useState(false);
  const [state, setState] = useState<string>(row.state);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selectId = useId();
  const after = () => void afterAction(client);
  const archive = async () => {
    try {
      await send("post", "/api/postings/{posting_id}/archive", { path: { posting_id: row.id } });
    } catch (e) {
      toastFailure(e);
      return;
    }
    toast(ARCHIVED);
    after();
  };
  const save = async () => {
    setError(null);
    try {
      await send("patch", "/api/postings/{posting_id}", { path: { posting_id: row.id }, body: { state: state as never } });
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE && inSample()) {
        setSetting(false);
        toast(SAMPLE_WRITE);
        return;
      }
      setError(saidOf(e, UNREACHABLE));
      return;
    }
    setSetting(false);
    toast(`State set to ${state}.`);
    after();
  };
  const cancel = async () => {
    const job = row.pending_job;
    if (job === null) return;
    setError(null);
    try {
      await send("post", "/api/jobs/{job_id}/cancel", { path: { job_id: job.id } });
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE && inSample()) {
        setCancelling(false);
        toast(SAMPLE_WRITE);
        return;
      }
      setError(saidOf(e, UNREACHABLE));
      return;
    }
    setCancelling(false);
    toast(job.state === "running" ? "Stopping after the current model call." : "Cancelled.");
    after();
  };
  // The posting and The job page left the menu (issue 1091, items 3 and 7): a click on the row opens the posting, and
  // the job page is a button on the row.
  const items: MenuEntry[] = [];
  const page = row.page_application_id;
  if (page !== null) items.push({ key: "download-cv", label: DOWNLOAD_CV, onSelect: () => downloadCv(page) });
  items.push({ key: "state", label: "Set its state", onSelect: () => {
    setError(null);
    setState(row.state);
    setSetting(true);
  } });
  if (!settled(row) && row.archived_at === null) {
    items.push("-", { key: "archive", label: "Archive", title: ARCHIVE_HOVER, onSelect: () => void archive() });
  }
  if (row.pending_job !== null) {
    items.push("-", row.pending_job.stopping
      ? { key: "stopping", label: "Stopping", onSelect: () => {}, disabled: "It stops after the current model call." }
      : { key: "cancel", label: `Cancel the ${row.pending_job.kind_said}`, danger: true, onSelect: () => {
        setError(null);
        setCancelling(true);
      } });
  }
  return (
    <>
      <Menu label={`More actions for ${nameOf(row)}`} icon button={<Icon name="more" />} items={items} data-k="row-menu" />
      <Dialog open={setting} onClose={() => setSetting(false)} title={`Set the state: ${row.company ?? "this posting"}`}
              error={error} onEdit={() => setError(null)} data-k="set-state"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setSetting(false)}>Not now</Button>
                  <Button kind="filled" onClick={save} data-go="">Save</Button>
                </>
              )}>
        <p className="dlg-line">A change by hand, recorded as yours. The API takes Skip and Restore, and says why when it can't.</p>
        <label className="ps-version" htmlFor={selectId}>
          State{" "}
          <select id={selectId} className="input" value={state} onChange={(e) => setState(e.target.value)}>
            {STATES.map((s) => <option key={s} value={s}>{s === "rejected" ? "skipped" : s}</option>)}
          </select>
        </label>
      </Dialog>
      <Dialog open={cancelling} onClose={() => setCancelling(false)}
              title={cancelTitle({ said: row.pending_job?.kind_said ?? "triage" }, row)} error={error} onEdit={() => setError(null)}
              data-k="cancel"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setCancelling(false)}>Keep it running</Button>
                  <Button kind="danger" onClick={cancel} data-go="">Cancel job</Button>
                </>
              )}>
        {row.pending_job?.state === "running"
          ? <p className="dlg-line">The model call already running finishes and is billed.</p> : null}
      </Dialog>
    </>
  );
}

// --------------------------------------------------------------- the toolbar's actions

/** Triage selected (N): the ticked postings no model has read, asked first with the price of each. */
export function TriageSelected({ rows, onDone }: { readonly rows: readonly PostingRow[]; readonly onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const ids = rows.filter(notRead).map((r) => r.id);
  if (!ids.length) return null;
  const n = ids.length;
  return (
    <>
      <Button kind="outlined" paid onClick={() => setOpen(true)} data-act="triage-selected">{`Triage selected (${n})`}</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="triage-all" body={{ posting_ids: ids }}
           title={`Triage ${plural(n, "posting", "postings")}?`} go={n > 1 ? "Triage all" : "Triage"}
           {...(n > 1 ? { many: "each" as const } : {})}
           lines={[`${plural(n, "posting", "postings")} you ticked, none with a triage in line.`,
                   "The free rules run first: a posting they stop costs nothing.",
                   "Each one that reaches the model costs about the price below."]}
           onDone={(reply) => {
             toast(queuedWords(reply));
             onDone();
             void afterAction(client);
           }} data-k="ask" />
    </>
  );
}

/** Archive selected (N): one request for every ticked posting, the toast saying each refusal in its own words. */
export function ArchiveSelected({ rows, onDone }: { readonly rows: readonly PostingRow[]; readonly onDone: () => void }) {
  const client = useQueryClient();
  if (!rows.length) return null;
  const archive = async () => {
    const names = new Map(rows.map((r) => [r.id, r.company ?? r.title ?? "A posting"]));
    try {
      const reply = await send("post", "/api/postings/archive", { body: { ids: rows.map((r) => r.id) } });
      toast(archivedWords(reply.archived.length, reply.refused, names));
    } catch (e) {
      toastFailure(e);
      return;
    }
    onDone();
    void afterAction(client);
  };
  return (
    <Button kind="outlined" title={ARCHIVE_HOVER} onClick={archive} data-act="archive-selected">
      {`Archive selected (${rows.length})`}
    </Button>
  );
}

/** Triage all N not read: N is the list's `triage_all`; its question is GET /api/triage-all's over the same filters,
 * which names exactly those postings. */
export function TriageAll({ n, filters }: { readonly n: number; readonly filters: PostingFilters }) {
  const [question, setQuestion] = useState<PileForecast | null>(null);
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  if (n <= 0) return null;
  const ask = async () => {
    let got: PileForecast;
    try {
      got = await pileQuestion(filters);
    } catch (e) {
      toastFailure(e);
      return;
    }
    if (got.postings === 0) {
      toast("No posting is left to triage.");
      void afterAction(client);
      return;
    }
    setQuestion(got);
    setOpen(true);
  };
  return (
    <>
      <Button kind="filled" paid title="Every posting in this list that no model has read and that has no triage in line"
              onClick={ask} data-act="triage-all">{`Triage all ${n.toLocaleString("en-US")} not read`}</Button>
      {question !== null ? (
        <Ask open={open} onClose={() => setOpen(false)} action="triage-all" body={{ posting_ids: question.posting_ids }}
             title={`Triage ${plural(question.postings, "posting", "postings")}?`}
             go={question.postings > 1 ? "Triage all" : "Triage"} {...(question.postings > 1 ? { many: "each" as const } : {})}
             lines={triageAllLines(question, "the filters show that no model has read")}
             onDone={(reply) => {
               toast(queuedWords(reply));
               void afterAction(client);
             }} data-k="ask" />
      ) : null}
    </>
  );
}
