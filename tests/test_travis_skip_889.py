"""
On Travis a test that reads one of a checkout's own gitignored files skips when that file is missing, the file named in
its reason, and nothing else skips there (issue 889; docs/build-guide.md, Test selection): tests/conftest.py's
needs_checkout_file. No network.
"""

import pytest

from tests.conftest import ROOT, needs_checkout_file


def test_on_travis_a_missing_checkout_file_skips_naming_it(monkeypatch):
    monkeypatch.setenv("TRAVIS", "true")
    with pytest.raises(pytest.skip.Exception) as skipped:
        needs_checkout_file(ROOT / "config" / "no-such-profile.yaml")
    assert str(skipped.value) == ("on Travis, with no config/no-such-profile.yaml: a checkout's own file, gitignored "
                                  "(issue 889)")


def test_on_travis_a_file_that_is_there_skips_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAVIS", "true")
    there = tmp_path / "profile.yaml"
    there.write_text("policy: {}\n")
    needs_checkout_file(there)
    needs_checkout_file(ROOT / "pyproject.toml")


def test_off_travis_a_missing_file_skips_nothing(monkeypatch):
    monkeypatch.delenv("TRAVIS", raising=False)
    needs_checkout_file(ROOT / "config" / "no-such-profile.yaml")


def test_a_file_outside_the_checkout_is_named_by_its_whole_path(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAVIS", "true")
    with pytest.raises(pytest.skip.Exception) as skipped:
        needs_checkout_file(tmp_path / "gone.db")
    assert f"with no {tmp_path / 'gone.db'}:" in str(skipped.value)
