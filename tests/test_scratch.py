"""
The suite's scratch directories (tests/conftest.py): removed by a detached rm
once a session ends, and only a scratch directory ever is. Popen is a stub
that records and runs nothing, so a broken guard can never delete anything.
"""

import subprocess
import tempfile
from pathlib import Path

import pytest

from tests import conftest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def popen(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: calls.append(args))
    return calls


@pytest.mark.parametrize("path", [Path.home(), ROOT, Path(tempfile.gettempdir()) / "not-ours",
                                  Path(tempfile.gettempdir()) / conftest.SCRATCH_PREFIX,
                                  Path(tempfile.gettempdir()) / "nested" / f"{conftest.SCRATCH_PREFIX}x",
                                  Path(tempfile.gettempdir()) / f"{conftest.SCRATCH_PREFIX}x" / ".." / "not-ours"],
                         ids=["home", "repo", "no prefix", "prefix alone", "not directly under", "dot-dot"])
def test_remove_later_refuses_anything_but_a_scratch_directory(popen, path):
    with pytest.raises(ValueError, match="not a scratch directory"):
        conftest._remove_later(path)
    assert popen == []                                   # nothing ran


def test_remove_later_removes_a_scratch_directory(popen):
    folder = Path(tempfile.mkdtemp(prefix=conftest.SCRATCH_PREFIX))
    try:
        conftest._remove_later(folder)
        assert popen == [["rm", "-rf", str(folder.resolve())]]
    finally:
        folder.rmdir()                                    # the stub removed nothing
