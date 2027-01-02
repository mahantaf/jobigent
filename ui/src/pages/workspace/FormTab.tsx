// Implements docs/architecture.md §2.6 (The form questions, The writer's marks), §2.7 (rule 2: an answer comes from the user's
// profile, the user's saved answers or the user's own words) and §6 (Proof, the new interface: The workspace, Form;
// docs/console/workspace.md). The Form tab in the plan's order (§4.3, §17.3; issues 713 and 473): YC's standard
// question first, above the form's line, its draft with Copy and no box; the form's line, where it was read from and
// when, the form job's line by its state while one is to finish ("Waiting for tonight's batch.", issue 893) or a text of it waits in Needs you (issue 2187), the
// form's note and "Written for an earlier page.";
// **Yours to do**, every question with no answer: what the form asks about, each question the writer left to the user
// ("Yours to answer", issue 713) and each not drafted, with a box saved as the user's own text, the questions a parked fill
// stopped on, answered in place (ParkedAnswers.tsx), the questions for the user and what only the form takes at submit, with
// why, and under a question with no answer its saved answer or a close one's "Use it here too", never applied without
// the user's click; **Written answers to read**, each draft a box the user edits with a live count against its limit, Save your
// edit and "Your edit is saved", Copy, Redraft (the user's note, through the Ask) and Use the earlier draft, only on an unsent
// application whose posting is open and waiting while a form job runs, "Didn't pass:" and why, the sentences still
// flagged, and the writer's marks; **Where the form is** (FormLine.tsx, issue 472); the paste box with its cover
// letter tick, Read the form and Draft (through the Ask); **Add your own questions** (issue 741), offered too while the
// form's draft hasn't started, which they join at no call of their own (issue 893), and Remove on one the user added; then,
// folded, what was answered from what the user already said and everything that gets filled. Under a draft of the
// whole-text writer, its report, the flags left and its folds of how it was built (Built.tsx, issue 1169). A sent
// application shows all of it with no controls. An open fold and an open note box survive every refresh, and what the user
// types and hasn't saved is kept in this browser until it is saved, sent or cancelled (`useKept`, issue 2368).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { copied } from "../../kit/copy";
import { Field } from "../../kit/Field";
import { Fold } from "../../kit/Fold";
import { Pill } from "../../kit/Marks";
import { type PaidAction, quoteOf } from "../../kit/paid";
import { toast } from "../../kit/Toast";
import {
  ADD_BOX, ADD_HELP, ADD_JOINS_FREE, ADD_REQUIRED, ADD_TITLE, ADDED_BY_YOU, ASKS_ABOUT, AT_SUBMIT, AT_SUBMIT_LINE, COVER_TICK, DIDNT_PASS,
  DRAFT_CONFIRM, DRAFTING, EARLIER, EDIT_SAVED, EARLIER_BACK, EARLIER_PAGE, EDIT_LINE, FILLED, FLAGGED_LINE, FOR_YOU, FOR_YOU_LINE,
  FROM_SAID, NO_ADDED, NO_QUESTIONS, NOT_DRAFTED, NOTE_LABEL, NOTE_LONG, NOTHING_TO_DO, PASTE_BOX, PASTE_COVER, PASTE_LABEL,
  READING, REDRAFT_CONFIRM, REDRAFT_NOTE_MAX, REDRAFTING, REMOVED, REQUIRED_TICK, SAVE_EDIT, USE_EARLIER, WRITTEN,
  YOURS_TO_DO, type Asked, type Draft, addHeld, addLines, answerBox, asked, boxText, busy, bySection, draftLines, drafts, dropKept, filledList,
  fromSaid, headLine, held, joins, joinsAfter, keptOf, liveCount, noteBox, open, parkedFields, parkedFill, parkedLine, pendingLine, redoes, suggestionOf, withoutParked,
} from "./form";
import {
  BLANK, COPIED, COPY_FAILED, LINK_LINE, WITHDRAWN, WITHDRAWN_LINE, YC_LINE, YC_TITLE, YOURS_TITLE, YOUR_ANSWER,
  type WrittenQuestion, copyText, interestLine, markOf, planLine, reasonLine, researchLine, showsResearch, topicLine,
  wordsLine,
} from "./marks";
import { Built } from "./Built";
import { FormLine } from "./FormLine";
import type { Read } from "./model";
import { ParkedAnswers, Unsaved, WordingOffer, useKept } from "./ParkedAnswers";

