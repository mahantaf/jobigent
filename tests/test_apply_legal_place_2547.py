"""
The later findings on a legal question's place (issue 2547): Ontario, CA after the US itself, a ZIP code after a city's
state, and a state's code that is also a country's. Tests docs/architecture.md §2.7 (The legal rule, Beyond the US). No
network, no model.
"""

from jobagent.agents import apply


def test_ontario_ca_after_the_us_itself_is_the_town():
    for answer in ("US - Ontario, CA", "USA – Ontario, CA", "U.S. - Ontario, CA", "United States - Ontario, CA", "US, Ontario, CA",
                   "Remote, US - Ontario, CA"):
        assert apply.abroad(answer) == [], answer
        assert apply.us_place(answer), answer
    for text in ("join us - Ontario, CA", "work in the US, Ontario, CA", "Campus - Ontario, CA"):
        assert apply.abroad(text) == ["Ontario"], text


def test_a_zip_code_after_the_state_hides_no_us_city():
    for answer in ("Rochester, New York 14604", "Kirkland, Washington 98033", "Albany, New York 12207-1234"):
        assert apply.us_place(answer), answer
    for answer in ("London, New York 10001", "Cambridge, Washington 98033"):
        assert not apply.us_place(answer), answer


def test_a_code_that_is_also_a_countrys_counts_only_with_a_city_or_the_us():
    for answer in ("Remote, AR", "Remote, ID", "Remote, MA", "Remote (PA)", "Remote, GA"):
        assert not apply.us_place(answer), answer
    for answer in ("Boston, MA", "US - MA", "Remote, US, PA", "Remote, TX"):
        assert apply.us_place(answer), answer
