// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Arriving at one
// setting (issue 1896): `#/settings?at=<knob>` opens Settings at it. Once the page has drawn it, the fold that holds it
// opens, it scrolls to the middle, its control takes focus and it flashes once. He may do something else first, a key,
// a press or a scroll while the page still loads, and then nothing moves under him.

import { flash } from "../frame/PageView";

/** The address's parameter that names the setting. */
export const AT_PARAM = "at";
/** How long the page has to draw it. */
export const ARRIVE_MS = 15_000;
const LOOK_MS = 50;

/** The setting's row, its cell in Models, or its row in Fixed limits. */
export function placeOf(knob: string, root: ParentNode = document): HTMLElement | null {
  const name = CSS.escape(knob);
  const found = root.querySelector<HTMLElement>(`#view [data-knob="${name}"], #view [data-cell="${name}"], #view [data-section=fixed] tr[data-key="${name}"]`);
  // The price list is a table of its own, a row a model.
  return found ?? (knob === "prices" ? root.querySelector<HTMLElement>("#view [data-section=fixed] h4") : null);
}

function goTo(place: HTMLElement): void {
  for (let fold = place.closest("details"); fold !== null; fold = fold.parentElement?.closest("details") ?? null) fold.open = true;
  place.scrollIntoView({ block: "center" });
  const control = place.querySelector<HTMLElement>("input, select, button");
  if (control === null) place.setAttribute("tabindex", "-1");
  (control ?? place).focus({ preventScroll: true });
  flash(place);
}

/** Goes to the setting once Settings shows it; the function it returns stops waiting. */
export function arriveAt(knob: string): () => void {
  const until = Date.now() + ARRIVE_MS;
  const own = ["keydown", "pointerdown", "wheel", "touchstart"] as const;
  const stop = () => {
    window.clearInterval(timer);
    for (const kind of own) window.removeEventListener(kind, stop, true);
  };
  const timer = window.setInterval(() => {
    const place = document.getElementById("view")?.dataset.phase === "showing" ? placeOf(knob) : null;
    if (place === null && Date.now() < until) return;
    stop();
    if (place !== null) goTo(place);
  }, LOOK_MS);
  for (const kind of own) window.addEventListener(kind, stop, { capture: true, passive: true });
  return stop;
}
