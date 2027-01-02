// Implements docs/architecture.md §6 (Proof, the new interface: The kit, Progress and loading;
// docs/console/progress.md). The kit page's progress and loading states (issue 464), each through the one query client
// so the top bar shows as it would on a page: a read that waits the milliseconds the user types (the top bar after 150 ms,
// the waiting button); a table that loads again as the user types in its search, and loads from the start (moments 22 and
// 16); and a job of each kind, a tailor from the running job in GET /api/activity's sample (its pass and passes, issue
// 457), a night and a fill from samples typed by the API's own models, each stepped to its result, and the same jobs
// before the API gives their numbers, a moving bar and a sentence (moment 23). The page loading itself, moment 21, is
// the kit page opened with `?wait=` (index.tsx).

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { queryOptions } from "../../api/queries";
import type { components } from "../../api/schema";
import {
  Bar, Button, Field, Job, Table, fillProgress, nightProgress, pileProgress, tailorProgress, unknownProgress,
  type Column, type Row,
} from "../../kit";

type Schemas = components["schemas"];

/** Waits `ms`, by the page's own clock. */
export function sleep(ms: number): Promise<void> {
  return new Promise((done) => setTimeout(done, ms));
}

function Section({ id, title, children }: { readonly id: string; readonly title: string; readonly children: ReactNode }) {
  return (
    <section className="kit-sec" aria-labelledby={`kit-${id}`} data-k={id}>
      <h2 id={`kit-${id}`}>{title}</h2>
      <div className="kit-panel">{children}</div>
    </section>
  );
}

let reads = 0;

function Waiting() {
  const client = useQueryClient();
  const [ms, setMs] = useState("1200");
  const [said, setSaid] = useState("Nothing read yet.");
  const read = async () => {
    const wait = Math.max(0, Number(ms) || 0);
    reads += 1;
    await client.fetchQuery({ queryKey: ["kit", "read", reads], queryFn: () => sleep(wait).then(() => wait), gcTime: 0 });
    setSaid(`Read in ${wait} ms.`);
  };
  return (
    <div className="kit-row" data-k="waiting">
      <div className="kit-narrow" data-k="read-ms">
        <Field label="Wait, in milliseconds" type="number" value={ms} onChange={setMs} />
      </div>
      <Button kind="tonal" data-k="read" onClick={read}>Read</Button>
      <span className="kit-note" data-k="read-said" aria-live="polite">{said}</span>
    </div>
  );
}

export const LOAD_MS = 600;

function Rows({ columns, rows }: { readonly columns: readonly Column[]; readonly rows: readonly Row[] }) {
  const [search, setSearch] = useState("");
  const [fresh, setFresh] = useState(0);
  const [keep, setKeep] = useState(true);
  const words = search.trim().toLowerCase();
  const read = useQuery<readonly Row[]>({
    queryKey: ["kit", "rows", fresh, words],
    queryFn: () => sleep(LOAD_MS).then(() => rows.filter((row) => !words || Object.values(row.cells).some(
      (cell) => typeof cell === "string" && cell.toLowerCase().includes(words)))),
    placeholderData: (previous) => (keep ? keepPreviousData(previous) : undefined),
    staleTime: Infinity,
  });
  const shown = read.data ?? [];
  const loading = read.data === undefined ? "first" : read.isPlaceholderData ? "again" : false;
  return (
    <div className="kit-stack" data-k="rows-play">
      <div className="kit-row">
        <div className="kit-narrow" data-k="search">
          <Field label="Search" type="search" value={search} onChange={(value) => { setKeep(true); setSearch(value); }} />
        </div>
        <Button kind="outlined" size="sm" data-k="reload" onClick={() => { setKeep(false); setFresh((n) => n + 1); }}>
          Load from the start
        </Button>
      </div>
      <div data-k="table-loading">
        <Table label="Postings" columns={columns} rows={shown} empty="No posting matches." loading={loading} />
      </div>
    </div>
  );
}

