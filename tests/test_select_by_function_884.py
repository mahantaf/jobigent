"""
The test map by function and the browser rule (issue 884; docs/build-guide.md, Test selection): tools/code_scopes.py
reads a file's scopes and compares two versions of it; tests/coverage_map.py gives each line of a coverage data file
to its scope; tools/select_tests.py, on a recorded map and two recorded versions of a file in a scratch git repository,
selects a changed method's tests, a removed function's, nothing for a new function, and every test that ran the file
for a changed import; a browser test, untraced, is selected by its rule; an update keeps both. No network.
"""

import importlib.util
import json
import shutil
import subprocess
import types
from pathlib import Path

import pytest

from tests import coverage_map
from tests.cases import over

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


code_scopes = load("code_scopes")
select_tests = load("select_tests")

# two recorded versions of one file
OLD = '''"""A module."""
import json

LIMIT = 3


def parse(text):
    return json.loads(text)


def gone(x):
    return x * 2


class Store:
    kind = "store"

    def put(self, key, value):
        self.data = {key: value}
        return self.data

    def get(self, key):
        def fallback():
            return None
        return self.data.get(key, fallback())


@register
def hooked():
    return LIMIT
'''


def edit(text: str, old: str, new: str) -> str:
    assert old in text
    return text.replace(old, new)


# ---------------------------------------------------------------- tools/code_scopes.py

def test_each_line_goes_to_the_innermost_body_holding_it_and_a_def_line_to_its_parent():
    table = code_scopes.table(OLD)
    line = {text.strip(): n for n, text in enumerate(OLD.splitlines(), 1) if text.strip()}
    assert table[line["import json"]] == table[line["LIMIT = 3"]] == "<module>"
    assert table[line["def parse(text):"]] == "<module>"             # runs as the module is imported
    assert table[line["return json.loads(text)"]] == "parse"
    assert table[line['kind = "store"']] == "Store"
    assert table[line["def put(self, key, value):"]] == "Store"
    assert table[line["self.data = {key: value}"]] == "Store.put"
    assert table[line["def fallback():"]] == "Store.get"
    assert table[line["return None"]] == "Store.get.fallback"
    assert table[line["@register"]] == "<module>"
    assert table[line["return LIMIT"]] == "hooked"

@over("new, says", [
    (OLD, set()),
    (edit(OLD, "self.data = {key: value}", "self.data = {key: [value]}"), {"Store.put"}),        # a changed method
    (edit(OLD, "def gone(x):\n    return x * 2\n\n\n", ""), {"gone"}),                          # a removed function
    (OLD + "\n\ndef fresh():\n    return 1\n", set()),                                            # a new function
    (edit(OLD, "return None", "return 0"), {"Store.get", "Store.get.fallback"}),                   # a nested one
    (edit(OLD, "def parse(text):", "def parse(text, strict=False):"), {"parse"}),                  # its signature
    (edit(OLD, "    return json.loads(text)", "    # read it\n    return json.loads(text)"), set()),  # a comment
    (edit(OLD, "def gone(x):\n    return x * 2\n\n\n", "") + "\n\ndef gone(x):\n    return x * 2\n", set()),  # moved
    (edit(OLD, "import json", "import json, os"), None),                                          # a changed import
    (edit(OLD, "LIMIT = 3", "LIMIT = 4"), None),                                                  # a constant
    (edit(OLD, '    kind = "store"', '    kind = "shelf"'), None),                                # a class body
    (edit(OLD, "@register", "@register_twice"), None),                                            # a decorator
    (OLD + "\n\nclass Fresh:\n    pass\n", None),                                                 # a new class body
    (OLD + "\ndef broken(:\n", None),                                                             # no parse
])
def test_compare_names_what_changed_or_none_for_the_module(new, says):
    assert code_scopes.compare(OLD, new) == says


# ---------------------------------------------------------------- the map: each line of a coverage file to its scope

