// Implements docs/architecture.md §6 (Proof, the new interface: The frame, Progress and loading;
// docs/console/progress.md). The plan's §4.15, a page is loading, and §7.6 moment 21: the page's heading at once, in
// its final place, then grey blocks while its read is open (the top bar runs, Busy.tsx); the page fades in over 120 ms
// and the heading never moves, nor loses focus, since it is the same element before and after. After 8 seconds a line
// says "Still loading. The server may be busy." with Retry, which asks again and starts the 8 seconds over. A read that
// fails before any landed says the client's one sentence with Retry; never a fixture, never a number made up. Issue 670:
// while the grey blocks show, the kit's spinner at 20 px and "Loading" stand right of the heading (role status), the
// kit's stepping dots under reduced motion, and go when the page fades in (PageHeading, which Tonight draws too).

import { type ReactNode, useEffect, useState } from "react";
import { Button, Spinner } from "../kit/Button";
import "../kit/progress.css";

/** How long a page waits before it says it is still loading. */
export const STILL_LOADING_MS = 8_000;
export const STILL_LOADING = "Still loading. The server may be busy.";

/** What PageLoad reads of a query: useQuery's result has it. */
export interface PageRead<T> {
  readonly data: T | undefined;
  readonly error: Error | null;
  readonly isFetching: boolean;
  readonly refetch: () => unknown;
}

export interface PageLoadProps<T> {
  /** The page's heading, drawn at once. */
  readonly heading: ReactNode;
  readonly read: PageRead<T>;
  /** The grey blocks while it loads: how many lines each holds. */
  readonly blocks?: readonly number[];
  readonly children: (data: T) => ReactNode;
}

const WIDTHS = [72, 58, 66, 49];

/** A page's heading, and while its first read is out the spinner and "Loading" beside it. The heading is the same
 * element either way, so it never moves and keeps focus. */
export function PageHeading({ heading, waiting }: { readonly heading: ReactNode; readonly waiting: boolean }) {
  return (
    <div className="page-head">
      <h1>{heading}</h1>
      {waiting ? (
        <span className="page-wait" role="status" data-loading="">
          <Spinner />
          Loading
        </span>
      ) : null}
    </div>
  );
}

export function PageLoad<T>({ heading, read, blocks = [3, 4, 2], children }: PageLoadProps<T>) {
  const { data, error, isFetching } = read;
  const waiting = data === undefined && (isFetching || error === null);
  const [tries, setTries] = useState(0);
  const [still, setStill] = useState(false);
  useEffect(() => {
    setStill(false);
    if (!waiting) return undefined;
    const timer = setTimeout(() => setStill(true), STILL_LOADING_MS);
    return () => clearTimeout(timer);
  }, [waiting, tries]);
  const retry = () => {
    setTries((n) => n + 1);
    read.refetch();
  };
  let body: ReactNode;
  if (data !== undefined) {
    body = <div className="page-in" data-page="">{children(data)}</div>;
  } else if (!waiting && error !== null) {
    body = (
      <p className="page-said" role="alert" data-page-error="">
        {error.message} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
      </p>
    );
  } else {
    body = (
      <>
        <div className="pageskel" aria-busy="true" data-skeleton="">
          {blocks.map((n, b) => (
            <div className="blk" key={b} aria-hidden="true">
              {Array.from({ length: n }, (_, i) => <span key={i} className="skel" style={{ width: `${WIDTHS[i % 4]}%` }} />)}
            </div>
          ))}
        </div>
        {still ? (
          <p className="page-said" role="status" data-still="">
            {STILL_LOADING} <Button kind="outlined" size="sm" onClick={retry}>Retry</Button>
          </p>
        ) : null}
      </>
    );
  }
  return (
    <div className="page-load">
      <PageHeading heading={heading} waiting={waiting} />
      {body}
    </div>
  );
}
