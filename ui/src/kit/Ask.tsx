// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md). The
// Ask, the one dialog for every action that calls a model (the plan's §4.9 and §12.6), and the Estimate it shows. The
// price is a range for the whole job, every pass counted, from GET /api/estimates; then "Today so far" from GET
// /api/activity's budget. Nothing is sent until its button: the request then carries the range shown as `quoted`
// (issue 410). Moment 11: once the API takes it, the dialog leaves in 150 ms, focus returns to the control that asked,
// and the after-action read of the spend goes out at once, so the frame's figure changes and flashes once the API's
// does and its meter grows over 600 ms. A refusal stays in the dialog, above its buttons, and clears on the next edit.
// In sample mode nothing is sent: the dialog closes as if taken and a toast says so. A refusal the caller takes
// (`onRefusal`, Add's matches, issue 476) closes it and is the caller's to show. A pile (issue 484) brings its own
// price, its estimate times the postings that go to the model, and sends no quote, since its route keeps none.

import { useMutation, useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { ApiError, SAMPLE_WRITE, UNREACHABLE, inSample, send } from "../api/client";
import { queryOptions } from "../api/queries";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
import {
  PAID, type Estimate as PaidEstimate, type PaidAction, type PaidKind, type PaidRoute, type Quote, type QuoteIn, freeQuote,
  quoteOf, todayWords, withQuote,
} from "./paid";
import { toast } from "./Toast";
import "./overlays.css";

export interface EstimateProps {
  readonly quote: Quote;
  /** "Today so far: $3.18 of $10.00.", or null before the spend is known. */
  readonly today: string | null;
}

/** The estimate line: the price large, the sentence under it, the day's spend under that. */
export function Estimate({ quote, today }: EstimateProps) {
  return (
    <div className="estimate" data-estimate="">
      {quote.figure !== "" && <span className="est-cost" data-figure="">{quote.figure}</span>}
      <span className="est-words">
        {quote.line !== "" && <span data-line="">{quote.line}</span>}
        {today !== null && <span className="est-today" data-today="">{today}</span>}
      </span>
    </div>
  );
}

export interface AskProps {
  readonly open: boolean;
  readonly onClose: () => void;
  /** The action whose route it sends to (paid.ts's PAID). */
  readonly action: PaidAction;
  /** Whose estimate it quotes, when not the action's own (Ask for fixes quotes review_fixes). */
  readonly kind?: PaidKind;
  /** The route's path values, as {posting_id: 12}. */
  readonly values?: Readonly<Record<string, string | number>>;
  /** The request's body, less `quoted`, which the Ask adds. */
  readonly body?: object;
  /** The question, as "Tailor a page for Ramp?". */
  readonly title: string;
  /** What it does, a sentence a line, above the price. */
  readonly lines?: readonly ReactNode[];
  /** The button's words, as "Tailor". */
  readonly go: string;
  /** A free run: why it costs nothing. No estimate is read and no quote is sent. */
  readonly free?: string;
  /** The price from the kind's estimate, when it isn't one job's: a pile's, the estimate times the postings that go to
   * the model (issue 484). Its `quoted` is what the request sends, null for a route that keeps none. */
  readonly price?: (estimate: PaidEstimate | undefined) => Quote;
  /** The API's reply, once it took the request. */
  readonly onDone?: (reply: unknown) => void;
  /** A refusal the caller shows itself (Add's list of matches, issue 476): true takes it out of the Ask, which closes. */
  readonly onRefusal?: (refusal: ApiError) => boolean;
  readonly "data-k"?: string;
}

type Post = (method: "post", path: string, ask: { path?: object; body?: object }) => Promise<unknown>;

/** The one place a paid request is sent: its route from PAID, its body with the quote shown. */
function sendPaid(action: PaidAction, values: AskProps["values"], body: object | undefined, quoted: QuoteIn | null) {
  const route: PaidRoute = PAID[action];
  const ask: { path?: object; body: object } = { body: withQuote(body, route.quotes === false ? null : quoted) };
  if (values !== undefined) ask.path = values;
  return (send as unknown as Post)(route.method, route.path, ask);
}

export function Ask({ open, onClose, action, kind, values, body, title, lines = [], go, free, price = quoteOf, onDone,
                     onRefusal, "data-k": k }: AskProps) {
  const quotes = kind ?? PAID[action].kind;
  if (free === undefined && quotes === null) throw new Error(`the Ask for ${action} needs the kind whose estimate it quotes`);
  const estimates = useQuery({ ...queryOptions("estimates"), enabled: open && free === undefined });
  const activity = useQuery({ ...queryOptions("activity"), enabled: open });
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({ mutationFn: (quoted: QuoteIn | null) => sendPaid(action, values, body, quoted) });

  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  let quote: Quote;
  if (free !== undefined) quote = freeQuote(free);
  else if (estimates.data === undefined && estimates.error) quote = { figure: "", line: estimates.error.message, quoted: null };
  else quote = price(estimates.data?.[quotes as PaidKind]);
  const waiting = free === undefined && estimates.data === undefined && !estimates.error;

  const confirm = async () => {
    setError(null);
    try {
      const reply = await mutation.mutateAsync(quote.quoted);
      onClose();
      onDone?.(reply);
    } catch (e) {
      if (e instanceof ApiError && e.message === SAMPLE_WRITE && inSample()) {
        onClose();
        toast(SAMPLE_WRITE);
        return;
      }
      if (e instanceof ApiError && onRefusal?.(e)) {
        onClose();
        return;
      }
      setError(e instanceof Error ? e.message : UNREACHABLE);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} title={title} error={error} onEdit={() => setError(null)} data-k={k ?? "ask"}
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" paid={free === undefined} waiting={waiting} onClick={confirm} data-go="">{go}</Button>
              </>
            )}>
      {lines.map((line, i) => <p key={i} className="dlg-line">{line}</p>)}
      <Estimate quote={quote} today={todayWords(activity.data?.budget)} />
    </Dialog>
  );
}
