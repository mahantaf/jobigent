"""
Test selection by function misses an added override (issue 937; docs/build-guide.md, Test selection): on a recorded map
and two recorded versions of a file in a scratch git repository, tools/select_tests.py selects every test that ran a
class when the class gains a method, every test that ran the module when a new top-level def shadows a name the module
reads, and the tests that ran a function when a def nested in it is added, removed or changed. No network.
"""

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.cases import over

ROOT = Path(__file__).resolve().parents[1]
GITC = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


code_scopes = load("code_scopes")
select_tests = load("select_tests")

# the reviewer's reproduction in #905, and a shadowed import, in one recorded file
OLD = '''"""Shapes."""
from os.path import join


class A:
    def f(self):
        return 1

    def g(self):
        return self.f()


class B(A):
    def h(self):
        return self.g()


class Empty(A):
    pass


def where(name):
    return join("/tmp", name)


def outer(x):
    def inner():
        return x + 1
    return inner()


def other():
    return 0
'''

PATH = "src/jobagent/shapes.py"
TESTS = ["tests/test_architecture.py::test_x",       # 0
         "tests/test_shapes.py::test_a",             # 1, ran A.f and A.g
         "tests/test_shapes.py::test_b",             # 2, ran B.h, A.g, A.f
         "tests/test_shapes.py::test_where",         # 3, ran where
         "tests/test_shapes.py::test_outer",         # 4, ran outer and outer.inner
         "tests/test_shapes.py::test_other",         # 5, ran other
         "tests/test_shapes.py::test_import"]        # 6, only imported the module
FUNCTIONS = {"<module>": [1, 2, 3, 4, 5, 6], "A": [6], "A.f": [1, 2], "A.g": [1, 2], "B": [6], "B.h": [2],
             "Empty": [6], "where": [3], "outer": [4], "outer.inner": [4], "other": [5]}


def edit(text: str, old: str, new: str) -> str:
    assert old in text
    return text.replace(old, new)


def git(cwd, *a) -> str:
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def mapped_repo(tmp_path_factory):
    """The repository at the map's commit, made once for the file (issue 1562)."""
    root = tmp_path_factory.mktemp("mapped") / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "dev")
    for name, text in {PATH: OLD, "tests/test_architecture.py": "\n", "tests/test_shapes.py": "\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    git(root, *GITC, "commit", "-q", "-m", "mapped")
    return root


@pytest.fixture
def repo(mapped_repo, tmp_path):
    """The test's own copy of it, to change."""
    return shutil.copytree(mapped_repo, tmp_path / "repo")


def chosen(root: Path, text: str) -> list[str]:
    (root / PATH).write_text(text)
    tmap = {"version": select_tests.MAP_VERSION, "commit": git(root, "rev-parse", "HEAD").strip(), "tests": TESTS,
            "ran": {PATH: list(range(1, 7))}, "opened": {}, "listed": {}, "under": {}, "readers": {},
            "functions": {PATH: FUNCTIONS}, "browser": []}
    path = root.parent / "test-map.json"
    path.write_text(json.dumps(tmap))
    c = select_tests.choose(path, root)
    assert "all" not in c, c
    return c["tests"]


OVERRIDE = edit(OLD, "        return self.g()\n", "        return self.g()\n\n    def f(self):\n        return 2\n")


def test_an_added_override_runs_every_test_that_ran_the_class(repo):
    assert code_scopes.compare(OLD, OVERRIDE) == {"B", "B.h"}
    assert chosen(repo, OVERRIDE) == [TESTS[2], TESTS[6]]


def test_a_new_method_on_a_class_with_no_function_runs_the_file(repo):
    new = edit(OLD, "class Empty(A):\n    pass\n", "class Empty(A):\n    def f(self):\n        return 3\n")
    assert code_scopes.compare(OLD, new) is None
    assert chosen(repo, new) == sorted(TESTS[1:7])


@pytest.mark.parametrize("added", [
    "def join(*parts):\n    return 'x'\n",            # an imported name
    "def open(path):\n    return None\n",             # a builtin
    "def __getattr__(name):\n    return 1\n",         # a module dunder
])
def test_a_shadowing_def_runs_every_test_that_ran_the_module(repo, added):
    new = OLD + "\n\n" + added
    assert code_scopes.compare(OLD, new) is None
    assert chosen(repo, new) == sorted(TESTS[1:7])


@over("before, added", [
    ("LIMIT = 3\n", "def LIMIT():\n    return 4\n"),                         # a module name
    ("import os.path as p\n", "def p():\n    return 4\n"),                  # an import's alias
    ("from os import *\n", "def getcwd():\n    return 4\n"),                # a star import
    ("def fn():\n    global seen\n    seen = 1\n", "def seen():\n    return 4\n"),   # a global
])
def test_a_def_shadowing_any_module_binding_selects_by_file(before, added):
    old = OLD + "\n" + before
    assert code_scopes.compare(old, old + "\n\n" + added) is None


def test_a_new_top_level_def_with_a_fresh_name_still_runs_nothing(repo):
    new = OLD + "\n\ndef fresh():\n    return 1\n"
    assert code_scopes.compare(OLD, new) == set()
    assert chosen(repo, new) == []


@pytest.mark.parametrize("new", [
    edit(OLD, "        return x + 1\n", "        return x + 2\n"),                                          # changed
    edit(OLD, "    return inner()\n", "    def spare():\n        return 0\n    return inner()\n"),        # added
    edit(OLD, "    def inner():\n        return x + 1\n    return inner()\n", "    return x + 1\n"),       # removed
])
def test_a_nested_def_added_removed_or_changed_runs_the_tests_that_ran_its_function(repo, new):
    assert "outer" in code_scopes.compare(OLD, new)
    assert chosen(repo, new) == [TESTS[4]]
