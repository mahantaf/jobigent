// Implements docs/architecture.md §6 (Proof, the new interface: Add; docs/console/add.md). The Add dialog, on every
// page (the plan's §4.10, §7.1 moment 10 and §17.2): anchored at the top, 560 px wide, four tabs (Posting, Company,
// Paste a description, Poll) whose header and tabs never move while the body's height eases in 200 ms, and on a phone a
// sheet of one fixed height. It opens from its address, `?add=<tab>` with `url` and `name` (the frame's Add button, Tonight's
// cards and Watch, Search), and closing it takes them out of the address again. Its error line sits above its buttons
// and clears on the next key. "When the model reads it": Tonight, in the night's batch at half price inside tonight's
// budget, sent with no question; or Now, asked first through the Ask with the price ("Add and triage", naming the whole
// chain). A posting the poller found asks first either way, from the API's own 409. The 409's matches show in the
// dialog with Add anyway, Move to front and Unarchive; a reply whose triage was already pending keeps its line here;
// anything else closes it with one toast. After an add the choice goes back to Tonight; what is typed is kept in this
// browser until an add takes it.

import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { ApiError, UNREACHABLE, get, send } from "../api/client";
import { queryOptions } from "../api/queries";
import { Ask, type AskProps, useHalfPrice } from "../kit/Ask";
import { Button } from "../kit/Button";
import { Dialog } from "../kit/Dialog";
import { Field } from "../kit/Field";
import { addForTonight, bringBackFree } from "../kit/paid";
import { Segmented, Tabs } from "../kit/Segmented";
import { toast } from "../kit/Toast";
import {
  type Draft, EMPTY_DRAFT, FREE_LINE, GO, type IngestBody, type LinkCheck, type Match, NOW_HINT,
  NOW_HINT_HALF, NOW_LINE, CHAIN_LINE, chainLine,
  TABS, type Tab, VARIANTS, WAITING_LINES, type When, addSearch, addedWords, checkLine, clock, companyBody, pasteBody,
  postingBody, readAddress, readAsked, readCheck, readDraft, readMatches, readReply, tonightOption, unarchiveAsks,
  waitingLine, wantsFields, withoutAdd, writeDraft, matchWords,
} from "./rules";
import "./add.css";

/** Opens Add on a tab, with a link and a name in it: Add's address pushed onto this page's, so Back closes it. */
export function useOpenAdd(): (tab: Tab, fill?: { url?: string; name?: string }) => void {
  const navigate = useNavigate();
  const location = useLocation();
  return (tab, fill = {}) => {
    const params = new URLSearchParams(addSearch(location.search, tab));
    if (fill.url) params.set("url", fill.url);
    if (fill.name) params.set("name", fill.name);
    const state = location.state !== null && typeof location.state === "object" ? location.state : {};
    navigate({ pathname: location.pathname, search: `?${params}` }, { state: { ...state, add: true } });
  };
}

type Asking =
  | { readonly does: "add"; readonly body: object; readonly title: string; readonly lines: readonly string[];
      readonly chosen: When }
  | { readonly does: "tailor"; readonly body: object; readonly company: string }
  | { readonly does: "unarchive"; readonly match: Match };

const PAUSED = "The poller is paused, so no poll runs and no new posting is found.";
const POLL_LINE = "Ask every board for its postings now. It calls no model, so it is free.";
const PASTE_LINE = "Skips triage and goes straight to the tailor.";
const COMPANY_HINT = "Its careers page, its board, or a search link with your filters. With none, discovery looks for its board.";

function phone(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(max-width: 760px)").matches;
}

