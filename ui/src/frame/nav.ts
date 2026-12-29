// Implements docs/architecture.md §6 (Proof, the new interface: The frame). The plan's seven destinations (§3), in
// the rail's order, each with its address, its icon and the addresses that mark it current; the phone's tab bar holds
// the first four and More, which holds the other three with Notifications.

import type { IconName } from "./icons";

export interface Destination {
  readonly label: string;
  /** The address its link opens. */
  readonly to: string;
  readonly icon: IconName;
  /** The first part of every address that marks it current. */
  readonly part: string;
}

export const DESTINATIONS: readonly Destination[] = [
  { label: "Tonight", to: "/tonight", icon: "moon", part: "tonight" },
  { label: "Postings", to: "/postings", icon: "list", part: "postings" },
  { label: "Applications", to: "/applications", icon: "send", part: "applications" },
  { label: "Insights", to: "/insights/funnel", icon: "chart", part: "insights" },
  { label: "Activity", to: "/activity", icon: "pulse", part: "activity" },
  { label: "You", to: "/you", icon: "user", part: "you" },
  { label: "Settings", to: "/settings", icon: "sliders", part: "settings" },
];

/** On a phone: the four the tab bar holds; the rest, and Notifications, are under More. */
export const TABS = DESTINATIONS.slice(0, 4);
export const MORE: readonly Destination[] = [
  ...DESTINATIONS.slice(4),
  { label: "Notifications", to: "/notifications", icon: "bell", part: "notifications" },
];

/** The destination an address belongs to, by its first part; a workspace (`/page/...`) marks the one it was opened
 * from when its link says so (`state.from`), else none. */
export function currentOf(pathname: string, from?: unknown): Destination | null {
  const first = pathname.split(/[/?]/)[1] ?? "";
  if (first === "page" && typeof from === "string") return currentOf(from);
  return [...DESTINATIONS, ...MORE].find((d) => d.part === first) ?? null;
}
