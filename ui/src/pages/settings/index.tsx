// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md). The Settings page,
// at #/settings: the plan's R6 (§4.8, §12.5, §17.6). What runs by itself, as switches with no double negative; Spending,
// where raising a limit asks first; Advanced, folded: the models with each prompt's spend, today's spend by step adding
// up to the frame's figure, the engines and the rest, the token limits and the fixed limits; Last changes; and This
// browser, the extension and the theme, above the "Install on your phone" card (issue 486). One read, GET
// /api/settings, on open, on focus when older than 30 s and after an action, never on a timer. A change saves at once
// with PUT /api/settings/{knob}, the night's budget and window with PUT /api/nightly (issue 1502), but a raised limit and a changed model, which ask first; Reset sends its POST; each
// reply is the page drawn again. A refusal is the API's sentence under its row, and the control goes back to the value
// in force. The start check's refusal of the policy in force shows above everything. File keys show only with "Show
// file keys" on. Everything is keyed, so a refresh keeps scroll, focus, the open fold and what the user typed.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { get, send } from "../../api/client";
import { QUERIES, queryOptions } from "../../api/queries";
import { STILL_LOADING, STILL_LOADING_MS } from "../../frame/PageLoad";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { Estimate } from "../../kit/Ask";
import { Switch } from "../../kit/Switch";
import { Table } from "../../kit/Table";
import { Toaster, toast } from "../../kit/Toast";
import { todayWords } from "../../kit/paid";
import { Advanced } from "./Advanced";
import { Browser } from "./Browser";
import { Install } from "./Install";
import { Knob, type KnobActions } from "./Knob";
import { Night, type SaveNight } from "./Night";
import type { Nightly } from "../tonight/model";
import {
  type ModelRow, NAMES, NIGHT_KNOB, type NightPatch, type SettingChange, type SettingRow, type SettingsNight,
  type SettingsRead, modelEstimate, nameOf, nightBody, nightOf, nightSavedWords, pricesOf, raiseQuestion, raises,
  raisesNight, savedWords, valueWords,
} from "./model";
import "./settings.css";
import { localTime } from "../../kit/time";

type Asking =
  | { readonly kind: "raise"; readonly row: SettingRow; readonly value: unknown; readonly done: (ok: boolean) => void }
  | { readonly kind: "model"; readonly row: SettingRow; readonly model: ModelRow; readonly value: unknown;
      readonly done: (ok: boolean) => void }
  | { readonly kind: "night"; readonly was: number; readonly value: number; readonly patch: NightPatch;
      readonly done: (ok: boolean) => void };

function rowsOf(read: SettingsRead, key: string): (SettingRow | ModelRow)[] {
  return read.groups.find((g) => g.key === key)?.rows ?? [];
}

function knobs(rows: readonly (SettingRow | ModelRow)[]): SettingRow[] {
  return rows.filter((r): r is SettingRow => "knob" in r);
}

function when(at: string): string {
  return localTime(at, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) ?? at;
}

function LastChanges({ changes, named }: { readonly changes: readonly SettingChange[];
                                           readonly named: (knob: string) => SettingRow | undefined }) {
  return (
    <section className="set-sec" aria-labelledby="set-h-changes" data-section="changes">
      <h2 id="set-h-changes">Last changes</h2>
      <p className="set-line">The last twenty from here, newest first.</p>
      <Table label="Last changes" empty="No change from here yet."
             columns={[{ key: "when", label: "When" }, { key: "what", label: "Setting" }, { key: "was", label: "Was" },
                       { key: "now", label: "Now" }]}
             rows={changes.map((c, i) => {
               const row = named(c.knob);
               const name = `${row ? nameOf(row) : c.knob}${c.action === "reset" ? " (reset)" : ""}`;
               return { key: `${c.changed_at}-${c.knob}-${i}`, name, cells: {
                 when: <time dateTime={c.changed_at}>{when(c.changed_at)}</time>, what: name,
                 was: valueWords(c.knob, c.old), now: valueWords(c.knob, c.new),
               } };
             })} />
    </section>
  );
}

function Loading() {
  const lines = (n: number) => Array.from({ length: n }, (_, j) => (
    <span key={j} className="skel" style={{ width: `${[62, 84, 70, 48][j % 4]}%` }} />
  ));
  return (
    <div className="set-body" aria-busy="true" data-skeleton="">
      <p className="vh" role="status">Loading.</p>
      {[6, 4, 2].map((n, i) => <div key={i} className="set-sec set-skel" aria-hidden="true">{lines(n)}</div>)}
    </div>
  );
}

