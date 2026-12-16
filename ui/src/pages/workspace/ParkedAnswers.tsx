// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Needs you's cards; The workspace, Form;
// docs/console/tonight.md and docs/console/workspace.md) and §2.7 (rule 2: a field the profile can't answer waits for
// his answer, never a guess). A parked fill's questions answered in place (the plan's §4.1, E9; issue 473), in
// Tonight's answers card and in the Form tab's Yours to do: each field the fill stopped on, read from its job
// (`GET /api/jobs/{job_id}`'s `result`), with its control (a list for a field with options, a box for a written
// question, a line for the rest), why it stopped, the part of the posting a written question refers to when the API
// sends it, a live count against the question's limit, **Draft one for me** for a question the form drafts (Redraft,
// through the Ask), and a close saved answer's "Use it here too", which keeps the wording and fills the box only on his
// click. **Save answers** sends every box he filled to `POST /api/jobs/{job_id}/answer` through the Ask, since the
// fill runs again. Typed text is his: no refresh touches it.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import type { PaidAction, PaidKind } from "../../kit/paid";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { toast } from "../../kit/Toast";
import {
  ANSWER_FIRST, DRAFT_ONE, KEPT_WORDING, PARKED_LINE, PARKED_LOADING, REDRAFT_CONFIRM, REDRAFTING, REFERS, SAVE_ANSWERS,
  USE_IT, type ParkedField, answeredWords, answersOf, draftOf, isWritten, liveCount, open, parkedFields, suggestionOf,
} from "./form";
import { type JobRead, type Read, runningOrFilling } from "./model";
import "./workspace.css";                             // its card on Tonight draws with the workspace's rules

export const CHOOSE = "Choose one";

function said(e: unknown): string {
  return e instanceof Error && e.message ? e.message : UNREACHABLE;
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
          <Button kind="outlined" paid size="sm" onClick={() => onDraft(field)} disabled={read.form.pending !== null}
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
  /** The API took his answers: the fill runs again. */
  readonly onDone?: () => void;
}

export function ParkedAnswers({ jobId, applicationId, company, read: given, onDone }: ParkedAnswersProps) {
  const heading = useId();
  const job = useQuery(queryOptions("job", { jobId }));
  // On Tonight the card reads the workspace itself, again every 3 s while a job on it runs, so a draft he asked for
  // lands in its box; the Form tab passes its own read, which does the same.
  const fetched = useQuery({ ...queryOptions("application", { applicationId: applicationId ?? 0 }),
                             refetchInterval: (q: { state: { data: Read | undefined } }) => (runningOrFilling(q.state.data) ? 3_000 : false),
                             enabled: given === undefined && applicationId !== null });
  const read = given ?? fetched.data;
  const [values, setValues] = useState<Record<string, string>>({});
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
  const fields = parkedFields(job.data as JobRead);   // `result` is open in the contract: planned.ts types it
  // Until he types in a box, its text is the current read's: his edit, else the newest draft (one Draft one for me
  // paid for lands here), else the draft the fill parked with. Typed text is his and no read replaces it.
  const valueOf = (f: ParkedField) => {
    const d = draftOf(f, read);
    return values[f.name] ?? d?.edit?.text ?? d?.text ?? f.draft ?? "";
  };
  const set = (name: string) => (v: string) => {
    setError(null);
    setValues((old) => ({ ...old, [name]: v }));
  };
  const ask = (a: Asking) => {
    setAsking(a);
    setAskOpen(true);
  };
  const save = () => {
    const answers = answersOf(Object.fromEntries(fields.map((f) => [f.name, valueOf(f)])));
    const n = Object.keys(answers).length;
    if (!n) {
      setError(ANSWER_FIRST);
      return;
    }
    ask({ action: "send-to-model", kind: "fill_application", values: { job_id: jobId }, body: { answers },
          title: `Answer and run the form fill again${whom}?`, go: SAVE_ANSWERS,
          lines: fields.filter((f) => answers[f.name]).map((f) => `${f.label}: ${answers[f.name]}`), done: answeredWords(n) });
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
          <Control field={f} read={read} value={valueOf(f)} onChange={set(f.name)} onDraft={draftOne} />
          {f.why ? <p className="xs soft" data-why="">{f.why}</p> : null}
          {read ? <WordingOffer read={read} label={f.label} onUse={set(f.name)} /> : null}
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
               if (asking.action === "send-to-model") onDone?.();
             }} />
      ) : null}
    </section>
  );
}
