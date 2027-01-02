"""
GET / and GET /next/ where there is no static/console.html, as in the public repository (docs/architecture.md §5, §6;
issue 2573), with a build and without one. The build is a stand-in file, so nothing is built; no network, no model.
"""

import shutil

import pytest
from fastapi.testclient import TestClient

from jobagent import api as api_module
from tests.conftest import CLIENT_OPTIONS


@pytest.fixture
def client(migrated, tmp_path):
    """Calls with which of the two files exist: a client over create_app on a copy of the migrated database."""
    opened = []

    def make(*, console: bool, build: bool) -> TestClient:
        path, page, dist = tmp_path / "scratch.db", tmp_path / "console.html", tmp_path / "dist"
        shutil.copyfile(migrated, path)
        if console:
            page.write_text("the classic console", encoding="utf-8")
        if build:
            dist.mkdir()
            (dist / "index.html").write_text("the build", encoding="utf-8")
        made = TestClient(api_module.create_app(path, console=page, ui_dist=dist), **CLIENT_OPTIONS)
        opened.append(made.__enter__())
        return made
    yield make
    for c in opened:
        c.__exit__(None, None, None)


def test_with_a_build_the_root_leads_to_it(client):
    c = client(console=False, build=True)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/next/"
    assert c.get("/next/").text == "the build"


def test_with_neither_the_page_gives_the_two_commands(client):
    c = client(console=False, build=False)
    assert c.get("/", follow_redirects=False).headers["location"] == "/next/"
    r = c.get("/next/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache" and "The interface isn't built" in r.text
    assert "npm --prefix ui ci\nnpm --prefix ui run build" in r.text


@pytest.mark.parametrize("build,at_next", [(True, "the build"), (False, "the classic console")])
def test_with_the_console_there_both_answer_as_before(client, build, at_next):
    c = client(console=True, build=build)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 200 and r.text == "the classic console"
    assert c.get("/next/").text == at_next
