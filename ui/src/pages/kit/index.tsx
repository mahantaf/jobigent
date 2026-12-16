// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). The kit page, #/kit,
// only in sample mode: each of kit one's components in every state, for the tests and for looking, with the Track's
// advance (moment 7) and the tabs (moment 8) to play, and kit two's overlays and the Ask (Overlays.tsx, issue 463),
// with the page's one Toaster; the buttons in every kind, and paid at each rank (issue 1075); the charts (Charts.tsx,
// issue 481); progress and loading (Progress.tsx, issue 464); and a header that sorts with the Pager under its table
// (issue 999). With `?wait=<ms>` in its address the page itself
// loads, its read open that long: its heading at once, grey blocks, the top bar, the 8 second line, then the page
// (moment 21). Outside sample mode the address is no page.

import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { inSample } from "../../api/client";
import {
  Button, Chip, Chips, Field, Fit, Fold, KINDS, Pager, Pill, STAGES, Segmented, Switch, Table, Tabs, Tag, TONES, Toaster, Track,
  type Column, type Row,
} from "../../kit";
import { PageLoad } from "../../frame/PageLoad";
import { Charts } from "./Charts";
import { Overlays } from "./Overlays";
import { ProgressStates, sleep } from "./Progress";
import "./kit-page.css";

const KIND_WORDS: Record<(typeof KINDS)[number], string> = {
  filled: "Send", tonal: "Review", outlined: "Open the posting", quiet: "Not now", ink: "Add", danger: "Withdraw",
};

/** A paid button at each rank (issue 1075): what opens the Ask, and the Ask's own button. */
const PAID_WORDS = { filled: "Tailor $0.22", tonal: "Review", outlined: "Triage", quiet: "Tailor" } as const;

function Section({ id, title, children }: { readonly id: string; readonly title: string; readonly children: ReactNode }) {
  return (
    <section className="kit-sec" aria-labelledby={`kit-${id}`} data-k={id}>
      <h2 id={`kit-${id}`}>{title}</h2>
      <div className="kit-panel">{children}</div>
    </section>
  );
}

function wait(ms: number): Promise<void> {
  return new Promise((done) => setTimeout(done, ms));
}

function Buttons() {
  const [clicks, setClicks] = useState(0);
  return (
    <Section id="buttons" title="Buttons">
      {(["md", "sm"] as const).map((size) => (
        <div className="kit-row" key={size} data-k={`buttons-${size}`}>
          {KINDS.map((kind) => <Button key={kind} kind={kind} size={size}>{KIND_WORDS[kind]}</Button>)}
        </div>
      ))}
      <div className="kit-row" data-k="buttons-paid">
        {(["filled", "tonal", "outlined", "quiet"] as const).map((kind) => (
          <Button key={kind} kind={kind} paid>{PAID_WORDS[kind]}</Button>
        ))}
        <Button kind="outlined" paid disabled>Triage</Button>
      </div>
      <div className="kit-row" data-k="buttons-waiting">
        {KINDS.map((kind) => <Button key={kind} kind={kind} waiting>{KIND_WORDS[kind]}</Button>)}
      </div>
      <div className="kit-row" data-k="buttons-disabled">
        {KINDS.map((kind) => <Button key={kind} kind={kind} disabled>{KIND_WORDS[kind]}</Button>)}
      </div>
      <div className="kit-row">
        <Button kind="filled" data-k="slow" onClick={async () => {
          setClicks((n) => n + 1);
          await wait(1500);
        }}>
          Tailor the page
        </Button>
        <span className="kit-note" data-k="clicks">{`Started ${clicks} ${clicks === 1 ? "time" : "times"}.`}</span>
        <Button kind="quiet" icon aria-label="Close">×</Button>
      </div>
    </Section>
  );
}

function Marks() {
  return (
    <Section id="marks" title="Pills, tags and fit">
      <div className="kit-row">{TONES.map((tone) => <Pill key={tone} tone={tone}>{tone === "plain" ? "Skip" : tone[0]!.toUpperCase() + tone.slice(1)}</Pill>)}</div>
      <div className="kit-row"><Tag>Sponsorship</Tag><Tag title="Asks for more years than he has">Years</Tag><Tag>Remote</Tag></div>
      <div className="kit-row" data-k="fits">{[86, 60, 41].map((n) => <Fit key={n} value={n} />)}<Fit value={null} /></div>
    </Section>
  );
}

