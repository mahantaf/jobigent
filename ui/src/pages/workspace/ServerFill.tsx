// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The fill bar, The live view;
// docs/console/workspace.md) and §2.7 (the server's fill; Submit). The server's path (issue 474; the plan's §4.3,
// §4.11 and §17.4): the server's fill, asked through the Ask with its price ("Fill and watch here" with no extension);
// Submit's question on a form the server filled, with the fill's price, since Submit fills it again, and what is left
// for the user: on a machine with no screen the live view's exact text and Open the live view, which opens the panel; with
// a screen the window on the user's Mac, POST .../submit, "Opening the form on your Mac."; and with the extension here "Open
// the filled form", which posts `start` through the bridge and asks no price, since no model is called there (an
// extension of another version is only asked to update). Once a submit ends on its confirmation, the confirmation's
// picture, and Record as sent while the read doesn't say sent yet.

import { DateField } from "../applications/Dialogs";
import { EMPTY } from "../applications/model";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, inSample, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { start as startInBrowser, useExtension } from "../../ext/bridge";
import { Ask, Estimate } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { quoteOf, todayWords } from "../../kit/paid";
import { toast } from "../../kit/Toast";
import { RECORDED, today } from "../tonight/rows";
import { useFillBar } from "./FillBar";
import {
  BROWSER_ASK, BROWSER_TOAST, FILL_GO, FILL_LINES, LEFT_FOR_YOU, LIVE_ASK, NOTHING_LEFT, NO_EXTENSION_ANSWER, OPEN_FORM,
  OPEN_LIVE, SAMPLE_PICTURE, SUBMITTED_SENT, SUBMIT_TOAST, UPDATE_EXTENSION, WINDOW_ASK, confirmationAddress, fillTitle,
  submitTitle, submittedTitle,
} from "./live";
import { LiveView } from "./LiveView";
import { OPEN_FILLED } from "./fill";
import type { Read } from "./model";

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

function Left({ left }: { readonly left: readonly string[] }) {
  if (!left.length) return <p className="dlg-line" data-left="">{NOTHING_LEFT}</p>;
  return (
    <div data-left="">
      <p className="dlg-line"><b>{LEFT_FOR_YOU}</b></p>
      <ul className="ws-left">{left.map((l) => <li key={l}>{l}</li>)}</ul>
    </div>
  );
}

/** Submit's question: its path read when it opens, from the extension's mark and whether the server has a screen. */
function SubmitAsk({ read, open, onClose, onLive }: {
  readonly read: Read; readonly open: boolean; readonly onClose: () => void; readonly onLive: () => void;
}) {
  const client = useQueryClient();
  const here = useExtension();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const path = here.kind === "other" ? "update" : here.kind === "here" ? "browser" : read.submit.screen ? "window" : "live";
  const priced = path === "window" || path === "live";     // Submit fills it again: a model call for a field it can't map
  const estimates = useQuery({ ...queryOptions("estimates"), enabled: open && priced });
  const activity = useQuery({ ...queryOptions("activity"), enabled: open && priced });
  const close = () => {
    setError(null);
    onClose();
  };
  const go = async () => {
    setError(null);
    if (path === "live") {                                 // the panel sends Submit with its own size
      close();
      onLive();
      return;
    }
    setBusy(true);
    try {
      if (path === "browser") {
        const out = await startInBrowser(read.id);
        if (out.kind === "no_answer") throw new Error(NO_EXTENSION_ANSWER);
        if (!out.ok) throw new Error(out.line ?? NO_EXTENSION_ANSWER);
        toast(BROWSER_TOAST);
      } else {
        await send("post", "/api/applications/{application_id}/submit", { path: { application_id: read.id }, body: {} });
        toast(SUBMIT_TOAST);
      }
      close();
      void afterAction(client);
    } catch (e) {
      if (said(e) === SAMPLE_WRITE && inSample()) {
        close();
        toast(SAMPLE_WRITE);
        return;
      }
      setError(said(e));
    } finally {
      setBusy(false);
    }
  };
  const title = submitTitle(read.company);
  if (path === "update") {
    return (
      <Dialog open={open} onClose={close} title={title} data-k="submit"
              footer={<Button kind="filled" onClick={close}>Close</Button>}>
        <p className="dlg-line" data-submit-ask="">{UPDATE_EXTENSION}</p>
      </Dialog>
    );
  }
  const goWords = path === "live" ? OPEN_LIVE : path === "browser" ? OPEN_FILLED : OPEN_FORM;
  const words = path === "live" ? LIVE_ASK : path === "browser" ? BROWSER_ASK : WINDOW_ASK;
  return (
    <Dialog open={open} onClose={close} title={title} error={error} onEdit={() => setError(null)} data-k="submit"
            footer={(
              <>
                <Button kind="quiet" onClick={close}>Not now</Button>
                <Button kind="filled" waiting={busy} onClick={go} data-go="">{goWords}</Button>
              </>
            )}>
      <p className="dlg-line" data-submit-ask="">{words}</p>
      <Left left={read.submit.left} />
      {priced ? (
        <Estimate quote={estimates.data === undefined && estimates.error
                    ? { figure: "", line: estimates.error.message, quoted: null } : quoteOf(estimates.data?.fill_application)}
                  today={todayWords(activity.data?.budget)} />
      ) : null}
    </Dialog>
  );
}

