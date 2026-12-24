"""
The test map and the selection it serves (issue 680; docs/build-guide.md, Test selection; docs/server.md, Runner).

Two pytest options, added and registered by tests/conftest.py:

`--map PATH` records, for each test, what it touched, and writes the map to PATH once the session is over, naming the
commit it was made at. It needs coverage's per-test contexts from pytest-cov (`--cov=<dir>` for each measured folder,
`--cov-context=test`, `--cov-report=`), and works across xdist's workers: each worker sends its own records to the
controller, which writes the one map. It records and never changes a test's result: a fault in it is caught, and at
worst no map is written. It writes the map whatever tests failed, since it records which code each test runs and not
whether the test passed; the runner keeps a map whose run had no error (issue 797; docs/server.md, Runner).

  ran      the repository's Python files a test ran a line of (coverage), and those a subprocess it started runs
           (`python <file>`, `python -m <module>`)
  opened   every other repository file it opened (a sys.addaudithook on `open`): prompts, config/, fixtures, docs/, ui/
  listed   the repository folders it listed (`os.listdir`, `os.scandir`), so a file added there or removed is known
  under    the repository folders a subprocess it started ran in or was handed, ui/ for npm's build, say
  readers  for each file opened, the Python files outside tests/ whose code opened it: a module that reads a file once
           and keeps it, or reads it as it is imported, still names it; the selector runs the tests of the functions
           that name the file, or every test that runs that module where none does (issue 1051)
  reading  for each file opened, each Python file under src/, tools/ or scripts/ on the stack as it was opened, from
           the one that opened it out to the test's own code, with the scopes it was in (issue 1218): the selector
           runs nothing more for a file only read afresh, since every test that needs it opened it; one read as a
           module is imported, in a cached function, or kept in a module's name, it follows as above
  functions  for each Python file under src/, tools/ or scripts/, each of its scopes a test ran a line of (issue 884):
           each line coverage counted is given to the innermost def or class whose body holds it in the file as it
           stands at the map's commit, by its qualified name (`Class.method`), or to `<module>` outside every body
           (tools/code_scopes.py, `table`), so tools/select_tests.py can select by function
  browser  the tests that use tests/ui/harness.py's `browsers`, which tests/ui/conftest.py marks `browser` (issue 884):
           each runs with coverage paused from its setup to the end of its teardown, so it has no `ran` and no
           `functions`, and whatever a fixture or its module's import ran is left off it too; what it opened, listed
           and started is kept. A session, package, module or class fixture set up under one is traced while it is
           set up, since traced tests may share it. The selector runs them by rule.

A test owns what its setup, call and teardown touched, what the session, package, module and class fixtures it uses
touched while they were set up (each set up once, under the first test that needed it), and what its test module
touched as it was imported. A path is the file's, relative to the repository and with `/`; nothing under .git, .venv,
node_modules, __pycache__ or out/ is kept.

Each xdist worker keeps its coverage data apart (issue 690): pytest-cov, as each worker starts, erases every data file
matching `<data file>.*` (it reads the run's `-n` there and starts as the controller would), so a worker that started
late deleted the data of one already collecting, and its tests fell out of the map. The controller hands each worker
its own base, `<data file>-map-<worker>`, which that glob never matches; the worker's coverage writes its parallel-mode
file there (`<base>.<host>.pid<pid>.X<random>x`, then the hash coverage renames it to); and when the worker is down,
its data saved and closed, the controller moves its files under `<data file>.<worker>.` for pytest-cov's combine,
which runs only once every worker is down.

With `--map`, coverage's own modules get sqlite3 with the `connect` the run started with (`shield_coverage_sqlite`,
issue 771): coverage opens its data file at each context switch, a test's teardown included, so a test that patches
sqlite3.connect would otherwise break coverage, and through it every later test on that worker.

`--map` first checks that this checkout's environment holds every package in pyproject.toml's `dev` extra, and stops
with one line naming what is missing and the install command (`missing_extras`). Where pytest-cov itself is missing, its
`--cov`, `--cov-context` and `--cov-report` are accepted here so that the line, not an unrecognized argument, is what
pytest says.

`--select-from FILE` runs only what tools/select_tests.py chose: FILE is its JSON, {"files": [...], "tests": [...],
"known": [...]}, and a collected test runs when its file is among `files`, its node id among `tests`, or its node id
isn't among `known`, the map's tests, so a test the map has never seen always runs. Every other test is deselected.

`--map-from PATH`, with `--map` and `--select-from`, updates a map rather than making one (issue 848; docs/server.md,
Runner): PATH is the map the selection was made from, and the map written is that map brought to this commit, the tests
this run ran re-mapped, the tests of a file run whole or a node id chosen that didn't run dropped, a test in a file that
is gone dropped, and every other test's entries kept as they were (`update`). A full map names its own time as `full`;
an update keeps the one it was given, so the runner knows when the last full map was made. Version 2 (issue 884) adds
`functions` and `browser`; the selector reads no map of another version, so the first run after the change makes a
full map.

Each phase of a map or update run is timed (issue 883): `phases` in the map written, and a line pytest prints, give the
seconds for collection, the tests, combining the workers' coverage (pytest-cov's combine and reading its data), and
building and writing the map; `slowest` names the run's five slowest tests with their seconds. The runner's comment
after a map run names them (docs/server.md, Runner). Neither changes the map's version: the selector reads neither.

Every run, selected, full or mapped, keeps each test's time (`Timer`, issue 883): every process that runs tests (each
xdist worker, or the one process with -n 0) merges its tests' setup, call and teardown seconds into the times file,
`~/.cache/jobagent/test-times.json` (`--times PATH` for another), under a lock, so two workers, or two runs, each add
theirs and lose none. Each test keeps its last seconds and when they were taken, and whether it is marked `slow`, and
`nightly` (issue 1227). The
file is apart from the map, so the map's version doesn't change; tools/test_times.py reads it, and tools/select_tests.py
--json adds the seconds a selection is expected to take. With no `--times`, only a run of this repository's own suite
keeps times: a scratch tree that loads this plugin, as its own tests do, writes none.
"""

