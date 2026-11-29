"""Layer 1, the claims check (verify/ledger.py), on the invented candidate in examples/candidate/.

Each test breaks one thing and expects the check to name it: a number the facts lack, a technology outside the
project's list, a banned phrase, a held value, a claim about a project that takes no figures."""

import copy

import pytest

from jobagent.verify import ledger as checks


@pytest.fixture
def bank(bank_path):
    return checks.load_bank(bank_path)


def project(ledger, pid):
    return next(p for p in ledger["projects"] if p["id"] == pid)


def bullet(ledger, bid, text, pid, **more):
    return checks.check_bullet(bid, text, [project(ledger, pid)], all_tech=checks.all_tech(ledger["projects"]),
                               held_bullet=False, **more)


def generated(ledger, text, *pids, **more):
    more.setdefault("name_check", False)
    return checks.check_generated("X1", text, [project(ledger, p) for p in pids], ledger=ledger,
                                  inventory=["Rust", "Scala"], **more)


# ---------------------------------------------------------------- the bank

def test_the_bank_reads_ids_macros_and_plain_text(bank):
    assert list(bank) == ["N1", "N2", "N2b", "N3", "N4", "N5", "N6", "W1", "W2", "S1"]
    assert bank["N5"] == ("plannerShedding", "Reduced on-call pages by about 60% over two quarters by adding load shedding on Kubernetes.")


def test_a_bank_comment_may_use_a_long_dash(tmp_path):
    path = tmp_path / "bullets.tex"
    path.write_text("% N1, N2 \u2014 two bullets\n\\newcommand{\\one}{First~bullet.}\n\\newcommand{\\two}{\\textbf{Second} bullet.}\n",
                    encoding="utf-8")
    assert checks.load_bank(str(path)) == {"N1": ("one", "First bullet."), "N2": ("two", "Second bullet.")}


def test_the_example_bank_is_backed_by_its_ledger(ledger, bank):
    assert checks.check_bank(ledger, bank, "bullets.tex") == []


def test_a_bullet_no_project_backs_and_an_exemplar_the_bank_lacks(ledger, bank):
    bank["N9"] = ("orphan", "Built something nobody recorded.")
    project(ledger, "lanternfish")["exemplars"].append("S2")
    fails = checks.check_bank(ledger, bank, "bullets.tex")
    assert "N9 (\\orphan): no project backs this bullet" in fails
    assert "lanternfish: exemplar S2 is not in bullets.tex" in fails


def test_a_bullet_backed_only_by_a_held_project_never_reaches_a_page(ledger, bank):
    project(ledger, "lanternfish")["audience"] = "hold"
    assert "S1: backed only by projects kept off the page" in checks.check_bank(ledger, bank, "bullets.tex")


# ---------------------------------------------------------------- one bullet

def test_a_number_the_facts_lack_fails(ledger):
    assert bullet(ledger, "N1", "Built the dispatch API, serving 40 carrier integrations.", "dispatch-api") == []
    assert bullet(ledger, "N1", "Built the dispatch API, serving 50 carrier integrations.", "dispatch-api") == [
        "N1: number 50 not found in ['dispatch-api'] facts"]


def test_a_whole_number_never_hides_inside_another(ledger):
    assert bullet(ledger, "N1", "Served 4 integrations.", "dispatch-api") == ["N1: number 4 not found in ['dispatch-api'] facts"]


def test_a_technology_outside_the_projects_list_fails(ledger):
    assert bullet(ledger, "N1", "Built the dispatch API in Go on Kafka.", "dispatch-api") == [
        "N1: names 'Go', outside ['dispatch-api'] tech", "N1: names 'Kafka', outside ['dispatch-api'] tech"]


def test_a_banned_phrase_fails_and_a_larger_role_is_a_new_claim(ledger):
    assert bullet(ledger, "N1", "Led the dispatch API build.", "dispatch-api") == ["N1: contains forbidden phrase 'led'"]
    assert bullet(ledger, "N1", "Architected the dispatch API.", "dispatch-api") == ["N1: contains forbidden phrase 'architected'"]
    assert bullet(ledger, "N1", "Built the dispatch API.", "dispatch-api") == []


