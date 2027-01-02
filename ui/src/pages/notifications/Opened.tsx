// Implements docs/architecture.md §6 (Proof, the new interface: Notifications; docs/console/notifications.md). One
// notification opened under its row (issue 2075), from GET /api/notifications/:id, asked only now: what happened, what
// happens if the user does nothing, its buttons, and its items, each a block with its name, why, its site, a box where the API
// gives one, its own buttons and the raw error in a closed fold; then "and 7 more". It draws whatever items and buttons
// come and names no kind. A free button is sent where the user is and the notification read again, so an item says "Looking
// now", then its result, in its place; while one is worked on it is asked for every 3 s, and the list follows each change.
// A refusal's words sit under its button. A paid button goes through the Ask, Dismiss asks first, and a parked form's
// Answer opens its questions here (workspace/ParkedAnswers.tsx). Tonight's Watch opens its alarms with it too (issue 2076).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, type RefObject, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useOpenAdd } from "../../add/Add";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { QUERIES, afterAction, queryOptions } from "../../api/queries";
import { Icon } from "../../frame/icons";
import { Ask } from "../../kit/Ask";
import { Button, Spinner } from "../../kit/Button";
import { copied } from "../../kit/copy";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { Fold } from "../../kit/Fold";
import { toast } from "../../kit/Toast";
import { placeOf } from "../../notifications/model";
import { DISMISS_LINE, DISMISS_TITLE, NOT_BUILT, type RouteAction, isPage, kindOf } from "../tonight/needs";
import { ParkedAnswers } from "../workspace/ParkedAnswers";
import {
  COPIED, COPY, COPY_FAILED, DIDNT_FINISH, FINISHED, LINK_FIRST, LOOKING, type NoticeAction, type NoticeItem, type Opened,
  type Plan, TECHNICAL, TRY_AGAIN, applicationOf, bodyOf, filledIn, inOrder, mainFirst, planOf, siteOf, stateOf, working,
} from "./model";
import "./notifications.css";

type Post = (method: string, path: string, ask: { body: object }) => Promise<unknown>;

function said(e: unknown): string {
  return e instanceof Error && e.message ? e.message : UNREACHABLE;
}

/** Keeps the user's place while a button's request runs. */
interface Hold {
  readonly start: () => void;
  readonly end: () => void;
}
/** How long after the reads a request asked for have landed what they changed may still be drawn, in ms. */
const DRAWN_MS = 500;

/** Focus on the block a button was in, when what it did took the button away; anywhere else, it stays where the user put it. */
function useHold(block: RefObject<HTMLElement | null>): Hold {
  const holding = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!holding.current) return;
    const active = document.activeElement;
    const lost = active === null || active === document.body
      || (block.current?.contains(active) === true && active !== block.current && active.getClientRects().length === 0);
    if (!lost) return;
    holding.current = false;
    block.current?.focus({ preventScroll: true });
  });
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const [hold] = useState<Hold>(() => ({
    start: () => {
      window.clearTimeout(timer.current);
      holding.current = true;
    },
    end: () => {
      timer.current = window.setTimeout(() => {
        holding.current = false;
      }, DRAWN_MS);
    },
  }));
  return hold;
}

/** Sends a free button's route, then reads again all it may have changed. Its refusal's sentence, or null once the API
 * took it, whose reply goes to `onTaken`; in sample mode nothing is sent and a toast says so. */
function useSend(hold: Hold, onTaken?: (reply: unknown) => void) {
  const client = useQueryClient();
  return async (action: RouteAction): Promise<string | null> => {
    let reply: unknown;
    hold.start();
    try {
      reply = await (send as unknown as Post)(action.method.toLowerCase(), action.path, { body: bodyOf(action) });
    } catch (e) {
      hold.end();
      if (said(e) === SAMPLE_WRITE) {
        toast(SAMPLE_WRITE);
        return null;
      }
      void afterAction(client);                            // what it was refused for may have changed the notification
      return said(e);
    }
    onTaken?.(reply);
    await afterAction(client);                             // the button waits until what came of it is drawn
    hold.end();
    return null;
  };
}

