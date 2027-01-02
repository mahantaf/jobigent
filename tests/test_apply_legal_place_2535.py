"""
The later findings on a legal question's place (issue 2535): an office asked by where the user lives, an answer with a second
place, and US towns that share a country's name. Tests docs/architecture.md §2.7 (The legal rule, Beyond the US). No
network, no model.
"""

from jobagent.agents import apply

US = {"triage_fields": {"location_fit": "us"}}
COUNTRY = "Which country would you like to work from?"


def box(label, options, kind="choice") -> dict:
    return {"name": "question_1", "dom": "question_1", "label": label, "kind": kind, "required": True,
            "options": list(options), "group": "questions", "description": ""}


POINTING = box("Are you authorized to work in the location you selected above?", ["Yes", "No"])
CHOSE_US = (box(COUNTRY, ["United States", "Ireland"]), "United States")


def test_an_office_asked_by_where_he_lives_is_never_skipped_for_an_older_answer():
    for label in ("Which office do you live closest to?", "Which office is nearest your residence?",
                  "Which of our locations do you live closest to?"):
        got = apply.in_form(POINTING, [CHOSE_US, (box(label, ["Dublin", "Austin, TX"]), "Dublin")], US)
        assert apply.elsewhere(got) == apply.POINTS_LINE, label
    between = [(box("Which country do you currently reside in?", ["United States", "Ireland"]), "Ireland"),
               (box("Do you currently live near our office?", ["Yes", "No"]), "No")]      # these give no place to work
    assert apply.elsewhere(apply.in_form(POINTING, [CHOSE_US, *between], US)) is None


def test_an_answer_with_a_second_place_is_not_surely_the_us_and_one_place_is():
    for answer in ("New York (London)", "New York - London", "New York – London", "London - New York", "London, New York",
                   "Toronto, New York", "London, New York, NY", "London (New York)", "London, Washington", "US - Dublin",
                   "San Francisco, CA - London", "Remote - London"):
        assert not apply.us_place(answer), answer
    for answer in ("New York", "New York, New York, NY 10012, United States of America", "Buffalo, New York",
                   "Seattle, Washington", "Toledo, Ohio", "New York - Remote", "Remote - US", "US - Remote", "Remote (US only)",
                   "Remote (San Francisco, CA)", "US - San Francisco, CA", "US - Boston", "US - CA", "San Francisco, CA (HQ)",
                   "San Francisco, CA - Hybrid", "Springfield, United States", "Utah, United States (Virtual)", "Ontario, CA"):
        assert apply.us_place(answer), answer


def test_a_us_town_and_a_web_address_name_no_country_and_a_country_beside_a_state_does():
    for text in ("our Ontario, CA office", "(Holland, MI)", "Yukon, OK", "Ontario, California", "Ontario, California, USA",
                 "New Brunswick, New Jersey", "see acme.co.uk/privacy"):
        assert apply.abroad(text) == [], text
    for text, named in (("Toronto, Ontario, CA", "Ontario"), ("Ontario, California and Texas", "Ontario"),
                        ("Ontario, or Ohio", "Ontario"), ("Quebec, CA", "Quebec"), ("Ireland, California and Texas", "Ireland"),
                        ("the uk", "the UK"), ("the u.k.", "the UK"), ("this role.UK applicants only", "the UK")):
        assert apply.abroad(text) == [named], text
