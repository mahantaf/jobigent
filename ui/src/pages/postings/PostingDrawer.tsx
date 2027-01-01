// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The posting drawer; docs/console/postings.md).
// The posting drawer at #/postings/:id (the plan's R3, §4.2, §8, §17.1 and §17.5): the job title its heading, wrapped
// and never cut, the company under it, and his notes under them (kit/Notes.tsx, issue 700); locations, the job page, "Also posted at" with Split; the track; verdict, fit and version; one meta line saying where it came from, with
// no wave; how it was decided ("Sent to the model" for a rule's decision he sent on); "Archived <time> ..." on an
// archived one; the dates the table folds away; the role; where the fit lost points; the flags in his words; the
// requirement table in every drawer that shows a fit, open by default on a skip, each part's reading by the evidence
// check and a brief reply's why said, never an empty cell; the evidence check's line and its two lists beyond the rows;
// a knockout's items; the stored text in the serif face, quoted from the document; and cost so far with what each step
// was quoted, each step opening to its prompts, a fixed line when it can't be read (issue 931). The requirement and
// cost tables are cards on a phone. Its foot holds what the posting can do: Triage and Tailor on one no model has read,
// Tailor now and Cancel on a tailor queued for the night run, which the head says it waits for (issue 945), Tailor
// anyway on a knockout or a rejected skip (issue 1441), Send to the model on one a rule stopped, Unarchive or Archive, a rounded red button (issue 1091). It reads
// GET /api/postings/{id} and its cost on open, on focus when older than 30 s and after an action, never on a timer, so a
// refresh never moves its scroll, an open fold or focus. It traps focus; closing it goes back to #/postings and focus
// to the row that opened it. Tonight opens the same drawer over itself at #/tonight/posting/:id (issue 892), and
// wherever it opens a posting with a page has Open full page beside its heading, to its workspace's Review tab. One
// panel everywhere (issue 998): Go to job posting beside it on any posting with a site, and on a posting with a page
// its page block (PageBlock.tsx), the page's next step and its review's comments; a posting's text and its
// requirements are drawn without the escapes its board wrote (kit/plain.ts).
// Issue 1092 (Robin's review of Dec 6): a posting with a page has Your CV, opened or downloaded, and Form questions,
// its form's questions and drafts (DrawerPage.tsx), which a row's Questions opens the drawer at. Issue 1706: a link whose
// page isn't read yet says so, with Retry and Paste the description once its read failed, and a posting he added has Add
// its link, or Change its link, under its places (LinkRead.tsx).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { UNREACHABLE, send } from "../../api/client";
import type { PostingDetail } from "../../api/planned";
import { afterAction, queryOptions } from "../../api/queries";
import { Ask } from "../../kit/Ask";
import { RowBatchWait, readAgainMs } from "../../kit/BatchWait";
import { Button } from "../../kit/Button";
import { Drawer } from "../../kit/Drawer";
import { ClosedTag, openCheckWords } from "./OpenCheck";
import { LinkControl, LinkReadActions, LinkReadLine, titleOf } from "./LinkRead";
import { Fit, Pill, Tag, type Tone } from "../../kit/Marks";
import { type BoxNote, PostingNotes } from "../../kit/Notes";
import { unescaped } from "../../kit/plain";
import { toast } from "../../kit/Toast";
import { Track } from "../../kit/Track";
import { CostTable } from "../workspace/CostTable";
import { COST_FAILED, costHeading } from "../workspace/model";
import { PageBlock } from "./PageBlock";
import { CvBlock, FormQuestions } from "./DrawerPage";
import { opensAtForm } from "./links";
import { NightCancelButton, TailorAnywayButton, TailorButton, TriageButton, UnarchiveButton } from "./Actions";
import {
  type CheckItem, type Reading, type TableRow, archivedWords, cameFrom, checkLine, checkLists, datesWords, decidedWords, foldWords,
  lossLines, sendLines, sentOn, showsFit, stageOf, tableOpens, tableRows,
} from "./drawer";
import {
  ARCHIVED, ARCHIVE_HOVER, RULE_TAGS, VERDICT_WORDS, fullDate, knockoutWords, linkLabel, nameOf, nightTailor, notRead,
  offersAnyway, saidOf, settled,
} from "./model";
import "./drawer.css";

