#!/usr/bin/env python3
"""
select_tests.py: the tests a change needs, from the test map (issue 680; docs/build-guide.md, Test selection;
docs/server.md, Runner). Standard library only.

    python tools/select_tests.py              # prints the tests to run, one a line, or `all`
    python tools/select_tests.py --run        # runs pytest -x -q -m '' on them; pytest's exit status. Never the whole
                                              # suite (issue 1107): on `all`, or past 1,000 selected tests, only the
                                              # test files the change added or changed, tests/test_<module>.py of each
                                              # Python module it changed, and tests/test_architecture.py; the rest is
                                              # left to Travis, and it says so
    python tools/select_tests.py --map PATH   # another map than ~/.cache/jobagent/test-map.json
    python tools/select_tests.py --json       # the choice as JSON, with `selected`, how many of the map's tests it
                                              # names: what the runner reads to update the map (issue 848), and
                                              # `expected_seconds`, from the times file (issue 883)
    python tools/select_tests.py --times PATH # another times file than ~/.cache/jobagent/test-times.json
    python tools/select_tests.py --since COMMIT
                                              # the change against COMMIT, a commit after the map's: what the runner
                                              # passes for a batch, its dev head (issue 1435); --run's default is the
                                              # merge base with origin/dev where that is after the map's commit
    python tools/select_tests.py --shard I/N [--selection FILE]
                                              # the I-th of N fixed, disjoint slices of a selection's test files (the
                                              # JSON .github/workflows/checks.yml unpacks), or of every test file with no
                                              # FILE, one a line: one matrix job's share on GitHub Actions (issue 1258)

The map (tests/coverage_map.py) names the commit it was made at, and the change is every file that differs between
that commit and this worktree as it stands: committed, staged, unstaged and untracked (not ignored), so it is run before
a commit as well as after. With --since (issue 1435), and for --run where origin/dev's merge base is after the map's
commit, the change is what differs between that later commit and the worktree, and the map still says which tests ran
which code: a file of the change that also changed between the map's commit and it is taken from the map's commit, as
without it, since the map's entries for it are of that version. What dev merged after the map, which passed its own
checks, isn't selected again; a test that began to run a function in that code isn't tied to it until the next night's
map, and the whole suite, each night and before each release, runs it. Each changed file adds:

  a Python file                      every test that ran a line of it; under src/, tools/ or scripts/, by function
                                     (issue 884): its parse at the map's commit beside its parse now, each function
                                     whose own code changed or that is gone adds the tests that ran it, a new function
                                     adds nothing but for a new method, which adds the tests that ran its class (issue
                                     937), and a new top-level def shadowing a name the module reads, a change to the
                                     module's code that runs on import (imports, top-level calls, decorators) or a
                                     file that doesn't parse adds every test that ran a line of it, less a test whose
                                     only lines of it are its module code, one that only imported it (issue 1218), but
                                     for a file deleted, with the tests of what reads each name whose binding changed
                                     (issue 1435) (tools/code_scopes.py); a def nested in a function is that
                                     function's own code.
                                     A change to the module's names alone (constants, tables, the docstring, a class
                                     body outside its methods) adds the tests of what reads each name, by function,
                                     in it, in the modules that import it and in the test files (issue 1051, Readers)
  a test file (tests/**/test_*.py)   itself, and every test that ran a line of it (one that imports it)
  any other file                     every test that opened it, and the tests of the functions that read it: those
                                     whose code names it in a string, followed by name (issue 1051, Readers.config);
                                     where a Python file outside tests/ whose code opened it names it nowhere, by the
                                     scopes the map saw on the stack as it was opened (issue 1218): nothing for a read
                                     afresh, a cached scope's callers, a kept result's readers, and every test that ran
                                     the file for a read on import or where the map has no scopes; and every test that
                                     ran a file that names it as it is imported
  any file                           every test that started a subprocess in or on a folder holding it (ui/'s build)
  a file added or removed            every test that listed its folder
  a helper under tests/              every test that ran it, and the test files that import it or name it (issue 1251)

A file that isn't Python and that the map has no entry for (issue 1251) is never `all`: a prompt, or any other such file
under src/, tools/ or scripts/, adds each test file naming its stem as a word (`read_outside` for
src/jobagent/prompts/read_outside.md), whole, and the tests that ran the code naming it, by function where the map keeps
functions; a file under config/ adds tests/test_<module>.py of each module under src/, tools/ or scripts/ that names it;
a doc (under docs/, or a .md or .rst anywhere but the prompts and config/) adds nothing.

tests/test_architecture.py always runs. The browser tests, the ones that use tests/ui/harness.py's `browsers`, run
untraced (issue 884): the map marks them `browser` and they run when a file under ui/, static/ or extension/ changed,
src/jobagent/api.py or src/jobagent/contract.py, a file one of them opened, or their own test file. A changed or new Python file under src/, tools/ or scripts/ that the map
lacks (issue 883) adds every test file that imports it by its dotted name (`jobagent.mindset`, `from jobagent import
mindset`, `import runner` for a tool or script) or names its file (`src/jobagent/mindset.py`, "mindset.py"), on top of
the tests the other changed files select. It answers `all` when there is no map or it can't be read, the map's commit
isn't in this repository, or a conftest.py, pyproject.toml or tests/coverage_map.py changed: since issue 1251 those three
are the only changes that select everything. A test the map has never seen, in a file that runs, runs too
(tests/coverage_map.py, --select-from).

`needs` in the JSON is what the selection needs past Python on Travis and GitHub Actions, `node` and `chromium` (`needs`,
issue 1218, carried by issue 1435).
`expected_seconds` in the JSON is the selection's tests' seconds added up, from each test's last time in the times file
tests/coverage_map.py keeps, a test with no time counted at the median (tools/test_times.py, `expected`): the seconds one
process would take, before xdist shares them among its workers.
"""

from __future__ import annotations

