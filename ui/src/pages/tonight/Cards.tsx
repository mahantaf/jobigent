// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards; docs/console/tonight.md).
// Needs you, one card per stopped thing (the plan's §4.1, E2): the title naming the company and what stopped, the
// posting's title, what happened and what it cost, how often a second run worked when the API gives it, "What to do"
// (`next.said`) and its buttons from `next.actions` in their order, the way out first. A page action opens its page; Add
// it again and Add company open Add through its address; a paid action asks first through the Ask; Dismiss asks first;
// any other route is sent at once, and each answer toasts as §17.2 says. The answers card's Answer opens the questions
// the fill stopped on in the card (the plan's E9, issue 473; workspace/ParkedAnswers.tsx), Save answers going through
// the Ask, and the card leaves once the API took them. A card whose action the API took leaves
// (moment 4): it fades and moves 16 px right in 160 ms, its box collapses from 120 ms in 220 ms, the count changes at
// once, focus goes to the next card's first button, or the section's heading, and only then is the page asked for again
// (so the read lands after the collapse, not in it). The list shows 8 and "Show all 14". The section starts closed, its
// count in its heading, and Show opens it (issue 1085); Show is the page's filled button when nothing else holds it, and a
// card still leaving when he presses Hide is gone at once (issue 1458).
// Watch's alarms use the same buttons (ActionButtons). No code, id or job kind is ever drawn.

import { PRIORITY_HOVER } from "../../kit/Marks";
import { useQueryClient } from "@tanstack/react-query";
import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { focusHeading } from "../../frame/PageView";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { toast } from "../../kit/Toast";
import {
  DISMISS_LINE, DISMISS_TITLE, type Plan, type RouteAction, changesWords, costWords, kindOf, labelOf, planOf, retriedWords,
} from "./needs";
import { Section } from "./Lanes";
import { type Action, type Filled, type Need, NEEDS_SHOWN } from "./model";
import { FROM_TONIGHT } from "./rows";
import { ParkedAnswers } from "../workspace/ParkedAnswers";

// --------------------------------------------------------------- one card's or alarm's buttons

type Post = (method: string, path: string, ask: { body?: object }) => Promise<unknown>;

/** A free route's request: its method and path as the API gave them, its body or {}. */
function sendRoute(action: RouteAction): Promise<unknown> {
  const body = action.body !== null && typeof action.body === "object" ? action.body : {};
  return (send as unknown as Post)(action.method.toLowerCase(), action.path, { body });
}

function said(error: unknown): string {
  return error instanceof Error && error.message ? error.message : UNREACHABLE;
}

type Asking = Extract<Plan, { does: "ask" }>;
type Dismissing = Extract<Plan, { does: "dismiss" }>;

export interface ActionButtonsProps {
  readonly actions: readonly Action[];
  /** The card's need; null for an alarm. */
  readonly need: Need | null;
  /** This card holds the page's one filled button. */
  readonly filled?: boolean;
  /** The API took an action that clears the card; the card asks for the page again once it has left. With none, the
   * page is asked for again at once. */
  readonly onCleared?: () => void;
  /** The answers card's Answer: opens or closes its questions in the card; `answering` while they are open. */
  readonly onAnswer?: () => void;
  readonly answering?: boolean;
}

export function ActionButtons({ actions, need, filled = false, onCleared, onAnswer, answering }: ActionButtonsProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const [asking, setAsking] = useState<Asking | null>(null);
  const [askOpen, setAskOpen] = useState(false);
  const [dismissing, setDismissing] = useState<Dismissing | null>(null);
  const [dismissError, setDismissError] = useState<string | null>(null);
  const client = useQueryClient();
  /** A free route's request. The page is asked for again once the card has left, so the read lands after moment 4's
   * collapse rather than in it; with no card to leave, or on a refusal, at once. */
  const request = async (action: RouteAction): Promise<void> => {
    try {
      await sendRoute(action);                            // its Button stays busy, so a second click sends nothing
    } catch (e) {
      void afterAction(client);
      throw e;
    }
    if (onCleared === undefined) void afterAction(client);
  };

  const run = async (plan: Plan) => {
    switch (plan.does) {
      case "open":
        navigate(plan.to, FROM_TONIGHT);
        return;
      case "add":
        navigate({ pathname: location.pathname, search: plan.to });
        return;
      case "toast":
        toast(plan.said);
        return;
      case "answer":
        onAnswer?.();
        return;
      case "ask":
        setAsking(plan);
        setAskOpen(true);
        return;
      case "dismiss":
        setDismissError(null);
        setDismissing(plan);
        return;
      case "send":
        try {
          await request(plan.action);
        } catch (e) {
          toast(said(e));                                 // a button outside a dialog toasts its refusal (§17.2)
          return;
        }
        toast(plan.done);
        if (plan.leaves) onCleared?.();
    }
  };

  const dismiss = async () => {
    if (dismissing === null) return;
    setDismissError(null);
    try {
      await request(dismissing.action);
    } catch (e) {
      if (e instanceof Error && e.message === SAMPLE_WRITE) {          // sample mode: nothing was sent
        setDismissing(null);
        toast(e.message);
        return;
      }
      setDismissError(said(e));
      return;
    }
    const done = dismissing.done;
    setDismissing(null);
    toast(done);
    onCleared?.();
  };

  return (
    <div className="tn-acts">
      {actions.map((action, i) => {
        const plan = planOf(action, need);
        return (
          <Button key={`${action.label}-${i}`} kind={kindOf(action, i, filled)} paid={plan.does === "ask"} size="sm"
                  onClick={() => run(plan)} data-action={i}
                  {...(plan.does === "answer" ? { "aria-expanded": !!answering } : {})}>
            {labelOf(action, actions)}
          </Button>
        );
      })}
      {asking !== null ? (
        <Ask open={askOpen} onClose={() => setAskOpen(false)} action={asking.paid}
             {...(asking.kind ? { kind: asking.kind } : {})} {...(asking.values ? { values: asking.values } : {})}
             {...(asking.body ? { body: asking.body } : {})} title={asking.title} go={asking.go}
             lines={need ? [need.title_said] : []}
             onDone={() => {
               toast(asking.done);
               onCleared?.();
             }} />
      ) : null}
      <Dialog open={dismissing !== null} onClose={() => setDismissing(null)} title={DISMISS_TITLE} error={dismissError}
              onEdit={() => setDismissError(null)} data-k="dismiss"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setDismissing(null)}>Keep it</Button>
                  <Button kind="danger" onClick={dismiss} data-go="">Dismiss</Button>
                </>
              )}>
        {need ? <p className="dlg-line"><b>{need.title_said}</b></p> : null}
        <p className="dlg-line">{DISMISS_LINE}</p>
      </Dialog>
    </div>
  );
}

