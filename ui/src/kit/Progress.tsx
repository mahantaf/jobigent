// Implements docs/architecture.md §6 (Proof, the new interface: The kit, Progress and loading; docs/console/progress.md).
// The plan's §4.15, one rule: progress is honest. A bar shows an amount only when the API gave one; otherwise it moves
// with no amount and a sentence says what is happening, never a percentage. Every bar is `role="progressbar"`, with
// `aria-valuenow` only when it has an amount. A job with known steps: Segments ("Tailoring, pass 2 of 3", moment 23)
// or a bar with its amount in words ("11 of 22 fields", "Round 2 of 3 batches. 41 of about 150 postings read.",
// "12 of 39 read"), each step easing to the next, and the last turning into the result in place (Job). The words for
// a tailor, a night and a fill come from the API's own numbers (issue 457), and from nothing else. Under reduced
// motion a moving bar is still and half-tone (§7.2).

import type { ReactNode } from "react";
import type { components } from "../api/schema";
import "./progress.css";

type Schemas = components["schemas"];

/** An amount the API gave: how many of how many. */
export interface Amount {
  readonly now: number;
  readonly of: number;
}

export interface BarProps {
  /** What the bar is for, read out as its name. */
  readonly label: string;
  /** Its amount; without one the bar moves and says nothing of how far it is. */
  readonly amount?: Amount | null;
  /** The amount in words, read out in place of the number ("41 of about 150 postings read"). */
  readonly words?: string;
}

function clamp(amount: Amount): Amount {
  const of = Math.max(0, amount.of);
  return { now: Math.min(Math.max(0, amount.now), of), of };
}

/** A bar: with an amount, filled that far and read out with it; without one, moving, with no `aria-valuenow`. */
export function Bar({ label, amount, words }: BarProps) {
  if (amount && amount.of > 0) {
    const { now, of } = clamp(amount);
    return (
      <div className="pbar det" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={of}
           aria-valuenow={now} aria-valuetext={words} data-amount="">
        <i style={{ width: `${(now / of) * 100}%` }} />
      </div>
    );
  }
  return (
    <div className="pbar" role="progressbar" aria-label={label}>
      <i />
    </div>
  );
}

export interface SegmentsProps {
  readonly label: string;
  /** The step now, from 1, and how many there are. */
  readonly now: number;
  readonly of: number;
  readonly words?: string;
}

/** Segments, one a step: the steps before done, the one now marked, the rest still to come (moment 23). */
export function Segments({ label, now, of, words }: SegmentsProps) {
  const count = Math.max(1, Math.floor(of));
  const at = Math.min(Math.max(1, Math.floor(now)), count);
  return (
    <span className="segs" role="progressbar" aria-label={label} aria-valuemin={1} aria-valuemax={count}
          aria-valuenow={at} aria-valuetext={words ?? `${at} of ${count}`} data-amount="">
      {Array.from({ length: count }, (_, i) => (
        <i key={i} className={i + 1 < at ? "done" : i + 1 === at ? "now" : undefined} />
      ))}
    </span>
  );
}

/** A job's progress as the bars draw it: its words, and its steps or its amount when the API gave them. */
export interface Progress {
  readonly words: string;
  readonly label: string;
  readonly shape: "segments" | "bar";
  readonly amount: Amount | null;
}

/** A running tailor (a running job or a page's job): "Tailoring, pass 2 of 3" as segments while the API gives its
 * pass and passes (issue 457, B22); before then "Tailoring the page." on a moving bar. */
export function tailorProgress(job: Pick<Schemas["RunningJob"], "pass" | "passes">): Progress {
  const { pass, passes } = job;
  if (typeof pass === "number" && typeof passes === "number" && passes > 0 && pass >= 1) {
    return { words: `Tailoring, pass ${Math.min(pass, passes)} of ${passes}`, label: "Tailoring", shape: "segments",
             amount: { now: Math.min(pass, passes), of: passes } };
  }
  return { words: "Tailoring the page.", label: "Tailoring", shape: "bar", amount: null };
}

function money(dollars: number): string {
  return `$${dollars.toFixed(2)}`;
}

/** Tonight's run (`GET /api/nightly`'s `tonight`, issue 457, B23): "Round 2 of 3 batches. 41 of about 150 postings
 * read. $2.74 of $10.00 spent.", the bar being the postings read of those the budget can reach; no time is promised.
 * Before the API gives the counts, "Tonight's run is on." on a moving bar. */
export function nightProgress(tonight: Pick<Schemas["NightlyTonight"], "round" | "rounds" | "read" | "to_read" | "spent" | "budget">): Progress {
  const { round, rounds, read, to_read: toRead, spent, budget } = tonight;
  const parts: string[] = [];
  if (typeof round === "number" && typeof rounds === "number" && rounds > 0) parts.push(`Round ${round} of ${rounds} batches.`);
  const counted = typeof read === "number" && typeof toRead === "number" && toRead > 0;
  if (counted) parts.push(`${read} of about ${toRead} postings read.`);
  if (typeof spent === "number") parts.push(budget === null ? `${money(spent)} spent.` : `${money(spent)} of ${money(budget)} spent.`);
  if (!counted) parts.unshift("Tonight's run is on.");
  return { words: parts.join(" "), label: "Postings read tonight", shape: "bar",
           amount: counted ? { now: read, of: toRead } : null };
}

/** A fill on the server (the application's `submit` view, issue 457, B24): "Filling the form on the server: 11 of
 * 22 fields" once the form's fields are known; before then "Filling the form on the server." on a moving bar. */
export function fillProgress(submit: Pick<Schemas["SubmitView"], "filled" | "fields">): Progress {
  const { filled, fields } = submit;
  if (typeof filled === "number" && typeof fields === "number" && fields > 0) {
    return { words: `Filling the form on the server: ${Math.min(filled, fields)} of ${fields} fields`, label: "Fields filled",
             shape: "bar", amount: { now: Math.min(filled, fields), of: fields } };
  }
  return { words: "Filling the form on the server.", label: "Fields filled", shape: "bar", amount: null };
}

/** A pile sent to the model from the user's click: "12 of 39 read". */
export function pileProgress(read: number, of: number): Progress {
  return { words: `${read} of ${of} read`, label: "Read", shape: "bar", amount: { now: read, of } };
}

/** A job whose steps aren't known (a review, one triage, a poll, a company search, a link being fetched): a moving
 * bar and its sentence. */
export function unknownProgress(words: string, label = words): Progress {
  return { words, label, shape: "bar", amount: null };
}

export interface JobProps {
  /** Its progress while it runs; null once it is done. */
  readonly progress: Progress | null;
  /** What shows in its place once it is done. */
  readonly result?: ReactNode;
}

/** A job: its words, read out as they change, over its segments or its bar; when it is done its result takes the
 * same place, fading in (§4.15, "The last step turns into the result, in place"). */
export function Job({ progress, result }: JobProps) {
  if (progress === null) {
    return <div className="job done" data-job="done"><div className="job-result">{result}</div></div>;
  }
  const { words, label, shape, amount } = progress;
  return (
    <div className="job" data-job="running">
      <p className="job-words" aria-live="polite">{words}</p>
      {shape === "segments" && amount
        ? <Segments label={label} now={amount.now} of={amount.of} words={words} />
        : <Bar label={label} amount={amount} words={words} />}
    </div>
  );
}