def test_functions_come_from_a_recorded_coverage_file_and_the_source(tmp_path):
    from coverage import CoverageData

    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    source = root / "src" / "store.py"
    source.write_text(OLD)
    (root / "tests").mkdir()
    (root / "tests" / "test_x.py").write_text("def test_x(): pass\n")
    line = {text.strip(): n for n, text in enumerate(OLD.splitlines(), 1) if text.strip()}
    data = CoverageData(basename=str(tmp_path / ".coverage"))
    recorded = {
        "module:tests/test_x.py": [line["import json"], line["LIMIT = 3"], line["def parse(text):"]],
        "tests/test_x.py::test_put|run": [line["self.data = {key: value}"], line["return self.data"]],
        "tests/test_x.py::test_get|setup": [line["def fallback():"]],
        "tests/test_x.py::test_get|run": [line["return None"]],
    }
    for context, lines in recorded.items():
        data.set_context(context)
        data.add_lines({str(source): lines})
    data.set_context("tests/test_x.py::test_x|run")
    data.add_lines({str(root / "tests" / "test_x.py"): [1]})
    data.write()

    cov = types.SimpleNamespace(get_data=lambda: data)
    plugin = types.SimpleNamespace(cov_controller=types.SimpleNamespace(cov=cov))
    mapper = coverage_map.Mapper.__new__(coverage_map.Mapper)
    mapper.root = str(root)
    mapper.config = types.SimpleNamespace(pluginmanager=types.SimpleNamespace(getplugin=lambda name: plugin))
    ran, functions = mapper.ran_by_context()
    assert ran["tests/test_x.py::test_put"] == {"src/store.py"}
    assert ran["tests/test_x.py::test_x"] == {"tests/test_x.py"}
    assert functions["module:tests/test_x.py"] == {("src/store.py", "<module>")}
    assert functions["tests/test_x.py::test_put"] == {("src/store.py", "Store.put")}
    assert functions["tests/test_x.py::test_get"] == {("src/store.py", "Store.get"), ("src/store.py", "Store.get.fallback")}
    assert "tests/test_x.py::test_x" not in functions                 # tests/ keeps today's rules: no functions


def test_the_map_keeps_each_function_s_tests_and_the_browser_tests():
    by_test = {"tests/test_a.py::t1": {"ran": {"src/m.py"}, "functions": {("src/m.py", "f"), ("src/m.py", "<module>")}},
               "tests/test_a.py::t2": {"ran": {"src/m.py"}, "functions": {("src/m.py", "<module>")}},
               "tests/ui/test_b.py::t3": {"opened": {"ui/sample/x.json"}}}
    tmap = coverage_map.indexed(by_test, {}, {"tests/ui/test_b.py::t3"})
    assert tmap["functions"] == {"src/m.py": {"<module>": [0, 1], "f": [0]}}
    assert tmap["browser"] == [2]
    assert coverage_map.entries(tmap)["tests/test_a.py::t1"]["functions"] == by_test["tests/test_a.py::t1"]["functions"]


def test_an_update_keeps_the_kept_tests_functions_and_browser_marks(tmp_path):
    for f in ("tests/test_a.py", "tests/ui/test_b.py", "src/m.py"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("")

    def a_map(commit, by_test, browser):
        return {"version": coverage_map.MAP_VERSION, "commit": commit, "made": "2026-12-01T00:00:00Z",
                "full": "2026-12-01T00:00:00Z", **coverage_map.indexed(by_test, {}, browser)}

    old = a_map("a" * 40, {"tests/test_a.py::t1": {"ran": {"src/m.py"}, "functions": {("src/m.py", "f")}},
                           "tests/test_a.py::t2": {"ran": {"src/m.py"}, "functions": {("src/m.py", "g")}},
                           "tests/ui/test_b.py::t3": {"opened": {"ui/x"}}}, {"tests/ui/test_b.py::t3"})
    new = a_map("b" * 40, {"tests/test_a.py::t2": {"ran": {"src/m.py"}, "functions": {("src/m.py", "h")}}}, set())
    chosen = {"files": [], "tests": ["tests/test_a.py::t2"], "known": old["tests"], "commit": "a" * 40}
    merged = coverage_map.update(old, new, chosen, tmp_path)
    assert merged["functions"] == {"src/m.py": {"f": [0], "h": [1]}}
    assert coverage_map.browser_tests(merged) == {"tests/ui/test_b.py::t3"}


# ---------------------------------------------------------------- the selector on a recorded map

GITC = ["-c", "user.name=t", "-c", "user.email=t@t"]
TESTS = ["tests/test_architecture.py::test_x",          # 0
         "tests/test_store.py::test_put",                # 1
         "tests/test_store.py::test_get",                # 2
         "tests/test_store.py::test_gone",               # 3
         "tests/test_other.py::test_parse",              # 4
         "tests/ui/test_page.py::test_page"]             # 5, a browser test
FILES = {"src/jobagent/store.py": OLD, "src/jobagent/api.py": "app = 1\n", "src/jobagent/contract.py": "c = 1\n",
         "src/jobagent/db.py": "def connect():\n    return 1\n", "ui/src/main.tsx": "//\n", "static/console.html": "x\n",
         "extension/form.js": "//\n", "ui/sample/tonight.json": "{}\n", "docs/notes.md": "n\n",
         "tests/test_architecture.py": "\n", "tests/test_store.py": "\n", "tests/test_other.py": "\n",
         "tests/ui/test_page.py": "\n"}


def git(cwd, *a) -> str:
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def mapped_repo(tmp_path_factory):
    """The repository at the map's commit, made once for the file (issue 1562)."""
    root = tmp_path_factory.mktemp("mapped") / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "dev")
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    git(root, *GITC, "commit", "-q", "-m", "mapped")
    return root


