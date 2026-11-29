"""HTML to text, as a browser shows it, and URL recognition (ats/__init__.py)."""

from jobagent import ats


def test_block_elements_break_lines_and_inline_ones_do_not():
    text = ats.html_to_text("<p>Build the <strong>dispatch</strong> API.</p><ul><li>Python</li><li>PostgreSQL</li></ul>")
    assert text.splitlines() == ["Build the dispatch API.", "", "Python", "", "PostgreSQL"]


def test_script_and_style_text_is_dropped():
    assert ats.html_to_text("<p>Shown</p><script>hidden()</script><style>p{color:red}</style>") == "Shown"


def test_invisible_characters_and_non_breaking_spaces_go():
    assert ats.html_to_text("<p>Go\u00a0and\u200b Kafka\u00ad</p>") == "Go and Kafka"


def test_unparsed_markup_at_the_end_is_kept_and_noted():
    notes = []
    text = ats.html_to_text("<p>Requirements</p><!-- never closed: must hold a licence", notes, "content")
    assert "must hold a licence" in text
    assert notes == ["content: unparsed markup at the end; its text kept with the tags stripped"]


def test_clean_collapses_blank_runs_and_trailing_spaces():
    assert ats.clean("one   \n\n\n\ntwo\u00a0three  ") == "one\n\ntwo three"


def test_recognize_the_three_board_shapes():
    assert ats.recognize("https://job-boards.greenhouse.io/northwind/jobs/4100001?gh_src=x") == ("greenhouse", "northwind", "4100001")
    assert ats.recognize("https://boards.greenhouse.io/northwind") == ("greenhouse", "northwind", None)
    assert ats.recognize("https://boards.greenhouse.io/northwind?gh_jid=4100001") == ("greenhouse", "northwind", "4100001")
    assert ats.recognize("https://boards.greenhouse.io/embed/job_app?for=northwind") is None
    assert ats.recognize("https://jobs.lever.co/tidewater/0b6f0c1e/apply") == ("lever", "tidewater", "0b6f0c1e")
    assert ats.recognize("https://jobs.ashbyhq.com/Northwind/c0ffee/application") == ("ashby", "Northwind", "c0ffee")
    assert ats.recognize("https://jobs.ashbyhq.com/northwind") == ("ashby", "northwind", None)


def test_recognize_yc_pages_and_search_platforms():
    assert ats.recognize("https://www.ycombinator.com/companies/lanternfish") == ("ycombinator", "lanternfish", None)
    assert ats.recognize("https://www.ycombinator.com/companies/lanternfish/jobs/aB3-backend-engineer") == (
        "ycombinator", "lanternfish", "aB3-backend-engineer")
    assert ats.recognize("https://northwind.wd5.myworkdayjobs.com/en-US/Careers/details/Backend-Engineer_R001234") == (
        "workday", "northwind.wd5.myworkdayjobs.com/careers", "Backend-Engineer_R001234")
    assert ats.recognize("https://northwind.wd5.myworkdayjobs.com/Careers?jobFamily=abc") == (
        "workday", "northwind.wd5.myworkdayjobs.com/careers", None)
    assert ats.recognize("https://careers.tidewater.example/careers/job/123456") == (
        "eightfold", "careers.tidewater.example", "123456")
    assert ats.recognize("https://tidewater.eightfold.ai/careers?query=backend") == ("eightfold", "tidewater.eightfold.ai", None)


def test_recognize_refuses_everything_else():
    for url in ("https://example.com/jobs/1", "https://jobs.lever.co/", "https://jobs.lever.co/a/b/c/d",
                "https://job-boards.greenhouse.io/northwind/jobs/café", "not a url"):
        assert ats.recognize(url) is None


def test_posting_url_is_canonical():
    assert ats.posting_url("greenhouse", "northwind", 4100001) == "https://job-boards.greenhouse.io/northwind/jobs/4100001"
    assert ats.posting_url("lever", "tidewater", "abc") == "https://jobs.lever.co/tidewater/abc"
    assert ats.posting_url("ashby", "northwind", "abc") == "https://jobs.ashbyhq.com/northwind/abc"


def test_fingerprints_in_page_order_yc_last_without_repeats():
    page = ('<a href="https://www.ycombinator.com/companies/lanternfish">YC</a>'
            '<script src="https:\\/\\/boards.greenhouse.io\\/embed\\/job_board\\/js?for=northwind"></script>'
            '<a href="https://jobs.lever.co/tidewater">Jobs</a>'
            '<a href="https://JOBS.LEVER.CO/tidewater/abc">One job</a>'
            '<iframe src="https://boards.greenhouse.io/embed/job_board?for=northwind"></iframe>')
    assert ats.fingerprints(page) == [("lever", "tidewater"), ("greenhouse", "northwind"), ("ycombinator", "lanternfish")]


def test_platform_of_a_search_link():
    assert ats.platform_of("https://northwind.wd5.myworkdayjobs.com/Careers").NAME == "workday"
    assert ats.platform_of("https://example.com/about") is None
    assert ats.platform_of("https://example.com/about", default="eightfold").NAME == "eightfold"
