"""db.postings_like's rows, the Add dialog's 409 matches (docs/architecture.md §5): each names the posting it copies,
so the dialog asks no price to bring back a copy, which bring_back never triages (issue 1129)."""

from jobagent import db


def test_each_match_names_the_posting_it_copies(conn):
    acme = db.insert(conn, "company", {"name": "Acme"})
    lead = db.insert(conn, "posting", {"company_id": acme, "url": "https://x.test/a", "title": "Backend Engineer",
                                       "source": "poll"})
    copy = db.insert(conn, "posting", {"company_id": acme, "url": "https://x.test/b", "title": "Backend Engineer",
                                       "source": "poll", "copy_of": lead})
    like = {row["id"]: row for row in db.postings_like(conn, "Acme", "Backend Engineer")}
    assert like[lead]["copy_of"] is None
    assert like[copy]["copy_of"] == lead
