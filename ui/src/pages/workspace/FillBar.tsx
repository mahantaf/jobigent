// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The fill bar; docs/console/workspace.md).
// The fill bar on the extension's path (the plan's §4.3, §14, §7.1 moment 6): Fill the form reads the extension's mark
// at click time and posts `fill` through the bridge, and the bar shows one state, "Opening and filling", until the
// `filling` reply, the fill's final result, up to 30 s later; then Filled, Another site, No answer in 30 s (the bridge
// has posted `aborted`), a refusal, or Old or newer extension; while it is open the read is asked every 3 s, and a read
// that says sent, recorded here or in the extension's own panel, turns it green for 1.2 s before it collapses; a tab
// closed with no confirmation asks "Did it go through?". On the server's path (issue 474): Filling on the server, with
// no Cancel; Filled on the server, with See the form; a submit queued or running, its line with Live view; Window open
// on your Mac; and a submit parked in Needs you. Three fixed rows and one height, so it changes the layout once, when it
// opens by expanding over 220 ms; its steps change color in 200 ms; no toast repeats it. `useFill` holds its state for
// the workspace, with the server path's dialogs and the live view (ServerFill.tsx), and the header and Where the form
// is start them through `FillContext`.

import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { fill, hereOf, mark, reached } from "../../ext/bridge";
import { Bar } from "../../kit/Progress";
import { Button } from "../../kit/Button";
import { useLocation, useNavigate } from "react-router";
import { type BarDoes, type BarState, type BarView, GREEN_MS, STEPS, barOf, fromRead, recordsNow, watching } from "./fill";
import type { Read } from "./model";
import { FillDialogs } from "./ServerFill";

function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

/** A state this page set, for one application: the extension's line or a refusal's sentence, and the mark it read. */
interface Local {
  readonly for: number;
  readonly state: BarState | "closed";
  readonly line: string | null;
  readonly version: string | null;
  /** The read's submit as it was when the user closed the bar: a later one may open it again. */
  readonly closedOn?: string;
}

export interface Fill {
  /** The bar as it shows now, or null when it is closed. */
  readonly view: BarView | null;
  /** Fill the form on the extension's path: the page it opens, or null with none, which opens Where the form is. */
  readonly start: (url: string | null) => void;
  /** The header's one button is Record as sent while the form is open in the user's browser. */
  readonly records: boolean;
  /** Filling: the header's button reads Filling, disabled. */
  readonly opening: boolean;
  /** A route of the bar's buttons was sent: what it said, in place of the detail line, until the next. */
  readonly error: string | null;
  readonly press: (does: BarDoes) => void;
  /** Whether the read is asked every 3 s for it. */
  readonly watching: boolean;
  /** A fill this page started is open: Record as sent says nothing, since the bar's green says it. */
  readonly started: boolean;
  /** Whether the bar should take focus as it opens: the user clicked a fill, whose button is now Filling and disabled. Asked
   * once, then cleared. */
  readonly takeFocus: () => boolean;
  /** The workspace's read, settled, which the server path's dialogs read. */
  readonly read: Read | undefined;
  /** The server path's dialog open: the server's fill (the Ask), Submit's question, or the confirmation. */
  readonly dialog: Dialogs | null;
  readonly ask: (dialog: Dialogs) => void;
  readonly closeDialog: () => void;
  /** The live view: open or leaving, whether it sends Submit first, and its opening's number, a new panel each time. */
  readonly live: { readonly open: boolean; readonly start: boolean; readonly n: number } | null;
  readonly openLive: (start: boolean) => void;
  readonly closeLive: () => void;
}

export type Dialogs = "fill" | "submit" | "confirmed";

export const FillContext = createContext<Fill | null>(null);

export function useFillBar(): Fill | null {
  return useContext(FillContext);
}

const snapshot = (read: Pick<Read, "submit"> | undefined) => JSON.stringify(read?.submit ?? null);

async function report(client: QueryClient, go: () => Promise<unknown>): Promise<string | null> {
  try {
    await go();
  } catch (e) {
    return said(e) === SAMPLE_WRITE ? SAMPLE_WRITE : said(e);
  }
  void afterAction(client);
  return null;
}