function Tracks() {
  const [at, setAt] = useState(2);
  const [hold, setHold] = useState(false);
  return (
    <Section id="track" title="Track">
      <div className="kit-row" data-k="tracks">
        {STAGES.map((_, i) => <Track key={i} at={i} />)}
        <Track at={4} hold />
      </div>
      <div data-k="track-play" className="kit-stack">
        <Track at={at} hold={hold} />
        <Track at={at} hold={hold} full />
        <div className="kit-row">
          <Button kind="tonal" data-k="advance" disabled={at >= STAGES.length - 1} onClick={() => setAt((n) => n + 1)}>Advance</Button>
          <Button kind="outlined" data-k="restart" onClick={() => setAt(0)}>Start again</Button>
          <Switch checked={hold} onChange={setHold}>Waits for you</Switch>
        </div>
      </div>
    </Section>
  );
}

const NAME_ERROR = "Write the company's name.";

function Fields() {
  const [name, setName] = useState("");
  const [why, setWhy] = useState("");
  const [pick, setPick] = useState("yes");
  const [error, setError] = useState<string | null>(NAME_ERROR);
  return (
    <Section id="fields" title="Fields">
      <div className="kit-grid">
        <div data-k="field-error">
          <Field label="Company" value={name} onChange={setName} error={error} hint="As the posting writes it." />
        </div>
        <Button kind="outlined" size="sm" data-k="check" onClick={() => {
          setError(null);
          requestAnimationFrame(() => setError(name.trim() ? null : NAME_ERROR));
        }}>Check again</Button>
        <Field as="textarea" label="Why this company?" value={why} onChange={setWhy} placeholder="In your own words." />
        <Field as="select" label="Authorized to work in the US?" value={pick} onChange={setPick}
               options={[{ value: "yes", label: "Yes" }, { value: "no", label: "No" }]} />
        <Field label="Read only" value="Northwind Labs" onChange={() => undefined} disabled />
      </div>
    </Section>
  );
}

function Switches() {
  const [on, setOn] = useState(true);
  const [off, setOff] = useState(false);
  return (
    <Section id="switches" title="Switches">
      <div className="kit-row" data-k="switches">
        <Switch checked={on} onChange={setOn}>Read the page aloud</Switch>
        <Switch checked={off} onChange={setOff}>Fill by itself</Switch>
        <Switch checked={false} onChange={() => undefined} disabled>Not here yet</Switch>
      </div>
    </Section>
  );
}

const WORK = [
  { key: "review", label: "Review", count: 4 },
  { key: "form", label: "Form", count: 12 },
  { key: "page", label: "Page" },
];
const MANY = ["All", "Apply", "Consider", "Skip", "Blocked", "Added by you", "Archived", "Failed"].map((label) => ({
  key: label.toLowerCase().replace(/ /g, "-"), label,
}));

function Segments() {
  const [tab, setTab] = useState("review");
  const [some, setSome] = useState("all");
  const [many, setMany] = useState("all");
  return (
    <Section id="tabs" title="Tabs">
      <div data-k="tabs-play">
        <Tabs label="The application" items={WORK} value={tab} onChange={setTab}>
          {(key) => <p className="kit-pane" data-k="pane">{PANES[key]}</p>}
        </Tabs>
      </div>
      <div className="kit-row" data-k="tabs-plain">
        <Segmented label="Show" items={[{ key: "all", label: "All" }, { key: "mine", label: "Added by you" },
                                        { key: "old", label: "Archived", disabled: true }]} value={some} onChange={setSome} />
      </div>
      <div className="kit-narrow" data-k="tabs-scroll">
        <Segmented label="Verdict" items={MANY} value={many} onChange={setMany} />
      </div>
    </Section>
  );
}

const PANES: Record<string, string> = {
  review: "The review: 76.8, worth sending. Four fixes are offered.",
  form: "The form: 22 fields, 12 filled from your profile.",
  page: "The page as it will be sent.",
};

function ChipRow() {
  const [pressed, setPressed] = useState<ReadonlySet<string>>(new Set(["remote"]));
  const counts: Record<string, number> = { remote: 0, sponsor: 3, years: 0, new: 12 };
  const flip = (key: string) => (on: boolean) => {
    const next = new Set(pressed);
    if (on) next.add(key); else next.delete(key);
    setPressed(next);
  };
  return (
    <Section id="chips" title="Chips">
      <div data-k="chips">
        <Chips label="Flags">
          {Object.entries(counts).map(([key, n]) => (
            <Chip key={key} pressed={pressed.has(key)} onPress={flip(key)} count={n}>{key[0]!.toUpperCase() + key.slice(1)}</Chip>
          ))}
          <Chip pressed={false} onPress={() => undefined} disabled>Closed</Chip>
        </Chips>
      </div>
    </Section>
  );
}

function Folds() {
  return (
    <Section id="folds" title="Folds">
      <Fold summary="Why it was kept">The posting asks for Python and LLM tooling, both in your evidence.</Fold>
      <Fold summary="The model's reasoning" open>Opened from the start.</Fold>
    </Section>
  );
}