export { NOT_DRAFTED };

function said(e: unknown): string {
  return e instanceof Error && e.message ? e.message : UNREACHABLE;
}

/** What one paid button asks: its action, its path's values, its body, its question and what it says once done. */
interface Asking {
  readonly action: PaidAction;
  readonly body: object;
  readonly title: string;
  readonly go: string;
  readonly lines: string[];
  /** Why it costs nothing, for a run with no call of its own: the user's questions joining a waiting draft (issue 893). */
  readonly free?: string;
  readonly done: (reply: unknown) => string;
  readonly after?: () => void;
}
type AskFor = (a: Asking) => void;

/** A free write of the tab: sent at once, its toast, the read asked again; a refusal in its place. */
function useWrite() {
  const client = useQueryClient();
  return async (run: () => Promise<unknown>, done: string, onError: (e: string) => void): Promise<boolean> => {
    try {
      await run();
    } catch (e) {
      if (said(e) === SAMPLE_WRITE) toast(SAMPLE_WRITE);
      else onError(said(e));
      return false;
    }
    toast(done);
    void afterAction(client);
    return true;
  };
}

// --------------------------------------------------------------- the pieces issue 713 drew

/** The empty box of a "Yours to answer" card or a question not drafted: what the user types is the user's text, saved as the user typed it
 * (POST .../form/answer, issue 452), never edited and never checked. A sent or closed form shows the user's saved text with no
 * box. */
function YoursBox({ read, q }: { readonly read: Read; readonly q: WrittenQuestion }) {
  const write = useWrite();
  const box = useKept(read.id, answerBox(q), q.edit?.text ?? "");
  const text = box.text;
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (!open(read)) {
    return q.edit ? <div className="ws-answer" data-his="">{q.edit.text}</div> : null;
  }
  const save = async () => {
    if (!text.trim()) {
      setError(BLANK);
      return;
    }
    setSaving(true);
    const taken = await write(() => send("post", "/api/applications/{application_id}/form/answer",
                                         { path: { application_id: read.id }, body: { question: q.name, answer: text } }),
                              EDIT_SAVED, setError);
    if (taken) box.save(text);
    setSaving(false);
  };
  return (
    <div className="ws-box" data-box="">
      <Field as="textarea" label={`${YOUR_ANSWER}: ${q.label}`} value={text} onChange={box.type} rows={4} error={error} />
      <Unsaved scope={read.id} box={answerBox(q)} now={box.now} label={q.label} />
      <div className="ws-row">
        <Button kind="outlined" size="sm" onClick={save} disabled={saving} data-save="">Save</Button>
        {q.edit_said && !box.unsaved ? <span className="xs soft" data-saved="">{q.edit_said}</span> : null}
      </div>
    </div>
  );
}

/** The research line, the chosen topic and interest: what the draft was written from. */
function Grounds({ q, research }: { readonly q: WrittenQuestion; readonly research: boolean }) {
  const topic = topicLine(q.topic);
  const interest = interestLine(q.interest);
  const line = research ? researchLine(q.research) : null;
  if (!topic && !interest && !line && !q.notes?.length) return null;
  return (
    <ul className="ws-grounds xs" data-grounds="">
      {interest ? (
        <li data-interest={q.interest?.id}>
          {interest.said}{interest.close ? <> <span data-close="">{interest.close}</span></> : null}{" "}
          <span className="soft">{interest.decided}</span>
        </li>
      ) : null}
      {topic ? (
        <li data-topic={q.topic?.id}>{topic.said} <span className="soft">{topic.decided}</span></li>
      ) : null}
      {q.notes?.length ? (
        <li data-notes="">
          From the company's site:
          <ul>{q.notes.map((n) => <li key={n.id} data-note={n.id}>{n.says}</li>)}</ul>
        </li>
      ) : null}
      {line ? <li data-research={q.research?.state}>{line}</li> : null}
    </ul>
  );
}