function Page({ read }: { readonly read: SettingsRead }) {
  const client = useQueryClient();
  const activity = useQuery({ ...queryOptions("activity"), enabled: false });   // the frame's own read, its figure
  const [keys, setKeys] = useState(false);
  const [refused, setRefused] = useState<Readonly<Record<string, string>>>({});
  const [asking, setAsking] = useState<Asking | null>(null);
  const put = useMutation({ mutationFn: ({ knob, value }: { knob: string; value: unknown }) =>
    send("put", "/api/settings/{knob}", { path: { knob }, body: { value } }) as Promise<SettingsRead> });
  const back = useMutation({ mutationFn: (knob: string) =>
    send("post", "/api/settings/{knob}/reset", { path: { knob } }) as Promise<SettingsRead> });

  // The switch's four are saved together, so the three the user didn't change are read from it now, never from an old read:
  // a switch turned off on another page stays off.
  const nightly = useMutation({ mutationFn: async (patch: NightPatch) => {
    const body = nightBody(await get("/api/nightly"), patch);
    if (typeof body === "string") throw new Error(body);
    return send("put", "/api/nightly", { body }) as Promise<Nightly>;
  } });

  const drawn = (reply: SettingsRead) => client.setQueryData(QUERIES.settings.key, reply);
  const said = (knob: string, sentence: string | null) => setRefused((r) => {
    const { [knob]: _, ...rest } = r;
    return sentence === null ? rest : { ...rest, [knob]: sentence };
  });

  const sendSave = async (row: SettingRow, value: unknown): Promise<boolean> => {
    try {
      drawn(await put.mutateAsync({ knob: row.knob, value }));
      said(row.knob, null);
      toast(savedWords(row, value));
      return true;
    } catch (e) {
      said(row.knob, e instanceof Error ? e.message : String(e));
      return false;
    }
  };

  const sendNight = async (patch: NightPatch): Promise<void> => {
    const night: SettingsNight = nightOf(await nightly.mutateAsync(patch));
    client.setQueryData<SettingsRead>(QUERIES.settings.key, (was) => was && { ...was, nightly: night });
    toast(nightSavedWords(night));
  };
  // One field at a time: leaving one for the other never has two saves each keeping the other's old value.
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const saveNight: SaveNight = (patch) => {
    const next = saving.current.then(async () => {
      try {
        if (patch.budget !== undefined) {
          const now = await get("/api/nightly");
          const body = nightBody(now, patch);
          if (typeof body !== "string" && now.budget !== null && raisesNight(now.budget, body.budget)) {
            const { budget: value } = body;
            const was = now.budget;
            const saved = await new Promise<boolean>((done) => setAsking({ kind: "night", was, value, patch, done }));
            return { saved, why: null };
          }
        }
        await sendNight(patch);
        return { saved: true, why: null };
      } catch (e) {
        return { saved: false, why: e instanceof Error ? e.message : String(e) };
      }
    });
    saving.current = next;
    return next;
  };

  const models = rowsOf(read, "models") as ModelRow[];
  const actions: KnobActions = {
    keys,
    refused: (knob) => refused[knob] ?? null,
    save: (row, value) => {
      said(row.knob, null);
      if (raises(row, value)) {
        return new Promise((done) => setAsking({ kind: "raise", row, value, done }));
      }
      const model = row.knob.startsWith("models.") ? models.find((m) => m.models.knob === row.knob) : undefined;
      if (model !== undefined) return new Promise((done) => setAsking({ kind: "model", row, model, value, done }));
      return sendSave(row, value);
    },
    reset: (row) => {
      void (async () => {
        try {
          drawn(await back.mutateAsync(row.knob));
          said(row.knob, null);
          toast(`${nameOf(row)} is back to the file's value.`);
        } catch (e) {
          said(row.knob, e instanceof Error ? e.message : String(e));
        }
      })();
    },
  };

  const [error, setError] = useState<string | null>(null);
  const close = (ok: boolean) => {
    asking?.done(ok);
    setAsking(null);
    setError(null);
  };
  const confirm = async () => {
    if (asking === null) return;
    setError(null);
    try {
      if (asking.kind === "night") {
        await sendNight(asking.patch);
      } else {
        drawn(await put.mutateAsync({ knob: asking.row.knob, value: asking.value }));
        said(asking.row.knob, null);
        toast(savedWords(asking.row, asking.value));
      }
      close(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const all = read.groups.flatMap((g) => g.key === "models"
    ? (g.rows as ModelRow[]).flatMap((m) => [m.models, m.effort, m.thinking, m.max_tokens]) : knobs(g.rows));
  const named = (knob: string) => all.find((r) => r.knob === knob);
  const spending = knobs(rowsOf(read, "spending"));
  const estimate = asking?.kind === "model" ? modelEstimate(asking.model, pricesOf(read), asking.value) : null;

  return (
    <div className="set-body page-in" data-page="">
      <div className="set-keys"><Switch checked={keys} onChange={setKeys}>Show file keys</Switch></div>
      {read.errors.length ? (
        <p className="set-check" role="alert" data-start-check="">
          {`The worker's start check refuses this policy: ${read.errors.join("; ")}.`}
        </p>
      ) : null}
      <section className="set-sec" aria-labelledby="set-h-auto" data-section="auto">
        <h2 id="set-h-auto">What runs by itself</h2>
        <p className="set-line">Each applies at the next job or request.</p>
        <div className="set-rows">{knobs(rowsOf(read, "auto")).map((r) => <Knob key={r.knob} row={r} actions={actions} />)}</div>
      </section>
      <section className="set-sec" aria-labelledby="set-h-spending" data-section="spending">
        <h2 id="set-h-spending">Spending</h2>
        <p className="set-line">Dollars a UTC day and a night. Raising a limit asks first.</p>
        <div className="set-rows">
          {spending.filter((r) => !r.knob.startsWith("token_ceiling.")).map((r) => r.knob === NIGHT_KNOB
            ? <Night key={r.knob} night={read.nightly} row={r} keys={keys} save={saveNight} />
            : <Knob key={r.knob} row={r} actions={actions} />)}
        </div>
      </section>
      <Advanced models={models} other={knobs(rowsOf(read, "other"))}
                tokens={spending.filter((r) => r.knob.startsWith("token_ceiling."))} fixed={knobs(rowsOf(read, "fixed"))}
                spent={activity.data?.budget.spent} actions={actions} />
      <LastChanges changes={read.changes} named={named} />
      <Browser />
      <Install />
      <Dialog open={asking !== null} onClose={() => close(false)} error={error} onEdit={() => setError(null)}
              data-k={asking?.kind === "model" ? "change-model" : "raise-limit"}
              title={asking === null ? "" : asking.kind === "raise" ? raiseQuestion(asking.row, asking.value)
                : asking.kind === "night" ? `Raise ${NAMES[NIGHT_KNOB]} to ${valueWords(NIGHT_KNOB, asking.value)}?`
                : `Run ${asking.model.prompt} on ${valueWords("", asking.value)}?`}
              footer={(
                <>
                  <Button kind="quiet" onClick={() => close(false)}>Not now</Button>
                  <Button kind="filled" waiting={put.isPending || nightly.isPending} onClick={() => void confirm()} data-go="">
                    {asking?.kind === "model" ? "Change the model" : asking?.value === null ? "Remove it" : "Raise it"}
                  </Button>
                </>
              )}>
        {asking === null ? null : asking.kind === "raise" ? (
          <>
            <p className="dlg-line">{`It is ${valueWords(asking.row.knob, asking.row.value)} now.`}</p>
            <p className="dlg-line">{asking.row.line}</p>
          </>
        ) : asking.kind === "night" ? (
          <>
            <p className="dlg-line">{`It is ${valueWords(NIGHT_KNOB, asking.was)} now.`}</p>
            <p className="dlg-line">Dollars per night for overnight jobs, saved on the Nightly switch.</p>
          </>
        ) : (
          <>
            <p className="dlg-line">{`It runs on ${valueWords("", asking.row.value)} now.`}</p>
            {estimate ? <Estimate quote={{ ...estimate, quoted: null }} today={todayWords(activity.data?.budget)} /> : null}
          </>
        )}
      </Dialog>
    </div>
  );
}

export function Component() {
  const query = useQuery(queryOptions("settings"));
  const read: SettingsRead | undefined = query.data;
  const waiting = read === undefined && (query.isFetching || query.error === null);
  const [still, setStill] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((t) => t + 1);
    void query.refetch();
  };
  let body: ReactNode;
  if (read !== undefined) {
    body = (
      <>
        {query.error ? (
          <p className="set-said" role="alert" data-refresh-error="">
            {`${query.error.message} What shows below is from the last read.`}{" "}
            <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
          </p>
        ) : null}
        <Page read={read} />
      </>
    );
  } else if (!waiting && query.error) {
    body = (
      <>
        <p className="set-said" role="alert" data-page-error="">
          {query.error.message} <Button kind="outlined" size="sm" onClick={retry}>Try again</Button>
        </p>
        <Browser />
        <Install />
      </>
    );
  } else {
    body = (
      <>
        <Loading />
        {still ? (
          <p className="set-said" role="status" data-still="">
            {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
          </p>
        ) : null}
      </>
    );
  }
  return (
    <div className="set-page">
      <h1>Settings</h1>
      <p className="set-lede">What runs by itself and what it may spend. A change saves at once, kept on the server and
        laid over the profile's policy; Reset brings back the file's value.</p>
      {body}
      <Toaster />
    </div>
  );
}
