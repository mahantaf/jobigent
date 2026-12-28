// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Review; docs/console/workspace.md). The
// Review tab (the plan's E5, §4.3, §17.3, §8): what a recruiter would see on this page, whichever engine reviewed it.
// The score as "page 78.4", the verdict in words with what it means, each flag beside it in its words; then the
// requirements and where the page proves each (the list the highlight works from), the screening filters, the top
// fixes, Gaps, the checks in code, and every other Scorecard row its engine records (review.ts narrows each engine's
// card). A fix already true of the page is never listed; one that lowers the score is Revise's. Its states: no review
// (Review and its price, issue 2019; the header's button on a projected page), a review running (a moving bar and its sentence), a review that
// stopped (its words and Review again, its parked job run again through the Ask). Every word is the API's or review.ts's; no ID shows.
// The highlight (issue 475, HighlightProvider.tsx): a requirement the page proves through a bullet, and a top fix about a bullet
// the page prints, can be pointed at and picked, and each is marked while what is pointed at or pinned is it or a
// bullet that proves it.

import { useState } from "react";
import { Ask } from "../../kit/Ask";
import { Button } from "../../kit/Button";
import { Fold } from "../../kit/Fold";
import { Pill, Tag } from "../../kit/Marks";
import { unescaped } from "../../kit/plain";
import { Job, unknownProgress } from "../../kit/Progress";
import { toast } from "../../kit/Toast";
import { QUEUED_AGAIN } from "../tonight/needs";
import { NOT_REVIEWED, NotReviewed } from "../tonight/NotReviewed";
import { REVIEW_LINE } from "../tonight/rows";
import { HINT_NARROW, HINT_WIDE, type List, fixId, requirementId } from "./highlight";
import { useHighlight, useTargetProps } from "./HighlightProvider";
import type { AnyTab, Read } from "./model";
import {
  ALL_DONE, COMPUTED, type Card, type Detail, HEADER_RUNS, LAST_REVIEW, NEW_PAGE_LINE, NO_CARD, NO_FIXES, NO_PAGE,
  NOT_REVIEWED_LINE, againTitle, type Requirement, RUNNING_WORDS, STOPPED, STOPPED_OUT, cardOf, gapsOf, lowerWords,
  type TopFix, pageScore, stateOf, topFixes, verdictOf, waitingWords,
} from "./review";

/** A row's why: its lines, its table as one line a row (so nothing is wider than the pane), and its note. */
function Why({ detail }: { readonly detail: Detail }) {
  return (
    <div className="rv-why">
      {detail.lines.map((l, i) => <p key={i}>{l}</p>)}
      {detail.rows.length ? (
        <ul className="rv-why-rows">
          {detail.rows.map((r, i) => (
            <li key={i}>
              {detail.cols.map(([k, name]) => r[k] ? (
                <span key={k} className="rv-cell"><span className="soft">{name}:</span> {r[k]}</span>
              ) : null)}
            </li>
          ))}
        </ul>
      ) : null}
      {detail.note ? <p className="soft">{detail.note}</p> : null}
    </div>
  );
}

/** A line with its why one click away, or the line alone when it has none. */
function Opens({ line, detail, row }: { readonly line: string; readonly detail: Detail | null; readonly row: string }) {
  return detail !== null
    ? <div data-row={row}><Fold summary={line}><Why detail={detail} /></Fold></div>
    : <p data-row={row}>{line}</p>;
}

function Lines({ lines, row, heading }: { readonly lines: readonly string[]; readonly row: string; readonly heading?: string }) {
  if (!lines.length) return null;
  return (
    <div className="ws-block" data-row={row}>
      {heading ? <h3 className="h-block">{heading}</h3> : null}
      <ul className="ws-lines">{lines.map((l, i) => <li key={i}>{l}</li>)}</ul>
    </div>
  );
}

function One({ line, row, soft = true }: { readonly line: string | null; readonly row: string; readonly soft?: boolean }) {
  return line ? <p className={soft ? "soft rv-one" : "rv-one"} data-row={row}>{line}</p> : null;
}

/** The score, the verdict in words and what it means, and the flags beside it; a page over the send line that still
 * reads revise says why in Python's words in place of what revise means (issue 1003). */