import argparse
import ast
import functools
import json
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = Path.home() / ".cache" / "jobagent" / "test-map.json"
MAP_VERSION = 2                               # tests/coverage_map.py's: 2 keeps functions (issue 884)
ALWAYS = "tests/test_architecture.py"
MEASURED = ("src/", "tools/", "scripts/")     # a Python file here missing from the map: the test files naming it
EVERYTHING = ("pyproject.toml", "tests/coverage_map.py")   # with any conftest.py, the only changes that select all (#1251)
PROMPTS = "src/jobagent/prompts/"             # an unmapped prompt: the tests whose source or test file names its stem
CONFIG = "config/"                            # an unmapped config file: the tests of each module that names it
DOCS = ("docs/",)                             # an unmapped doc selects nothing; so does a .md or .rst elsewhere
DOC_SUFFIXES = (".md", ".rst")
BROWSER = ("ui/", "static/", "extension/")    # a change here runs every browser test (issue 884)
BROWSER_FILES = ("src/jobagent/api.py", "src/jobagent/contract.py")
PYTEST = [sys.executable, "-m", "pytest", "-x", "-q", "-m", ""]
TIMES = Path.home() / ".cache" / "jobagent" / "test-times.json"   # tests/coverage_map.py's (issue 883)
WORD = re.compile(r"\w+")
MODULE_SCOPE = "<module>"                     # tools/code_scopes.py's MODULE: a file's code outside every def
NODE_WORDS = re.compile(r"""["'](?:node|npm|npx)["']|\bui_dist\b|\bvitest\b|\bbrowsers\b""")   # issue 1218
CHROMIUM_WORDS = re.compile(r"playwright|chromium|\bbrowsers\b")
LAUNCH = {"sync_playwright", "async_playwright"}
NODE_FOLDERS = ("extension",)                 # a subprocess run here is Node's: the extension's worker. One handed ui/
                                              # is git's or a copy's (the public export); ui's npm runs from tests/ui/
LIMIT = 1000                                  # --run past this many selected tests runs only the change's own files


