"""
An Ashby link in a page's text: a long run of encoded links, and a link that opens a quoted text of several words.
Tests docs/architecture.md §2.2 (stage 2's board links).
"""

import time

import pytest

from jobagent import ats


def test_a_long_run_of_encoded_links_is_read_in_linear_time():
    page = "jobs.ashbyhq.com%2Fa" * 8000                # 160 KB: 16 s when each link's run was read to the page's end
    start = time.process_time()
    ats.fingerprints(page)
    assert time.process_time() - start < 3


@pytest.mark.parametrize("text, want", [
    ('"https://jobs.ashbyhq.com/acme for roles"', ["acme%20for%20roles", "acme"]),
    ('"https://jobs.ashbyhq.com/Acme%20Inc for roles, or jobs.ashbyhq.com/b"', ["Acme%20Inc", "b"]),
    ('"https://jobs.ashbyhq.com/Acme%20Inc for roles"', ["Acme%20Inc%20for%20roles", "Acme%20Inc"]),
    ('"https://jobs.ashbyhq.com/acme "', ["acme"]),
])
def test_a_quoted_text_that_opens_with_a_link_also_gives_the_name_before_its_words(text, want):
    assert ats.fingerprints(text) == [("ashby", name) for name in want]
