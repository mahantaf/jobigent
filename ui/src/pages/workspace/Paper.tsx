// Implements docs/architecture.md §6 (Proof, the new interface: The workspace, The page; docs/console/workspace.md). The
// page itself (the plan's §4.3): its PDF drawn by pdf.js, each page a sheet as wide as its column, redrawn when the
// column's width changes; Read full screen, both pages at paper size (8.5 inches, 816 CSS pixels, or the room there
// is); and on a phone a switch, Picture or Text, Text being the same bullets in the same order at reading size, from
// the read's page view. While the PDF loads its sheets are grey blocks of a page's shape; a PDF that can't be had says
// the client's sentence with Retry, and the page's text stands below it; sample mode, which holds no PDF, says so and
// shows the text. The PDF is asked once (pdf.ts). The highlight (issue 475, HighlightProvider.tsx): once every sheet is drawn at
// the column's width, each printed bullet is found in the text layer by issue 449's rule (find.ts), and over each
// found bullet lies a box, marked in `--mark` yellow while what is pointed at or pinned proves through it; pointing at
// one marks the requirements it proves, and a click pins it. The page as text marks its bullets the same way. Only the user's
// own pointing or picking scrolls the page, and only to a bullet that is off screen.

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, SAMPLE_NO_PDF } from "../../api/client";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Segmented } from "../../kit/Segmented";
import { type Box, findBullets } from "./find";
import { printed } from "./highlight";
import { AS_TEXT, useHighlight, useTargetProps } from "./HighlightProvider";
import { NO_TEXT, type PageView, versionWords } from "./model";
import { type Doc, drawPage, openDoc, pdfBytes } from "./pdf";

/** A sheet of paper at 96 CSS pixels an inch: 8.5 inches wide. */
export const PAPER_PX = 816;
const SHEET_RATIO = 11 / 8.5;

type Loaded = { readonly doc: Doc } | { readonly error: string; readonly sample: boolean } | null;

/** The page's document: opened once its bytes land, and opened again only when its key changes. */
function useDoc(applicationId: number, key: string, tries: number): Loaded {
  const [loaded, setLoaded] = useState<Loaded>(null);
  useEffect(() => {
    let gone = false;
    setLoaded(null);
    pdfBytes(applicationId, key).then(openDoc).then(
      (doc) => { if (!gone) setLoaded({ doc }); },
      (e: unknown) => {
        if (gone) return;
        const said = e instanceof Error ? e.message : String(e);
        setLoaded({ error: said, sample: e instanceof ApiError && said === SAMPLE_NO_PDF });
      },
    );
    return () => { gone = true; };
  }, [applicationId, key, tries]);
  return loaded;
}

/** The found bullets of a page, by key, at the width they were found at. */
type FoundAt = { readonly width: number; readonly boxes: ReadonlyMap<string, Box[]> };

/** The boxes over the found bullets on one sheet: each marked while the highlight marks its bullet, each pointed at
 * and picked with the pointer. Hidden from a screen reader: the Review tab's rows say the same in words. */
function BulletBoxes({ found, sheet }: { readonly found: ReadonlyMap<string, Box[]>; readonly sheet: number }) {
  const hl = useHighlight();
  return (
    <div className="hl-layer" aria-hidden="true" data-hl-layer="">
      {[...found].flatMap(([key, lines]) => lines.filter((b) => b.sheet === sheet).map((b, i) => {
        const on = hl.marks.bullets.has(key);
        const pinned = hl.pinned?.kind === "bullet" && hl.pinned.id === key;
        return (
          <span key={`${key}:${i}`} className={`hl-box${on ? " hl-on" : ""}${pinned ? " hl-pinned" : ""}`}
                data-hl-bullet={key} data-hl-on={on || undefined}
                style={{ left: b.left - 2, top: b.top - 1, width: b.width + 4, height: b.height + 2 }}
                onMouseEnter={(e) => hl.point({ kind: "bullet", id: key }, { x: e.clientX, y: e.clientY, el: e.currentTarget })}
                onMouseLeave={(e) => hl.point(null, { x: e.clientX, y: e.clientY, el: e.currentTarget })}
                onClick={() => hl.pick({ kind: "bullet", id: key }, "")} />
        );
      }))}
    </div>
  );
}

