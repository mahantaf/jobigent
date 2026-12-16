// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, A column that scrolls on
// its own). A side column beside a longer list or page (Tonight's side column, the workspace's pane) is never taller
// than the window below its own top, so its last line is in sight wherever the page is scrolled, and a wheel or a
// swipe over it scrolls it alone, without the page scrolling first (issue 998, Robin, Dec 6, items 16 and 23). Only
// where the column stands beside the rest, the media query given; elsewhere it takes no height of its own.

import { useEffect, useState } from "react";

/** Space kept under the column, in px, so its last line never touches the window's edge. */
export const OWN_SCROLL_GAP = 16;

/** The column's height: the window below its top, less the gap; never under 160 px. */
export function ownHeight(windowHeight: number, top: number, gap: number = OWN_SCROLL_GAP): number {
  return Math.max(160, Math.floor(windowHeight - Math.max(0, top) - gap));
}

/** A ref for the column: its max-height kept at the window below its top while `media` matches, on scroll, on resize
 * and as the page under it changes. A callback ref, so a column drawn again under a new key is fitted again. */
export function useOwnScroll(media: string): (el: HTMLElement | null) => void {
  const [el, setEl] = useState<HTMLElement | null>(null);
  useEffect(() => {
    if (el === null) return undefined;
    const query = window.matchMedia(media);
    let frame = 0;
    const fit = () => {
      frame = 0;
      if (!query.matches) {
        el.style.removeProperty("max-height");
        el.removeAttribute("data-own-scroll");
        return;
      }
      el.style.maxHeight = `${ownHeight(window.innerHeight, el.getBoundingClientRect().top)}px`;
      el.setAttribute("data-own-scroll", "");
    };
    const soon = () => {
      if (frame === 0) frame = window.requestAnimationFrame(fit);
    };
    fit();
    window.addEventListener("scroll", soon, { passive: true });
    window.addEventListener("resize", soon);
    query.addEventListener("change", soon);
    const seen = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(soon);
    seen?.observe(document.body);
    return () => {
      if (frame !== 0) window.cancelAnimationFrame(frame);
      window.removeEventListener("scroll", soon);
      window.removeEventListener("resize", soon);
      query.removeEventListener("change", soon);
      seen?.disconnect();
      el.style.removeProperty("max-height");
      el.removeAttribute("data-own-scroll");
    };
  }, [el, media]);
  return setEl;
}
