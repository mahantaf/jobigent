"""`tests/cases.py`'s `over`, one test over many inputs (issue 1915; docs/build-guide.md, Test selection)."""

import inspect

import pytest

from tests.cases import over


def test_every_case_runs_and_the_failure_names_each_that_failed():
    seen = []

    @over("n, want", [(1, 1), (2, 3), (3, 3), (4, 5)])
    def same(n, want):
        seen.append(n)
        assert n == want, f"{n} is not {want}"

    with pytest.raises(AssertionError, match="2 is not 3") as e:
        same()
    assert seen == [1, 2, 3, 4]
    assert e.value.__notes__[0] == "2 of 4 cases failed:"
    assert [n.split(":")[0].strip() for n in e.value.__notes__[1:]] == ["(2, 3)", "(4, 5)"]


def test_one_name_takes_each_case_whole_and_pytest_sees_no_fixture():
    seen = []

    @over("pair", [(1, 2), "ab"])
    def keep(pair):
        seen.append(pair)

    keep()
    assert seen == [(1, 2), "ab"]
    assert not inspect.signature(keep).parameters and keep.__name__ == "keep"


def test_no_case_a_case_of_the_wrong_length_and_a_call_to_fail_each_fail():
    with pytest.raises(AssertionError, match="no case to try"):
        over("n", [])(lambda n: None)()
    with pytest.raises(ValueError):
        over("a, b", [(1,)])(lambda a, b: None)()
    with pytest.raises(pytest.fail.Exception, match="refused"):
        over("n", [1])(lambda n: pytest.fail("refused"))()


def test_a_case_that_skips_fails_and_hides_no_other():
    seen = []

    @over("n", [1, 2, 3])
    def one(n):
        seen.append(n)
        assert n != 1, "1 is wrong"
        if n == 2:
            pytest.skip("no tool")

    try:
        one()
    except (AssertionError, pytest.skip.Exception) as e:            # an uncaught skip would skip this test too
        got = e
    assert isinstance(got, AssertionError) and seen == [1, 2, 3]
    assert [n.split(":")[0].strip() for n in got.__notes__[1:]] == ["1", "2"]