/** One sheet: grey while it draws, then its canvas and its text layer, and over them the found bullets' boxes. */
function Sheet({ doc, n, width, label, found, onDrawn }: {
  readonly doc: Doc; readonly n: number; readonly width: number; readonly label: string;
  readonly found?: ReadonlyMap<string, Box[]> | null; readonly onDrawn?: (n: number, width: number) => void;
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
      onDrawn?.(n, width);
    }, () => {});
    return () => { stale = true; };
  }, [doc, n, width, onDrawn]);
  return (
    <div className={`ws-sheet${drawn ? " drawn" : ""}`} role="img" aria-label={label} data-sheet={n}
         style={drawn ? undefined : { width, height: Math.round(width * SHEET_RATIO) }}>
      <div ref={box} className="ws-sheet-in" />
      {found ? <BulletBoxes found={found} sheet={n - 1} /> : null}
    </div>
  );
}

/** Every sheet of the document at `width`. */
function Sheets({ doc, width, found, onDrawn }: {
  readonly doc: Doc; readonly width: number; readonly found?: ReadonlyMap<string, Box[]> | null;
  readonly onDrawn?: (n: number, width: number) => void;
}) {
  const n = doc.numPages;
  return (
    <>
      {Array.from({ length: n }, (_, i) => (
        <Sheet key={i} doc={doc} n={i + 1} width={width} label={`The page, page ${i + 1} of ${n}`} found={found ?? null}
               {...(onDrawn ? { onDrawn } : {})} />
      ))}
    </>
  );
}

/** The page's sheets in the column, each bullet found once every sheet is drawn at the column's width, and found
 * again when the width or the page changes. */
