"""
tools/select_tests.py, the tests a change needs from the test map (issue 680; docs/build-guide.md, Test selection): each
rule on a crafted map, over a scratch git repository whose changes the test makes, committed, unstaged and untracked;
`all` in each case the issue names; and --run handing pytest the selection and passing its exit status on. No network.
"""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("select_tests", ROOT / "tools" / "select_tests.py")
select_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(select_tests)

GITC = ["-c", "user.name=t", "-c", "user.email=t@t"]
TESTS = ["tests/test_architecture.py::test_x",       # 0
         "tests/test_db.py::test_a",                  # 1
         "tests/test_db.py::test_b",                  # 2
         "tests/test_api.py::test_c",                 # 3
         "tests/test_ui.py::test_d",                  # 4
         "tests/test_runner_x.py::test_e",            # 5
         "tests/test_prompt.py::test_f[one]"]         # 6
FILES = {"src/jobagent/db.py": "x = 1\n", "src/jobagent/api.py": "y = 1\n", "src/jobagent/llm.py": "z = 1\n",
         "src/jobagent/prompts/triage.md": "ask\n", "docs/architecture.md": "# design\n", "ui/src/main.tsx": "//\n",
         "data/companies.txt": "a\n", "tools/check_ledger.py": "\n", "scripts/runner.py": "\n",
         "tests/conftest.py": "\n", "tests/frozen_bank.py": "\n", "tests/test_db.py": "\n", "tests/test_api.py": "\n",
         "tests/test_runner_x.py": "\n", "tests/test_architecture.py": "\n", "tests/test_ui.py": "\n",
         "tests/test_prompt.py": "\n", "pyproject.toml": "\n", "ui/package-lock.json": "{}\n",
         "tools/select_tests.py": "\n"}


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


def a_map(root: Path, **over) -> dict:
    tmap = {"version": select_tests.MAP_VERSION, "commit": git(root, "rev-parse", "HEAD").strip(), "tests": TESTS,
            "ran": {"src/jobagent/db.py": [1, 2], "src/jobagent/api.py": [3], "src/jobagent/llm.py": [6],
                    "tests/test_runner_x.py": [3, 5], "tools/check_ledger.py": [2], "scripts/runner.py": [5]},
            "opened": {"docs/architecture.md": [0], "data/companies.txt": [2], "src/jobagent/prompts/triage.md": [3]},
            "listed": {"src/jobagent/prompts": [1]},
            "under": {"ui": [4]},
            "readers": {"src/jobagent/prompts/triage.md": ["src/jobagent/llm.py"]}}
    tmap.update(over)
    return tmap


def chosen(root: Path, tmap: dict | None = None, raw: str | None = None) -> dict:
    path = root.parent / "test-map.json"
    path.write_text(raw if raw is not None else json.dumps(tmap if tmap is not None else a_map(root)))
    return select_tests.choose(path, root)


def change(root: Path, name: str, text: str = "changed\n", commit: bool = False):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)
    if commit:
        git(root, "add", "-A")
        git(root, *GITC, "commit", "-q", "-m", f"change {name}")


def ran(c: dict) -> tuple[list, list]:
    assert "all" not in c, c
    return c["files"], c["tests"]


def test_nothing_changed_runs_only_the_architecture_test(repo):
    tmap = a_map(repo)
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py"], [])


def test_a_changed_python_file_runs_every_test_that_ran_a_line_of_it(repo):
    tmap = a_map(repo)
    change(repo, "src/jobagent/db.py", "x = 2\n", commit=True)                        # committed since the map
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py"], [TESTS[1], TESTS[2]])


def test_uncommitted_and_staged_changes_count(repo):
    tmap = a_map(repo)
    change(repo, "src/jobagent/api.py", "y = 2\n")                                   # unstaged
    change(repo, "tools/check_ledger.py", "# more\n")
    git(repo, "add", "tools/check_ledger.py")                                         # staged
    assert ran(chosen(repo, tmap))[1] == sorted([TESTS[2], TESTS[3]])


def test_a_changed_test_file_runs_itself_whole_and_the_tests_that_import_it(repo):
    tmap = a_map(repo)
    change(repo, "tests/test_runner_x.py", "def test_new(): pass\n")
    files, tests = ran(chosen(repo, tmap))
    assert files == ["tests/test_architecture.py", "tests/test_runner_x.py"]         # whole: a new test in it runs
    assert tests == sorted([TESTS[3], TESTS[5]])                                             # test_api ran a line of it


def test_a_new_test_file_runs_whole(repo):
    tmap = a_map(repo)
    change(repo, "tests/test_brand_new_680.py", "def test_n(): pass\n")             # untracked
    assert ran(chosen(repo, tmap))[0] == ["tests/test_architecture.py", "tests/test_brand_new_680.py"]


def test_a_removed_test_file_runs_nothing_of_its_own(repo):
    tmap = a_map(repo)
    (repo / "tests" / "test_db.py").unlink()
    files, tests = ran(chosen(repo, tmap))
    assert files == ["tests/test_architecture.py"] and tests == []                    # its own tests are gone


@pytest.mark.parametrize("name", ["tests/conftest.py", "tests/ui/conftest.py"])
def test_a_changed_conftest_runs_everything(repo, name):          # a helper under tests/ no longer does (issue 1251)
    tmap = a_map(repo)
    change(repo, name, "# shared\n")
    assert "all" in chosen(repo, tmap) and name in chosen(repo, tmap)["all"]


def test_a_changed_non_python_file_runs_every_test_that_opened_it(repo):
    tmap = a_map(repo)
    change(repo, "data/companies.txt")
    assert ran(chosen(repo, tmap))[1] == [TESTS[2]]


