// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The live view; docs/console/workspace.md)
// and §2.7 (On a machine with no screen: the live view). The live view's panel (issue 474; the plan's §4.11 and §17.4,
// as the classic console's): over the page, full screen on a phone, else centred and at most 1,280 px of page wide.
// Opened by Submit's question, it sends POST .../submit with its page area as the viewport, then asks GET .../live
// every half second (queries.ts's `live`, never while the last ask waits) and asks for a new picture only when the
// frame counter moves. A tap on the picture is passed through, scaled to the page's pixels; Send types into the field
// last tapped; Tab, Backspace and Enter; a scroll moves four fifths of the page's height. Queued, filling and live are
// said; on the confirmation it closes and the confirmation shows; Done while queued or filling closes it saying so; a
// question, "Did it go through?", when the user could have sent it; a submit that stopped another way says it waits in Needs
// you. Done ends the session in every state; Esc only closes the panel, and the bar's Live view opens it again.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type MouseEvent, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError, SAMPLE_WRITE, UNREACHABLE, inSample, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { DIALOG_OUT_MS } from "../../kit/Dialog";
import { clearToasts, toast } from "../../kit/Toast";
import { useLayer } from "../../kit/useLayer";
import { RECORDED } from "../tonight/rows";
import {
  KEYS, type Live, SAYS, SAMPLE_PICTURE, TEXT_HINT, TEXT_LABEL, WENT, WENT_NO, WENT_YES, frameAddress, pointOf,
  scrollOf, shownOf, untilWords, viewportOf,
} from "./live";
import type { Read } from "./model";

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

export interface LiveViewProps {
  readonly read: Pick<Read, "id" | "company">;
  readonly open: boolean;
  /** Submit is sent first, with the panel's page area as its viewport. */
  readonly start: boolean;
  readonly onClose: () => void;
  /** The submit ended on the confirmation: the panel has closed, and the confirmation shows. */
  readonly onConfirmed: () => void;
}

