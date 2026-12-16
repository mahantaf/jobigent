// Implements docs/architecture.md §6 (Proof, the new interface: The kit, kit two; docs/console/kit.md). Kit two's
// sections of the kit page: a dialog whose content grows and whose error clears on the next edit, with a menu inside
// it; the Add dialog's four tabs (moment 10); a drawer over a list, and one whose opener goes as it closes; a menu
// (moment 9); the toasts (moment 15); and the Ask for a tailor, a review, a revision and a free run (moment 11). On
// `?sample=few` the estimates are of three tailors, one review and no revision.

import { type ReactNode, useState } from "react";
import { Ask, Button, Dialog, Drawer, Field, Menu, Tabs, toast, type PaidAction, type PaidKind } from "../../kit";

function Section({ id, title, children }: { readonly id: string; readonly title: string; readonly children: ReactNode }) {
  return (
    <section className="kit-sec" aria-labelledby={`kit-${id}`} data-k={id}>
      <h2 id={`kit-${id}`}>{title}</h2>
      <div className="kit-panel">{children}</div>
    </section>
  );
}

const NAME_ERROR = "Type the company's name.";

function Dialogs() {
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Section id="dialogs" title="Dialogs">
      <div className="kit-row">
        <Button kind="outlined" data-k="open-dialog" onClick={() => setOpen(true)}>Add a company</Button>
      </div>
      <Dialog open={open} onClose={() => setOpen(false)} title="Add a company" error={error} onEdit={() => setError(null)}
              data-k="dialog"
              footer={(
                <>
                  <Menu label="More choices" kind="quiet" data-k="dialog-menu" items={[
                    { key: "longer", label: "Show more lines", onSelect: () => setMore(true) },
                    { key: "shorter", label: "Show fewer lines", onSelect: () => setMore(false) },
                  ]} />
                  <Button kind="quiet" onClick={() => setOpen(false)}>Cancel</Button>
                  <Button kind="filled" data-k="dialog-go" onClick={() => {
                    if (!name.trim()) setError(NAME_ERROR);
                    else setOpen(false);
                  }}>Add</Button>
                </>
              )}>
        <Field label="Company" value={name} onChange={setName} />
        <p className="dlg-line">Discovery looks for its board next. It calls no model until you ask.</p>
        {more && (
          <div data-k="more-lines">
            {["Its careers page or board, when you have it.", "With no link, discovery searches for it.",
              "That search calls a model, so it asks first."].map((line) => <p key={line} className="dlg-line">{line}</p>)}
          </div>
        )}
      </Dialog>
    </Section>
  );
}

const ADD_TABS = [
  { key: "posting", label: "Posting" }, { key: "company", label: "Company" },
  { key: "paste", label: "Paste a description" }, { key: "poll", label: "Poll" },
];

function AddPane({ tab }: { readonly tab: string }) {
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  if (tab === "posting") {
    return (
      <div className="kit-stack" data-k="add-posting">
        <Field label="The posting's link" value={url} onChange={setUrl} placeholder="https://" />
        <p className="dlg-line">Location is read with the company and the title.</p>
      </div>
    );
  }
  if (tab === "company") {
    return <div className="kit-stack" data-k="add-company"><Field label="Company" value={url} onChange={setUrl} /></div>;
  }
  if (tab === "paste") {
    return (
      <div className="kit-stack" data-k="add-paste">
        <Field as="textarea" label="The description" value={text} onChange={setText} />
        <Field label="Company" value={url} onChange={setUrl} />
        <Field label="Title" value={url} onChange={setUrl} />
      </div>
    );
  }
  return <p className="dlg-line" data-k="add-poll">Ask every board for its postings now. It calls no model, so it is free.</p>;
}

function AddDialog() {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("posting");
  return (
    <Section id="add-tabs" title="Add">
      <div className="kit-row">
        <Button kind="ink" data-k="open-add" onClick={() => setOpen(true)}>Add</Button>
      </div>
      <Dialog open={open} onClose={() => setOpen(false)} title="Add" ease data-k="add"
              footer={(
                <>
                  <Button kind="quiet" onClick={() => setOpen(false)}>Cancel</Button>
                  <Button kind="filled" onClick={() => setOpen(false)}>Add</Button>
                </>
              )}>
        <Tabs label="What to add" items={ADD_TABS} value={tab} onChange={setTab}>
          {(key) => <AddPane tab={key} />}
        </Tabs>
      </Dialog>
    </Section>
  );
}

const LIST = ["Northwind Labs: Software Engineer", "Ramp: Applied AI Engineer", "Kestrel: Backend Engineer"];

