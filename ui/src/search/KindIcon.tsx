// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). The icon beside
// the heading of each kind of record Search finds (issue 1911), drawn as the frame's own are (ui/src/frame/icons.tsx)
// and hidden from assistive technology: the heading says the kind. What the page itself offers, its pages, things to do
// and settings, has none, as before.

import type { ReactNode } from "react";
import type { Group } from "./results";

const PATHS: Partial<Record<Group, ReactNode>> = {
  "Pages and applications": <path d="M21 3 10 14M21 3l-7 18-4-7-7-4 18-7z" />,
  Postings: <path d="M4 6h16M4 12h16M4 18h10" />,
  Companies: <path d="M4 21V5l8-2v18M12 9h8v12M3 21h18M7.5 8.5h1M7.5 12.5h1M7.5 16.5h1M15.5 13h1M15.5 17h1" />,
  "Resume pages": <path d="M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6" />,
  "Saved answers": <path d="M4 5h16v11H10l-4 4v-4H4zM8.5 10.5l2 2 4-4" />,
  Notes: <path d="M5 4h14v10l-5 6H5zM19 14h-5v6M8.5 9h7" />,
  "Stories and topics": <path d="M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14" />,
  "Profile, facts and bullets": (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
    </>
  ),
  Notifications: <path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4l2-2zM10 20a2 2 0 0 0 4 0" />,
  "Failed and waiting jobs": (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  "Company pages": (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18" />
    </>
  ),
};

export function KindIcon({ group }: { readonly group: string }) {
  const path = PATHS[group as Group];
  return path === undefined ? null : (
    <svg className="pal-kind" viewBox="0 0 24 24" aria-hidden="true" focusable="false" data-kind={group}>{path}</svg>
  );
}