export function LiveView({ read, open, start, onClose, onConfirmed }: LiveViewProps) {
  const id = useId();
  const client = useQueryClient();
  const { phase, ref } = useLayer<HTMLDivElement>({ open, onClose, leaveMs: DIALOG_OUT_MS, trap: true, onOpen: clearToasts });
  const stage = useRef<HTMLDivElement>(null);
  const opened = useRef(Date.now());                     // a reply older than this panel is an earlier session's
  const [posted, setPosted] = useState(!start);
  const [ended, setEnded] = useState<Live | null>(null);
  const [text, setText] = useState("");
  const sending = useRef(false);
  const polling = open && posted && ended === null;
  const query = useQuery({ ...queryOptions("live", { applicationId: read.id, active: polling }), enabled: polling });
  const fresh = query.data !== undefined && query.dataUpdatedAt >= opened.current ? (query.data as Live) : undefined;
  const live = ended ?? fresh;

  // ---- Submit, sent once, with the page area this panel gives the form
  useEffect(() => {
    if (!open || posted || sending.current || stage.current === null) return;
    sending.current = true;
    const box = stage.current;
    const viewport = viewportOf(box.clientWidth, box.clientHeight);
    send("post", "/api/applications/{application_id}/submit", { path: { application_id: read.id }, body: { viewport } })
      .then(() => {
        opened.current = Date.now();
        setPosted(true);
        void afterAction(client);
      })
      .catch((e: unknown) => {
        if (said(e) === SAMPLE_WRITE && inSample()) {          // sample mode: say so, and show the sample's live view
          toast(SAMPLE_WRITE);
          setPosted(true);
          return;
        }
        toast(said(e));                                        // Submit's own refusal: the panel closes
        onClose();
      });
  }, [open, posted, phase, read.id, client, onClose]);

  // ---- how it ended
  const settle = (got: Live) => {
    const shown = shownOf(got);
    if (shown.kind === "waiting" || shown.kind === "live") return;
    void afterAction(client);
    if (shown.kind === "confirmed") {
      onClose();
      onConfirmed();
      return;
    }
    if (shown.kind === "unseen") {
      onClose();
      toast(shown.line);
      return;
    }
    setEnded(got);
  };
  useEffect(() => {
    if (fresh !== undefined && fresh.state === "ended" && ended === null) settle(fresh);
  }, [fresh]);

  const path = { application_id: read.id };
  const input = (event: Record<string, unknown>) => {
    void send("post", "/api/applications/{application_id}/live/input", { path, body: event })
      .catch((e: unknown) => toast(said(e)));
  };
  const done = async () => {                              // Done ends it in every state; queued, the submit is cancelled
    try {
      settle(await send("post", "/api/applications/{application_id}/live/end", { path }) as Live);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {     // already ended: the panel just closes
        onClose();
        void afterAction(client);
        return;
      }
      toast(said(e));
    }
  };
  const went = async (sent: boolean) => {
    try {
      await send("post", "/api/applications/{application_id}/submitted", { path, body: { sent } });
    } catch (e) {
      toast(said(e));
      return;
    }
    toast(sent ? RECORDED : "Kept as filled, not submitted.");
    onClose();
    void afterAction(client);
  };

  if (phase === "closed") return null;
  const shown = live === undefined ? { kind: "waiting" as const, line: SAYS.queued } : shownOf(live);
  const page = live?.viewport ?? null;
  const tap = (event: MouseEvent<HTMLImageElement>) => {
    if (page === null) return;
    input({ type: "tap", ...pointOf(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect(), page) });
  };
  const until = shown.kind === "live" ? untilWords(live?.ends_at ?? null) : null;
  const leaving = phase === "leaving";
  const working = ended === null;
  return createPortal(
    <div className={`ov-wrap live-wrap${leaving ? " out" : ""}`} inert={leaving} data-layer="dialog">
      <div className="scrim" aria-hidden="true" />
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={`${id}-t`} className="live-panel"
           data-live-view={shown.kind}>
        <div className="live-head">
          <h2 id={`${id}-t`} tabIndex={-1}>{read.company ? `Live view: ${read.company}` : "Live view"}</h2>
          <span className="live-until" data-live-ends="">{until}</span>
          {working ? <Button kind="filled" size="sm" onClick={done} data-live-done="">Done</Button> : null}
        </div>
        <div ref={stage} className="live-stage" role="region" aria-label="The form on the server" tabIndex={0}
             data-live-stage="">
          {shown.kind === "waiting" ? <p className="live-say" role="status" data-live-say="">{shown.line}</p> : null}
          {shown.kind === "live" ? (inSample()
            ? <p className="live-say" data-live-say="">{SAMPLE_PICTURE}</p>
            : <img className="live-img" src={frameAddress(read.id, live?.frame ?? null)} alt="The form on the server"
                   onClick={tap} draggable={false} data-live-img="" />) : null}
          {shown.kind === "ask" ? (
            <div className="live-say" data-live-went="">
              <p role="status"><b>{WENT}</b></p>
              <div className="ws-row">
                <Button kind="outlined" onClick={() => went(false)} data-live-went-no="">{WENT_NO}</Button>
                <Button kind="filled" onClick={() => went(true)} data-live-went-yes="">{WENT_YES}</Button>
              </div>
            </div>
          ) : null}
          {shown.kind === "stopped" ? (
            <div className="live-say">
              <p role="status" data-live-say="">{shown.line}</p>
              <Button kind="outlined" onClick={onClose} data-live-close="">Close</Button>
            </div>
          ) : null}
        </div>
        {working ? (
          <div className="live-bar" data-live-bar="">
            <input className="input" type="text" value={text} onChange={(e) => setText(e.target.value)} maxLength={2000}
                   aria-label={TEXT_LABEL} placeholder={TEXT_HINT} autoComplete="off" autoCapitalize="off"
                   autoCorrect="off" spellCheck={false} data-live-text="" />
            <Button kind="outlined" size="sm" disabled={!text} data-live-send=""
                    onClick={() => { input({ type: "text", text }); setText(""); }}>Send</Button>
            {KEYS.map((k) => (
              <Button key={k} kind="outlined" size="sm" onClick={() => input({ type: "key", key: k })} data-live-key={k}>{k}</Button>
            ))}
            <Button kind="outlined" size="sm" disabled={page === null} data-live-scroll="-1"
                    onClick={() => { if (page) input({ type: "scroll", dy: scrollOf(page, -1) }); }}>Scroll up</Button>
            <Button kind="outlined" size="sm" disabled={page === null} data-live-scroll="1"
                    onClick={() => { if (page) input({ type: "scroll", dy: scrollOf(page, 1) }); }}>Scroll down</Button>
          </div>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}
