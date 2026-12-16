// Implements docs/architecture.md §6 (Proof, the new interface: The routes). The entry: the hash routes of the plan's
// links, each page's chunk loaded when it opens, `#/` opening Tonight, an unknown address saying so, and the
// extension's `/#posting=<id>` becoming `#/postings/<id>`; the one query client around them; and the frame around
// every page (frame/, issue 461), with his theme set from what this browser kept before anything draws; and the launch
// screen faded once the first page has drawn (frame/launch.ts, The installable app, issue 486). While the first
// page's chunk loads the router draws the same frame, starting, so the frame and the top bar show at once (issue 670).
// `#/tonight/posting/:id` is Tonight with a posting's drawer over it (issue 892).

import "./tokens.css";
import "./main.css";
import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter, Link, Navigate, RouterProvider, type RouteObject } from "react-router";
import { inSample } from "./api/client";
import { makeQueryClient } from "./api/queries";
import { NAME } from "./brand";
import { Frame } from "./frame/Frame";
import { endLaunch } from "./frame/launch";
import { applyPick, readPick } from "./frame/theme";

/** Every address of the plan's §3 and the folder under pages/ that draws it, each loaded as a chunk of its own. */
const ROUTES: RouteObject[] = [
  { path: "tonight", lazy: () => import("./pages/tonight") },
  { path: "tonight/posting/:id", lazy: () => import("./pages/tonight") },
  { path: "postings", lazy: () => import("./pages/postings") },
  { path: "postings/:id", lazy: () => import("./pages/postings") },
  { path: "applications", lazy: () => import("./pages/applications") },
  { path: "page/:applicationId/:tab", lazy: () => import("./pages/workspace") },
  { path: "insights/:tab", lazy: () => import("./pages/insights") },
  { path: "activity", lazy: () => import("./pages/activity") },
  { path: "notifications", lazy: () => import("./pages/notifications") },
  { path: "you", lazy: () => import("./pages/you") },
  { path: "settings", lazy: () => import("./pages/settings") },
  { path: "kit", lazy: () => import("./pages/kit") },
];

/** The extension's link to a posting, `/#posting=<id>`, made the posting's own address before the router reads it;
 * replaced, so Back never returns to the old form. */
function fromExtension(): void {
  const found = /^#posting=(\d+)$/.exec(window.location.hash);
  if (found) window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}#/postings/${found[1]}`);
}

function NoSuchPage() {
  return (
    <>
      <h1>No such page.</h1>
      <p>
        <Link to="/tonight">Open Tonight</Link>
      </p>
    </>
  );
}

document.title = NAME;
applyPick(readPick());
if (inSample()) document.documentElement.setAttribute("data-sample", "");
fromExtension();
const router = createHashRouter([
  {
    path: "/",
    element: <Frame />,
    hydrateFallbackElement: <Frame starting />,
    children: [{ index: true, element: <Navigate to="/tonight" replace /> }, ...ROUTES, { path: "*", element: <NoSuchPage /> }],
  },
]);
const queries = makeQueryClient();
const root = document.getElementById("root");
if (root === null) throw new Error("index.html has no #root");
createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
endLaunch();
