// Implements docs/architecture.md §6 (Proof, the new interface: The frame, The extension's line) and §2.7 (step 9 part
// three). The rail's line about the extension (the plan's §4.11 and §4.3): "Extension 1.8 is here", its version as its
// mark gives it, or "No extension here" with Get it, which says how to get it, from extension/README.md's Install and
// Set the address, in the frame's own sheet. On a phone there is no rail, and no extension to get.

import { useExtension } from "../ext/bridge";

export const NO_EXTENSION = "No extension here";
export const GET_TITLE = "Get the extension";

export function hereWords(version: string): string {
  return `Extension ${version} is here`;
}

/** How to get it, step by step, for this address. */
export function howLines(origin: string): string[] {
  return [
    "On your Mac, pull ~/jobagent: git -C ~/jobagent pull --ff-only origin main.",
    "In Chrome, open chrome://extensions, turn on Developer mode, click Load unpacked and pick ~/jobagent/extension.",
    `Open the extension's options, add this address, ${origin}, click Save, then reload this page.`,
  ];
}

export const HOW_PHONE = "A phone, an iPad or Safari takes no extension: there the form is filled on the server and you watch it here.";

/** The line, and with no extension Get it, which opens the frame's sheet of how (Frame.tsx draws it with its own
 * dialog, so the frame imports nothing of the kit). */
export function ExtensionLine({ onGet }: { readonly onGet: () => void }) {
  const here = useExtension();
  if (here.kind !== "none") {
    return <p className="rail-ext" data-extension={here.version}><span className="clip">{hereWords(here.version)}</span></p>;
  }
  return (
    <div className="rail-ext" data-extension="">
      <span className="clip">{NO_EXTENSION}</span>
      <button type="button" className="btn quiet" onClick={onGet} aria-haspopup="dialog" data-get-extension="">Get it</button>
    </div>
  );
}

/** What Get it says: how, step by step, for this address. */
export function HowToGet() {
  return (
    <>
      <h2 className="h-pane">{GET_TITLE}</h2>
      <ol className="dlg-steps">
        {howLines(window.location.origin).map((line) => <li key={line}>{line}</li>)}
      </ol>
      <p className="xs soft">{HOW_PHONE}</p>
    </>
  );
}
