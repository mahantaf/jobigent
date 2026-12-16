#!/usr/bin/env python3
"""
record_forms.py: record a Greenhouse or Ashby application form, read only, for step 9's selector check
(docs/architecture.md §2.7: "Verify the selector stability before writing the maps").

    python tools/record_forms.py greenhouse anthropic 5421263008
    python tools/record_forms.py ashby openai 7613aca3-9dd8-41cd-b114-06ef4de967a9
    python tools/record_forms.py map tests/fixtures/greenhouse_forms/anthropic-5421263008

Fetch only. It never types into, clicks in, uploads to or submits any form: it loads the page in headless Chromium,
launched for the run and closed after, waits for the form, and saves what the page already shows. For Greenhouse it
also saves the board API's job with its questions. For Ashby it records the page's own JSON requests and keeps any
reply that carries the form's fields. `map` matches a recorded Greenhouse form's API fields to its DOM, stdlib only.

Saved under tests/fixtures/greenhouse_forms/<slug>-<id>/ or tests/fixtures/ashby_forms/<slug>-<id>/:
api.json (Greenhouse), form.html (the form's outer HTML), aria.yml (its ARIA snapshot), page.json (what the page
showed: its final URL, iframes, bot checks, buttons, file inputs, the requests it made), and ashby: requests.json.
"""

import argparse
import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
USER_AGENT = "jobagent-form-check/1.0 (read only)"
FORM_SELECTORS = ("form#application-form", "form#application_form", "#application_form form", "#application-form",
                  "form:has(input[type=file])", "form")
ASHBY_SELECTORS = (".ashby-application-form-container",)   # Ashby's form is a div, with no <form> element
CAPTCHA = re.compile(r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkoselabs|funcaptcha", re.I)
AUTOFILL = re.compile(r"mygreenhouse|autofill|apply with linkedin|linkedin", re.I)
PAUSE = 2.0                                          # seconds between pages


def greenhouse_api(slug: str, job_id: str) -> dict:
    import httpx
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}?questions=true"
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        r = client.get(url)
    return {"status": r.status_code, "url": url, "json": r.json() if r.headers.get("content-type", "").startswith("application/json") else None}


def page_facts(page, form) -> dict:
    """What the page shows, read with no input: iframes, bot checks, buttons, file inputs."""
    return page.evaluate("""(form) => {
        const text = el => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
        const sel = el => el.id ? '#' + el.id : (el.getAttribute('name') ? `${el.tagName.toLowerCase()}[name="${el.getAttribute('name')}"]`
                         : el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\\s+/).join('.') : ''));
        const buttons = [...document.querySelectorAll('button, input[type=submit], a[role=button]')].map(b => ({text: text(b), selector: sel(b),
                         type: b.getAttribute('type'), in_form: !!(form && form.contains(b))}));
        const submit = form ? [...form.querySelectorAll('button[type=submit], input[type=submit], button.ashby-application-form-submit-button')]
                         .map(b => ({text: text(b), selector: sel(b)})) : [];
        return {
          iframes: [...document.querySelectorAll('iframe')].map(f => ({src: f.src, title: f.title, id: f.id})),
          scripts: [...document.querySelectorAll('script[src]')].map(s => s.src),
          buttons, submit,
          file_inputs: [...document.querySelectorAll('input[type=file]')].map(i => ({id: i.id, name: i.name, accept: i.accept,
                        in_form: !!(form && form.contains(i))})),
        };
    }""", form)