def test_held_and_interview_facts_back_nothing_on_a_page(ledger):
    assert bullet(ledger, "N1", "Built the dispatch API with 7 engineers.", "dispatch-api") == [
        "N1: number 7 not found in ['dispatch-api'] facts"]
    assert checks.check_bullet("N1", "Built the dispatch API with 7 engineers.", [project(ledger, "dispatch-api")],
                               all_tech=checks.all_tech(ledger["projects"]), held_bullet=True) == []


def test_a_derived_figure_counts_once_its_arithmetic_holds(ledger):
    assert bullet(ledger, "N2", "Cut median quote latency 3x.", "dispatch-api") == []
    fact = next(f for f in project(ledger, "dispatch-api")["facts"] if f["id"] == "DA2")
    fact["derived"] = [{"say": "4x", "from": ["300", "900"], "how": "ratio"}]
    assert checks.derived_problems(ledger) == ["dispatch-api: fact DA2: derived '4x' doesn't hold: ratio of 300 to 900 is 3"]
    with pytest.raises(ValueError, match="derived '4x' doesn't hold"):
        generated(ledger, "Cut latency.", "dispatch-api")


@pytest.mark.parametrize("say, source, how, holds", [
    ("about 67%", ["900", "300"], "percent_change", False),      # the change is minus 67 percent
    ("over 2x", ["300", "900"], "ratio", True),
    ("nearly 3x", ["300", "900"], "ratio", True),
    ("3x", ["300", "850"], "ratio", False),                      # 850 is not a value of the fact
    ("33%", ["300", "900"], "share", True),
    ("600 points", ["300", "900"], "point_change", True),
    ("3 percent", ["300", "900"], "ratio", False),               # not said as a ratio is
])
def test_derived_figures(ledger, say, source, how, holds):
    fact = next(f for f in project(ledger, "dispatch-api")["facts"] if f["id"] == "DA2")
    fact["derived"] = [{"say": say, "from": source, "how": how}]
    assert (checks.derived_problems(ledger) == []) is holds


# ---------------------------------------------------------------- text a model wrote

def test_generated_text_backed_by_its_project_passes(ledger):
    assert generated(ledger, "Cut median quote latency from 900 to 300 milliseconds by caching rate tables in Redis.",
                     "dispatch-api") == []


def test_a_held_value_from_anywhere_in_the_ledger_is_kept_off_the_page(ledger):
    fails = generated(ledger, "Rewrote the route planner on a team of seven.", "route-planner")
    assert "X1: states '7', which is kept off the page" in fails
    assert generated(ledger, "Rewrote the route planner in 7 days.", "route-planner") == [
        "X1: number 7 not found in ['route-planner'] facts"]   # a duration in days is no headcount, and still unbacked


def test_number_words_and_multiples_are_read_as_numbers(ledger):
    assert generated(ledger, "Reduced on-call pages over two quarters.", "route-planner") == []
    assert generated(ledger, "Reduced on-call pages over three quarters.", "route-planner") == [
        "X1: number word 'three' not found in ['route-planner'] facts"]
    assert generated(ledger, "Made quotes three times faster.", "dispatch-api") == []
    assert generated(ledger, "Made quotes five times faster.", "dispatch-api") == [
        "X1: number 5 not found in ['dispatch-api'] facts"]


def test_a_duration_must_be_a_period_of_the_project(ledger):
    assert generated(ledger, "Ran the dispatch API for 23 months.", "dispatch-api") == []
    assert generated(ledger, "Ran the dispatch API for one year.", "dispatch-api") == []
    assert generated(ledger, "Ran the dispatch API for five years.", "dispatch-api") == [
        "X1: duration 'five years' is not a period of ['dispatch-api']"]
    assert generated(ledger, "Four years of backend work at one company.", "dispatch-api", summary=True) == []


def test_generated_technology_names_match_in_any_case(ledger):
    assert generated(ledger, "Built the dispatch API with kafka.", "dispatch-api") == [
        "X1: names 'Kafka', outside ['dispatch-api'] tech"]
    assert generated(ledger, "Built the dispatch API on postgres.", "dispatch-api") == []     # not a ledger name: the name reader's


