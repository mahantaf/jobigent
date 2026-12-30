"""
An Ashby name in a page's text that ends in, or holds, a long run of spaces, and one that is nothing but spaces.
Tests docs/architecture.md §2.2 (stage 2's board links).
"""

import time

import pytest

from jobagent import ats


@pytest.mark.parametrize("run", [" ", "%20", ". "])
def test_a_long_run_of_spaces_in_a_quoted_name_is_read_in_linear_time(run):
    page = f'"https://jobs.ashbyhq.com/a{run * 40000}b"'    # 39 s with bare spaces when each one started a search
    start = time.process_time()
    ats.fingerprints(page)
    assert time.process_time() - start < 3


@pytest.mark.parametrize("text, want", [
    ('"https://jobs.ashbyhq.com/%20 foo"', ["%20%20foo"]),
    ('"https://jobs.ashbyhq.com/%20"', []),
])
def test_a_name_of_spaces_alone_names_no_board(text, want):
    assert ats.fingerprints(text) == [("ashby", name) for name in want]
