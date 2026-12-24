"""
The interface built once a run for the tests that need it (docs/architecture.md §6, Proof, the new interface; issue 330).

A session fixture gives those tests a built ui/ in a folder of its own, under the system's temporary folder, named by
the build id, which ui/scripts/build_id.py computes as ui/vite.config.ts does (issue 405): the first 12 hex digits of
the SHA-256 over ui/index.html, ui/package-lock.json and every file under ui/src/ and ui/public/ (issue 486), in path
order, each as its path from ui/, a NUL, its bytes and a NUL. A file lock lets one test process build while the others wait, and a later run of the same
sources finds the folder and builds nothing. A build found and reused has its folder's time touched, and after a new
build is renamed into place every other build folder untouched for a day is removed, all under the lock, so old builds
leave the temporary folder (issue 358).

ui/node_modules is installed from npm's cache only (`npm ci --offline`), so no test touches the network, and only when
it wasn't installed from the current ui/package-lock.json: a stamp file inside it holds the lock's SHA-256. With no
`node` on the machine, as on the Mac, the tests that need the build skip. They are marked slow, so the default run
never builds.

The browsers of tests/ui/harness.py stay open from one module of this folder to the next while the next test uses them,
and are stopped before any other test (`pytest_runtest_teardown`, issue 1598).

A test that uses tests/ui/harness.py's `browsers` fixture is marked `browser` (issue 884): the test map runs it with
coverage paused and selects it by rule, a change under ui/, static/ or extension/, to src/jobagent/api.py or
src/jobagent/contract.py, to a file it opened, or to its own test file (tests/coverage_map.py; docs/build-guide.md,
Test selection).
"""

import fcntl
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "ui"
_spec = importlib.util.spec_from_file_location("ui_build_id", UI / "scripts" / "build_id.py")
_ids = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ids)
source_files, build_id = _ids.source_files, _ids.build_id   # the one Python definition of the id (issue 405)
STAMP = ".jobagent-lock-sha256"                          # in ui/node_modules: the lock it was installed from
PREFIX = "jobagent-ui-"                                  # each build's folder under the temporary folder: PREFIX + id
LOCK = "jobagent-ui-build.lock"                         # the file lock every test process takes before installing
NOT_CACHED = ("The interface's packages aren't in npm's cache here: run `npm --prefix ui ci` once, "
              "then the suite again.")
NO_NODE = "no node on this machine: the interface's tests run where Node builds it, the server"
STALE = 24 * 3600                                        # a build folder untouched this long goes after a new build
BROWSER_FIXTURE = "browsers"                             # tests/ui/harness.py's: a test using it is marked `browser`


def lock_digest(ui: Path = UI) -> str:
    return hashlib.sha256((ui / "package-lock.json").read_bytes()).hexdigest()


def installed(ui: Path = UI) -> bool:
    """ui/node_modules was installed from the current package-lock.json."""
    try:
        return (ui / "node_modules" / STAMP).read_text(encoding="utf-8").strip() == lock_digest(ui)
    except OSError:
        return False


def run_npm(npm: str, ui: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([npm, "--prefix", str(ui), *args], cwd=ui, capture_output=True, text=True, timeout=300)


def install(npm: str, ui: Path) -> None:
    """`npm ci --offline` from npm's cache, and the stamp written once it succeeded."""
    done = run_npm(npm, ui, "ci", "--offline")
    if done.returncode != 0:
        said = done.stdout + done.stderr
        if "ENOTCACHED" in said:
            pytest.fail(NOT_CACHED, pytrace=False)
        pytest.fail(f"npm ci failed in {ui}:\n{said[-2000:]}", pytrace=False)
    (ui / "node_modules" / STAMP).write_text(lock_digest(ui) + "\n", encoding="utf-8")


def build(npm: str, ui: Path = UI, out_root: Path | None = None) -> Path:
    """The folder holding the build of ui/'s current sources, built here unless an earlier process or run built it.
    One process at a time holds the lock; the build goes to a folder of its own and is renamed into place whole."""
    out_root = Path(out_root or tempfile.gettempdir())
    with open(out_root / LOCK, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        if not installed(ui):
            install(npm, ui)
        ident = build_id(ui)
        out = out_root / f"{PREFIX}{ident}"
        if (out / "index.html").is_file() and (out / "build.json").is_file():
            os.utime(out)                                # reused: touched, so the sweep below keeps it
            return out
        partial = out_root / f".{PREFIX}{ident}.{os.getpid()}"
        shutil.rmtree(partial, ignore_errors=True)
        done = run_npm(npm, ui, "run", "build", "--", "--outDir", str(partial), "--emptyOutDir")
        if done.returncode != 0:
            shutil.rmtree(partial, ignore_errors=True)
            pytest.fail(f"the interface's build failed:\n{(done.stdout + done.stderr)[-3000:]}", pytrace=False)
        written = json.loads((partial / "build.json").read_text(encoding="utf-8")).get("build")
        if written != ident:
            shutil.rmtree(partial, ignore_errors=True)
            pytest.fail(f"vite.config.ts wrote build {written!r}, the fixture computed {ident!r}: they must "
                        "compute the id the same way", pytrace=False)
        shutil.rmtree(out, ignore_errors=True)
        partial.rename(out)
        sweep(out_root, out)
        return out


def sweep(out_root: Path, keep: Path, now: float | None = None) -> list[Path]:
    """Remove every build folder under `out_root` but `keep` that is untouched for STALE seconds; the ones removed.
    Called under the build lock, so no other process is reading or renaming one (issue 358)."""
    now = time.time() if now is None else now
    gone = []
    for folder in out_root.glob(f"{PREFIX}*"):
        if folder == keep or folder.is_symlink() or not folder.is_dir():
            continue
        try:
            if now - folder.stat().st_mtime > STALE:
                shutil.rmtree(folder)
                gone.append(folder)
        except OSError:
            continue
    return gone


def prepare(ui: Path = UI, out_root: Path | None = None, which=shutil.which) -> Path:
    """The build for the tests, skipping where there is no node to make it."""
    if which("node") is None:
        pytest.skip(NO_NODE)
    npm = which("npm")
    if npm is None:
        pytest.skip("no npm on this machine, though node is here")
    return build(npm, ui, out_root)


@pytest.fixture(scope="session")
def ui_dist() -> Path:
    """A built ui/, the same folder for every test process of the run."""
    return prepare()


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: opens the interface in a browser through tests/ui/harness.py's "
                                       "browsers; the test map runs it untraced and selects it by rule (issue 884)")


def uses_browsers(item) -> bool:
    """A test of tests/ui that uses `browsers`: the ones whose teardown reaches the hook below."""
    return (item is not None and Path(item.path).is_relative_to(ROOT / "tests" / "ui")
            and BROWSER_FIXTURE in getattr(item, "fixturenames", ()))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """The browsers kept only for a next test of this folder that uses them. pytest, and an xdist worker, name the next
    test before this one's teardown; after the last there is none, so nothing is left running."""
    from tests.ui.harness import KEPT
    KEPT.keep = uses_browsers(nextitem)
    try:
        return (yield)
    finally:
        if not uses_browsers(nextitem):
            KEPT.stop()                                  # also when a kept one's next test skipped before asking for it


def pytest_collection_modifyitems(config, items):
    """Every test that uses `browsers` marked `browser`, wherever it is (issue 884)."""
    for item in items:
        if BROWSER_FIXTURE in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.browser)
