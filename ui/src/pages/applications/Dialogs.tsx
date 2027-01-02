// Implements docs/architecture.md §6 (Proof, the new interface: Applications; docs/console/applications.md). The
// Applications page's dialogs, each on the kit's Dialog (the plan's §4.5, §17.6): Outcome, "Where it stands" and
// "Changed on"; Change the sent date; Record as sent, its date and How it went out preselected from what Proof knows,
// with why; and the questions asked first, Delete this note? and "It wasn't sent after all". An empty field is refused
// in its own words before anything is sent; a refusal shows above the buttons and clears on the user's next edit.

import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { ApiError, SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Chip } from "../../kit/Chip";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { toast } from "../../kit/Toast";
import { today } from "../tonight/rows";
import {
  type AppRow, CALLS, EMPTY, OUTCOMES, type Outcome, RECORD_LINE, type SentCall, TOASTS, dateValue, markOf, markedWords,
  newlyMarked, noChange, outcomeDay, preselect, recordedNothing, recordedWords, undoRestores,
} from "./model";

export function said(e: unknown): string {
  return e instanceof Error ? e.message : UNREACHABLE;
}

/** A day field, at most today and, with `min`, never before it: the browser's own date control, in the kit's field. */
export function DateField({ label, value, onChange, error, min }: {
  readonly label: string; readonly value: string; readonly onChange: (value: string) => void;
  readonly error?: string | null; readonly min?: string | undefined;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" type="date" value={value} min={min} max={today()} aria-invalid={error ? true : undefined}
             aria-describedby={error ? `${id}-error` : undefined} onChange={(event) => onChange(event.target.value)} />
      {error ? <span className="error" id={`${id}-error`}>{error}</span> : null}
    </div>
  );
}

/** What a dialog's write does with the API's answer: the row it redrew, or a sentence for the dialog's error line. */
export type Wrote = (row: AppRow) => void;

/** A write from a dialog: its reply, or its refusal as a sentence; sample mode closes and says nothing was sent. */
export async function attempt<T>(go: () => Promise<T>): Promise<{ ok: true; reply: T } | { ok: false; said: string; sample: boolean; maybe: boolean }> {
  try {
    return { ok: true, reply: await go() };
  } catch (e) {
    return { ok: false, said: said(e), sample: said(e) === SAMPLE_WRITE,
             maybe: e instanceof ApiError && e.maybeDone };
  }
}

// --------------------------------------------------------------- Outcome

export function OutcomeDialog({ row, open, onClose, wrote, undo }: {
  readonly row: AppRow; readonly open: boolean; readonly onClose: () => void; readonly wrote: Wrote;
  /** The toast's Undo after an application is turned down here (issue 2518). */
  readonly undo: (row: AppRow) => void;
}) {
  const [outcome, setOutcome] = useState<Outcome>(row.outcome);
  const [day, setDay] = useState(outcomeDay(row, row.outcome, today()));
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setOutcome(row.outcome);
    setDay(outcomeDay(row, row.outcome, today()));
    setError(null);
  }, [open]);                                           // the dialog's values start over each time it opens
  const save = async () => {
    if (!day) {
      setError(EMPTY.changed);
      return;
    }
    const got = await attempt(() => send("patch", "/api/applications/{application_id}", {
      path: { application_id: row.id }, body: { outcome, date: day } }) as Promise<AppRow>);
    if (!got.ok) {
      if (got.sample) {
        onClose();
        toast(SAMPLE_WRITE);
      } else setError(got.said);
      return;
    }
    onClose();
    wrote(got.reply);
    const { reply } = got;
    if (outcome === "turned_down" && newlyMarked(markOf(row), reply)) {
      toast(markedWords([row], 1), undoRestores(row, reply) ? { undo: true, action: { label: "Undo", run: () => undo(reply) } } : {});
    } else toast(recordedNothing(row, reply, outcome) ? noChange(outcome) : TOASTS.outcomeSaved);
  };
  return (
    <Dialog open={open} onClose={onClose} title={`Outcome: ${row.company ?? "this application"}`} error={error}
            onEdit={() => setError(null)} data-k="outcome"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">Save the outcome</Button>
              </>
            )}>
      <Field as="select" label="Where it stands" value={outcome} onChange={(v) => {
               if (day === outcomeDay(row, outcome, today())) setDay(outcomeDay(row, v as Outcome, today()));   // a day the user typed stays
               setOutcome(v as Outcome);
             }}
             options={OUTCOMES.map(([value, label]) => ({ value, label }))} />
      <DateField label="Changed on" value={day} onChange={setDay} />
    </Dialog>
  );
}

// --------------------------------------------------------------- Change the sent date