/** A draft's mark: "About the company only" or "Part of this is yours", its sentence, and the words that are the user's. */
function Mark({ q }: { readonly q: WrittenQuestion }) {
  const mark = markOf(q);
  if (!mark) return null;
  return (
    <p className="ws-mark" data-mark={mark.kind}>
      <Pill tone="wait">{mark.title}</Pill> <span>{mark.line}</span>
      {mark.lacks ? <> <q className="soft" data-lacks="">{mark.lacks}</q></> : null}
    </p>
  );
}

async function copyOut(text: string | null): Promise<void> {
  toast(text !== null && await copied(text) ? COPIED : COPY_FAILED);
}

/** YC's draft as text: its word count, its limit, Copy, and the link line. */
function StaticDraft({ q, copy }: { readonly q: WrittenQuestion; readonly copy?: boolean }) {
  const text = copyText(q);
  const words = wordsLine(q);
  return (
    <>
      {text !== null ? <div className="ws-answer" data-text="">{text}</div> : <p className="soft" data-not-drafted="">{NOT_DRAFTED}</p>}
      <div className="ws-row xs soft">
        {words ? <span data-words="">{words}</span> : null}
        {q.limit ? <span data-limit="">{q.limit}</span> : null}
        {copy && text !== null ? <Button kind="outlined" size="sm" onClick={() => copyOut(text)} data-copy="">Copy</Button> : null}
      </div>
      {q.asks_link ? <p className="ws-said" data-link-line="">{LINK_LINE}</p> : null}
    </>
  );
}

/** "Yours to answer": the sentence, the research beside a company reason, the box, and the withdrawn draft folded. */
function Yours({ read, q }: { readonly read: Read; readonly q: WrittenQuestion }) {
  const line = reasonLine(q);
  return (
    <>
      {line ? <p data-reason={q.reason ?? undefined}>{line}</p> : null}
      {showsResearch(q) && researchLine(q.research) ? (
        <p className="xs soft" data-research={q.research?.state}>{researchLine(q.research)}</p>
      ) : null}
      {q.asks_link ? <p className="ws-said" data-link-line="">{LINK_LINE}</p> : null}
      <YoursBox read={read} q={q} />
      {q.withdrawn ? (
        <div data-withdrawn="">
          <Fold summary={WITHDRAWN}>
            <p className="xs soft">{WITHDRAWN_LINE}</p>
            <div className="ws-answer">{q.withdrawn}</div>
          </Fold>
        </div>
      ) : null}
    </>
  );
}

/** YC's standard question: not read from the form, its draft with Copy, or the user's to answer. */
function YcCard({ read, q }: { readonly read: Read; readonly q: WrittenQuestion }) {
  const id = useId();
  const yours = q.state === "manual";
  return (
    <section className="ws-q ws-yc" data-card="yc" data-q={q.name} aria-labelledby={id}>
      <div className="ws-q-hd"><h2 id={id} className="h-block">{YC_TITLE}</h2>{yours ? <Pill tone="wait">{YOURS_TITLE}</Pill> : null}</div>
      <p className="xs soft" data-yc-line="">{YC_LINE}</p>
      <p className="ws-q-label" data-label="">{q.label}</p>
      {yours ? <Yours read={read} q={q} /> : (
        <>
          <Mark q={q} />
          <StaticDraft q={q} copy />
          <Grounds q={q} research />
        </>
      )}
    </section>
  );
}

// --------------------------------------------------------------- Remove, on a question the user added

function Remove({ read, name, label }: { readonly read: Read; readonly name: string; readonly label: string }) {
  const write = useWrite();
  const [error, setError] = useState<string | null>(null);
  if (!open(read)) return null;
  const remove = async () => {
    const gone = await write(() => send("delete", "/api/applications/{application_id}/form/fields/{key}",
                                        { path: { application_id: read.id, key: name } }), REMOVED, (e) => {
      setError(e);
      toast(e);
    });
    if (!gone) return;
    dropKept(read.id, answerBox({ name, label }));
    dropKept(read.id, noteBox({ name, label }));
  };
  return (
    <Button kind="quiet" size="sm" onClick={remove} disabled={held(read)} aria-label={`Remove ${label}`}
            data-remove={name} title={error ?? undefined}>Remove</Button>
  );
}