// --------------------------------------------------------------- a card leaving (moment 4)

/** Moment 4's timings, in milliseconds. */
export const LEAVE = { fadeMs: 160, collapseFromMs: 120, collapseMs: 220, reducedFadeMs: 120 } as const;
const EASE_IN = "cubic-bezier(.5, 0, .9, .4)";
export const EASE_OUT = "cubic-bezier(.2, .8, .2, 1)";

export function reduced(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Fades the card and moves it 16 px right, then collapses its box; under reduced motion it only fades, in 120 ms, and
 * its box goes in one step. `done` runs once it is gone. A row that leaves or changes section goes the same way (issue
 * 467, moments 4 and 5). */
export function leave(el: HTMLElement, done: () => void): void {
  if (typeof el.animate !== "function") {
    done();
    return;
  }
  if (reduced()) {
    el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: LEAVE.reducedFadeMs, fill: "forwards" })
      .finished.then(done, done);
    return;
  }
  const box = getComputedStyle(el);
  const height = `${el.getBoundingClientRect().height}px`;
  el.style.overflow = "hidden";
  el.animate([{ opacity: 1, transform: "translateX(0)" }, { opacity: 0, transform: "translateX(16px)" }],
             { duration: LEAVE.fadeMs, easing: EASE_IN, fill: "forwards" });
  el.animate([
    { height, minHeight: height, paddingTop: box.paddingTop, paddingBottom: box.paddingBottom, borderTopWidth: box.borderTopWidth },
    { height: "0px", minHeight: "0px", paddingTop: "0px", paddingBottom: "0px", borderTopWidth: "0px" },
  ], { delay: LEAVE.collapseFromMs, duration: LEAVE.collapseMs, easing: EASE_OUT, fill: "forwards" }).finished.then(done, done);
}

/** Where focus goes once a card or a row has left: the next one's first button, else the section's heading. */
export function focusAfter(el: HTMLElement, heading = "tn-h-needs"): void {
  const holding = document.activeElement;
  // A dialog that closed onto the leaving card found it inert and gave focus to the page's heading: that counts as his
  // place still being the card. Anywhere else, he has moved on and focus stays where he put it.
  const lost = holding === null || holding === document.body || el.contains(holding) ||
    holding === document.querySelector("#view h1");
  if (!lost) return;
  let next = el.nextElementSibling;
  while (next !== null && next.hasAttribute("data-leaving")) next = next.nextElementSibling;
  const button = next?.querySelector<HTMLElement>("button");
  if (button) {
    button.focus({ preventScroll: true });
    return;
  }
  document.getElementById(heading)?.focus({ preventScroll: true });
}

// --------------------------------------------------------------- the cards

/** A need as the list draws it: leaving while its card goes. */
export interface Shown {
  readonly key: string;
  readonly need: Need;
  readonly leaving: boolean;
}