def record_page(page, url: str, out: Path, *, requests: list | None = None, selectors: tuple = FORM_SELECTORS) -> dict:
    page.goto(url, wait_until="domcontentloaded", timeout=45_000)
    found = None
    for selector in selectors:
        try:
            page.wait_for_selector(selector, timeout=15_000 if selector == selectors[0] else 3_000, state="attached")
            found = selector
            break
        except Exception:
            continue
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:
        pass
    form = page.query_selector(found) if found else None
    facts = page_facts(page, form)
    facts.update({"requested_url": url, "final_url": page.url, "title": page.title(), "form_selector": found})
    hits = [s for s in facts["scripts"] if CAPTCHA.search(s)] + [f["src"] for f in facts["iframes"] if CAPTCHA.search(f["src"] or "")]
    facts["bot_checks"] = sorted(set(hits))
    facts["autofill_buttons"] = [b for b in facts["buttons"] if AUTOFILL.search(b["text"] or "")]
    if form is not None:
        (out / "form.html").write_text(form.evaluate("f => f.outerHTML"), encoding="utf-8")
        (out / "aria.yml").write_text(page.locator(found).first.aria_snapshot(), encoding="utf-8")
    if requests is not None:
        facts["requests"] = [{k: r[k] for k in ("url", "method", "operation", "status")} for r in requests]
    return facts