// --------------------------------------------------------------- Yours to do

function Required({ on }: { readonly on: boolean | undefined }) {
  return on ? <Pill tone="wait">Required</Pill> : null;
}

/** A question the writer left to the user: "Yours to answer", its sentence and its box. */
function YoursCard({ read, q }: { readonly read: Read; readonly q: Draft }) {
  return (
    <section className="ws-q ws-yours" data-card="yours" data-q={q.name} aria-label={`${YOURS_TITLE}: ${q.label}`}>
      <div className="ws-q-hd"><h3>{YOURS_TITLE}</h3><Required on={q.required} /></div>
      <Yours read={read} q={q} />
      <WordingOffer read={read} label={q.label} />
    </section>
  );
}

/** A written question not drafted yet: "Not drafted yet.", a close saved answer, and the box to answer it themselves. */
function NotDraftedCard({ read, q }: { readonly read: Read; readonly q: Draft }) {
  const id = useId();
  return (
    <section className="ws-q ws-yours" data-card="not-drafted" data-q={q.name} aria-labelledby={id}>
      <div className="ws-q-hd">
        <h3 id={id}>{q.label}</h3>
        <span className="ws-row"><Required on={q.required} />{q.his ? <Remove read={read} name={q.name} label={q.label} /> : null}</span>
      </div>
      <p className="soft xs" data-not-drafted="">{NOT_DRAFTED} <span data-limit="">{q.limit}</span></p>
      <WordingOffer read={read} label={q.label} />
      <YoursBox read={read} q={q} />
    </section>
  );
}

/** One question of `flags`, For you or Yours at submit: its label, its options, the line under a question aimed at AI
 * tools, Remove on one the user added, and its saved answer or a close one. */
function AskedItem({ read, q, offer }: { readonly read: Read; readonly q: Asked; readonly offer: boolean }) {
  const saved = offer ? suggestionOf(read, q.label)?.saved_answer ?? null : null;
  return (
    <li data-asked={q.label}>
      <span className="ws-row">
        <span>{q.label}</span>
        {q.required ? <Pill tone="wait">Required</Pill> : null}
        {q.his ? <span className="xs soft">{ADDED_BY_YOU}</span> : null}
        {q.his && q.name ? <Remove read={read} name={q.name} label={q.label} /> : null}
      </span>
      {q.options?.length ? <span className="xs soft" data-options="">{q.options.join(" · ")}</span> : null}
      {q.note ? <p className="xs ws-note" data-ai-line="">{q.note}</p> : null}
      {saved ? <p className="xs soft" data-saved-answer="">{saved.said} {saved.answer}</p> : null}
      {offer ? <WordingOffer read={read} label={q.label} /> : null}
    </li>
  );
}