def _test_times():
    """tools/test_times.py, beside this file, loaded by its path: this file runs as a script and is loaded by path."""
    spec = importlib.util.spec_from_file_location("test_times", Path(__file__).with_name("test_times.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(maxsize=1)
def _code_scopes():
    """tools/code_scopes.py, beside this file, loaded by its path (issue 884), once: its owned() keeps what it read."""
    spec = importlib.util.spec_from_file_location("code_scopes", Path(__file__).with_name("code_scopes.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class All(Exception):
    """Everything runs, and why."""


def git(*args: str, root: Path = ROOT) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise All(f"git {' '.join(args[:2])} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def read_map(path: Path) -> dict:
    try:
        tmap = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise All(f"there is no test map at {path}") from None
    except (OSError, ValueError) as e:
        raise All(f"the test map at {path} can't be read: {e}") from None
    if not isinstance(tmap, dict) or tmap.get("version") != MAP_VERSION or not isinstance(tmap.get("commit"), str) \
            or not all(isinstance(tmap.get(k), (dict, list)) for k in ("tests", "ran", "opened", "listed", "under")) \
            or not isinstance(tmap.get("functions", {}), dict) or not isinstance(tmap.get("browser", []), list):
        raise All(f"the test map at {path} isn't one this selector reads")
    return tmap


def changes(commit: str, root: Path = ROOT) -> list[tuple[str, str]]:
    """(status, path) for every file that differs from `commit` here: A added, D deleted, M otherwise."""
    if subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{commit}^{{commit}}"],
                      capture_output=True).returncode != 0:
        raise All(f"the map's commit {commit[:12]} isn't in this repository")
    found = {}
    for line in git("diff", "--name-status", "--no-renames", commit, root=root).splitlines():
        status, _, path = line.partition("\t")
        if path:
            found[path] = status[:1] if status[:1] in "AD" else "M"
    for path in git("ls-files", "--others", "--exclude-standard", root=root).splitlines():
        if path:
            found[path] = "A"
    return sorted((s, p) for p, s in found.items())


def is_test_file(path: str) -> bool:
    return path.startswith("tests/") and path.endswith(".py") and Path(path).name.startswith("test_")


SKIPPED = {".venv", "node_modules", "__pycache__", ".pytest_cache"}


def test_files(root: Path) -> dict[str, str]:
    """Every test file under tests/, by its path, and its text."""
    found = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        if SKIPPED.intersection(rel.split("/")):
            continue
        try:
            found[rel] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return found


def naming(path: str) -> list[re.Pattern]:
    """What a test file holds when it imports the Python file `path` or names it (issue 883): its dotted names, as
    `import a.b.c`, `from a.b.c import`, `from a.b import c` or a.b.c anywhere; a tool's or script's bare module name
    imported; its path; and its file name in quotes."""
    parts = path[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    dotted = [".".join(parts)]
    if parts[0] == "src" and len(parts) > 1:
        dotted.append(".".join(parts[1:]))
    found = [re.compile(re.escape(path))]
    if Path(path).name != "__init__.py":
        found.append(re.compile(r"""["']""" + re.escape(Path(path).name) + r"""["']"""))
    for name in dotted:
        found.append(re.compile(r"(?<![\w.])" + re.escape(name) + r"(?![\w])"))
        head, _, last = name.rpartition(".")
        if head:
            found.append(re.compile(r"from\s+" + re.escape(head) + r"\s+import\s+\(?[\w\s,]*?(?<![\w.])"
                                    + re.escape(last) + r"(?!\w)"))
    if parts[0] in ("tools", "scripts") and len(parts) == 2:
        found.append(re.compile(r"^\s*(?:import|from)\s+" + re.escape(parts[1]) + r"\b", re.M))
    return found


def is_ancestor(old: str, new: str, root: Path = ROOT) -> bool:
    return subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", old, new],
                          capture_output=True).returncode == 0


def changes_since(commit: str, since: str | None, root: Path = ROOT) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """The change against `since`, a commit after the map's `commit` (issue 1435), and the commit each changed file's
    old text is read at: (status, path) for every file that differs between `since` and the worktree, as `changes`
    gives them; a file that also changed between the map's commit and `since` is taken from the map's commit, its status
    and its old text, since the map's entries for it are of that version. With no `since`, or one that isn't after the
    map's commit, the change against the map's commit, as before."""
    if since is None or since == commit:
        return changes(commit, root), {}
    if subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{since}^{{commit}}"],
                      capture_output=True).returncode != 0 or not is_ancestor(commit, since, root):
        return changes(commit, root), {}
    found = changes(since, root)
    stale = {p for p in git("diff", "--name-only", "--no-renames", commit, since, root=root).splitlines() if p}
    against_map = dict((p, s) for s, p in changes(commit, root)) if stale else {}
    out, at = [], {}
    for status, path in found:
        if path in stale:
            if path in against_map:
                status = against_map[path]          # taken from the map's commit, as without --since
            else:
                at[path] = since                    # back as the map has it: what differs is against `since`
        else:
            at[path] = since
        out.append((status, path))
    return out, at


def versions(commit: str, root: Path = ROOT, at: dict[str, str] | None = None):
    """A function giving a changed file's text at `commit` and in the worktree, or None where either can't be read;
    a file `at` names is read at the commit it gives instead (issue 1435, --since)."""
    def read(path: str) -> tuple[str, str] | None:
        old = (at or {}).get(path, commit)
        done = subprocess.run(["git", "-C", str(root), "show", f"{old}:{path}"], capture_output=True)
        try:
            now = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if done.returncode != 0:
            return None
        return done.stdout.decode("utf-8", errors="replace"), now
    return read


MODULE_CODE = "module code changed"


def by_function(path: str, tmap: dict, source) -> set[str] | None:
    """The functions of the Python file `path` whose change runs their tests (issue 884), or None to run every test
    that ran the file: the map keeps no functions for it, its two versions can't be read, or its module code changed."""
    return why_whole(path, tmap, source)[0]


def why_whole(path: str, tmap: dict, source) -> tuple[set[str] | None, str | None]:
    """by_function with its reason: (the changed functions, None), or (None, why the file is taken whole)."""
    if not path.startswith(MEASURED):
        return None, "outside src/, tools/ and scripts/"
    if path not in (tmap.get("functions") or {}):
        return None, "no functions kept"
    texts = source(path) if source is not None else None
    if texts is None:
        return None, "versions unreadable"
    scopes = _code_scopes()
    found = scopes.compare(*texts)
    if found is not None:
        return found, None
    old, new = texts
    try:
        before, after = scopes.owned(old), scopes.owned(new)
    except (SyntaxError, ValueError, RecursionError):
        return None, "doesn't parse"
    for name in set(before) | set(after):
        b, a = before.get(name), after.get(name)
        if ((b and b[1]) or (a and a[1])) and (b or (None,))[0] != (a or (None,))[0]:
            return None, MODULE_CODE
    for name in after:
        parent = name.rpartition(".")[0]
        if name not in before and parent and parent in before:
            return None, "new method on a class no function of which ran"
    return None, "new top-level def shadowing a name"


class Readers:
    """What reads a module's names, and what reads a file that isn't Python, through the map by function (issue 1051).
    A file is read as it stands at the map's commit: a changed one through `source`, any other from the worktree.

    names(path, names)   the tests that run what reads `names` of the Python file `path`: in `path`, each scope that
                         reads one (every scope of a class named); in every other Python file under src/, tools/ or
                         scripts/ the map knows that imports `path`'s module, each scope that reads one by the name it
                         imported it as or as an attribute; and in each test file that imports `path` or names it, each
                         test whose own code names one, or every test of the file when its other code does. A name
                         another module's `name` statement binds from one is followed in turn, and so is a scope
                         reading one with a cache in its decorators, by its own name (issue 1494); a file whose code that
                         runs on import reads one, or a helper under tests/ (a conftest.py) that imports `path` and
                         names one, adds every test that ran that file or `path`.
    config(path, readers)  the tests that run what reads the file `path`: each scope, in any Python file under src/,
                         tools/ or scripts/ the map knows, that names the file in a string (its docstrings left out),
                         a `name` statement holding it followed as a name, the callers of a cached one too (a
                         decorator naming a cache), and every module-level name a reading function's result is bound
                         to; a reader file that names it in code run on import, or that the map records as reading it
                         and that names it nowhere (a glob, a path handed in), adds every test that ran it."""

    def __init__(self, tmap: dict, root: Path, source, changed: dict[str, str]):
        self.tmap, self.root, self.source, self.changed = tmap, root, source, changed
        self.trees: dict[str, object] = {}
        self.raw: dict[str, str | None] = {}
        self.tests_text: dict[str, str] | None = None
        self.helpers_text: dict[str, str] | None = None
        self.by_file: dict[str, list[str]] = {}
        for t in tmap["tests"]:
            self.by_file.setdefault(t.split("::", 1)[0], []).append(t)
        self.code = sorted(p for p in set(tmap["ran"]) | set(tmap.get("functions") or {})
                           if p.endswith(".py") and p.startswith(MEASURED))
        self.words: dict[str, set[str]] = {}          # each file's words, to find the files naming a name at once
        self.test_trees: dict[str, object] = {}
        self.referring: dict[str, tuple[list[str], bool]] = {}

    def has(self, path: str, text: str, names: set[str]) -> bool:
        """True when `text`, the file `path`'s, holds one of `names` as a word."""
        if path not in self.words:
            self.words[path] = set(WORD.findall(text))
        return not names.isdisjoint(self.words[path])

    # ------------------------------------------------------------------------------------------- reading files
    def text(self, path: str) -> str | None:
        if path not in self.raw:
            got = None
            if path in self.changed:
                if self.changed[path] != "A" and self.source is not None:
                    texts = self.source(path)
                    got = texts[0] if texts else None
            else:
                try:
                    got = (self.root / path).read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    got = None
            self.raw[path] = got
        return self.raw[path]

    def tree(self, path: str):
        if path not in self.trees:
            text = self.text(path)
            try:
                self.trees[path] = _code_scopes().parse(text) if text is not None else None
            except (SyntaxError, ValueError, RecursionError):
                self.trees[path] = None
        return self.trees[path]

    def whole(self, path: str) -> set[str]:
        tests = self.tmap["tests"]
        return {tests[i] for i in beyond_import(self.tmap, path)}

    def ran(self, path: str, names) -> set[str]:
        """The tests that ran the scopes `names` of `path`; every test that ran it when the map keeps no functions."""
        functions = (self.tmap.get("functions") or {}).get(path)
        if functions is None:
            return self.whole(path)
        tests = self.tmap["tests"]
        return {tests[i] for n in names for i in functions.get(n, ())}

    # ------------------------------------------------------------------------------------------- names
    def names(self, path: str, names: set[str]) -> set[str]:
        scopes = _code_scopes()
        found: set[str] = set()
        done: set[tuple[str, str]] = set()
        todo = [(path, set(names))]
        while todo:
            here, wanted = todo.pop()
            wanted = {n for n in wanted if (here, n) not in done}
            if not wanted:
                continue
            done.update((here, n) for n in wanted)
            tree = self.tree(here)
            if tree is None:
                found |= self.whole(here)
                continue
            read, bound, at_import = scopes.reading(tree, wanted, wanted)
            bound |= self.cached_names(tree, read)
            found |= self.ran(here, read)
            if at_import:
                found |= self.whole(here)
            if bound:
                todo.append((here, bound))
            stem = Path(here).parent.name if Path(here).name == "__init__.py" else Path(here).stem
            for other in self.code:
                text = self.text(other) if other != here else None
                if not text or not self.has(other, text, wanted):
                    continue
                other_tree = self.tree(other)
                if other_tree is None:
                    continue
                refers, imported = scopes.imported(other_tree, stem)
                if not refers:
                    continue
                local = {a for a, n in imported.items() if n in wanted}
                read, bound, at_import = scopes.reading(other_tree, local, wanted)
                bound |= self.cached_names(other_tree, read)
                found |= self.ran(other, read)
                if at_import:
                    found |= self.whole(other)
                if bound | local:
                    todo.append((other, bound | local))
            found |= self.tests(here, wanted)
        return found

    @staticmethod
    def cached_names(tree, read: set[str]) -> set[str]:
        """The names of the scopes `read` that keep their result: a cached body runs once, so its callers' tests are
        found by its name (issue 1494)."""
        return {scope.split(".")[-1] for scope in read if _code_scopes().cached(tree, scope)}

    def tests(self, path: str, names: set[str]) -> set[str]:
        """The tests whose own code names one of `names` in the test files that import `path` or name it; a helper
        under tests/ doing so adds every test that ran `path`."""
        if path not in self.referring:
            if self.tests_text is None:
                self.tests_text = test_files(self.root)
                self.helpers_text = helper_files(self.root)
            patterns = naming(path)
            parts = path[:-3].split("/")
            stem = {parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]}   # in every pattern

            def refer(texts: dict[str, str]) -> list[str]:
                return [f for f, text in texts.items()
                        if self.has(f, text, stem) and any(p.search(text) for p in patterns)]
            self.referring[path] = (refer(self.tests_text), refer(self.helpers_text))
        test_files_, helpers = self.referring[path]
        found: set[str] = set()
        for test_file in test_files_:
            text = self.tests_text[test_file]
            if self.has(test_file, text, names):
                found |= self._naming(test_file, text, names)
        if any(self.has(h, self.helpers_text[h], names) for h in helpers):
            found |= self.whole(path)
        return found

    def _naming(self, test_file: str, text: str, names: set[str]) -> set[str]:
        """The map's tests of `test_file` whose own code names one of `names`; all of them when its other code does."""
        every = self.by_file.get(test_file, [])
        if test_file not in self.test_trees:
            self.test_trees[test_file] = test_parts(text)
        parts = self.test_trees[test_file]
        if parts is None:
            return set(every)

        def of(prefix: str) -> set[str]:
            return {t for t in every if t == prefix or t.startswith(prefix + "[") or t.startswith(prefix + "::")}

        found: set[str] = set()
        for prefix, words in parts:
            if names.isdisjoint(words):
                continue
            if prefix is None:
                return set(every)                    # a fixture, a helper, the module's own code: any test may use it
            found |= of(f"{test_file}::{prefix}")
        return found

    # ------------------------------------------------------------------------------------------- a file read
    def config(self, path: str, readers, word: re.Pattern | None = None) -> dict[str, tuple[set[str], bool]]:
        """{the Python file: (the tests its reading of `path` selects, True when it was taken whole)}. With `word`, code
        names `path` where the pattern is found (`unmapped`'s stem, a whole word; issue 1494), else where its base name
        stands anywhere."""
        scopes = _code_scopes()
        basename = Path(path).name
        reading = (self.tmap.get("reading") or {}).get(path) or {}
        out: dict[str, tuple[set[str], bool]] = {}
        for code in sorted(set(self.code) | set(readers) | set(reading)):
            text = self.text(code)
            is_reader = code in readers or code in reading
            if text is None or not (word.search(text) if word is not None else basename in text):
                if is_reader:
                    out[code] = self.read_in(path, code)
                continue
            tree = self.tree(code)
            if tree is None or code not in (self.tmap.get("functions") or {}):
                if is_reader:
                    out[code] = (self.whole(code), True)
                continue
            named, bound, at_import = scopes.naming_file(tree, basename, word)
            if at_import:
                out[code] = (self.whole(code), True)
                continue
            if is_reader and not (named or bound):
                out[code] = self.read_in(path, code)
                continue
            if not (named or bound):
                continue
            found = self.ran(code, named)
            follow = set(bound)
            for scope in named:
                if scopes.cached(tree, scope):
                    follow.add(scope.split(".")[-1])  # its callers: a cached body runs once
                elif "." not in scope:
                    _, kept, imported_at = scopes.reading(tree, {scope}, set())
                    follow |= kept                    # a module-level name its result is kept in
                    if imported_at:
                        found |= self.whole(code)
            if follow:
                found |= self.names(code, follow)
            out[code] = (found, False)
        return out

    def read_in(self, path: str, code: str) -> tuple[set[str], bool]:
        """What the Python file `code` reading `path` where it names it nowhere selects (issue 1218, carried by issue
        1435), (the tests, True when `code` is taken whole), from the scopes the map saw on the stack as `path` was
        opened: nothing for a file only read afresh, whose every test opened it; the callers of a cached scope; the
        readers of a module-level name a scope's result is kept in; and every test that ran `code` for a read as it is
        imported (its module code or a class body), or where the map has no scopes for it, a map made before them."""
        names = ((self.tmap.get("reading") or {}).get(path) or {}).get(code)
        tree = self.tree(code)
        if not names or tree is None or code not in (self.tmap.get("functions") or {}):
            return self.whole(code), True
        scopes = _code_scopes()
        classes = {name for name, node, _ in scopes.scopes(tree) if isinstance(node, ast.ClassDef)}
        follow: set[str] = set()
        for scope in names:
            if scope == scopes.MODULE or scope in classes:
                return self.whole(code), True
            if scopes.cached(tree, scope):
                follow.add(scope.split(".")[-1])      # its callers: a cached body runs once
            elif "." not in scope:
                _, kept, at_import = scopes.reading(tree, {scope}, set())
                if at_import:
                    return self.whole(code), True
                follow |= kept                        # a module-level name its result is kept in
        return (self.names(code, follow) if follow else set()), False


def beyond_import(tmap: dict, path: str) -> set[int]:
    """The indices of the tests that ran a line of `path`, less those whose only lines of it are its module code, an
    import-only dependency, where the map keeps its functions (issue 1218, carried by issue 1435): a change to it runs
    no test for that, since a test that runs any of its functions meets the same import."""
    ran = set(tmap["ran"].get(path, ()))
    functions = (tmap.get("functions") or {}).get(path)
    if not functions or MODULE_SCOPE not in functions:
        return ran
    beyond = set().union(*(set(v) for k, v in functions.items() if k != MODULE_SCOPE))
    return ran - (set(functions[MODULE_SCOPE]) - beyond)


def test_parts(text: str) -> list[tuple[str | None, set[str]]] | None:
    """A test file's code by the tests it belongs to, as (node id past the file, the words it uses): a test function,
    a test class's code outside its tests (`Class`), each of its tests (`Class::test`), and None for the file's other
    code (fixtures, helpers, imports), which any test may use. The words are its names, its attributes' names and the
    words of its strings. None when the file doesn't parse."""
    try:
        tree = _code_scopes().parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None

    def words(nodes) -> set[str]:
        found: set[str] = set()
        for top in nodes:
            for n in ast.walk(top):
                if isinstance(n, ast.Name):
                    found.add(n.id)
                elif isinstance(n, ast.Attribute):
                    found.add(n.attr)
                elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                    found.update(WORD.findall(n.value))
        return found

    def is_test(n) -> bool:
        return isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")

    parts: list[tuple[str | None, set[str]]] = []
    for node in tree.body:
        if is_test(node):
            parts.append((node.name, words([node])))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            parts.append((node.name, words([*node.decorator_list, *node.bases,
                                            *(n for n in node.body if not is_test(n))])))
            parts += [(f"{node.name}::{n.name}", words([n])) for n in node.body if is_test(n)]
        else:
            parts.append((None, words([node])))
    return parts


def helper_files(root: Path) -> dict[str, str]:
    """Every Python file under tests/ that isn't a test file, by its path, and its text: conftest.py and the helpers."""
    found = {}
    for path in sorted((root / "tests").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if SKIPPED.intersection(rel.split("/")) or is_test_file(rel) or rel == "tests/coverage_map.py":
            continue
        try:
            found[rel] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return found


def select(changed: list[tuple[str, str]], tmap: dict, root: Path = ROOT, source=None,
           note=None) -> tuple[set[str], set[str]]:
    """(the test files that run whole, the node ids that run), or All. `source(path)` gives a changed Python file's
    text at the map's commit and now, for selection by function and by name; with None every Python file selects by
    file and every file read by its readers whole. `note(path, scope, why, tests, files)`, when given, hears each
    changed item with the node ids and the whole test files it added (tools/selection_report.py)."""
    tests = tmap["tests"]
    readers = tmap.get("readers", {})
    files, ids = {ALWAYS}, set()
    texts: dict[str, str] | None = None
    found = Readers(tmap, root, source, {p: s for s, p in changed}) if source is not None else None

    def take(path, scope, why, indices=(), named=(), whole=()):
        got = {tests[i] for i in indices or ()} | set(named)
        ids.update(got)
        files.update(whole)
        if note is not None:
            note(path, scope, why, got, set(whole))

    take(ALWAYS, None, "always runs", whole=[ALWAYS])
    for status, path in changed:
        name = Path(path).name
        if path in EVERYTHING:
            raise All(f"{path} changed")
        if name == "conftest.py":
            raise All(f"{path}, shared by the tests, changed")
        if path.startswith("tests/") and path.endswith(".py") and not is_test_file(path):
            # a helper the tests share (issue 1251): every test that ran it, and the test files that import or name it
            if texts is None:
                texts = test_files(root)
            patterns = naming(path)
            take(path, None, "a test helper: the tests that ran it and the test files that import it",
                 tmap["ran"].get(path), whole=[f for f, text in texts.items() if any(p.search(text) for p in patterns)])
        elif is_test_file(path):
            why = {"A": "new test file", "D": "test file removed"}.get(status, "test file changed")
            take(path, None, why, tmap["ran"].get(path), whole=[path] if status != "D" else [])
        elif path.endswith(".py"):
            if path not in tmap["ran"] and path.startswith(MEASURED):
                # a new module, or one no test ran (issue 883): the test files that import it or name it
                if texts is None:
                    texts = test_files(root)
                patterns = naming(path)
                take(path, None, "new module: the test files that import it",
                     whole=[f for f, text in texts.items() if any(p.search(text) for p in patterns)])
            if status == "M":
                changed_functions, why = why_whole(path, tmap, source)
            else:
                changed_functions, why = None, {"A": "file added", "D": "file deleted"}[status]
            by_name = None
            if why == MODULE_CODE and found is not None:
                by_name = _code_scopes().compare_names(*source(path))      # issue 1051
            if by_name is not None:
                own, names = by_name
                for scope in sorted(own):
                    take(path, scope, "function changed", tmap["functions"][path].get(scope))
                for one in sorted(names):
                    take(path, None, f"name changed: {one}", named=found.names(path, {one}))
            elif changed_functions is None:
                # a file deleted keeps its importers: their import fails (issue 1435)
                take(path, None, why, tmap["ran"].get(path) if status == "D" else beyond_import(tmap, path))
                if why == MODULE_CODE and found is not None:
                    # what an import-only test may read: the names whose binding changed too (issue 1435)
                    for one in sorted(_code_scopes().changed_names(*source(path))):
                        take(path, None, f"name changed: {one}", named=found.names(path, {one}))
            else:
                for scope in sorted(changed_functions):
                    take(path, scope, "function changed", tmap["functions"][path].get(scope))
        else:
            if path not in tmap["opened"] and path not in readers:
                if texts is None:
                    texts = test_files(root)
                unmapped(path, tmap, root, found, texts, take)
            take(path, None, "opened by tests", tmap["opened"].get(path))
            if found is None:
                for reader in readers.get(path, ()):
                    take(path, None, f"read and kept by {reader}", tmap["ran"].get(reader))
            elif readers.get(path):                                       # issue 1051
                for code, (got, whole) in found.config(path, readers[path]).items():
                    why = f"read and kept by {code}" if whole else f"read by {code}, by function"
                    take(path, None, why, named=got)
        if path.startswith(BROWSER) or path in BROWSER_FILES:
            take(path, None, "browser rule", tmap.get("browser"))
        parts = path.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            take(path, None, f"a subprocess ran in {folder}/", tmap["under"].get(folder))
        if status in "AD":
            folder = "/".join(parts[:-1]) or "."
            take(path, None, f"its folder {folder}/ is listed", tmap["listed"].get(folder))
    return files, ids


def unmapped(path: str, tmap: dict, root: Path, found, texts: dict[str, str], take) -> None:
    """A file that isn't Python and that the map has no entry for (issue 1251), never `all`: a doc selects nothing; a
    file under config/ the test file of each module under src/, tools/ or scripts/ that names it,
    tests/test_<module>.py; a prompt, and any other file under src/, tools/ or scripts/, the tests whose source or test
    file names its stem: each test file naming it as a word, whole, and the tests that ran the code naming it (by
    function where the map keeps functions and `found`, select's Readers, is given; else every test that ran the
    file). Anything else selects nothing here, as before."""
    p = Path(path)
    if path.startswith(DOCS) or (p.suffix in DOC_SUFFIXES and not path.startswith((PROMPTS, CONFIG))):
        take(path, None, "a doc the map lacks: nothing")
        return
    if path.startswith(CONFIG):
        modules = [code for code in source_files(tmap, root) if p.name in (read_text(root, code) or "")]
        take(path, None, "a config file the map lacks: the tests of the modules that name it",
             whole=own_test_files(modules, root, always=False))
        return
    if not path.startswith(MEASURED):
        return
    stem = p.stem
    word = re.compile(r"(?<!\w)" + re.escape(stem) + r"(?!\w)")
    take(path, None, f"a file the map lacks: the test files naming {stem}",
         whole=[f for f, text in texts.items() if word.search(text)])
    namers = [code for code in source_files(tmap, root) if word.search(read_text(root, code) or "")]
    if found is not None:
        for code, (got, whole) in found.config(stem, namers, word).items():
            take(path, None, f"named by {code}" + ("" if whole else ", by function"), named=got)
        return
    for code in namers:
        take(path, None, f"named by {code}", tmap["ran"].get(code))


def source_files(tmap: dict, root: Path) -> list[str]:
    """The Python files under src/, tools/ and scripts/ the map knows, and those in the worktree it doesn't yet."""
    known = {p for p in set(tmap["ran"]) | set(tmap.get("functions") or {}) if p.endswith(".py")}
    for top in MEASURED:
        for f in (root / top).rglob("*.py"):
            rel = f.relative_to(root).as_posix()
            if not SKIPPED.intersection(rel.split("/")):
                known.add(rel)
    return sorted(p for p in known if p.startswith(MEASURED))


def read_text(root: Path, path: str) -> str | None:
    try:
        return (root / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def choose(map_path: Path, root: Path = ROOT, since: str | None = None) -> dict:
    """{"all": why} or {"files", "tests", "known", "commit", "changed", "selected", "needs"}, and "since", the commit the
    change was taken against, when it is a later one than the map's (issue 1435)."""
    try:
        tmap = read_map(map_path)
        if since is not None:
            since = git("rev-parse", "--verify", f"{since}^{{commit}}", root=root).strip()
        changed, at = changes_since(tmap["commit"], since, root)
        files, ids = select(changed, tmap, root, versions(tmap["commit"], root, at))
    except All as e:
        return {"all": str(e)}
    present = {f for f in files | {i.split("::", 1)[0] for i in ids} if (root / f).is_file()}
    files, ids = sorted(f for f in files if f in present), sorted(i for i in ids if i.split("::", 1)[0] in present)
    whole, named = set(files), set(ids)
    # said when it was used, whatever file of the change was taken from the map's commit (issue 1494)
    later = {"since": since} if since and since != tmap["commit"] and is_ancestor(tmap["commit"], since, root) else {}
    return {"files": files, "tests": ids, "known": tmap["tests"], "commit": tmap["commit"], **later,
            "changed": [p for _, p in changed],
            "selected": sum(1 for t in tmap["tests"] if t in named or t.split("::", 1)[0] in whole),
            "needs": needs(files, ids, tmap, root)}


def _tops(path: Path) -> tuple[dict[str, tuple[str, ...]], frozenset, dict[str, tuple[Path, str]]] | None:
    """A test file's top-level code by name, decorators included (defs, classes, assignments' targets), its autouse
    fixtures, and the names it imports from other files under tests/, {local name: (their file, their name)}; None
    when it can't be read or doesn't parse. Kept while the file stays as it was: one test file is read once."""
    try:
        st = path.stat()
    except OSError:
        return None
    return _tops_of(path, st.st_mtime_ns, st.st_size)


@functools.lru_cache(maxsize=None)
def _tops_of(path: Path, mtime: int, size: int):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text)
    except (OSError, SyntaxError, ValueError, RecursionError):
        return None
    lines = text.splitlines(keepends=True)
    tops: dict[str, list[str]] = {}
    autouse, imports = set(), {}
    for node in tree.body:
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", ()))])
        code = "".join(lines[first - 1:node.end_lineno])
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tops.setdefault(node.name, []).append(code)
            if "autouse" in "".join(lines[first - 1:node.lineno]):
                autouse.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                for n in ast.walk(target):
                    if isinstance(n, ast.Name):
                        tops.setdefault(n.id, []).append(code)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("tests."):
            base = path
            while base.name != "tests" and base != base.parent:
                base = base.parent
            other = base.parent / (node.module.replace(".", "/") + ".py")
            for a in node.names:
                imports[a.asname or a.name] = (other, a.name)
    return {k: tuple(v) for k, v in tops.items()}, frozenset(autouse), imports


def used_code(path: Path, names: set[str]) -> str | None:
    """The code of the test file `path` that its tests `names` (their top-level names: a function, or a class) can
    run (issue 1218): their own, decorators included, the file's autouse fixtures and `pytestmark`, and every
    top-level def, class or assignment a name in that code names, followed in turn, into another file under tests/
    for a name imported from it. None when the file can't be read or doesn't parse."""
    read = _tops(path)
    if read is None:
        return None
    _, autouse, _ = read
    todo = [(path, n) for n in {*names, "pytestmark", *autouse}]
    seen: set[tuple[Path, str]] = set()
    out: list[str] = []
    while todo:
        where, name = todo.pop()
        if (where, name) in seen:
            continue
        seen.add((where, name))
        got = _tops(where)
        if got is None:
            continue
        tops, _, imports = got
        if name in imports:
            todo.append(imports[name])
        for code in tops.get(name, ()):
            out.append(code)
            todo.extend((where, w) for w in set(WORD.findall(code)) if (where, w) not in seen)
    return "\n".join(out)


def needs(files: list[str], ids: list[str], tmap: dict, root: Path = ROOT) -> list[str]:
    """What the selection needs past Python on Travis and GitHub Actions (issue 1218, carried by issue 1435; .travis.yml
    and .github/workflows/checks.yml): `node`, Node and the interface's
    packages, when a selected test file is under tests/ui/, or the code its selected tests can run (`used_code`; a
    file run whole, all of it) names node, npm or npx in quotes, `ui_dist`, vitest or `browsers`, or a selected test is
    a browser test or started a subprocess in extension/ (issue 1435: one handed ui/ is git's or the public export's
    copy, and ui's npm runs from tests/ui/); `chromium`, Playwright's browser, when that code names
    playwright, chromium or `browsers`, or a selected test is a browser test or ran a scope, under src/, tools/ or
    scripts/, whose code names sync_playwright or async_playwright, the browser's start. An empty list: the selection
    needs neither, and neither installs either."""
    whole = set(files)
    by_file: dict[str, set[str]] = {}
    for i in ids:
        path, _, rest = i.partition("::")
        by_file.setdefault(path, set()).add(rest.split("::", 1)[0].split("[", 1)[0])
    paths = whole | set(by_file)
    found: set[str] = set()
    for path in sorted(paths):
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if path in whole:                                  # all of it, and what it imports from tests/
            read = _tops(root / path)
            text += "\n" + (used_code(root / path, set(read[0]) | set(read[2])) or "" if read else "")
        else:
            used = used_code(root / path, by_file[path])
            text = text if used is None else used          # a file that doesn't parse: all of it
        if path.startswith("tests/ui/") or NODE_WORDS.search(text):
            found.add("node")
        if CHROMIUM_WORDS.search(text):
            found.add("chromium")
    if found == {"node", "chromium"}:
        return sorted(found)
    tests, named = tmap["tests"], set(ids)
    chosen = {i for i, t in enumerate(tests) if t in named or t.split("::", 1)[0] in whole}
    if chosen.intersection(tmap.get("browser") or ()):
        return ["chromium", "node"]
    if any(chosen.intersection(v) for k, v in tmap["under"].items() if k.split("/")[0] in NODE_FOLDERS):
        found.add("node")
    if "chromium" not in found:
        for code, scopes in (tmap.get("functions") or {}).items():
            try:
                text = (root / code).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if not code.endswith(".py") or "playwright" not in text:
                continue
            try:
                launch, _, at_import = _code_scopes().reading(_code_scopes().parse(text), LAUNCH, LAUNCH)
            except (SyntaxError, ValueError, RecursionError):
                launch, at_import = set(), True
            ran = beyond_import(tmap, code) if at_import else {i for n in launch for i in scopes.get(n, ())}
            if chosen.intersection(ran):
                found.add("chromium")
                break
    return sorted(found)


def fallback_changes(map_path: Path, root: Path = ROOT, since: str | None = None) -> list[str]:
    """The changed files when the selector says `all` (issue 1107): against `since` where given (issue 1435), else
    against the map's commit where the map can be read and its commit is here, else against the branch's merge base
    with origin/dev, else against HEAD."""
    bases = [since] if since else []
    try:
        bases.append(read_map(map_path)["commit"])
    except All:
        pass
    try:
        bases.append(git("merge-base", "HEAD", "origin/dev", root=root).strip())
    except All:
        pass
    bases.append("HEAD")
    for base in bases:
        try:
            return [p for _, p in changes(base, root)]
        except All:
            continue
    return []


def own_test_files(changed: list[str], root: Path = ROOT, always: bool = True) -> list[str]:
    """The fallback's files (issue 1107): each test file the change added or changed that still exists, the test file
    of each changed Python module outside tests/, `tests/test_<module>.py` where one exists (a package's __init__.py
    its folder's name), and tests/test_architecture.py, which must pass after every step (CLAUDE.md, rule 9), unless
    `always` is False."""
    found = {ALWAYS} if always else set()
    for path in changed:
        if is_test_file(path):
            found.add(path)
        elif path.endswith(".py") and not path.startswith("tests/"):
            parts = path[:-3].split("/")
            module = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
            found.add(f"tests/test_{module}.py")
    return sorted(f for f in found if (root / f).is_file())


def run_fallback(why: str, changed: list[str], left: str, root: Path = ROOT) -> int:
    """pytest -x -q -m '' on the change's own test files only, saying what it leaves to Travis (issue 1107)."""
    files = own_test_files(changed, root)
    print(f"select_tests: {why}: running only the test files the change added or changed and its modules' own test "
          f"files, {len(files)} of them: {', '.join(files)}", flush=True)
    print(f"select_tests: left to Travis: {left}", flush=True)
    return subprocess.run([*PYTEST, *files], cwd=root).returncode


def default_since(map_path: Path, root: Path = ROOT) -> str | None:
    """--run's `since` when none is given (issue 1435): the merge base of HEAD with origin/dev, where it is after the
    map's commit, so what dev merged since the night's map, which dev's checks already passed, isn't selected again.
    None where there is no map, no origin/dev or the merge base isn't after the map's commit."""
    try:
        commit = read_map(map_path)["commit"]
        base = git("merge-base", "HEAD", "origin/dev", root=root).strip()
    except All:
        return None
    return base if base and base != commit and is_ancestor(commit, base, root) else None


def run(chosen: dict, root: Path = ROOT, map_path: Path = MAP) -> int:
    """pytest -x -q -m '' on what was chosen, its exit status; never the whole suite (issue 1107): when the selector
    says `all`, or chose more than LIMIT tests, only the change's own test files run, and what is left goes to Travis."""
    if "all" in chosen:
        return run_fallback(f"all: {chosen['all']}", fallback_changes(map_path, root, chosen.get("since")),
                            "the whole suite, at the runner's merge into dev", root)
    selected = chosen.get("selected", len(chosen["tests"]))
    if selected > LIMIT:
        whole, named, files = set(own_test_files(chosen["changed"], root)), set(chosen["tests"]), set(chosen["files"])
        left = sum(1 for t in chosen["known"] if t.split("::", 1)[0] not in whole
                   and (t in named or t.split("::", 1)[0] in files))
        return run_fallback(f"{selected} tests selected, more than {LIMIT}", chosen["changed"],
                            f"the other {left} selected tests, at the runner's merge into dev", root)
    paths = sorted(set(chosen["files"]) | {t.split("::", 1)[0] for t in chosen["tests"]})
    against = (f"dev at {chosen['since'][:12]}, the map at {chosen['commit'][:12]}" if chosen.get("since")
               else f"the map at {chosen['commit'][:12]}")
    print(f"select_tests: {len(chosen['changed'])} changed files against {against}: "
          f"{len(chosen['tests'])} tests the map names, in {len(paths)} files, {len(chosen['files'])} of them whole",
          flush=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", prefix="select-tests-", delete=False) as f:
        json.dump({k: chosen[k] for k in ("files", "tests", "known")}, f)
    try:
        # one word, --select-from=<file>: pytest reads its options before it loads the conftest that adds this one, and
        # a file named apart from the option would count as a path to test, and move the rootdir
        return subprocess.run([*PYTEST, *paths, f"--select-from={f.name}"], cwd=root).returncode
    finally:
        os.unlink(f.name)


def expected(chosen: dict, times_path: Path) -> dict:
    """The choice with `expected_seconds` and `untimed`, from the times file (issue 883)."""
    times = _test_times()
    return {**chosen, **times.expected(chosen, times.read(times_path))}


def parse_shard(spec: str) -> tuple[int, int]:
    """`i/n`, the i-th of n shards, 1 <= i <= n (issue 1258); raises ValueError on anything else."""
    m = re.fullmatch(r"(\d+)/(\d+)", spec.strip())
    if not m or not 1 <= int(m[1]) <= int(m[2]):
        raise ValueError(f"a shard is i/n with 1 <= i <= n, not {spec!r}")
    return int(m[1]), int(m[2])


def selection_paths(chosen: dict | None, root: Path = ROOT) -> list[str]:
    """The test files a selection runs, whole or in part, sorted: its `files` and the files of its `tests`; with no
    selection (the whole suite), every test file under tests/ (issue 1258)."""
    if chosen is None:
        return sorted(test_files(root))
    return sorted(set(chosen.get("files") or []) | {t.split("::", 1)[0] for t in chosen.get("tests") or []})


def shard(paths: list[str], i: int, n: int) -> list[str]:
    """The i-th of n fixed, disjoint slices of `paths` that together cover it (issue 1258): the paths sorted, and every
    n-th from the i-th, so a shard holds the same files whatever order they came in, and the shards differ in size by
    one file at most."""
    return sorted(set(paths))[i - 1::n]


def print_shard(spec: str, selection: Path | None, root: Path = ROOT) -> int:
    """--shard: the shard's test files, one a line, from the selection's JSON (what .github/workflows/checks.yml unpacks
    from the runner's .runner/select.json.gz) or, with none, from every test file under tests/ (issue 1258)."""
    i, n = parse_shard(spec)
    chosen = json.loads(selection.read_text(encoding="utf-8")) if selection is not None else None
    for path in shard(selection_paths(chosen, root), i, n):
        print(path)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    ap.add_argument("--map", type=Path, default=MAP, help=f"the test map (default {MAP})")
    ap.add_argument("--run", action="store_true", help="run pytest -x -q -m '' on the selection, never the whole suite")
    ap.add_argument("--json", action="store_true", help="print the choice as JSON")
    ap.add_argument("--times", type=Path, default=TIMES, help=f"each test's seconds (default {TIMES})")
    ap.add_argument("--shard", metavar="I/N", help="print the I-th of N fixed slices of the test files of --selection, "
                                                   "or of every test file with none (issue 1258)")
    ap.add_argument("--selection", type=Path, help="with --shard: a selection's JSON, {files, tests, known}")
    ap.add_argument("--since", metavar="COMMIT", help="take the change against COMMIT, a commit after the map's, rather "
                                                      "than the map's own (issue 1435); --run's default is the merge "
                                                      "base with origin/dev where that is after the map's commit")
    args = ap.parse_args(argv)
    if args.shard:
        try:
            return print_shard(args.shard, args.selection)
        except ValueError as err:
            ap.error(str(err))
    since = args.since if args.since or not args.run else default_since(args.map)
    chosen = choose(args.map, since=since) if since else choose(args.map)
    if "all" in chosen and since:
        chosen["since"] = since
    if args.json:
        print(json.dumps(expected(chosen, args.times)))
        return 0
    if args.run:
        return run(chosen, map_path=args.map)
    if "all" in chosen:
        print("all")
        print(f"# {chosen['all']}", file=sys.stderr)
        return 0
    for line in chosen["files"] + [t for t in chosen["tests"] if t.split("::", 1)[0] not in chosen["files"]]:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