/** A night's run as GET /api/nightly's `tonight` gives it while the run is on (issue 457, B23). */
const NIGHT: Schemas["NightlyTonight"] = {
  start: "22:00", end: "07:00", waiting: 109, postings: 150, budget: 10, poller: 0, night_poller: true,
  round: 2, rounds: 3, read: 41, to_read: 150, spent: 2.74,
};
/** A fill on the server as the application's `submit` view gives it once the form is read (issue 457, B24). */
const FILL: Pick<Schemas["SubmitView"], "filled" | "fields"> = { filled: 11, fields: 22 };

function Tailor() {
  const activity = useQuery(queryOptions("activity"));
  const job = activity.data?.worker.running.find((j) => j.kind === "tailor_resume");
  const [step, setStep] = useState(0);
  if (job === undefined) return <p className="kit-note" data-k="tailor">No tailor runs in this sample.</p>;
  const pass = (job.pass ?? 0) + step;
  const passes = job.passes ?? 0;
  const done = passes > 0 && pass > passes;
  return (
    <div className="kit-stack" data-k="tailor">
      <Job progress={done ? null : tailorProgress(job.pass === undefined ? job : { ...job, pass })}
           result={<p className="kit-note">The page is ready: it passed every check.</p>} />
      <div className="kit-row">
        <Button kind="outlined" size="sm" data-k="next-pass" disabled={done || job.pass === undefined}
                onClick={() => setStep((n) => n + 1)}>Next pass</Button>
        <Button kind="quiet" size="sm" data-k="first-pass" onClick={() => setStep(0)}>Start again</Button>
      </div>
    </div>
  );
}

function Fill() {
  const [filled, setFilled] = useState(FILL.filled ?? 0);
  const fields = FILL.fields ?? 0;
  const done = filled >= fields;
  return (
    <div className="kit-stack" data-k="fill">
      <Job progress={done ? null : fillProgress({ filled, fields })}
           result={<p className="kit-note">Filled: {fields} of {fields} fields. It stops before Submit.</p>} />
      <div className="kit-row">
        <Button kind="outlined" size="sm" data-k="next-field" disabled={done}
                onClick={() => setFilled((n) => Math.min(fields, n + 5))}>Five more fields</Button>
        <Button kind="quiet" size="sm" onClick={() => setFilled(FILL.filled ?? 0)}>Start again</Button>
      </div>
    </div>
  );
}

function Jobs() {
  return (
    <div className="kit-grid" data-k="jobs">
      <Tailor />
      <Fill />
      <div data-k="night"><Job progress={nightProgress(NIGHT)} /></div>
      <div data-k="pile"><Job progress={pileProgress(12, 39)} /></div>
      <h3 className="kit-h3">Before the API gives the numbers</h3>
      <div data-k="tailor-unknown"><Job progress={tailorProgress({})} /></div>
      <div data-k="night-unknown"><Job progress={nightProgress({ budget: 10 })} /></div>
      <div data-k="fill-unknown"><Job progress={fillProgress({})} /></div>
      <h3 className="kit-h3">Steps that aren't known</h3>
      <div data-k="review"><Job progress={unknownProgress("Reviewing the page.", "Reviewing")} /></div>
      <div data-k="bars" className="kit-stack">
        <Bar label="Fetching the link" />
        <Bar label="Read" amount={{ now: 12, of: 39 }} words="12 of 39 read" />
      </div>
    </div>
  );
}

export function ProgressStates({ columns, rows }: { readonly columns: readonly Column[]; readonly rows: readonly Row[] }) {
  return (
    <Section id="progress" title="Progress and loading">
      <Waiting />
      <Rows columns={columns} rows={rows} />
      <Jobs />
      <p className="kit-row">
        <Link to="/kit?wait=1200" data-k="open-loading">Open this page as it loads</Link>
        <Link to="/kit?wait=60000" data-k="open-slow">Open it with a read that takes a minute</Link>
      </p>
    </Section>
  );
}
