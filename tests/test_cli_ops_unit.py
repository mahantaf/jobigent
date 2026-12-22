"""
Issue 1416: install-schedule in ~/jobagent writes jobagent-ops.service with ~/jobagent-dev's scripts/ops_runner.py, run
in ~/jobagent-dev, and none when dev lacks the script; a release's install-schedule leaves a running ops runner alone
while its unit file is unchanged, and restarts it when the file changed (docs/server.md, Ops runner). Scratch folders and
a recorded systemctl; nothing is started.
"""

import io
import subprocess

from jobagent import cli


def checkouts(tmp_path, dev_script: bool = True):
    live, dev = tmp_path / "jobagent", tmp_path / "jobagent-dev"
    for root in (live, dev):
        (root / "scripts").mkdir(parents=True)
    (live / "scripts" / "ops_runner.py").write_text("")
    if dev_script:
        (dev / "scripts" / "ops_runner.py").write_text("")
    return live, dev


def test_the_unit_runs_devs_script_in_dev(tmp_path):
    live, dev = checkouts(tmp_path)
    (unit,) = cli.ops_unit(live).values()
    assert f"ExecStart=/usr/bin/python3 {dev}/scripts/ops_runner.py" in unit
    assert f"WorkingDirectory={dev}\n" in unit
    assert str(live / "scripts") not in unit


def test_no_unit_when_dev_lacks_the_script(tmp_path):
    live, _ = checkouts(tmp_path, dev_script=False)
    assert cli.ops_unit(live) == {}                  # live's own copy doesn't count


def install(tmp_path, live, units):
    python, env = tmp_path / "python", tmp_path / "env"
    python.write_text("")
    env.write_text("")
    env.chmod(0o600)
    calls = []

    def run(args, **_):
        if args[0] == "systemctl":
            calls.append(args[2:])
            return subprocess.CompletedProcess(args, 0, "", "")      # every unit active, every command fine
        return subprocess.CompletedProcess(args, 0 if args[0] == "loginctl" else 1,
                                           "yes\n" if args[0] == "loginctl" else "", "")

    old = cli.llm.policy
    cli.llm.policy = lambda: {}
    try:
        code = cli.install_systemd(units_dir=units, env_file=env, python=python, root=live, db_path=tmp_path / "x.db",
                                   run=run, alive=lambda *a, **k: True, answers=lambda port: True,
                                   sleep=lambda s: None, out=io.StringIO())
    finally:
        cli.llm.policy = old
    assert code == 0
    return calls


def test_a_release_leaves_an_unchanged_ops_runner_running(tmp_path):
    live, _ = checkouts(tmp_path)
    units = tmp_path / "units"
    units.mkdir()
    (units / cli.OPS_UNIT).write_text(cli.ops_unit(live)[cli.OPS_UNIT])
    calls = install(tmp_path, live, units)
    assert ["stop", cli.OPS_UNIT] not in calls
    assert ["stop", "jobagent-worker.service"] in calls                       # the live services still restart
    assert ["enable", "--now", cli.OPS_UNIT] in calls                         # starts it only if it wasn't running


def test_a_changed_unit_file_restarts_it(tmp_path):
    live, _ = checkouts(tmp_path)
    units = tmp_path / "units"
    units.mkdir()
    (units / cli.OPS_UNIT).write_text("[Service]\nExecStart=/usr/bin/python3 ~/jobagent/scripts/ops_runner.py\n")
    calls = install(tmp_path, live, units)
    assert ["stop", cli.OPS_UNIT] in calls and ["enable", "--now", cli.OPS_UNIT] in calls
    assert (units / cli.OPS_UNIT).read_text() == cli.ops_unit(live)[cli.OPS_UNIT]
