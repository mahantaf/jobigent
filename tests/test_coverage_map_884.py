"""
The test map by function, made for real (issue 884; docs/build-guide.md, Test selection): a tiny tree in a scratch git
repository, mapped as the runner maps the suite on two xdist workers, keeps for each function of its src/ module the
tests that ran it; a test marked `browser` runs with coverage paused, has no `ran` and no `functions` though it called
the module, keeps what it opened, is marked `browser` in the map, and passes; a module fixture set up under it is traced
for the test after it that shares it; that test is traced again; and the selector, given a changed method of that tree, runs only the test that ran it. Slow: each run is a real
pytest. No network.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.slow

CONFTEST = f"""
import importlib.util, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
spec = importlib.util.spec_from_file_location("coverage_map", {str(ROOT / "tests" / "coverage_map.py")!r})
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)

def pytest_addoption(parser):
    cm.addoption(parser)

def pytest_configure(config):
    config.addinivalue_line("markers", "browser: a browser test")
    cm.configure(config, Path(__file__).resolve().parents[1])
"""

MOD = """
LIMIT = 3


def double(x):
    return 2 * x


def triple(x):
    return 3 * x


class Box:
    kind = "box"

    def put(self, x):
        self.x = x
        return self.x
"""

TEST_ONE = """
from pathlib import Path

import pytest

from tiny import mod

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def shared():
    return mod.double(5)


def test_a_double():
    assert mod.double(2) == 4


def test_b_put():
    assert mod.Box().put(1) == 1


@pytest.mark.browser
def test_c_browser(shared):
    assert mod.triple(1) == 3
    assert (ROOT / "data" / "page.txt").read_text() == "page\\n"


def test_d_after_the_browser(shared):
    assert mod.triple(2) == 6 and shared == 10
"""

FILES = {"tests/conftest.py": CONFTEST, "tests/test_one.py": TEST_ONE, "src/tiny/__init__.py": "",
         ".gitignore": "__pycache__/\n.coverage*\n",
         "src/tiny/mod.py": MOD, "data/page.txt": "page\n", "pytest.ini": "[pytest]\ntestpaths = tests\n"}
FLAGS = ["-q", "-m", "", "--cov=src", "--cov=tests", "--cov-context=test", "--cov-report=", "-p", "no:cacheprovider"]


def git(cwd, *a) -> str:
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(scope="module")
def mapped(tmp_path_factory):
    base = tmp_path_factory.mktemp("map884")
    root = base / "tiny"
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(base, "init", "-q", str(root))
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "tiny")
    out = base / "test-map.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_", "COVERAGE"))}
    done = subprocess.run([sys.executable, "-m", "pytest", *FLAGS, "-n", "2", "--dist", "loadfile",
                           "--times", str(base / "times.json"), "--map", str(out)],
                          cwd=root, env=env, capture_output=True, text=True, timeout=300)
    yield {"root": root, "out": out, "done": done, "base": base}
    shutil.rmtree(base, ignore_errors=True)


def ids(tmap: dict, indices) -> set[str]:
    return {tmap["tests"][i].split("::")[1] for i in indices or ()}


def test_the_map_keeps_each_function_s_tests(mapped):
    assert mapped["done"].returncode == 0, mapped["done"].stdout[-3000:] + mapped["done"].stderr[-2000:]
    tmap = json.loads(mapped["out"].read_text())
    assert tmap["version"] == 2
    scopes = tmap["functions"]["src/tiny/mod.py"]
    # `shared`, set up under the browser test, is traced while it sets up: the traced test sharing it has `double`
    assert ids(tmap, scopes["double"]) == {"test_a_double", "test_d_after_the_browser"}
    assert ids(tmap, scopes["Box.put"]) == {"test_b_put"}
    assert ids(tmap, scopes["triple"]) == {"test_d_after_the_browser"}      # traced again after the browser test
    assert ids(tmap, scopes["<module>"]) == {"test_a_double", "test_b_put", "test_d_after_the_browser"}
    assert "tests/test_one.py" not in tmap["functions"]                     # tests/ keeps today's rules


def test_a_browser_test_is_untraced_and_marked(mapped):
    tmap = json.loads(mapped["out"].read_text())
    assert ids(tmap, tmap["browser"]) == {"test_c_browser"}
    assert not any("test_c_browser" in ids(tmap, v) for v in tmap["ran"].values())
    assert not any("test_c_browser" in ids(tmap, v) for names in tmap["functions"].values() for v in names.values())
    assert "test_c_browser" in ids(tmap, tmap["opened"]["data/page.txt"])     # what it opened is kept
    assert "4 passed" in mapped["done"].stdout


def test_the_selector_runs_only_the_changed_method_s_test(mapped):
    root = mapped["root"]
    (root / "src" / "tiny" / "mod.py").write_text(MOD.replace("self.x = x", "self.x = [x]"))
    spec = importlib.util.spec_from_file_location("select_tests_884", ROOT / "tools" / "select_tests.py")
    select_tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(select_tests)
    try:
        chosen = select_tests.choose(mapped["out"], root)
    finally:
        (root / "src" / "tiny" / "mod.py").write_text(MOD)
    assert "all" not in chosen, chosen
    assert chosen["tests"] == ["tests/test_one.py::test_b_put"] and chosen["selected"] == 1
