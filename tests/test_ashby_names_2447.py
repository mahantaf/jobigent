"""
An Ashby name in a page's text that ends in a +, which is a space of the name.
Tests docs/architecture.md §2.2 (stage 2's board links).
"""

import pytest

from jobagent import ats


@pytest.mark.parametrize("text, want", [
    ('"https://jobs.ashbyhq.com/%20+"', []),
    ('"https://jobs.ashbyhq.com/acme+"', ["acme"]),
])
def test_a_names_closing_plus_is_left_out_as_a_space(text, want):
    assert ats.fingerprints(text) == [("ashby", name) for name in want]
