"""
Issue 468: the workspace's ground, with no build and no node (docs/architecture.md §6, Proof, the new interface: The
workspace; docs/console/workspace.md). Its fixtures under ui/sample/ hold GET /api/applications/{application_id}'s model,
extra fields forbidden, `built` with them since issue 654 added it to the model (the route is connected since issue 489,
so the fixture check of issue 460 reads them too); they stand for every next step the API gives, and the
header draws each; Drop's reasons are the API's, in its words; pdfjs-dist is pinned at issue 449's version; and pdf.js
is imported only by the workspace's pdf.ts.
"""

import json
import re

import pytest

from jobagent import contract, db
from jobagent.verify import plain
from tests.ui.conftest import UI
from tests.ui.harness import REFUSAL, SAMPLE

WORKSPACE = sorted(SAMPLE.glob("applications.{application_id}.json")) + sorted(SAMPLE.glob("applications.{application_id}@*.json"))
JOBS = sorted(SAMPLE.glob("jobs.{job_id}*.json"))
MODEL = UI / "src" / "pages" / "workspace" / "model.ts"
PASS_KEYS = {"headline", "failures", "warnings", "fallbacks", "applied", "change", "change_refused", "restored", "page_read",
             "review"}


def loaded(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", WORKSPACE, ids=lambda p: p.name)
def test_each_workspace_fixture_holds_the_route_s_model_and_built(path):
    data = loaded(path)
    if REFUSAL in data:
        assert data[REFUSAL]["status"] == 404
        return
    built = data["built"]
    assert built is None or (set(built) == {"job_id", "kind"} and built["kind"] in ("tailor_resume", "revise_resume"))
    contract.Workspace.model_validate(data)                  # `built` in the model since issue 654
    assert "—" not in path.read_text(encoding="utf-8")


def test_the_fixtures_stand_for_every_next_step_and_the_header_draws_each():
    steps = {loaded(p).get("next_step") for p in WORKSPACE} - {None}
    assert steps == set(plain.NEXT_STEPS)
    text = MODEL.read_text(encoding="utf-8")
    switch = text[text.index("export function headOf"):text.index("export function sentWords")]
    assert set(re.findall(r'case "(\w+)"', switch)) == set(plain.NEXT_STEPS)


@pytest.mark.parametrize("path", JOBS, ids=lambda p: p.name)
def test_each_job_fixture_holds_the_shape_history_reads(path):
    data = loaded(path)
    if data["state"] == "waiting":                           # a job waiting for its batch, read for its line (issue 2079)
        assert set(data) == {"id", "kind", "state", "shown", "kind_said", "kind_title_said", "posting", "batch"}
        assert data["shown"] is None and data["batch"]["said"] == plain.batch_wait_said(sent=True, asked=False)
        return
    assert set(data) - {"result"} == {"id", "kind", "state", "shown"}
    shown = data["shown"]
    if shown is None:                                        # a parked fill's job, read for its result (issue 473)
        assert data["kind"] == "fill_application" and data["state"] == "needs_input" and data["result"]["detail"]["fields"]
        return
    assert {"passes", "landed"} <= set(shown)
    for p in shown["passes"]:
        assert set(p) <= PASS_KEYS and {"headline", "failures", "warnings"} <= set(p)
        for line in p["failures"] + p["warnings"] + p["fallbacks"]:
            assert set(line) == {"said", "original"}


def test_drop_s_reasons_are_the_api_s_in_its_words():
    text = MODEL.read_text(encoding="utf-8")
    block = text[text.index("export const DROP_REASONS"):text.index("] as const;", text.index("export const DROP_REASONS"))]
    pairs = re.findall(r'\["(\w+)", "([^"]+)"\]', block.replace("\\'", "'"))
    assert [k for k, _ in pairs] == list(db.DROP_REASONS)
    assert dict(pairs) == plain.DROP_LABELS


def test_pdfjs_is_pinned_at_issue_449_s_version_and_imported_only_by_the_workspace():
    package = loaded(UI / "package.json")
    assert package["dependencies"]["pdfjs-dist"] == "4.10.38"
    lock = loaded(UI / "package-lock.json")
    assert lock["packages"]["node_modules/pdfjs-dist"]["version"] == "4.10.38"
    importers = sorted(p.relative_to(UI).as_posix() for p in (UI / "src").rglob("*.ts*")
                       if re.search(r"""import\(?\s*["']pdfjs-dist""", p.read_text(encoding="utf-8")))
    assert importers == ["src/pages/workspace/pdf.ts"]
    pdf_ts = (UI / "src" / "pages" / "workspace" / "pdf.ts").read_text(encoding="utf-8")
    assert '"pdfjs-dist/legacy/build/pdf.min.mjs"' in pdf_ts and "pdf.worker.min.mjs?url" in pdf_ts
    assert "isEvalSupported: false" in pdf_ts