/** The bar's state for the workspace of `applicationId`, from what this page did and from the read. */
export function useFill(read: Read | undefined, applicationId: number, openForm: () => void): Fill {
  const client = useQueryClient();
  const [local, setLocal] = useState<Local | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialogs | null>(null);
  const [live, setLive] = useState<{ open: boolean; start: boolean; n: number } | null>(null);
  const ask = useCallback((d: Dialogs) => setDialog(d), []);
  const closeDialog = useCallback(() => setDialog(null), []);
  const openLive = useCallback((start: boolean) => setLive((was) => ({ open: true, start, n: (was?.n ?? 0) + 1 })), []);
  const location = useLocation();
  const navigate = useNavigate();
  const liveAsked = (location.state as { live?: unknown } | null)?.live === true;
  const closeLive = useCallback(() => setLive((was) => (was === null ? null : { ...was, open: false })), []);
  const mine = local !== null && local.for === applicationId ? local : null;
  const current = read;                                   // the workspace passes a settled read only
  const asId = current?.id ?? applicationId;              // every route and message names the read's own id
  const fromTheRead = current !== undefined ? fromRead(current) : null;
  let state: BarState | null;
  const sent = current !== undefined && current.submitted_at !== null;
  if (mine === null) state = fromTheRead;
  else if (mine.state === "closed") state = mine.closedOn === snapshot(current) ? null : fromTheRead;
  else if (mine.state === "recorded" && current !== undefined && !sent) state = fromTheRead;   // a later read: unsent
  else state = mine.state;
  useEffect(() => {                                       // another application: what this page did was for the last one
    setLocal((was) => (was !== null && was.for !== applicationId ? null : was));
    setError(null);
    setDialog(null);
    setLive(null);
  }, [applicationId]);
  useEffect(() => {                                       // Tonight's row's Live view (§17.4, issue 932): opened once,
    if (!liveAsked || read === undefined) return;         // with no second Submit, after the reset above; its mark then
    openLive(false);                                      // leaves the history entry, so a reload or Back opens none
    const { live: _, ...rest } = location.state as Record<string, unknown>;   // (issue 1442)
    navigate({ pathname: location.pathname, search: location.search }, { replace: true, state: rest });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveAsked, read === undefined]);

  // ---- recorded, here or elsewhere: the read says sent while the bar was open, so it turns green, then collapses
  const open = useRef(false);                             // the bar was open on the last read, unsent
  if (sent) state = mine?.state === "recorded" || open.current ? "recorded" : null;
  useEffect(() => {
    if (sent && open.current && mine?.state !== "recorded") {
      setLocal({ for: applicationId, state: "recorded", line: null, version: null });
      setError(null);
    }
    open.current = !sent && watching(state);
  }, [sent, state, applicationId, mine?.state]);
  useEffect(() => {
    if (state !== "recorded") return undefined;
    const timer = setTimeout(() => setLocal((was) => (was?.state === "recorded" ? null : was)), GREEN_MS);
    return () => clearTimeout(timer);
  }, [state]);
  const busy = useRef(false);
  const focus = useRef(false);
  const takeFocus = useCallback(() => {
    const yes = focus.current;
    focus.current = false;
    return yes;
  }, []);
  const start = useCallback((url: string | null) => {
    const here = hereOf(mark());                          // the mark, read at the click
    if (here.kind === "none") {
      openForm();
      return;
    }
    if (here.kind === "other") {
      focus.current = true;
      setLocal({ for: applicationId, state: "version", line: null, version: here.version });
      return;
    }
    if (url === null) {
      openForm();
      return;
    }
    if (busy.current) return;                             // one click, one tab
    busy.current = true;
    focus.current = true;
    setError(null);
    setLocal({ for: applicationId, state: "opening", line: null, version: null });
    void fill(asId, url).then((out) => {
      busy.current = false;
      const next: BarState = out.kind === "no_answer" ? "no_answer" : !out.ok ? "refused" : reached(url) ? "filled" : "another";
      setLocal((was) => (was?.for === applicationId && was.state === "opening"
        ? { for: applicationId, state: next, line: out.kind === "answered" ? out.line : null, version: null } : was));
      void afterAction(client);
    });
  }, [applicationId, asId, client, openForm]);

  const lastUrl = useRef<string | null>(null);
  const begin = useCallback((url: string | null) => {
    lastUrl.current = url;
    start(url);
  }, [start]);

  const close = useCallback(() => {
    setError(null);
    setLocal({ for: applicationId, state: "closed", line: null, version: null, closedOn: snapshot(current) });
  }, [applicationId, current]);

  const press = useCallback((does: BarDoes) => {
    const id = asId;
    switch (does) {
      case "fill_again": case "try_again":
        begin(lastUrl.current ?? current?.form_page?.url ?? null);
        return;
      case "close":
        close();
        return;
      case "see_form":
        openForm();
        return;
      case "live_view":
        openLive(false);
        return;
      case "ended":
        if (state === "another" && current?.submit.browser !== "filled") {   // only opened: no session to end
          close();
          return;
        }
        void report(client, () => send("post", "/api/applications/{application_id}/browser",
                                       { path: { application_id: id }, body: { event: "ended" } }))
          .then((refused) => (refused === null ? close() : setError(refused)));
        return;
      case "went_yes": case "went_no":
        void report(client, () => send("post", "/api/applications/{application_id}/submitted",
                                       { path: { application_id: id }, body: { sent: does === "went_yes" } }))
          .then((refused) => {
            setError(refused);
            if (refused === null && does === "went_no") close();
          });
        return;
    }
  }, [asId, begin, client, close, current, state, openForm, openLive]);

  const line = mine?.state === state ? mine.line : state === "asked" ? current?.submit.ask ?? null : null;
  const view = state === null || current === undefined ? null : barOf(state, current, line, mine?.version ?? null);
  return { view, start: begin, records: recordsNow(state) && !sent, opening: state === "opening", error, press,
           watching: watching(state), takeFocus, started: mine !== null && mine.state !== "closed" && state !== null,
           read: current, dialog, ask, closeDialog, live, openLive, closeLive };
}

