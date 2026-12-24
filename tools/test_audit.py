#!/usr/bin/env python3
"""
test_audit.py: the tests that may be useless, each with its reason and the tests that cover it (issue 1261;
docs/build-guide.md, The test audit). Standard library only, but --lines, which reads coverage's data; reads the
test map and the test files, runs nothing.

    python tools/test_audit.py                       # every candidate, a Markdown list
    python tools/test_audit.py --kind covered        # one kind: covered, wording or retired
    python tools/test_audit.py --lines .coverage     # covered by lines, from coverage data recorded with test contexts
    python tools/test_audit.py --json                # the candidates as JSON

Three kinds of candidate:

- covered: a test whose code is a subset of another test's in the same module's test files, both asserting on the
  same function's result. The map keeps, per test, the files it ran and the functions it ran in src/, tools/ and
  scripts/ (tests/coverage_map.py); the subset is taken on both. With --lines, coverage data recorded with
  `--cov-context=test` over the tests in question, a pair both measured there is held to its lines as well.
- wording: a test whose every assertion compares a string, with `in`, `not in`, `==`, `!=`, `startswith` or
  `endswith`, with a text of docs/ or src/jobagent/prompts/ it read: a prompt llm.load gave, a file of docs/ read,
  or a name holding either, whole or cut, joined, split or cased.
- retired: a test marked skip with no condition, one that names a prompt llm.RETIRED_PROMPTS lists as a prompt (its
  file, or the name handed to a call), or one that names `policy.<knob>` for a knob no code of src/ names.

A candidate is a reason to read, never a verdict: a test is deleted only once its covering tests are read and still
assert the same behavior. tests/test_architecture.py is never a candidate, nor this tool's own tests, nor a test that names a CLAUDE.md rule
(RULES), and a test the map doesn't hold is never covered.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = Path.home() / ".cache" / "jobagent" / "test-map.json"       # tools/select_tests.py's MAP
MAP_VERSION = 2
MEASURED = ("src/", "tools/", "scripts/")
TEXTS = ("docs/", "src/jobagent/prompts/")
KEPT = ("tests/test_architecture.py", "tests/test_test_audit.py")   # the audit's own holds a candidate of each kind
SENTENCE = 1                    # the words a compared string needs: any words of the text, a phrase or a command
KINDS = ("covered", "wording", "retired")
ISSUE = re.compile(r"_\d+$")
WORD = re.compile(r"\w+")
STRING_TESTS = ("startswith", "endswith")
PROMPT_CALLS = {"call", "load", "load_prompt", "prompt", "prompt_text", "prompt_hash", "render", "template"}  # take a prompt's name
DESIGN_CALLS = {"text", "section"}      # tests/design.py's reads of docs/: `design.text()`, `design.section("6")`
LOADERS = {"load", "load_prompt", "prompt_text"}    # the calls that read a prompt's text: `load`, llm's
# What marks a test as one of a CLAUDE.md rule, which the audit never offers (issue 1261): its name or its text.
RULES = {
    1: re.compile(r"U\.S\. Person|Permanent Resident|HARD_STOPS|hard_stop|skip_gate_1|gate_?1|\bgate\b|location_fit|"
                  r"non_us|\bverdict|rejected|\bflags?\b"),
    2: re.compile(r"needs_input|profile\.yaml|answer bank"),
    3: re.compile(r"before triage|stored before|storage is unconditional|rule 3"),
    4: re.compile("\u2014|em dash|em_dash|long dash"),
    5: re.compile(r"never_say|entail|audience: ?hold|no_figures|\bledger\b|rule 5"),
    6: re.compile(r"invent|rule 6"),
    7: re.compile(r"empty_streak|\balarm"),
    8: re.compile(r"iteration cap|cost ceiling|\bcap\b|max_tailor_escalations|token_ceiling|rule 8"),
    9: re.compile(r"test_architecture|binding|rule 9"),
}
NOT_FUNCTIONS = {"len", "set", "sorted", "list", "dict", "str", "int", "float", "bool", "tuple", "any", "all",
                 "isinstance", "type", "repr", "min", "max", "sum", "abs", "round", "next", "iter", "frozenset",
                 "getattr", "hasattr", "range", "enumerate", "zip", "map", "filter", "open", "print", "Path",
                 "read_text", "read_bytes", "loads", "dumps", "split", "splitlines", "strip", "lower", "upper",
                 "get", "keys", "values", "items", "join", "format", "replace", "count", "index", "fetchone",
                 "fetchall", "execute", "exists", "is_file", "startswith", "endswith", "search", "match",
                 "findall", "group", "raises", "approx", "copy", "deepcopy", "partition", "rstrip", "lstrip"}


def read_map(path: Path) -> dict:
    tmap = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(tmap, dict) or tmap.get("version") != MAP_VERSION or not isinstance(tmap.get("tests"), list):
        raise SystemExit(f"the test map at {path} isn't one this audit reads (version {MAP_VERSION})")
    return tmap


def entries(tmap: dict) -> dict[str, dict]:
    """Each test's files ran and opened, and its (file, scope) functions in MEASURED, from the map's lists."""
    tests = tmap["tests"]
    found = {t: {"ran": set(), "opened": set(), "functions": set()} for t in tests}
    for kind in ("ran", "opened"):
        for path, indices in (tmap.get(kind) or {}).items():
            for i in indices:
                found[tests[i]][kind].add(path)
    for path, names in (tmap.get("functions") or {}).items():
        for name, indices in names.items():
            for i in indices:
                found[tests[i]]["functions"].add((path, name))
    return found


def base_id(nodeid: str) -> str:
    """The node id without its parameters: the function the test file defines."""
    return nodeid.split("[", 1)[0]


def module_stems(root: Path) -> set[str]:
    stems = set()
    for top in MEASURED:
        for path in (root / top).rglob("*.py"):
            if path.stem != "__init__":
                stems.add(path.stem)
    return stems


def module_of(test_file: str, stems: set[str]) -> str:
    """The module a test file is of: its name less `test_` and an issue number, cut to the longest source module
    stem it begins with (tests/test_triage_lane_244.py is triage's); a name no stem begins is its own module."""
    name = ISSUE.sub("", Path(test_file).stem.removeprefix("test_"))
    words = name.split("_")
    for n in range(len(words), 0, -1):
        if "_".join(words[:n]) in stems:
            return "_".join(words[:n])
    return name


def _call_name(call: ast.Call) -> str | None:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None


TEXT_FILES: dict[str, str] = {}      # each text's file name, `server.md`, with its folder: text_files fills it


def text_files(root: Path) -> dict[str, str]:
    found = {}
    for folder in reversed(TEXTS):
        for path in (root / folder).rglob("*.md"):
            found[path.name] = folder
    found.pop("README.md", None)        # a name of every folder's index, extension/'s too: never a text by itself
    return found


def _text_of(value: str) -> str | None:
    """The folder of the text of docs/ or the prompts a string names: `docs/server.md`, `prompts/triage.md`,
    `server.md`; None for any other string."""
    if value.startswith("docs/"):
        return "docs/"
    if "prompts/" in value:
        return "src/jobagent/prompts/"
    return TEXT_FILES.get(value)


def _called(node: ast.AST) -> set[str]:
    """The last name of every call in `node`: `triage.run(...)` is `run`."""
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            f = sub.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if name and name not in NOT_FUNCTIONS:
                names.add(name)
    return names


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _sentence(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and len(WORD.findall(node.value)) >= SENTENCE


def _strings(node: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


class TestInfo:
    """What the audit reads of one test function: the functions its assertions take results from, whether its every
    assertion compares a string with a text of docs/ or the prompts it read, its strings and whether it is skipped
    with no condition."""

    def __init__(self, node: ast.FunctionDef, source: str, bound: dict[str, str] | None = None):
        bound = bound or {}
        self.name = node.name
        self.text = ast.get_source_segment(source, node) or ""
        asserts = [n for n in ast.walk(node) if isinstance(n, ast.Assert)]
        self.asserts = len(asserts)
        assigned: dict[str, set[str]] = defaultdict(set)
        values: dict[str, list[ast.AST]] = defaultdict(list)
        sentences: dict[str, bool] = {}
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and sub.value is not None:
                targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                for t in targets:
                    for name in _names(t):
                        assigned[name] |= _called(sub.value)
                        values[name].append(sub.value)
            if isinstance(sub, (ast.For, ast.comprehension)):
                if isinstance(sub.iter, (ast.Tuple, ast.List, ast.Set)):
                    every = bool(sub.iter.elts) and all(_sentence(e) for e in sub.iter.elts)
                    for name in _names(sub.target):
                        sentences[name] = every
                else:
                    for name in _names(sub.target):
                        values[name].append(sub.iter)
        self.asserted = set()
        for a in asserts:
            self.asserted |= _called(a.test)
            for name in _names(a.test):
                self.asserted |= assigned.get(name, set())
        self.read: set[str] = set()                 # the folders of the texts its compared values come from
        texts = {n: f for n, f in bound.items()}
        for _ in range(4):                          # a name assigned from a read text is a read text, a few steps on
            for name, exprs in values.items():
                if name not in texts:
                    folder = next((f for e in exprs if (f := self._reads(e, texts))), None)
                    if folder:
                        texts[name] = folder
        self.wording = bool(asserts) and all(self._compares(a.test, sentences, texts) for a in asserts)
        self.strings = _strings(node)
        self.prompt_args = {a.value for sub in ast.walk(node) if isinstance(sub, ast.Call)
                            for a in sub.args[:1] if isinstance(a, ast.Constant) and isinstance(a.value, str)
                            and _call_name(sub) in PROMPT_CALLS}
        self.skipped = any(self._skip(d) for d in node.decorator_list)

    @staticmethod
    def _reads(expr: ast.AST, texts: dict[str, str]) -> str | None:
        """The folder of the text of docs/ or the prompts `expr` is, or None: a prompt loaded, a file of docs/ read, a
        name holding such a text, the design read through tests/design.py, or one of these cut, joined, split or cased."""
        if isinstance(expr, ast.Name):
            return texts.get(expr.id)
        if isinstance(expr, (ast.Subscript, ast.Attribute)):
            return TestInfo._reads(expr.value, texts)
        if isinstance(expr, ast.BinOp):
            return TestInfo._reads(expr.left, texts) or TestInfo._reads(expr.right, texts)
        if isinstance(expr, ast.Call):
            name = _call_name(expr)
            if name in DESIGN_CALLS and isinstance(expr.func, ast.Attribute) \
                    and isinstance(expr.func.value, ast.Name) and expr.func.value.id == "design":
                return "docs/"
            if name in LOADERS and (name != "load" or isinstance(expr.func, ast.Attribute)
                                    and ast.unparse(expr.func.value).endswith("llm")):
                return "src/jobagent/prompts/"
            if name in ("read_text", "open"):
                where = expr.func.value if name == "read_text" and isinstance(expr.func, ast.Attribute) \
                    else expr.args[0] if expr.args else None
                return _path_text(where) if where is not None else None
            if isinstance(expr.func, ast.Name):
                return texts.get(expr.func.id)
            if isinstance(expr.func, ast.Attribute):
                for part in (expr.func.value, *expr.args):
                    if folder := TestInfo._reads(part, texts):
                        return folder
        return None

    def _compares(self, test: ast.AST, sentences: dict[str, bool], texts: dict[str, str]) -> bool:
        def is_sentence(n):
            return _sentence(n) or (isinstance(n, ast.Name) and sentences.get(n.id, False))

        def read(n):
            folder = self._reads(n, texts)
            if folder:
                self.read.add(folder)
            return bool(folder)

        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            test = test.operand
        if isinstance(test, ast.BoolOp):
            return all(self._compares(v, sentences, texts) for v in test.values)
        if isinstance(test, ast.Compare) and len(test.ops) == 1 \
                and isinstance(test.ops[0], (ast.In, ast.NotIn, ast.Eq, ast.NotEq)):
            left, right = test.left, test.comparators[0]
            return (is_sentence(left) and read(right)) or (is_sentence(right) and read(left))
        if isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) and test.func.attr in STRING_TESTS:
            return len(test.args) == 1 and is_sentence(test.args[0]) and read(test.func.value)
        if isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id in ("all", "any") \
                and len(test.args) == 1 and isinstance(test.args[0], ast.GeneratorExp):
            gen = test.args[0]
            inner = dict(sentences)
            for comp in gen.generators:
                if isinstance(comp.iter, (ast.Tuple, ast.List, ast.Set)):
                    every = bool(comp.iter.elts) and all(_sentence(e) for e in comp.iter.elts)
                    inner.update({n: every for n in _names(comp.target)})
            return self._compares(gen.elt, inner, texts)
        return False

    @staticmethod
    def _skip(dec: ast.AST) -> bool:
        """`@pytest.mark.skip` or `@pytest.mark.skip(reason=...)`: skipped whatever the machine."""
        target = dec.func if isinstance(dec, ast.Call) else dec
        return isinstance(target, ast.Attribute) and target.attr == "skip"

    def rules(self) -> list[int]:
        text = self.name.replace("_", " ") + "\n" + self.text
        return [n for n, pattern in RULES.items() if pattern.search(text)]


def read_tests(path: Path, rel: str) -> dict[str, TestInfo]:
    """Every test function of a test file, by its node id less parameters: `file::test` or `file::Class::test`."""
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError, ValueError):
        return {}
    bound = text_names(tree)
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            found[f"{rel}::{node.name}"] = TestInfo(node, source, bound)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    found[f"{rel}::{node.name}::{sub.name}"] = TestInfo(sub, source, bound)
    return found


def _path_text(expr: ast.AST) -> str | None:
    """The folder of the text of docs/ or the prompts a path expression names: `ROOT / "docs" / "server.md"`,
    `"docs/server.md"`, `PROMPTS / f"{name}.md"` where PROMPTS names the prompts' folder, or any path one of whose earlier
    parts is the folder, `ROOT / "docs" / "decisions" / name`; None for any other."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        if expr.value in ("docs", "docs/"):
            return "docs/"
        if expr.value in ("prompts", "prompts/"):
            return "src/jobagent/prompts/"
        return _text_of(expr.value)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        return _path_text(expr.right) or _path_text(expr.left)
    if isinstance(expr, ast.Attribute) and expr.attr in ("PROMPTS", "DOCS"):
        return "src/jobagent/prompts/" if expr.attr == "PROMPTS" else "docs/"
    return None


def text_names(tree: ast.Module) -> dict[str, str]:
    """The test file's module-level names bound to a text of docs/ or the prompts, each with the text's folder: an
    assignment of a path that names one, or of that text read, and a function that returns one."""
    bound: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            folder = _path_text(node.value) or TestInfo._reads(node.value, bound)
            for t in targets:
                if isinstance(t, ast.Name) and folder:
                    bound[t.id] = folder
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("test"):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and sub.value is not None \
                        and (folder := TestInfo._reads(sub.value, bound)):
                    bound[node.name] = folder
                    break
    return bound


def all_tests(root: Path) -> dict[str, TestInfo]:
    TEXT_FILES.clear()
    TEXT_FILES.update(text_files(root))
    found = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        if ".venv" in rel.split("/") or "node_modules" in rel.split("/"):
            continue
        found.update(read_tests(path, rel))
    return found


def line_sets(path: Path, root: Path = ROOT) -> dict[str, set[tuple[str, int]]]:
    """Each test's (file, line) pairs from coverage data recorded with `--cov-context=test`: a context is
    `<node id>|run` (pytest-cov's), and its setup and teardown phases join its run. A file is named by its path
    in `root`, the checkout whose tests are read."""
    import coverage                                          # a dev dependency, read only with --lines

    data = coverage.CoverageData(basename=str(path))
    data.read()
    found: dict[str, set] = defaultdict(set)
    for file in data.measured_files():
        rel = Path(file).resolve()
        try:
            rel = rel.relative_to(root.resolve()).as_posix()
        except ValueError:
            rel = str(rel)
        for line, contexts in (data.contexts_by_lineno(file) or {}).items():
            for ctx in contexts:
                if ctx:
                    found[ctx.rsplit("|", 1)[0]].add((rel, line))
    return dict(found)


def measured(funcs: set) -> set:
    return {f for f in funcs if f[0].startswith(MEASURED)}


def covered(tmap: dict, infos: dict[str, TestInfo], stems: set[str], lines: dict | None = None) -> list[dict]:
    """The tests whose measured functions and files ran are a subset of another test's of the same module's test
    files, the two sharing a function their assertions take a result from. Where two tests run the same code, the
    one with fewer assertions is the candidate (the later node id on a tie), so the pair is offered once."""
    found = []
    by_module: dict[str, list[str]] = defaultdict(list)
    tests = entries(tmap)
    for nodeid in tests:
        f = nodeid.split("::", 1)[0]
        if f in KEPT or base_id(nodeid) not in infos:
            continue
        by_module[module_of(f, stems)].append(nodeid)
    for module, ids in sorted(by_module.items()):
        code = {}
        for t in ids:
            funcs = measured(tests[t]["functions"])
            names = {name.rsplit(".", 1)[-1] for _, name in funcs}
            asserted = infos[base_id(t)].asserted & names
            if funcs and asserted:
                code[t] = (frozenset(funcs), frozenset(p for p in tests[t]["ran"] if p.startswith(MEASURED)), asserted)
        ordered = sorted(code, key=lambda t: len(code[t][0]))
        for a in ordered:
            fa, ra, sa = code[a]
            covers = []
            for b in ordered:
                if b == a or base_id(b) == base_id(a):
                    continue
                fb, rb, sb = code[b]
                if len(fb) < len(fa) or not fa <= fb or not ra <= rb or not sa & sb:
                    continue
                if fa == fb and ra == rb:
                    ka, kb = infos[base_id(a)].asserts, infos[base_id(b)].asserts
                    if ka > kb or (ka == kb and a < b):   # a has more assertions, or ties and comes first: a is kept
                        continue
                if lines is not None and a in lines and b in lines and not lines[a] <= lines[b]:
                    continue
                covers.append(b)
            if covers:
                rules = infos[base_id(a)].rules()
                if rules:
                    continue
                by_lines = lines is not None and a in lines and all(b in lines for b in covers)
                found.append({"kind": "covered", "test": a, "module": module,
                              "reason": f"its code is a subset of the covering tests' "
                                        f"({'by line' if by_lines else 'by function'}), asserting on "
                                        f"{', '.join(sorted(sa))}",
                              "covering": sorted(covers)[:5], "of": len(covers)})
    return found


def wording(tmap: dict, infos: dict[str, TestInfo]) -> list[dict]:
    """The tests whose every assertion compares a string with a text of docs/ or the prompts they read; the map's
    record of the files a test opened names the texts where it holds the test."""
    found = []
    opened: dict[str, set] = defaultdict(set)
    for nodeid, e in entries(tmap).items():
        opened[base_id(nodeid)] |= {p for p in e["opened"] if p.startswith(TEXTS)}
    for test, info in sorted(infos.items()):
        if test.split("::", 1)[0] in KEPT or not info.wording or info.rules():
            continue
        texts = {p for p in opened.get(test, ()) if p.startswith(tuple(info.read))} or info.read
        found.append({"kind": "wording", "test": test,
                      "reason": f"its {info.asserts} assertion(s) only compare words of {', '.join(sorted(texts))}",
                      "covering": [], "of": 0})
    return found


def retired(infos: dict[str, TestInfo], retired_prompts: tuple[str, ...], knobs: set[str]) -> list[dict]:
    """The tests skipped with no condition, naming a retired prompt as a prompt, or naming a policy knob that no code
    of src/ names."""
    found = []
    policy = re.compile(r"\bpolicy\.([a-z_]+)\b(?!\.|/)")
    for test, info in sorted(infos.items()):
        if test.split("::", 1)[0] in KEPT or info.rules():
            continue
        why = []
        if info.skipped:
            why.append("it is marked skip with no condition")
        named = sorted(p for p in retired_prompts
                       if p in info.prompt_args or any(f"{p}.md" in s or f"prompts/{p}" in s for s in info.strings))
        if named:
            why.append(f"it names the retired prompt {', '.join(named)}")
        gone = sorted({m for s in info.strings for m in policy.findall(s)} - knobs - {"yaml"}) if knobs else []
        if gone:
            why.append(f"it names policy.{', policy.'.join(gone)}, which no code of src/ names")
        if why:
            found.append({"kind": "retired", "test": test, "reason": "; ".join(why), "covering": [], "of": 0})
    return found


def source_names(root: Path) -> tuple[tuple[str, ...], set[str]]:
    """llm.RETIRED_PROMPTS, read from src/jobagent/llm.py's text, and every quoted word in src/'s code, the names a
    knob still read has; no import."""
    prompts = ()
    llm = root / "src" / "jobagent" / "llm.py"
    if llm.is_file():
        m = re.search(r"^RETIRED_PROMPTS = \(([^)]*)\)", llm.read_text(encoding="utf-8"), re.M)
        if m:
            prompts = tuple(re.findall(r"['\"](\w+)['\"]", m.group(1)))
    words = set()
    for path in (root / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        words |= {w for pair in re.findall(r"['\"](\w+)['\"]|policy\.(\w+)", text) for w in pair if w}
    return prompts, words


def audit(tmap: dict, root: Path = ROOT, kinds=KINDS, lines: dict | None = None) -> list[dict]:
    infos = all_tests(root)
    found = []
    if "covered" in kinds:
        found += covered(tmap, infos, module_stems(root), lines)
    if "wording" in kinds:
        found += wording(tmap, infos)
    if "retired" in kinds:
        found += retired(infos, *source_names(root))
    return found


def report(found: list[dict]) -> str:
    out = [f"# Test audit: {len(found)} candidate(s)", ""]
    for kind in KINDS:
        rows = [c for c in found if c["kind"] == kind]
        out.append(f"## {kind} ({len(rows)})")
        out.append("")
        for c in rows:
            line = f"- `{c['test']}`: {c['reason']}"
            if c["covering"]:
                more = f" and {c['of'] - len(c['covering'])} more" if c["of"] > len(c["covering"]) else ""
                line += f"; covered by {', '.join(f'`{b}`' for b in c['covering'])}{more}"
            out.append(line)
        out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    ap.add_argument("--map", type=Path, default=MAP, help=f"the test map ({MAP})")
    ap.add_argument("--root", type=Path, default=ROOT, help="the checkout whose tests are read (this one)")
    ap.add_argument("--kind", choices=KINDS, action="append", help="one kind of candidate; repeat for more")
    ap.add_argument("--lines", type=Path, help="coverage data recorded with --cov-context=test: covered by line")
    ap.add_argument("--json", action="store_true", help="the candidates as JSON")
    args = ap.parse_args(argv)
    lines = line_sets(args.lines, args.root) if args.lines else None
    found = audit(read_map(args.map), args.root, tuple(args.kind or KINDS), lines)
    print(json.dumps(found, indent=1) if args.json else report(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
