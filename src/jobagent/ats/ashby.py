"""
Ashby adapter: the board response to the canonical shape
{title, location, url, jd, remote}. Implements docs/architecture.md §2.3, and the application form read as data
(§2.7, The form reader): the call Ashby's own page makes, its JSON never leaving this module.
"""

from urllib.parse import unquote

from jobagent import ats

BOARD = "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"


def posting_url(slug: str, job_id) -> str:
    return f"https://jobs.ashbyhq.com/{slug}/{job_id}"


def one(job: dict, slug: str, notes: list) -> dict:
    """remote is isRemote when Ashby says true or false, else None (§2.3). `published` is publishedAt, else
    publishedDate (issue 1376)."""
    field = "publishedAt" if job.get("publishedAt") is not None else "publishedDate"
    return {"title": ats.required(job["title"], str, "title"),
            "location": ats.optional(job.get("location"), str, "location", notes),
            "url": posting_url(slug, ats.job_id(job)),
            "jd": ats.clean(ats.required(job["descriptionPlain"], str, "descriptionPlain")),
            "remote": ats.optional(job.get("isRemote"), bool, "isRemote", notes),
            "jd_html": ats.html_or_none(job.get("descriptionHtml")),
            "published": ats.published(job.get(field), field, notes)}


def parse(data: dict, slug: str) -> tuple[list[dict], list[dict]]:
    return ats.each(data["jobs"], slug, one, posting_url)


# ------------------------------------------------------------- the application form, as data (§2.7, The form reader)

# The data call Ashby's own application page makes for its form: the same operation, asking only for the form.
FORM_API = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting"
FORM_QUERY = """query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
  jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) {
    id
    title
    applicationForm {
      sections { title descriptionHtml isHidden fieldEntries { ... on FormFieldEntry { id field isRequired descriptionHtml isHidden } } }
    }
  }
}"""
FORM_KINDS = {"LongText": "textarea", "Boolean": "choice", "ValueSelect": "choice", "MultiValueSelect": "multi",
              "File": "file"}                        # every other type (String, Email, Phone, Date, Location, Number) is text
BOOLEAN = ["Yes", "No"]                              # a Boolean shows as two buttons, Yes and No


def application_url(slug: str, job_id) -> str:
    """The page that shows the form, the browser reader's way in when the data call fails (§2.7)."""
    return f"{posting_url(slug, job_id)}/application"


def form_fetch(slug: str, job_id: str, client=None) -> dict | None:
    """The posting with its application form, as Ashby's page asks for it; None when Ashby knows no such posting (closed,
    or never there). The board's name is sent as words, `Acme Inc` for the link's `Acme%20Inc`: Ashby decodes no escape in
    a JSON value, and answers null (issue 2349). A non-200 or a reply that isn't the expected JSON raises (ats.client's timeout and User-Agent)."""
    own = client is None
    client = client or ats.client()
    try:
        r = client.post(FORM_API, json={"operationName": "ApiJobPosting", "query": FORM_QUERY,
                                        "variables": {"organizationHostedJobsPageName": unquote(slug), "jobPostingId": job_id}})
        r.raise_for_status()
        return r.json()["data"]["jobPosting"]
    finally:
        if own:
            client.close()


def form_fields(posting: dict) -> list[dict] | None:
    """Every field the form shows, in its order, as the form reader takes them: {name, label, kind, required, options,
    description, maxlength}; None when the reply holds no form. A hidden section or field is left out, as the page
    leaves it out; the voluntary survey isn't asked for, since the form doesn't show it."""
    form = (posting or {}).get("applicationForm") or {}
    sections = form.get("sections")
    if not isinstance(sections, list) or not sections:
        return None
    out = []
    for section in sections:
        if section.get("isHidden"):
            continue
        for entry in section.get("fieldEntries") or []:
            field = entry.get("field") or {}
            if entry.get("isHidden") or field.get("isDeactivated") or not field.get("path"):
                continue
            kind = FORM_KINDS.get(field.get("type"), "text")
            options = BOOLEAN if field.get("type") == "Boolean" else [
                v.get("label") for v in field.get("selectableValues") or [] if isinstance(v, dict) and v.get("label")]
            out.append({"name": field["path"], "label": " ".join(str(field.get("title") or "").split()), "kind": kind,
                        "required": bool(entry.get("isRequired")), "options": options,
                        "description": " ".join(ats.html_to_text(entry.get("descriptionHtml") or "").split()),
                        "maxlength": None})
    return out
