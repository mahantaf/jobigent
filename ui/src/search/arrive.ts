// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Arriving at one
// setting (issue 1896): `#/settings?at=<knob>` opens Settings at it; so does `#/you?at=<item>` You at a saved answer, a profile
// field, a project or a fact, and `#/notifications?at=<id>` Notifications at one of them (issue 1911). Once the page has drawn it, the fold that holds it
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

/** An item of the You page: the row that holds its This is wrong button. */
export function itemOf(item: string, root: ParentNode = document): HTMLElement | null {
  return root.querySelector(`#view [data-wrong="${CSS.escape(item)}"]`)?.closest("li") ?? null;
}

/** A notification's row; the page lists the newest first and a page at a time, so while it isn't drawn Show more is pressed. */
export function notificationOf(id: string, root: ParentNode = document): HTMLElement | null {
  const found = root.querySelector<HTMLElement>(`#view [data-note="${CSS.escape(id)}"]`);
  if (found === null) root.querySelector<HTMLButtonElement>("#view [data-show-more]:not([disabled], [aria-disabled=true], [aria-busy=true])")?.click();
  return found;
}

/** What finds the place an address names, or null when it names none. */
export function placeIn(pathname: string, search: string): (() => HTMLElement | null) | null {
  const at = new URLSearchParams(search).get(AT_PARAM);
  const finds = { "/settings": placeOf, "/you": itemOf, "/notifications": notificationOf }[pathname];
  return at === null || finds === undefined ? null : () => finds(at);
}

function goTo(place: HTMLElement): void {
  const own = place.querySelector<HTMLDetailsElement>(":scope > details");      // a project's facts, folded in its row
  if (own !== null) own.open = true;
  for (let fold = place.closest("details"); fold !== null; fold = fold.parentElement?.closest("details") ?? null) fold.open = true;
  place.scrollIntoView({ block: "center" });
  const control = place.closest("li") === place ? null : place.querySelector<HTMLElement>("input, select, button");
  if (control === null) place.setAttribute("tabindex", "-1");
  (control ?? place).focus({ preventScroll: true });
  flash(place);
}

/** Goes to the place once its page shows it; the function it returns stops waiting. */
export function arriveAt(find: () => HTMLElement | null): () => void {
  const until = Date.now() + ARRIVE_MS;
  const own = ["keydown", "pointerdown", "wheel", "touchstart"] as const;
  const stop = () => {
    window.clearInterval(timer);
    for (const kind of own) window.removeEventListener(kind, stop, true);
  };
  const timer = window.setInterval(() => {
    const place = document.getElementById("view")?.dataset.phase === "showing" ? find() : null;
    if (place === null && Date.now() < until) return;
    stop();
    if (place !== null) goTo(place);
  }, LOOK_MS);
  for (const kind of own) window.addEventListener(kind, stop, { capture: true, passive: true });
  return stop;
}
