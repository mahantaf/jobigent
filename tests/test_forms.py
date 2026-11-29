"""Application forms read as data: Greenhouse's job with its questions, Ashby's form sections. Canonical fields out."""

import httpx

from jobagent.ats import ashby, greenhouse_form


def test_greenhouse_fields_are_canonical(board):
    fields = {f["name"]: f for f in greenhouse_form.fields(board("greenhouse_form"))}
    assert fields["first_name"] == {"name": "first_name", "dom": "first_name", "label": "First Name", "kind": "text",
                                    "required": True, "options": [], "group": "questions"}
    assert fields["resume"]["kind"] == "file" and fields["resume_text"]["name"] in greenhouse_form.ABSENT_ON_LOAD
    assert fields["question_9001"]["label"] == "Why do you want to work on dispatch?"      # whitespace runs are one space
    assert fields["question_9002[]"]["kind"] == "multi" and fields["question_9002[]"]["options"] == ["Python", "Go"]
    assert fields["location"]["kind"] == "location" and fields["location"]["dom"] == "candidate-location"
    assert fields["gender"]["group"] == "compliance" and fields["gender"]["options"] == ["Decline to answer"]
    assert fields["77"]["kind"] == "multi" and fields["77"]["options"] == ["A friend", "A job board"]
    assert fields["gdpr"]["kind"] == "consent" and "Northwind Freight Systems collecting" in fields["gdpr"]["label"]


def test_greenhouse_descriptions_and_consent(board):
    job = board("greenhouse_form")
    assert greenhouse_form.descriptions(job) == {"question_9001": "500 characters max"}
    entry = job["data_compliance"][0]
    assert greenhouse_form.asks_consent(entry) is True
    assert greenhouse_form.consent_label({"requires_consent": True}, None) == greenhouse_form.PRIVACY_CONSENT
    assert greenhouse_form.consent_label({}, None) == greenhouse_form.PRIVACY_NOTICE


def test_greenhouse_form_helpers():
    assert greenhouse_form.board_of("https://job-boards.greenhouse.io/northwind/jobs/4100001") == ("northwind", "4100001")
    assert greenhouse_form.board_of("https://job-boards.greenhouse.io/northwind") is None
    assert greenhouse_form.board_of("https://jobs.lever.co/tidewater/abc") is None
    assert greenhouse_form.normal("  Decline -- to  ANSWER. ") == "decline to answer"
    assert greenhouse_form.page_field("school--0")["label"] == "School"
    assert greenhouse_form.plain_html("&amp;lt;b&amp;gt;Up to&lt;/b&gt; 500") == "Up to 500"


def test_greenhouse_fetch_asks_for_the_questions(board, served):
    client, seen = served(lambda request: httpx.Response(200, json=board("greenhouse_form")))
    assert greenhouse_form.fetch("northwind", "4100001", client=client)["title"] == "Backend Engineer, Dispatch"
    assert str(seen[0].url) == "https://boards-api.greenhouse.io/v1/boards/northwind/jobs/4100001?questions=true"


def test_ashby_form_fields_leave_out_what_the_page_hides(board):
    fields = ashby.form_fields(board("ashby_form"))
    assert [(f["name"], f["kind"], f["required"]) for f in fields] == [
        ("_systemfield_name", "text", True), ("_systemfield_resume", "file", True), ("q_why", "textarea", False),
        ("q_onsite", "choice", True), ("q_level", "choice", False)]
    by_name = {f["name"]: f for f in fields}
    assert by_name["q_why"]["description"] == "One paragraph is enough."
    assert by_name["q_onsite"]["options"] == ["Yes", "No"] and by_name["q_level"]["options"] == ["Mid", "Senior"]
    assert ashby.form_fields({"applicationForm": {"sections": []}}) is None and ashby.form_fields(None) is None


def test_ashby_form_fetch_posts_the_page_s_own_query(board, served):
    client, seen = served(lambda request: httpx.Response(200, json={"data": {"jobPosting": board("ashby_form")}}))
    posting = ashby.form_fetch("northwind", "c0ffee00-1234-4abc-9def-000000000001", client=client)
    assert posting["title"] == "Software Engineer, Routing"
    assert seen[0].method == "POST" and str(seen[0].url) == ashby.FORM_API
    assert ashby.application_url("northwind", "abc") == "https://jobs.ashbyhq.com/northwind/abc/application"
