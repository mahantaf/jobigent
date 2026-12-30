// Implements docs/architecture.md §6 (Proof, the new interface: The frame, A page that can't be shown; issue 2365). A
// page's own files, its script and its style, asked for so that a failure can be tried again without a reload. A failure
// is told apart by asking the API: nothing answers, and the page says what a read with no answer says; the API answers,
// and the files are asked for once more, since the connection may have been back a moment later; still none, and the
// file is gone, as after a build is swept, so only a reload helps.

import { type ComponentType, createElement, lazy } from "react";
import { ApiError, NO_SERVER, get } from "../api/client";
import { QUERIES } from "../api/queries";

/** The newer build's line, at the top of the frame and where a page whose files are gone would be. */
export const READY = "A new version is ready.";

/** A page's files couldn't be loaded: its one sentence, and whether they are gone from a server that answers. */
export class FilesError extends Error {
  readonly gone: boolean;

  constructor(message: string, gone: boolean) {
    super(message);
    this.name = "FilesError";
    this.gone = gone;
  }
}

/** Every stylesheet each lazily loaded file under src/pages/ needs, its own and its shared chunks', by the file's path
 * from src/, which vite.config.ts writes into the build; there is none under `npm run dev` and in Vitest. */
declare const __PROOF_STYLES__: Record<string, string[]>;
const STYLES: Record<string, string[]> = import.meta.env.PROD ? __PROOF_STYLES__ : {};

/** The stylesheets that failed to load and haven't loaded since. */
const dead = new Set<string>();

/** Keeps every stylesheet that fails to load, its link taken out of the document. Vite asks for a stylesheet once: after
 * a failure its next try imports the page's script alone, and the page would be drawn without its style. */
export function watchStyles(): void {
  document.addEventListener("error", (event) => {
    const link = event.target;
    if (!(link instanceof HTMLLinkElement)) return;
    if (link.rel === "stylesheet") dead.add(link.href);
    link.remove();
  }, true);
}

/** Asks again for every stylesheet that failed; each that loads is dead no more, and one that fails again stays. */
async function restyle(): Promise<void> {
  await Promise.all([...dead].map((href) => new Promise<void>((done) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.crossOrigin = "";
    link.addEventListener("load", () => {
      dead.delete(href);
      done();
    });
    link.addEventListener("error", () => done());        // watchStyles has kept it and taken its link out
    link.href = href;
    document.head.append(link);
  })));
}

/** Why the API gave no answer, in the client's sentence; null when it answered. */
async function noAnswer(): Promise<string | null> {
  try {
    await get(QUERIES.meta.path);
    return null;
  } catch (e) {
    return e instanceof ApiError ? e.message : NO_SERVER;
  }
}

/** What loads the files of `page`, a file's path from src/, or throws a FilesError saying why not. A stylesheet the page
 * needs that is still failed holds it, whichever page asked for it first; another page's that is gone never does. */
export function files<T>(page: string, load: () => Promise<T>): () => Promise<T> {
  const needs = (STYLES[page] ?? []).map((path) => new URL(path, document.baseURI).href);
  const ask = async () => {
    await restyle();
    const loaded = await load();
    if (needs.some((href) => dead.has(href))) throw new Error("a stylesheet of the page's failed");
    return loaded;
  };
  return async () => {
    try {
      return await ask();
    } catch {
      const said = await noAnswer();
      if (said !== null) throw new FilesError(said, false);
    }
    try {
      return await ask();
    } catch {
      throw new FilesError(READY, true);
    }
  };
}

const failed = new Set<() => void>();

/** Lets every part whose files failed ask for them again the next time it is drawn. */
export function freshParts(): void {
  for (const renew of failed) renew();
  failed.clear();
}

/** React's `lazy` for a part of a page. React keeps a failed one failed for good; this one starts over after
 * `freshParts`, never by itself, so a part drawn again while the connection is gone asks once and no more. `page` is as in
 * `files`. */
export function lazyPart<P extends object>(page: string, load: () => Promise<ComponentType<P>>): ComponentType<P> {
  const ask = files(page, load);
  const make = () => lazy(() => ask().then((part) => ({ default: part }), (e: unknown) => {
    failed.add(() => { part = make(); });
    throw e;
  }));
  let part = make();
  return function Part(props: P) {
    return createElement(part as unknown as ComponentType<P>, props);
  };
}