function YoursToDo({ read, yours: all }: { readonly read: Read; readonly yours: Draft[] }) {
  const id = useId();
  const parked = parkedFill(read);
  // the parked fill's questions are drawn once, in its answers card: left out of the lists below while it is parked
  // (issue 1129); the card reads the same job, so this is one request
  const job = useQuery({ ...queryOptions("job", { jobId: parked ?? 0 }), enabled: parked !== null });
  const named = parked !== null ? parkedFields(job.data) : [];
  const flags = withoutParked(asked(read.form.flags), named);
  const forYou = withoutParked(asked(read.form.yours), named);
  const atSubmit = withoutParked(asked(read.form.at_submit), named);
  const yours = withoutParked(all, named);
  const empty = !flags.length && !yours.length && !forYou.length && !atSubmit.length && parked === null;
  return (
    <section className="ws-block" data-yours-to-do="" aria-labelledby={id}>
      <h2 id={id} className="h-block">{YOURS_TO_DO}</h2>
      {empty ? <p className="soft" data-nothing="">{NOTHING_TO_DO}</p> : null}
      {flags.length ? (
        <div className="ws-said-block ws-warn" data-flags="">
          <b>{ASKS_ABOUT}</b>
          <ul className="ws-list">{flags.map((q) => <AskedItem key={q.label} read={read} q={q} offer={false} />)}</ul>
        </div>
      ) : null}
      {parked !== null ? (
        <ParkedAnswers jobId={parked} applicationId={read.id} company={read.company} read={read} />
      ) : null}
      {yours.map((q) => (q.state === "manual"
        ? <YoursCard key={q.name} read={read} q={q} />
        : <NotDraftedCard key={q.name} read={read} q={q} />))}
      {forYou.length ? (
        <div className="ws-block" data-for-you="">
          <h3 className="h-block">{FOR_YOU}</h3>
          <p className="xs soft">{FOR_YOU_LINE}</p>
          <ul className="ws-list">{forYou.map((q) => <AskedItem key={q.label} read={read} q={q} offer />)}</ul>
        </div>
      ) : null}
      {atSubmit.length ? (
        <div className="ws-block" data-at-submit="">
          <h3 className="h-block">{AT_SUBMIT}</h3>
          <p className="xs soft">{AT_SUBMIT_LINE}</p>
          <ul className="ws-list">{atSubmit.map((q) => <AskedItem key={q.label} read={read} q={q} offer={false} />)}</ul>
        </div>
      ) : null}
    </section>
  );
}

// --------------------------------------------------------------- Written answers to read

/** A draft's box, the user's to edit: its live count against the limit, Save your edit, and "Your edit is saved". */
function EditBox({ read, q, box }: { readonly read: Read; readonly q: Draft; readonly box: ReturnType<typeof useKept> }) {
  const { text, unsaved } = box;
  const write = useWrite();
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const count = liveCount(text, q.limit);
  const save = async () => {
    if (!text.trim()) {
      setError(BLANK);
      return;
    }
    setSaving(true);
    const taken = await write(() => send("post", "/api/applications/{application_id}/form/answer",
                                         { path: { application_id: read.id }, body: { question: q.name, answer: text } }),
                              EDIT_SAVED, setError);
    if (taken) box.save(text);
    setSaving(false);
  };
  return (
    <div className="ws-box" data-box="">
      <Field as="textarea" label={`${YOUR_ANSWER}: ${q.label}`} value={text} onChange={box.type} rows={7} error={error} />
      <div className="ws-row xs">
        <span className="soft" data-count="" data-over={count.over ? "" : undefined} aria-live="polite">{count.said}</span>
        <span className="soft" data-limit="">{q.limit}</span>
      </div>
      <Unsaved scope={read.id} box={answerBox(q)} now={box.now} label={q.label} />
      <div className="ws-row">
        <Button kind="outlined" size="sm" onClick={save} disabled={saving || !unsaved} data-save-edit="">{SAVE_EDIT}</Button>
        {q.edit_said && !unsaved ? <span className="xs soft" data-saved="">{q.edit_said}</span> : null}
      </div>
    </div>
  );
}

/** Redraft's note box: the user's note, up to 500 characters, and Redraft this answer, which asks first. */
function RedraftBox({ read, q, ask }: { readonly read: Read; readonly q: Draft; readonly ask: AskFor }) {
  const box = useKept(read.id, noteBox(q), "");
  const note = box.text;
  const [error, setError] = useState<string | null>(null);
  const go = () => {
    const n = note.trim();
    if (n.length > REDRAFT_NOTE_MAX) {
      setError(NOTE_LONG);
      return;
    }
    ask({ action: "redraft", body: { key: q.name, note: n, replace_edit: !!q.edit }, go: "Redraft",
          title: `Redraft "${q.label}" for ${read.company ?? "this application"}?`,
          lines: [REDRAFT_CONFIRM, ...(q.edit && q.redraft_said ? [q.redraft_said] : []), ...(n ? [`Your note: ${n}`] : [])],
          done: () => REDRAFTING, after: box.drop });
  };
  return (
    <div className="ws-box" data-redraft-box="">
      <Field as="textarea" label={NOTE_LABEL} value={note} onChange={box.type} rows={2} error={error}
             hint={`Up to ${REDRAFT_NOTE_MAX} characters.`} />
      <Unsaved scope={read.id} box={noteBox(q)} now="" label={NOTE_LABEL} />
      <div className="ws-row">
        <Button kind="outlined" paid size="sm" onClick={go} disabled={held(read)} data-redraft-go="">Redraft this answer</Button>
      </div>
    </div>
  );
}