/** A button and, under it, the words of its refusal. */
function Act({ error, children }: { readonly error: string | null | undefined; readonly children: ReactNode }) {
  return (
    <div className="nt-act">
      {children}
      {error ? <p className="nt-refused" role="alert" data-refused="">{error}</p> : null}
    </div>
  );
}

interface ActsProps {
  readonly actions: readonly NoticeAction[];
  /** The notification's title, or the item's name: what the Ask and Dismiss are about. */
  readonly about: string;
  /** The notification's own; an item's say whose they are. */
  readonly whole?: boolean;
  /** The first is the page's filled button. */
  readonly filled?: boolean;
  /** How many buttons stand before these, a box's own. */
  readonly after?: number;
  /** Where a workspace opened from here goes back to. */
  readonly from: string;
  readonly hold: Hold;
  /** The first waits: what it started still runs. */
  readonly waiting?: boolean;
  readonly onTaken?: (reply: unknown) => void;
}

function Acts({ actions, about, whole = false, filled = false, after = 0, from, hold, waiting = false, onTaken }: ActsProps) {
  const navigate = useNavigate();
  const openAdd = useOpenAdd();
  const post = useSend(hold, onTaken);
  const [refused, setRefused] = useState<{ readonly label: string; readonly said: string } | null>(null);
  const [asking, setAsking] = useState<{ readonly plan: Extract<Plan, { does: "ask" }>; readonly label: string } | null>(null);
  const [askOpen, setAskOpen] = useState(false);
  const [dismissing, setDismissing] = useState<RouteAction | null>(null);
  const [dismissError, setDismissError] = useState<string | null>(null);
  const [answering, setAnswering] = useState<number | null>(null);

  const run = async (action: NoticeAction): Promise<void> => {
    setRefused(null);
    const plan = planOf(action);
    switch (plan.does) {
      case "open": {
        const to = placeOf(plan.page);
        navigate(to, to.startsWith("/page/") ? { state: { from } } : undefined);
        return;
      }
      case "add":
        openAdd("posting", { url: plan.url });
        return;
      case "questions":
        setAnswering((now) => (now === null ? plan.jobId : null));
        return;
      case "ask":
        setAsking({ plan, label: action.label });
        setAskOpen(true);
        return;
      case "dismiss":
        setDismissError(null);
        setDismissing(action as RouteAction);
        return;
      case "unknown":
        toast(NOT_BUILT);
        return;
      case "send": {
        const no = await post(action as RouteAction);
        if (no !== null) setRefused({ label: action.label, said: no });
      }
    }
  };
  const dismiss = async () => {
    if (dismissing === null) return;
    const no = await post(dismissing);
    if (no === null) setDismissing(null);
    else setDismissError(no);
  };

  return (
    <>
      <div className="nt-acts">
        {actions.map((action, i) => {
          const plan = planOf(action);
          return (
            <Act key={action.label} error={refused?.label === action.label ? refused.said : null}>
              <Button kind={kindOf(action, i + after, filled)} paid={plan.does === "ask"} waiting={waiting && i === 0}
                      onClick={() => run(action)} data-act={action.label}
                      aria-label={whole ? undefined : `${action.label}: ${about}`}
                      {...(plan.does === "questions" ? { "aria-expanded": answering !== null } : {})}>
                {action.label}
              </Button>
            </Act>
          );
        })}
      </div>
      {answering !== null ? (
        <ParkedAnswers jobId={answering} applicationId={applicationOf(actions)} company={null}
                       onDone={() => setAnswering(null)} />
      ) : null}
      {asking !== null ? (
        <Ask open={askOpen} onClose={() => setAskOpen(false)} action={asking.plan.paid}
             {...(asking.plan.kind !== null ? { kind: asking.plan.kind } : {})} values={asking.plan.values} body={asking.plan.body}
             title={`${asking.label}?`} go={asking.label} lines={[about]}
             onDone={(reply) => onTaken?.(reply)} />
      ) : null}
      <Dialog open={dismissing !== null} onClose={() => setDismissing(null)} title={DISMISS_TITLE} error={dismissError}
              onEdit={() => setDismissError(null)} data-k="dismiss"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setDismissing(null)}>Keep it</Button>
                  <Button kind="danger" onClick={dismiss} data-go="">Dismiss</Button>
                </>
              )}>
        <p className="dlg-line"><b>{about}</b></p>
        <p className="dlg-line">{DISMISS_LINE}</p>
      </Dialog>
    </>
  );
}

