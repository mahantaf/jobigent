"""
Issue 463: the paid-call test (docs/architecture.md §6, Proof, the new interface: The kit, The paid question; the
plan's §12.6). A paid call is reachable only through the Ask: the routes that spend are every write route whose body
takes the quote shown, `quoted` (issue 410), read from ui/src/api/schema.ts, and Triage all and Triage selected's
POST /api/triage-all, which enqueues triages and takes no quote, POST /api/tailor-all, the same for tailors (issue 2078), and Send to the model's POST
/api/postings/{posting_id}/override, which queues a triage and takes none (issue 479); ui/src/kit/paid.ts's PAID names exactly those; and no file under ui/src/ but schema.ts and paid.ts names one of them, as a string or a template, and none but
ui/src/kit/Ask.tsx imports PAID. A write planted to skip the Ask fails it. In the default run: no build and no node.
"""

import re
import shutil
from pathlib import Path

from tests.ui.conftest import UI

SRC = UI / "src"
SCHEMA = SRC / "api" / "schema.ts"
PAID_TS = SRC / "kit" / "paid.ts"
ASK = SRC / "kit" / "Ask.tsx"
NAMES = {"api/schema.ts", "kit/paid.ts"}                 # the files that may name a paid route
SUFFIXES = {".ts", ".tsx"}
UNQUOTED = {("POST", "/api/triage-all"),               # spends, in the plan's §4.9 list, and takes no quote
            ("POST", "/api/tailor-all"),               # the same for tailors (issue 2078)
            ("POST", "/api/jobs/{job_id}/now"),        # a waiting job on at the full price: no body (issue 2079)
            ("POST", "/api/postings/{posting_id}/override"),            # Send to the model: queues a triage (479)
            ("POST", "/api/applications/{application_id}/form/paste"),   # a draft's call, from the pasted questions
            ("POST", "/api/applications/{application_id}/form/add")}     # and from the user's own (issue 473)


def paid_routes(schema: str | None = None) -> set[tuple[str, str]]:
    """Every (METHOD, path) of schema.ts whose request body's model takes `quoted`, and UNQUOTED."""
    return routes_taking("quoted", schema) | UNQUOTED


def routes_taking(field: str, schema: str | None = None) -> set[tuple[str, str]]:
    """Every (METHOD, path) of schema.ts whose request body's model takes `field`."""
    schema = SCHEMA.read_text(encoding="utf-8") if schema is None else schema
    components = schema[schema.index("export interface components"):]
    taking = {name for name, body in re.findall(r"\n    (\w+): \{\n((?:      .*\n)*?)    \};", components)
               if re.search(rf"^\s+{field}\?:", body, re.M)}
    operations = schema[schema.index("export interface operations"):]
    paths = schema[schema.index("export interface paths"):schema.index("export interface operations")]
    found = set()
    for path, block in re.findall(r'\n  "(/api/[^"]+)": \{(.*?)\n  \};', paths, re.S):
        for method, op in re.findall(r"\b(post|put|patch): operations\[\"(\w+)\"\]", block):
            start = operations.index(f"\n  {op}: {{")
            body = operations[start:operations.index("\n  };", start)]
            model = re.search(r'requestBody\??: \{\s*content: \{\s*"application/json": components\["schemas"\]\["(\w+)"\]',
                              body)
            if model and model.group(1) in taking:
                found.add((method.upper(), path))
    return found


def table(text: str | None = None) -> set[tuple[str, str]]:
    """paid.ts's PAID, as (METHOD, path)."""
    text = PAID_TS.read_text(encoding="utf-8") if text is None else text
    block = text[text.index("export const PAID"):]
    block = block[:block.index("} as const")]
    return {(m.upper(), p) for m, p in re.findall(r'method: "(\w+)", path: "([^"]+)"', block)}


def pattern(path: str) -> re.Pattern:
    """A paid route as written anywhere: its {name} parts as themselves, a template's ${...}, or any value."""
    parts = re.split(r"(\{[a-z_]+\})", path)
    body = "".join(r"(?:\{[a-z_]+\}|\$\{[^}]*\}|[^\"'`/\s?]+)" if p.startswith("{") else re.escape(p) for p in parts)
    return re.compile(r"""["'`]""" + body + r"""(?=["'`?])""")