function Verdict({ card, read }: { readonly card: Card; readonly read: Read }) {
  const score = card.score ?? read.review?.score ?? null;
  const verdict = verdictOf(card.verdict ?? read.review?.verdict ?? null);
  const flags = read.review?.flags_said ?? [];
  return (
    <div className="rv-head" data-row="verdict">
      <div className="ws-row">
        {score !== null ? <span className="rv-score" data-row="score">{pageScore(score)}</span> : null}
        {card.engine === "v2" && card.most !== null ? (
          <span className="soft xs" data-row="most">{`of ${card.most}: the title is a screen, not scored`}</span>
        ) : null}
        {verdict ? <Pill tone={verdict.tone}>{verdict.said}</Pill> : null}
        {card.borderline ? <span data-row="borderline"><Tag title={card.borderline}>borderline</Tag></span> : null}
        {flags.map((f) => <span key={f} data-flag=""><Tag>{unescaped(f)}</Tag></span>)}
      </div>
      {card.held ? <p data-row="held" data-means="">{card.held}</p> : verdict ? <p data-means="">{verdict.means}</p> : null}
      {card.borderline ? <p className="soft xs">{card.borderline}</p> : null}
      <One line={card.unscored} row="unscored" />
      <Lines lines={card.mustHaves} row="must_haves" />
      <p className="soft xs">{COMPUTED}</p>
    </div>
  );
}

/** One requirement: where the page proves it and the quote; pointed at and picked when a bullet proves it. */
function RequirementRow({ q, i, list }: { readonly q: Requirement; readonly i: number; readonly list: List }) {
  const hl = useHighlight();
  const id = requirementId(list, q, i);
  const on = hl.marks.requirements.has(id);
  const t = useTargetProps({ kind: "requirement", id }, q.requirement, on);
  return (
    <li {...t} className={`rv-req${typeof t.className === "string" ? ` ${t.className}` : ""}`} data-requirement={i}
        data-where={q.where}>
      <Pill tone={q.where === "a bullet" ? "go" : q.where === "missing" ? "stop" : "wait"}>{q.where || "not placed"}</Pill>
      <span className="rv-req-text">
        <span className="hl-words">{q.requirement}</span>
        {q.evidence ? <span className="quote rv-evidence" data-evidence="">{q.evidence}</span> : null}
      </span>
    </li>
  );
}

/** The highlight's one line, above the requirements, while any row has a bullet to mark. */
function Hint() {
  const hl = useHighlight();
  if (hl.proofs.requirements.size === 0 && hl.proofs.fixes.size === 0) return null;
  return <p className="soft xs" data-hl-hint="">{hl.narrow ? HINT_NARROW : HINT_WIDE}</p>;
}

function Requirements({ rows, heading, row, list }: {
  readonly rows: readonly Requirement[]; readonly heading: string; readonly row: string; readonly list: List;
}) {
  if (!rows.length) return null;
  return (
    <div className="ws-block" data-row={row}>
      <h3 className="h-block">{heading}</h3>
      <ul className="rv-reqs">
        {rows.map((q, i) => <RequirementRow key={i} q={q} i={i} list={list} />)}
      </ul>
    </div>
  );
}

/** One top fix: its action, where, the bullet, why and the effect; pointed at and picked when the page prints its bullet. */
function FixRow({ f, i }: { readonly f: TopFix; readonly i: number }) {
  const hl = useHighlight();
  const id = fixId(f);
  const on = hl.marks.fixes.has(id);
  const t = useTargetProps({ kind: "fix", id }, `${f.do}${f.where ? ` ${f.where}` : ""}`, on);
  return (
    <li {...t} className={`rv-fix${typeof t.className === "string" ? ` ${t.className}` : ""}`} data-fix={i}>
      <p><b className="hl-words">{f.do}</b>{f.where ? <span className="soft">{` ${f.where}`}</span> : null}</p>
      {f.full.length ? (
        <details className="ws-orig rv-bullet">
          <summary className="quote">{f.bullet}</summary>
          {f.full.map((x, j) => <p key={j} className="quote">{x.label ? <b>{`${x.label}: `}</b> : null}{x.text}</p>)}
        </details>
      ) : f.bullet ? <p className="quote">{f.bullet}</p> : null}
      {f.why ? <p className="soft">{f.why}</p> : null}
      {f.shown ? <p className="xs" data-effect="">{`Expected effect: ${f.shown}`}</p> : null}
    </li>
  );
}