/** The bar itself: always in the document, at no height while closed, so it opens and collapses by expanding; the
 * last state stays drawn while it collapses. */
export function FillBar() {
  const fillBar = useFillBar();
  const view = fillBar?.view ?? null;
  const last = useRef<BarView | null>(null);
  if (view !== null) last.current = view;
  const shown = view ?? last.current;
  const isOpen = view !== null;
  const wrap = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLElement>(null);
  const state = view?.state ?? null;
  const was = useRef<BarState | null>(null);
  useLayoutEffect(() => {                                 // focus never falls to the document
    const lost = () => document.activeElement === null || document.activeElement === document.body
      || (wrap.current?.contains(document.activeElement) ?? false);
    if (state !== null && fillBar?.takeFocus()) {
      box.current?.focus({ preventScroll: true });       // the button the user clicked is now Filling, disabled
    } else if (state === null && was.current !== null && lost()) {
      document.querySelector<HTMLElement>("[data-head-button]")?.focus({ preventScroll: true });
    }
    was.current = state;
  }, [state]);
  return (
    <div ref={wrap} className={`ws-bar-wrap${isOpen ? " open" : ""}`} data-fill-bar-wrap="" data-open={isOpen || undefined}
         inert={!isOpen || undefined} aria-hidden={!isOpen || undefined}>
      <div className="ws-bar-clip">
        {shown !== null ? (
          <section ref={box} tabIndex={-1} className={`ws-bar ${shown.tone}`} aria-label="The form" data-fill-bar={shown.state}
                   data-tone={shown.tone}>
            <div className="ws-bar-row ws-bar-head">
              <p className="ws-bar-headline" role="status" data-bar-headline="">{shown.headline}</p>
              <div className="ws-bar-acts">
                {shown.buttons.map((b) => (
                  <Button key={b.does} kind={b.kind} size="sm" onClick={() => fillBar?.press(b.does)} data-bar-button={b.does}>
                    {b.label}
                  </Button>
                ))}
              </div>
            </div>
            <ol className="ws-bar-row ws-bar-steps" aria-label="Steps" data-bar-steps="">
              {STEPS.map((s, i) => (
                <li key={s} className={i < shown.step ? "done" : i === shown.step ? "now" : undefined}
                    aria-current={i === shown.step ? "step" : undefined}>{s}</li>
              ))}
            </ol>
            <div className="ws-bar-row ws-bar-detail">
              {shown.moving || shown.amount ? <Bar label={shown.headline} amount={shown.amount ?? null} /> : null}
              <p data-bar-detail="">{(isOpen ? fillBar?.error : null) ?? shown.detail}</p>
            </div>
          </section>
        ) : null}
      </div>
      <FillDialogs />
    </div>
  );
}