from __future__ import annotations

import glob
import importlib.metadata
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pytest

MAP_VERSION = 2                            # 2: functions and browser (issue 884)
KINDS = ("ran", "opened", "listed", "under")
MEASURED = ("src/", "tools/", "scripts/")  # the Python files the map keeps by function (tools/select_tests.py's)
BROWSER = "browser"                        # the mark tests/ui/conftest.py gives a test that uses `browsers`
SKIPPED = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "out"}
EVENTS = {"open", "os.listdir", "os.scandir", "subprocess.Popen"}
PYTHONS = ("python", "python3")
HERE = os.path.abspath(__file__)
WORKER_DATA = "test_map_coverage_file"     # workerinput's key: the worker's own coverage data base
INSTALL = '.venv/bin/pip install -e ".[dev]" -c constraints.txt'   # at the pinned versions (issue 1038)
TIMES = Path.home() / ".cache" / "jobagent" / "test-times.json"    # each test's last seconds (issue 883)
TIMES_VERSION = 1
PHASES = ("setup", "call", "teardown")
SLOWEST = 5                                # the slowest tests a map run names (issue 883)


def missing_extras(root: Path) -> list[str]:
    """The packages pyproject.toml's `dev` extra names that this Python's environment doesn't hold, in its order."""
    import tomllib
    try:
        with open(Path(root) / "pyproject.toml", "rb") as f:
            names = tomllib.load(f).get("project", {}).get("optional-dependencies", {}).get("dev", [])
    except FileNotFoundError:
        return []
    missing = []
    for spec in names:
        name = re.split(r"[\s<>=!~;\[(]", spec.strip(), maxsplit=1)[0]
        try:
            importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            missing.append(name)
    return missing


def missing_line(missing: list[str]) -> str:
    return (f"the test map needs {', '.join(missing)}, which pyproject.toml's dev extra names and this .venv lacks: "
            f"install {'it' if len(missing) == 1 else 'them'} with {INSTALL}")


def worker_base(base: str, worker: str) -> str:
    """A worker's own coverage data base, beside the run's data file and outside the `<data file>.*` glob."""
    return f"{base}-map-{worker}"


def hand_over(base: str, worker: str) -> list[str]:
    """A worker that is down: its data files moved under `<base>.<worker>.`, where pytest-cov's combine reads them."""
    own = worker_base(base, worker)
    moved = []
    for path in sorted(glob.glob(glob.escape(own) + ".*")):
        to = f"{base}.{worker}.{path[len(own) + 1:]}"
        os.replace(path, to)
        moved.append(to)
    return moved


