"""One test over many inputs, where each input was a test of its own (issue 1915; docs/build-guide.md, Test selection).

`@over("title, want", CASES)` in place of `@pytest.mark.parametrize("title, want", CASES)`, for a test that takes nothing
but its inputs: no fixture, so no case sees another's state. Every case runs whatever failed before it; the first failure is
raised as it was, its case and every other failing case named beneath it. A case that skips is a failure."""

import functools
import inspect

import pytest


def over(names, cases):
    single = isinstance(names, str) and "," not in names
    names = [n.strip() for n in names.split(",") if n.strip()] if isinstance(names, str) else list(names)
    cases = list(cases)

    def one_test(test):
        @functools.wraps(test)
        def run():
            assert cases, "no case to try"
            failed = []
            for case in cases:
                try:
                    test(**dict(zip(names, (case,) if single else case, strict=True)))
                except pytest.skip.Exception as e:                  # no Exception: it would end the test, earlier failures lost
                    failed.append((case, AssertionError(f"a case can't skip: {e}")))
                except (Exception, pytest.fail.Exception) as e:     # a socket the tests refuse fails as pytest.fail does
                    failed.append((case, e))
            if failed:
                first = failed[0][1]
                first.add_note(f"{len(failed)} of {len(cases)} cases failed:")
                for case, e in failed:
                    first.add_note(f"  {case!r}: {(str(e).splitlines() or [type(e).__name__])[0]}"[:300])
                raise first
        run.__signature__ = inspect.Signature()                     # nothing for pytest to find a fixture for
        return run
    return one_test