/** The confirmation the submit ended on: its picture, and Record as sent while the read doesn't say sent. */
function Confirmed({ read, open, onClose }: { readonly read: Read; readonly open: boolean; readonly onClose: () => void }) {
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [day, setDay] = useState(today());               // Sent on, today by default (issue 932)
  const sent = read.submitted_at !== null;
  const record = async () => {
    if (!day) {
      setError(EMPTY.sent);
      return;
    }
    try {
      await send("post", "/api/applications/{application_id}/sent", { path: { application_id: read.id }, body: { date: day } });
    } catch (e) {
      setError(said(e));
      return;
    }
    toast(RECORDED);
    onClose();
    void afterAction(client);
  };
  return (
    <Dialog open={open} onClose={onClose} title={submittedTitle(read.company)} width="wide"
            error={error} data-k="confirmed"
            footer={sent ? <Button kind="filled" onClick={onClose}>Close</Button> : (
              <>
                <Button kind="quiet" onClick={onClose}>Close</Button>
                <Button kind="filled" onClick={record} data-record="">Record as sent</Button>
              </>
            )}>
      {inSample() ? <p className="dlg-line">{SAMPLE_PICTURE}</p>
        : <img className="ws-confirmation" src={confirmationAddress(read.id)} alt="The confirmation page" data-confirmation="" />}
      {sent ? <p className="dlg-line" data-confirmed-sent="">{SUBMITTED_SENT}</p>
        : <DateField label="Sent on" value={day} onChange={(v) => { setError(null); setDay(v); }} />}
    </Dialog>
  );
}

/** The server path's dialogs and the live view, for the workspace's read; opened through the fill bar's context. */
export function FillDialogs() {
  const fill = useFillBar();
  const read = fill?.read;
  if (fill === null || read === undefined) return null;
  return (
    <>
      <Ask open={fill.dialog === "fill"} onClose={fill.closeDialog} action="fill" values={{ application_id: read.id }}
           title={fillTitle(read)} go={FILL_GO} lines={FILL_LINES} data-k="server-fill" />
      <SubmitAsk read={read} open={fill.dialog === "submit"} onClose={fill.closeDialog} onLive={() => fill.openLive(true)} />
      <Confirmed read={read} open={fill.dialog === "confirmed"} onClose={fill.closeDialog} />
      {fill.live !== null ? (
        <LiveView key={fill.live.n} read={read} open={fill.live.open} start={fill.live.start} onClose={fill.closeLive}
                  onConfirmed={() => fill.ask("confirmed")} />
      ) : null}
    </>
  );
}