export function SentDateDialog({ row, open, onClose, wrote }: {
  readonly row: AppRow; readonly open: boolean; readonly onClose: () => void; readonly wrote: Wrote;
}) {
  const [day, setDay] = useState(dateValue(row.submitted_at));
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setDay(dateValue(row.submitted_at));
    setError(null);
  }, [open]);
  const save = async () => {
    if (!day) {
      setError(EMPTY.sent);
      return;
    }
    const got = await attempt(() => send("patch", "/api/applications/{application_id}/sent", {
      path: { application_id: row.id }, body: { date: day } }) as Promise<AppRow>);
    if (!got.ok) {
      if (got.sample) {
        onClose();
        toast(SAMPLE_WRITE);
      } else setError(got.said);
      return;
    }
    onClose();
    wrote(got.reply);
    toast(TOASTS.dateChanged);
  };
  return (
    <Dialog open={open} onClose={onClose} title={`Change the sent date: ${row.company ?? "this application"}`}
            error={error} onEdit={() => setError(null)} data-k="sent-date"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">Change date</Button>
              </>
            )}>
      <DateField label="Sent on" value={day} onChange={setDay} />
    </Dialog>
  );
}

// --------------------------------------------------------------- How it went out, as chips

export function CallChips({ value, onChoose, label = "How it went out" }: {
  readonly value: SentCall | null; readonly onChoose: (call: SentCall | null) => unknown; readonly label?: string;
}) {
  return (
    <div className="chips" role="group" aria-label={label} data-calls="">
      {CALLS.map(([key, words]) => (
        <Chip key={key} pressed={value === key} onPress={(pressed) => void onChoose(pressed ? key : null)}>{words}</Chip>
      ))}
    </div>
  );
}

// --------------------------------------------------------------- Record as sent

export function RecordDialog({ row, open, onClose, wrote, unsend }: {
  readonly row: AppRow; readonly open: boolean; readonly onClose: () => void; readonly wrote: Wrote;
  readonly unsend: (row: AppRow) => void;
}) {
  const cost = useQuery({ ...queryOptions("cost", { applicationId: row.id }), enabled: open });
  const guess = preselect(cost.data, cost.data === undefined && cost.error ? cost.error.message : null);
  const [day, setDay] = useState(today());
  const [call, setCall] = useState<SentCall | null>(null);
  const [touched, setTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { refetch } = cost;
  useEffect(() => {
    if (!open) return;
    setDay(today());
    setTouched(false);
    setCall(null);
    setError(null);
    void refetch();                                       // what ran on the page is read each time the dialog opens
  }, [open, refetch]);
  const chosen = touched ? call : guess.call;
  const save = async () => {
    if (!day) {
      setError(EMPTY.sent);
      return;
    }
    const got = await attempt(() => send("post", "/api/applications/{application_id}/sent", {
      path: { application_id: row.id }, body: { date: day } }) as Promise<AppRow>);
    if (!got.ok) {
      if (got.sample) {
        onClose();
        toast(SAMPLE_WRITE);
      } else setError(got.said);
      return;
    }
    let sent = got.reply;
    let refused: string | null = null;
    if (chosen !== null) {
      const how = await attempt(() => send("put", "/api/applications/{application_id}/call", {
        path: { application_id: row.id }, body: { call: chosen } }) as Promise<AppRow>);
      if (how.ok) sent = how.reply;
      else refused = how.maybe ? `How it went out: ${how.said}` : `How it went out wasn't saved: ${how.said}`;
    }
    onClose();
    wrote(sent);
    if (refused !== null) toast(`${recordedWords(row.company)} ${refused}`);
    else toast(recordedWords(row.company), { undo: true, action: { label: "It wasn't sent", run: () => unsend(sent) } });
  };
  return (
    <Dialog open={open} onClose={onClose} title={`Record as sent: ${row.company ?? "this application"}`} error={error}
            onEdit={() => setError(null)} data-k="record"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">Record as sent</Button>
              </>
            )}>
      <p className="dlg-line">{row.title ? `${row.title}. ${RECORD_LINE}` : RECORD_LINE}</p>
      <DateField label="Sent on" value={day} onChange={setDay} />
      <div className="field" data-record-call="">
        <span className="ap-label">How it went out</span>
        <CallChips value={chosen} onChoose={(c) => { setTouched(true); setCall(c); }} />
        <span className="hint" data-why="">{guess.why}</span>
      </div>
    </Dialog>
  );
}

// --------------------------------------------------------------- a question asked first

export function Question({ open, onClose, title, lines, go, danger = false, run, "data-k": k }: {
  readonly open: boolean; readonly onClose: () => void; readonly title: string; readonly lines: readonly string[];
  readonly go: string; readonly danger?: boolean; readonly run: () => Promise<string | null>; readonly "data-k"?: string;
}) {
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) setError(null);
  }, [open]);
  const yes = async () => {
    const refused = await run();
    if (refused === null) onClose();
    else setError(refused);
  };
  return (
    <Dialog open={open} onClose={onClose} title={title} error={error} onEdit={() => setError(null)} data-k={k ?? "question"}
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>{danger ? "Keep it" : "Not now"}</Button>
                <Button kind={danger ? "danger" : "filled"} onClick={yes} data-go="">{go}</Button>
              </>
            )}>
      {lines.map((line) => <p key={line} className="dlg-line">{line}</p>)}
    </Dialog>
  );
}