const COLUMNS: readonly Column[] = [
  { key: "company", label: "Company" }, { key: "role", label: "Role" }, { key: "fit", label: "Fit" },
  { key: "verdict", label: "Verdict" }, { key: "cost", label: "Cost", align: "right" },
];
const ROWS: readonly Row[] = [
  { key: "1", cells: { company: "Northwind Labs", role: "Software Engineer", fit: <Fit value={86} />, verdict: <Pill tone="go">Apply</Pill>, cost: "$0.42" } },
  { key: "2", cells: { company: "Ramp", role: "Applied AI Engineer", fit: <Fit value={61} />, verdict: <Pill tone="wait">Consider</Pill>, cost: "$0.38" } },
  { key: "3", cells: { company: "Kestrel", role: "Backend Engineer", fit: <Fit value={44} />, verdict: <Pill>Skip</Pill>, cost: "$0.11" } },
];

/** Issue 999: a header that sorts, a second click reversing it, and the Pager under the table, a page of two rows. */
function SortedPages() {
  const [desc, setDesc] = useState(false);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(2);
  const sorted = [...ROWS].sort((a, b) => (desc ? -1 : 1) * String(a.cells.company).localeCompare(String(b.cells.company)));
  const pages = Math.max(1, Math.ceil(sorted.length / size));
  const at = Math.min(page, pages);
  const shown = sorted.slice((at - 1) * size, at * size);
  const columns: readonly Column[] = COLUMNS.map((c) => (c.key === "company"
    ? { ...c, sort: desc ? "descending" as const : "ascending" as const, onSort: () => { setDesc(!desc); setPage(1); } } : c));
  return (
    <div data-k="table-pages">
      <Table label="Sorted postings" columns={columns} rows={shown} empty="No postings." />
      <Pager label="Sorted postings" range={`Rows ${(at - 1) * size + 1} to ${(at - 1) * size + shown.length} of ${sorted.length}`}
             page={at} pages={pages} size={size} sizes={[2, 3]} onPage={setPage} onSize={(n) => { setSize(n); setPage(1); }} />
    </div>
  );
}

function Tables() {
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set(["2"]));
  const [opened, setOpened] = useState<string | null>(null);
  return (
    <Section id="tables" title="Tables">
      <div data-k="table-rows">
        <Table label="Postings" columns={COLUMNS} rows={ROWS} empty="No postings." ticked={ticked}
               onTick={(key, on) => {
                 const next = new Set(ticked);
                 if (on) next.add(key); else next.delete(key);
                 setTicked(next);
               }}
               onOpen={setOpened} />
      </div>
      <p className="kit-note" data-k="opened" aria-live="polite">{opened ? `Opened ${ROWS.find((r) => r.key === opened)?.cells.company as string}.` : "Nothing opened."}</p>
      <div data-k="table-empty">
        <Table label="Sent this week" columns={COLUMNS} rows={[]} empty="Nothing was sent this week." />
      </div>
      <SortedPages />
    </Section>
  );
}

function Kit() {
  return (
    <>
      <p className="kit-note">Each component of the kit in every state. Sample data only.</p>
      <Buttons />
      <Marks />
      <Tracks />
      <Fields />
      <Switches />
      <Segments />
      <ChipRow />
      <Folds />
      <Tables />
      <Overlays />
      <Charts />
      <Toaster />
    </>
  );
}

/** Progress and loading, below the rest in a block of its own (issue 464). */
function After() {
  return (
    <div className="kit-after">
      <ProgressStates columns={COLUMNS} rows={ROWS} />
    </div>
  );
}

/** The kit page as a page that loads: its read open `wait` ms. */
function Loading({ wait }: { readonly wait: number }) {
  const read = useQuery({ queryKey: ["kit", "page", wait], queryFn: () => sleep(wait).then(() => wait), gcTime: 0, staleTime: Infinity });
  return (
    <div className="kit-loading">
      <PageLoad heading="Kit" read={read}>{() => <><div className="kit-page"><Kit /></div><After /></>}</PageLoad>
    </div>
  );
}

export function Component() {
  const [search] = useSearchParams();
  const wait = search.get("wait");
  if (!inSample()) {
    return (
      <>
        <h1>No such page.</h1>
        <p><Link to="/tonight">Open Tonight</Link></p>
      </>
    );
  }
  if (wait !== null) return <Loading wait={Math.max(0, Number(wait) || 0)} />;
  return (
    <>
      <div className="kit-page">
        <h1>Kit</h1>
        <Kit />
      </div>
      <After />
    </>
  );
}
