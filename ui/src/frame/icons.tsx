// Implements docs/architecture.md §6 (Proof, the new interface: The frame). The frame's icons and the wordmark's mark,
// drawn from the plan's prototype (docs/console/plan/prototype/js/core.js), each hidden from assistive technology:
// the link or button around it carries the words.

import type { ReactNode } from "react";

export type IconName = "moon" | "list" | "send" | "chart" | "pulse" | "user" | "sliders" | "more" | "sun" | "help" | "bell" | "reload"
  | "plus" | "search" | "hand" | "check" | "alert";

const PATHS: Record<IconName, ReactNode> = {
  moon: <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />,
  list: <path d="M4 6h16M4 12h16M4 18h10" />,
  send: <path d="M21 3 10 14M21 3l-7 18-4-7-7-4 18-7z" />,
  chart: <path d="M4 20V10M10 20V4M16 20v-8M22 20H2" />,
  pulse: <path d="M2 12h4l3-8 4 16 3-8h6" />,
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
    </>
  ),
  sliders: (
    <>
      <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12" />
      <circle cx="16" cy="6" r="2" />
      <circle cx="10" cy="12" r="2" />
      <circle cx="18" cy="18" r="2" />
    </>
  ),
  more: (
    <>
      <circle cx="5" cy="12" r="1.2" />
      <circle cx="12" cy="12" r="1.2" />
      <circle cx="19" cy="12" r="1.2" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19" />
    </>
  ),
  help: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 16.9v.1" />
    </>
  ),
  bell: <path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4l2-2zM10 20a2 2 0 0 0 4 0" />,
  reload: <path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v4h-4" />,
  plus: <path d="M12 5v14M5 12h14" />,
  // The notifications' glyphs (issue 477): needs you, finished, failed; the night's is the moon.
  hand: <path d="M8 11V5a1.5 1.5 0 0 1 3 0v5M11 10V4a1.5 1.5 0 0 1 3 0v6M14 10V6a1.5 1.5 0 0 1 3 0v8c0 4-2.5 7-6.5 7S5 18.5 4 15l-1-3a1.4 1.4 0 0 1 2.6-1L8 14" />,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  alert: <path d="M12 4 2.5 20h19L12 4zM12 10v4.5M12 17.4v.1" />,
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </>
  ),
};

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      {PATHS[name]}
    </svg>
  );
}

/** The wordmark's mark: a page with two lines and a blue check. */
export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 28 28" aria-hidden="true" focusable="false">
      <rect x="5" y="2.5" width="18" height="23" rx="1.5" style={{ fill: "var(--page)", stroke: "var(--ink)" }} strokeWidth="1.6" />
      <path d="M9 9h10M9 13h6" style={{ stroke: "var(--ink-3)" }} strokeWidth="1.6" strokeLinecap="round" fill="none" />
      <path d="m9.5 19 3 3 6.5-7" style={{ stroke: "var(--accent)" }} strokeWidth="2.4" strokeLinecap="round"
            strokeLinejoin="round" fill="none" />
    </svg>
  );
}
