// Implements docs/architecture.md §6 (Proof, the new interface: You; docs/console/you.md). The You page, at #/you: the
// plan's R8 (§4.13), decisions 11 (read only) and 12. What the pipeline believes about the user, in three parts, each its own
// read, a query of queries.ts: Profile (GET /api/you/profile), Saved answers (GET /api/answers) and Facts (GET
// /api/you/facts), on open, on focus when older than 30 s and after an action, never on a timer. The note at the top is
// the replies' `read_only_said`. Each item has This is wrong, the one control that writes: a note, through POST
// /api/you/notes, kept beside the item and shown in Watch until the user clears it; nothing else is sent and nothing in config/
// changes. Each part draws grey rows while its first read is out, says the client's sentence with Try again when that
// read fails (never a fixture), and keeps what was drawn when a later one fails. Everything is keyed by its id and the
// one dialog is the page's own, so a refresh keeps scroll, focus, an open fold and the note being typed.

import { type UseQueryResult, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { SAMPLE_WRITE, send } from "../../api/client";
import { afterAction, queryOptions } from "../../api/queries";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Field } from "../../kit/Field";
import { Fold } from "../../kit/Fold";
import { Tag } from "../../kit/Marks";
import { Toaster, toast } from "../../kit/Toast";
import { NOT_ADDED, useUnsent } from "../../kit/unsent";
import { said } from "../tonight/RowActions";
import {
  ANSWERS_HEAD, ANSWERS_LINE, BLANK, FACTS_HEAD, FACTS_LINE, type Item, type ItemNote, KEEP, KEPT, type KeptNote, type LedgerFact,
  type LedgerProject, NONE, NOTE_HINT, NOTE_LABEL, NO_FACTS, NO_PROJECTS, PROFILE_HEAD, PROFILE_LINE, type ProfileField,
  type SavedAnswer, WRONG, answerItem, bulletsWords, dialogTitle, factItem, lastUsedWords, limitWords, noteDay, notesOf, profileItem,
  projectItem, stillKept, valueWords, wordingsWords,
} from "./model";
import "./you.css";

type Kept = Readonly<Record<string, readonly KeptNote[]>>;

interface Ctx {
  /** The notes the user kept on this visit, by item, and when this part's read landed: one older than it isn't shown. */
  readonly kept: Kept;
  readonly readAt: number;
  readonly onWrong: (item: Item) => void;
}

/** A part's read in its states: grey rows, and past 8 s Still loading; a first failure with Try again; a later failure
 * above what was drawn. */