def test_a_file_read_by_a_module_runs_every_test_that_ran_that_module(repo):
    tmap = a_map(repo)
    change(repo, "src/jobagent/prompts/triage.md")
    assert ran(chosen(repo, tmap))[1] == sorted([TESTS[3], TESTS[6]])                       # opened it; ran llm.py, its reader


def test_a_file_under_a_folder_a_subprocess_ran_in_runs_that_test(repo):
    tmap = a_map(repo)
    change(repo, "ui/src/main.tsx", "// new\n")
    assert ran(chosen(repo, tmap))[1] == [TESTS[4]]


def test_a_file_added_to_a_listed_folder_runs_the_test_that_listed_it(repo):
    tmap = a_map(repo)
    change(repo, "src/jobagent/prompts/new_task.md")       # missing from the map: never all since issue 1251
    assert "all" not in chosen(repo, tmap)
    tmap["opened"]["src/jobagent/prompts/new_task.md"] = []    # once the map knows it, the listing test runs
    assert ran(chosen(repo, tmap))[1] == [TESTS[1]]
    tmap = a_map(repo, listed={"docs": [0, 3]})
    (repo / "src/jobagent/prompts/new_task.md").unlink()
    change(repo, "docs/new.md")
    assert ran(chosen(repo, tmap))[1] == sorted([TESTS[0], TESTS[3]])


def test_the_architecture_test_always_runs(repo):
    tmap = a_map(repo)
    change(repo, "data/companies.txt")
    assert "tests/test_architecture.py" in ran(chosen(repo, tmap))[0]


def test_no_map_runs_everything(repo):
    c = select_tests.choose(repo.parent / "no-such-map.json", repo)
    assert c["all"].startswith("there is no test map")


@pytest.mark.parametrize("raw", ["{not json", "[]", json.dumps({"version": 99, "commit": "x"}),
                                 json.dumps({"version": 1, "commit": "abc", "tests": []})])
def test_an_unreadable_map_runs_everything(repo, raw):
    assert "all" in chosen(repo, raw=raw)


def test_a_map_whose_commit_is_not_here_runs_everything(repo):
    c = chosen(repo, a_map(repo, commit="0" * 40))
    assert "isn't in this repository" in c["all"]


@pytest.mark.parametrize("name", ["scripts/new.sh", "src/jobagent/prompts/unmapped.md"])
def test_a_changed_or_new_file_under_src_tools_or_scripts_missing_from_the_map_no_longer_runs_everything(repo, name):
    # since issue 1251 it selects the tests naming its stem (tests/test_select_tests.py)
    tmap = a_map(repo)
    change(repo, name)
    assert "all" not in chosen(repo, tmap)


def test_a_file_outside_src_tools_and_scripts_missing_from_the_map_runs_only_the_architecture_test(repo):
    tmap = a_map(repo)
    change(repo, "docs/console/notes.md")
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py"], [])


@pytest.mark.parametrize("name", ["pyproject.toml", "tests/coverage_map.py"])
def test_pyproject_or_the_maps_plugin_runs_everything(repo, name):     # a lock file or the selector no longer (#1251)
    tmap = a_map(repo)
    change(repo, name, "changed\n")
    assert chosen(repo, tmap)["all"] == f"{name} changed"


def test_run_hands_pytest_the_selection_and_passes_its_exit_status_on(repo, monkeypatch, capsys):
    tmap = a_map(repo)
    change(repo, "src/jobagent/db.py", "x = 3\n")
    seen = repo.parent / "pytest-args.json"
    stand_in = ("import json, sys; args = sys.argv[1:]; "
                "json.dump({'args': args, 'chosen': json.load(open(args[-1].split('=', 1)[1]))}, "
                f"open({str(seen)!r}, 'w')); sys.exit(3)")
    monkeypatch.setattr(select_tests, "PYTEST", [sys.executable, "-c", stand_in, "-x", "-q", "-m", ""])
    c = chosen(repo, tmap)
    assert select_tests.run(c, repo) == 3                                               # pytest's own status
    got = json.loads(seen.read_text())
    assert got["args"][:3] == ["-x", "-q", "-m"] and got["args"][3] == ""
    assert got["args"][4:-1] == ["tests/test_architecture.py", "tests/test_db.py"]
    assert got["args"][-1].startswith("--select-from=")                               # one word: never a path to test
    assert got["chosen"] == {"files": ["tests/test_architecture.py"], "tests": [TESTS[1], TESTS[2]], "known": TESTS}
    assert not Path(got["args"][-1].split("=", 1)[1]).exists()                        # the selection file is gone
    assert "2 tests the map names, in 2 files" in capsys.readouterr().out


def test_the_real_command_is_the_full_suites(repo):
    assert select_tests.PYTEST[1:] == ["-m", "pytest", "-x", "-q", "-m", ""]


def test_without_run_it_prints_the_tests_or_all(repo, monkeypatch, capsys):
    tmap = a_map(repo)
    path = repo.parent / "test-map.json"
    path.write_text(json.dumps(tmap))
    change(repo, "src/jobagent/db.py", "x = 4\n")
    monkeypatch.setattr(select_tests, "ROOT", repo)
    monkeypatch.setattr(select_tests, "choose", lambda p, root=repo, real=select_tests.choose: real(p, repo))
    assert select_tests.main(["--map", str(path)]) == 0
    assert capsys.readouterr().out.splitlines() == ["tests/test_architecture.py", TESTS[1], TESTS[2]]
    assert select_tests.main(["--map", str(repo.parent / "none.json")]) == 0
    assert capsys.readouterr().out == "all\n"