def skips_the_ask(src: Path = SRC, routes: set[tuple[str, str]] | None = None) -> list[str]:
    """Each place under `src` a paid route can be sent other than through the Ask: a file naming a paid route that
    isn't schema.ts or paid.ts, or a file importing PAID that isn't Ask.tsx."""
    routes = paid_routes() if routes is None else routes
    patterns = [(path, pattern(path)) for _, path in sorted(routes)]
    found = []
    for file in sorted(p for p in src.rglob("*") if p.suffix in SUFFIXES and p.is_file()):
        name = file.relative_to(src).as_posix()
        text = file.read_text(encoding="utf-8")
        if name not in NAMES:
            found += [f"{name} names {path}" for path, rx in patterns if rx.search(text)]
        if name not in {"kit/Ask.tsx", "kit/paid.ts"} and re.search(r"import\s*\{[^}]*\bPAID\b[^}]*\}\s*from", text):
            found.append(f"{name} imports PAID")
    return found


def test_the_routes_that_spend_are_read_from_the_schema():
    routes = paid_routes()
    assert ("POST", "/api/tailor") in routes and ("POST", "/api/postings/{posting_id}/triage") in routes
    assert ("POST", "/api/poll") not in routes                         # free: it calls no model
    assert ("POST", "/api/triage-all") in routes
    assert len(routes) >= 12


def test_paid_ts_names_every_route_that_spends_and_no_other():
    assert table() == paid_routes(), (f"paid.ts lacks {sorted(paid_routes() - table())}, "
                                      f"and holds {sorted(table() - paid_routes())} that take no quote")


def test_paid_ts_says_which_routes_take_no_now():
    """With half price on, a route whose body takes no `now` has the batch's button alone (issue 2079)."""
    text = PAID_TS.read_text(encoding="utf-8")
    block = text[text.index("export const PAID"):]
    block = block[:block.index("} as const")]
    without = {(m.upper(), p) for m, p, rest in re.findall(r'method: "(\w+)", path: "([^"]+)"(.*)', block) if "now: false" in rest}
    assert table() - without == table() & routes_taking("now")


def test_a_paid_call_is_reachable_only_through_the_ask():
    assert skips_the_ask() == []
    assert re.search(r"import\s*\{[^}]*\bPAID\b", ASK.read_text(encoding="utf-8"))


def test_a_planted_write_that_skips_the_ask_fails(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(SRC, src, ignore=shutil.ignore_patterns("*.woff2"))
    assert skips_the_ask(src) == []
    planted = {
        "pages/tonight/plain.ts": 'send("post", "/api/tailor", { body: { posting_id: 1 } });\n',
        "pages/postings/template.tsx": "void send(\"post\", `/api/postings/${id}/triage` as never);\n",
        "pages/applications/named.ts": 'const at = "/api/applications/{application_id}/form/draft";\n',
        "frame/borrowed.ts": 'import { PAID } from "../kit/paid";\nsend("post", PAID.tailor.path);\n',
    }
    for name, text in planted.items():
        (src / name).write_text(text, encoding="utf-8")
    found = skips_the_ask(src)
    assert found == ["frame/borrowed.ts imports PAID",
                     "pages/applications/named.ts names /api/applications/{application_id}/form/draft",
                     "pages/postings/template.tsx names /api/postings/{posting_id}/triage",
                     "pages/tonight/plain.ts names /api/tailor"], found


def test_a_route_that_starts_taking_a_quote_must_join_paid_ts():
    schema = SCHEMA.read_text(encoding="utf-8")
    grown = re.sub(r"(    CompanyIn: \{\n)", r'\1      quoted?: components["schemas"]["QuoteIn"] | null;\n', schema, count=1)
    assert grown != schema
    assert paid_routes(grown) - table() == {("POST", "/api/companies")}, "a route that takes a quote went unseen"
