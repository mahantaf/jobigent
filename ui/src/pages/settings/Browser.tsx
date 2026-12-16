// Implements docs/architecture.md §6 (Proof, the new interface: Settings, The frame's theme; docs/console/settings.md).
// Settings' This browser: what this browser holds, kept in it and never on the server. The extension as the bridge
// sees it (ui/src/ext/bridge.ts, the one file that touches the extension's contract): here at the version this build
// expects, here at another, or not here. And the theme, Light or Dark, which the frame's theme switch changes too
// (theme.ts keeps it in this browser).

import { EXPECTED, type Here, useExtension } from "../../ext/bridge";
import { Segmented } from "../../kit/Segmented";
import { switchTheme, useTheme } from "../../frame/theme";

/** The extension's line, from what the bridge sees. */
export function extensionWords(here: Here): string {
  if (here.kind === "none") {
    return "The extension isn't in this browser. Without it, Submit opens the form in the live view, and Fill this "
      + "form isn't offered.";
  }
  if (here.kind === "here") return `The extension, version ${here.version}, is in this browser.`;
  return `This browser has the extension's version ${here.version}; this build expects ${EXPECTED}. Update the `
    + "extension: pull ~/jobagent on your Mac, then click Reload on Chrome's Extensions page.";
}

export function Browser() {
  const theme = useTheme();
  const here = useExtension();
  return (
    <section className="set-sec" aria-labelledby="set-h-browser" data-section="browser">
      <h2 id="set-h-browser">This browser</h2>
      <p className="set-line">Kept in this browser alone.</p>
      <div className="set-rows">
        <div className="set-row" data-browser="extension">
          <div className="set-row-text">
            <span className="set-name">The extension</span>
            <span className="set-line" data-extension={here.kind}>{extensionWords(here)}</span>
          </div>
        </div>
        <div className="set-row" data-browser="theme">
          <div className="set-row-text">
            <span className="set-name">Theme</span>
            <span className="set-line">Light or dark, in this browser, until you pick again.</span>
          </div>
          <div className="set-row-ctl">
            <Segmented label="Theme" value={theme} items={[{ key: "light", label: "Light" }, { key: "dark", label: "Dark" }]}
                       onChange={(key) => {
                         if (key !== theme) switchTheme();
                       }} />
          </div>
        </div>
      </div>
    </section>
  );
}
