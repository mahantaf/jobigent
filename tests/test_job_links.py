"""
Two kinds of job links read right: a Greenhouse form opened by itself, and an Ashby board whose name holds a space or
another escaped character. Tests docs/architecture.md §5 (How `ingest_url` ingests) and §2.2 (stage 2's board links).

No network and no model: the board's fetch is a stub.
"""

import json

import httpx
import pytest

from jobagent import ats, db
from jobagent.agents import apply, discover, open_check
from jobagent.ats import ashby, greenhouse_form

HOSTS = ("boards.greenhouse.io", "job-boards.greenhouse.io")
JOB = "0b1c2d3e-1111-2222-3333-444455556666"
SPELLINGS = ("Acme Inc", "Acme%20Inc", "Acme+Inc")


# ------------------------------------------------------------- Greenhouse's embed addresses (§5)

@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("rest, want", [
    ("job_app?for=acme&token=123", ("greenhouse", "acme", "123")),
    ("job_app/?token=123&for=Acme&gh_src=x#app", ("greenhouse", "Acme", "123")),
    ("job_board?for=acme", ("greenhouse", "acme", None)),
    ("job_board?b=1&for=acme", ("greenhouse", "acme", None)),
    ("job_app?for=acme", None), ("job_app?for=acme&token=", None), ("job_app?for=acme&token=12x", None),
    ("job_app?for=acme&token=²", None), ("job_app?token=123", None), ("job_app?for=a/b&token=123", None),
    ("job_app?for=acme&gh_jid=123", None), ("job_app/confirmation?for=acme&token=123", None),
    ("job_board", None), ("job_board/js?for=acme", None), ("jobs/7?for=acme&token=123", None), ("", None),
])
def test_an_embed_address_names_its_job_or_its_board(host, rest, want):
    assert ats.recognize(f"https://{host}/embed/{rest}") == want


def test_the_form_address_the_tool_builds_is_read_back():
    assert ats.recognize(greenhouse_form.EMBED_PAGE.format(slug="acme", job_id=7)) == ("greenhouse", "acme", "7")


def test_an_embed_address_leads_to_the_same_form_as_before():
    link = greenhouse_form.EMBED_PAGE.format(slug="acme", job_id=7)
    assert apply.link_form(None, link, 0)[0] == apply.embed_link(link) == "https://job-boards.greenhouse.io/acme/jobs/7"


# ------------------------------------------------------------- an Ashby board's name (§2.2)

@pytest.mark.parametrize("name", SPELLINGS)
def test_a_space_in_an_ashby_name_is_one_board_in_a_link_and_a_page(name):
    link = f"https://jobs.ashbyhq.com/{name}"
    assert ats.recognize(f"{link}/{JOB}") == ("ashby", "Acme%20Inc", JOB)
    assert ats.recognize(link) == ("ashby", "Acme%20Inc", None)
    for text in (link, f"{link}/{JOB}", f'<a href="{link}">x</a>', f"<a href='{link}/{JOB}?src=x'>x</a>",
                 json.dumps({"url": f"{link}/{JOB}"}).replace("/", "\\/"), f"&quot;{link}&quot;"):
        found = ats.fingerprints(text)                # a name with a bare space is followed by its first word (issue 2434)
        assert found == [("ashby", "Acme%20Inc")] + [("ashby", "Acme")] * (" " in name), text


@pytest.mark.parametrize("text, want", [
    ("see https://jobs.ashbyhq.com/Acme%20Inc/1 now", ["Acme%20Inc"]),
    ('x="?u=https%3A%2F%2Fjobs.ashbyhq.com%2FAcme%2520Inc%2F1"', ["Acme%20Inc"]),   # a link inside a link
    ('x="?t=https%3A%2F%2Fjobs.ashbyhq.com%2Facme+is+hiring"', ["acme"]),            # there, + is the text's own space
    ("jobs.ashbyhq.com/Lowe%27s", ["Lowe%27s"]), ("jobs.ashbyhq.com/zo%C3%AB/1", ["zo%C3%AB"]),
    ("jobs.ashbyhq.com/acme%2F1", ["acme"]), ("jobs.ashbyhq.com/acme%3Fa%3D1", ["acme"]),
    ("jobs.ashbyhq.com/acme%22%3E", ["acme"]), ("jobs.ashbyhq.com/acme%zz", ["acme"]),
    ("Our jobs: https://jobs.ashbyhq.com/acme for all roles.", ["acme"]),
    ("Jobs: https://jobs.ashbyhq.com/acme. More", ["acme"]), ('"https://jobs.ashbyhq.com/acme%20"', ["acme"]),
    ('"https://jobs.ashbyhq.com/Acme Inc" "https://jobs.ashbyhq.com/Acme%20Inc" jobs.ashbyhq.com/b', ["Acme%20Inc", "Acme", "b"]),
])
def test_a_page_names_an_ashby_board_whole(text, want):
    assert ats.fingerprints(text) == [("ashby", name) for name in want]


def test_the_other_boards_names_end_where_they_did():
    assert ats.fingerprints("jobs.lever.co/acme%20inc boards.greenhouse.io/beta+x") == [("lever", "acme"), ("greenhouse", "beta")]


