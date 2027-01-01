"""
The later findings on a legal question's place (issue 2544): Ontario, CA after a Canadian city, US cities that share a name
abroad before New York or Washington, and a state's code beside a way of working. Tests docs/architecture.md §2.7 (The
legal rule, Beyond the US). No network, no model.
"""

from jobagent.agents import apply


def test_ontario_ca_after_a_city_is_the_province_however_it_is_joined():
    for text in ("our writing-2 (Ontario, CA) office", "Toronto - Ontario, CA", "Toronto and Ontario, CA", "Ottawa Ontario, CA",
                 "Toronto/Ontario, CA", "Toronto, Ontario, CA"):
        assert apply.abroad(text) == ["Ontario"], text
        assert not apply.us_place(text), text
    for text in ("Ontario, CA", "Our Ontario, CA office", "work in Ontario, CA?", "Can you commute? Ontario, CA is on site."):
        assert apply.abroad(text) == [], text


def test_a_us_city_also_abroad_counts_before_its_own_state_only():
    for answer in ("Rochester, New York", "Kirkland, Washington", "Vancouver, Washington", "Albany, New York",
                   "White Plains, New York"):
        assert apply.us_place(answer), answer
    for answer in ("Cambridge, Washington", "Vancouver, New York", "Albany, Washington", "London, New York"):
        assert not apply.us_place(answer), answer


def test_a_states_code_beside_a_way_of_working_is_the_state():
    for answer in ("Remote, NY", "Remote - NY", "Remote (TX)", "Hybrid, WA", "US - CA"):
        assert apply.us_place(answer), answer
    for answer in ("Remote, DE", "Remote, IN", "Remote, CA", "Remote, ny", "Remote, UK", "NY"):
        assert not apply.us_place(answer), answer