function WrittenCard({ read, q, ask }: { readonly read: Read; readonly q: Draft; readonly ask: AskFor }) {
  const id = useId();
  const write = useWrite();
  const box = useKept(read.id, answerBox(q), boxText(q));
  const [noting, setNoting] = useState(() => keptOf(read.id, noteBox(q)) !== null);   // a kept note opens its box
  const editing = open(read);
  const redo = redoes(read);
  const earlier = async () => {
    await write(() => send("post", "/api/applications/{application_id}/form/earlier",
                           { path: { application_id: read.id }, body: { key: q.name } }), EARLIER_BACK, toast);
  };
  return (
    <section className="ws-q" data-card="draft" data-q={q.name} aria-labelledby={id}>
      <div className="ws-q-hd">
        <h3 id={id}>{q.label}</h3>
        <span className="ws-row">
          <Required on={q.required} />
          {q.his ? <span className="xs soft">{ADDED_BY_YOU}</span> : null}
          {q.his ? <Remove read={read} name={q.name} label={q.label} /> : null}
        </span>
      </div>
      <Mark q={q} />
      {editing ? <EditBox read={read} q={q} box={box} /> : (
        <>
          <div className="ws-answer" data-text="">{boxText(q)}</div>
          <div className="ws-row xs soft">
            <span data-count="">{liveCount(boxText(q), q.limit).said}</span>
            {q.edit_said ? <span data-saved="">{q.edit_said}</span> : null}
          </div>
        </>
      )}
      <div className="ws-row">
        <Button kind="outlined" size="sm" onClick={() => copyOut(editing ? box.text : boxText(q))} data-copy="">Copy</Button>
        {redo ? (
          <Button kind="outlined" size="sm" onClick={() => setNoting(!noting)} aria-expanded={noting}
                  disabled={held(read)} data-redraft="">Redraft</Button>
        ) : null}
      </div>
      {redo && noting ? <RedraftBox read={read} q={q} ask={ask} /> : null}
      {q.passed === false ? (
        <p className="ws-said stop" data-failed="">{DIDNT_PASS} {(q.failures ?? []).map(String).join("; ")}</p>
      ) : null}
      {q.flagged?.length ? (
        <div className="ws-said-block ws-warn" data-flagged="">
          <span>{FLAGGED_LINE}</span>
          <ul className="ws-list">
            {q.flagged.map((f, i) => <li key={i}><mark>{f.text}</mark> <span className="xs soft">{f.reasons.join("; ")}</span></li>)}
          </ul>
        </div>
      ) : null}
      {q.second_read ? <p className="xs soft" data-second-read="">{q.second_read}</p> : null}
      <Built q={q} />
      {q.earlier ? (
        <div data-earlier="">
          <Fold summary={EARLIER}>
            <div className="ws-answer">{q.earlier}</div>
            {redo ? (
              <div className="ws-row">
                <Button kind="outlined" size="sm" onClick={earlier} disabled={held(read)} data-use-earlier="">{USE_EARLIER}</Button>
              </div>
            ) : null}
          </Fold>
        </div>
      ) : null}
      {q.asks_link ? <p className="ws-said" data-link-line="">{LINK_LINE}</p> : null}
      {planLine(q) ? <p className="xs soft" data-plan="">{planLine(q)}</p> : null}
      <Grounds q={q} research />
    </section>
  );
}

