"""
Issue 460: routes not served yet, typed (docs/architecture.md §6, Proof, the new interface: Routes not served yet).
The interface's own `tsc` checks scratch files against ui/src/api/: with planned.ts as it is, every route is typed
from schema.ts, GET /api/tonight and GET /api/estimates among them since issue 487 connected them, and Postings' four
since issue 1611; with a copy of ui/src/api/ whose
planned.ts holds an entry, a path in both schema.ts and planned.ts is typed from planned.ts and a planned one from
planned.ts; and a path in neither fails the build. Slow: it needs node and the interface's packages, which the build
fixture installs.
"""

import json
import re
import shutil
import subprocess

import pytest

from tests.ui.conftest import UI

pytestmark = pytest.mark.slow

SRC = UI / "src" / "api"
EQUAL = "type Equal<A, B> = (<T>() => T extends A ? 1 : 2) extends (<T>() => T extends B ? 1 : 2) ? true : false;\n"


def head(api: str) -> str:
    return (f'/// <reference path="{(UI / "node_modules" / "vite" / "client.d.ts").as_posix()}" />\n'
            f'import {{ get, type Reply }} from "{api}/client";\n'
            f'import type {{ components }} from "{api}/schema";\n' + EQUAL)


SERVED = '''
export const tonight: Equal<Reply<"/api/tonight">, components["schemas"]["Tonight"]> = true;
export const estimates: Equal<Reply<"/api/estimates">, components["schemas"]["Estimates"]> = true;
export const served: Equal<Reply<"/api/alarms">, components["schemas"]["Alarms"]> = true;
export const postings: Equal<Reply<"/api/postings">, components["schemas"]["Postings"]> = true;
export const posting: Equal<Reply<"/api/postings/{posting_id}">, components["schemas"]["PostingDetail"]> = true;
export const cost: Equal<Reply<"/api/postings/{posting_id}/cost">, components["schemas"]["ApplicationCost"]> = true;
export const rules: Equal<Reply<"/api/gate-1">, components["schemas"]["Gate1"]> = true;
export async function read() {
  const estimates = await get("/api/estimates");
  const low: number | null = estimates.tailor_resume.low;
  const tonight = await get("/api/tonight");
  return [low, tonight.ready.length, tonight.needs[0]?.next.said];
}
'''
# A planned.ts with two entries: a field added to a served route, and a route the API doesn't serve.
ENTRIES = '''type Later = components["schemas"]["Estimates"] & { later: number };
export interface Planned {
  "/api/estimates": { get: Route<910, Later> };
  "/api/later": { get: Route<900, { n: number }> };
}'''
PLANNED_TYPED = '''
import type { Planned } from "./planned";
export const both: Equal<Reply<"/api/estimates">, Planned["/api/estimates"]["get"]["reply"]> = true;
export const notTheSchemas: Equal<Reply<"/api/estimates">, components["schemas"]["Estimates"]> = false;
export const planned: Equal<Reply<"/api/later">, { n: number }> = true;
export const served: Equal<Reply<"/api/alarms">, components["schemas"]["Alarms"]> = true;
export async function read() {
  return [(await get("/api/estimates")).later, (await get("/api/later")).n];
}
'''
NEITHER = '''
export const nowhere = get("/api/nowhere");
export const sure: Equal<Reply<"/api/alarms">, number> = true;
'''


def with_entries(folder):
    """A copy of ui/src/api/'s client, schema and planned files, its planned.ts holding ENTRIES."""
    for name in ("client.ts", "schema.ts"):
        shutil.copyfile(SRC / name, folder / name)
    text = (SRC / "planned.ts").read_text(encoding="utf-8")
    # Its two lists, whatever they hold, become ENTRIES alone.
    text, typed = re.subn(r"export interface Planned \{(?:\}|\n.*?\n\})", lambda _: ENTRIES, text, count=1, flags=re.S)
    text, listed = re.subn(r"never \} \} = \{(?:\};|\n.*?\n\};)",
                          lambda _: 'never } } = {\n  "/api/estimates": { get: 910 },\n  "/api/later": { get: 900 },\n};',
                          text, count=1, flags=re.S)
    assert typed == listed == 1, "planned.ts no longer has its two lists"
    if 'import type { components } from "./schema";' not in text:
        text = 'import type { components } from "./schema";\n' + text
    (folder / "planned.ts").write_text(text, encoding="utf-8")
    return folder


def tsc(folder, source: str) -> subprocess.CompletedProcess:
    (folder / "check.ts").write_text(source, encoding="utf-8")
    options = json.loads((UI / "tsconfig.json").read_text(encoding="utf-8"))["compilerOptions"]
    options = {**options, "types": [], "noUnusedLocals": False}
    (folder / "tsconfig.json").write_text(json.dumps({"compilerOptions": options, "files": ["check.ts"]}), encoding="utf-8")
    return subprocess.run([str(UI / "node_modules" / ".bin" / "tsc"), "-p", str(folder / "tsconfig.json")],
                          capture_output=True, text=True, timeout=180)


def test_every_route_is_typed_from_the_schema_with_nothing_planned(ui_dist, tmp_path):
    done = tsc(tmp_path, head(SRC.as_posix()) + SERVED)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_path_in_both_files_is_typed_from_planned_ts(ui_dist, tmp_path):
    done = tsc(with_entries(tmp_path), head(".") + PLANNED_TYPED)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_path_in_neither_file_fails_the_build(ui_dist, tmp_path):
    done = tsc(tmp_path, head(SRC.as_posix()) + NEITHER)
    said = done.stdout + done.stderr
    assert done.returncode != 0 and '"/api/nowhere"' in said, said
    assert said.count("check.ts(") == 2, said                    # the two lines, and nothing under ui/src/