function Drawers() {
  const [open, setOpen] = useState<string | null>(null);
  const [last, setLast] = useState(LIST[0]!);
  const [gone, setGone] = useState(false);
  const [leaving, setLeaving] = useState(false);
  return (
    <Section id="drawers" title="Drawer">
      <ul className="kit-list" data-k="drawer-list">
        {LIST.map((row) => (
          <li key={row}>
            <span>{row}</span>
            <Button kind="tonal" size="sm" data-k={`open-${row.split(":")[0]!.toLowerCase().replace(/ /g, "-")}`}
                    onClick={() => {
                      setLast(row);
                      setOpen(row);
                    }}>Open</Button>
          </li>
        ))}
      </ul>
      <div className="kit-row">
        {!gone && <Button kind="outlined" data-k="open-leaving" onClick={() => setLeaving(true)}>Open, then archive</Button>}
        {gone && <Button kind="quiet" data-k="bring-back" onClick={() => setGone(false)}>Bring it back</Button>}
      </div>
      <Drawer open={open !== null} onClose={() => setOpen(null)} title={last} sub="Triaged today: apply, fit 86%."
              data-k="drawer"
              footer={<Button kind="tonal" onClick={() => setOpen(null)}>Tailor</Button>}>
        <p>Why it was kept: the posting asks for Python and LLM tooling, both in your evidence.</p>
        <p>What it asks that you don't have: Go, in production.</p>
      </Drawer>
      <Drawer open={leaving} onClose={() => setLeaving(false)} title="Kestrel: Backend Engineer" data-k="drawer-leaving"
              footer={<Button kind="danger" data-k="archive" onClick={() => {
                setGone(true);
                setLeaving(false);
              }}>Archive</Button>}>
        <p>Archiving takes its opener away, so focus goes to the page's heading.</p>
      </Drawer>
    </Section>
  );
}

function Menus() {
  const [chose, setChose] = useState("Nothing chosen.");
  return (
    <Section id="menus" title="Menu">
      <div className="kit-row">
        <Menu label="More actions" data-k="menu" kind="outlined" items={[
          { key: "posting", label: "The posting", onSelect: () => setChose("Chose the posting.") },
          { key: "copy", label: "Copy its link", onSelect: () => setChose("Chose to copy its link.") },
          "-",
          { key: "split", label: "Split it", disabled: "Only a posting with two roles can be split.", onSelect: () => undefined },
          { key: "archive", label: "Archive", danger: true, onSelect: () => setChose("Chose to archive.") },
        ]} />
        <span className="kit-note" data-k="chose" aria-live="polite">{chose}</span>
      </div>
    </Section>
  );
}

function Toasts() {
  return (
    <Section id="toasts" title="Toasts">
      <div className="kit-row">
        <Button kind="outlined" data-k="toast-plain" onClick={() => toast("Poll queued.")}>A toast</Button>
        <Button kind="outlined" data-k="toast-action" onClick={() => toast("Added Ramp. Discovery looks for its board next.",
          { action: { label: "Open it", run: () => undefined } })}>With an action</Button>
        <Button kind="outlined" data-k="toast-undo" onClick={() => toast("Archived Kestrel.",
          { undo: true, action: { label: "Undo", run: () => toast("Kestrel is back.") } })}>With Undo</Button>
        <Button kind="outlined" data-k="toast-three" onClick={() => {
          toast("First.");
          toast("Second.");
          toast("Third.", { undo: true, action: { label: "Undo", run: () => undefined } });
        }}>Three at once</Button>
      </div>
    </Section>
  );
}

interface Asked {
  readonly key: string;
  readonly action: PaidAction;
  readonly kind?: PaidKind;
  readonly title: string;
  readonly lines: readonly string[];
  readonly go: string;
  readonly free?: string;
  readonly label: string;
}

const ASKS: readonly Asked[] = [
  { key: "tailor", action: "tailor", title: "Tailor a page for Northwind Labs?", go: "Tailor", label: "Tailor",
    lines: ["The tailor writes a page from your claims for this posting and checks it."] },
  { key: "review", action: "review", title: "Review the page for Ramp?", go: "Review", label: "Review",
    lines: ["A reviewer reads the page as sent, beside the posting."] },
  { key: "revise", action: "revise", title: "Revise the page for Kestrel?", go: "Revise", label: "Revise",
    lines: ["The page is rewritten with the fixes you chose."] },
  { key: "free", action: "fill", title: "Fill the form in your browser?", go: "Fill", label: "Fill in your browser",
    lines: ["The extension fills the form in the tab you opened."],
    free: "The extension fills it from your profile and calls no model." },
];

function Asks() {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section id="asks" title="The paid question">
      <div className="kit-row">
        {ASKS.map((ask) => (
          <Button key={ask.key} kind="tonal" paid={ask.free === undefined} data-k={`ask-${ask.key}`}
                  onClick={() => setOpen(ask.key)}>{ask.label}</Button>
        ))}
      </div>
      {ASKS.map((ask) => (
        <Ask key={ask.key} open={open === ask.key} onClose={() => setOpen(null)} action={ask.action} title={ask.title}
             lines={ask.lines} go={ask.go} data-k={`asked-${ask.key}`}
             {...(ask.action === "fill" ? { values: { application_id: 31 } } : { body: { posting_id: 1207 } })}
             {...(ask.free !== undefined ? { free: ask.free } : {})} />
      ))}
    </Section>
  );
}

export function Overlays() {
  return (
    <>
      <Dialogs />
      <AddDialog />
      <Drawers />
      <Menus />
      <Toasts />
      <Asks />
    </>
  );
}