def nodes_file(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


_SCOPES = None


def code_scopes():
    """tools/code_scopes.py, the one reading of a file's functions the selector also uses, loaded by its path."""
    global _SCOPES
    if _SCOPES is None:
        spec = importlib.util.spec_from_file_location("code_scopes", Path(HERE).parents[1] / "tools" / "code_scopes.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SCOPES = module
    return _SCOPES


def is_browser(item) -> bool:
    try:
        return item.get_closest_marker(BROWSER) is not None
    except Exception:
        return False


def pause(cov):
    """This thread's coverage tracer stopped, pytest-cov's context switches still working; the tracer, to `resume`, or
    None when there was none to stop. Coverage has no public pause: `Coverage.stop` would make pytest-cov's next
    context switch raise, and its collector's pause and resume would hand this thread whichever thread's tracer came
    last, with that thread's frames. A tracer's `stop` and `start` act on the thread that calls them."""
    collector = getattr(cov, "_collector", None)
    if cov is None or collector is None or not getattr(cov, "_started", False):
        return None
    current = sys.gettrace()
    for tracer in getattr(collector, "tracers", ()):
        if current is not None and (tracer is current or getattr(current, "__self__", None) is tracer):
            tracer.stop()
            sys.settrace(None)
            return tracer
    return None


def resume(tracer) -> None:
    if tracer is not None:
        tracer.start()


class Scopes:
    """Each measured Python file's scopes as bit masks of its lines, read once from the file as it stands, and the
    scopes a set of lines (coverage's numbits) falls in, kept by the bits seen, since most contexts run the same lines
    of a file."""

    def __init__(self, root: str):
        self.root = root
        self.masks: dict[str, list[tuple[str, int]] | None] = {}
        self.seen: dict[tuple[str, bytes], frozenset] = {}

    def of(self, rel: str) -> list[tuple[str, int]] | None:
        if rel not in self.masks:
            masks = None
            if rel.endswith(".py") and rel.startswith(MEASURED):
                try:
                    lines = code_scopes().table(Path(self.root, rel).read_text(encoding="utf-8"))
                    by_name: dict[str, int] = defaultdict(int)
                    for n, name in enumerate(lines):
                        if n:
                            by_name[name] |= 1 << n
                    masks = sorted(by_name.items())
                except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
                    masks = None
            self.masks[rel] = masks
        return self.masks[rel]

    def names(self, rel: str, numbits: bytes) -> frozenset:
        key = (rel, bytes(numbits))
        found = self.seen.get(key)
        if found is None:
            masks = self.of(rel)
            bits = int.from_bytes(numbits, "little")
            found = frozenset(name for name, mask in masks if bits & mask) if masks and bits else frozenset()
            self.seen[key] = found
        return found


class Recorder:
    """One process's records, by owner: a test's node id, `fixture:<baseid>::<name>` or `module:<test file>`."""

    def __init__(self, root: Path, config):
        self.root = os.path.abspath(root)
        self.config = config
        self.owner: str | None = None
        self.phase = "setup"
        self.context = ""
        self.records: dict[str, dict[str, set]] = defaultdict(lambda: {k: set() for k in KINDS})
        self.readers: dict[str, set] = defaultdict(set)
        self.reading: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))   # issue 1218
        self.tables: dict[str, list | None] = {}
        self.uses: dict[str, list[str]] = {}       # node id -> the fixture keys above function scope it uses
        self.browser: set[str] = set()             # the browser tests, run untraced (issue 884)
        self.paused = None                         # the tracer paused for the browser test running now
        self.busy = False
        sys.addaudithook(self.audit)               # never removed; it records only while `owner` is set

    # ---------------------------------------------------------------- paths
    def rel(self, path, cwd: str | None = None) -> str | None:
        """`path` relative to the repository, or None when it is outside it or in a folder never kept."""
        if isinstance(path, int) or path is None:
            return None
        path = os.fsdecode(os.fspath(path))
        if not path:
            return None
        full = os.path.normpath(os.path.join(cwd or os.getcwd(), path))
        if full == self.root:
            return "."
        if not full.startswith(self.root + os.sep):
            return None
        rel = full[len(self.root) + 1:]
        if SKIPPED.intersection(rel.split(os.sep)):
            return None
        return rel.replace(os.sep, "/")

    def reader(self) -> str | None:
        """The innermost Python file outside tests/ on the stack, past this one: the code that opened the file."""
        frame = sys._getframe(2)
        while frame is not None:
            name = frame.f_code.co_filename
            if name != HERE:
                rel = self.rel(name)
                if rel and rel != "." and rel.endswith(".py") and not rel.startswith("tests/"):
                    return rel
            frame = frame.f_back
        return None

    def stack(self) -> list[tuple[str, str]]:
        """(file, scope) for each frame of a Python file under src/, tools/ or scripts/ on the stack, past this one,
        from the innermost out to the first frame under tests/ (issue 1218): the code that opened a file and the code
        that called it. The scope is the map's name for the line the frame is at (tools/code_scopes.py, `table`)."""
        found = []
        frame = sys._getframe(2)
        while frame is not None:
            name = frame.f_code.co_filename
            if name != HERE:
                rel = self.rel(name)
                if rel and rel.startswith("tests/"):
                    break
                if rel and rel.endswith(".py") and rel.startswith(MEASURED):
                    if rel not in self.tables:
                        try:
                            self.tables[rel] = code_scopes().table(Path(self.root, rel).read_text(encoding="utf-8"))
                        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
                            self.tables[rel] = None
                    table = self.tables[rel]
                    if table is not None and 0 < frame.f_lineno < len(table):
                        found.append((rel, table[frame.f_lineno]))
            frame = frame.f_back
        return found

    # ---------------------------------------------------------------- the audit hook
    def audit(self, event, args):
        if event not in EVENTS or self.owner is None or self.busy:
            return
        self.busy = True
        try:
            record = self.records[self.owner]
            if event == "open":
                rel = self.rel(args[0])
                if rel and rel != ".":
                    record["opened"].add(rel)
                    if not rel.endswith(".py"):
                        who = self.reader()
                        if who:
                            self.readers[rel].add(who)
                        for code, scope in self.stack():
                            self.reading[rel][code].add(scope)
            elif event in ("os.listdir", "os.scandir"):
                rel = self.rel(args[0] if args and args[0] is not None else ".")
                if rel:
                    record["listed"].add(rel)
            else:
                self.popen(record, *args[:3])
        except Exception:
            pass                                   # a record lost, never a test's result changed
        finally:
            self.busy = False

    def popen(self, record, executable, args, cwd):
        cwd = os.fsdecode(os.fspath(cwd)) if cwd is not None else None
        if isinstance(args, (str, bytes, os.PathLike)):
            args = [args]
        args = [os.fsdecode(os.fspath(a)) if isinstance(a, (str, bytes, os.PathLike)) else "" for a in args]
        here = self.rel(cwd) if cwd else None
        if here and here != ".":
            record["under"].add(here)
        python = bool(args) and os.path.basename(args[0]).startswith(PYTHONS)
        for i, arg in enumerate(args[1:], 1):
            if python and args[i - 1] == "-m":
                for rel in self.module_files(arg):
                    record["ran"].add(rel)
                continue
            if not arg or arg.startswith("-"):
                continue
            rel = self.rel(arg, cwd)
            if not rel or rel == ".":
                continue
            full = os.path.join(self.root, rel)
            if os.path.isdir(full):
                record["under"].add(rel)
            elif os.path.isfile(full):
                record["ran" if rel.endswith(".py") else "opened"].add(rel)

    def module_files(self, module: str) -> list[str]:
        """`-m a.b`: the file it runs, src/a/b.py or src/a/b/__main__.py, when the repository holds it."""
        base = os.path.join(self.root, "src", *module.split("."))
        found = [p for p in (base + ".py", os.path.join(base, "__main__.py")) if os.path.isfile(p)]
        return [self.rel(p) for p in found]

    # ---------------------------------------------------------------- coverage's context
    def coverage(self):
        plugin = self.config.pluginmanager.getplugin("_cov")
        controller = getattr(plugin, "cov_controller", None)
        if controller is None or not getattr(controller, "started", False):
            return None
        return controller.cov

    def switch(self, context: str):
        self.context = context
        cov = self.coverage()
        if cov is not None:
            cov.switch_context(context)

    # ---------------------------------------------------------------- hooks: who owns what is touched
    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(self, collector):
        if not isinstance(collector, pytest.Module):
            return (yield)
        before, context = self.owner, self.context
        try:
            self.owner = f"module:{collector.nodeid}"
            self.switch(self.owner)
        except Exception:
            pass
        try:
            return (yield)
        finally:
            try:
                self.owner = before
                self.switch(context)
            except Exception:
                pass

    def _runtest(self, item, phase):
        self.owner, self.phase = item.nodeid, phase

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_setup(self, item):
        try:
            if is_browser(item):
                self.browser.add(item.nodeid)
                self.paused = pause(self.coverage())
        except Exception:
            pass
        try:
            self._runtest(item, "setup")
            keys = set()
            for name in item.fixturenames:
                for fd in item._fixtureinfo.name2fixturedefs.get(name, ()):
                    if fd.scope != "function":
                        keys.add(f"fixture:{fd.baseid}::{fd.argname}")
            self.uses[item.nodeid] = sorted(keys)
        except Exception:
            self.uses.setdefault(item.nodeid, [])
        return (yield)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_call(self, item):
        self._runtest(item, "run")
        return (yield)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item, nextitem):
        self._runtest(item, "teardown")
        try:
            return (yield)
        finally:
            self.owner = None
            if self.paused is not None:
                tracer, self.paused = self.paused, None
                try:
                    resume(tracer)
                except Exception:
                    pass

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef, request):
        if fixturedef.scope == "function" or self.owner is None:
            return (yield)
        before, paused = self.owner, self.paused
        try:
            self.owner = f"fixture:{fixturedef.baseid}::{fixturedef.argname}"
            self.switch(self.owner)
            if paused is not None:
                resume(paused)                     # shared with traced tests: a browser test's fixture is traced
        except Exception:
            pass
        try:
            return (yield)
        finally:
            try:
                if paused is not None:
                    paused.stop()
                    sys.settrace(None)
                self.owner = before
                self.switch(f"{before}|{self.phase}" if not before.startswith(("fixture:", "module:")) else before)
            except Exception:
                pass

    # ---------------------------------------------------------------- what a process hands on
    def output(self) -> dict:
        return {"records": {owner: {k: sorted(v) for k, v in kinds.items() if v} for owner, kinds in self.records.items()},
                "readers": {path: sorted(who) for path, who in self.readers.items()},
                "reading": {path: {code: sorted(s) for code, s in by.items()} for path, by in self.reading.items()},
                "uses": self.uses, "browser": sorted(self.browser)}


