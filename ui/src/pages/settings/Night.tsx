// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md). The night's budget and
// window in Spending, the one control for them here (issue 1502): the Nightly switch's own, saved through it, in the
// place of policy.nightly_budget's row, which is read only while the switch was never saved, and says so. Each field
// saves when the user leaves it or presses Enter, only once the user has typed in it (issue 1554), Escape putting it back; a
// refusal shows under the row and the field goes back to the switch's value. The switch itself is turned on and off on
// Tonight and Activity.

import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Tag } from "../../kit/Marks";
import {
  NAMES, NIGHT_KNOB, type NightPatch, SOURCE_WORDS, type SettingRow, type SettingsNight, budgetText, nightSourceWords,
} from "./model";

/** Saves one field: whether it was saved, and the sentence to show under the row when it was refused. */
export type SaveNight = (patch: NightPatch) => Promise<{ readonly saved: boolean; readonly why: string | null }>;

function Field({ label, type, value, save }: {
  readonly label: string; readonly type: "time" | "number"; readonly value: string;
  readonly save: (text: string) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(value);
  const field = useRef<HTMLInputElement>(null);
  const current = useRef(value);
  current.current = value;
  const sent = useRef(false);
  const typed = useRef(false);                           // the user has typed since the field was last drawn
  const redraw = (to: string) => {
    typed.current = false;
    setDraft(to);
  };
  // A newer read draws the field again, focused or not, unless the user is typing in it or the user's save is on its way.
  useEffect(() => {
    if (sent.current || (typed.current && document.activeElement === field.current)) return;
    redraw(value);
  }, [value]);
  const same = () => draft === value || (type === "number" && draft !== "" && value !== "" && Number(draft) === Number(value));
  const commit = () => {
    if (sent.current || !typed.current) return;          // once, though leaving it for the question blurs it
    typed.current = false;
    if (same()) return;
    sent.current = true;
    void save(draft).then((saved) => {
      sent.current = false;
      if (!saved) redraw(current.current);
    });
  };
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();                                // its keypress would press the question's button
      commit();
    }
    if (e.key === "Escape") redraw(value);
  };
  return (
    <input ref={field} className="input set-input" aria-label={label} type={type} value={draft}
           {...(type === "number" ? { min: 0, step: "any", inputMode: "decimal" as const } : {})}
           onChange={(e) => { typed.current = true; setDraft(e.target.value); }} onBlur={commit} onKeyDown={key} />
  );
}

export function Night({ night, row, keys, save }: {
  readonly night: SettingsNight;
  /** policy.nightly_budget's row, for where a budget never saved on the switch comes from. */
  readonly row: SettingRow | undefined;
  readonly keys: boolean;
  readonly save: SaveNight;
}) {
  const [refused, setRefused] = useState<string | null>(null);
  const send = async (patch: NightPatch) => {
    setRefused(null);
    const { saved, why } = await save(patch);
    setRefused(why);
    return saved;
  };
  return (
    <div className="set-row" data-knob={NIGHT_KNOB} data-night="">
      <div className="set-row-text">
        <span className="set-name">{NAMES[NIGHT_KNOB]}</span>
        <span className="set-line">The Nightly switch's budget in dollars, and the hours its night runs.</span>
        <span className="set-line" data-night-source="">{nightSourceWords(night, row)}</span>
        <span className="set-line" data-night-on="">
          {night.on ? "Nightly is on." : "Nightly is off: nothing runs tonight."}{" "}
          <Link to="/activity">Turn it on or off on Activity</Link>
        </span>
        {keys ? <code className="set-key" data-key="">{NIGHT_KNOB}</code> : null}
      </div>
      <div className="set-row-ctl">
        <Field label="Most to spend in a night" type="number" value={budgetText(night.budget)}
               save={(budget) => send({ budget })} />
        <div className="set-hours">
          <label>From <Field label="The night starts" type="time" value={night.start} save={(start) => send({ start })} /></label>
          <label>to <Field label="The night ends" type="time" value={night.end} save={(end) => send({ end })} /></label>
        </div>
        <span className="set-from">
          <Tag>{night.saved ? "Nightly switch" : SOURCE_WORDS[row?.source ?? "default"]}</Tag>
        </span>
      </div>
      {refused !== null ? <p className="set-refused" role="alert" data-refused="">{refused}</p> : null}
    </div>
  );
}
