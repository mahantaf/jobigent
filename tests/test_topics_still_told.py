"""What the `withdrawn` list of config/topics.yaml may hold back and call still told, as topics.py checks it
(docs/architecture.md §2.6, The form questions: the user's topics file): no project one of the user's texts rests on, and no place
that is not a telling of the file."""

import copy

import pytest

from jobagent import topics

LEDGER = {"projects": [{"id": p, "facts": [{"id": f"{p}-1"}]} for p in ("tides", "maps", "gulls")]}
DATA = {"topics": [{"id": "harbor", "projects": ["tides"], "beats": {"what": "a", "how": "b"}},
                   {"id": "dunes", "projects": ["gulls"], "beats": {"what": "a"}, "enabled": False}],
        "form_answers": [{"id": "failure", "text": "It broke.", "projects": ["maps"], "figures": []}]}

TOLD = ("harbor", "harbor, how", "harbor, what and how", "form:failure", "the record only: he kept it on Dec 18")


def _problems(data=DATA, **entry) -> list[str]:
    return topics.withdrawn_problems({**copy.deepcopy(data), "withdrawn": [{"telling": "x", "facts": [], **entry}]}, LEDGER)


def test_a_held_project_one_of_his_texts_rests_on_is_refused():
    found = _problems(projects=["maps"])
    assert len(found) == 1 and "maps" in found[0] and "form:failure" in found[0]
    assert _problems(projects=["gulls"]) == []       # only an off topic names it


@pytest.mark.parametrize("place", ["harbour, how", "harbor, result", "dunes, what", "form:team", "the record only:", "", None])
def test_a_place_that_is_no_telling_of_the_file_is_refused(place):
    found = _problems(still_told={"tides-1": place})
    assert len(found) == 1 and "tides-1" in found[0]
    for told in TOLD:
        assert _problems(still_told={"tides-1": told}) == []
    assert _problems({**DATA, "form_answers": [{"id": "failure"}]}, still_told={"tides-1": place}) == []   # its own check's
