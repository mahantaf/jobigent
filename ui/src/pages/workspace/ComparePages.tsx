// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, Compare; docs/console/workspace.md).
// Compare's two pages (the plan's §4.4, §7.1 moment 13, §17.3): side by side, each with its marks (green new, red
// struck through removed, blue moved, the changed words marked inside a reworded bullet) and "Open in a new tab" under
// it; or One page, switch, Current and Revised in the same place, cross-fading in 160 ms so what changed blinks. Each
// page is its PDF drawn by pdf.js (pdf.ts), the current one from the bytes the page column already holds, the revised
// one from GET /api/jobs/{job_id}/revised/resume, its marks found in the text layer by issue 449's rule (find.ts),
// only where a bullet is found whole and once; a PDF that can't be had (sample mode holds none) shows its page as text,
// each bullet marked, with the client's sentence. On a phone the pages are the switch, as text. Pointing at a change
// in the list outlines its bullet on both pages.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ApiError, SAMPLE_NO_PDF, inSample } from "../../api/client";
import { Pill } from "../../kit/Marks";
import { Segmented } from "../../kit/Segmented";
import {
  type Compare, NOT_FOUND, OPEN_TAB, type PageMark, type Run, SIDE_WORDS, type Side, SWITCH_LINE, type View,
  WHICH_LABEL, bulletsOf, marksOn, scoreWords, sideLabels,
} from "./compare";
import { type Found, findMarks } from "./find";
import { NO_TEXT, type PageView } from "./model";
import { type Doc, drawPage, openDoc, pdfBytes, revisedBytes } from "./pdf";

const SHEET_RATIO = 11 / 8.5;
const GAP_PX = 16;

type Loaded = { readonly doc: Doc } | { readonly error: string; readonly sample: boolean } | null;

/** A page's document, opened once its bytes land, and again only when `id` changes. */
function useDoc(id: string, load: () => Promise<ArrayBuffer>): Loaded {
  const [loaded, setLoaded] = useState<Loaded>(null);
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    let gone = false;
    setLoaded(null);
    latest.current().then(openDoc).then(
      (doc) => { if (!gone) setLoaded({ doc }); },
      (e: unknown) => {
        if (gone) return;
        const said = e instanceof Error ? e.message : String(e);
        setLoaded({ error: said, sample: e instanceof ApiError && said === SAMPLE_NO_PDF });
      },
    );
    return () => { gone = true; };
  }, [id]);
  return loaded;
}

/** The width of an element's content, followed as it changes. */
function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (el === null) return undefined;
    const measure = () => setWidth(Math.floor(el.clientWidth));
    measure();
    if (typeof ResizeObserver !== "function") return undefined;
    let frame = 0;
    const watch = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    });
    watch.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      watch.disconnect();
    };
  }, []);
  return [ref, width];
}

// --------------------------------------------------------------- a page as text, marked

/** A bullet's words as this page prints them: its own changed runs marked inside, the rest plain. */
function Words({ runs, side }: { readonly runs: readonly Run[]; readonly side: Side }) {
  return (
    <>
      {runs.map((r, i) => {
        const text = `${i > 0 ? " " : ""}${r.text}`;
        if (r.kind === "same") return <span key={i}>{text}</span>;
        return side === "current"
          ? <del key={i} className="cmp-w" data-word="removed">{text}</del>
          : <ins key={i} className="cmp-w" data-word="added">{text}</ins>;
      })}
    </>
  );
}

