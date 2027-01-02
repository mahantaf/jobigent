// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards; The workspace, Form;
// docs/console/tonight.md and docs/console/workspace.md) and §2.7 (rule 2: a field the profile can't answer waits for
// the user's answer, never a guess). A parked fill's questions answered in place (the plan's §4.1, E9; issue 473), in
// Tonight's answers card and in the Form tab's Yours to do: each field the fill stopped on, read from its job
// (`GET /api/jobs/{job_id}`'s `result`), with its control (a list for a field with options, a box for a written
// question, a line for the rest), why it stopped, the part of the posting a written question refers to when the API
// sends it, a live count against the question's limit, **Draft one for me** for a question the form drafts (Redraft,
// through the Ask), and a close saved answer's "Use it here too", which keeps the wording and fills the box only on the user's
// click. **Save answers** sends every box the user filled to `POST /api/jobs/{job_id}/answer` through the Ask, since the
// fill runs again. Typed text is the user's: no refresh touches it, and what the user hasn't saved is kept in this browser
// (issue 2368): `useKept` and `Unsaved`, which every box of the Form tab uses, are here.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, useSyncExternalStore } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import type { PaidAction, PaidKind } from "../../kit/paid";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Fold } from "../../kit/Fold";
import { toast } from "../../kit/Toast";
import {
  ANSWER_FIRST, CANCEL_TEXT, CHANGED_SINCE, DRAFT_ONE, KEPT_WORDING, NOT_SAVED, PARKED_LINE, PARKED_LOADING, REDRAFT_CONFIRM,
  REDRAFTING, REFERS, SAVE_ANSWERS, USE_IT, type KeptScope, type ParkedField, answerBox, answeredWords, answersOf, draftOf,
  dropKept, held, isWritten, keptOf, keptVersion, liveCount, open, parkedFields, savedKept, suggestionOf, typeKept, watchKept,
} from "./form";
import { type Read, runningOrFilling } from "./model";
import "./workspace.css";                             // its card on Tonight draws with the workspace's rules

export const CHOOSE = "Choose one";

function said(e: unknown): string {
  return e instanceof Error && e.message ? e.message : UNREACHABLE;
}

/** One box's text (issue 2368): what the user typed and didn't save, kept in this browser, else `server`'s, which a refresh
 * may change. `now` is what the box holds with nothing unsaved: the text just saved until the read that holds it. */
export function useKept(scope: KeptScope, box: string, server: string) {
  useSyncExternalStore(watchKept, keptVersion);
  const [saved, setSaved] = useState<{ text: string; over: string } | null>(null);
  useEffect(() => {
    if (saved !== null && saved.over !== server) setSaved(null);
  }, [saved, server]);
  const now = saved !== null && saved.over === server ? saved.text : server;
  const text = keptOf(scope, box)?.text ?? now;
  return {
    text, now, unsaved: text !== now,
    type: (v: string) => typeKept(scope, box, v, now),
    /** The API took `v` as this box's saved answer. */
    save: (v: string) => {
      savedKept(scope, box, v);
      setSaved({ text: v, over: server });
    },
    drop: () => dropKept(scope, box),
  };
}

/** Under a box with unsaved text: "Not saved yet.", Cancel, which puts back what the box held, and, when that changed
 * since the user began, the text it holds now, folded. `ready`: the read `now` comes from has landed. `onCancel`: what goes
 * with the text on Cancel, as a tick kept with it (issue 2392). */
export function Unsaved({ scope, box, now, label, ready = true, onCancel }: {
  readonly scope: KeptScope; readonly box: string; readonly now: string; readonly label: string; readonly ready?: boolean;
  readonly onCancel?: () => void;
}) {
  const cancel = () => {
    dropKept(scope, box);
    onCancel?.();
  };
  useSyncExternalStore(watchKept, keptVersion);
  const kept = keptOf(scope, box);
  const same = ready && kept !== null && kept.text === now;
  useEffect(() => {
    if (same) dropKept(scope, box);                   // saved elsewhere: nothing of it is unsaved
  }, [same, scope, box]);
  if (kept === null || same) return null;
  return (
    <>
      <div className="ws-row xs" data-unsaved="">
        <span>{NOT_SAVED}</span>
        <Button kind="quiet" size="sm" onClick={cancel} aria-label={`${CANCEL_TEXT}: ${label}`}
                data-cancel-text="">{CANCEL_TEXT}</Button>
      </div>
      {ready && kept.base !== now && now.trim() ? (
        <div data-changed="">
          <Fold summary={CHANGED_SINCE}><div className="ws-answer">{now}</div></Fold>
        </div>
      ) : null}
    </>
  );
}

