"""Layer 2 (verify/ai_tells.py): the vocabulary and punctuation that mark text as machine-written."""

from jobagent.verify import ai_tells

DASH = "\u2014"


def item(text, kind="bullet", where="N1"):
    return {"where": where, "text": text, "kind": kind}


def rules(report, level="hard"):
    return [(hit["rule"], hit["token"]) for hit in report[level]]


def test_clean_text_passes():
    report = ai_tells.check_ai_tells([item("Built the dispatch API in Python."), item("Cut latency 3×.")])
    assert report["hard"] == [] and report["contraction_rate"] == 0.0


def test_a_long_dash_is_a_hard_failure_with_its_offset():
    report = ai_tells.check_ai_tells([item(f"Built the API {DASH} fast.")])
    assert ("em dash", DASH) in rules(report)
    assert report["hard"][0]["offset"] == 14 and report["hard"][0]["where"] == "N1"
    assert ("en dash in prose", "\u2013") in rules(ai_tells.check_ai_tells([item("2019\u20132021")]))


def test_banned_vocabulary_with_its_inflections():
    assert ai_tells.banned_words("Leveraged a robust, seamless pipeline; utilization stayed low.") == ["leveraged", "robust", "seamless"]
    report = ai_tells.check_ai_tells([item("Spearheaded Kubernetes orchestration.")])
    assert rules(report) == [("banned vocabulary", "spearheaded")]          # "orchestration" the noun is a technical term


def test_a_resume_is_plain_ascii_with_no_markdown_or_semicolons():
    report = ai_tells.check_ai_tells([item("Built **fast** café tools; shipped -- twice.")])
    assert {rule for rule, _ in rules(report)} == {"semicolon in a bullet", "markdown", "double hyphen",
                                                   "character outside plain ASCII and ×"}
    letter = ai_tells.check_ai_tells([item("I built café tools; they shipped.", kind="answer")], kind="letter")
    assert letter["hard"] == []


def test_warnings_never_fail():
    bullets = [item("Built one thing, two things, and three things."), item("Cut cost, time, and noise."), item("Ran it.")]
    report = ai_tells.check_ai_tells(bullets + [item("Builds services; ships them.", kind="summary")])
    assert report["hard"] == []
    assert rules(report, "warn") == [("semicolon in the summary", ";"), ("every bullet opens in the past tense", ""),
                                     ("a tricolon in over half the bullets", "")]


def test_constructions_are_reported():
    report = ai_tells.check_ai_tells([item("I successfully shipped it. It's not about speed.", kind="answer")], kind="letter")
    assert [hit["rule"] for hit in report["constructions"]] == ["not about", "success marker"]
    assert report["contraction_rate"] == 0.5


def test_stock_phrases_in_any_case_and_spelling():
    assert ai_tells.stock_phrases("I'm excited to apply. I am a Team-Player with a proven track record!") == [
        "I am excited to apply", "proven track record", "team player"]
    assert ai_tells.stock_phrases("I built the planner and kept it running.") == []


def test_a_candidate_s_own_sentence_is_exempt_only_word_for_word():
    own = "This is honestly my dream job."
    assert ai_tells.stock_phrases(f"I build tools. {own}") == ["dream job"]
    assert ai_tells.stock_phrases(f"I build tools. {own}", exempt_sentences=(own,)) == []
    assert ai_tells.stock_phrases("This is my dream job.", exempt_sentences=(own,)) == ["dream job"]