class Mapper(Recorder):
    """The recorder in a process that writes the map: the controller under xdist, or the one process with -n 0."""

    def __init__(self, root, config, out: Path):
        super().__init__(root, config)
        self.out = Path(out)
        self.parts: list[dict] = []
        self.lost: list[str] = []
        self.base = self.data_base()
        self.clock = {"start": time.monotonic()}  # when each phase ended (issue 883)
        self.seconds: dict[str, float] = defaultdict(float)   # each test's seconds in this run, from its reports
        for stale in glob.glob(glob.escape(self.base) + "-map-*"):   # a stopped run's worker data, never combined
            try:
                os.unlink(stale)
            except OSError:
                pass

    def data_base(self) -> str:
        """The run's coverage data file, absolute, as pytest-cov's combine names it."""
        controller = getattr(self.config.pluginmanager.getplugin("_cov"), "cov_controller", None)
        if controller is None or controller.cov is None:
            raise pytest.UsageError("--map needs pytest-cov's --cov=<dir> and --cov-context=test")
        return os.path.join(controller.topdir, controller.cov.config.data_file)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        node.workerinput[WORKER_DATA] = worker_base(self.base, node.workerinput["workerid"])

    # ---------------------------------------------------------------- each phase's time (issue 883)
    def pytest_collection_finish(self, session):
        self.clock["collected"] = time.monotonic()

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self.clock["collected"] = time.monotonic()  # the last worker to finish collecting ends the phase

    def pytest_runtest_logreport(self, report):
        if report.when in PHASES:
            self.seconds[report.nodeid] += report.duration or 0.0

    def pytest_runtest_logfinish(self, nodeid, location):
        self.clock["tested"] = time.monotonic()

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtestloop(self, session):
        """Outside pytest-cov's own wrapper, which combines the workers' coverage as the loop ends."""
        try:
            return (yield)
        finally:
            self.clock["combined"] = time.monotonic()

    def phases(self, done: float) -> dict[str, float]:
        """The seconds of each phase: collection, the tests, combining coverage, the map; a phase not reached is 0."""
        c = self.clock
        collected = c.get("collected", c["start"])
        tested = max(c.get("tested", collected), c.get("down", collected), collected)
        combined = max(c.get("read", c.get("combined", tested)), tested)
        return {"collection": round(collected - c["start"], 1), "tests": round(tested - collected, 1),
                "combine": round(combined - tested, 1), "map": round(max(done - combined, 0.0), 1)}

    def slowest(self) -> list[list]:
        ranked = sorted(self.seconds.items(), key=lambda kv: (-kv[1], kv[0]))[:SLOWEST]
        return [[nodeid, round(secs, 2)] for nodeid, secs in ranked]

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_testnodedown(self, node, error):
        self.clock["down"] = time.monotonic()
        worker = getattr(node, "workerinput", {}).get("workerid")
        if worker:
            try:
                hand_over(self.base, worker)       # it has saved and closed its data: the combine may read it now
            except OSError as e:
                self.lost.append(f"{worker} (its coverage data couldn't be moved: {e})")
        part = getattr(node, "workeroutput", {}).get("test_map")
        if part is None:
            self.lost.append(str(getattr(node.gateway, "id", node)))
        else:
            self.parts.append(part)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        """Once every worker is down and pytest-cov has combined their data: the map, written whole or not at all."""
        writer = session.config.pluginmanager.getplugin("terminalreporter")
        try:
            if self.lost:
                raise RuntimeError(f"no records came back from worker {', '.join(self.lost)}")
            ran, functions = self.ran_by_context()
            self.clock["read"] = time.monotonic()
            tmap = self.finish(self.build([self.output(), *self.parts], ran, functions))
            tmap["slowest"] = self.slowest()
            self.out.parent.mkdir(parents=True, exist_ok=True)
            partial = self.out.with_name(f".{self.out.name}.{os.getpid()}")
            tmap["phases"] = self.phases(time.monotonic())        # the map's phase up to its writing
            partial.write_text(json.dumps(tmap, separators=(",", ":")), encoding="utf-8")
            partial.replace(self.out)
            said = (f"test map: {len(tmap['tests'])} tests at {tmap['commit'][:12]} written to {self.out}"
                    + (f", {tmap['remapped']} re-mapped over the map at {tmap['from'][:12]}" if "from" in tmap else ""))
        except Exception as e:                     # never the run's result: at worst there is no map
            said = f"test map: none written: {e}"
        if writer is not None:
            writer.write_line(said)
            try:
                writer.write_line(phase_line(self.phases(time.monotonic()), self.slowest()))
            except Exception:
                pass

    def ran_by_context(self) -> tuple[dict[str, set], dict[str, set]]:
        """Owner -> the Python files it ran, and owner -> the (file, scope) pairs it ran in the files kept by function
        (issue 884), from coverage's combined data: each context's lines in each file, read from the data file's tables
        (coverage's schema since 5.0), else through its API."""
        cov = None
        plugin = self.config.pluginmanager.getplugin("_cov")
        controller = getattr(plugin, "cov_controller", None)
        if controller is not None:
            cov = controller.cov
        if cov is None:
            raise RuntimeError("no coverage data: run the map with pytest-cov, --cov=<dir> and --cov-context=test")
        data = cov.get_data()
        rows: list[tuple[str, str, bytes]] = []
        try:
            with sqlite3.connect(data.data_filename()) as db:
                rows = db.execute(
                    "SELECT file.path, context.context, line_bits.numbits FROM line_bits "
                    "JOIN file ON file.id = line_bits.file_id JOIN context ON context.id = line_bits.context_id"
                ).fetchall()
        except sqlite3.Error:
            by_context: dict[tuple[str, str], int] = defaultdict(int)
            for path in data.measured_files():
                for line, contexts in data.contexts_by_lineno(path).items():
                    for c in contexts:
                        by_context[(path, c)] |= 1 << line
            rows = [(p, c, bits.to_bytes((bits.bit_length() + 7) // 8, "little")) for (p, c), bits in by_context.items()]
        ran, functions = defaultdict(set), defaultdict(set)
        scopes, rels = Scopes(self.root), {}
        for path, context, numbits in rows:
            if path not in rels:
                rels[path] = self.rel(path)
            rel = rels[path]
            if not rel or not context:
                continue
            owner = context.rsplit("|", 1)[0] if not context.startswith(("fixture:", "module:")) else context
            ran[owner].add(rel)
            if numbits and rel.startswith(MEASURED) and rel.endswith(".py"):
                functions[owner].update((rel, name) for name in scopes.names(rel, numbits))
        return ran, functions

    def build(self, parts: list[dict], ran: dict[str, set], functions: dict[str, set] | None = None) -> dict:
        records: dict[str, dict[str, set]] = defaultdict(lambda: {k: set() for k in KINDS})
        readers, uses, browser = defaultdict(set), {}, set()
        reading: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
        functions = functions or {}
        for part in parts:
            for owner, kinds in part["records"].items():
                for k, paths in kinds.items():
                    records[owner][k].update(paths)
            for path, who in part["readers"].items():
                readers[path].update(who)
            for path, by in (part.get("reading") or {}).items():
                for code, names in by.items():
                    reading[path][code].update(names)
            uses.update(part["uses"])
            browser.update(part.get("browser", ()))
        for owner, paths in ran.items():
            records[owner]["ran"].update(paths)
        by_test = {}
        for nodeid in uses:
            owners = [nodeid, f"module:{nodes_file(nodeid)}", *uses[nodeid]]
            by_test[nodeid] = {k: set().union(*(records[o][k] for o in owners if o in records)) for k in KINDS}
            if nodeid in browser:                  # untraced: what a fixture or its module ran is left off it too
                by_test[nodeid]["ran"] = set()
                by_test[nodeid]["functions"] = set()
            else:
                by_test[nodeid]["functions"] = set().union(*(functions[o] for o in owners if o in functions))
        made = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"version": MAP_VERSION, "commit": self.commit(), "made": made, "full": made,
                **indexed(by_test, readers, browser & set(by_test), reading)}

    def finish(self, tmap: dict) -> dict:
        """With --map-from, the map this run updates, its re-mapped tests' entries replaced (issue 848)."""
        old = self.config.getoption("map_from", None)
        if not old:
            return tmap
        chosen = json.loads(Path(self.config.getoption("select_from")).read_text(encoding="utf-8"))
        return update(json.loads(Path(old).read_text(encoding="utf-8")), tmap, chosen, Path(self.root))

    def commit(self) -> str:
        done = subprocess.run(["git", "-C", self.root, "rev-parse", "HEAD"], capture_output=True, text=True)
        sha = done.stdout.strip()
        if done.returncode != 0 or not sha:
            raise RuntimeError(f"git couldn't name the commit: {done.stderr.strip()[:200]}")
        return sha


def indexed(by_test: dict[str, dict], readers: dict, browser=(), reading: dict | None = None) -> dict:
    """The map's lists from each test's paths: the tests sorted, and for each kind, each path with the indices of the
    tests that touched it; for each file kept by function, each scope with the indices of the tests that ran it, from
    each test's `functions`, (file, scope) pairs (issue 884); the browser tests' indices; the readers sorted, and the
    scopes on the stack as each file was read (issue 1218)."""
    tests = sorted(by_test)
    index = {k: defaultdict(list) for k in KINDS}
    scopes: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for i, nodeid in enumerate(tests):
        for k in KINDS:
            for path in by_test[nodeid].get(k, ()):
                index[k][path].append(i)
        for path, name in sorted(by_test[nodeid].get("functions", ())):
            scopes[path][name].append(i)
    browser = set(browser)
    return {"tests": tests, **{k: dict(sorted(index[k].items())) for k in KINDS},
            "functions": {p: dict(sorted(names.items())) for p, names in sorted(scopes.items())},
            "browser": [i for i, nodeid in enumerate(tests) if nodeid in browser],
            "readers": {p: sorted(w) for p, w in sorted(readers.items())},
            "reading": {p: {c: sorted(s) for c, s in sorted(by.items()) if s} for p, by in sorted((reading or {}).items())
                        if any(by.values())}}


def entries(tmap: dict) -> dict[str, dict[str, set]]:
    """Each test's paths, by kind, and its (file, scope) pairs as `functions`, from a map's lists: what `indexed` was
    given."""
    tests = tmap["tests"]
    found = {t: {**{k: set() for k in KINDS}, "functions": set()} for t in tests}
    for k in KINDS:
        for path, indices in tmap.get(k, {}).items():
            for i in indices:
                found[tests[i]][k].add(path)
    for path, names in (tmap.get("functions") or {}).items():
        for name, indices in names.items():
            for i in indices:
                found[tests[i]]["functions"].add((path, name))
    return found


def browser_tests(tmap: dict) -> set[str]:
    tests = tmap["tests"]
    return {tests[i] for i in tmap.get("browser") or ()}


def update(old: dict, new: dict, chosen: dict, root: Path) -> dict:
    """The map `old` brought to `new`'s commit (issue 848): `new` holds only the tests this run re-mapped, the ones
    tools/select_tests.py chose (`chosen`, its JSON) for the change between the two commits. A test of `old` whose file
    ran whole, whose node id was chosen, or whose file is gone is dropped, and every test of `new` takes its place; every
    other test keeps its entries as they were. The readers, and the scopes they read in, are the two maps' together, less
    a reader that is gone. The
    map keeps when the last full map was made, `full`, and says what it updated: `from`, `remapped` and `dropped`."""
    if old.get("version") != MAP_VERSION or not isinstance(old.get("tests"), list):
        raise RuntimeError("the map to update isn't one this plugin writes")
    if chosen.get("commit") and old.get("commit") != chosen["commit"]:
        raise RuntimeError(f"the map to update is at {str(old.get('commit'))[:12]}, and the selection was made "
                           f"against {chosen['commit'][:12]}")
    files, ids = set(chosen.get("files", ())), set(chosen.get("tests", ()))
    fresh = entries(new)

    def replaced(nodeid: str) -> bool:
        f = nodes_file(nodeid)
        return f in files or nodeid in ids or nodeid in fresh or not (root / f).is_file()

    before = entries(old)
    by_test = {t: e for t, e in before.items() if not replaced(t)}
    by_test.update(fresh)
    browser = {t for t in browser_tests(old) if t in by_test and t not in fresh} | browser_tests(new)
    readers = defaultdict(set)
    for tmap in (old, new):
        for path, who in tmap.get("readers", {}).items():
            readers[path].update(w for w in who if (root / w).is_file())
    reading: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for tmap in (old, new):
        for path, by in (tmap.get("reading") or {}).items():
            for code, names in by.items():
                if (root / code).is_file():
                    reading[path][code].update(names)
    return {"version": MAP_VERSION, "commit": new["commit"], "made": new["made"],
            "full": old.get("full") or old.get("made"), "from": old["commit"], "remapped": len(fresh),
            "dropped": sorted(t for t in before if t not in by_test),
            **indexed(by_test, {p: w for p, w in readers.items() if w}, browser, reading)}


class Worker(Recorder):
    """The recorder in an xdist worker: its records go to the controller in workeroutput. Its coverage data goes to the
    base the controller handed it: COVERAGE_FILE names it while pytest-cov starts the worker's coverage, and is put
    back once it has, so no subprocess a test starts inherits it."""

    def __init__(self, root, config):
        super().__init__(root, config)
        self.saved = os.environ.get("COVERAGE_FILE")
        own = config.workerinput.get(WORKER_DATA)
        if own:
            os.environ["COVERAGE_FILE"] = own

    @pytest.hookimpl(trylast=True)
    def pytest_sessionstart(self, session):
        if self.saved is None:
            os.environ.pop("COVERAGE_FILE", None)
        else:
            os.environ["COVERAGE_FILE"] = self.saved

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        try:
            self.config.workeroutput["test_map"] = self.output()
        except Exception:
            pass


def phase_line(phases: dict, slowest: list) -> str:
    """The line a map run prints (issue 883): each phase's seconds, and the run's slowest tests."""
    said = (f"test map phases: collection {phases['collection']:.0f} s, tests {phases['tests']:.0f} s, combining "
            f"coverage {phases['combine']:.0f} s, the map {phases['map']:.0f} s")
    if slowest:
        said += "; slowest: " + ", ".join(f"{nodeid} {secs:.1f} s" for nodeid, secs in slowest)
    return said


def read_times(path: Path) -> dict:
    """The times file's tests, {node id: record}, or {} when there is none or it can't be read."""
    try:
        times = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(times, dict) or times.get("version") != TIMES_VERSION or not isinstance(times.get("tests"), dict):
        return {}
    return times["tests"]


def merge_times(path: Path, records: dict[str, dict], at: str | None = None) -> int:
    """`records`, {node id: {"setup", "call", "teardown" seconds, "slow"}}, merged into the times file at `path` under
    an exclusive lock on its `.lock` file beside it, each test's record replaced by its newest, the file written whole
    or not at all. How many tests were merged."""
    import fcntl
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    at = at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            tests = read_times(path)
            for nodeid, rec in records.items():
                phases = {p: round(float(rec[p]), 4) for p in PHASES if p in rec}
                entry = {**phases, "seconds": round(sum(phases.values()), 4), "at": at}
                if rec.get("slow"):
                    entry["slow"] = True
                if rec.get("nightly"):                # the nightly group, issue 1227
                    entry["nightly"] = True
                tests[nodeid] = entry
            fd, partial = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"version": TIMES_VERSION, "tests": dict(sorted(tests.items()))}, f,
                              separators=(",", ":"))
                os.replace(partial, path)
            except BaseException:
                os.unlink(partial)
                raise
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return len(records)


