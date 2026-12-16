"""
The fixture that builds the interface for the tests (docs/architecture.md §6, Proof, the new interface; issue 330),
on a recorded npm: a script that logs what it was asked and writes what npm would. Two test processes asking at once
build once, a later run of the same sources builds nothing, the packages are installed from npm's cache only and only
when the lock changed, a cache that lacks a package says so in one sentence, and with no node the tests skip.
"""

import json
import stat
import sys
import threading

import pytest

from tests.ui import conftest as building

FAKE_NPM = f"""#!{sys.executable}
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_NPM_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
ui = args[args.index("--prefix") + 1]
if "ci" in args:
    if os.environ.get("FAKE_NPM_UNCACHED"):
        print("npm error code ENOTCACHED", file=sys.stderr)
        sys.exit(1)
    time.sleep(0.05)
    os.makedirs(os.path.join(ui, "node_modules"), exist_ok=True)
elif args[args.index("--prefix") + 2:][:2] == ["run", "build"]:
    out = args[args.index("--outDir") + 1]
    time.sleep(0.1)
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "index.html"), "w").write("<!doctype html><title>Proof</title>")
    json.dump({{"build": os.environ["FAKE_BUILD_ID"]}}, open(os.path.join(out, "build.json"), "w"))
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A ui/ of three files, an empty folder for the builds, and the recorded npm, which logs to `calls`."""
    ui = tmp_path / "ui"
    (ui / "src").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html><title>Proof</title>", encoding="utf-8")
    (ui / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    (ui / "src" / "main.tsx").write_text("// Implements docs/architecture.md §6.\n", encoding="utf-8")
    npm = tmp_path / "npm"
    npm.write_text(FAKE_NPM, encoding="utf-8")
    npm.chmod(npm.stat().st_mode | stat.S_IXUSR)
    out = tmp_path / "builds"
    out.mkdir()
    log = tmp_path / "npm.log"
    log.touch()
    monkeypatch.setenv("FAKE_NPM_LOG", str(log))
    monkeypatch.setenv("FAKE_BUILD_ID", building.build_id(ui))

    class Fake:
        def calls(self):
            return [json.loads(line)[2:4] for line in log.read_text(encoding="utf-8").splitlines()]
    f = Fake()
    f.ui, f.npm, f.out = ui, str(npm), out
    return f


def test_two_processes_asking_at_once_build_once_and_a_later_run_builds_nothing(fake):
    got, errors = [], []

    def ask():
        try:
            got.append(building.build(fake.npm, fake.ui, fake.out))
        except BaseException as e:                       # pytest.fail raises a BaseException
            errors.append(e)
    workers = [threading.Thread(target=ask) for _ in range(4)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert not errors
    assert fake.calls() == [["ci", "--offline"], ["run", "build"]]
    assert len(set(got)) == 1 and got[0] == fake.out / f"jobagent-ui-{building.build_id(fake.ui)}"
    assert json.loads((got[0] / "build.json").read_text(encoding="utf-8")) == {"build": building.build_id(fake.ui)}
    assert [p for p in fake.out.iterdir() if p.is_dir()] == [got[0]]            # no partial folder left
    assert building.build(fake.npm, fake.ui, fake.out) == got[0]
    assert fake.calls() == [["ci", "--offline"], ["run", "build"]]               # the same sources: nothing run


def test_a_changed_source_builds_again_and_a_changed_lock_installs_again(fake, monkeypatch):
    first = building.build(fake.npm, fake.ui, fake.out)
    (fake.ui / "src" / "main.tsx").write_text("// Implements docs/architecture.md §6.\nexport {};\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_BUILD_ID", building.build_id(fake.ui))
    second = building.build(fake.npm, fake.ui, fake.out)
    assert second != first and fake.calls() == [["ci", "--offline"], ["run", "build"], ["run", "build"]]
    (fake.ui / "package-lock.json").write_text('{"lockfileVersion": 3, "packages": {}}', encoding="utf-8")
    monkeypatch.setenv("FAKE_BUILD_ID", building.build_id(fake.ui))
    building.build(fake.npm, fake.ui, fake.out)
    assert fake.calls()[3:] == [["ci", "--offline"], ["run", "build"]]


def test_the_stamp_holds_the_locks_digest(fake):
    building.build(fake.npm, fake.ui, fake.out)
    stamp = (fake.ui / "node_modules" / building.STAMP).read_text(encoding="utf-8").strip()
    assert stamp == building.lock_digest(fake.ui) and building.installed(fake.ui)


def test_a_cache_without_the_packages_says_so_in_one_sentence(fake, monkeypatch):
    monkeypatch.setenv("FAKE_NPM_UNCACHED", "1")
    with pytest.raises(pytest.fail.Exception) as failed:
        building.build(fake.npm, fake.ui, fake.out)
    assert str(failed.value) == ("The interface's packages aren't in npm's cache here: run `npm --prefix ui ci` "
                                 "once, then the suite again.")
    assert fake.calls() == [["ci", "--offline"]] and not building.installed(fake.ui)


def test_a_build_whose_id_differs_from_the_fixtures_fails_saying_so(fake, monkeypatch):
    monkeypatch.setenv("FAKE_BUILD_ID", "000000000000")
    with pytest.raises(pytest.fail.Exception, match="compute the id the same way"):
        building.build(fake.npm, fake.ui, fake.out)
    assert [p for p in fake.out.iterdir() if p.is_dir()] == []              # nothing kept, the partial removed


def test_with_no_node_the_build_skips_saying_so(fake):
    with pytest.raises(pytest.skip.Exception, match="no node on this machine"):
        building.prepare(fake.ui, fake.out, which=lambda name: None)
    assert fake.calls() == []


def test_the_id_covers_index_html_the_lock_and_every_file_under_src_in_path_order(fake):
    (fake.ui / "src" / "a").mkdir()
    (fake.ui / "src" / "a" / "z.ts").write_text("x", encoding="utf-8")
    (fake.ui / "vite.config.ts").write_text("y", encoding="utf-8")
    assert building.source_files(fake.ui) == ["index.html", "package-lock.json", "src/a/z.ts", "src/main.tsx"]
    before = building.build_id(fake.ui)
    assert len(before) == 12 and int(before, 16) >= 0
    (fake.ui / "src" / "a" / "z.ts").write_text("xx", encoding="utf-8")
    assert building.build_id(fake.ui) != before
