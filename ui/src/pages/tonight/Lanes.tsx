// Implements docs/architecture.md §6 (Proof, the new interface: Tonight; docs/console/tonight.md). The list, the plan's
// §4.1: the lanes under Needs you (Cards.tsx, issue 466): Ready to send, Almost ready, In motion, Next to tailor and
// Worth a look. Each row: the company with its tags (a listed company's Priority
// tag, in its own color in whatever lane it sits, the row's only mark of it; "yours" on his own postings; never a
// wave), the title on up to two lines, the track with the step in words, the review in words ("page 78.4, send"), the
// next step in words and one button; a posting's row its fit as "fit 71%", the reason on two lines with all of it on
// hover, and a company rule that leaves it no place as the rule's tag, its sentence on hover (`place_refused_said`,
// issue 487). No row draws a flag or a status pill (issue 669): the flags wait where the row opens. A posting with a
// note of his has the kit's muted note icon after its title, and nothing else (issue 700). The reason and the
// title wrap before they are cut. A job working on a row shows its progress (§4.15), one waiting for its batch how long and
// Now, and a row that offers Tailor has a tick for its list's Tailor selected (issue 2079). Rows and cards are keyed, so a refresh
// keeps focus, scroll and what is open. Each row's button, Skip and its menu (RowActions.tsx) and its motion as a read
// moves it (moves.ts) come with issue 467; each row is an item J and K move through. A click anywhere on a row but
// its button, Skip and its menu opens where Enter on it goes (issue 859): the posting's drawer over Tonight, at
// #/tonight/posting/:id, whose Open full page goes on to a page's workspace (issue 892). Each row carries Job page
// (issue 1091), and on a page CV and Questions (issue 1092), as buttons under its title (postings/RowLinks.tsx), and a
// row with a page shows its fit beside its review (issue 1092, Robin's review of Dec 6, items 6, 9 and 11). A posting
// the night's open check found closed has a "closed" tag with its date after its title (§2.3, issue 1278). A link whose
// page isn't read yet says it is being read, or Failed, why, Retry and Paste the description (postings/LinkRead.tsx,
// issue 1706), and goes by its link while it has no title.