interface Asking {
  readonly action: PaidAction;
  readonly kind?: PaidKind;
  readonly values: Record<string, number>;
  readonly body: object;
  readonly title: string;
  readonly go: string;
  readonly lines: string[];
  readonly done: string;
  /** For Save answers: the boxes it sends and their texts, by field, as they were then. */
  readonly sent?: { readonly fields: readonly ParkedField[]; readonly values: Readonly<Record<string, string>> };
}

/** A close saved answer, offered under a question with no answer: its sentence and Use it here too, which keeps the
 * wording (POST /api/answers/{answer_id}/wordings) and, with `onUse`, puts the answer in the question's box. Never
 * applied without the click; nothing on a sent or closed form. */
export function WordingOffer({ read, label, onUse }: { readonly read: Pick<Read, "form">; readonly label: string;
                                                      readonly onUse?: (answer: string) => void }) {
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [kept, setKept] = useState(false);
  const offer = suggestionOf(read, label)?.suggestion ?? null;
  if (offer === null || !open(read)) return null;
  const use = async () => {
    setError(null);
    try {
      await send("post", "/api/answers/{answer_id}/wordings",
                 { path: { answer_id: offer.answer_id }, body: { wording: offer.wording } });
    } catch (e) {
      if (said(e) === SAMPLE_WRITE) toast(SAMPLE_WRITE);
      else setError(said(e));
      return;
    }
    setKept(true);
    if (onUse && offer.answer) onUse(offer.answer);
    toast(KEPT_WORDING);
    void afterAction(client);
  };
  return (
    <div className="ws-offer" data-offer={offer.answer_id}>
      <p className="xs">{offer.said}</p>
      {offer.answer ? <p className="ws-answer xs" data-offer-answer="">{offer.answer}</p> : null}
      <div className="ws-row">
        <Button kind="tonal" size="sm" onClick={use} disabled={kept} data-use-it="">{USE_IT}</Button>
        {error ? <span className="xs ws-said stop" role="alert">{error}</span> : null}
      </div>
    </div>
  );
}

/** One field's control: a list for options, a box with its live count for a written question, else a line. */
function Control({ field, read, value, onChange, onDraft }: {
  readonly field: ParkedField; readonly read: Read | undefined; readonly value: string;
  readonly onChange: (v: string) => void; readonly onDraft: (field: ParkedField) => void;
}) {
  const options = field.options ?? [];
  if (options.length) {
    return (
      <Field as="select" label={field.label} value={value} onChange={onChange}
             options={[{ value: "", label: CHOOSE }, ...options.map((o) => ({ value: o, label: o }))]} />
    );
  }
  if (!isWritten(field, read)) return <Field label={field.label} value={value} onChange={onChange} />;
  const draft = draftOf(field, read);
  const count = liveCount(value, draft?.limit);
  return (
    <>
      {field.refers ? <blockquote className="ws-refers xs" data-refers=""><b>{REFERS}</b> {field.refers}</blockquote> : null}
      <Field as="textarea" label={field.label} value={value} onChange={onChange} rows={5} />
      <div className="ws-row xs soft">
        <span data-count="" data-over={count.over ? "" : undefined} aria-live="polite">{count.said}</span>
        {draft && read && open(read) ? (
          <Button kind="outlined" paid size="sm" onClick={() => onDraft(field)} disabled={held(read)}
                  data-draft-one="">{DRAFT_ONE}</Button>
        ) : null}
      </div>
    </>
  );
}

export interface ParkedAnswersProps {
  readonly jobId: number;
  readonly applicationId: number | null;
  readonly company: string | null;
  /** The workspace's read when the caller holds it (the Form tab); else it is read here, for the limits and the close
   * wordings. */
  readonly read?: Read;
  /** The API took the user's answers: the fill runs again. */
  readonly onDone?: () => void;
}

