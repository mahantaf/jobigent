"""
Greenhouse adapter: the board response to the canonical shape
{title, location, url, jd, remote}. Implements docs/architecture.md §2.3.
"""

import html

from jobagent import ats

BOARD = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"


def posting_url(slug: str, job_id) -> str:
    return f"https://job-boards.greenhouse.io/{slug}/jobs/{job_id}"


def one(job: dict, slug: str, notes: list) -> dict:
    """`content` is HTML escaped once more: unescape, then the parser undoes the
    HTML itself. Greenhouse says nothing explicit about remote, so it is always
    None (§2.3). `published` is first_published, never updated_at, which moves at every edit (issue 1376)."""
    location = ats.optional(job.get("location"), dict, "location", notes) or {}
    markup = html.unescape(ats.required(job["content"], str, "content"))
    return {"title": ats.required(job["title"], str, "title"),
            "location": ats.optional(location.get("name"), str, "location.name", notes),
            "url": posting_url(slug, ats.job_id(job)),
            "jd": ats.html_to_text(markup, notes, "content"),
            "remote": None, "jd_html": ats.html_or_none(markup),
            "published": ats.published(job.get("first_published"), "first_published", notes)}


def parse(data: dict, slug: str) -> tuple[list[dict], list[dict]]:
    return ats.each(data["jobs"], slug, one, posting_url)
