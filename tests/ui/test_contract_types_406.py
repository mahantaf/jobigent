"""
Issue 406: the new interface's side of the contract. Tests docs/architecture.md §6 (Proof, the new interface: The
contract): `fetch` only in ui/src/api/client.ts, asking only for paths under /api/; every query's path a route of
schema.ts, or of planned.ts where it is marked planned (issue 460); and, slow since they need `node`, the drift test, which makes schema.ts again into a temporary folder and
compares it with the checked-in file, and the Vitest run, once, offline, naming each failing Vitest test.
"""

import json
import re
import subprocess
import sys

import pytest

from tests.ui.conftest import UI

SRC = UI / "src"
CLIENT = SRC / "api" / "client.ts"
SCHEMA = SRC / "api" / "schema.ts"
QUERIES = SRC / "api" / "queries.ts"
PLANNED = SRC / "api" / "planned.ts"
SCRIPT = UI / "scripts" / "schema.py"


TOKENS = re.compile(r"""/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S)


def code(text: str) -> str:
    """A TypeScript source with its comments and string contents blanked, in one pass, so a word in either never
    counts as code."""
    return TOKENS.sub(lambda m: '""' if m.group(0)[0] in "\"'`" else " ", text)


def from_ui(name: str) -> str:
    """A Vitest file's name from ui/."""
    return name.split("/ui/", 1)[-1]


def test_fetch_is_called_only_in_the_client():
    callers = sorted(p.relative_to(UI).as_posix() for p in SRC.rglob("*.ts*")
                     if re.search(r"\bfetch\s*\(", code(p.read_text(encoding="utf-8"))))
    assert callers == ["src/api/client.ts"], f"files under ui/src/ that call fetch: {callers}"
    assert len(re.findall(r"\bfetch\s*\(", code(CLIENT.read_text(encoding="utf-8")))) == 1, "the client calls fetch once"


def test_the_client_asks_only_for_its_own_origins_api():
    text = CLIENT.read_text(encoding="utf-8")
    assert 'const ROOT = "/api/";' in text and "fetch(url, init)" in text
    assert "const url = address(" in text and "if (!filled.startsWith(ROOT)" in text   # the one address, checked
    assert "http" not in text, "the client names no other origin"


def queries() -> dict[str, tuple[str, int | None]]:
    """queries.ts's table: each entry's name, its path and the issue it is planned on (None when served), read from
    the `QUERIES` block, one entry a line opening `  <name>: {` (issue 460)."""
    text = QUERIES.read_text(encoding="utf-8")
    block = text[text.index("export const QUERIES = {"):text.index("} as const satisfies")]
    entries = re.split(r"^  (\w+): \{", block, flags=re.M)[1:]
    found = {}
    for name, body in zip(entries[::2], entries[1::2]):
        (path,) = re.findall(r'path: "([^"]+)"', body)
        planned = re.findall(r"planned: (\d+)", body)
        found[name] = (path, int(planned[0]) if planned else None)
    return found


def test_every_query_is_a_route_in_the_schema_under_api():
    """Every query not marked planned is a route of schema.ts and every planned one an entry of planned.ts, under
    the issue that serves it; the count is the table's own (issue 460)."""
    routes = set(re.findall(r'^  "(/[^"]*)": \{$', SCHEMA.read_text(encoding="utf-8"), re.M))
    text = PLANNED.read_text(encoding="utf-8")
    block = text[text.index("export const PLANNED"):]
    planned = {path: int(issue) for path, issue in re.findall(r'"(/api/[^"]*)": \{ get: (\d+)', block[:block.index("};")])}
    table = queries()
    paths = re.findall(r'path: "([^"]+)"', QUERIES.read_text(encoding="utf-8"))
    assert len(paths) == len(table) >= 8 and all(p.startswith("/api/") for p, _ in table.values()), table
    served = {p for p, issue in table.values() if issue is None}
    assert served <= routes, f"queries whose path is no route in schema.ts: {sorted(served - routes)}"
    wrong = {name: (p, issue) for name, (p, issue) in table.items() if issue is not None and planned.get(p) != issue}
    assert not wrong, f"queries marked planned whose route and issue aren't in planned.ts: {wrong}"


def test_the_interface_has_a_test_script_and_its_three_new_packages():
    package = json.loads((UI / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["test"] == "vitest run"
    assert {"openapi-typescript", "vitest", "jsdom"} <= set(package["devDependencies"])


@pytest.mark.slow
def test_the_checked_in_types_are_what_the_script_makes(ui_dist, tmp_path):
    """The drift test: ui/scripts/schema.py run again into a temporary folder gives the checked-in schema.ts."""
    out = tmp_path / "schema.ts"
    done = subprocess.run([sys.executable, str(SCRIPT), "--out", str(out)], capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr
    assert out.read_text(encoding="utf-8") == SCHEMA.read_text(encoding="utf-8"), (
        "ui/src/api/schema.ts differs from what the API's schema makes now: run `python ui/scripts/schema.py` "
        "and check the file in")


@pytest.mark.slow
@pytest.mark.nightly
def test_the_vitest_tests_pass(ui_dist, tmp_path):
    """Vitest, once, offline (ui/node_modules is the fixture's, from npm's cache): each failing test named. In
    the vmForks pool a worker makes jsdom's code once and each file still gets a window and modules of its own; making it
    again for each of the 71 files took over half the run (issue 1598)."""
    report = tmp_path / "vitest.json"
    done = subprocess.run(["npm", "--prefix", str(UI), "run", "test", "--", "--pool=vmForks", "--reporter=json",
                           f"--outputFile={report}"],
                          cwd=UI, capture_output=True, text=True, timeout=300)
    assert report.is_file(), f"Vitest wrote no report:\n{(done.stdout + done.stderr)[-3000:]}"
    results = json.loads(report.read_text(encoding="utf-8"))
    failed = [f"{from_ui(f['name'])}: {t['fullName']}: {' '.join(t.get('failureMessages') or [])[:400]}"
              for f in results["testResults"] for t in f["assertionResults"] if t["status"] != "passed"
              and t["status"] not in ("skipped", "pending", "todo")]
    assert not failed, "Vitest tests that failed:\n" + "\n".join(failed)
    assert done.returncode == 0, f"Vitest failed with no failing test named:\n{(done.stdout + done.stderr)[-3000:]}"
    assert results["numTotalTests"] >= 18, results["numTotalTests"]
