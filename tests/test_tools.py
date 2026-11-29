"""The two command-line checks, run as a user would on the example candidate, and the YAML loader they share."""

import subprocess
import sys

from jobagent.yamlio import load_yaml

from conftest import EXAMPLE, ROOT

ARGS = ["--ledger", str(EXAMPLE / "claims.yaml"), "--bank", str(EXAMPLE / "bullets.tex")]


def run(tool, *args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / tool), *args], capture_output=True, text=True)


def test_check_ledger_is_clean_on_the_example():
    done = run("check_ledger.py", *ARGS, "--candidate", str(EXAMPLE / "candidate.md"), "--tech-report")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "10 bullets, 4 projects, 13 facts" in done.stdout
    assert "1 derived figures: DA2 '3x' (ratio)" in done.stdout and "no_figures: lanternfish" in done.stdout
    assert done.stdout.rstrip().endswith("Every bullet is backed by the ledger.")


def test_check_ledger_fails_on_a_changed_number(tmp_path):
    bank = tmp_path / "bullets.tex"
    bank.write_text((EXAMPLE / "bullets.tex").read_text(encoding="utf-8").replace("40 carrier", "60 carrier"), encoding="utf-8")
    done = run("check_ledger.py", "--ledger", str(EXAMPLE / "claims.yaml"), "--bank", str(bank))
    assert done.returncode == 1
    assert "FAIL  N1: number 60 not found in ['dispatch-api'] facts" in done.stdout


def test_check_ledger_stops_on_a_missing_candidate_file(tmp_path):
    done = run("check_ledger.py", *ARGS, "--candidate", str(tmp_path / "nowhere.md"))
    assert done.returncode == 1 and "not found" in done.stderr


def test_check_clarity_is_clean_on_the_example_and_fails_on_jargon(tmp_path):
    done = run("check_clarity.py", *ARGS)
    assert done.returncode == 0 and "0 of 10 page bullets flagged" in done.stdout
    bank = tmp_path / "bullets.tex"
    bank.write_text((EXAMPLE / "bullets.tex").read_text(encoding="utf-8").replace("carrier integrations", "LTL integrations"),
                    encoding="utf-8")
    args = ["--ledger", str(EXAMPLE / "claims.yaml"), "--bank", str(bank)]
    assert run("check_clarity.py", *args).returncode == 1
    assert run("check_clarity.py", *args, "--warn-only").returncode == 0
    assert run("check_clarity.py", *args, "--domain", "logistics").returncode == 0


def test_yaml_is_loaded_safely():
    assert load_yaml("a: [1, two]\nb: {c: 2019-03 to 2021-02}") == {"a": [1, "two"], "b": {"c": "2019-03 to 2021-02"}}
    try:
        load_yaml("!!python/object/apply:os.getcwd []")
    except Exception as e:
        assert "python/object" in str(e)
    else:
        raise AssertionError("an unsafe tag was constructed")