export function ParkedAnswers({ jobId, applicationId, company, read: given, onDone }: ParkedAnswersProps) {
  const heading = useId();
  const job = useQuery(queryOptions("job", { jobId }));
  // On Tonight the card reads the workspace itself, again every 3 s while a job on it runs, so a draft the user asked for
  // lands in its box; the Form tab passes its own read, which does the same.
  const fetched = useQuery({ ...queryOptions("application", { applicationId: applicationId ?? 0 }),
                             refetchInterval: (q: { state: { data: Read | undefined } }) => (runningOrFilling(q.state.data) ? 3_000 : false),
                             enabled: given === undefined && applicationId !== null });
  const read = given ?? fetched.data;
  useSyncExternalStore(watchKept, keptVersion);
  const scope: KeptScope = applicationId ?? `job-${jobId}`;
  const [sent, setSent] = useState<Readonly<Record<string, string>>>({});     // what Save answers sent, until the job is read again
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [askOpen, setAskOpen] = useState(false);
  const whom = company ? ` for ${company}` : "";

  if (job.data === undefined) {
    if (job.error) {
      return (
        <div className="ws-parked" data-parked={jobId}>
          <p className="ws-said stop">{said(job.error)}</p>
          <Button kind="outlined" size="sm" onClick={() => void job.refetch()}>Try again</Button>
        </div>
      );
    }
    return <p className="ws-parked soft" data-parked={jobId} role="status">{PARKED_LOADING}</p>;
  }
  const fields = parkedFields(job.data);
  // Until the user types in a box, its text is the current read's: the user's edit, else the newest draft (one Draft one for me
  // paid for lands here), else the draft the fill parked with. Typed text is the user's, kept until saved, and no read replaces it.
  const nowOf = (f: ParkedField) => {
    const d = draftOf(f, read);
    return sent[f.name] ?? d?.edit?.text ?? d?.text ?? f.draft ?? "";
  };
  const valueOf = (f: ParkedField) => keptOf(scope, answerBox(f))?.text ?? nowOf(f);
  const set = (f: ParkedField) => (v: string) => {
    setError(null);
    typeKept(scope, answerBox(f), v, nowOf(f));
  };
  const ask = (a: Asking) => {
    setAsking(a);
    setAskOpen(true);
  };
  const save = () => {
    const values = Object.fromEntries(fields.map((f) => [f.name, valueOf(f)]));
    const answers = answersOf(values);
    const n = Object.keys(answers).length;
    if (!n) {
      setError(ANSWER_FIRST);
      return;
    }
    ask({ action: "send-to-model", kind: "fill_application", values: { job_id: jobId }, body: { answers },
          title: `Answer and run the form fill again${whom}?`, go: SAVE_ANSWERS,
          lines: fields.filter((f) => answers[f.name]).map((f) => `${f.label}: ${answers[f.name]}`), done: answeredWords(n),
          sent: { fields, values } });
  };
  const draftOne = (f: ParkedField) => {
    const d = read ? draftOf(f, read) : null;
    if (!d || applicationId === null) return;
    ask({ action: "redraft", values: { application_id: applicationId }, body: { key: f.name, note: "", replace_edit: !!d.edit },
          title: `Draft "${f.label}"${whom}?`, go: "Draft",
          lines: [REDRAFT_CONFIRM, ...(d.redraft_said ? [d.redraft_said] : [])], done: REDRAFTING });
  };

  return (
    <section className="ws-parked" data-parked={jobId} aria-labelledby={heading}>
      <p id={heading} className="xs soft">{PARKED_LINE}</p>
      {fields.map((f) => (
        <div key={f.name} className="ws-q ws-yours" data-field={f.name}>
          <Control field={f} read={read} value={valueOf(f)} onChange={set(f)} onDraft={draftOne} />
          <Unsaved scope={scope} box={answerBox(f)} now={nowOf(f)} label={f.label}
                   ready={applicationId === null || read !== undefined} />
          {f.why ? <p className="xs soft" data-why="">{f.why}</p> : null}
          {read ? <WordingOffer read={read} label={f.label} onUse={set(f)} /> : null}
        </div>
      ))}
      <div className="ws-row">
        <Button kind="filled" size="sm" onClick={save} data-save-answers="">{SAVE_ANSWERS}</Button>
        {error ? <span className="xs ws-said stop" role="alert" data-answer-error="">{error}</span> : null}
      </div>
      {asking !== null ? (
        <Ask open={askOpen} onClose={() => setAskOpen(false)} action={asking.action}
             {...(asking.kind ? { kind: asking.kind } : {})} values={asking.values} body={asking.body}
             title={asking.title} go={asking.go} lines={asking.lines} data-k="ask"
             onDone={() => {
               toast(asking.done);
               if (asking.sent) {
                 for (const f of asking.sent.fields) savedKept(scope, answerBox(f), asking.sent.values[f.name] ?? "");
                 setSent(asking.sent.values);
               }
               if (asking.action === "send-to-model") onDone?.();
             }} />
      ) : null}
    </section>
  );
}
