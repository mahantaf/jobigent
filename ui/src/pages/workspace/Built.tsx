// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Form; The writer's marks;
// docs/console/workspace.md) and §2.6 (the whole-text writer: docs/writer/DESIGN.md §5, §7.1 and §18;
// LETTER-DESIGN-REVISED.md §4). Under a text the whole-text writer drafted (issue 1169): a letter's report and the flags
// left after the mends, each on its sentence, which fail nothing; then three folds, closed by default: "How it was
// built" (the plan, and pass 1's text where it changed since), "What a cold reader got" (the reader's record) and,
// only where the draft stores the outside reader's record, "What an outside reader noticed" (each comment on its
// numbered sentences, with its kind, and the model's name). Nothing here sends anything.

import { Fold } from "../../kit/Fold";
import {
  BUILT, COLD, COLD_GOT, FAULTS, FIRST_TEXT, FLAG_KINDS, FLAGS_LINE, KINDS, NO_COMMENT, OUTSIDE, POINT_GOT, REPORT_LINE,
  WHAT_CHANGED, WHOLE_TEXT, WITHDREW, answersLine, flagWhy, outsideBy, planParts, reportLines, sentencesWord, wholeOf,
} from "./whole";
import type { WrittenQuestion } from "./marks";
import type { WholeOutside, WholeRead, WholeText } from "../../api/planned";

function Report({ w }: { readonly w: WholeText }) {
  const lines = reportLines(w.report);
  if (!lines.length) return null;
  return (
    <div className="ws-said-block xs" data-report="">
      <span className="soft">{REPORT_LINE}</span>
      <ul className="ws-grounds">
        {lines.map((l) => <li key={l.key} data-report-line={l.key}>{l.said}</li>)}
      </ul>
    </div>
  );
}

function Flags({ w }: { readonly w: WholeText }) {
  if (!w.flags.length) return null;
  return (
    <div className="ws-said-block ws-warn" data-flags-left="">
      <span>{FLAGS_LINE}</span>
      <ul className="ws-list">
        {w.flags.map((f, i) => (
          <li key={i} data-flag={f.check} data-kind={f.kind}>
            {f.sentence ? <mark>{f.sentence}</mark> : <span>{WHOLE_TEXT}</span>}
            <span className="xs soft">{FLAG_KINDS[f.kind]}: {flagWhy(f)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Plan({ w }: { readonly w: WholeText }) {
  const parts = planParts(w.plan);
  if (!parts.length && !w.first_text) return null;
  return (
    <div className="ws-said-block" data-built="">
      <Fold summary={BUILT}>
        <dl className="ws-built">
          {parts.map((p) => (
            <div key={p.key} data-part={p.key}>
              <dt className="xs soft">{p.title}</dt>
              {p.lines.map((line, i) => <dd key={i}>{line}</dd>)}
            </div>
          ))}
        </dl>
        {w.first_text ? (
          <div data-first-text="">
            <p className="xs soft">{FIRST_TEXT}</p>
            <div className="ws-answer">{w.first_text}</div>
          </div>
        ) : null}
      </Fold>
    </div>
  );
}

function Cold({ read }: { readonly read: WholeRead }) {
  const answers = answersLine(read);
  return (
    <div className="ws-said-block" data-cold="">
      <Fold summary={COLD}>
        {read.mark ? <p className="ws-said" data-read-mark="">{read.mark}</p> : null}
        {read.withdrawn ? <p className="ws-said" data-read-withdrawn="">{WITHDREW}</p> : null}
        {read.said ? <p data-read-said="">{COLD_GOT} {read.said}</p> : null}
        {answers ? <p className="xs" data-read-answers="">{answers}</p> : null}
        {read.parts.length ? (
          <ol className="ws-grounds xs" data-read-parts="">
            {read.parts.map((p, i) => <li key={i}>{p.starts}…: <span className="soft">{p.does}</span></li>)}
          </ol>
        ) : null}
        {read.faults.map((f) => (
          <div key={f.kind} className="ws-said-block" data-fault={f.kind}>
            <span className="xs">{FAULTS[f.kind] ?? f.kind}</span>
            <ul className="ws-list">{f.sentences.map((s, i) => <li key={i}><mark>{s}</mark></li>)}</ul>
          </div>
        ))}
        {read.what_changed ? <p className="xs" data-read-changed="">{WHAT_CHANGED} {read.what_changed}</p> : null}
      </Fold>
    </div>
  );
}

function Outside({ outside }: { readonly outside: WholeOutside }) {
  const by = outsideBy(outside);
  return (
    <div className="ws-said-block" data-outside="">
      <Fold summary={OUTSIDE}>
        {by ? <p className="xs soft" data-outside-model="">{by}</p> : null}
        {outside.mark ? <p className="ws-said" data-outside-mark="">{outside.mark}</p> : null}
        {outside.point ? <p data-outside-point="">{POINT_GOT} {outside.point}</p> : null}
        {!outside.mark && !outside.comments.length ? <p className="xs soft">{NO_COMMENT}</p> : null}
        <ul className="ws-list">
          {outside.comments.map((c, i) => (
            <li key={i} data-comment={c.kind}>
              <span className="xs">{sentencesWord(c.n)}, {KINDS[c.kind] ?? c.kind}</span>
              {c.sentences.map((s) => <mark key={s.n} data-n={s.n}>[{s.n}] {s.text}</mark>)}
              <span>{c.comment}</span>
            </li>
          ))}
        </ul>
      </Fold>
    </div>
  );
}

/** Everything under a draft of the whole-text writer; nothing for a draft of another writer. */
export function Built({ q }: { readonly q: WrittenQuestion }) {
  const w = wholeOf(q);
  if (!w) return null;
  return (
    <div className="ws-said-block" data-whole="">
      <Report w={w} />
      <Flags w={w} />
      <Plan w={w} />
      {w.read ? <Cold read={w.read} /> : null}
      {w.outside ? <Outside outside={w.outside} /> : null}
    </div>
  );
}