const TONE: Readonly<Record<string, Tone>> = { apply: "go", consider: "accent", skip: "stop", blocked: "stop" };

function Block({ title, children, k }: { title: string; children: ReactNode; k: string }) {
  return (
    <section className="pd-block" data-part={k}>
      <h3 className="pd-h">{title}</h3>
      {children}
    </section>
  );
}

/** The posting's places and links: each of the group's links by its location, then "Also posted at" with Split. */
function Where({ p }: { p: PostingDetail }) {
  const client = useQueryClient();
  const split = async (id: number) => {
    try {
      await send("post", "/api/postings/{posting_id}/split", { path: { posting_id: id } });
    } catch (e) {
      toast(saidOf(e, UNREACHABLE));
      return;
    }
    toast("Split: it waits untriaged as a row of its own.");
    void afterAction(client);
  };
  const pasted = p.url.startsWith("pasted:");
  return (
    <div className="pd-where" data-part="where">
      <p className="pd-line">
        <span data-locations="">{p.location ?? "No location"}</span>
        {pasted ? <span className="soft">{" · pasted, with no job page"}</span> : (
          <>
            {" · "}
            <a href={p.url} target="_blank" rel="noopener noreferrer" data-job-page="">{`The job page, ${linkLabel(p.url)}`}</a>
          </>
        )}
        {" "}<LinkControl p={p} />
      </p>
      {p.link_read ? (
        <div className="pd-block" data-part="link-read">
          <LinkReadLine row={p} />
          <div className="lr-acts"><LinkReadActions row={p} /></div>
        </div>
      ) : null}
      {p.copies.length ? (
        <div data-also="">
          <h3 className="pd-h">Also posted at</h3>
          <ul className="pd-list">
            {p.copies.map((c) => (
              <li key={c.id} data-copy={c.id}>
                <span>{c.location ?? "no location"}</span>{" · "}
                <a href={c.url} target="_blank" rel="noopener noreferrer">{linkLabel(c.url)}</a>
                {c.on_board ? null : <span className="soft">{" · off its board"}</span>}{" "}
                <Button kind="quiet" size="sm" title="Not the same job: make it a row of its own, waiting untriaged like any other"
                        onClick={() => void split(c.id)} data-split={c.id}>Split</Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function Requirements({ p }: { p: PostingDetail }) {
  const rows = tableRows(p);
  const [open, setOpen] = useState(tableOpens(p));        // the drawer's own: a refresh never closes it
  if (!rows.length) {
    return <Block title="Requirements" k="requirements"><p className="pd-line soft">No requirements listed.</p></Block>;
  }
  return (
    <section className="pd-block" data-part="requirements">
      <details className="fold pd-req" open={open} onToggle={(e) => setOpen(e.currentTarget.open)} data-req-fold="">
        <summary>{foldWords(rows)}</summary>
        <div className="fold-body pd-req-wrap">
          <table className="tbl cards pd-req-tbl">
            <thead>
              <tr>
                <th scope="col">Requirement</th><th scope="col">Status</th><th scope="col">Evidence and why</th>
                <th scope="col" className="r">Weight</th>
              </tr>
            </thead>
            <tbody>{rows.map((r) => <ReqRow key={r.n} r={r} />)}</tbody>
          </table>
          {(p.triage_fields?.soft ?? []).length ? (
            <p className="pd-line soft" data-soft="">{`Soft skills, not scored: ${(p.triage_fields?.soft ?? []).join(", ")}.`}</p>
          ) : null}
        </div>
      </details>
    </section>
  );
}

/** A row's or a part's evidence, each fact as its project and text, its id on hover; then its why, never empty (a brief
 * reply's is said from its status and facts); why Python counted it missing; and the check's reading with its why. */
function EvidenceList({ r }: { r: Reading }) {
  return (
    <>
      {r.evidence.length ? (
        <ul className="pd-parts">
          {r.evidence.map((e) => <li key={e.id} title={e.id}>{e.project ? `${e.project}: ${e.text}` : e.text}</li>)}
        </ul>
      ) : null}
      <span className="pd-sub" data-why-of="">{r.why}</span>
      {r.mark ? <span className="pd-sub pd-mark" data-mark="">{r.mark}</span> : null}
      {r.ruling !== null ? <span className="pd-sub" data-ruling="">{`The check: ${r.ruling}`}</span> : null}
      {r.checkWhys.map((w, i) => <span key={i} className="pd-sub" data-check-why="">{w}</span>)}
    </>
  );
}

function ReqRow({ r }: { r: TableRow }) {
  return (
    <tr data-req={r.n}>
      <td className="first">
        <span className="quote">{r.text}</span>
        <span className="pd-sub">{[r.section, r.kind, r.join].filter(Boolean).join(" · ")}</span>
        {r.parts.length > 1 ? (
          <ul className="pd-parts">
            {r.parts.map((part, i) => (
              <li key={i}>
                <span className="quote">{part.text}</span>
                <span className="pd-sub">{[part.kind, part.optional ? "optional" : "", part.status].filter(Boolean).join(" · ")}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </td>
      <td data-status="" data-l="Status">
        {r.status}
        {r.claimed ? <span className="pd-sub">{`the reply said ${r.claimed}`}</span> : null}
      </td>
      <td data-evidence="" data-l="Evidence and why">
        {r.parts.length > 1 ? r.parts.map((part, i) => (
          <div key={i} className="pd-part-ev" data-part-evidence={i + 1}>
            <span className="pd-sub">{`${part.text}:`}</span>
            <EvidenceList r={part} />
          </div>
        )) : <EvidenceList r={r} />}
      </td>
      <td className="r" data-l="Weight">
        {r.scored ? r.weight ?? "" : <span className="pd-sub">not scored: every part is soft, eligibility or optional</span>}
      </td>
    </tr>
  );
}

/** One of the check's lists: the item or part, its evidence ("no evidence" with none, for the support it found), and
 * the check's words. */
function CheckList({ title, hint, items, k, bare }: { title: string; hint: string; items: readonly CheckItem[]; k: string;
                                                     bare?: boolean }) {
  if (!items.length) return null;
  return (
    <Block title={title} k={k}>
      <p className="pd-line soft">{hint}</p>
      <ul className="pd-list">
        {items.map((item, i) => (
          <li key={i} data-check-item="">
            <span className="quote">{item.name}</span>
            {bare ? null : item.evidence.length ? (
              <ul className="pd-parts">
                {item.evidence.map((e) => <li key={e.id} title={e.id}>{e.project ? `${e.project}: ${e.text}` : e.text}</li>)}
              </ul>
            ) : <span className="pd-sub">no evidence</span>}
            {item.note ? <span className="pd-sub">{item.note}</span> : null}
          </li>
        ))}
      </ul>
    </Block>
  );
}

/** The evidence check's two lists beyond the rows (§2.4), neither scored. */
function CheckLists({ p }: { p: PostingDetail }) {
  const { found, left } = checkLists(p);
  return (
    <>
      <CheckList title="The check also found" k="check-found" items={found}
                 hint="Support the check found for rows triage marked missing. This doesn't change the score." />
      <CheckList title="Not in the rows" k="check-left" items={left} bare
                 hint="Requirements triage left out. They don't change the score." />
    </>
  );
}

/** The knockout (§2.6, Knockouts): a flag, never a rejection, each hard minimum the record fails with its quote. */
function Knocked({ p }: { p: PostingDetail }) {
  const words = knockoutWords(p);
  if (!words.length) return null;
  const skipped = typeof p.knockout?.skipped === "string";
  return (
    <Block title="Knockout" k="knockout">
      <p className="pd-line">{skipped ? "Tailored anyway: the knockout check was skipped." : "A must-have this posting asks for is missing from your record."}</p>
      <ul className="pd-list">{words.map((w) => <li key={w}>{w}</li>)}</ul>
    </Block>
  );
}

function Lost({ p }: { p: PostingDetail }) {
  const lost = lossLines(p.score_account);
  if (lost === null) return null;
  return (
    <Block title="Where the fit lost points" k="lost">
      {lost.lines.length ? (
        <ul className="pd-list">
          {lost.lines.map((l, i) => (
            <li key={i}>
              {l.text}
              {l.parts.length ? <ul className="pd-parts">{l.parts.map((part, j) => <li key={j}>{part}</li>)}</ul> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {lost.after.map((line) => <p key={line} className="pd-line">{line}</p>)}
    </Block>
  );
}

/** A reply with no notes: the same list on every render, since the note box takes a new one as a new read and drops the
 * note he just wrote (issue 1462). */
const NO_NOTES: readonly BoxNote[] = [];

/** The flags in his words, what each tests: those to review first on a line of their own, then the rest. */
function Flags({ p }: { p: PostingDetail }) {
  const first = p.review_first_said ?? [];
  const rest = p.triage_flags_said.filter((f) => !first.includes(f));
  if (!first.length && !rest.length) return null;
  return (
    <Block title="Flags" k="flags">
      {first.length ? <p className="pd-line" data-review-first=""><b>Review first:</b>{` ${first.join(" · ")}`}</p> : null}
      {rest.length ? <ul className="pd-list">{rest.map((f) => <li key={f}>{f}</li>)}</ul> : null}
    </Block>
  );
}

function Cost({ id }: { id: number }) {
  const read = useQuery(queryOptions("postingCost", { postingId: id }));
  if (read.data === undefined) {
    return read.error ? (
      <section className="pd-block" data-part="cost"><p className="pd-line soft" data-cost-failed="">{COST_FAILED}</p></section>
    ) : null;
  }
  return (
    <Block title={costHeading(read.data)} k="cost">
      <CostTable cost={read.data} className="tbl pd-cost" />
    </Block>
  );
}

/** Send to the model: a posting a rule stopped goes to the model, asked first with the triage's price. */
export function SendToModel({ row, size = "sm" }: {
  row: { id: number; title: string | null; company: string | null; triage_rationale: string | null };
  size?: "sm" | "md";
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button kind="outlined" paid size={size} title="Let the model read it, as if no rule had stopped it"
              onClick={() => setOpen(true)} data-act="send">Send to the model</Button>
      <Ask open={open} onClose={() => setOpen(false)} action="override" values={{ posting_id: row.id }}
           title={`Send ${nameOf(row)} to the model?`} go="Send to the model" lines={sendLines(row)}
           onDone={() => toast("Sent to the model. Its triage is queued.")} data-k="ask" />
    </>
  );
}

/** What the posting can do, in the drawer's foot; null when it can do nothing here. */
function Foot({ p }: { p: PostingDetail }) {
  const client = useQueryClient();
  const archive = async () => {
    try {
      await send("post", "/api/postings/{posting_id}/archive", { path: { posting_id: p.id } });
    } catch (e) {
      toast(saidOf(e, UNREACHABLE));
      return;
    }
    toast(ARCHIVED);
    void afterAction(client);
  };
  const parts: ReactNode[] = [];
  if (p.archived_at !== null) parts.push(<UnarchiveButton key="un" row={p} />);
  else {
    if (nightTailor(p)) parts.push(<TailorButton key="tn" row={p} now />, <NightCancelButton key="nc" row={p} />);   // #945
    if (notRead(p)) parts.push(<TriageButton key="t" row={p} />, <TailorButton key="tl" row={p} />);
    if (offersAnyway(p)) parts.push(<TailorAnywayButton key="ka" row={p} />);
    if (canSend(p)) parts.push(<SendToModel key="s" row={p} />);
    if (!settled(p)) {
      parts.push(<Button key="a" kind="danger" size="sm" className="pd-archive" title={ARCHIVE_HOVER}
                         onClick={() => void archive()} data-act="archive">Archive</Button>);
    }
  }
  return <div className="pd-foot">{parts}</div>;
}

function canSend(p: PostingDetail): boolean {
  return p.decided_by === "gate_1" && !sentOn(p) && p.state !== "expired" && !p.triage_pending;
}

function hasFoot(p: PostingDetail): boolean {
  return p.archived_at !== null || notRead(p) || canSend(p) || offersAnyway(p) || nightTailor(p) || !settled(p);
}

function Body({ p, from }: { p: PostingDetail; from: string }) {
  const location = useLocation();
  const page = typeof p.page_application_id === "number" ? p.page_application_id : null;
  const decided = decidedWords(p);
  const archived = archivedWords(p);
  const rule = p.decided_by === "gate_1" && p.gate_1_reason ? RULE_TAGS[p.gate_1_reason] ?? null : null;
  const role = typeof p.triage_fields?.actually_about === "string" ? p.triage_fields?.actually_about : null;
  const fit = showsFit(p);
  const check = checkLine(p);
  const open = openCheckWords(p);                      // the night's open check (§2.3, issue 1278)
  return (
    <div className="pd-body" data-drawer-body={p.id}>
      <PostingNotes postingId={p.id} notes={p.notes ?? NO_NOTES} />
      {archived ? <p className="pd-archived" data-archived="">{archived}</p> : null}
      <Where p={p} />
      <Track at={stageOf(p)} full />
      <div className="pd-verdict" data-part="verdict">
        {p.triage_verdict ? <Pill tone={TONE[p.triage_verdict] ?? "plain"}>{VERDICT_WORDS[p.triage_verdict]}</Pill>
          : <Pill>Not read yet</Pill>}
        <Fit value={p.triage_score} />
        {p.variant ? <span data-version="">{`Version ${p.variant}`}</span> : null}
        {rule ? <Tag title="The rule that decided it, with no model call">{rule}</Tag> : null}
        <ClosedTag p={p} />
      </div>
      {typeof p.page_application_id === "number" ? <PageBlock applicationId={p.page_application_id} from={from} /> : null}
      {p.outside_said ? <Block title="The page" k="outside"><p className="pd-line" data-outside="">{p.outside_said}</p></Block> : null}
      <p className="pd-meta" data-meta="">{cameFrom(p)}</p>
      <p className="pd-line soft" data-dates="" title={fullDate(p.last_activity_at)}>{datesWords(p)}</p>
      {open ? <p className="pd-line" data-open-check="">{open}</p> : null}
      {p.pending_job?.night ? <p className="pd-line" data-night="">{p.pending_job.night_said}</p> : null}
      <RowBatchWait row={p} />
      {decided && !(p.triage_pending && p.pending_job?.batch) ? <p className="pd-line" data-decided="">{decided}</p> : null}
      {check ? <p className="pd-line" data-check="">{check}</p> : null}
      {p.verdict_line || (p.triage_rationale && p.decided_by !== null) ? (
        <p className="pd-line" data-why="">{p.verdict_line ?? p.triage_rationale}</p>
      ) : null}
      {page !== null ? <CvBlock applicationId={page} score={p.review_score ?? null} verdict={p.review_verdict ?? null} /> : null}
      {page !== null ? <FormQuestions applicationId={page} from={from} focus={opensAtForm(location.state) ? location.key : null} /> : null}
      {role ? (
        <Block title="The role" k="role">
          <p className="pd-line">{role}</p>
          {p.triage_fields?.title_misleading ? (
            <p className="pd-line pd-warn">Misleading title: the work is a different kind of job than the title says.</p>
          ) : null}
        </Block>
      ) : null}
      <Lost p={p} />
      <Flags p={p} />
      <Knocked p={p} />
      {fit ? <Requirements p={p} /> : null}
      {fit ? <CheckLists p={p} /> : null}
      <Block title="The posting, as stored" k="text">
        {p.jd_text ? <div className="pd-jd quote" tabIndex={0} role="region" aria-label="The posting's text" data-jd="">{unescaped(p.jd_text)}</div>
          : <p className="pd-line soft">This posting has no stored text.</p>}
      </Block>
      <Cost id={p.id} />
    </div>
  );
}

export interface PostingDrawerProps {
  readonly id: number | null;
  readonly onClose: () => void;
  /** The page it opens over, which the workspace's Back returns to: "/postings" or "/tonight". */
  readonly from?: string;
}

/** Where Open full page goes: the workspace's Review tab of the posting's page, or null with no page (issue 892). */
export function fullPageOf(p: Pick<PostingDetail, "page_application_id">): string | null {
  return typeof p.page_application_id === "number" ? `/page/${p.page_application_id}/review` : null;
}

/** Where Go to job posting goes: the posting's own link on its site, or null for a pasted posting, which has none
 * (issue 998). */
export function jobPostingOf(p: Pick<PostingDetail, "url">): string | null {
  return p.url.startsWith("pasted:") ? null : p.url;
}

/** Go to job posting: the posting on its own site, in a new tab (issue 998, Robin, Dec 6, item 8). */
function JobPosting({ url }: { readonly url: string }) {
  return (
    <a className="btn outlined sm pd-site" href={url} target="_blank" rel="noopener noreferrer"
       data-job-posting=""><span className="btn-label">Go to job posting</span></a>
  );
}

/** Open full page: the posting's workspace, as a Tonight row with a page opened it before issue 892. */
function FullPage({ to, from }: { readonly to: string; readonly from: string }) {
  const navigate = useNavigate();
  return (
    <Button kind="outlined" size="sm" className="pd-full" onClick={() => navigate(to, { state: { from } })}
            data-full-page="">Open full page</Button>
  );
}

/** The drawer over the list: open while the address names a posting. */
export function PostingDrawer({ id, onClose, from = "/postings" }: PostingDrawerProps) {
  const [shown, setShown] = useState<number | null>(id);
  if (id !== null && id !== shown) setShown(id);
  const read = useQuery({ ...queryOptions("posting", { postingId: shown ?? 0 }), enabled: shown !== null,
                          refetchIntervalInBackground: false,
                          refetchInterval: (query) => readAgainMs([query.state.data?.pending_job]) });   // issue 2456
  const p = read.data as PostingDetail | undefined;          // its open parts typed (planned.ts)
  const title = p ? titleOf(p) ?? "No title" : read.error ? "This posting" : "Loading the posting";
  const sub = p ? p.company ?? "No company" : undefined;
  const full = p ? fullPageOf(p) : null;
  const site = p ? jobPostingOf(p) : null;
  const aside = full === null && site === null ? null : (
    <div className="pd-head-acts" data-head-acts="">
      {full !== null ? <FullPage to={full} from={from} /> : null}
      {site !== null ? <JobPosting url={site} /> : null}
    </div>
  );
  return (
    <Drawer open={id !== null} onClose={onClose} title={title} {...(sub === undefined ? {} : { sub })}
            {...(aside === null ? {} : { aside })}
            data-k="posting-drawer" {...(p && hasFoot(p) ? { footer: <Foot p={p} /> } : {})}>
      {p ? <Body key={p.id} p={p} from={from} /> : read.error ? (
        <p className="pd-line" role="alert" data-drawer-error="">
          {read.error.message}{" "}
          <Button kind="outlined" size="sm" onClick={() => void read.refetch()}>Try again</Button>
        </p>
      ) : <p className="pd-line soft" role="status">Loading the posting.</p>}
    </Drawer>
  );
}
