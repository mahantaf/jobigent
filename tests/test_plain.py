"""
How many unsure postings wait, in words (verify/plain.py; docs/architecture.md §2.4, Unsure postings waiting; issue
1716): one wording for the alarm, the morning report and the Stats view. The other words are test_plain_words.py's.
"""

from jobagent.verify import plain


def waiting(count, days):
    return {"count": count, "oldest_at": None if days is None else "2026-12-20T00:00:00Z", "oldest_days": days}


def test_the_count_and_the_oldests_age_in_words():
    assert plain.unsure_words(waiting(12, 6)) == "12 unsure postings are waiting; the oldest has waited 6 days"
    assert plain.unsure_words(waiting(1, 1)) == "1 unsure posting is waiting; the oldest has waited 1 day"
    assert plain.unsure_said(waiting(3, 0)) == "3 unsure postings are waiting; the oldest has waited less than a day."
    assert plain.unsure_said(waiting(0, None)) is None


def test_the_alarm_says_what_to_do_and_opens_settings():
    got = plain.alarm_next("unsure_waiting", waiting(12, 6))
    assert got["said"] == "Raise jev_unsure_per_night in Settings, or archive the ones you don't want."
    assert [a["page"] for a in got["actions"]] == [plain.SETTINGS_PAGE] == [plain.ALARM_PAGES["unsure_waiting"]]