class Timer:
    """Each test's setup, call and teardown seconds in the process that runs it, merged into the times file as the
    process ends (issue 883). It never changes a test's result: a fault here loses the times, nothing more."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: dict[str, dict] = {}

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        try:
            if call.when in PHASES:
                rec = self.records.setdefault(item.nodeid, {})
                rec[call.when] = report.duration or 0.0
                if item.get_closest_marker("slow") is not None:
                    rec["slow"] = True
                if item.get_closest_marker("nightly") is not None:
                    rec["nightly"] = True
        except Exception:
            pass
        return report

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        if not self.records:
            return
        try:
            merge_times(self.path, self.records)
        except Exception as e:
            writer = session.config.pluginmanager.getplugin("terminalreporter")
            if writer is not None:
                writer.write_line(f"test times: none kept: {e}")


class Selection:
    """--select-from: every collected test tools/select_tests.py didn't choose, deselected."""

    def __init__(self, path: Path):
        chosen = json.loads(Path(path).read_text(encoding="utf-8"))
        self.files, self.tests, self.known = set(chosen["files"]), set(chosen["tests"]), set(chosen["known"])

    def keep(self, nodeid: str) -> bool:
        return nodes_file(nodeid) in self.files or nodeid in self.tests or nodeid not in self.known

    def pytest_collection_modifyitems(self, config, items):
        kept = [i for i in items if self.keep(i.nodeid)]
        dropped = [i for i in items if not self.keep(i.nodeid)]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = kept