@pytest.fixture
def repo(mapped_repo, tmp_path):
    """The test's own copy of it, to change."""
    return shutil.copytree(mapped_repo, tmp_path / "repo")


def a_map(root: Path) -> dict:
    return {"version": select_tests.MAP_VERSION, "commit": git(root, "rev-parse", "HEAD").strip(), "tests": TESTS,
            "ran": {"src/jobagent/store.py": [1, 2, 3, 4], "src/jobagent/db.py": [1, 4]},
            "opened": {"ui/sample/tonight.json": [5], "docs/notes.md": [5]},
            "listed": {}, "under": {}, "readers": {},
            "functions": {"src/jobagent/store.py": {"<module>": [1, 2, 3, 4], "Store.put": [1], "Store.get": [2],
                                                    "Store.get.fallback": [2], "gone": [3], "parse": [4]},
                          "src/jobagent/db.py": {"<module>": [1, 4], "connect": [4]}},
            "browser": [5]}


def chosen(root: Path) -> dict:
    path = root.parent / "test-map.json"
    path.write_text(json.dumps(a_map(root)))
    c = select_tests.choose(path, root)
    assert "all" not in c, c
    return c


def write(root: Path, name: str, text: str):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)


def store(root: Path, text: str):
    write(root, "src/jobagent/store.py", text)


def test_a_changed_method_runs_the_tests_that_ran_it(repo):
    store(repo, edit(OLD, "self.data = {key: value}", "self.data = {key: [value]}"))
    assert chosen(repo)["tests"] == [TESTS[1]]


def test_a_removed_function_runs_the_tests_that_ran_it(repo):
    store(repo, edit(OLD, "def gone(x):\n    return x * 2\n\n\n", ""))
    assert chosen(repo)["tests"] == [TESTS[3]]
def test_a_new_function_runs_nothing_by_itself(repo):
    store(repo, OLD + "\n\ndef fresh():\n    return 1\n")
    c = chosen(repo)
    assert c["files"] == ["tests/test_architecture.py"] and c["tests"] == []


def test_a_changed_import_runs_every_test_that_ran_the_file(repo):
    store(repo, edit(OLD, "import json", "import json\nimport os"))
    assert chosen(repo)["tests"] == sorted(TESTS[1:5])


def test_a_file_that_doesn_t_parse_runs_every_test_that_ran_it(repo):
    store(repo, OLD + "\ndef broken(:\n")
    assert chosen(repo)["tests"] == sorted(TESTS[1:5])


def test_a_committed_change_is_compared_with_the_map_s_commit(repo):
    (repo.parent / "test-map.json").write_text(json.dumps(a_map(repo)))          # the map, then the commit
    store(repo, edit(OLD, "return None", "return 0"))
    git(repo, "add", "-A")
    git(repo, *GITC, "commit", "-q", "-m", "fallback")
    assert select_tests.choose(repo.parent / "test-map.json", repo)["tests"] == [TESTS[2]]