/** An item's box: a careers link pasted, and its button, which Enter presses too. What the user typed stays until it is done, so
 * a link that led nowhere can be mended. */
function LinkBox({ input, name, hold }: { readonly input: NonNullable<NoticeItem["input"]>; readonly name: string;
                                           readonly hold: Hold }) {
  const [typed, setTyped] = useState("");
  const [missing, setMissing] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const post = useSend(hold);
  const go = async () => {
    setRefused(null);
    if (!typed.trim()) {
      setMissing(LINK_FIRST);
      return;
    }
    setRefused(await post(filledIn(input, typed)));
  };
  const type = (value: string) => {
    setMissing(null);
    setRefused(null);
    setTyped(value);
  };
  return (
    <form className="nt-box" noValidate onSubmit={(event) => event.preventDefault()}>
      <Field type="url" label={input.label} value={typed} onChange={type} error={missing} placeholder="https://" />
      <Act error={refused}>
        <Button type="submit" kind="tonal" onClick={go} data-act={input.action.label}
                aria-label={`${input.action.label}: ${name}`}>{input.action.label}</Button>
      </Act>
    </form>
  );
}

function Item({ item, from }: { readonly item: NoticeItem; readonly from: string }) {
  const block = useRef<HTMLLIElement>(null);
  const hold = useHold(block);
  const site = siteOf(item.url);
  const looking = item.state === "working";
  // The box stays drawn, hidden, while a link is looked at, so what the user typed is there if it led nowhere.
  return (
    <li ref={block} className="nt-item" tabIndex={-1} data-item={item.key} data-state={item.state}>
      {item.state === "done" ? (
        <p className="nt-done" data-done=""><Icon name="check" /> {item.done_said ?? item.name}</p>
      ) : (
        <>
          <p className="nt-name">
            <b>{item.link !== null && !item.actions.some((a) => isPage(a) && a.page === item.link)
              ? <Link to={placeOf(item.link)}>{item.name}</Link> : item.name}</b>
            {item.sub_said !== null && !looking ? <span className="nt-sub"> {item.sub_said}</span> : null}
          </p>
          {looking ? <p className="nt-looking" role="status" data-looking=""><Spinner /> {item.sub_said ?? LOOKING}</p>
            : item.why_said !== null ? <p className="nt-why">{item.why_said}</p> : null}
          {site !== null && item.url !== null ? (
            <p className="nt-site">
              <a href={item.url} target="_blank" rel="noreferrer">{site}<span className="vh">, {item.name}, in a new tab</span></a>
            </p>
          ) : null}
          {item.input !== null ? <div hidden={looking}><LinkBox input={item.input} name={item.name} hold={hold} /></div> : null}
          {item.actions.length ? (
            <Acts actions={item.actions} about={item.name} after={item.input !== null ? 1 : 0} from={from} hold={hold} />
          ) : null}
          {item.raw !== null ? (
            <Fold summary={TECHNICAL}>
              <pre className="nt-raw" tabIndex={0} aria-label={`${TECHNICAL}: ${item.name}`}>{item.raw}</pre>
              <Button size="sm" onClick={async () => toast(await copied(item.raw ?? "") ? COPIED : COPY_FAILED)}
                      data-copy="">{COPY}</Button>
            </Fold>
          ) : null}
        </>
      )}
    </li>
  );
}

/** The job a notification's own button started, in words until it ends, the notification then read again. */
function Started({ jobId, onEnd }: { readonly jobId: number; readonly onEnd: () => void }) {
  const client = useQueryClient();
  const runs = (state: string | undefined) => state === undefined || ["queued", "running", "waiting", "held"].includes(state);
  const { data, error } = useQuery({
    ...queryOptions("job", { jobId }), refetchIntervalInBackground: false,
    refetchInterval: (q: { state: { data: { state: string } | undefined } }) => (runs(q.state.data?.state) ? 3_000 : false),
  });
  const ended = !runs(data?.state);
  const end = useRef(onEnd);
  end.current = onEnd;
  useEffect(() => {
    if (!ended) return;
    end.current();
    void afterAction(client);
  }, [ended, client]);
  return (
    <p className="nt-looking" role="status" data-started="">
      {error !== null && data === undefined ? said(error) : !ended ? <><Spinner /> {LOOKING}</>
        : data?.state === "done" ? FINISHED : DIDNT_FINISH}
    </p>
  );
}