def addoption(parser):
    group = parser.getgroup("test map", "the test map and the tests it selects (issue 680)")
    group.addoption("--map", dest="test_map", metavar="PATH", default=None,
                    help="record which repository files each test runs and opens, and write the map to PATH")
    group.addoption("--select-from", dest="select_from", metavar="FILE", default=None,
                    help="run only the tests tools/select_tests.py chose, from its JSON in FILE")
    group.addoption("--map-from", dest="map_from", metavar="PATH", default=None,
                    help="with --map and --select-from: update the map at PATH, only the chosen tests re-mapped")
    group.addoption("--times", dest="test_times", metavar="PATH", default=None,
                    help=f"keep each test's seconds in PATH (default {TIMES}, for this repository's own suite)")
    if importlib.util.find_spec("pytest_cov") is None:
        # pytest-cov is missing: its options are taken here, so --map can say so in one line (issue 690)
        group.addoption("--cov", dest="test_map_no_cov", action="append", nargs="?", const=True, default=[],
                        help="pytest-cov's, which isn't installed")
        group.addoption("--cov-context", dest="test_map_no_cov_context", default=None, help="pytest-cov's")
        group.addoption("--cov-report", dest="test_map_no_cov_report", action="append", default=[],
                        help="pytest-cov's")


class ShieldedSqlite(types.ModuleType):
    """sqlite3 as coverage's own SQLite modules see it while a map is made (issue 771): `connect` is the one held when
    the run started, and every other name is sqlite3's own. With --cov-context=test, coverage opens its data file on
    each context switch, a test's teardown included, and a test that patches sqlite3.connect, as
    tests/test_later_findings_358.py does to see what db.connect opens, made that open raise; the raise skipped the
    test's own undo, and every later test on that worker failed at its setup on the patch, about 1,800 errors a run."""

    def __init__(self):
        super().__init__("sqlite3")
        self.connect = sqlite3.connect

    def __getattr__(self, name):
        return getattr(sqlite3, name)