export function AddHost() {
  const location = useLocation();
  const navigate = useNavigate();
  const opening = readAddress(location.search);
  const open = opening !== null;
  const activity = useQuery({ ...queryOptions("activity"), enabled: open });
  const estimates = useQuery({ ...queryOptions("estimates"), enabled: open });   // the chain's tailor (issue 932)
  const night = activity.data?.night;
  const paused = activity.data?.poller.paused === true;
  const option = tonightOption(night);

  const [tab, setTab] = useState<Tab>("posting");
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [error, setError] = useState<string | null>(null);
  const [check, setCheck] = useState<(LinkCheck & { url: string }) | null>(null);
  const [checkFailed, setCheckFailed] = useState<string | null>(null);
  const [chosen, setChosen] = useState<When>("tonight");
  const [matches, setMatches] = useState<{ said: string; list: Match[] } | null>(null);
  const [waiting, setWaiting] = useState<{ line: string; postingId: number | null } | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const anyway = useRef(false);
  const asked = useRef(0);
  const [opened, setOpened] = useState<string | null>(null);
  const lastAsk = useRef<Omit<AskProps, "open" | "onClose"> | null>(null);
  const mutation = useMutation({ mutationFn: (run: () => Promise<unknown>) => run() });

  // Opening: the tab and what the address carries, over the draft kept in this browser.
  const signature = opening ? `${location.key}` : null;
  if (signature !== opened) {
    setOpened(signature);
    if (opening !== null) {
      const kept = readDraft();
      const next: Draft = {
        posting: opening.tab === "posting" && opening.url ? { ...kept.posting, url: opening.url } : kept.posting,
        paste: kept.paste,
        company: opening.tab === "company" && (opening.name || opening.url)
          ? { name: opening.name || kept.company.name, url: opening.url } : kept.company,
      };
      setTab(opening.tab);
      setDraft(next);
      setError(null);
      setMatches(null);
      setWaiting(null);
      setChosen("tonight");
      anyway.current = false;
    }
  }

  const usable: When = option.enabled ? chosen : "now";
  const halfOn = useHalfPrice(asking !== null || (open && usable === "now"));
  const nowHint = halfOn ? NOW_HINT_HALF : NOW_HINT;
  const postingUrl = draft.posting.url.trim();
  const current = check !== null && check.url === postingUrl ? check : null;

  // The link's check, debounced: one per pause, the newest answer kept.
  useEffect(() => {
    if (!open || !postingUrl) {
      setCheckFailed(null);
      return;
    }
    if (check?.url === postingUrl) return;
    const mine = ++asked.current;
    const timer = window.setTimeout(() => {
      get("/api/ingest/check", { query: { url: postingUrl } })
        .then((reply) => {
          if (mine !== asked.current) return;
          const read = readCheck(reply);
          setCheck(read === null ? null : { ...read, url: postingUrl });
          setCheckFailed(read === null ? UNREACHABLE : null);
        })
        .catch((e: unknown) => {
          if (mine === asked.current) setCheckFailed(e instanceof Error ? e.message : UNREACHABLE);
        });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [open, postingUrl, check]);

  // The first field takes focus as it opens, on a wide screen; on a phone the keyboard waits for the user's tap.
  useEffect(() => {
    if (!open || phone()) return;
    const timer = window.setTimeout(() => {
      const field = document.querySelector<HTMLElement>("[data-k=add] .seg-panel input, [data-k=add] .seg-panel textarea");
      field?.focus({ preventScroll: true });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open, opening?.tab]);

  const edit = (next: Draft) => {
    setDraft(next);
    writeDraft(next);
    setWaiting(null);
  };

  const close = () => {
    const pushed = (location.state as { add?: unknown } | null)?.add === true;
    setAsking(null);
    if (pushed) navigate(-1);
    else navigate({ pathname: location.pathname, search: withoutAdd(location.search) }, { replace: true, state: location.state });
  };

  const goTo = (to: string) => {
    navigate({ pathname: location.pathname, search: withoutAdd(location.search) }, { replace: true, state: location.state });
    window.setTimeout(() => navigate(to), 0);
  };

  const failed = (e: unknown) => setError(e instanceof Error ? e.message : UNREACHABLE);

  // --------------------------------------------------------------- what a reply does

  const took = (reply: unknown, when: When) => {
    const r = readReply(reply);
    const cleared = { ...draft, posting: EMPTY_DRAFT.posting };
    setDraft(cleared);
    writeDraft(cleared);
    setChosen("tonight");                                // Now is never carried over to the next add
    setMatches(null);
    anyway.current = false;
    if (r.pending !== null) {                            // it's in already: the line and its link stay here
      setWaiting({ line: waitingLine(r), postingId: r.posting_id });
      return;
    }
    close();
    const id = r.posting_id;
    toast(addedWords(r, when, clock(night?.next_start)),
          id !== null ? { action: { label: "Open it", run: () => navigate(`/postings/${id}`) } } : {});
  };

  const refused = (e: unknown, body: object, when: When): boolean => {
    if (!(e instanceof ApiError)) return false;
    const found = readMatches(e.data);
    if (found !== null && e.status === 409) {           // the list is the 409's only message
      setMatches({ said: e.message, list: found });
      return true;
    }
    const paid = readAsked(e.data);
    if (paid !== null && e.status === 409) {             // a posting the poller found: its triage is a model call
      setAsking({ does: "add", chosen: when, body: { ...body, when, confirm: "triage_posting" },
                  title: `Triage ${[paid.company, paid.title].filter(Boolean).join(": ") || "this posting"}?`,
                  lines: [e.message, CHAIN_LINE] });
      return true;
    }
    return false;
  };

  // --------------------------------------------------------------- the filled button

  const addPosting = async () => {
    setError(null);
    setWaiting(null);
    setMatches(null);                                    // the last add's list goes with the next add
    let known = current;
    if (postingUrl && known === null) {
      try {
        const read = readCheck(await get("/api/ingest/check", { query: { url: postingUrl } }));
        if (read !== null) {
          known = { ...read, url: postingUrl };
          setCheck(known);
        }
      } catch (e) {
        failed(e);
        return;
      }
    }
    const body = postingBody(draft.posting, known, anyway.current);
    anyway.current = false;                              // Add anyway counts for its own click only
    if (typeof body === "string") {
      setError(body);
      return;
    }
    if (usable === "now") {
      const named = draft.posting.title.trim() || draft.posting.company.trim();
      setAsking({ does: "add", chosen: "now", body: { ...body, when: "now", confirm: "triage_posting" },
                  title: named ? `Add ${named} and triage it now?` : "Add this posting and triage it now?",
                  lines: [NOW_LINE, CHAIN_LINE] });
      return;
    }
    try {
      took(await mutation.mutateAsync(() => addForTonight(body as IngestBody)), "tonight");
    } catch (e) {
      if (!refused(e, body, "tonight")) failed(e);
    }
  };

  const addCompany = async () => {
    setError(null);
    const body = companyBody(draft.company.name, draft.company.url);
    if (typeof body === "string") {
      setError(body);
      return;
    }
    try {
      await mutation.mutateAsync(() => send("post", "/api/companies", { body }));
      const cleared = { ...draft, company: EMPTY_DRAFT.company };
      setDraft(cleared);
      writeDraft(cleared);
      close();
      toast(body.url ? `Added ${body.name}. Its board is read next.` : `Added ${body.name}. Discovery looks for its board next.`);
    } catch (e) {
      failed(e);
    }
  };

  const tailorPaste = () => {
    setError(null);
    const body = pasteBody(draft.paste);
    if (typeof body === "string") {
      setError(body);
      return;
    }
    setAsking({ does: "tailor", body, company: draft.paste.company.trim() });
  };

  const poll = async () => {
    setError(null);
    try {
      await mutation.mutateAsync(() => send("post", "/api/poll"));
      close();
      toast("Poll queued. The boards are read now.");
    } catch (e) {
      failed(e);
    }
  };

  const go: Record<Tab, () => unknown> = { posting: addPosting, company: addCompany, paste: tailorPaste, poll };

  // --------------------------------------------------------------- a match's buttons

  const lift = async (match: Match) => {
    try {
      const reply = await mutation.mutateAsync(() => send("post", "/api/postings/{posting_id}/lift",
                                                           { path: { posting_id: match.id } }));
      const { pending, pending_said: line } = readReply(reply);
      setMatches(null);
      setError(null);
      setWaiting({ line: line ?? (pending && WAITING_LINES[pending]) ?? WAITING_LINES.queued!, postingId: match.id });
    } catch (e) {
      failed(e);
    }
  };

  const unarchive = async (match: Match) => {
    if (unarchiveAsks(match)) {
      setAsking({ does: "unarchive", match });
      return;
    }
    try {
      const reply = await mutation.mutateAsync(() => bringBackFree(match.id));
      close();
      toast(addedWords({ ...readReply(reply), unarchived: true }, usable, null));
    } catch (e) {
      failed(e);
    }
  };

  // --------------------------------------------------------------- the Ask

  let ask: Omit<AskProps, "open" | "onClose"> | null = null;
  if (asking?.does === "add") {
    const was = asking;
    ask = { action: "add", body: asking.body, title: asking.title, lines: asking.lines, go: "Add and triage",
            onDone: (reply) => took(reply, was.chosen),
            onRefusal: (e) => refused(e, was.body, was.chosen) && readMatches(e.data) !== null };
  } else if (asking?.does === "tailor") {
    ask = { action: "tailor", body: asking.body, title: `Tailor a page for ${asking.company}?`,
            lines: ["The tailor reads your text and builds a page from it, then its review."], go: "Tailor",
            onDone: () => {
              const cleared = { ...draft, paste: EMPTY_DRAFT.paste };
              setDraft(cleared);
              writeDraft(cleared);
              close();
              toast("Tailoring queued. It shows under In motion on Tonight.");
            } };
  } else if (asking?.does === "unarchive") {
    const match = asking.match;
    ask = { action: "unarchive", values: { posting_id: match.id }, title: `Bring back ${match.company}: ${match.title}?`,
            lines: ["It comes back and is triaged again with today's bank.", CHAIN_LINE], go: "Unarchive",
            onDone: (reply) => {
              close();
              toast(addedWords({ ...readReply(reply), unarchived: true }, "now", null));
            } };
  }

  if (ask !== null) {                                   // the chain's line names the tailor's estimate (issue 932)
    const chain = chainLine(estimates.data?.tailor_resume);
    ask = { ...ask, lines: (ask.lines ?? []).filter((l) => l !== NOW_LINE || !halfOn)   // two prices say it (issue 2079)
      .map((l) => (l === CHAIN_LINE ? chain : l)) };
  }

  // --------------------------------------------------------------- the tabs

  const pane = (key: string) => {
    if (key === "company") {
      return (
        <div className="add-pane" data-pane="company">
          <Field label="Company" value={draft.company.name}
                 onChange={(name) => edit({ ...draft, company: { ...draft.company, name } })} />
          <Field label="Its careers page, board or search link (optional)" type="url" placeholder="https://"
                 value={draft.company.url} hint={COMPANY_HINT}
                 onChange={(url) => edit({ ...draft, company: { ...draft.company, url } })} />
        </div>
      );
    }
    if (key === "paste") {
      const p = draft.paste;
      const set = (part: Partial<typeof p>) => edit({ ...draft, paste: { ...p, ...part } });
      return (
        <div className="add-pane" data-pane="paste">
          <p className="dlg-line">{PASTE_LINE}</p>
          <div className="add-row">
            <Field label="Company" value={p.company} onChange={(company) => set({ company })} />
            <Field label="Title" value={p.title} onChange={(title) => set({ title })} />
          </div>
          <Field label="Location (optional)" value={p.location} onChange={(location) => set({ location })} />
          <Field as="textarea" label="Job description" rows={5} value={p.text}
                 placeholder="Paste the whole posting, qualifications included." onChange={(text) => set({ text })} />
          <Field as="select" label="Version to start from" value={p.variant} options={VARIANTS}
                 onChange={(variant) => set({ variant })} />
        </div>
      );
    }
    if (key === "poll") {
      return (
        <div className="add-pane" data-pane="poll">
          {paused ? (
            <>
              <p className="dlg-line" data-paused="">{PAUSED}</p>
              <p className="dlg-line">
                <Button kind="outlined" size="sm" onClick={() => goTo("/settings")}>Open Settings</Button>
              </p>
            </>
          ) : <p className="dlg-line">{POLL_LINE}</p>}
        </div>
      );
    }
    const p = draft.posting;
    const set = (part: Partial<typeof p>) => edit({ ...draft, posting: { ...p, ...part } });
    const fields = wantsFields(current, p.url, p.text);
    const line = postingUrl && checkFailed !== null && current === null ? checkFailed
      : checkLine(postingUrl ? current : null, p.text.trim() !== "");
    return (
      <div className="add-pane" data-pane="posting">
        <Field label="Posting link" type="url" placeholder="https://" value={p.url} hint={line}
               onChange={(url) => set({ url })} />
        {current?.kind === "board" ? (
          <p className="dlg-line">
            <Button kind="outlined" size="sm" data-follow="" onClick={() => {
              edit({ ...draft, posting: { ...p, url: "" }, company: { ...draft.company, url: p.url.trim() } });
              setTab("company");
            }}>Follow it on the Company tab</Button>
          </p>
        ) : null}
        <Field as="textarea" label="Job description (optional)" rows={4} value={p.text}
               placeholder="For any other site, paste the whole posting, qualifications included."
               onChange={(text) => set({ text })} />
        {fields ? (
          <div className="add-row" data-fields="">
            <Field label="Company" value={p.company} onChange={(company) => set({ company })} />
            <Field label="Title" value={p.title} onChange={(title) => set({ title })} />
            <Field label="Location (optional)" value={p.location} onChange={(location) => set({ location })} />
          </div>
        ) : null}
        <div className="add-when" role="group" aria-labelledby="add-when-l">
          <span className="add-label" id="add-when-l">When the model reads it</span>
          <Segmented label="When the model reads it" value={usable} onChange={(w) => setChosen(w as When)}
                     items={[{ key: "tonight", label: option.label, disabled: !option.enabled },
                             { key: "now", label: "Now" }]} />
          <span className="hint" data-when-hint="">
            {usable === "tonight" ? `${option.hint} ${FREE_LINE}` : option.enabled ? nowHint : `${option.why} ${nowHint}`}
          </span>
        </div>
        {waiting !== null ? (
          <p className="add-note" data-add-waiting="" role="status">
            {waiting.line}{" "}
            {waiting.postingId !== null ? (
              <button type="button" className="linkish" onClick={() => goTo(`/postings/${waiting.postingId}`)}>
                Open the posting
              </button>
            ) : null}
          </p>
        ) : null}
        {matches !== null ? (
          <div className="add-matches" data-matches="" role="status">
            <p className="add-note">{matches.said}</p>
            <ul>
              {matches.list.map((m) => (
                <li key={m.id} data-match={m.id}>
                  <button type="button" className="linkish" onClick={() => goTo(`/postings/${m.id}`)}>
                    {m.company}: {m.title}
                  </button>
                  <span className="soft"> {matchWords(m)}</span>
                  {m.pending ? <Button kind="outlined" size="sm" onClick={() => lift(m)}>Move to front</Button> : null}
                  {m.archived ? <Button kind="outlined" size="sm" onClick={() => unarchive(m)}>Unarchive</Button> : null}
                </li>
              ))}
            </ul>
            <Button kind="outlined" size="sm" data-anyway="" onClick={() => {
              anyway.current = true;
              void addPosting();
            }}>Add anyway</Button>
          </div>
        ) : null}
      </div>
    );
  };

  if (ask !== null) lastAsk.current = ask;               // kept while the Ask leaves, so it can fade and hand focus back
  const shownAsk = ask ?? lastAsk.current;
  const hideGo = tab === "poll" && paused;
  return (
    <>
      <Dialog open={open} onClose={close} title="Add" ease data-k="add" error={error}
              onEdit={() => setError(null)}
              footer={(
                <>
                  <Button kind="quiet" onClick={close}>Not now</Button>
                  {hideGo ? null : <Button kind="filled" onClick={() => go[tab]()} data-go="">{GO[tab]}</Button>}
                </>
              )}>
        <Tabs label="What to add" items={TABS} value={tab}
              onChange={(key) => { setTab(key as Tab); setError(null); }}>
          {pane}
        </Tabs>
      </Dialog>
      {shownAsk !== null ? <Ask {...shownAsk} open={asking !== null} onClose={() => setAsking(null)} data-k="add-ask" /> : null}
    </>
  );
}
