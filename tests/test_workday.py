"""The Workday reader on hand-written replies: links, filters, paging to the total, descriptions."""

import json

import httpx
import pytest

from jobagent import ats
from jobagent.ats import workday

HOST = "northwind.wd5.myworkdayjobs.com"
LINK = f"https://{HOST}/en-US/Careers?q=backend&jobFamily=eng&jobFamily=data&locations=den&timeType=full"
API = f"https://{HOST}/wday/cxs/northwind/Careers"


def result(n: int, **more) -> dict:
    return {"title": f"Backend Engineer {n}", "externalPath": f"/job/Denver-CO/Backend-Engineer-{n}_R00{n:04d}",
            "locationsText": "Denver, CO", "postedOn": "Posted 3 Days Ago", **more}


@pytest.fixture
def site(monkeypatch):
    """A Workday site of 45 results, answered through workday.transport (the reader never uses the caller's client)."""
    seen = []
    results = [result(n) for n in range(45)]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/approot"):
            return httpx.Response(200, json={"facets": ["jobFamily", "locations"]})
        if path.endswith("/jobs"):
            asked = json.loads(request.content)
            page = results[asked["offset"]:asked["offset"] + asked["limit"]]
            return httpx.Response(200, json={"total": len(results) if asked["offset"] == 0 else 0, "jobPostings": page})
        if path.endswith("/job/Backend-Engineer-7_R000007"):
            return httpx.Response(200, json={"jobPostingInfo": {
                "title": " Backend Engineer 7 ", "location": "Denver, CO", "additionalLocations": ["Portland, OR", "Denver, CO"],
                "remoteType": "Hybrid", "jobDescription": "<p>Build the <b>dispatch</b> API.</p><ul><li>Python</li></ul>"}})
        return httpx.Response(404, json={})
    monkeypatch.setattr(workday, "transport", lambda: httpx.MockTransport(handler))
    return seen


def test_links():
    assert workday.recognized(LINK) and workday.recognized(f"https://{HOST}/Careers/details/X_R1")
    assert not workday.recognized(f"https://{HOST}/Careers/login") and not workday.recognized("https://example.com/Careers")
    assert workday.host_of(LINK) == f"{HOST}/careers"
    assert workday.job_ref(f"https://{HOST}/en-US/Careers/job/Denver-CO/Backend-Engineer_R000007/apply/autofill") == (
        f"{HOST}/careers", "Backend-Engineer_R000007")
    assert workday.job_ref(LINK) is None
    assert workday.posting_url(f"{HOST}/careers", "X_R1") == f"https://{HOST}/careers/details/X_R1"


def test_two_links_with_the_same_filters_are_one_search():
    other = f"https://{HOST}/Careers/details/X_R1?locations=den&jobFamily=data&jobFamily=eng&timeType=full&q=backend"
    assert workday.search_key(LINK) == workday.search_key(other)
    assert workday.search_key(LINK) != workday.search_key(LINK.replace("q=backend", "q=platform"))
    assert workday.filters(LINK) == ("backend", {"jobFamily": ["eng", "data"], "locations": ["den"], "timeType": ["full"]})


def test_search_reads_every_page_to_the_total(site):
    found = workday.search(None, LINK)
    assert found["complete"] is True and found["pages"] == 3 and len(found["postings"]) == 45
    assert found["left_out"] == ["timeType"]             # a filter the site doesn't take is left out, and named
    searches = [json.loads(r.content) for r in site if r.url.path.endswith("/jobs")]
    assert [s["offset"] for s in searches] == [0, 20, 40]
    assert searches[0] == {"appliedFacets": {"jobFamily": ["eng", "data"], "locations": ["den"]}, "limit": 20, "offset": 0,
                           "searchText": "backend"}
    assert sum(r.url.path.endswith("/approot") for r in site) == 1
    first = found["postings"][0]
    assert first["url"] == f"https://{HOST}/careers/details/Backend-Engineer-0_R000000"
    assert first["title"] == "Backend Engineer 0" and first["location"] == "Denver, CO"
    assert first["jd"] is None and first["remote"] is None and first["posted"] > 0


def test_a_result_that_will_not_parse_is_listed_and_the_rest_land(monkeypatch):
    page = [result(1), {"title": "No path"}, result(2, title="  "), result(1)]
    replies = {"/approot": {}, "/jobs": {"total": 4, "jobPostings": page}}
    monkeypatch.setattr(workday, "transport", lambda: httpx.MockTransport(
        lambda request: httpx.Response(200, json=next(v for k, v in replies.items() if request.url.path.endswith(k)))))
    found = workday.search(None, f"https://{HOST}/Careers")
    assert [p["title"] for p in found["postings"]] == ["Backend Engineer 1"]
    assert found["errors"] == [{"url": None, "error": "ValueError: externalPath None"},
                               {"url": f"https://{HOST}/careers/details/Backend-Engineer-2_R000002",
                                "error": "ValueError: title: empty"}]


def test_a_failed_page_fails_the_search(monkeypatch):
    monkeypatch.setattr(workday, "transport", lambda: httpx.MockTransport(lambda request: httpx.Response(500)))
    with pytest.raises(ats.BoardError, match="approot: HTTP 500"):
        workday.search(None, LINK)


def test_describe_and_one_job_read_alone(site):
    where = workday.site(None, LINK)
    assert workday.describe(None, where, "Backend-Engineer-7_R000007") == (
        "Build the dispatch API.\n\nPython", "<p>Build the <b>dispatch</b> API.</p><ul><li>Python</li></ul>")
    job = workday.job(None, where, "Backend-Engineer-7_R000007")
    assert job == {"title": "Backend Engineer 7", "location": "Denver, CO; Portland, OR",
                   "url": f"https://{HOST}/careers/details/Backend-Engineer-7_R000007",
                   "jd": "Build the dispatch API.\n\nPython", "remote": False,
                   "jd_html": "<p>Build the <b>dispatch</b> API.</p><ul><li>Python</li></ul>"}
    with pytest.raises(ats.BoardError) as e:
        workday.job(None, where, "Gone_R9")
    assert e.value.status == 404


def test_remote_only_from_the_explicit_field():
    assert [workday._remote(v) for v in ("Remote", "Fully Remote", "Fully Onsite", "Hybrid", "Flexible", None)] == [
        True, True, False, False, None, None]
