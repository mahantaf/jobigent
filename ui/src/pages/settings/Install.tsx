// Implements docs/architecture.md §6 (Proof, the new interface: The installable app; docs/console/app.md). Settings'
// "Install on your phone" card: the icon and the three steps on an iPhone, said once, here. It is a card and nothing
// more: Proof never asks to be installed anywhere else, and never again once it is.

import { NAME } from "../../brand";

export function Install() {
  return (
    <section className="set-install" aria-labelledby="set-install-h" data-install="">
      <img src="icons/icon-180.png" width="60" height="60" alt="" />
      <div className="set-install-text">
        <h2 id="set-install-h">Install on your phone</h2>
        <p>{NAME} opens from its icon like an app, full screen with no browser bar, over Tailscale.</p>
        <ol>
          <li>On your iPhone, with Tailscale on, open {NAME} in Safari.</li>
          <li>Tap Share.</li>
          <li>Tap Add to Home Screen.</li>
        </ol>
      </div>
    </section>
  );
}
