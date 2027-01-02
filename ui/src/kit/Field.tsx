// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Field: a label, the
// control (a line, a box of text, or a list to pick from), a hint, and an error line. The error is tied to the control
// (`aria-invalid`, `aria-describedby`) and clears on the next key the user types; a new error from the caller shows again.
// On a phone the control is 16 px, so the browser never zooms into it, and 42 px tall.

import { type ChangeEvent, useEffect, useId, useState } from "react";
import "./kit.css";

interface Common {
  readonly label: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly hint?: string;
  /** What is wrong with the value, in a sentence; cleared on the next key. */
  readonly error?: string | null;
  readonly name?: string;
  readonly placeholder?: string;
  readonly disabled?: boolean;
}

export type FieldProps =
  | (Common & { readonly as?: "input"; readonly type?: "text" | "email" | "url" | "number" | "search" | "tel" })
  | (Common & { readonly as: "textarea"; readonly rows?: number })
  | (Common & { readonly as: "select"; readonly options: readonly { readonly value: string; readonly label: string }[] });

export function Field(props: FieldProps) {
  const { label, value, onChange, hint, error = null, name, placeholder, disabled } = props;
  const id = useId();
  const [shown, setShown] = useState<string | null>(error);
  useEffect(() => setShown(error), [error]);
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = shown ? `${id}-error` : undefined;
  const described = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  const common = {
    id, name, disabled, className: "input", value, "aria-invalid": shown ? (true as const) : undefined,
    "aria-describedby": described,
    onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => {
      setShown(null);                                    // the next key the user types clears it; Tab, moving on, doesn't
      onChange(event.target.value);
    },
  };
  let control;
  if (props.as === "textarea") {
    control = <textarea {...common} rows={props.rows ?? 4} placeholder={placeholder} />;
  } else if (props.as === "select") {
    control = (
      <select {...common}>
        {props.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    );
  } else {
    control = <input {...common} type={props.type ?? "text"} placeholder={placeholder} />;
  }
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {control}
      {hint ? <span className="hint" id={hintId}>{hint}</span> : null}
      {shown ? <span className="error" id={errorId}>{shown}</span> : null}
    </div>
  );
}
