"""The Eightfold reader on hand-written replies: links, filters, the site's domain, both APIs, descriptions."""

import httpx
import pytest

from jobagent import ats
from jobagent.ats import eightfold

HOST = "careers.tidewater.example"
LINK = f"https://{HOST}/careers?query=backend&filter_team=eng,data&pid=555&start=20&location=Portland"
SITE_PAGE = '<html><script>window.config = {"domain": "tidewater.example", "configPath": "x"}</script><!-- eightfold --></html>'


def position(n: int, **more) -> dict:
    return {"id": 1000 + n, "name": f"Software Engineer {n}", "locations": ["Portland, OR", "Remote"],
            "workLocationOption": "hybrid", "postedTs": 1700000000 + n, **more}


def site_of(results, *, pcsx=True):
    """A handler for a site of `results`, ten a page, over PCSX or, when `pcsx` is False, the older apply API."""
    def handler(request: httpx.Request) -> httpx.Response:
        path, query = request.url.path, dict(request.url.params.multi_items())
        if path == "/careers":
            return httpx.Response(200, text=SITE_PAGE)
        start = int(query.get("start", 0))
        if path == "/api/pcsx/search":
            if not pcsx:
                return httpx.Response(403)
            return httpx.Response(200, json={"data": {"positions": results[start:start + 10], "count": len(results)}})
        if path == "/api/apply/v2/jobs":
            return httpx.Response(200, json={"positions": results[start:start + 10], "count": len(results)})
        if path == "/api/pcsx/position_details":
            if not pcsx:
                return httpx.Response(403)
            found = [r for r in results if str(r["id"]) == query["position_id"]]
            return httpx.Response(200, json={"data": {**found[0], "jobDescription": "<p>Build the harness.</p>"}}) if found \
                else httpx.Response(404)
        if path.startswith("/api/apply/v2/jobs/"):
            found = [r for r in results if str(r["id"]) == path.rsplit("/", 1)[1]]
            return httpx.Response(200, json={**found[0], "job_description": "<p>Build the harness.</p>"}) if found \
                else httpx.Response(404)
        return httpx.Response(404)
    return handler


def test_links():
    assert eightfold.recognized("https://tidewater.eightfold.ai/careers")
    assert eightfold.recognized(LINK) and not eightfold.recognized(f"https://{HOST}/careers")
    assert eightfold.searchable(f"https://{HOST}/careers") and not eightfold.searchable(f"https://{HOST}/about")
    assert eightfold.job_ref(f"https://{HOST}/careers/job/1003") == (HOST, "1003")
    assert eightfold.job_ref(LINK) == (HOST, "555")
    assert eightfold.job_ref(f"https://{HOST}/careers?query=backend") is None
    assert eightfold.posting_url(HOST, 1003) == f"https://{HOST}/careers/job/1003"


def test_filters_drop_paging_and_split_at_commas():
    assert eightfold.filters(LINK) == [("query", "backend"), ("filter_team", "eng"), ("filter_team", "data"),
                                       ("location", "Portland")]
    reordered = f"https://{HOST}/careers?location=Portland&filter_team=data,eng&query=backend&pid=9"
    assert eightfold.search_key(LINK) == eightfold.search_key(reordered)


def test_the_site_names_its_own_domain(served):
    client, seen = served(site_of([]))
    where = eightfold.site(client, LINK)
    assert (where.host, where.domain, where.api) == (HOST, "tidewater.example", "pcsx")
    assert eightfold.site(client, LINK + "&domain=Given.Example").domain == "given.example" and len(seen) == 1
    client, _ = served(lambda request: httpx.Response(200, text="<html>an ordinary careers page</html>"))
    with pytest.raises(eightfold.NotASite):
        eightfold.site(client, LINK)


def test_search_reads_every_page_to_the_count(served):
    client, seen = served(site_of([position(n) for n in range(23)]))
    found = eightfold.search(client, LINK)
    assert found["complete"] is True and found["pages"] == 3 and len(found["postings"]) == 23
    searches = [r for r in seen if r.url.path == "/api/pcsx/search"]
    assert [dict(r.url.params.multi_items())["start"] for r in searches] == ["0", "10", "20"]
    assert searches[0].url.params.multi_items() == [("domain", "tidewater.example"), ("query", "backend"),
                                                    ("filter_team", "eng"), ("filter_team", "data"),
                                                    ("location", "Portland"), ("start", "0")]
    first = found["postings"][0]
    assert first == {"title": "Software Engineer 0", "location": "Portland, OR; Remote", "url": f"https://{HOST}/careers/job/1000",
                     "jd": None, "remote": False, "jd_html": None, "posted": 1700000000}


def test_a_site_whose_first_api_refuses_falls_back_and_remembers(served):
    client, seen = served(site_of([position(n) for n in range(12)], pcsx=False))
    where = eightfold.site(client, LINK)
    found = eightfold.search(client, LINK, where)
    assert where.api == "apply" and len(found["postings"]) == 12
    assert sum(r.url.path == "/api/pcsx/search" for r in seen) == 1
    assert eightfold.describe(client, where, "1003") == ("Build the harness.", "<p>Build the harness.</p>")


def test_results_that_will_not_parse_are_listed(served):
    client, _ = served(site_of([position(1), {"id": "abc", "name": "Bad id"}, position(2, name=" "), position(1)]))
    found = eightfold.search(client, LINK)
    assert [p["title"] for p in found["postings"]] == ["Software Engineer 1"]
    assert found["errors"] == [{"url": None, "error": "ValueError: position id 'abc'"},
                               {"url": f"https://{HOST}/careers/job/1002", "error": "ValueError: name: empty"}]


def test_one_job_read_alone(served):
    client, _ = served(site_of([position(3)]))
    where = eightfold.site(client, LINK)
    job = eightfold.job(client, where, "1003")
    assert job == {"title": "Software Engineer 3", "location": "Portland, OR; Remote", "url": f"https://{HOST}/careers/job/1003",
                   "jd": "Build the harness.", "remote": False, "jd_html": "<p>Build the harness.</p>"}
    with pytest.raises(ats.BoardError) as e:
        eightfold.job(client, where, "4040")
    assert e.value.status == 404