def record(kind: str, slug: str, job_id: str, root: Path = FIXTURES) -> Path:
    from playwright.sync_api import sync_playwright
    out = root / f"{kind}_forms" / f"{slug}-{job_id}"
    out.mkdir(parents=True, exist_ok=True)
    if kind == "greenhouse":
        api = greenhouse_api(slug, job_id)
        (out / "api.json").write_text(json.dumps(api, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    seen: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(user_agent=None)
            page = context.new_page()
            if kind == "ashby":
                def keep(response):
                    req = response.request
                    if req.resource_type not in ("xhr", "fetch"):
                        return
                    body = None
                    try:
                        body = response.json()
                    except Exception:
                        pass
                    post = req.post_data or ""
                    op = re.search(r'"operationName"\s*:\s*"(\w+)"', post)
                    seen.append({"url": req.url, "method": req.method, "operation": op[1] if op else None,
                                 "status": response.status, "body": body})
                page.on("response", keep)
                facts = record_page(page, f"https://jobs.ashbyhq.com/{slug}/{job_id}/application", out, requests=seen,
                                    selectors=ASHBY_SELECTORS)
            else:
                facts = record_page(page, f"https://job-boards.greenhouse.io/{slug}/jobs/{job_id}", out)
                left = "greenhouse.io" not in facts["final_url"]
                if left or not facts["form_selector"]:
                    facts = {"first": {**facts, "left_greenhouse": left}}
                    time.sleep(PAUSE)
                    embed = record_page(page, f"https://job-boards.greenhouse.io/embed/job_app?for={slug}&token={job_id}", out)
                    facts.update(embed)
                facts["left_greenhouse"] = "greenhouse.io" not in facts["final_url"]
        finally:
            browser.close()
    if kind == "ashby":
        fields = [r for r in seen if r["body"] is not None and re.search(r'"(fieldEntries|formDefinition|applicationForm)"',
                                                                       json.dumps(r["body"]))]
        (out / "requests.json").write_text(json.dumps(fields, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        facts["form_json_requests"] = [{"url": r["url"], "operation": r["operation"]} for r in fields]
    (out / "page.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


# ------------------------------------------------------------- the map: API fields to the DOM, stdlib only

class _Form(HTMLParser):
    """The form's controls (input, select, textarea, and role=combobox), their labels, and each select's options."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.controls, self.labels, self.stack = [], {}, []
        self._label = self._option = None
        self._select = None
        self._text: list[str] = []
        self.legends: list[tuple[str, int]] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "label":
            self._label = {"for": a.get("for", ""), "text": [], "controls": len(self.controls)}
        if tag in ("input", "select", "textarea") or a.get("role") == "combobox":
            c = {"tag": tag, "id": a.get("id", ""), "name": a.get("name", ""), "type": a.get("type", ""),
                 "role": a.get("role", ""), "required": "required" in a or a.get("aria-required") == "true",
                 "aria_label": a.get("aria-label", ""), "labelledby": a.get("aria-labelledby", ""),
                 "accept": a.get("accept", ""), "value": a.get("value", ""), "options": [],
                 "autocomplete": a.get("aria-autocomplete", "") or a.get("autocomplete", ""), "classes": a.get("class", ""),
                 "hidden": a.get("aria-hidden") == "true" and a.get("tabindex") == "-1"}
            self.controls.append(c)
            if tag == "select":
                self._select = c
        if tag == "option" and self._select is not None:
            self._option = []
        if "id" in a:
            self.stack.append((a["id"], []))

    def handle_endtag(self, tag):
        if tag == "label" and self._label is not None:
            text = " ".join("".join(self._label["text"]).split())
            if self._label["for"]:
                self.labels[self._label["for"]] = text
            for c in self.controls[self._label["controls"]:]:     # a control inside its label
                self.labels.setdefault(c["id"] or f"@{id(c)}", text)
            self._label = None
        if tag == "option" and self._option is not None and self._select is not None:
            self._select["options"].append(" ".join("".join(self._option).split()))
            self._option = None
        if tag == "select":
            self._select = None

    def handle_data(self, data):
        if self._label is not None:
            self._label["text"].append(data)
        if self._option is not None:
            self._option.append(data)
        for _, texts in self.stack[-30:]:
            texts.append(data)


def dom_controls(html: str) -> list[dict]:
    """Every control in a recorded form, each with its id, name, widget, label and required."""
    f = _Form()
    f.feed(html)
    ids = {}
    for key, texts in f.stack:
        ids.setdefault(key, " ".join("".join(texts).split()))
    out = []
    for c in f.controls:
        if c["type"] in ("hidden", "submit", "button") or c["hidden"]:   # react-select's required marker is no field
            continue
        label = f.labels.get(c["id"]) or f.labels.get(f"@{id(c)}") or c["aria_label"] or \
            " ".join(ids.get(i, "") for i in c["labelledby"].split()).strip()
        out.append({**c, "label": label, "widget": widget(c)})
    return out


def widget(c: dict) -> str:
    if c["type"] == "file":
        return "file input"
    if c["tag"] == "textarea":
        return "textarea"
    if c["tag"] == "select":
        return "native select"
    if c["type"] == "checkbox":
        return "checkbox"
    if c["type"] == "radio":
        return "radio"
    if c["id"] == "country" or c["id"].startswith("iti-"):
        return "phone country picker"
    if c["role"] == "combobox" or "select__input" in c["classes"]:
        return "location autocomplete" if "location" in (c["id"] + c["name"]).lower() else "combobox"
    if c["type"] == "tel" or "phone" in (c["id"] + c["name"]).lower():
        return "phone"
    return "text input"


def api_fields(api: dict) -> list[dict]:
    """Every field the Greenhouse board API names: questions, location_questions, compliance, demographic_questions,
    data_compliance; each {group, name, label, required, type, options}."""
    job = api.get("json") or {}
    out = []
    for group in ("questions", "location_questions"):
        for q in job.get(group) or []:
            for fld in q.get("fields") or []:
                out.append({"group": group, "name": fld["name"], "label": q.get("label", ""), "required": bool(q.get("required")),
                            "type": fld.get("type", ""), "options": [v.get("label") for v in fld.get("values") or []]})
    for c in job.get("compliance") or []:
        for q in c.get("questions") or []:
            for fld in q.get("fields") or []:
                out.append({"group": "compliance", "name": fld["name"], "label": q.get("label", ""), "required": bool(q.get("required")),
                            "type": fld.get("type", ""), "options": [v.get("label") for v in fld.get("values") or []]})
    demo = job.get("demographic_questions") or {}
    for q in demo.get("questions") or []:
        out.append({"group": "demographic_questions", "name": str(q.get("id")), "label": q.get("label", ""),
                    "required": bool(q.get("required")), "type": q.get("type", ""),
                    "options": [a.get("label") for a in q.get("answer_options") or []]})
    for d in job.get("data_compliance") or []:
        out.append({"group": "data_compliance", "name": d.get("type", ""), "label": d.get("type", ""), "required": bool(d.get("requires_consent")),
                    "type": "consent", "options": []})
    return out


# What the names alone don't find, the same on every recorded board (Nov 9): an API field reached by another id, an
# API field with no DOM element until a click or an answer, and a DOM field the API never names.
ALIASES = {("location_questions", "location"): "candidate-location"}   # the location autocomplete
ABSENT = {"resume_text": "a textarea shown only after the résumé's \"Enter manually\" button",
          "cover_letter_text": "a textarea shown only after the cover letter's \"Enter manually\" button",
          "latitude": "no element: set by the location autocomplete", "longitude": "no element: set by the location autocomplete",
          "race": "shown only after the Hispanic/Latino answer (hispanic_ethnicity)",
          "gdpr": "nothing rendered: the board asks no consent (requires_consent false)"}
DOM_ONLY = (("country", "the phone's country picker"), ("iti-", "the phone country picker's search box"),
            ("hispanic_ethnicity", "the EEO race question's first half, which the API folds into race"),
            ("school--", "the education block, which the API doesn't list"), ("degree--", "the education block, which the API doesn't list"),
            ("discipline--", "the education block, which the API doesn't list"), ("start-", "the education block, which the API doesn't list"),
            ("end-", "the education block, which the API doesn't list"))


def dom_only_why(control: dict) -> str | None:
    return next((why for prefix, why in DOM_ONLY if control["id"].startswith(prefix)), None)


def match(field: dict, controls: list[dict]) -> list[dict]:
    """The DOM controls an API field names: by id or name equal to its name, or the name in brackets
    (question_123[], job_application[answers_attributes][0][text_value]), or its id prefix for a checkbox group."""
    name = field["name"]
    if alias := ALIASES.get((field["group"], name)):
        return [c for c in controls if c["id"] == alias]
    exact = [c for c in controls if name in (c["id"], c["name"])]
    if exact:
        return exact
    bracket = [c for c in controls if re.fullmatch(rf"{re.escape(name)}\[\]", c["name"]) or c["id"].startswith(f"{name}[")
               or c["id"].startswith(f"{name}_") and c["type"] in ("checkbox", "radio")]
    if bracket:
        return bracket
    if field["group"] == "demographic_questions":
        return [c for c in controls if re.search(rf"(^|\D){re.escape(name)}(\D|$)", c["id"] + " " + c["name"])]
    return []


def map_form(folder: Path) -> dict:
    """{mapped: [{api fields, dom}], unmapped_api: [...], unnamed_dom: [...]} for one recorded Greenhouse form; each
    unmapped or unnamed one with `why` from ABSENT or DOM_ONLY, None when nothing explains it."""
    api = json.loads((folder / "api.json").read_text(encoding="utf-8"))
    html = (folder / "form.html").read_text(encoding="utf-8") if (folder / "form.html").exists() else ""
    controls = dom_controls(html)
    mapped, unmapped, used = [], [], set()
    for fld in api_fields(api):
        hits = match(fld, controls)
        if hits:
            used.update(id(c) for c in hits)
            mapped.append({**fld, "dom": [{k: c[k] for k in ("id", "name", "widget", "label", "required", "options")} for c in hits]})
        else:
            unmapped.append({**fld, "why": ABSENT.get(fld["name"])})
    unnamed = [{**{k: c[k] for k in ("id", "name", "widget", "label", "required")}, "why": dom_only_why(c)}
               for c in controls if id(c) not in used]
    return {"mapped": mapped, "unmapped_api": unmapped, "unnamed_dom": unnamed}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["greenhouse", "ashby", "map"])
    ap.add_argument("slug")
    ap.add_argument("job_id", nargs="?")
    a = ap.parse_args()
    if a.kind == "map":
        print(json.dumps(map_form(Path(a.slug)), indent=1, ensure_ascii=False))
        return 0
    print(record(a.kind, a.slug, a.job_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