def test_inventory_terms_and_role_phrases_are_refused(ledger):
    assert generated(ledger, "Built the dispatch API in Python and Rust.", "dispatch-api") == [
        "X1: names 'Rust', which is not in the inventory"]
    assert generated(ledger, "As tech lead, built the dispatch API.", "dispatch-api") == [
        "X1: contains forbidden phrase 'tech lead'"]
    assert generated(ledger, "The factory floor used the dispatch API.", "dispatch-api") == []   # no CTO inside "factory"


def test_a_project_with_no_figures_takes_none(ledger):
    assert generated(ledger, "Built Lanternfish, a command-line tool that diffs SQLite schemas.", "lanternfish") == []
    assert "X1: holds the figure '300', and lanternfish takes no figures (no_figures)" in generated(
        ledger, "Built Lanternfish, used by 300 developers.", "lanternfish")
    fails = generated(ledger, "Cut latency from 900 to 300 milliseconds. Lanternfish has dozens of users.", "dispatch-api")
    assert fails == ["X1: holds the figure 'dozens' in a sentence naming Lanternfish, and lanternfish takes no figures (no_figures)",
                     "X1: number word 'dozens' not found in ['dispatch-api'] facts"]
    assert checks.figures("three tools, a third of them, end-to-end, third-party, 2 more") == ["three", "third", "2"]


def test_an_answer_fact_backs_an_answer_and_never_a_page(ledger):
    assert checks.answer_facts(ledger) == [("eval-harness", "EH3")]
    fact = project(ledger, "eval-harness")["facts"][2]
    fact.update(text="I moved to Tidewater Labs with 12 other engineers.", value="12")
    said = "I moved to Tidewater Labs with 12 other engineers."
    assert generated(ledger, said, "eval-harness", answer=True) == []
    assert generated(ledger, said, "eval-harness") == ["X1: number 12 not found in ['eval-harness'] facts",
                                                       "X1: states '12', which is kept off the page"]
    assert bullet(ledger, "W1", said, "eval-harness") == ["W1: number 12 not found in ['eval-harness'] facts"]


# ---------------------------------------------------------------- names: a model reads, code decides

def test_known_names_need_no_reader_and_unknown_ones_fail_closed(ledger):
    asked = []

    def fetch(todo):
        asked.extend(todo)
        return {key: list(key[1]) for key in todo}
    reader = checks.Reading(fetch=fetch)
    assert generated(ledger, "Built the Dispatch API in Python at Northwind.", "dispatch-api", name_check=True, reader=reader) == []
    assert asked == []                                    # every capitalized token is already a known name
    fails = generated(ledger, "Built the dispatch API in Python with Celery.", "dispatch-api", name_check=True, reader=reader)
    assert fails == ["X1: names 'Celery', not found in ['dispatch-api']"]
    assert asked == [("Built the dispatch API in Python with Celery.", ("Celery",))]
    word = checks.Reading(fetch=lambda todo: {key: [] for key in todo})       # the reader says it is a word, not a name
    assert generated(ledger, "Shipped the dispatch API before Friday.", "dispatch-api", name_check=True, reader=word) == []


def test_batched_reads_every_sentence_in_one_call(ledger):
    calls = []

    def fetch(todo):
        calls.append(sorted(todo))
        return {key: [] for key in todo}
    reader = checks.Reading(fetch=fetch)
    known = checks.known_names([project(ledger, "dispatch-api")], ledger)
    run = lambda r: (checks._unknown_names("Shipped it with Celery. Then moved to Flask.", known, r)
                     + checks._unknown_names("Tested with Faker.", known, r))
    assert checks.batched(reader, run) == [] and len(calls) == 1 and len(calls[0]) == 3
    assert checks.name_tokens("Used GPT-4, Node.js and C++ on PostgreSQL.") == ["Used", "GPT-4", "Node.js", "C++", "PostgreSQL"]


# ---------------------------------------------------------------- the candidate block

def test_the_example_candidate_block_is_clean(ledger, candidate_path):
    assert checks.check_candidate(ledger, candidate_path) == []
    assert checks.not_in_inventory(candidate_path) == ["Rust", "Scala", "PyTorch", "TensorFlow", "iOS"]
    assert checks.working_familiarity(candidate_path) == ["Terraform", "gRPC", "React"]


