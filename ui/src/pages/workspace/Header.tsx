// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The header; docs/console/workspace.md).
// The workspace's header (the plan's §4.3): Back, named for the page it came from; the job title, the page's heading,
// and the company under it (issue 1460), each two lines at most on a phone; the one filled button that is the next
// step, which never disappears and is disabled with the state's name while something runs, with "Fill the form anyway"
// beside Revise; "Sent Nov 20" on a sent page; the menu; and the full track. Review and Tailor again ask first through
// the Ask; Record as sent and the went-through question send their routes; a tab's step opens its tab; Next opens the
// next application. With the fill bar (issue 472): Fill the form starts the fill through the extension when its mark is
// here, and opens the Form tab with none; while the extension opens and fills the button reads Filling, disabled; while
// the form is open in the user's browser it is Record as sent, whose toast the bar's green replaces after a fill started here.
// The server's path (issue 474): with no extension the button is "Fill and watch here", the server's fill through the
// Ask when the form is a Greenhouse form, else the Form tab, where it is found; a form the server filled is Submit,
// after its question (the live view's on a machine with no screen), or with the extension "Open the filled form". Since
// issue 1011, Record as sent in the button's place while the form is open in the user's browser asks first ("Did you submit
// the form?", with Not yet), so a second click on what was Fill the form never records a send. Under the track, a job of
// the page's waiting for its batch, with Now (issue 2079). On a sent page, Turned down, or its day, note, Change and Undo
// once marked (TurnedDown.tsx, issue 2518).

import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { BatchWait } from "../../kit/BatchWait";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Menu, type MenuEntry } from "../../kit/Menu";
import { Pill } from "../../kit/Marks";
import { toast } from "../../kit/Toast";
import { Track } from "../../kit/Track";
import { useExtension } from "../../ext/bridge";
import { RECORD_LINE } from "../applications/model";
import {
  CANCEL_BILLED, type Cancelable, RECORDED, REVIEW_LINE, REVIEW_QUEUED, STOPPING_HINT, cancelTitle, cancelledWords, reviewTitle,
  today,
} from "../tonight/rows";
import { SentOnDialog } from "../tonight/SentOn";
import { type AnyTab, type HeadButton, type Neighbour, type Read, headOf, headingOf, sentWords, trackOf } from "./model";
import { WENT as WENT_TITLE, WENT_LINE, byHandHead, headWithFill } from "./fill";
import { useFillBar } from "./FillBar";
import { jobPage } from "./PostingTab";
import { TailorAsk } from "./TailorAsk";
import { useTurnedDown } from "./TurnedDown";

export { WENT_TITLE, WENT_LINE };

/** Record as sent's question while the form is open in the user's browser (issue 1011). */
export const RECORD_ASK = "Did you submit the form?";

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

const PENDING = new Set(["queued", "running", "held", "waiting"]);

/** The page's job Cancel stops, as Tonight's row menu finds one (§17.2, issue 932): a running one, else the newest still
 * to run; a running form fill, which no Cancel stops, is left out before it picks, so a job queued beside it keeps its
 * Cancel (issue 1442). `asked` holds the jobs the user asked to stop: "Stopping". */
export function pageCancelable(read: Pick<Read, "jobs">, asked: ReadonlySet<number> = new Set()): Cancelable | null {
  const jobs = (read.jobs ?? []).filter((j) => PENDING.has(j.state) && !(j.state === "running" && j.kind === "fill_application"));
  const job = jobs.find((j) => j.state === "running") ?? [...jobs].sort((a, b) => b.id - a.id)[0];
  if (job === undefined) return null;
  const running = job.state === "running";
  return { id: job.id, kind: job.kind, said: job.kind_said, running, stopping: asked.has(job.id) };
}

/** A route the user sends with no question: its toast, or its refusal toasted; sample mode says nothing was sent. Once the
 * API took it, every read an action changes is asked again, the workspace's own included (§12.5). */
async function sendAndSay(client: QueryClient, go: () => Promise<unknown>, done: string | null): Promise<boolean> {
  try {
    await go();
  } catch (e) {
    toast(said(e) === SAMPLE_WRITE ? SAMPLE_WRITE : said(e));
    return false;
  }
  if (done !== null) toast(done);
  void afterAction(client);
  return true;
}