/** One page as text, in print order by section and role, each changed bullet marked. */
export function MarkedText({ page, marks, pointed, side }: {
  readonly page: PageView; readonly marks: Map<string, PageMark>; readonly pointed: number | null; readonly side: Side;
}) {
  return (
    <div className="ws-text quote cmp-text" aria-label={`${SIDE_WORDS[side]}, as text`} data-text-page={side}>
      {page.sections.map((s) => (
        <section key={s.section}>
          <h3>{s.section}</h3>
          {s.roles.map((r, i) => (
            <div key={`${r.role}:${i}`}>
              <p className="ws-role">{r.role}</p>
              <ul>
                {r.bullets.map((b, j) => {
                  const m = marks.get(JSON.stringify([s.section, r.role, j + 1])) ?? null;
                  const cls = [b.text === null ? "gone" : "", m ? `cmp-m cmp-${m.mark}` : "", m && m.at === pointed ? "cmp-on" : ""]
                    .filter(Boolean).join(" ");
                  return (
                    <li key={`${b.key}:${j}`} data-bullet={b.key} className={cls || undefined}
                        data-change={m?.at} data-mark={m?.mark}>
                      {m?.runs ? <Words runs={m.runs} side={side} /> : b.text ?? NO_TEXT}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}

// --------------------------------------------------------------- a page as its PDF, marked

/** One sheet: grey while it draws, then its canvas and text layer, and over them its marks' boxes. */
function Sheet({ doc, n, width, label, found, pointed, side, onDrawn }: {
  readonly doc: Doc; readonly n: number; readonly width: number; readonly label: string; readonly found: readonly Found[];
  readonly pointed: number | null; readonly side: Side; readonly onDrawn: (n: number, width: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [drawn, setDrawn] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (el === null || width <= 0) return undefined;
    let stale = false;
    drawPage(doc, n, el, width, () => stale).then(() => {
      if (stale) return;
      setDrawn(true);
      onDrawn(n, width);
    }, () => {});
    return () => { stale = true; };
  }, [doc, n, width, onDrawn]);
  const sheet = n - 1;
  return (
    <div className={`ws-sheet cmp-sheet${drawn ? " drawn" : ""}`} role="img" aria-label={label} data-sheet={n}
         style={drawn ? undefined : { width, height: Math.round(width * SHEET_RATIO) }}>
      <div ref={box} className="ws-sheet-in" />
      <div className="cmp-layer" aria-hidden="true">
        {found.flatMap((f) => [
          ...f.lines.filter((b) => b.sheet === sheet).map((b, i) => (
            <span key={`l${f.at}:${i}`} className={`cmp-box cmp-${f.mark}${f.at === pointed ? " cmp-on" : ""}`}
                  data-change={f.at} data-mark={f.mark}
                  style={{ left: b.left - 2, top: b.top - 1, width: b.width + 4, height: b.height + 2 }} />
          )),
          ...f.words.filter((b) => b.sheet === sheet).map((b, i) => (
            <span key={`w${f.at}:${i}`} className={`cmp-wbox cmp-w-${side}`} data-word-of={f.at}
                  style={{ left: b.left, top: b.top, width: b.width, height: b.height }} />
          )),
        ])}
      </div>
    </div>
  );
}

/** A page's PDF drawn at `width`, its marks found once every sheet is drawn at that width, and again when its marks
 * change. */
function MarkedPdf({ doc, page, marks, pointed, side, width }: {
  readonly doc: Doc; readonly page: PageView; readonly marks: Map<string, PageMark>; readonly pointed: number | null;
  readonly side: Side; readonly width: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const drawn = useRef(new Map<number, number>());
  const [ready, setReady] = useState<number | null>(null);          // the width every sheet is drawn at
  const [found, setFound] = useState<{ width: number; marks: Found[] } | null>(null);
  const onDrawn = useCallback((n: number, at: number) => {
    drawn.current.set(n, at);
    if (doc.numPages === drawn.current.size && [...drawn.current.values()].every((w) => w === at)) setReady(at);
  }, [doc]);
  useLayoutEffect(() => {
    if (ready === null || ready !== width) return;
    const sheets = Array.from(box.current?.querySelectorAll<HTMLElement>(".cmp-sheet") ?? []);
    const wanted = bulletsOf(page, marks).filter((b) => b.mark !== null).map((b) => ({ mark: b.mark!, text: b.text }));
    setFound({ width, marks: findMarks(sheets, wanted) });
  }, [ready, width, page, marks]);
  const now = found !== null && found.width === width;
  const shown = now ? found.marks : [];
  const missing = now ? marks.size - shown.length : 0;
  const n = doc.numPages;
  return (
    <div ref={box} className="ws-sheets cmp-sheets" data-pdf-page={side} data-found={now ? shown.length : undefined}>
      {Array.from({ length: n }, (_, i) => (
        <Sheet key={i} doc={doc} n={i + 1} width={width} label={`${SIDE_WORDS[side]}, page ${i + 1} of ${n}`}
               found={shown} pointed={pointed} side={side} onDrawn={onDrawn} />
      ))}
      {missing > 0 ? <p className="xs soft" data-not-found={missing}>{NOT_FOUND}</p> : null}
    </div>
  );
}

/** One page: its PDF with marks, or, with no PDF to be had, its text with marks and the client's sentence. */
function OnePage({ side, compare, pointed, width, load, loadId, asText }: {
  readonly side: Side; readonly compare: Compare; readonly pointed: number | null; readonly width: number;
  readonly load: () => Promise<ArrayBuffer>; readonly loadId: string; readonly asText: boolean;
}) {
  const loaded = useDoc(asText ? `text:${loadId}` : loadId, asText ? () => Promise.reject(new Error("")) : load);
  const page = compare[side];
  const key = JSON.stringify([compare.changes, compare.current, compare.revised]);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- a refresh with the same changes keeps the same marks
  const marks = useMemo(() => marksOn(compare, side), [key, side]);
  if (asText || (loaded !== null && "error" in loaded)) {
    return (
      <>
        {!asText && loaded !== null && "error" in loaded ? (
          <p className={loaded.sample ? "ws-said" : "ws-said stop"} data-pdf-error="">{loaded.error}</p>
        ) : null}
        <MarkedText page={page} marks={marks} pointed={pointed} side={side} />
      </>
    );
  }
  if (loaded === null) {
    return (
      <div className="ws-sheets">
        <div className="ws-sheet skel-sheet" aria-hidden="true" style={{ height: Math.round(width * SHEET_RATIO) }} />
        <p className="vh" role="status">Loading the page.</p>
      </div>
    );
  }
  return <MarkedPdf doc={loaded.doc} page={page} marks={marks} pointed={pointed} side={side} width={width} />;
}

// --------------------------------------------------------------- both pages

export interface ComparePagesProps {
  readonly compare: Compare;
  readonly applicationId: number;
  /** What identifies the current page on screen (model.pageKey): its bytes are the page column's. */
  readonly pageKey: string;
  readonly view: View;
  readonly phone: boolean;
  readonly pointed: number | null;
}

/** Which page One page, switch shows, per application, kept across a refresh and a change of tab. */
const SHOWN = new Map<number, Side>();

export function ComparePages({ compare, applicationId, pageKey, view, phone, pointed }: ComparePagesProps) {
  const [box, width] = useWidth<HTMLDivElement>();
  const [side, setSide] = useState<Side>(() => SHOWN.get(applicationId) ?? "revised");
  useEffect(() => { SHOWN.set(applicationId, side); }, [applicationId, side]);
  const one = phone || view === "one";
  const each = one ? width : Math.max(0, Math.floor((width - GAP_PX) / 2));
  const loads: Record<Side, { load: () => Promise<ArrayBuffer>; id: string }> = {
    current: { load: () => pdfBytes(applicationId, pageKey), id: `c:${applicationId}:${pageKey}` },
    revised: { load: () => revisedBytes(compare.job_id), id: `r:${compare.job_id}` },
  };
  const links: Record<Side, string> = {
    current: `/api/applications/${applicationId}/resume`, revised: `/api/jobs/${compare.job_id}/revised/resume`,
  };
  const scores = { current: compare.scores.current, revised: compare.scores.revised };
  const labels = sideLabels(compare);
  const pageOf = (s: Side) => (
    <OnePage side={s} compare={compare} pointed={pointed} width={each} load={loads[s].load} loadId={loads[s].id}
             asText={phone} />
  );
  if (one) {
    return (
      <div className="cmp-one" data-compare-view="one">
        <div className="ws-row">
          <Segmented label={WHICH_LABEL} value={side} onChange={(v) => setSide(v as Side)}
                     items={[{ key: "current", label: labels.current }, { key: "revised", label: labels.revised }]} />
          <span className="xs soft">{SWITCH_LINE}</span>
        </div>
        <div ref={box} className="cmp-stage" data-stage="">
          {(["current", "revised"] as const).map((s) => (
            <div key={s} className={`cmp-layer-page${side === s ? "" : " off"}`} data-side={s}
                 aria-hidden={side === s ? undefined : true} inert={side === s ? undefined : true}>
              {pageOf(s)}
            </div>
          ))}
        </div>
        {!phone && !inSample() ? (
          <p className="xs"><a href={links[side]} target="_blank" rel="noopener" data-open-tab={side}>{OPEN_TAB}</a></p>
        ) : null}
      </div>
    );
  }
  return (
    <div ref={box} className="cmp-side" data-compare-view="side">
      {(["current", "revised"] as const).map((s) => (
        <figure key={s} className="cmp-fig" data-side={s}>
          <figcaption className="cmp-cap">
            {SIDE_WORDS[s]} <Pill tone={s === "revised" ? "accent" : "plain"}>{scoreWords(scores[s])}</Pill>
          </figcaption>
          {pageOf(s)}
          {!inSample() ? (
            <a className="xs" href={links[s]} target="_blank" rel="noopener" data-open-tab={s}>{OPEN_TAB}</a>
          ) : null}
        </figure>
      ))}
    </div>
  );
}
