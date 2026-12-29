"""
ui/scripts/build_id.py, the one Python definition of the build id (docs/architecture.md §6, Proof, the new interface:
the build id; issue 405): it gives the id tests/ui/conftest.py computed before, on the same sources, prints the id of
the ui/ it sits in with the standard library alone, and tests/ui/conftest.py uses it rather than a copy of its own.
"""

import hashlib
import shutil
import subprocess
from pathlib import Path

from tests.conftest import ROOT
from tests.ui import conftest as building

SCRIPT = ROOT / "ui" / "scripts" / "build_id.py"


def conftest_id_before(ui: Path) -> str:
    """tests/ui/conftest.py's build_id as it was before issue 405, kept here word for word to compare against."""
    paths = ["index.html", "package-lock.json"]
    paths += [p.relative_to(ui).as_posix() for p in (ui / "src").rglob("*") if p.is_file()]
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.encode("utf-8") + b"\0")
        digest.update((ui / path).read_bytes() + b"\0")
    return digest.hexdigest()[:12]


def a_ui(tmp_path: Path) -> Path:
    ui = tmp_path / "ui"
    (ui / "src" / "a").mkdir(parents=True)
    (ui / "scripts").mkdir()
    (ui / "index.html").write_text("<!doctype html>\n")
    (ui / "package-lock.json").write_text("{}\n")
    (ui / "src" / "main.tsx").write_text("// main\n")
    (ui / "src" / "a" / "z.ts").write_bytes(b"\x00binary\xff")
    shutil.copy(SCRIPT, ui / "scripts" / "build_id.py")
    return ui


def test_it_gives_the_id_the_conftest_used_before_on_the_checkouts_sources_and_on_others(tmp_path):
    ui = a_ui(tmp_path)
    assert building.build_id(ui) == conftest_id_before(ui)
    (ui / "src" / "a" / "z.ts").write_text("changed\n")
    assert building.build_id(ui) == conftest_id_before(ui)


def test_run_as_a_script_it_prints_the_id_of_the_ui_it_sits_in(tmp_path):
    ui = a_ui(tmp_path)
    done = subprocess.run(["python3", "-I", str(ui / "scripts" / "build_id.py")], capture_output=True, text=True,
                          cwd=tmp_path, timeout=30)
    assert done.returncode == 0 and done.stdout == conftest_id_before(ui) + "\n"


def test_the_conftest_uses_the_script_and_keeps_no_copy_of_its_own():
    text = (ROOT / "tests" / "ui" / "conftest.py").read_text(encoding="utf-8")
    assert 'UI / "scripts" / "build_id.py"' in text and "def build_id" not in text and "def source_files" not in text
    assert building.build_id.__module__ == "ui_build_id"


def test_it_imports_only_the_standard_library():
    text = SCRIPT.read_text(encoding="utf-8")
    imports = {line.split()[1].split(".")[0] for line in text.splitlines() if line.startswith(("import ", "from "))}
    assert imports <= {"hashlib", "sys", "pathlib"}
