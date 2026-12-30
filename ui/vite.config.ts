// Implements docs/architecture.md §6 (Proof, the new interface): the build. `base: './'` so one build serves /next/
// now and / after the cutover; the browser floor as the build target; no dev-server proxy, so `npm run dev` can't
// reach any API. The build id is the first 12 hex digits of the SHA-256 over index.html, package-lock.json and every
// file under src/ and public/ (the manifest and the icons, copied as they are; issue 486), in path order, each as its path from ui/, a NUL, its bytes and a NUL; ui/scripts/build_id.py computes
// it the same way in Python. It is embedded in the bundle and written to build.json beside index.html. Each page's chunk
// is named for its folder, assets/page-<folder>-<hash>.js, and each fixture's for sample mode, assets/sample-<name>-
// <hash>.js, so a test can tell which loaded (§6, The routes; Sample data). pdf.js's worker, an .mjs file imported
// with `?url`, is written as .js, the only script the API serves under /next/ (issue 468). The stylesheets each page
// needs are written into the script for frame/files.ts (issue 2402).

import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const UI = dirname(fileURLToPath(import.meta.url));

function filesUnder(folder: string): string[] {
  if (!existsSync(folder)) return [];
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    return entry.isDirectory() ? filesUnder(path) : entry.isFile() ? [path] : [];
  });
}

function buildId(): string {
  const paths = [join(UI, "index.html"), join(UI, "package-lock.json"), ...filesUnder(join(UI, "src")), ...filesUnder(join(UI, "public"))]
    .map((path) => relative(UI, path).split(sep).join("/"))
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const hash = createHash("sha256");
  for (const path of paths) {
    hash.update(path, "utf8");
    hash.update("\0");
    hash.update(readFileSync(join(UI, path)));
    hash.update("\0");
  }
  return hash.digest("hex").slice(0, 12);
}

const BUILD = buildId();

function buildJson(): Plugin {
  return {
    name: "proof-build-json",
    apply: "build",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "build.json", source: JSON.stringify({ build: BUILD }) + "\n" });
    },
  };
}

const STYLES = "__PROOF_STYLES__";

/** Writes into the script the stylesheets each lazily loaded file under src/pages/ needs, its own and those of every
 * chunk it imports, for frame/files.ts: Vite's own list, inside its preload call, can't be read by the app. */
function pageStyles(): Plugin {
  return {
    name: "proof-page-styles",
    apply: "build",
    generateBundle: {
      order: "post",                                     // after Vite has settled which stylesheet belongs to which chunk
      handler(_options, bundle) {
        const needs = (file: string, seen: Set<string>): string[] => {
          const chunk = bundle[file];
          if (chunk?.type !== "chunk" || seen.has(file)) return [];
          seen.add(file);
          return [...(chunk.viteMetadata?.importedCss ?? []), ...chunk.imports.flatMap((other) => needs(other, seen))];
        };
        const pages: Record<string, string[]> = {};
        for (const chunk of Object.values(bundle)) {
          if (chunk.type !== "chunk" || !chunk.isDynamicEntry || chunk.facadeModuleId === null) continue;
          const id = relative(join(UI, "src"), chunk.facadeModuleId).split(sep).join("/");
          if (id.startsWith("pages/")) pages[id] = [...new Set(needs(chunk.fileName, new Set()))].sort();
        }
        const hosts = Object.values(bundle).filter((chunk) => chunk.type === "chunk" && chunk.code.includes(STYLES));
        if (hosts.length === 0) this.error(`no script reads ${STYLES}`);
        for (const chunk of hosts) if (chunk.type === "chunk") chunk.code = chunk.code.replaceAll(STYLES, () => JSON.stringify(pages));
      },
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), buildJson(), pageStyles()],
  define: { __PROOF_BUILD__: JSON.stringify(BUILD) },
  build: {
    target: ["safari16.4", "chrome111"],
    rolldownOptions: {
      output: {
        assetFileNames: (asset) => (asset.names.some((name) => name.endsWith(".mjs")) ? "assets/[name]-[hash].js"
          : "assets/[name]-[hash][extname]"),
        chunkFileNames: (chunk) => {
          const id = chunk.facadeModuleId ?? "";
          const page = /\/src\/pages\/([^/]+)\/index\.tsx$/.exec(id);
          if (page) return `assets/page-${page[1]}-[hash].js`;
          const fixture = /\/sample\/([^/]+)\.json$/.exec(id);
          return fixture ? `assets/sample-${fixture[1]!.replace(/[^\w.-]/g, "_")}-[hash].js` : "assets/[name]-[hash].js";
        },
      },
    },
  },
});