def test_a_missing_candidate_file_is_never_skipped(ledger, tmp_path):
    with pytest.raises(FileNotFoundError):
        checks.check_candidate(ledger, str(tmp_path / "candidate.md"))
    (tmp_path / "candidate.md").write_text("No inventory line here.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Not in the inventory"):
        checks.check_candidate(ledger, str(tmp_path / "candidate.md"))


def test_the_block_may_not_leak_a_held_value_or_a_banned_title(ledger, tmp_path):
    path = tmp_path / "candidate.md"
    path.write_text("Robin was tech\nlead of a team of 7.\n\n**Not in the inventory:** Rust, Kafka.\n", encoding="utf-8")
    assert checks.check_candidate(ledger, str(path)) == [
        "route-planner: tech lists 'Kafka', which " + str(path) + " says is not in the inventory",
        "candidate.md contains held value '7'", "candidate.md contains never_say phrase 'tech lead'"]


def test_a_printed_fact_may_not_restate_a_held_number(ledger, candidate_path):
    project(ledger, "route-planner")["facts"].append({"id": "RP9", "text": "Paired with 7 engineers from dispatch."})
    assert checks.check_candidate(ledger, candidate_path) == ["route-planner: fact RP9 contains held value '7'"]
    project(ledger, "route-planner")["facts"][-1]["text"] = "Cut a deploy from 7 minutes to 7.5 seconds."
    assert checks.check_candidate(ledger, candidate_path) == []       # 7 minutes is no headcount; 7.5 is another number


def test_held_values_match_in_any_form():
    assert checks.holds("15", "a team of 15.0") and not checks.holds("15", "in 2015") and not checks.holds("15", "15.5")
    assert checks.holds("40%", "about 40 per cent") and checks.holds("40%", "40percent")
    assert checks.held_values([{"audience": "hold", "facts": [{"value": "~35%; 500"}]}]) == ["35%", "500"]
    assert checks.digits("twenty-five engineers and fifteen more") == "25 engineers and 15 more"


def test_a_misspelt_audience_raises(ledger, candidate_path):
    project(ledger, "lanternfish")["facts"][0]["audience"] = "pages"
    with pytest.raises(ValueError, match="audience 'pages'"):
        checks.check_candidate(ledger, candidate_path)
    assert "lanternfish: fact LF1 has audience 'pages', not page, interview, hold, founding, answer" in checks.audience_problems(ledger)


# ---------------------------------------------------------------- ledger keys

def test_supersedes_names_another_fact_of_its_own_project(ledger):
    facts = project(ledger, "route-planner")["facts"]
    facts[1]["supersedes"] = ["RP1"]
    assert checks.superseded(ledger) == {"RP1": "RP2"} and checks.supersede_problems(ledger) == []
    facts[1]["supersedes"] = ["DA1"]
    assert checks.supersede_problems(ledger) == ["route-planner: fact RP2 supersedes DA1, which isn't another fact of route-planner"]


def test_meta_lists_must_name_bank_bullets(ledger, bank):
    assert checks.employer_short(ledger) == {"Northwind Freight Systems": "Northwind"}
    ledger["meta"]["credential_lines"] = ["N6", "Z9"]
    ledger["meta"]["two_achievements"] = [["N1", "N2"]]
    assert checks.two_achievements(ledger, bank) == {frozenset(("N1", "N2")), frozenset(("N1", "N2b"))}
    fails = checks.check_bank(ledger, bank, "bullets.tex")
    assert fails == ["meta.credential_lines names bullets the bank doesn't hold: ['Z9']"]


def test_an_entry_shown_only_when_the_posting_asks_for_it():
    items = [{"text": "5 years of Python"}, {"text": "Experience building LLM agents"}]
    assert checks.entry_asked(items, [r"\bLLMs?\b", r"\bagents?\b"]) == items[1]
    assert checks.entry_asked(items, []) is None and checks.entry_asked(items, [r"\bRust\b"]) is None


def test_period_lengths():
    assert checks.period_months("2019-03 to 2021-02") == 23 and checks.period_months("2019 to 2021") == 24
    assert checks.period_months("2019") is None
    assert checks.unmentioned_tech([{"id": "p", "tech": ["Go", "C"], "facts": [{"text": "Wrote it in Go and C++."}]}]) == [("p", "C")]
