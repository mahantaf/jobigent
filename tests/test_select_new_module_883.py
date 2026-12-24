"""
A new module no longer runs everything (issue 883; docs/build-guide.md, Test selection): a changed or new Python file
under src/, tools/ or scripts/ that the map lacks selects the tests the other changed files select, every test file that
imports it by its dotted name or names its file, and tests/test_architecture.py; `all` stays for a conftest.py,
pyproject.toml and tests/coverage_map.py (issue 1251). On tests/test_select_tests_680.py's recorded map, over its scratch
git repository. No network.
"""

import pytest

from tests.test_select_tests_680 import a_map, change, chosen, mapped_repo, ran, repo   # noqa: F401  (repo: the fixture, and what it copies)

IMPORTERS = {
    "tests/test_mindset_a.py": "from jobagent import mindset\n\ndef test_a(): pass\n",
    "tests/test_mindset_b.py": "import jobagent.mindset as m\n\ndef test_b(): pass\n",
    "tests/test_mindset_c.py": "from jobagent.mindset import judge\n\ndef test_c(): pass\n",
    "tests/test_mindset_d.py": "from jobagent import (\n    db,\n    mindset,\n)\n\ndef test_d(): pass\n",
    "tests/test_mindset_e.py": "SRC = 'src/jobagent/mindset.py'\n\ndef test_e(): pass\n",
    "tests/ui/test_mindset_f.py": "P = ROOT / 'src' / 'jobagent' / \"mindset.py\"\n\ndef test_f(): pass\n",
}
BYSTANDERS = {
    "tests/test_mindsets_x.py": "from jobagent import mindsets\n\ndef test_x(): pass\n",          # another module
    "tests/test_mindset_y.py": "from jobagent.agents import mindset_view\n\ndef test_y(): pass\n",
    "tests/test_mindset_z.py": "# the mindset writer, in words only\n\ndef test_z(): pass\n",
}


def commit_tests(repo, files: dict):
    for name, text in files.items():
        change(repo, name, text)
    change(repo, "README", "x\n", commit=True)


def test_a_new_module_selects_the_test_files_that_import_or_name_it(repo):
    commit_tests(repo, {**IMPORTERS, **BYSTANDERS})
    tmap = a_map(repo)
    change(repo, "src/jobagent/mindset.py", "def judge(): pass\n")                 # new, untracked
    files, ids = ran(chosen(repo, tmap))
    assert files == sorted(["tests/test_architecture.py", *IMPORTERS])
    assert ids == []


def test_with_another_changed_file_it_adds_that_files_tests_too(repo):
    commit_tests(repo, IMPORTERS)
    tmap = a_map(repo)
    change(repo, "src/jobagent/mindset.py", "def judge(): pass\n")
    change(repo, "src/jobagent/db.py", "x = 2\n")                                  # ran by tests 1 and 2
    files, ids = ran(chosen(repo, tmap))
    assert files == sorted(["tests/test_architecture.py", *IMPORTERS])
    assert ids == ["tests/test_db.py::test_a", "tests/test_db.py::test_b"]


def test_a_changed_module_no_test_ran_is_treated_the_same(repo):
    """src/jobagent/cli.py, committed with the map but in no test's record: once it changes, the files that name it."""
    commit_tests(repo, {"tests/test_cli_x.py": "from jobagent.cli import main\n\ndef test_x(): pass\n",
                        "src/jobagent/cli.py": "def main(): pass\n"})
    tmap = a_map(repo)
    change(repo, "src/jobagent/cli.py", "def main(): return 1\n")
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py", "tests/test_cli_x.py"], [])


@pytest.mark.parametrize("path,text", [
    ("tools/new_tool.py", 'spec = spec_from_file_location("new_tool", ROOT / "tools" / "new_tool.py")\n'),
    ("tools/new_tool.py", "import new_tool\n"),
    ("tools/new_tool.py", "from tools.new_tool import x\n"),
    ("scripts/new_script.py", "from new_script import main\n"),
    ("scripts/new_script.py", 'subprocess.run([sys.executable, "scripts/new_script.py"])\n'),
])
def test_a_new_tool_or_script_selects_the_tests_that_load_it(repo, path, text):
    commit_tests(repo, {"tests/test_loads_it.py": text + "\ndef test_l(): pass\n",
                        "tests/test_other_tool.py": "import other_tool\n\ndef test_o(): pass\n"})
    tmap = a_map(repo)
    change(repo, path, "x = 1\n")
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py", "tests/test_loads_it.py"], [])


def test_a_new_module_no_test_names_runs_only_the_architecture_test(repo):
    tmap = a_map(repo)
    change(repo, "src/jobagent/orphan.py", "x = 1\n")
    assert ran(chosen(repo, tmap)) == (["tests/test_architecture.py"], [])


@pytest.mark.parametrize("name", ["tests/conftest.py", "pyproject.toml", "tests/coverage_map.py"])
def test_all_stays_for_conftest_pyproject_and_the_maps_plugin(repo, name):      # only these three since issue 1251
    tmap = a_map(repo)
    change(repo, "src/jobagent/mindset.py", "x = 1\n")
    change(repo, name)
    assert "all" in chosen(repo, tmap)