export interface HeaderProps {
  readonly read: Read;
  readonly back: { readonly label: string; readonly go: () => void };
  readonly openTab: (tab: AnyTab) => void;
  readonly openNext: (to: Neighbour) => void;
  readonly openPosting: () => void;
}

export function Header({ read, back, openTab, openNext, openPosting }: HeaderProps) {
  const [asking, setAsking] = useState<"review" | "tailor" | null>(null);
  const [askOpen, setAskOpen] = useState(false);
  const [went, setWent] = useState(false);
  const [recording, setRecording] = useState(false);   // Record as sent's question while the form is open (issue 1011)
  const [sentOn, askSentOn] = useState(false);          // Record as sent asks the day (issue 932)
  const [cancelling, setCancelling] = useState<Cancelable | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [asked, setAsked] = useState<ReadonlySet<number>>(new Set());
  const fill = useFillBar();
  const extension = useExtension();
  const buttons = byHandHead(headWithFill(headOf(read), read, fill?.view?.state ?? null, extension.kind !== "none"), read);
  const sentDay = sentWords(read.submitted_at);
  const turnedDown = useTurnedDown(read);
  const track = trackOf(read);
  const site = jobPage(read.posting.url);
  const client = useQueryClient();
  const record = () => askSentOn(true);                 // Record as sent asks the day, today by default (issue 932)
  // The form open in the user's browser and submitted just now: the day is today, so the user's yes to "Did you submit the form?"
  // records it with no second question (issue 1011).
  const recordToday = () => sendAndSay(client, () => send("post", "/api/applications/{application_id}/sent",
                                                  { path: { application_id: read.id }, body: { date: today() } }),
                                         fill?.started ? null : RECORDED);
  const job = pageCancelable(read, asked);
  const cancel = async () => {
    if (cancelling === null) return;
    setCancelError(null);
    try {
      await send("post", "/api/jobs/{job_id}/cancel", { path: { job_id: cancelling.id } });
    } catch (e) {
      if (said(e) === SAMPLE_WRITE) {
        setCancelling(null);
        toast(SAMPLE_WRITE);
      } else setCancelError(said(e));
      return;
    }
    const stopped = cancelling;
    setAsked((was) => new Set(was).add(stopped.id));
    setCancelling(null);
    toast(cancelledWords(stopped.running));
    void afterAction(client);
  };
  const answer = async (sent: boolean) => {
    const ok = await sendAndSay(client, () => send("post", "/api/applications/{application_id}/submitted",
                                           { path: { application_id: read.id }, body: { sent } }),
                                sent ? RECORDED : "Kept as filled, not submitted.");
    if (ok) setWent(false);
  };
  // it opens the Ask: drawn in the paid color (issue 1075)
  const asks = (b: HeadButton) => b.does.does === "ask" || (b.does.does === "server_fill" && read.form_page?.site === "greenhouse");
  const click = (b: HeadButton) => {
    const does = b.does;
    switch (does.does) {
      case "tab": openTab(does.tab); return undefined;
      case "ask": setAsking(does.action); setAskOpen(true); return undefined;
      case "record":
        if (fill?.records) { setRecording(true); return undefined; }   // in Fill the form's place: asked first (issue 1011)
        return record();
      case "fill": fill?.start(read.form_page?.url ?? null); return undefined;
      case "server_fill":
        if (read.form_page?.site === "greenhouse") fill?.ask("fill");
        else openTab("form");
        return undefined;
      case "submit": case "open_filled": fill?.ask("submit"); return undefined;
      case "went": setWent(true); return undefined;
      case "go": openNext(does.to); return undefined;
      case "back": back.go(); return undefined;
      case "none": return undefined;
    }
  };
  const items: MenuEntry[] = [{ key: "posting", label: "The posting", onSelect: openPosting }];
  if (site !== null) items.push({ key: "job-page", label: "The job page", onSelect: () => { window.open(site, "_blank", "noopener"); } });
  if (read.has_page && read.submitted_at === null && read.next_step !== "record" && !fill?.records) {
    items.push({ key: "record", label: "Record as sent", onSelect: () => void record() });
  }
  if (job !== null) {                                   // Cancel last, after a line, as on Tonight's rows (§17.2)
    items.push("-");
    items.push(job.stopping
      ? { key: "stopping", label: "Stopping", onSelect: () => {}, disabled: STOPPING_HINT }
      : { key: "cancel", label: "Cancel", danger: true, onSelect: () => { setCancelError(null); setCancelling(job); } });
  }
  return (
    <div className="ws-head" data-head="">
      <div className="ws-top">
        <Button kind="quiet" size="sm" className="ws-back" onClick={back.go} title={`${back.label} (Esc)`} data-back="">
          <span aria-hidden="true">←</span> {back.label}
        </Button>
      </div>
      <div className="ws-top">
        <div className="ws-names">
          <h1 className="ws-title">{headingOf(read) ?? "The page"}</h1>
          {read.title && read.company ? <p className="ws-sub">{read.company}</p> : null}
        </div>
        <div className="ws-acts">
          {sentDay !== null ? <span className="ws-sent"><Pill tone="go">{sentDay}</Pill>{turnedDown.acts}</span> : null}
          {buttons.map((b) => (
            <Button key={b.label} kind={b.kind} paid={asks(b)} onClick={() => click(b)} disabled={b.disabled}
                    data-head-button={b.kind === "filled" ? "" : undefined} data-next-step={read.next_step}>
              {b.does.does === "go" ? <span className="ws-next" title={b.label}>{b.label}</span> : b.label}
            </Button>
          ))}
          <Menu label="More actions" icon button={<span aria-hidden="true">⋯</span>} items={items} data-k="ws-menu" />
        </div>
      </div>
      {turnedDown.below}
      <Track at={track.at} hold={track.hold} full />
      {(read.jobs ?? []).filter((j) => j.state === "waiting").map((j) => <BatchWait key={j.id} jobId={j.id} />)}
      {asking === "review" ? (
        <Ask open={askOpen} onClose={() => setAskOpen(false)} action="review" body={{ posting_id: read.posting_id }}
             title={reviewTitle(read)} go="Review" lines={[REVIEW_LINE]} onDone={() => toast(REVIEW_QUEUED)} data-k="ask" />
      ) : null}
      {asking === "tailor" ? <TailorAsk read={read} open={askOpen} onClose={() => setAskOpen(false)} /> : null}
      <Dialog open={went} onClose={() => setWent(false)} title={WENT_TITLE} data-k="went"
              footer={(
                <>
                  <Button kind="outlined" onClick={() => answer(false)}>It wasn't</Button>
                  <Button kind="filled" onClick={() => answer(true)}>It was sent</Button>
                </>
              )}>
        {read.submit.ask ? <p className="dlg-line">{read.submit.ask}</p> : null}
        <p className="dlg-line">{WENT_LINE}</p>
      </Dialog>
      <SentOnDialog open={sentOn} onClose={() => askSentOn(false)} application={read.id} company={read.company}
                    quiet={fill?.started ?? false} />
      <Dialog open={cancelling !== null} onClose={() => setCancelling(null)} title={cancelling ? cancelTitle(cancelling, read) : ""}
              error={cancelError} onEdit={() => setCancelError(null)} data-k="cancel"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setCancelling(null)}>Keep it running</Button>
                  <Button kind="danger" onClick={cancel} data-go="">Cancel job</Button>
                </>
              )}>
        {cancelling?.running ? <p className="dlg-line" data-billed="">{CANCEL_BILLED}</p> : null}
      </Dialog>
      <Dialog open={recording} onClose={() => setRecording(false)} title={RECORD_ASK} data-k="record-ask"
              footer={(
                <>
                  <Button kind="outlined" onClick={() => setRecording(false)} data-not-yet="">Not yet</Button>
                  <Button kind="filled" onClick={() => { setRecording(false); void recordToday(); }} data-go="">Record as sent</Button>
                </>
              )}>
        <p className="dlg-line">{RECORD_LINE}</p>
      </Dialog>
    </div>
  );
}