import { type ReactNode, memo, useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { RowBatchWait } from "../../kit/BatchWait";
import { Button, type Kind } from "../../kit/Button";
import { TailorSelected } from "../../kit/TailorSelected";
import { Fit, Tag, PRIORITY_HOVER } from "../../kit/Marks";
import { NoteMark } from "../../kit/Notes";
import { Job } from "../../kit/Progress";
import { rowClickOpens } from "../../kit/rowClick";
import { Track } from "../../kit/Track";
import { toast } from "../../kit/Toast";
import { focusAfter, leave } from "./Cards";
import { NOT_BUILT } from "./needs";
import {
  type Action, type Filled, LANE_HINTS, LANE_TITLES, type Lane, type Row, type RunningJob, NO_SCORE, checkWord, grouped,
  reviewWords, rowView, ruledOut,
} from "./model";
import { NotReviewed } from "./NotReviewed";
import { useOpenAdd } from "../../add/Add";
import { type Drawn, arrive, followRow, heldBy, landedFlash } from "./moves";
import { LiveViewLink, NextStep, RowMenu, SkipButton, useRows } from "./RowActions";
import { knockoutWords } from "../postings/model";
import { FROM_TONIGHT, OPENED_HERE, openTo, pageOf, skippable, tailorable } from "./rows";
import { RowLinks } from "../postings/RowLinks";
import { ClosedTag } from "../postings/OpenCheck";
import { LinkReadActions, LinkReadLine, titleOf } from "../postings/LinkRead";

export { NOT_BUILT };

function useAct() {
  const navigate = useNavigate();
  const openAdd = useOpenAdd();
  return (action: Action | null) => {
    if (action !== null && "page" in action) {
      navigate(action.page.replace(/^#/, ""), FROM_TONIGHT);
      return;
    }
    if (action === null) {                               // the empty page's Add a posting opens Add (issue 476)
      openAdd("posting");
      return;
    }
    toast(NOT_BUILT);
  };
}

/** The title on up to two lines, and the note icon after it when he wrote a note on the posting (issue 700); under it
 * the row's Job page (issue 1091), and on a page its CV and Questions (issue 1092): Questions opens the posting's drawer
 * over Tonight at its form. */
function Title({ row }: { readonly row: Row }) {
  return (
    <>
      <div className="tn-ti-line">
        <div className="tn-ti">{titleOf(row)}</div>
        {row.note_count > 0 ? <NoteMark first={row.note_first} /> : null}
        <ClosedTag p={row} />
      </div>
      <div className="tn-links">
        <RowLinks url={row.url} applicationId={pageOf(row)} name={[row.company, titleOf(row)].filter(Boolean).join(", ")}
                  drawer={{ pathname: openTo(row), state: OPENED_HERE.state }} />
      </div>
    </>
  );
}

/** The evidence check's word after the fit or No score, soft (§17.2, issue 932); nothing for a checked posting. */
function CheckWord({ row }: { readonly row: Row }) {
  const word = checkWord(row);
  return word === null ? null : <>{" "}<span className="soft" data-check="">{word}</span></>;
}

/** The row's fit, or No score, soft, when it has none (issue 1657); Not read yet for one not read and with no page. */
function FitOrNone({ row }: { readonly row: Row }) {
  if (row.triage_verdict === null && row.resume_path === null) return <span className="soft tn-none">Not read yet</span>;
  return row.triage_score === null ? <span className="soft tn-none">{NO_SCORE}</span> : <Fit value={row.triage_score} />;
}

/** The tailor's warning where the row's review shows (§6, the classic queue's review cell; issue 932), whole. */
function Warning({ row }: { readonly row: Row }) {
  return row.tailor_warning ? <p className="tn-warn soft" title={row.tailor_warning} data-warning="">{`Warning: ${row.tailor_warning}`}</p> : null;
}

/** A listed company's Priority tag and "yours", before the company's name. */
function Tags({ priority, yours }: { readonly priority: number | undefined; readonly yours: boolean }) {
  return (
    <>
      {priority !== undefined ? <span className="tag prio" title={PRIORITY_HOVER}>{`Priority ${priority}`}</span> : null}
      {yours ? <Tag title="You added this posting">yours</Tag> : null}
    </>
  );
}

export function Section({ id, title, n, hint, aside, children }: {
  readonly id: string; readonly title: string; readonly n: number; readonly hint?: string;
  /** At the heading's right: Needs you's Show and Hide (issue 1085). */
  readonly aside?: ReactNode; readonly children: ReactNode;
}) {
  return (
    <section className="tn-sec" aria-labelledby={`tn-h-${id}`} data-section={id}>
      <div className="tn-sec-hd">
        <h2 id={`tn-h-${id}`} tabIndex={-1}>{title} <span className="tn-n">{grouped(n)}</span></h2>
        {hint ? <span className="tn-hint">{hint}</span> : null}
        {aside}
      </div>
      {children}
    </section>
  );
}

// --------------------------------------------------------------- the lanes

export interface LaneProps {
  readonly lane: Lane;
  /** The rows drawn, ghosts leaving among them. */
  readonly rows: readonly Drawn[];
  readonly count?: number;
  readonly filled: Filled;
  readonly jobs: ReadonlyMap<number, RunningJob>;
}

function buttonKind(filled: Filled, lane: Lane, row: Row, spends: boolean): Kind {
  if (filled.at === "row" && filled.lane === lane && filled.id === row.id) return "filled";
  return spends ? "outlined" : "tonal";
}

/** A row's motion: a ghost leaves (moments 4 and 5) and is gone; a row landing expands and flashes (moment 5); a row
 * whose review landed flashes once (moment 12). */
function useRowMotion(lane: Lane, drawn: Drawn) {
  const ref = useRef<HTMLLIElement>(null);
  const started = useRef(false);
  const { onGone, onArrived } = useRows();
  const { key, row, leaving, arriving, landed } = drawn;
  useLayoutEffect(() => {
    const el = ref.current;
    if (el === null || started.current) return;
    if (leaving) {
      started.current = true;
      leave(el, () => {
        // Only focus this row held and lost moves: to the row where a read put it, else on as moment 4 says.
        if (heldBy(row.id) && !followRow()) focusAfter(el, `tn-h-${lane}`);
        onGone(key);
      });
    } else if (arriving) {
      started.current = true;
      arrive(el, () => {
        started.current = false;
        onArrived(row.id);
      });
    } else if (landed) {
      landedFlash(el);
      onArrived(row.id);
    }
  }, [leaving, arriving, landed, key, lane, row.id, onGone, onArrived]);
  return ref;
}

interface RowProps {
  readonly lane: Lane;
  readonly drawn: Drawn;
  readonly filled: Filled;
  readonly jobs: ReadonlyMap<number, RunningJob>;
  /** Its tick for Tailor selected (issue 2079); none on a row that offers no Tailor. */
  readonly tick: { readonly on: boolean; readonly set: (id: number, on: boolean) => void } | null;
}

/** The row's tick, before its company. */
function Tick({ row, tick }: Pick<RowProps, "tick"> & { readonly row: Row }) {
  if (tick === null) return null;
  return (
    <label className="tick tn-tick">
      <input type="checkbox" checked={tick.on} onChange={(e) => tick.set(row.id, e.target.checked)}
             aria-label={`Tick ${[row.company, titleOf(row)].filter(Boolean).join(", ")}`} data-tick="" />
    </label>
  );
}

/** A queued job's words, or the line and Now of one that waits for a batch (issue 2079). */
function Queued({ row, said }: { readonly row: Row; readonly said: string }) {
  return <RowBatchWait row={row} fallback={<p className="soft" data-queued="">{said}</p>} />;
}

/** The row's own box: a J and K item, its id for focus to follow, and a ghost inert while it leaves. */
function Item({ lane, drawn, className, children }: { readonly lane: Lane; readonly drawn: Drawn; readonly className: string;
                                                      readonly children: ReactNode }) {
  const ref = useRowMotion(lane, drawn);
  const navigate = useNavigate();
  const { row, leaving } = drawn;
  return (
    <li ref={ref} className={className} data-k={leaving ? undefined : `row-${row.id}`} data-row={row.id}
        onClick={leaving ? undefined : (event) => {           // where Enter on the row goes (issue 859)
          if (rowClickOpens(event)) navigate(openTo(row), OPENED_HERE);
        }}
        data-leaving={leaving ? "" : undefined} data-nav={leaving ? undefined : ""} tabIndex={leaving ? undefined : -1}
        aria-label={leaving ? undefined : [row.company, titleOf(row)].filter(Boolean).join(", ")} inert={leaving}>
      {children}
    </li>
  );
}

/** A row with a page or on its way to one: the track, the review in words, the next step and its button; no flag and
 * no status pill (issue 669). */
function PageRow({ lane, drawn, filled, jobs }: Omit<RowProps, "tick">) {
  const { row } = drawn;
  const view = rowView(row, jobs);
  const review = reviewWords(row);
  return (
    <Item lane={lane} drawn={drawn} className="tn-item">
      <div className="tn-who">
        <div className="tn-co"><Tags priority={row.by_hand_priority} yours={row.added_by === "you"} /><span>{row.company}</span></div>
        <Title row={row} />
      </div>
      <div className="tn-trk"><Track at={view.at} /></div>
      <div className="tn-state">
        <p className="tn-fit" data-fit=""><FitOrNone row={row} /><CheckWord row={row} /></p>
        {view.busy ? <Job progress={view.busy} /> : null}
        {view.queued ? <Queued row={row} said={view.queued} /> : null}
        {view.busy || view.queued ? null : (
          <>
            {review ? (
              <p className="tn-review" data-review="">
                <span className="unit">page</span> <b data-score="">{review.score}</b>
                {review.after.map((word) => `, ${word}`).join("")}
              </p>
            ) : row.resume_path !== null ? <NotReviewed posting={row.id} company={row.company} /> : null}
            {review || row.resume_path !== null ? <Warning row={row} /> : null}
            {view.next ? <p className="tn-next">{`Next: ${view.next}`}</p> : null}
          </>
        )}
      </div>
      <div className="tn-end">
        <div className="tn-acts">
          <NextStep row={row} view={view} kind={buttonKind(filled, lane, row, view.spends)} />
          {view.live ? <LiveViewLink row={row} /> : null}
          {skippable(view, row) ? <SkipButton row={row} /> : null}
        </div>
        <RowMenu row={row} />
      </div>
    </Item>
  );
}

/** A posting with no page: its fit and its reason on two lines, Tailor and Skip; one not read yet says so. */
function PostRow({ lane, drawn, filled, jobs, tick }: RowProps) {
  const { row } = drawn;
  const view = rowView(row, jobs);
  const reason = ruledOut(row) ? row.triage_rationale : row.verdict_line ?? row.triage_rationale;   // why it was skipped (issue 1678)
  return (
    <Item lane={lane} drawn={drawn} className="tn-item post">
      <div className="tn-who">
        <div className="tn-co"><Tick row={row} tick={tick} /><Tags priority={row.by_hand_priority} yours={row.added_by === "you"} /><span>{row.company}</span></div>
        <Title row={row} />
      </div>
      <div className="tn-trk">
        <span><FitOrNone row={row} /><CheckWord row={row} /></span>
      </div>
      <div className="tn-state">
        <LinkReadLine row={row} />
        {view.busy ? <Job progress={view.busy} /> : null}
        {view.queued ? <Queued row={row} said={view.queued} /> : null}
        {!view.busy && !view.queued && reason ? <p className="tn-reason soft" title={reason}>{reason}</p> : null}
        {!view.busy && !view.queued && (row.place_refused_said || knockoutWords(row).length) ? (
          <div className="tn-marks">
            {row.place_refused_said ? (
              <span data-place=""><Tag title={row.place_refused_said.sentence}>{row.place_refused_said.tag}</Tag></span>
            ) : null}
            {knockoutWords(row).length ? <span data-knockout=""><Tag title={knockoutWords(row).join(" · ")}>knockout</Tag></span> : null}
          </div>
        ) : null}
      </div>
      <div className="tn-end">
        <div className="tn-acts">
          <NextStep row={row} view={view} kind={buttonKind(filled, lane, row, view.spends)} />
          <LinkReadActions row={row} kind={buttonKind(filled, lane, row, false)} />
          {skippable(view, row) ? <SkipButton row={row} /> : null}
        </div>
        <RowMenu row={row} />
      </div>
    </Item>
  );
}

/** A list's Select all and Tailor selected, at its heading's right (issue 2079). */
function Ticks({ lane, all, on, onAll }: { readonly lane: Lane; readonly all: readonly number[]; readonly on: readonly number[];
                                          readonly onAll: (ids: ReadonlySet<number>) => void }) {
  return (
    <span className="tn-ticks" data-ticks={lane}>
      <TailorSelected ids={on} size="sm" onDone={() => onAll(new Set())} />
      <label className="tn-selall">
        <input type="checkbox" checked={on.length === all.length} aria-label={`Select all in ${LANE_TITLES[lane]}`}
               ref={(el) => {
                 if (el) el.indeterminate = on.length > 0 && on.length < all.length;
               }}
               onChange={(e) => onAll(new Set(e.target.checked ? all : []))} data-select-all="" />
        <span aria-hidden="true">Select all</span>
      </label>
    </span>
  );
}

/** A lane. Memoized: a read that changes none of its props, the spend's after an action, redraws none of its rows. */
export const LaneSection = memo(function LaneSection({ lane, rows, count, filled, jobs }: LaneProps) {
  const staying = rows.filter((d) => !d.leaving).length;
  const [ticked, setTicked] = useState<ReadonlySet<number>>(new Set());
  const tickable = rows.filter((d) => !d.leaving && !pageShaped(d.row) && tailorable(rowView(d.row, jobs))).map((d) => d.row.id);
  const on = tickable.filter((id) => ticked.has(id));    // a tick whose row left the list, or offers no Tailor now, counts for nothing
  const set = (id: number, tick: boolean) => setTicked((was) => {
    const next = new Set([...was].filter((t) => tickable.includes(t)));
    if (tick) next.add(id);
    else next.delete(id);
    return next;
  });
  if (rows.length === 0 && lane !== "ready") return null;
  return (
    <Section id={lane} title={LANE_TITLES[lane]} n={count ?? staying} hint={LANE_HINTS[lane]}
             aside={tickable.length ? <Ticks lane={lane} all={tickable} on={on} onAll={setTicked} /> : null}>
      {staying === 0 && rows.length === 0 ? (
        <div className="tn-list tn-empty"><p><b>Nothing is ready to send yet.</b> A page lands here once it passes every check.</p></div>
      ) : (
        <ul className="tn-list">
          {rows.map((d) => (pageShaped(d.row)
            ? <PageRow key={d.key} lane={lane} drawn={d} filled={filled} jobs={jobs} />
            : <PostRow key={d.key} lane={lane} drawn={d} filled={filled} jobs={jobs}
                       tick={tickable.includes(d.row.id) ? { on: ticked.has(d.row.id), set } : null} />))}
        </ul>
      )}
    </Section>
  );
});

/** A row drawn as a page's: it has one, or a tailor is making it. */
function pageShaped(row: Row): boolean {
  return row.resume_path !== null || row.pending_job?.kind === "tailor_resume" || row.tailor_job_state === "running"
    || row.tailor_job_state === "queued";
}

/** The empty page's own panel: nothing to act on, and Add a posting, the page's filled button. */
export function EmptyQueue() {
  const act = useAct();
  return (
    <section className="tn-sec" aria-labelledby="tn-h-empty" data-section="empty">
      <div className="tn-list tn-empty">
        <h2 id="tn-h-empty" tabIndex={-1}>Your queue is empty</h2>
        <p>Pages show up here when the night's run finds a posting worth applying to. You can also add one yourself.</p>
        <div className="tn-row">
          <Button kind="filled" onClick={() => act(null)}>Add a posting</Button>
          <Button kind="outlined" onClick={() => act({ label: "Browse postings", page: "#/postings" })}>Browse postings</Button>
        </div>
      </div>
    </section>
  );
}