def shield_coverage_sqlite() -> list[str]:
    """Coverage's modules that import sqlite3 given ShieldedSqlite in its place; the modules' names."""
    shield, done = ShieldedSqlite(), []
    for name in ("coverage.sqlitedb", "coverage.sqldata", "coverage.numbits"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        if getattr(module, "sqlite3", None) is sqlite3:
            module.sqlite3 = shield
            done.append(name)
    return done


def configure(config, root: Path):
    out = config.getoption("test_map", None)
    if out and not hasattr(config, "workerinput"):
        missing = missing_extras(root)
        if missing:
            raise pytest.UsageError(missing_line(missing))
    if config.getoption("test_map_no_cov", None):    # --cov, and pytest-cov isn't there to take it
        raise pytest.UsageError(missing_line(["pytest-cov"]))
    if config.getoption("map_from", None) and not out:
        raise pytest.UsageError("--map-from needs --map, the path the updated map is written to")
    if out:
        if not config.pluginmanager.hasplugin("_cov") or not config.getoption("cov_source", None) \
                or config.getoption("cov_context", None) != "test":
            raise pytest.UsageError("--map needs pytest-cov's --cov=<dir> and --cov-context=test")
        if config.getoption("map_from", None) and not config.getoption("select_from", None):
            raise pytest.UsageError("--map-from needs --select-from, the tests the update re-maps")
        shield_coverage_sqlite()
        if hasattr(config, "workerinput"):
            config.pluginmanager.register(Worker(root, config), "test_map")
        else:
            config.pluginmanager.register(Mapper(root, config, Path(out).absolute()), "test_map")
    times = config.getoption("test_times", None)
    if times or Path(root).resolve() == Path(HERE).parents[1]:
        config.pluginmanager.register(Timer(Path(times).absolute() if times else TIMES), "test_times")
    chosen = config.getoption("select_from", None)
    if chosen:
        config.pluginmanager.register(Selection(chosen), "test_selection")
