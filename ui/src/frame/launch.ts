// Implements docs/architecture.md §6 (Proof, the new interface: The installable app; docs/console/app.md). The launch
// screen, `#boot` in index.html, drawn by inline CSS before any script runs, fades out over 180 ms once the page has
// drawn: at once when the page's content is in (`[data-page]`) or its read failed (`[data-page-error]`); and when its
// data is slower than the script, it gives way to the page's loading state (the heading and grey rows) after a short
// wait, never to a blank page. It is removed once faded. Issue 670: it fades at once, too, when the router draws the
// frame while the first page's code loads (`<Frame starting />`, `data-starting`), so the user sees the frame and its top bar
// running instead of a still launch screen for the whole load.

/** How long the launch screen fades. */
export const FADE_MS = 180;
/** How long, once the page's heading is in, it waits for the page's data before giving way to the loading state. */
export const GRACE_MS = 250;

const DRAWN = "#main [data-page], #main [data-page-error], .frame[data-starting]";
const HEADING = "#main h1";

/** Fades `#boot` out once the page under it has drawn; does nothing when there is none. */
export function endLaunch(doc: Document = document): void {
  const boot = doc.getElementById("boot");
  if (boot === null) return;
  let grace: ReturnType<typeof setTimeout> | null = null;
  let done = false;
  const fade = () => {
    if (done) return;
    done = true;
    observer.disconnect();
    if (grace !== null) clearTimeout(grace);
    boot.classList.add("gone");
    setTimeout(() => boot.remove(), FADE_MS + 20);
  };
  const look = () => {
    if (doc.querySelector(DRAWN) !== null) fade();
    else if (grace === null && doc.querySelector(HEADING) !== null) grace = setTimeout(fade, GRACE_MS);
  };
  const observer = new MutationObserver(look);
  observer.observe(doc.body, { childList: true, subtree: true });
  look();
}