function WrittenAnswers({ read, written, ask }: { readonly read: Read; readonly written: Draft[]; readonly ask: AskFor }) {
  const id = useId();
  return (
    <section className="ws-block" data-written="" aria-labelledby={id}>
      <h2 id={id} className="h-block">{WRITTEN}</h2>
      {written.map((q) => <WrittenCard key={q.name} read={read} q={q} ask={ask} />)}
      <p className="xs soft" data-edit-line="">{EDIT_LINE}</p>
    </section>
  );
}

// --------------------------------------------------------------- the paste box, Read the form, Draft, and Add

function Tick({ label, on, set, name }: { readonly label: string; readonly on: boolean; readonly set: (v: boolean) => void;
                                          readonly name: string }) {
  return (
    <label className="ws-tick">
      <input type="checkbox" checked={on} onChange={(e) => set(e.currentTarget.checked)} data-tick={name} /> {label}
    </label>
  );
}

function Acts({ read, ask }: { readonly read: Read; readonly ask: AskFor }) {
  const write = useWrite();
  const pasted = useKept(read.id, PASTE_BOX, "");
  const questions = pasted.text;
  const ticked = useKept(read.id, PASTE_COVER, "");              // the tick is part of the pasted form, kept with it
  const cover = ticked.text !== "";
  const [error, setError] = useState<string | null>(null);
  const f = read.form;
  const pasting = f.can_paste && !f.sent && f.source !== "greenhouse";
  const company = read.company ?? "this application";
  const drafting = (drafts(read).length > 0 || pasting) && !f.gone;
  const draftLabel = f.has_drafts ? "Draft again" : "Draft answers";
  const readForm = () => write(() => send("post", "/api/applications/{application_id}/form/read",
                                          { path: { application_id: read.id } }), READING, setError);
  const draft = () => {
    setError(null);
    const title = `Draft the answers for ${company}?`;
    if (pasting && questions.trim()) {
      ask({ action: "paste", body: { questions, cover_letter: cover }, title, go: draftLabel, lines: [DRAFT_CONFIRM],
            done: () => DRAFTING, after: () => {
              pasted.drop();
              ticked.drop();
            } });
      return;
    }
    if (!drafts(read).length) {
      setError(NO_QUESTIONS);
      return;
    }
    ask({ action: "draft", body: {}, title, go: draftLabel, lines: draftLines(read), done: () => DRAFTING });
  };
  return (
    <div className="ws-block" data-form-acts="">
      {pasting ? (
        <div className="ws-box" data-paste="">
          <Field as="textarea" label={PASTE_LABEL} value={questions} onChange={pasted.type} rows={4}
                 placeholder="One question per line" />
          <Unsaved scope={read.id} box={PASTE_BOX} now="" label={PASTE_LABEL} onCancel={ticked.drop} />
          <Tick label={COVER_TICK} on={cover} set={(on) => ticked.type(on ? "yes" : "")} name="cover" />
        </div>
      ) : null}
      <div className="ws-row">
        <Button kind="outlined" size="sm" onClick={readForm} disabled={busy(read)} data-read-form="">Read the form</Button>
        {drafting ? (
          <Button kind="tonal" paid size="sm" onClick={draft} disabled={busy(read)} data-draft="">{draftLabel}</Button>
        ) : null}
      </div>
      {error ? <p className="xs ws-said stop" role="alert" data-acts-error="">{error}</p> : null}
    </div>
  );
}

const OWN_LABEL = "Your own questions";