export interface OpenedNoteProps {
  /** Where a workspace opened from here goes back to, and the id to ask for (model.ts's readId). */
  readonly from: string;
  readonly id: string;
  readonly title: string;
  readonly labelledBy: string;
  readonly region: string;
  /** Its first button is the page's filled one; false on a page whose filled button is elsewhere. */
  readonly filled?: boolean;
  /** It is drawn, or its read failed: the page brings it into view. */
  readonly onReady: () => void;
}

export function OpenedNote({ from, id, title, labelledBy, region, filled = true, onReady }: OpenedNoteProps) {
  const client = useQueryClient();
  const block = useRef<HTMLElement>(null);
  const hold = useHold(block);
  const read = useQuery({
    ...queryOptions("notification", { notificationId: id }), placeholderData: (before: Opened | undefined) => before,
    refetchInterval: (q: { state: { data: Opened | undefined } }) => (working(q.state.data) ? QUERIES.notification.everyMs : false),
  });
  const { data, error } = read;
  const [started, setStarted] = useState<{ readonly job: number; readonly ended: boolean } | null>(null);
  const order = useRef<readonly string[]>([]);

  const ready = useRef(onReady);
  ready.current = onReady;
  const landed = data !== undefined || error !== null;
  useEffect(() => {
    if (landed) ready.current();
  }, [landed]);

  // The list's row and the bell follow what changes here, a search that ended included.
  const state = stateOf(data);
  const before = useRef<string | null>(null);
  useEffect(() => {
    if (before.current !== null && state !== null && before.current !== state) {
      void client.invalidateQueries({ queryKey: QUERIES.notifications.key });
    }
    before.current = state;
  }, [state, client]);

  if (data === undefined) {
    return (
      <section ref={block} id={region} className="nt-open" aria-labelledby={labelledBy} aria-busy={error === null} data-opened="">
        {error !== null ? (
          <>
            <p role="alert" data-open-error="">{said(error)}</p>
            <div className="nt-acts"><Button onClick={() => read.refetch()}>{TRY_AGAIN}</Button></div>
          </>
        ) : <p aria-hidden="true"><span className="skel" style={{ width: "62%" }} /></p>}
      </section>
    );
  }
  const items = inOrder(order.current, data.items);
  order.current = items.map((item) => item.key);
  const actions = mainFirst(data.actions);
  const stands = data.if_nothing_said !== null;
  return (
    <section ref={block} id={region} className="nt-open" tabIndex={-1} aria-labelledby={labelledBy} data-opened="">
      <p data-what="">{data.what_said}</p>
      {stands ? <p className="nt-nothing" data-if-nothing="">{data.if_nothing_said}</p> : null}
      {items.length ? (
        <ul className="nt-items">{items.map((item) => <Item key={item.key} item={item} from={from} />)}</ul>
      ) : null}
      {data.more > 0 ? <p className="nt-more" data-and-more="">and {data.more} more</p> : null}
      {actions.length ? (
        <Acts actions={actions} about={title} whole filled={filled} from={from} hold={hold} waiting={started !== null && !started.ended}
              onTaken={(reply) => {
                const job = (reply as { job_id?: unknown } | null)?.job_id;
                if (typeof job === "number") setStarted({ job, ended: false });
              }} />
      ) : null}
      {started !== null && stands && actions.length ? (
        <Started key={started.job} jobId={started.job} onEnd={() => setStarted((s) => (s === null ? s : { ...s, ended: true }))} />
      ) : null}
      {error !== null ? <p className="nt-refused" role="alert">{`${said(error)} What shows here is from the last read.`}</p> : null}
    </section>
  );
}
