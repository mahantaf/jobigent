"""Gate 1: rules in code, lists from the candidate's targets file, no model call (design, §2.4)."""

import pytest

from jobagent.agents import triage


def targets(**lists):
    return triage.compile_targets(lists)


EXAMPLE = None


@pytest.fixture
def t():
    return triage.targets()                                        # the example candidate's


def decided(title, jd="", location="", company="", t=None):
    found = triage.gate_1(title, jd, location, company, t)
    return None if found is None else (found["verdict"], found["rationale"])


def test_the_code_holds_no_list_of_its_own():
    empty = targets()
    for title in ("Chief Intern of Hardware Sales", "Office Coordinator", "Staff Engineer"):
        assert triage.gate_1(title, "commission only, unpaid trial", "Berlin, Germany", "Anyone", empty) is None


def test_a_misspelt_list_is_an_error_not_an_empty_list():
    with pytest.raises(ValueError, match="unknown keys"):
        targets(hard_stop=["x"])
    with pytest.raises(ValueError, match="needs a label"):
        targets(off_field={"mobile": {"anywhere": ["iOS"]}})


def test_a_hard_stop_blocks_and_quotes_what_it_matched(t):
    assert decided("Field Engineer", "This role is commission-only.", t=t) == (
        "blocked", 'hard stop: Commission Only ("commission-only")')
    assert decided("Engineer (unpaid  trials)", t=t)[0] == "blocked"
    assert decided("Backend Engineer", "We pay a commission. Only engineers apply.", t=t) is None   # a sentence between
    assert decided("Backend Engineer", "Decommission only the old cluster.", t=t) is None           # whole words


def test_a_hard_stop_is_read_before_every_other_rule(t):
    assert decided("Sales Intern", "Unpaid trial week.", "Berlin, Germany", t=t)[0] == "blocked"


@pytest.mark.parametrize("location, outside", [
    ("Berlin, Germany", True), ("London", False), ("Toronto, CA", False), ("Toronto, Canada", True), ("EMEA", True),
    ("Remote, US or Canada", False), ("Athens, Georgia", False), ("", False), ("Remote", False), ("Paris, FR", True),
])
def test_the_location_rule_skips_only_what_is_clearly_outside(location, outside):
    assert triage.outside_us(location) is outside


def test_the_location_rule_runs_only_when_the_targets_ask_for_it(t):
    assert decided("Backend Engineer", location="Berlin, Germany", t=t) == ("skip", "outside the US: Berlin, Germany")
    assert decided("Backend Engineer", location="Berlin, Germany", t=targets(engineering=["engineer"])) is None


def test_short_term_titles(t):
    assert decided("Software Engineering Intern", t=t) == ("skip", "short-term role: Intern")
    assert decided("Backend Engineer (6-month)", t=t) == ("skip", "short-term role: 6-month")
    assert decided("Backend Engineer, Contract‑to‑Hire", t=t)[1].startswith("short-term role: Contract")
    assert decided("Smart Contract Engineer", t=t) is None
    assert decided("Smart Contractor Engineer", t=t) == ("skip", "short-term role: Contractor")
    assert decided("Internal Tools Engineer", t=t) is None


def test_off_target_titles_and_the_phrase_that_is_no_level(t):
    assert decided("Engineering Manager, Platform", t=t) == ("skip", "off-target title: Manager")
    assert decided("Staff Software Engineer", t=t) == ("skip", "off-target title: Staff")
    assert decided("Member of Technical Staff, Storage", t=t) is None
    assert decided("Head  of Engineering", t=t)[0] == "skip"


def test_a_title_must_name_engineering_work(t):
    assert decided("Office Coordinator", t=t) == ("skip", "Skip: the title names no engineering or research work.")
    assert decided("Software Developers", t=t) is None


def test_the_field_table_reads_the_whole_title_or_only_the_role(t):
    assert decided("Firmware Engineer, Survey Drones", t=t) == ("skip", "outside your field: hardware or firmware: Firmware")
    assert decided("Solutions Engineer - Utilities", t=t) == ("skip", "outside your field: sales or solutions: Solutions Engineer")
    assert decided("Software Engineer, Sales Tools", t=t) is None             # sales is outside the role
    assert decided("Software Engineer (Android)", t=t)[1] == "outside your field: mobile: Android"
    assert triage.role_of("Software Engineer - Billing, Remote") == "Software Engineer"


def test_an_unless_term_or_a_listed_company_keeps_the_posting(t):
    assert decided("Machine Learning Engineer", t=t)[1].startswith("outside your field: model training")
    assert decided("Machine Learning Engineer, LLM Evaluation", t=t) is None
    kept = targets(engineering=["engineer"], off_field={"hw": {"label": "hardware", "anywhere": ["hardware"],
                                                              "companies": ["Kestrel Yard"]}})
    assert decided("Hardware Engineer", company=" kestrel yard ", t=kept) is None
    assert decided("Hardware Engineer", company="Elsewhere", t=kept)[0] == "skip"


def test_a_case_sensitive_term_is_matched_only_as_written(t):
    assert decided("IT Engineer", t=t) == ("skip", "outside your field: support or IT: IT")
    assert decided("Engineer, make it fast", t=t) is None


def test_invisible_characters_never_hide_a_word(t):
    assert decided("Engineering Mana​ger", t=t) == ("skip", "off-target title: Manager")


def test_the_targets_file_is_read_again_after_an_edit(own_config):
    assert triage.gate_1("Staff Engineer", "", "", "") is not None
    path = own_config / "targets.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(", chief, staff]", ", chief]"), encoding="utf-8")
    assert triage.gate_1("Staff Engineer", "", "", "") is None


def test_gate_1_never_runs_on_a_guess(own_config):
    (own_config / "targets.yaml").unlink()
    with pytest.raises(FileNotFoundError):
        triage.gate_1("Backend Engineer", "", "", "")