function Read<T>({ query, rows, children }: {
  readonly query: UseQueryResult<T>;
  readonly rows: number;
  readonly children: (data: T) => ReactNode;
}) {
  const waiting = query.data === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((t) => t + 1);
    void query.refetch();
  };
  if (query.data !== undefined) {
    return (
      <>
        {query.error ? (
          <p className="you-said" role="alert" data-refresh-error="">
            {`${query.error.message} What shows below is from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <div className="page-in" data-page="">{children(query.data)}</div>
      </>
    );
  }
  if (!waiting && query.error) {
    return (
      <p className="you-said" role="alert" data-part-error="">
        {query.error.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
      </p>
    );
  }
  return (
    <div aria-busy="true" data-skeleton="">
      <p className="vh" role="status">Loading.</p>
      <ul className="you-list" aria-hidden="true">
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} className="you-item">
            <span className="skel" style={{ width: "30%" }} />
            <span className="skel" style={{ width: "65%" }} />
          </li>
        ))}
      </ul>
      {still ? (
        <p className="you-said" role="status" data-still="">
          {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
        </p>
      ) : null}
    </div>
  );
}

/** The notes beside an item and its This is wrong. */
function Wrong({ item, notes, ctx }: { readonly item: Item; readonly notes: readonly ItemNote[]; readonly ctx: Ctx }) {
  const shown = notesOf(notes, stillKept(ctx.kept[item.item], ctx.readAt));
  return (
    <div className="you-wrong">
      {shown.length ? (
        <ul className="you-notes" aria-label={`Your notes on ${item.said}`}>
          {shown.map((n) => (
            <li key={n.id} className="you-note" data-note={n.id}>
              <span className="you-note-day">{`Your note, ${noteDay(n.created_at)}:`}</span> {n.note}
            </li>
          ))}
        </ul>
      ) : null}
      <Button kind="quiet" size="sm" onClick={() => ctx.onWrong(item)} aria-label={`${WRONG}: ${item.said}`}
              data-wrong={item.item}>{WRONG}</Button>
    </div>
  );
}

function Part({ id, head, line, children }: {
  readonly id: string; readonly head: string; readonly line: string; readonly children: ReactNode;
}) {
  return (
    <section className="you-part" aria-labelledby={`you-h-${id}`} data-part={id}>
      <div className="you-part-hd">
        <h2 id={`you-h-${id}`}>{head}</h2>
        <p className="soft">{line}</p>
      </div>
      {children}
    </section>
  );
}

function Profile({ fields, ctx }: { readonly fields: readonly ProfileField[]; readonly ctx: Ctx }) {
  return (
    <ul className="you-list">
      {fields.map((f) => (
        <li key={f.key} className="you-item you-field" data-field={f.key} data-set={f.set ? "" : undefined}>
          <span className="you-label">{f.label}</span>
          {f.set ? <span className="you-value">{valueWords(f.value)}</span> : (
            <span className="you-value">
              <span className="you-unset" data-unset="">{f.said ?? "Not set"}</span>
              {f.where ? <span className="soft you-where"> {f.where}</span> : null}
            </span>
          )}
          <Wrong item={profileItem(f)} notes={f.notes} ctx={ctx} />
        </li>
      ))}
    </ul>
  );
}

function Answers({ answers, empty, ctx }: {
  readonly answers: readonly SavedAnswer[]; readonly empty: string | null; readonly ctx: Ctx;
}) {
  if (answers.length === 0) return <p className="you-empty" data-empty="">{empty}</p>;
  return (
    <ul className="you-list">
      {answers.map((a) => (
        <li key={a.id} className="you-item you-answer" data-answer={a.id}>
          <h3 className="you-q">{a.question ? `"${a.question}"` : "No question kept"}</h3>
          <p className="you-a">{a.answer ?? "No text."}</p>
          <p className="soft you-meta">
            <span data-source="">{`${a.source_said}.`}</span>
            {a.char_limit !== null ? <span>{` ${limitWords(a.char_limit)}.`}</span> : null}
            {" "}<span data-last-used="">{lastUsedWords(a)}</span>
          </p>
          {a.wordings.length ? (
            <Fold summary={wordingsWords(a.wordings.length)}>
              <ul className="you-wordings">
                {a.wordings.map((w) => <li key={w.id}>{`"${w.wording}", ${noteDay(w.at)}`}</li>)}
              </ul>
            </Fold>
          ) : null}
          <Wrong item={answerItem(a)} notes={a.notes} ctx={ctx} />
        </li>
      ))}
    </ul>
  );
}

function Fact({ fact, ctx }: { readonly fact: LedgerFact; readonly ctx: Ctx }) {
  const meta = [fact.kind, fact.audience ? `audience ${fact.audience}` : null, fact.value ? `value ${fact.value}` : null,
                fact.confidence].filter(Boolean).join(", ");
  return (
    <li className="you-fact" data-fact={fact.id}>
      <p className="you-fact-text"><span className="you-fact-id">{fact.id}</span> {fact.text}</p>
      {meta ? <p className="soft you-meta">{meta}</p> : null}
      <Wrong item={factItem(fact)} notes={fact.notes} ctx={ctx} />
    </li>
  );
}

function Project({ project: p, ctx }: { readonly project: LedgerProject; readonly ctx: Ctx }) {
  const where = [p.employer, p.period].filter(Boolean).join(", ");
  return (
    <li className="you-item you-project" data-project={p.id}>
      <Fold summary={(
        <span className="you-proj-sum">
          <span className="you-proj-name">{p.name ?? p.id}</span>
          {where ? <span className="soft">{where}</span> : null}
          <span className="soft" data-bullets="">{bulletsWords(p.bullets)}</span>
        </span>
      )}>
        <dl className="you-dl">
          <dt>Role you may claim</dt>
          <dd data-role="">{p.role ?? NONE}</dd>
          <dt>Technologies a bullet may name</dt>
          <dd data-tech="">{p.tech.length ? <span className="you-tags">{p.tech.map((t) => <Tag key={t}>{t}</Tag>)}</span> : NONE}</dd>
          <dt>Never say</dt>
          <dd data-never="">{p.never_say.length ? p.never_say.map((n) => `"${n}"`).join(", ") : NONE}</dd>
          <dt>Bullets in the bank</dt>
          <dd>{p.bullet_ids.length ? `${p.bullets}: ${p.bullet_ids.join(", ")}` : "0"}</dd>
        </dl>
        <Wrong item={projectItem(p)} notes={p.notes} ctx={ctx} />
        <h3 className="you-facts-hd">Facts</h3>
        {p.facts.length ? (
          <ul className="you-facts">{p.facts.map((f) => <Fact key={f.id} fact={f} ctx={ctx} />)}</ul>
        ) : <p className="soft">{NO_FACTS}</p>}
      </Fold>
    </li>
  );
}

/** This is wrong's one dialog: the user's note, sent to POST /api/you/notes and kept beside the item on success. Drawn anew at
 * each opening, so it starts with no refusal (issue 1463) and with the text the user left on the item, "Not added yet."
 * (kit/unsent.ts, issue 2369); Cancel drops that text, closing any other way keeps it. A refusal shows in the opening
 * that sent the note, or as a toast once that one is closed or gone (issue 2395). */
function WrongDialog({ item, open, onClose, onKept }: {
  readonly item: Item; readonly open: boolean; readonly onClose: () => void;
  readonly onKept: (item: string, note: ItemNote) => void;
}) {
  const client = useQueryClient();
  const draft = useUnsent(`wrong:${item.item}`, "", onClose);
  const [error, setError] = useState<string | null>(null);
  const showing = useRef(open);
  useLayoutEffect(() => {
    showing.current = open;
    return () => { showing.current = false; };
  }, [open]);
  const keep = () => {
    if (!draft.text.trim()) {
      setError(BLANK);
      return;
    }
    void draft.sendOnce(async (text) => {
      try {
        const note = await send("post", "/api/you/notes", { body: { item: item.item, note: text } });
        onKept(item.item, { id: note.id, note: note.note, created_at: note.created_at });
      } catch (e) {
        if (e instanceof Error && e.message === SAMPLE_WRITE) {
          onClose();
          toast(SAMPLE_WRITE);
          return false;
        }
        if (showing.current) setError(said(e));
        else toast(said(e));
        return false;
      }
      toast(KEPT);
      void afterAction(client);
      return true;
    });
  };
  return (
    <Dialog open={open} onClose={onClose} title={dialogTitle(item)} error={error}
            onEdit={() => setError(null)} data-k="wrong" footer={(
              <>
                <Button kind="quiet" onClick={() => { draft.drop(); onClose(); }}>Cancel</Button>
                <Button kind="filled" waiting={draft.sending} onClick={keep} data-go="">{KEEP}</Button>
              </>
            )}>
      <Field as="textarea" label={NOTE_LABEL} value={draft.text} onChange={draft.type} rows={4}
             hint={draft.kept ? `${NOT_ADDED} ${NOTE_HINT}` : NOTE_HINT} />
    </Dialog>
  );
}

export function Component() {
  const profile = useQuery(queryOptions("profile"));
  const answers = useQuery(queryOptions("answers"));
  const facts = useQuery(queryOptions("facts"));
  const [target, setTarget] = useState<{ item: Item; opening: number; open: boolean } | null>(null);
  const [kept, setKept] = useState<Kept>({});
  const ask = (item: Item) => setTarget((was) => ({ item, opening: (was?.opening ?? 0) + 1, open: true }));
  const close = () => setTarget((was) => (was ? { ...was, open: false } : was));
  const ctxAt = (readAt: number): Ctx => ({ kept, readAt, onWrong: ask });
  const readOnly = profile.data?.read_only_said ?? facts.data?.read_only_said ?? null;
  return (
    <div className="you-page">
      <h1>You</h1>
      {readOnly ? <p className="you-ro" data-read-only="">{readOnly}</p> : null}
      <Part id="profile" head={PROFILE_HEAD} line={PROFILE_LINE}>
        <Read query={profile} rows={6}>{(p) => <Profile fields={p.fields} ctx={ctxAt(profile.dataUpdatedAt)} />}</Read>
      </Part>
      <Part id="answers" head={ANSWERS_HEAD} line={ANSWERS_LINE}>
        <Read query={answers} rows={3}>{(a) => <Answers answers={a.answers} empty={a.empty_said} ctx={ctxAt(answers.dataUpdatedAt)} />}</Read>
      </Part>
      <Part id="facts" head={FACTS_HEAD} line={FACTS_LINE}>
        <Read query={facts} rows={3}>
          {(f) => (f.projects.length ? (
            <ul className="you-list">{f.projects.map((p) => <Project key={p.id} project={p} ctx={ctxAt(facts.dataUpdatedAt)} />)}</ul>
          ) : <p className="you-empty">{NO_PROJECTS}</p>)}
        </Read>
      </Part>
      {target ? (
        <WrongDialog key={target.opening} item={target.item} open={target.open} onClose={close}
                     onKept={(item, note) => setKept((k) => ({ ...k, [item]: [...(k[item] ?? []), { note, at: Date.now() }] }))} />
      ) : null}
      <Toaster />
    </div>
  );
}
