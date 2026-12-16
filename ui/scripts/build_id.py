#!/usr/bin/env python3
"""The build id, in Python (docs/architecture.md §6, Proof, the new interface: the build id; issue 405).

The one Python definition of the id ui/vite.config.ts embeds in the bundle and writes to build.json: the first 12 hex
digits of the SHA-256 over ui/index.html, ui/package-lock.json and every file under ui/src/ and ui/public/ (the
manifest and the icons, which the build copies as they are; issue 486), in path order, each as its path from ui/, a
NUL byte, its bytes and a NUL byte. Run as a script it prints the id of the ui/ it sits in, so a
checkout's own sources decide its id: the runner runs it in each checkout it builds (docs/server.md, Runner), and
tests/ui/conftest.py imports it. Standard library only: it runs on the system python3, with no venv.
"""

import hashlib
import sys
from pathlib import Path

UI = Path(__file__).resolve().parents[1]


def source_files(ui: Path = UI) -> list[str]:
    """The paths the build id covers, from ui/, in path order."""
    paths = ["index.html", "package-lock.json"]
    for folder in ("src", "public"):
        paths += [p.relative_to(ui).as_posix() for p in (ui / folder).rglob("*") if p.is_file()]
    return sorted(paths)


def build_id(ui: Path = UI) -> str:
    """The id vite.config.ts computes, from the same files in the same order."""
    digest = hashlib.sha256()
    for path in source_files(ui):
        digest.update(path.encode("utf-8") + b"\0")
        digest.update((ui / path).read_bytes() + b"\0")
    return digest.hexdigest()[:12]


if __name__ == "__main__":
    print(build_id(Path(sys.argv[1]) if len(sys.argv) > 1 else UI))
