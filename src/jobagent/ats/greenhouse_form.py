"""
Greenhouse's application form, as the filler reads it. Implements docs/architecture.md §2.7 (step 9, part one).

Where the form is (the job page, else the embed page), the field list from the Job Board API (`?questions=true`, no
browser), and the fixed knowledge the ten recorded boards share (out/87-forms.md, tests/fixtures/greenhouse_forms):
a field's DOM id is its API name, but for one alias, a few fields absent on load, and a few on the page the API never
lists. Greenhouse's JSON never leaves this module: callers get canonical fields.
"""

import html
import re

from jobagent import ats

API = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}?questions=true"
JOB_PAGE = "https://job-boards.greenhouse.io/{slug}/jobs/{job_id}"
EMBED_PAGE = "https://job-boards.greenhouse.io/embed/job_app?for={slug}&token={job_id}"
FORM = "form#application-form"
SUBMIT = "form#application-form button[type=submit]"     # never clicked by the filler (§2.7)
# Autofill, never touched (§2.7, the check of 156343a): Greenhouse's "Autofill my application" button, outside the form
# on figma, sourcegraph91 and togetherai, and the file input behind it. The filler reaches only elements inside FORM.
AUTOFILL = re.compile(r"autofill|mygreenhouse|apply with linkedin", re.I)

ALIASES = {"location": "candidate-location"}             # the location autocomplete
ABSENT_ON_LOAD = {"resume_text", "cover_letter_text", "latitude", "longitude"}   # behind a click, or set by another field
SHOWN_AFTER = {"race": "hispanic_ethnicity"}             # race appears once Hispanic/Latino is answered
PAGE_ONLY = ("country", "hispanic_ethnicity", "school--0", "degree--0", "discipline--0", "start-year--0",
             "end-month--0", "end-year--0")              # on the page, never in the API

KINDS = {"input_text": "text", "textarea": "textarea", "multi_value_single_select": "choice",
         "multi_value_multi_select": "multi", "input_file": "file", "input_hidden": "hidden"}
PAGE_KINDS = {"country": "phone_country", "hispanic_ethnicity": "choice", "school--0": "suggest", "degree--0": "suggest",
              "discipline--0": "suggest", "start-year--0": "text", "end-month--0": "choice", "end-year--0": "text"}
EDUCATION = ("school--0", "degree--0", "discipline--0")  # the block's lists, which the site loads: the data gives no options
PAGE_LABELS = {"country": "Phone country", "hispanic_ethnicity": "Are you Hispanic/Latino?", "school--0": "School",
               "degree--0": "Degree", "discipline--0": "Discipline", "start-year--0": "Start date year",
               "end-month--0": "End date month", "end-year--0": "End date year"}


def board_of(url: str) -> tuple[str, str] | None:
    """(slug, job_id) of a Greenhouse posting URL, or None for anything else."""
    found = ats.recognize(url or "")
    return (found[1], found[2]) if found and found[0] == "greenhouse" and found[2] else None


def fetch(slug: str, job_id: str, client=None) -> dict:
    """The Job Board API's job with its questions; a non-200 raises (ats.client's timeout and User-Agent)."""
    own = client is None
    client = client or ats.client()
    try:
        r = client.get(API.format(slug=slug, job_id=job_id))
        r.raise_for_status()
        return r.json()
    finally:
        if own:
            client.close()


def fields(job: dict) -> list[dict]:
    """Every field the API names, canonical: {name, dom, label, kind, required, options, group}. `dom` is the element
    id (the name, or its alias), `kind` text, textarea, choice, multi, file, hidden, consent, or suggest, a box whose
    suggestions load as the user types: the location (issue 1806)."""
    out = []

    def add(group, name, label, kind, required, options):
        out.append({"name": name, "dom": ALIASES.get(name, name), "label": " ".join((label or "").split()),   # a multi's id keeps its []
                    "kind": kind, "required": bool(required), "options": [o for o in options if o is not None], "group": group})

    for group in ("questions", "location_questions"):
        for q in job.get(group) or []:
            for f in q.get("fields") or []:
                kind = "suggest" if f["name"] == "location" else KINDS.get(f.get("type"), "text")
                add(group, f["name"], q.get("label"), kind, q.get("required"), [v.get("label") for v in f.get("values") or []])
    for c in job.get("compliance") or []:
        for q in c.get("questions") or []:
            for f in q.get("fields") or []:
                add("compliance", f["name"], q.get("label"), KINDS.get(f.get("type"), "choice"), q.get("required"),
                    [v.get("label") for v in f.get("values") or []])
    for q in (job.get("demographic_questions") or {}).get("questions") or []:
        add("demographic_questions", str(q.get("id")), q.get("label"),
            "multi" if q.get("type") == "multi_value_multi_select" else "choice", q.get("required"),
            [a.get("label") for a in q.get("answer_options") or []])
    for d in job.get("data_compliance") or []:
        add("data_compliance", d.get("type", "consent"), consent_label(d, job.get("company_name")), "consent",
            d.get("requires_consent"), [])
    return out


# A data compliance entry in words, never its type ("gdpr"; #72): the demographic consent as Greenhouse's form words it
# (a recorded form), else what it is.
DEMOGRAPHIC_CONSENT = ("By checking this box, I consent to {company} collecting, storing, and processing my responses to the "
                       "demographic data surveys above.")
PRIVACY_CONSENT = "The data privacy consent (GDPR)."
PRIVACY_NOTICE = "The data privacy notice (GDPR), with nothing to tick."
CONSENT_FLAGS = ("requires_consent", "requires_processing_consent", "requires_retention_consent")


def asks_consent(entry: dict) -> bool:
    """Does a data compliance entry put a consent on the form: one it requires, or the demographic one (#72)? One that
    asks neither shows nothing to tick, as on the recorded forms that ask neither."""
    return any(entry.get(k) for k in CONSENT_FLAGS) or bool(entry.get("demographic_data_consent_applies"))


def consent_label(entry: dict, company: str | None) -> str:
    """A data compliance entry's label, in words (#72)."""
    if entry.get("demographic_data_consent_applies"):
        return DEMOGRAPHIC_CONSENT.format(company=company or "the company")
    return PRIVACY_CONSENT if asks_consent(entry) else PRIVACY_NOTICE


def descriptions(job: dict) -> dict[str, str]:
    """Each custom question's description as plain text, by its fields' names: where a question states its limit ("500
    characters max") or its whole wording ("Why do you want to work at Anthropic?"), as the form reader reads it."""
    out = {}
    for group in ("questions", "location_questions"):
        for q in job.get(group) or []:
            text = plain_html(q.get("description") or "")
            for f in q.get("fields") or []:
                if text:
                    out[f["name"]] = text
    return out


def plain_html(text: str) -> str:
    """HTML as one line of text: tags dropped, entities read, whitespace runs one space; Greenhouse double-escapes some."""
    for _ in range(2):
        text = html.unescape(text)
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def page_field(dom: str) -> dict:
    """A field the page shows and the API never lists (PAGE_ONLY), canonical, its required-ness the page's; the
    education block's lists are kind suggest (issue 1806)."""
    return {"name": dom, "dom": dom, "label": PAGE_LABELS[dom], "kind": PAGE_KINDS[dom], "required": False, "options": [],
            "group": "page"}


def normal(text) -> str:
    """Case, spaces and punctuation aside: how a choice's value meets its option, and a label meets the answer bank."""
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).casefold()).split())