function Fixes({ card, read, openTab }: { readonly card: Card; readonly read: Read; readonly openTab: (tab: AnyTab) => void }) {
  const { top, done, lower } = topFixes(card, read);
  const sent = read.submitted_at !== null;
  return (
    <div className="ws-block" data-row="fixes">
      <h3 className="h-block">Top fixes</h3>
      {top.length ? (
        <ol className="rv-fixes">
          {top.map((f, i) => <FixRow key={i} f={f} i={i} />)}
        </ol>
      ) : <p className="soft" data-no-fixes="">{card.fixes.length === 0 ? NO_FIXES : done > 0 && lower === 0 ? ALL_DONE : NO_FIXES}</p>}
      {lower > 0 ? <p className="soft xs" data-lower="">{lowerWords(lower)}</p> : null}
      {!sent && (top.length > 0 || lower > 0) ? (
        <div className="ws-row">
          <Button kind="tonal" size="sm" onClick={() => openTab("revise")} data-revise-with="">Revise with these</Button>
          <span className="soft xs">Nothing is revised unless you ask.</span>
        </div>
      ) : null}
    </div>
  );
}

/** The Scorecard: every row its engine records, in the tab's order. */
function Scorecard({ card, read, openTab }: { readonly card: Card; readonly read: Read; readonly openTab: (tab: AnyTab) => void }) {
  const gaps = gapsOf(card, read);
  return (
    <>
      <Verdict card={card} read={read} />
      {card.engine === "v2" ? (
        <>
          <Lines lines={card.gates} row="gates" heading="Can't be sent as it stands" />
          <One line={card.uncertain} row="uncertain" />
          <Lines lines={card.flags} row={card.earlierRules ? "flags earlier_rules" : "flags"} />
        </>
      ) : null}
      {card.engine !== "typed" ? (
        <div className="ws-block" data-row="factors">
          <h3 className="h-block">How the score was made</h3>
          {card.factors.length ? (
            <ul className="rv-factors">
              {card.factors.map((f) => (
                <li key={f.factor}>
                  {f.detail !== null
                    ? <Fold summary={<span className="rv-factor"><span>{f.factor}</span><span className="num">{f.points}</span></span>}><Why detail={f.detail} /></Fold>
                    : <span className="rv-factor"><span>{f.factor}</span><span className="num">{f.points}</span></span>}
                </li>
              ))}
            </ul>
          ) : <p className="soft">No factors scored.</p>}
          {card.penalties ? <Opens line={card.penalties} detail={card.penaltyDetail} row="penalties" /> : null}
        </div>
      ) : null}
      <Hint />
      <Requirements rows={card.required} heading={card.heading} row="required" list="required" />
      <Requirements rows={card.preferred} heading="Preferred items, not scored" row="preferred" list="preferred" />
      <div className="ws-block" data-row="screening">
        <h3 className="h-block">Screening filters</h3>
        {card.screeningNote ? <p className="soft xs">{card.screeningNote}</p> : null}
        {card.screening.length ? (
          <ul className="rv-reqs">
            {card.screening.map((s, i) => (
              <li key={i} className="rv-req" data-screen={i}>
                <Pill tone={s.met === "Met" ? "go" : "stop"}>{s.met}</Pill>
                <span className="rv-req-text"><span>{s.requirement}</span>{s.detail ? <span className="soft">{s.detail}</span> : null}</span>
              </li>
            ))}
          </ul>
        ) : <p className="soft">None on this posting.</p>}
      </div>
      <Fixes card={card} read={read} openTab={openTab} />
      <Lines lines={gaps} row="gaps" heading="Gaps" />
      <One line={card.parkedOn} row="parked_on" />
      <One line={card.rescored} row="rescored" />
      <One line={card.rollback} row="rollback" />
      <One line={card.projected} row="projected" />
      {card.engine === "typed" ? <One line={card.summaryCopy} row="summary_copy" /> : null}
      <Lines lines={card.ruledTwo} row="ruled_two" />
      <Lines lines={card.credentialPairs} row="credential_pairs" />
      <div className="ws-block" data-row="reads">
        <One line={card.title} row="title" soft={false} />
        <One line={card.level} row="level" soft={false} />
        {card.engine === "v1" ? <One line={card.gut} row="gut" soft={false} /> : null}
      </div>
      {card.checks ? <div className="ws-block"><h3 className="h-block">Checks in code</h3><Opens line={card.checks} detail={card.checksDetail} row="checks" /></div> : null}
      {card.engine === "v2" ? <Lines lines={card.reported} row="reported" heading="Reported, no points" /> : null}
    </>
  );
}

