// Implements docs/architecture.md §6 (Proof, the new interface: The frame, What the user waits for; issue 1923). Hands the
// router's moves to timing.ts, from inside the frame around every page: an address as the router begins to open it, its
// page's code still loading, and again once it is there. Draws nothing.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useLocation, useNavigation } from "react-router";
import { type Waits as Watch, watchWaits } from "./timing";

export function Waits(): null {
  const client = useQueryClient();
  const { pathname } = useLocation();
  const next = useNavigation().location?.pathname;       // undefined but while a page's code loads
  const watch = useRef<Watch | null>(null);
  useEffect(() => {
    const made = watchWaits(client);
    watch.current = made;
    return () => made.stop();
  }, [client]);
  useEffect(() => {
    if (next === undefined) watch.current?.at(pathname);
    else watch.current?.going(next);
  }, [next, pathname]);
  return null;
}
