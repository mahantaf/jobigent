"""Layer 3's deterministic half (verify/clarity.py): would a reader from another industry get the bullet in one read?"""

import pytest

from jobagent.verify import clarity
from jobagent.verify.ledger import load_bank


@pytest.fixture
def words(ledger):
    tech, plain, domain_of = clarity.vocabulary(ledger)
    return {"tech": tech, "plain": plain, "domain_of": domain_of, "standards": clarity.standards_of(ledger)}


def test_the_example_bank_is_clear(ledger, bank_path):
    flagged, page_bullets = clarity.check_bank(ledger, load_bank(bank_path))
    assert flagged == [] and page_bullets == 10


def test_long_and_the_warning_before_it(words):
    text = "Built " + " ".join(["word"] * 40) + "."
    assert clarity.bullet_issues(text, **words) == ["long (41 words, over 40)"]
    assert clarity.bullet_warnings("Built " + " ".join(["word"] * 34)) == ["long (35 words, past 32; 40 fails)"]
    assert clarity.bullet_warnings("Built a short thing.") == []
    tagged = "Built " + " ".join(["word"] * 39) + " (Example Conference 2024)."
    assert clarity.bullet_issues(tagged, **words) == []           # a trailing venue tag isn't counted


def test_a_trailing_explanation_is_flagged_and_a_starting_point_is_not(words):
    flagged = lambda text: any(i.startswith("explains") for i in clarity.bullet_issues(text, **words))
    assert flagged("Cached rate tables so quotes return faster.")
    assert flagged("Cached rate tables since 90% of requests repeat.")
    assert not flagged("Kept the planner running since 2021 with no outage.")
    assert not flagged("Kept the planner running since its launch, and so on.")


def test_density_counts_technologies_and_never_standards(words):
    text = "Built the API in Python, FastAPI, PostgreSQL, Redis and Kafka to the OpenAPI standard."
    assert clarity.bullet_issues(text, **words) == ["dense (5 technologies: FastAPI, Kafka, PostgreSQL, Python, Redis)"]
    assert clarity.technologies("Used Express and Express.js with GPT-3.5.", {"Express.js", "GPT", "GPT-3.5"}) == ["Express.js", "GPT-3.5"]


def test_numbers_a_reader_must_hold(words):
    assert clarity.quantities("Cut latency from 900 to 300 milliseconds in 2022 for 40 carriers, scores 0-10.") == ["900", "40", "0"]
    text = "Cut 4 queues, 12 jobs, 30 alerts and 55 dashboards."
    assert clarity.bullet_issues(text, **words) == ["numbers (4: 4, 12, 30, 55)"]


def test_one_achievement_a_bullet(words):
    text = "Built the planner, scaled it to every depot, cut its cost and replaced the old one."
    assert clarity.bullet_issues(text, **words) == ["ideas (built, cut, replaced, scaled)"]
    assert clarity.bullet_issues("Built the planner, then moved every depot to it.", **words) == ["ideas (built, moved + then)"]
    assert clarity.main_verbs("Built a unified API to cut overhead, with a retry loop built on Kafka.") == {"built"}


def test_a_parenthesized_list_of_four_is_a_table(words):
    assert clarity.bullet_issues("Built adapters (rail, road, air, sea) for dispatch.", **words) == ["list (4 items in parentheses)"]


def test_jargon_has_a_plain_alternative_unless_the_reader_shares_the_domain(words):
    text = "Built drayage scheduling for LTL carriers."
    assert clarity.bullet_issues(text, **words) == ['jargon ("drayage" -> "short-haul trucking")',
                                                    'jargon ("LTL" -> "shared-truck shipments")']
    assert clarity.bullet_issues(text, **words, domain="logistics") == []


def test_a_figure_in_a_no_figures_bullet_is_flagged(ledger, bank_path):
    bank = load_bank(bank_path)
    bank["S1"] = ("lanternfish", "Built Lanternfish, a tool with 300 users that diffs SQLite schemas.")
    assert clarity.check_bank(ledger, bank)[0] == [("S1", ["figures (300: no figure in a no_figures project's bullet)"])]


def test_summary_sentences_state_the_work_not_the_record():
    issues = clarity.summary_issues(["Builds backend services in Python.", "The record joins services with research.",
                                     "This work bridges evaluation and platform engineering."])
    assert [i for i, _ in issues] == [2, 3]
    assert clarity.record_sentence("Builds backend services.") is None
    assert clarity.summary_sentences(r"Builds services in Python. Cut latency by 60\%.") == [
        "Builds services in Python.", "Cut latency by 60%."]


def test_a_summary_never_restates_a_bullet():
    bullets = [("N2", "Cut median quote latency from 900 to 300 milliseconds by caching rate tables in Redis.")]
    assert clarity.summary_copies(["Builds fast services.", "Brought latency down from 900 milliseconds."], bullets) == [
        (2, "N2", "repeats N2's number 900")]
    assert clarity.summary_copies(["Known for caching rate tables in a shared store."], bullets) == []
    copied = clarity.summary_copies(["Cut cost by caching rate tables in a store nearby."], [("N9", "Won by caching rate tables in a store nearby.")])
    assert len(copied) == 1 and copied[0][:2] == (1, "N9") and copied[0][2].startswith('repeats N9\'s words "')


def test_a_summary_names_only_tools_the_posting_asks_for():
    tech = {"Python", "Kafka", "LLM agents"}
    summary = ["Builds Python services on Kafka.", "Ships LLM agents."]
    assert clarity.summary_tools(summary, tech, ["Strong Python", "Experience with agents built on large language models"]) == [(1, "Kafka")]
    assert clarity.summary_tools(summary, tech, ["Python and Kafka"]) == [(2, "LLM agents")]


def test_layout_helpers_over_plain_id_lists(ledger):
    pairs, selections = clarity.pairs_of(ledger), clarity.selections_of(ledger)
    assert clarity.pair_breaks(["N3", "N4", "N5"], pairs) == []
    assert clarity.pair_breaks(["N4", "N3"], pairs) == [("N4", ["N3"], None)]
    assert clarity.selection_breaks(["N3", "N6", "N5"], selections) == [("N6", "N5")]
    assert clarity.over_cap(["N1"] * 8) == 2 and clarity.over_cap(["N1"] * 6) == 0
    assert clarity.missing_pins(["N2", "N3"], "A", clarity.pinned_of(ledger)) == ["N1"]


def test_a_page_prints_one_version_of_a_piece_of_work(ledger):
    groups = clarity.versions_of(ledger)
    assert clarity.version_problems(ledger) == []
    assert clarity.version_clashes(["N1", "N2", "N3", "N2b"], groups) == [("N2b", "N2")]
    ledger["projects"][0]["versions"][0]["bullets"].append("W1")
    assert clarity.version_problems(ledger) == ["dispatch-api: versions names W1, which it doesn't back"]
