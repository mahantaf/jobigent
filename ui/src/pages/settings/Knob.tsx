// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md). One knob's control:
// a switch for a yes or no, its words beside it and never a double negative; a menu where the knob has choices; a field
// for a number or a word, saved when the user leaves it or presses Enter, only once the user has typed in it. Beside it where its
// value comes from, and while the console's value holds, the file's and Reset. A refusal is the API's sentence under
// the row, and the control goes back to the value in force. What the user is typing is never replaced by a refresh.

import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { Button } from "../../kit/Button";
import { Switch } from "../../kit/Switch";
import { Tag } from "../../kit/Marks";
import {
  INVERTED, SOURCE_WORDS, type SettingRow, choiceWords, choicesOf, fileWords, lineOf, nameOf, parsed, shown, valueWords,
} from "./model";

export interface KnobActions {
  /** Saves a value: at once, or after the question a raised limit or a changed model asks; true once it is saved,
   * false when it was refused or the question was put away. */
  readonly save: (row: SettingRow, value: unknown) => Promise<boolean>;
  readonly reset: (row: SettingRow) => void;
  /** The API's sentence for this knob's last refused change, or null. */
  readonly refused: (knob: string) => string | null;
  /** Show file keys is on. */
  readonly keys: boolean;
}

/** The control alone, for a row or a Models cell: labelled by `label`. */
export function Control({ row, label, actions }: { readonly row: SettingRow; readonly label: string;
                                                   readonly actions: KnobActions }) {
  const [draft, setDraft] = useState(shown(row));
  const field = useRef<HTMLInputElement>(null);
  const current = useRef(row);
  current.current = row;
  const sent = useRef(false);
  const typed = useRef(false);                           // the user has typed since the field was last drawn
  const redraw = (to: string) => {
    typed.current = false;
    setDraft(to);
  };
  // A newer read draws the field again, focused or not, unless the user is typing in it; the reply to what the user sent always does.
  useEffect(() => {
    if (sent.current || !typed.current || document.activeElement !== field.current) redraw(shown(row));
    sent.current = false;
  }, [row]);

  if (!row.editable) return <span className="set-value" data-value="">{valueWords(row.knob, row.value)}</span>;
  if (row.kind === "bool") {
    const on = INVERTED.has(row.knob) ? row.value !== true : row.value === true;
    return (
      <Switch checked={on} onChange={(c) => void actions.save(row, INVERTED.has(row.knob) ? !c : c)}>
        {label}
      </Switch>
    );
  }
  if (row.choices) {
    const choices = choicesOf(row);
    const at = choices.findIndex((c) => c === row.value);
    return (
      <select className="input set-select" aria-label={label} value={String(at)} data-control=""
              onChange={(e) => {
                const next = choices[Number(e.target.value)];
                if (next !== row.value) void actions.save(row, next);
              }}>
        {choices.map((c, i) => <option key={i} value={String(i)}>{choiceWords(row.knob, c)}</option>)}
      </select>
    );
  }
  const commit = () => {
    if (sent.current || !typed.current) return;          // once, though leaving it for the question blurs it
    typed.current = false;
    if (draft.trim() === shown(row).trim()) return;
    sent.current = true;
    void actions.save(row, parsed(row, draft)).then((saved) => {
      if (!saved) {                                      // refused, or the question put away: the value in force again
        sent.current = false;
        redraw(shown(current.current));
      }
    });
  };
  const enter = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();                                // its keypress would press the question's button
      commit();
    }
    if (e.key === "Escape") redraw(shown(row));
  };
  const number = row.kind === "int" || row.kind === "number";
  return (
    <input ref={field} className="input set-input" aria-label={label} data-control=""
           type={number ? "number" : "text"} inputMode={number ? "decimal" : undefined}
           step={row.kind === "int" ? 1 : number ? "any" : undefined} value={draft}
           onChange={(e) => { typed.current = true; setDraft(e.target.value); }} onBlur={commit} onKeyDown={enter} />
  );
}

/** Where the value comes from; while the console's holds, the file's value and Reset. */
export function From({ row, actions, compact = false }: { readonly row: SettingRow; readonly actions: KnobActions;
                                                         readonly compact?: boolean }) {
  if (compact && row.source !== "console") return null;
  return (
    <span className="set-from" data-from={row.source}>
      <Tag>{SOURCE_WORDS[row.source]}</Tag>
      {row.source === "console" ? (
        <>
          {!compact ? <span className="set-file" data-file="">{fileWords(row)}</span> : null}
          <Button kind="quiet" size="sm" onClick={() => actions.reset(row)} data-reset={row.knob}
                  aria-label={`Reset ${nameOf(row)}`} title={fileWords(row)}>Reset</Button>
        </>
      ) : null}
    </span>
  );
}

/** One knob's row: its name, what it does, its key when file keys show, its control, where it comes from. */
export function Knob({ row, actions }: { readonly row: SettingRow; readonly actions: KnobActions }) {
  const id = useId();
  const name = nameOf(row);
  const refused = actions.refused(row.knob);
  const bool = row.kind === "bool" && row.editable;
  return (
    <div className="set-row" data-knob={row.knob}>
      <div className="set-row-text">
        {bool ? <Control row={row} label={name} actions={actions} /> : <span className="set-name" id={`${id}-n`}>{name}</span>}
        <span className="set-line">{lineOf(row)}</span>
        {actions.keys ? <code className="set-key" data-key="">{row.knob}</code> : null}
      </div>
      <div className="set-row-ctl">
        {bool ? null : <Control row={row} label={name} actions={actions} />}
        <From row={row} actions={actions} />
      </div>
      {refused !== null ? <p className="set-refused" role="alert" data-refused="">{refused}</p> : null}
    </div>
  );
}
