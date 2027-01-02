// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, Tonight's run; docs/console/tonight.md). The
// Nightly switch as the plan's §17.2 keeps it, built so Activity reuses it: on Tonight the switch, with the window and
// the budget in words and a link to Activity, where `hours` adds the two times and the budget as fields. Every change
// saves all four with PUT /api/nightly; turning it on with no budget is refused before anything is sent; any refusal,
// the API's included, toasts its sentence and puts the switch back as it was saved; a save toasts "Nightly is on,
// 10:00 PM to 9:00 AM." or "Nightly is off." and draws from the reply. Off, it says "Nightly is off: nothing runs
// tonight." The hours are the machine's own, as the switch stores them. While the run is on, its progress stands under
// the line (NightProgress.tsx, issue 1503); Activity draws its own.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router";
import { send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Switch } from "../../kit/Switch";
import { toast } from "../../kit/Toast";
import {
  NIGHT_NOTHING, NIGHT_POLLER_ON, type Nightly, type NightlyIn, TURN_ON, money, nightNothing, nightRunning, nightlyBody,
  nightlyLine, savedWords, windowWords,
} from "./model";
import { NightProgress } from "./NightProgress";

export interface NightlyRunProps {
  /** The switch as the last read gave it (GET /api/tonight's `tonight`, or GET /api/nightly). */
  readonly nightly: Nightly;
  /** Activity's form: the two times and the budget as fields. Tonight shows them in words. */
  readonly hours?: boolean;
}

/** The saved switch, and what the browser shows while a save is on its way or after one landed. */
export function NightlyRun({ nightly, hours = false }: NightlyRunProps) {
  const id = useId();
  const [saved, setSaved] = useState<Nightly>(nightly);
  const [on, setOn] = useState(nightly.on);
  const [start, setStart] = useState(nightly.start);
  const [end, setEnd] = useState(nightly.end);
  const [budget, setBudget] = useState(nightly.budget === null ? "" : String(nightly.budget));
  const save = useMutation({
    mutationFn: (body: NightlyIn) => send("put", "/api/nightly", { body }) as Promise<Nightly>,
  });

  // A newer read draws the switch again, unless a save is on its way or a field holds the user's typing.
  useEffect(() => {
    if (save.isPending) return;
    setSaved(nightly);
    setOn(nightly.on);
    const typing = document.activeElement?.closest?.(`[data-nightly="${id}"] input`) != null;
    if (!typing) {
      setStart(nightly.start);
      setEnd(nightly.end);
      setBudget(nightly.budget === null ? "" : String(nightly.budget));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nightly]);

  const putBack = (n: Nightly) => {
    setOn(n.on);
    setStart(n.start);
    setEnd(n.end);
    setBudget(n.budget === null ? "" : String(n.budget));
  };

  const change = async (next: { on?: boolean; start?: string; end?: string; budget?: string }) => {
    if (save.isPending) return;                          // one save at a time; the switch stays focusable
    const want = { on, start, end, budget, ...next };
    setOn(want.on);
    const body = nightlyBody(want.on, want.start, want.end, want.budget);
    if (typeof body === "string") {
      toast(body);
      putBack(saved);
      return;
    }
    try {
      const reply = await save.mutateAsync(body);
      setSaved(reply);
      putBack(reply);
      toast(savedWords(reply));
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e));
      putBack(saved);
    }
  };

  const shown: Nightly = { ...saved, on };
  return (
    <section className="tn-panel" aria-labelledby={`${id}-h`} data-nightly={id} data-section="run">
      <div className="tn-panel-hd">
        <h3 id={`${id}-h`}>Tonight's run</h3>
        <Switch checked={on} onChange={(value) => void change({ on: value })}>
          <span className="vh">Nightly</span>
        </Switch>
      </div>
      <div className="tn-panel-bd">
        {hours ? (
          <div className="tn-hours">
            <label>From <input type="time" value={start} onChange={(e) => setStart(e.target.value)}
                               onBlur={() => start !== saved.start && void change({ start })} /></label>
            <label>to <input type="time" value={end} onChange={(e) => setEnd(e.target.value)}
                             onBlur={() => end !== saved.end && void change({ end })} /></label>
            <label>budget $<input type="number" min="0" step="0.5" inputMode="decimal" value={budget}
                                  onChange={(e) => setBudget(e.target.value)}
                                  onBlur={() => budget !== (saved.budget === null ? "" : String(saved.budget)) && void change({ budget })} /></label>
          </div>
        ) : on ? (
          <p data-window="">
            From <b>{windowWords(shown).split(" to ")[0]}</b> to <b>{windowWords(shown).split(" to ")[1]}</b>
            {saved.budget === null ? ", with no budget." : <>, up to <b>{money(saved.budget)}</b>.</>}
          </p>
        ) : null}
        <p className="soft" data-line="" aria-live="polite">{nightlyLine(shown)}</p>
        {!hours && on && nightRunning(saved) ? <NightProgress nightly={saved} /> : null}
        {hours ? null : <Link className="tn-link" to="/activity">Change hours and budget on Activity</Link>}
      </div>
    </section>
  );
}

/** The night that takes nothing, as a card above Needs you (issue 932; the classic console's, issue 323): its line, and
 * Turn it on while the poller's postings wait for night_poller, which sets the knob through the Settings route, its
 * check and its log, toasts, and reads again. Nothing while the night takes something. */
export function NightNothing({ nightly }: { readonly nightly: Nightly }) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const nothing = nightNothing(nightly);
  if (nothing === null) return null;
  const turnOn = async () => {
    setBusy(true);
    try {
      await send("put", "/api/settings/{knob}", { path: { knob: "night_poller" }, body: { value: true } });
      toast(NIGHT_POLLER_ON);
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      void afterAction(client);
    }
  };
  return (
    <section className="tn-sec" aria-labelledby="tn-h-night-nothing" data-section="night-nothing">
      <ul className="tn-list tn-cards">
        <li className="tn-need tn-card" data-night-nothing="">
          <div>
            <h3 id="tn-h-night-nothing">{NIGHT_NOTHING}</h3>
            <p className="soft">{nothing.line}</p>
          </div>
          {nothing.turnOn ? (
            <div className="tn-acts">
              <Button kind="outlined" size="sm" waiting={busy} onClick={() => void turnOn()} data-night-poller-on="">{TURN_ON}</Button>
            </div>
          ) : null}
        </li>
      </ul>
    </section>
  );
}