export function ReviewTab({ read, openTab }: { readonly read: Read; readonly openTab: (tab: AnyTab) => void }) {
  const [asking, setAsking] = useState(false);
  const state = stateOf(read);
  const card = cardOf(read.review);
  const waiting = waitingWords(read);
  const last = card !== null ? <Scorecard card={card} read={read} openTab={openTab} /> : read.review !== null ? (
    <div className="rv-head" data-row="verdict">
      <div className="ws-row">
        {read.review.score !== null ? <span className="rv-score" data-row="score">{pageScore(read.review.score)}</span> : null}
        {verdictOf(read.review.verdict) ? <Pill tone={verdictOf(read.review.verdict)!.tone}>{verdictOf(read.review.verdict)!.said}</Pill> : null}
        {read.review.flags_said.map((f) => <span key={f} data-flag=""><Tag>{unescaped(f)}</Tag></span>)}
      </div>
      <p className="soft" data-no-card="">{NO_CARD}</p>
    </div>
  ) : null;
  let top = null;
  switch (state.state) {
    case "no_page":
      return <div className="ws-tab-body" data-tab-body="review" data-review="no_page"><p className="soft">{NO_PAGE}</p></div>;
    case "running":
      top = (
        <div data-review-job="running">
          <Job progress={unknownProgress(RUNNING_WORDS[state.job.state] ?? RUNNING_WORDS.running!, "Reviewing")} />
          {last !== null ? <p className="soft xs">{LAST_REVIEW}</p> : null}
        </div>
      );
      break;
    case "stopped":
      top = (
        <div className="ws-said-block" role="alert" data-review-job="stopped">
          <p className="ws-said stop">{STOPPED}</p>
          {read.submitted_at === null ? (
            <div className="ws-row">
              <Button kind="outlined" paid size="sm" onClick={() => setAsking(true)} data-review-again="">Review again</Button>
              <span className="soft xs">{STOPPED_OUT}</span>
            </div>
          ) : null}
        </div>
      );
      break;
    default:
      break;
  }
  const none = read.review === null && state.state !== "running" ? (
    <div className="ws-block" data-review="none">
      <h3 className="h-pane">{NOT_REVIEWED}</h3>
      {read.next_step === "review_new" ? <p data-projected-new="">{NEW_PAGE_LINE}</p> : null}
      <p>{NOT_REVIEWED_LINE}</p>
      {state.state === "none" && read.next_step === "review_new" ? <p className="soft xs">{HEADER_RUNS}</p>
        : state.state === "none" && read.submitted_at === null
          ? <NotReviewed posting={read.posting_id} company={read.company} said={false} /> : null}
    </div>
  ) : null;
  return (
    <div className="ws-tab-body" data-tab-body="review" data-review={state.state} data-engine={read.review?.engine}>
      {top}
      {waiting ? <p className="ws-said" data-waiting="">{waiting}</p> : null}
      {none}
      {last}
      {asking && state.state === "stopped" ? (                 // the parked job run again, as the classic console does:
        <Ask open={asking} onClose={() => setAsking(false)} action="send-to-model" kind="review_resume"   // POST /api/review refuses a parked one
             values={{ job_id: state.job.id }} body={{}} title={againTitle(read)} go="Review again" lines={[REVIEW_LINE]}
             onDone={() => toast(QUEUED_AGAIN)} data-k="ask" />
      ) : null}
    </div>
  );
}