function FoundSheets({ doc, width, page }: { readonly doc: Doc; readonly width: number; readonly page: PageView | null }) {
  const hl = useHighlight();
  const box = useRef<HTMLDivElement>(null);
  const drawn = useRef(new Map<number, number>());
  const [ready, setReady] = useState<number | null>(null);
  const [found, setFound] = useState<FoundAt | null>(null);
  const onDrawn = useCallback((n: number, at: number) => {
    drawn.current.set(n, at);
    if (doc.numPages === drawn.current.size && [...drawn.current.values()].every((w) => w === at)) setReady(at);
  }, [doc]);
  const { setFound: tell } = hl;
  useLayoutEffect(() => {                              // a new width: every sheet must say it is drawn at it again,
    drawn.current.clear();                             // so a width left and come back to never reads the other's text
    setReady(null);
  }, [doc, width]);
  useLayoutEffect(() => {
    if (ready === null || ready !== width) return;
    const sheets = Array.from(box.current?.querySelectorAll<HTMLElement>(".ws-sheet") ?? []);
    const boxes = findBullets(sheets, printed(page));
    setFound({ width, boxes });
    tell(new Set(boxes.keys()));
  }, [ready, width, page, tell]);
  const now = found !== null && found.width === width ? found.boxes : null;
  useScrollToMarked(now !== null);
  return (
    <div ref={box} className="hl-sheets" data-found={now ? now.size : undefined}>
      <Sheets doc={doc} width={width} found={now} onDrawn={onDrawn} />
    </div>
  );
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

/** One bullet of the page as text: marked while the highlight marks it, pointed at and picked like a row. */
function TextBullet({ bullet }: { readonly bullet: { key: string; text: string | null } }) {
  const hl = useHighlight();
  const on = hl.marks.bullets.has(bullet.key);
  const target = bullet.text === null ? null : { kind: "bullet" as const, id: bullet.key };
  const t = useTargetProps(target, bullet.text ?? "", on);
  const cls = [bullet.text === null ? "gone" : "", typeof t.className === "string" ? t.className : ""].filter(Boolean).join(" ");
  return (
    <li {...t} data-bullet={bullet.key} data-hl-bullet={bullet.text === null ? undefined : bullet.key}
        className={cls || undefined}>
      {bullet.text ?? NO_TEXT}
    </li>
  );
}

/** The page as text: its bullets in print order, by section and role, at reading size. */
function TextPage({ page }: { readonly page: PageView }) {
  useScrollToMarked(true);
  return (
    <div className="ws-text quote" aria-label="The page, as text" data-text-page="">
      {page.sections.map((s) => (
        <section key={s.section}>
          <h3>{s.section}</h3>
          {s.roles.map((r, i) => (
            <div key={`${r.role}:${i}`}>
              <p className="ws-role">{r.role}</p>
              <ul>
                {r.bullets.map((b, j) => <TextBullet key={`${b.key}:${j}`} bullet={b} />)}
              </ul>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}

/** The highlight's scroll: the first marked bullet brought into sight when the user's pointing or picking asked for it and it
 * is off screen, once its box or its line of text is on the page. A refresh asks for nothing, so it moves nothing. */
function useScrollToMarked(ready: boolean) {
  const hl = useHighlight();
  const { scrollTo, scrolled } = hl;
  useEffect(() => {
    if (scrollTo === null || !ready) return;
    const el = scrollTo.keys.map((k) => document.querySelector<HTMLElement>(
      `[data-paper] [data-hl-bullet="${CSS.escape(k)}"]`)).find((e) => e !== null && e.getClientRects().length > 0);
    scrolled(scrollTo.seq);
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (r.top >= 0 && r.bottom <= window.innerHeight) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    el.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
  }, [scrollTo, ready, scrolled]);
}

export interface PaperProps {
  readonly applicationId: number;
  /** What identifies the page on screen (model.pageKey). */
  readonly pageKey: string;
  readonly page: PageView | null;
  readonly variant: string | null;
  readonly company: string | null;
  readonly phone: boolean;
}

/** The page column: its line (version and pages), Read full screen or on a phone Picture and Text, then the page. */
export function Paper({ applicationId, pageKey, page, variant, company, phone }: PaperProps) {
  const [tries, setTries] = useState(0);
  const loaded = useDoc(applicationId, pageKey, tries);
  const [box, width] = useWidth<HTMLDivElement>();
  const [shown, setShown] = useState<"picture" | "text">("picture");
  const [full, setFull] = useState(false);
  const doc = loaded !== null && "doc" in loaded ? loaded.doc : null;
  const failed = loaded !== null && "error" in loaded ? loaded : null;
  const asText = (phone && shown === "text") || failed !== null;
  const words = versionWords(variant, doc?.numPages ?? null);
  const hl = useHighlight();
  const { setFound } = hl;
  useEffect(() => { if (asText) setFound(AS_TEXT); }, [asText, page, setFound]);
  return (
    <div className="ws-paper" data-paper="">
      <div className="ws-paper-hd">
        <h2 className="h-pane">The page{words ? <span className="ws-paper-words"> {words}</span> : null}</h2>
        {phone ? (
          <Segmented label="Show the page as" value={shown} onChange={(v) => setShown(v as "picture" | "text")}
                     items={[{ key: "picture", label: "Picture" }, { key: "text", label: "Text" }]} />
        ) : (
          <Button kind="quiet" size="sm" onClick={() => setFull(true)} disabled={doc === null} data-full="">
            Read full screen
          </Button>
        )}
      </div>
      {failed !== null ? (
        <p className={failed.sample ? "ws-said" : "ws-said stop"} role={failed.sample ? "status" : "alert"} data-pdf-error="">
          {failed.error}{" "}
          {failed.sample ? null : <Button kind="outlined" size="sm" onClick={() => setTries((n) => n + 1)}>Retry</Button>}
        </p>
      ) : null}
      <div ref={box} className="ws-sheets" hidden={asText} aria-busy={doc === null || undefined}>
        {doc !== null ? <FoundSheets doc={doc} width={width} page={page} /> : failed === null ? (
          <>
            <div className="ws-sheet skel-sheet" aria-hidden="true" style={{ height: Math.round(width * SHEET_RATIO) }} />
            <p className="vh" role="status">Loading the page.</p>
          </>
        ) : null}
      </div>
      {asText && page !== null ? <TextPage page={page} /> : null}
      {doc !== null ? (
        <Dialog open={full} onClose={() => setFull(false)} width="wide" title={`${company ?? "The page"}: the page`}
                data-k="full" footer={<Button kind="outlined" onClick={() => setFull(false)}>Close</Button>}>
          <FullPages doc={doc} />
        </Dialog>
      ) : null}
    </div>
  );
}

/** Read full screen's pages: at paper size, or as wide as the dialog has room for. */
function FullPages({ doc }: { readonly doc: Doc }) {
  const [box, width] = useWidth<HTMLDivElement>();
  return (
    <div ref={box} className="ws-full" data-full-pages="" tabIndex={0} role="region" aria-label="Both pages at paper size">
      <p className="xs soft">At this size the text is as large as on paper.</p>
      {width > 0 ? <Sheets doc={doc} width={Math.min(PAPER_PX, width)} /> : null}
    </div>
  );
}
