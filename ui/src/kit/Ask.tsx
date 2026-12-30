// Implements docs/architecture.md §6 (Proof, the new interface: The kit, The paid question; docs/console/kit.md). The
// Ask, the one dialog for every action that calls a model (the plan's §4.9 and §12.6), and the Estimate it shows. The
// price is a range for the whole job, every pass counted, from GET /api/estimates; then "Today so far" from GET
// /api/activity's budget. Nothing is sent until its button: the request then carries the range shown as `quoted`
// (issue 410). Moment 11: once the API takes it, the dialog leaves in 150 ms, focus returns to the control that asked,
// and the after-action read of the spend goes out at once, so the frame's figure changes and flashes once the API's
// does and its meter grows over 600 ms. A refusal stays in the dialog, above its buttons, and clears on the next edit.
// In sample mode nothing is sent: the dialog closes as if taken and a toast says so. A refusal the caller takes
// (`onRefusal`, Add's matches, issue 476) closes it and is the caller's to show. A pile (issue 484) brings its own
// price, its estimate times the postings that go to the model, and sends no quote, since its route keeps none. With
// half price on (policy.day_batch, read from GET /api/settings as it opens), a kind the batch takes has two buttons, each
// with its price and its time: the main one in the batch at half price, and Now, which sends `now: true` at the full one
// (issue 2079); a route that takes no `now` has the batch's alone. With it off, one button.

import { useMutation, useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { ApiError, SAMPLE_WRITE, UNREACHABLE, inSample, send } from "../api/client";
import { queryOptions } from "../api/queries";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
import {
  PAID, type Estimate as PaidEstimate, type PaidAction, type PaidKind, type PaidRoute, type Price, type Quote, type QuoteIn, atPrice,
  buttonPrice, freeQuote, halfPriceOn, quoteOf, todayWords, withQuote,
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
  readonly price?: (estimate: PaidEstimate | undefined, at: Price) => Quote;
  /** Several jobs (issue 2079): "each" when the price is one's, "total" when it is all of theirs. */
  readonly many?: "each" | "total";
  /** The API's reply, once it took the request. */
  readonly onDone?: (reply: unknown) => void;
  /** A refusal the caller shows itself (Add's list of matches, issue 476): true takes it out of the Ask, which closes. */
  readonly onRefusal?: (refusal: ApiError) => boolean;
  readonly "data-k"?: string;
}

type Post = (method: "post", path: string, ask: { path?: object; body?: object }) => Promise<unknown>;

/** What a button sends: the quote it showed, and whether it is Now. */
interface Sending {
  readonly quoted: QuoteIn | null;
  readonly now: boolean;
}

/** The one place a paid request is sent: its route from PAID, its body with the quote shown, and `now` for Now. */
function sendPaid(action: PaidAction, values: AskProps["values"], body: object | undefined, { quoted, now }: Sending) {
  const route: PaidRoute = PAID[action];
  const quotedBody = withQuote(body, route.quotes === false ? null : quoted);
  const ask: { path?: object; body: object } = { body: now ? { ...quotedBody, now: true } : quotedBody };
  if (values !== undefined) ask.path = values;
  return (send as unknown as Post)(route.method, route.path, ask);
}

/** Whether half price is on (policy.day_batch), read while `enabled`; undefined until it is known, false when it can't be
 * read, so the question stays as it is with it off. */
export function useHalfPrice(enabled: boolean): boolean | undefined {
  const settings = useQuery({ ...queryOptions("settings"), enabled });
  if (settings.data !== undefined) return halfPriceOn(settings.data);
  return settings.error ? false : undefined;
}

/** A button with its price under its words, both in its name: "Tailor, $0.11 to $0.14, about 15 minutes". */
function PricedButton({ words, price, main, onClick, disabled }: { readonly words: string; readonly price: string;
  readonly main: boolean; readonly onClick: () => unknown; readonly disabled: boolean }) {
  return (
    <Button kind={main ? "filled" : "outlined"} paid className="ask-two" onClick={onClick} disabled={disabled}
            aria-label={price ? `${words}, ${price}` : words} {...(main ? { "data-go": "" } : { "data-now": "" })}>
      <span className="ask-words"><span>{words}</span>{price ? <span className="ask-price">{price}</span> : null}</span>
    </Button>
  );
}

export function Ask({ open, onClose, action, kind, values, body, title, lines = [], go, free, price = quoteOf, many,
                     onDone, onRefusal, "data-k": k }: AskProps) {
  const quotes = kind ?? PAID[action].kind;
  if (free === undefined && quotes === null) throw new Error(`the Ask for ${action} needs the kind whose estimate it quotes`);
  const estimates = useQuery({ ...queryOptions("estimates"), enabled: open && free === undefined });
  const activity = useQuery({ ...queryOptions("activity"), enabled: open });
  const halfOn = useHalfPrice(open && free === undefined && action !== "now");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState<Price | null>(null);   // the button pressed, while its request is out
  const mutation = useMutation({ mutationFn: (ask: Sending) => sendPaid(action, values, body, ask) });

  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  const estimate = estimates.data?.[quotes as PaidKind];
  const half = halfOn && free === undefined && estimate !== undefined ? atPrice(estimate, "half") : undefined;
  const full = estimate !== undefined && (half !== undefined || action === "now") ? atPrice(estimate, "full") : estimate;
  const fullQuote = price(full, "full");
  let quote: Quote;
  if (free !== undefined) quote = freeQuote(free);
  else if (estimates.data === undefined && estimates.error) quote = { figure: "", line: estimates.error.message, quoted: null };
  else if (half !== undefined) {
    const inBatch = price(half, "half");
    quote = { ...inBatch, line: `At half price, in a batch. ${inBatch.line}` };
  } else quote = fullQuote;
  const waiting = free === undefined && ((estimates.data === undefined && !estimates.error)
    || (action !== "now" && halfOn === undefined));
  const two = half !== undefined && (PAID[action] as PaidRoute).now !== false;
  const shown = quote.note === undefined ? quote : { ...quote, line: `${quote.line} ${quote.note}` };

  const confirm = async (at: Price) => {
    if (sending !== null) return;
    setError(null);
    setSending(at);
    try {
      const reply = await mutation.mutateAsync(two && at === "full" ? { quoted: fullQuote.quoted, now: true }
        : { quoted: quote.quoted, now: false });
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
    } finally {
      setSending(null);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} title={title} error={error} onEdit={() => setError(null)} data-k={k ?? "ask"}
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                {half !== undefined && !waiting ? (
                  <PricedButton words={go} price={buttonPrice(quote, half.seconds, "half", many)} main
                                onClick={() => confirm("half")} disabled={sending === "full"} />
                ) : <Button kind="filled" paid={free === undefined} waiting={waiting} onClick={() => confirm("half")} data-go="">{go}</Button>}
                {two && !waiting ? (
                  <PricedButton words="Now" price={buttonPrice(fullQuote, full?.seconds ?? null, "full", many)} main={false}
                                onClick={() => confirm("full")} disabled={sending === "half"} />
                ) : null}
              </>
            )}>
      {lines.map((line, i) => <p key={i} className="dlg-line">{line}</p>)}
      <Estimate quote={shown} today={todayWords(activity.data?.budget)} />
      {two && fullQuote.note !== undefined && fullQuote.note !== quote.note
        ? <p className="dlg-line" data-now-note="">{`Now: ${fullQuote.note}`}</p> : null}
    </Dialog>
  );
}