def test_a_map_with_no_functions_for_a_file_runs_it_by_file(repo):
    tmap = a_map(repo)
    del tmap["functions"]["src/jobagent/db.py"]
    (repo.parent / "test-map.json").write_text(json.dumps(tmap))
    write(repo, "src/jobagent/db.py", "def connect():\n    return 2\n")
    assert select_tests.choose(repo.parent / "test-map.json", repo)["tests"] == sorted([TESTS[1], TESTS[4]])


def test_a_change_to_the_function_scopes_reader_no_longer_runs_everything(repo):
    # issue 1251: only a conftest.py, pyproject.toml and tests/coverage_map.py select all
    write(repo, "tools/code_scopes.py", "x = 1\n")
    (repo.parent / "test-map.json").write_text(json.dumps(a_map(repo)))
    assert "all" not in select_tests.choose(repo.parent / "test-map.json", repo)


def test_a_version_1_map_is_not_read(repo):
    tmap = {**a_map(repo), "version": 1}
    (repo.parent / "test-map.json").write_text(json.dumps(tmap))
    assert "isn't one this selector reads" in select_tests.choose(repo.parent / "test-map.json", repo)["all"]


# ---------------------------------------------------------------- the browser rule

@pytest.mark.parametrize("name", ["ui/src/main.tsx", "static/console.html", "extension/form.js",
                                  "src/jobagent/api.py", "src/jobagent/contract.py", "ui/sample/tonight.json",
                                  "docs/notes.md"])
def test_a_browser_test_runs_on_its_rule(repo, name):
    write(repo, name, (repo / name).read_text() + "# more\n" if name.endswith(".py") else "changed\n")
    assert TESTS[5] in chosen(repo)["tests"]


def test_a_browser_test_runs_when_its_own_file_changed(repo):
    write(repo, "tests/ui/test_page.py", "def test_page(): pass\n")
    assert "tests/ui/test_page.py" in chosen(repo)["files"]


def test_a_browser_test_doesn_t_run_for_other_python_code(repo):
    write(repo, "src/jobagent/db.py", "import os\n\ndef connect():\n    return 1\n")
    c = chosen(repo)
    # TESTS[1] only imported db.py, its module code: an import-only dependency runs nothing (issue 1218)
    assert c["tests"] == [TESTS[4]] and TESTS[5] not in c["tests"]


# ---------------------------------------------------------------- tests/ui/conftest.py marks the browser tests

def test_a_test_using_browsers_is_marked_browser_and_paused_under_the_map(pytestconfig, monkeypatch):
    spec = importlib.util.spec_from_file_location("ui_conftest_884", ROOT / "tests" / "ui" / "conftest.py")
    ui_conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ui_conftest)
    ui_conftest.pytest_configure(pytestconfig)                         # the mark registered, as pytest does
    assert any(m.startswith("browser:") for m in pytestconfig.getini("markers"))

    class Item:
        def __init__(self, names):
            self.fixturenames, self.marks = names, []

        def add_marker(self, mark):
            self.marks.append(mark)

        def get_closest_marker(self, name):
            return next((m for m in self.marks if getattr(m, "name", None) == name), None)

    browser, plain = Item(["harness", "browsers", "ui_dist"]), Item(["ui_dist"])
    ui_conftest.pytest_collection_modifyitems(None, [browser, plain])
    assert coverage_map.is_browser(browser) and not coverage_map.is_browser(plain)

    calls = []
    tracer = types.SimpleNamespace(stop=lambda: calls.append("stop"), start=lambda: calls.append("start"))
    other = types.SimpleNamespace(stop=lambda: calls.append("other stop"), start=lambda: calls.append("other start"))
    cov = types.SimpleNamespace(_collector=types.SimpleNamespace(tracers=[tracer, other]), _started=True)
    monkeypatch.setattr(coverage_map.sys, "gettrace", lambda: tracer)       # this thread's: never the run's own
    monkeypatch.setattr(coverage_map.sys, "settrace", lambda f: calls.append(("settrace", f)))
    assert coverage_map.pause(cov) is tracer
    coverage_map.resume(tracer)
    assert calls == ["stop", ("settrace", None), "start"]                 # only this thread's tracer, back again
    assert coverage_map.pause(types.SimpleNamespace(_collector=cov._collector, _started=False)) is None
    assert coverage_map.pause(None) is None
    monkeypatch.setattr(coverage_map.sys, "gettrace", lambda: None)
    assert coverage_map.pause(cov) is None
