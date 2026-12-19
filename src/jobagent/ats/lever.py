"""
Lever adapter: the board response to the canonical shape
{title, location, url, jd, remote}. Implements docs/architecture.md §2.3.
"""

from jobagent import ats

BOARD = "https://api.lever.co/v0/postings/{slug}?mode=json"

REMOTE = {"remote": True, "onsite": False, "hybrid": False}    # workplaceType (§2.3)


def posting_url(slug: str, job_id) -> str:
    return f"https://jobs.lever.co/{slug}/{job_id}"


def _text(value, field: str) -> str:
    """A part of the JD: absent is empty, anything but a string won't parse (§2.3)."""
    return "" if value is None else ats.required(value, str, field)


def one(p: dict, slug: str, notes: list) -> dict:
    """The requirements live in `lists`, outside descriptionPlain, so the JD is
    descriptionPlain, then each list, then additionalPlain (§2.3). `published` is createdAt's UTC date (issue 1376)."""
    parts = [ats.required(p["descriptionPlain"], str, "descriptionPlain")]
    lists = p.get("lists")
    for item in [] if lists is None else ats.required(lists, list, "lists"):
        ats.required(item, dict, "lists[]")
        content = ats.html_to_text(_text(item.get("content"), "lists[].content"), notes, "lists[].content")
        parts.append(f"{_text(item.get('text'), 'lists[].text')}\n{content}")
    parts.append(_text(p.get("additionalPlain"), "additionalPlain"))
    categories = ats.optional(p.get("categories"), dict, "categories", notes) or {}
    pieces = [p.get("description")] + [f"<h3>{item.get('text') or ''}</h3>{item.get('content') or ''}" for item in lists or []
                                       if isinstance(item, dict)] + [p.get("additional")]   # the HTML parts, as Lever gives them
    return {"title": ats.required(p["text"], str, "text"),
            "location": ats.optional(categories.get("location"), str, "categories.location", notes),
            "url": posting_url(slug, ats.job_id(p)),
            "jd": ats.clean("\n\n".join(x for x in parts if x.strip())),
            "remote": REMOTE.get(ats.optional(p.get("workplaceType"), str, "workplaceType", notes)),
            "jd_html": ats.html_or_none("\n".join(x for x in pieces if isinstance(x, str) and x.strip())),
            "published": ats.published_ms(p.get("createdAt"), "createdAt", notes)}


def parse(data: list, slug: str) -> tuple[list[dict], list[dict]]:
    return ats.each(data, slug, one, posting_url)


def apply_url(slug: str, job_id) -> str:
    """The page that shows the application form. Lever's postings data holds no form questions, so the browser reader
    reads this page (§2.7, The form reader)."""
    return f"{posting_url(slug, job_id)}/apply"
