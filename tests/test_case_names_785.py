"""
Issue 785: no two files under ui/src/ or tests/ differ only in case (docs/architecture.md §6, Proof, the new interface).
macOS's disk ignores the case of a file name, so `./ThisWeek` beside `./thisweek.ts` resolved to the wrong file and the
interface didn't build on the Mac. The check reads the tracked files from git, and the files on disk where git is
absent, and fails naming every pair.
"""

import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("ui/src", "tests")
# The extensions an import leaves off: TypeScript's and Node's for ui/src/, Python's for tests/. A stylesheet or a font
# is always named whole, so `Frame.tsx` beside `frame.css` resolves the one way.
MODULES = (".ts", ".tsx", ".mts", ".cts", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".json", ".py")


def tracked(folder: str) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", "--", folder],
            capture_output=True, check=True, timeout=30,
        ).stdout.decode("utf-8")
        names = [n for n in out.split("\0") if n]
        if names:
            return names
    except (OSError, subprocess.SubprocessError):
        pass
    base = ROOT / folder
    return [p.relative_to(ROOT).as_posix() for p in base.rglob("*")
            if "node_modules" not in p.parts and "__pycache__" not in p.parts]


def clashes(paths: list[str]) -> list[list[str]]:
    """Every group of names that differ only in case, as an import resolves them: each folder, each file, and each
    module without its extension, since `./ThisWeek` finds `ThisWeek.tsx` and `thisweek.ts` alike on a Mac."""
    seen: dict[str, set[str]] = defaultdict(set)
    for path in paths:
        parts = path.split("/")
        names = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
        names += [path[: -len(ext)] for ext in MODULES if path.endswith(ext)]
        for name in names:
            seen[name.casefold()].add(name)
    return sorted(sorted(group) for group in seen.values() if len(group) > 1)


def test_clashes_finds_names_that_differ_only_in_case():
    assert clashes(["ui/src/a/ThisWeek.tsx", "ui/src/a/thisweek.ts", "ui/src/a/thisweek-model.ts"]) == [
        ["ui/src/a/ThisWeek", "ui/src/a/thisweek"]]
    assert clashes(["ui/src/a/Keys.ts", "ui/src/a/keys.ts"]) == [
        ["ui/src/a/Keys", "ui/src/a/keys"], ["ui/src/a/Keys.ts", "ui/src/a/keys.ts"]]
    assert clashes(["tests/A/x.py", "tests/a/y.py"]) == [["tests/A", "tests/a"]]
    assert clashes(["ui/src/a/ThisWeek.tsx", "ui/src/a/thisweek-model.ts", "ui/src/a/x.ts", "ui/src/a/X.css"]) == []
    assert clashes(["ui/src/a/X.d.ts", "ui/src/a/x.ts"]) == [["ui/src/a/X", "ui/src/a/x"]]


def test_no_two_files_differ_only_in_case():
    paths = [p for folder in FOLDERS for p in tracked(folder)]
    assert paths, "no files found under ui/src/ or tests/"
    assert clashes(paths) == [], "files that differ only in case, which a Mac's disk can't tell apart"
