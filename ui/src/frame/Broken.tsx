// Implements docs/architecture.md §6 (Proof, the new interface: The frame, A page that can't be shown; issue 2365). What
// stands in a page's place when it can't be drawn, inside the frame, at the page's own address: its files couldn't be
// loaded (files.ts), or it threw while drawing. The router's error element for every page (main.tsx). Never an error's
// own words, a file's name or a stack. A page that threw may have thrown on a reply the query client still holds, so the
// replies no page on screen reads are let go, and the page asks anew the next time it is drawn; one the frame reads too
// is asked again before a Try again, and once by itself when the user comes back to a page that broke.

import { useQueryClient } from "@tanstack/react-query";
import { Component, type ReactNode, useCallback, useEffect, useRef } from "react";
import { Link, useLocation, useNavigate, useNavigation, useRouteError } from "react-router";
import { Button } from "../kit/Button";
import { FilesError, freshParts } from "./files";
import { currentOf } from "./nav";
import { focusHeading } from "./PageView";

export const BROKEN = "This page couldn't be shown.";
export const TRY_AGAIN = "Try again";

/** The addresses that broke and haven't been tried again since. */
const broke = new Set<string>();

/** Focus that fell to the document when what held it went is given to the page's heading. */
function keepFocus(): void {
  if (document.activeElement === null || document.activeElement === document.body) focusHeading();
}

/** Around a part of the frame that reads what a page reads (Search reads Tonight's reply, Add Activity's), so a reply it
 * can't draw takes that part alone, never the frame; it is drawn again at the next address or Try again, `at`. */
export class Guard extends Component<{ readonly at: string; readonly children: ReactNode }, { readonly failed: boolean; readonly at: string }> {
  state = { failed: false, at: this.props.at };

  static getDerivedStateFromProps(props: { at: string }, state: { at: string }) {
    return state.at === props.at ? null : { failed: false, at: props.at };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export function Broken() {
  const error = useRouteError();
  const files = error instanceof FilesError ? error : null;
  const client = useQueryClient();
  const navigate = useNavigate();
  const loading = useNavigation().state === "loading";
  const location = useLocation();
  const here = useRef(location);
  here.current = location;
  const shown = useRef(false);

  // The same address again, in its place: the router asks for the files anew, or draws the page anew.
  const again = useCallback(async () => {
    broke.delete(here.current.pathname);
    if (files === null) await client.refetchQueries({ type: "active" });
    if (!shown.current) return;                          // the user left meanwhile: never pulled back
    const { pathname, search, hash, state } = here.current;
    await navigate({ pathname, search, hash }, { replace: true, state });
  }, [client, files, navigate]);

  useEffect(() => {
    shown.current = true;
    keepFocus();
    return () => {
      shown.current = false;
      keepFocus();
    };
  }, []);

  useEffect(() => {
    freshParts();
    if (files !== null) {
      if (files.gone) return undefined;
      const back = () => void again();
      window.addEventListener("online", back);
      return () => window.removeEventListener("online", back);
    }
    client.removeQueries({ type: "inactive" });
    const { pathname } = here.current;
    if (broke.has(pathname)) void again();
    else broke.add(pathname);
    return undefined;
  }, [again, client, error, files]);

  // The name of the page that broke, held while it fades out and the address is already the next page's.
  const named = useRef({ error, path: location.pathname });
  if (named.current.error !== error) named.current = { error, path: location.pathname };
  const name = currentOf(named.current.path)?.label ?? "Page";
  return (
    <>
      <h1>{name}</h1>
      <p className="page-said" role="alert" data-page-error="" data-gone={files?.gone ? "" : undefined}>
        {files?.message ?? BROKEN}{" "}
        {files?.gone ? <Button size="sm" onClick={() => window.location.reload()}>Reload</Button>
          : <Button size="sm" waiting={loading} onClick={again}>{TRY_AGAIN}</Button>}
        {files === null ? <Link to="/tonight">Open Tonight</Link> : null}
      </p>
    </>
  );
}