def test_a_careers_page_leads_to_the_board_it_names(monkeypatch):
    asked = []

    def fetch_board(kind, slug, *, client):
        asked.append((kind, slug))
        return [{"title": "Engineer"}], []
    monkeypatch.setattr(ats, "fetch_board", fetch_board)
    hit, answered, _ = discover.scan_careers(f"https://jobs.ashbyhq.com/Acme%20Inc/{JOB}", client=None)
    assert (hit[:2], answered, asked) == (("ashby", "Acme%20Inc"), True, [("ashby", "Acme%20Inc")])


# ------------------------------------------------------------- the name Ashby's posting call is sent (§2.3, §2.7)

@pytest.fixture
def named():
    """Ashby's posting call as it answers: the job for the board's name in words, null for any other spelling."""
    sent = []

    def answer(request):
        sent.append(json.loads(request.content)["variables"]["organizationHostedJobsPageName"])
        return httpx.Response(200, json={"data": {"jobPosting": {"id": JOB} if sent[-1] == "Acme Inc" else None}})
    with ats.client(httpx.MockTransport(answer)) as client:
        yield client, sent


@pytest.mark.parametrize("name", SPELLINGS)
def test_the_open_check_asks_ashby_for_the_board_in_words(conn, named, monkeypatch, name):
    monkeypatch.setattr(open_check, "sleep", lambda s: None)
    client, sent = named
    assert open_check.read_one(conn, f"https://jobs.ashbyhq.com/{name}/{JOB}", client=client, where_of={})[0] == "open"
    assert sent == ["Acme Inc"]


@pytest.mark.parametrize("name", SPELLINGS)
def test_the_form_read_asks_ashby_for_the_board_in_words(named, name):
    client, sent = named
    _, slug, job_id, _ = apply.form_source(f"https://jobs.ashbyhq.com/{name}/{JOB}")
    assert ashby.form_fetch(slug, job_id, client=client) == {"id": JOB} and sent == ["Acme Inc"]


# ------------------------------------------------------------- one posting whichever address (§5)

@pytest.fixture
def board(monkeypatch):
    """Each board lists one job, at its canonical address under the slug asked for."""
    asked = []

    def fetch_board(kind, slug, *, client):
        asked.append((kind, slug))
        return [{"title": "Software Engineer", "location": "New York, NY", "remote": None, "jd_html": None,
                 "url": ats.posting_url(kind, slug, 123 if kind == "greenhouse" else JOB), "jd": "Build the product. " * 20}], []
    monkeypatch.setattr(ats, "fetch_board", fetch_board)
    return asked


def add(conn, url):
    return discover.ingest_url({"url": url}, conn=conn, job_id=1)


FORM, PAGE = "https://boards.greenhouse.io/embed/job_app?for=acme&token=123", "https://job-boards.greenhouse.io/acme/jobs/123"


@pytest.mark.parametrize("first, second, url", [
    (FORM, PAGE, PAGE), (PAGE, FORM, PAGE),
    *((f"https://jobs.ashbyhq.com/{a}/{JOB}", f"https://jobs.ashbyhq.com/{b}/{JOB}", f"https://jobs.ashbyhq.com/Acme%20Inc/{JOB}")
      for a, b in zip(SPELLINGS, SPELLINGS[1:] + SPELLINGS[:1])),
])
def test_a_job_added_by_both_addresses_is_one_posting(conn, board, first, second, url):
    one, two = add(conn, first), add(conn, second)
    assert (one["created"], two["created"], two["posting_id"]) == (True, False, one["posting_id"])
    assert [r["url"] for r in conn.execute("SELECT url FROM posting")] == [url]
    assert discover.known_posting(conn, second)["id"] == one["posting_id"]


@pytest.mark.parametrize("stored", SPELLINGS)
def test_a_company_stored_with_another_spelling_keeps_its_board_and_its_links(conn, board, stored):
    held = db.insert(conn, "company", {"name": "Acme Inc", "ats": "ashby", "ats_slug": stored})
    got = add(conn, f"https://jobs.ashbyhq.com/acme+inc/{JOB}")
    assert got["company_id"] == held and board == [("ashby", stored)]
    assert db.get(conn, "posting", got["posting_id"])["url"] == f"https://jobs.ashbyhq.com/{stored}/{JOB}"
    assert db.company_by_slug(conn, "ashby", "Acme%20Labs") is None


# ------------------------------------------------------------- the site SQL keeps (§5, The time budget)

@pytest.mark.parametrize("link", [FORM, FORM.replace("boards.", "job-boards."), "https://job-boards.greenhouse.io/embed/job_board?for=acme",
                                  *(f"https://jobs.ashbyhq.com/{name}/{JOB}" for name in SPELLINGS)])
def test_sql_leaves_these_links_to_recognize(conn, link):
    (place,) = conn.execute(f"SELECT {db._PLACE} FROM (SELECT NULL AS apply_url, ? AS url, 3 AS company_id)", (link,)).fetchone()
    assert json.loads(place) == [None, link, 3]
    assert db._site(link, None, "lever") == ats.recognize(link)[0]