function Tags({ priority }: { readonly priority: number | undefined }) {
  return priority !== undefined ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${priority}`}</span> : null;
}

interface CardProps {
  readonly shown: Shown;
  readonly filled: boolean;
  /** The cards fading now, by key: Needs takes one out when Hide lets it go, and asks for the page again itself. */
  readonly fading: RefObject<Set<string>>;
  readonly onCleared: (key: string) => void;
  readonly onGone: (key: string) => void;
}

function Card({ shown, filled, fading, onCleared, onGone }: CardProps) {
  const { key, need, leaving } = shown;
  const ref = useRef<HTMLLIElement>(null);
  const started = useRef(false);
  const client = useQueryClient();
  useEffect(() => {
    const el = ref.current;
    if (!leaving || started.current || el === null) return;
    started.current = true;
    const going = fading.current;
    going.add(key);
    leave(el, () => {
      if (!going.delete(key)) return;                     // Hide let it go, and the page was asked for again then
      if (el.isConnected) {
        focusAfter(el);
        onGone(key);
      }
      void afterAction(client);
    });
  }, [leaving, key, fading, onGone, client]);
  const retried = retriedWords(need);
  const [answering, setAnswering] = useState(false);
  return (
    <li ref={ref} className="tn-need tn-card" data-k={key}
        data-stop={need.stop} data-leaving={leaving ? "" : undefined} inert={leaving}
        data-nav={leaving ? undefined : ""} tabIndex={leaving ? undefined : -1} aria-label={leaving ? undefined : need.title_said}>
      <div className="tn-card-hd">
        <Tags priority={need.by_hand_priority} />
        <h3>{need.title_said}</h3>
        {changesWords(need) ? <span className="tn-changes soft" data-changes="">{changesWords(need)}</span> : null}
      </div>
      {need.title ? <p className="tn-ti">{need.title}</p> : null}
      <p className="tn-happened" data-happened="">{need.said} <span className="soft" data-spent="">{costWords(need.cost)}</span></p>
      {retried ? <p className="soft tn-retried" data-retried="">{retried}</p> : null}
      <p className="tn-todo" data-todo=""><b>What to do:</b> {need.next.said}</p>
      <ActionButtons actions={need.next.actions} need={need} filled={filled} onCleared={() => onCleared(key)}
                     onAnswer={() => setAnswering(!answering)} answering={answering} />
      {answering && need.job_id != null ? (
        <ParkedAnswers jobId={need.job_id} applicationId={need.application_id ?? null} company={need.company}
                       onDone={() => onCleared(key)} />
      ) : null}
    </li>
  );
}

export interface NeedsProps {
  /** The needs drawn, those leaving among them. */
  readonly shown: readonly Shown[];
  /** How many still need him: the section's count. */
  readonly count: number;
  readonly filled: Filled;
  readonly all: boolean;
  readonly onAll: (all: boolean) => void;
  /** Whether its cards show: closed until he opens it, its count in its heading (issue 1085). */
  readonly open: boolean;
  readonly onOpen: (open: boolean) => void;
  readonly onCleared: (key: string) => void;
  readonly onGone: (key: string) => void;
}

export const NEEDS_SHOW = "Show";
export const NEEDS_HIDE = "Hide";

export function Needs({ shown, count, filled, all, onAll, open, onOpen, onCleared, onGone }: NeedsProps) {
  let staying = 0;
  const drawn = all ? shown : shown.filter((s) => s.leaving || ++staying <= NEEDS_SHOWN);
  useLayoutEffect(() => () => {
    // The section goes once a read holds nothing for him: focus left on its heading moves to the page's next heading.
    queueMicrotask(() => {
      if (document.activeElement !== null && document.activeElement !== document.body) return;
      const next = document.querySelector<HTMLElement>("#view .tn-sec h2[tabindex]");
      if (next) next.focus({ preventScroll: true });
      else focusHeading();
    });
  }, []);
  const client = useQueryClient();
  const fading = useRef(new Set<string>());
  useEffect(() => {
    // Closed, no card is drawn to finish leaving: those on their way out are gone now, and the page is asked for again
    // (issue 1458), whether he pressed Hide during the fade or before the API answered.
    const left = open ? [] : shown.filter((s) => s.leaving);
    if (left.length === 0) return;
    for (const s of left) {
      fading.current.delete(s.key);                       // its fade asks for nothing more as it ends
      onGone(s.key);
    }
    void afterAction(client);
  }, [open, shown, onGone, client]);
  const toggle = (
    <Button kind={!open && filled.at === "needs" ? "filled" : "outlined"} size="sm" aria-expanded={open} onClick={() => onOpen(!open)} data-needs-toggle="">
      {open ? NEEDS_HIDE : NEEDS_SHOW}
    </Button>
  );
  return (
    <Section id="needs" title="Needs you" n={count} aside={toggle}>
      {open ? (
        <>
          <ul className="tn-list tn-cards">
            {drawn.length === 0 ? <li className="tn-need tn-card soft" data-none="">Nothing else needs you.</li> : null}
            {drawn.map((s) => (
              <Card key={s.key} shown={s} filled={filled.at === "need" && filled.key === s.key} fading={fading}
                    onCleared={onCleared} onGone={onGone} />
            ))}
          </ul>
          {count > NEEDS_SHOWN ? (
            <div className="tn-more">
              <Button kind="outlined" size="sm" aria-expanded={all} onClick={() => onAll(!all)}>
                {all ? `Show the first ${NEEDS_SHOWN}` : `Show all ${count}`}
              </Button>
            </div>
          ) : null}
        </>
      ) : null}
    </Section>
  );
}