function AddOwn({ read, ask }: { readonly read: Read; readonly ask: AskFor }) {
  const id = useId();
  const own = useKept(read.id, ADD_BOX, "");
  const questions = own.text;
  const ticked = useKept(read.id, ADD_REQUIRED, "");
  const required = ticked.text !== "";
  const [error, setError] = useState<string | null>(null);
  const add = () => {
    if (!questions.trim()) {
      setError(NO_ADDED);
      return;
    }
    ask({ action: "add-own", body: { questions, required }, title: `Add your questions to ${read.company ?? "this application"}?`,
          go: "Add and draft", lines: addLines(read), ...(joins(read) && !joinsAfter(read)
            ? { free: ADD_JOINS_FREE } : {}),
          done: (reply) => {
            const r = (reply ?? {}) as { said?: string | null; job_id?: number | null };
            return r.said || (r.job_id ? "Drafting your questions." : "Added.");
          },
          after: () => {
            own.drop();
            ticked.drop();
          } });
  };
  return (
    <section className="ws-block" data-add="" aria-labelledby={id}>
      <h2 id={id} className="h-block">{ADD_TITLE}</h2>
      <p className="xs soft">{ADD_HELP}</p>
      <Field as="textarea" label={OWN_LABEL} value={questions} onChange={own.type} rows={3} error={error}
             placeholder="One question per line" />
      <Unsaved scope={read.id} box={ADD_BOX} now="" label={OWN_LABEL} onCancel={ticked.drop} />
      <div className="ws-row">
        <Tick label={REQUIRED_TICK} on={required} set={(on) => ticked.type(on ? "yes" : "")} name="required" />
        <Button kind="outlined" paid size="sm" onClick={add} disabled={addHeld(read)} data-add-go="">
          Add and draft</Button>
      </div>
    </section>
  );
}

// --------------------------------------------------------------- the folded parts

function Folded({ read }: { readonly read: Read }) {
  const said = fromSaid(read);
  const filled = filledList(read);
  if (!said.length && !filled.usual && !filled.rows.length) return null;
  return (
    <div className="ws-block" data-folded="">
      {said.length ? (
        <div data-from-said="">
          <Fold summary={`${FROM_SAID} (${said.length})`}>
            <ul className="ws-list">
              {said.map((s) => <li key={s.label}><b>{s.label}</b> <span className="xs soft">{s.said}</span>
                <div className="ws-answer xs">{s.answer}</div></li>)}
            </ul>
          </Fold>
        </div>
      ) : null}
      {filled.usual || filled.rows.length ? (
        <div data-filled="">
          <Fold summary={FILLED}>
            {filled.usual ? <p className="xs">{filled.usual}</p> : null}
            <ul className="ws-list">
              {filled.rows.map((r) => <li key={r.label}>{r.label} <span className="xs soft">{r.by}</span></li>)}
            </ul>
          </Fold>
        </div>
      ) : null}
    </div>
  );
}

// --------------------------------------------------------------- the tab

export function FormTab({ read }: { readonly read: Read }) {
  const { yc, yours, written } = bySection(read);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [askOpen, setAskOpen] = useState(false);
  const ask: AskFor = (a) => {
    setAsking(a);
    setAskOpen(true);
  };
  const f = read.form;
  return (
    <div className="ws-tab-body" data-tab-body="form">
      {yc.map((q) => <YcCard key={q.name} read={read} q={q} />)}
      <p data-form-line="">{headLine(f)}</p>
      {busy(read) ? <p className="ws-said" role="status" data-pending="">{pendingLine(read)}</p> : null}
      {parkedLine(read) ? <p className="ws-said" role="status" data-parked-text="">{parkedLine(read)}</p> : null}
      {f.note ? <p className="ws-said" data-note-line="">{f.note}</p> : null}
      {drafts(read).length && f.earlier_page ? <p className="ws-said stop" data-earlier-page="">{EARLIER_PAGE}</p> : null}
      <YoursToDo read={read} yours={yours} />
      {written.length ? <WrittenAnswers read={read} written={written} ask={ask} /> : null}
      <FormLine read={read} />
      {!f.sent ? <Acts read={read} ask={ask} /> : null}
      {open(read) ? <AddOwn read={read} ask={ask} /> : null}
      <Folded read={read} />
      {asking !== null ? (
        <Ask open={askOpen} onClose={() => setAskOpen(false)} action={asking.action}
             values={{ application_id: read.id }} body={asking.body} title={asking.title} go={asking.go}
             lines={asking.lines} {...(asking.free !== undefined ? { free: asking.free } : {})} data-k="ask"
             {...(asking.action === "draft" && read.draft_estimate ? { price: () => quoteOf(read.draft_estimate) } : {})}
             onDone={(reply) => {
               toast(asking.done(reply));
               asking.after?.();
             }} />
      ) : null}
    </div>
  );
}
