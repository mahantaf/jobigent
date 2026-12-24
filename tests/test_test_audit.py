"""
The test audit (issue 1261; docs/build-guide.md, The test audit): tools/test_audit.py, on a scratch tree and a map
written here, lists a test whose code is a subset of another's with its covering test, and a test whose only
assertions compare the words of a doc or a prompt; a test with a behavior assertion is not listed. No network, no
model call; the real map and the real tests are never read.
"""

import importlib.util
import json
from pathlib import Path

import coverage

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("test_audit_1261", ROOT / "tools" / "test_audit.py")
test_audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(test_audit)

SHOP = '''
def price(n):
    return n * 2


def total(items):
    return sum(price(i) for i in items)
'''

TESTS = '''
from pathlib import Path

from jobagent import shop

ROOT = Path(__file__).resolve().parents[1]


def test_price_doubles():
    assert shop.price(2) == 4


def test_total_adds_the_prices():
    assert shop.total([1, 2]) == 6
    assert shop.price(3) == 6


def test_the_doc_says_how_it_prices():
    doc = (ROOT / "docs" / "shop.md").read_text(encoding="utf-8")
    assert "A price is twice its number." in doc


def test_the_prompt_says_how_it_prices():
    body = " ".join(llm.load("shop_price")[1].split())
    for words in ("twice the number", "never rounded"):
        assert words in body


def test_the_doc_and_the_code_agree():
    doc = (ROOT / "docs" / "shop.md").read_text(encoding="utf-8")
    assert str(shop.price(2)) in doc
'''


def tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel, text in {"src/jobagent/shop.py": SHOP, "tests/test_shop.py": TESTS,
                      "docs/shop.md": "A price is twice its number: 4 for 2.\n",
                      "src/jobagent/prompts/shop_price.md": "Price at twice the number, never rounded.\n"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def a_map() -> dict:
    """What the map holds for tests/test_shop.py: test_price_doubles runs price; test_total_adds_the_prices runs
    price and total; the doc tests open the doc, and the last runs price too."""
    tests = [f"tests/test_shop.py::{t}" for t in ("test_price_doubles", "test_total_adds_the_prices",
                                                  "test_the_doc_says_how_it_prices", "test_the_prompt_says_how_it_prices",
                                                  "test_the_doc_and_the_code_agree")]
    return {"version": 2, "commit": "0" * 40, "tests": tests,
            "ran": {"src/jobagent/shop.py": [0, 1, 4]}, "listed": {}, "under": {},
            "opened": {"docs/shop.md": [2, 4], "src/jobagent/prompts/shop_price.md": [3]},
            "functions": {"src/jobagent/shop.py": {"<module>": [0, 1, 4], "price": [0, 1, 4], "total": [1]}},
            "browser": [], "readers": {}}


def by_test(found: list[dict]) -> dict[str, dict]:
    return {c["test"].split("::", 1)[1]: c for c in found}


def test_a_subset_covered_test_is_listed_with_its_covering_test(tmp_path):
    found = by_test(test_audit.audit(a_map(), tree(tmp_path), ("covered",)))
    assert set(found) == {"test_price_doubles", "test_the_doc_and_the_code_agree"}
    got = found["test_price_doubles"]
    assert got["kind"] == "covered" and got["covering"] == ["tests/test_shop.py::test_total_adds_the_prices"]
    assert "asserting on price" in got["reason"] and "by function" in got["reason"]
    # the same code as test_price_doubles and as many assertions: the later of the two is offered, covered by both
    assert found["test_the_doc_and_the_code_agree"]["covering"] == ["tests/test_shop.py::test_price_doubles",
                                                                   "tests/test_shop.py::test_total_adds_the_prices"]
    assert "test_total_adds_the_prices" not in found                # it runs more than any other test of the file


def test_a_wording_only_test_is_listed_and_a_behavior_assertion_is_not(tmp_path):
    found = by_test(test_audit.audit(a_map(), tree(tmp_path), ("wording",)))
    assert set(found) == {"test_the_doc_says_how_it_prices", "test_the_prompt_says_how_it_prices"}
    assert found["test_the_doc_says_how_it_prices"]["reason"].endswith("compare words of docs/shop.md")
    assert found["test_the_prompt_says_how_it_prices"]["reason"].endswith(
        "compare words of src/jobagent/prompts/shop_price.md")


def test_the_design_and_a_path_with_its_folder_earlier_are_texts_read(tmp_path):
    root = tree(tmp_path)
    (root / "tests" / "test_words.py").write_text('''
from tests import design

ALL = design.text()


def test_the_section():
    assert "It is priced." in design.section("6")


def test_the_whole():
    assert "It is priced." in " ".join(ALL.split())


def test_a_file_under_the_folder():
    assert "It is priced." in (ROOT / "docs" / "notes" / name).read_text()


def test_the_index():
    assert "It is priced." in (ROOT / "docs" / "README.md").read_text(encoding="utf-8")


def test_another_text():
    assert "It is priced." in page.text() and "It is priced." in (ROOT / "extension" / "README.md").read_text()
''')
    found = {t: c for t, c in by_test(test_audit.audit(a_map(), root, ("wording",))).items() if "test_words" in c["test"]}
    assert set(found) == {"test_the_section", "test_the_whole", "test_a_file_under_the_folder", "test_the_index"}
    assert all(c["reason"].endswith("compare words of docs/") for c in found.values())


def test_a_test_of_a_claude_md_rule_or_of_the_architecture_is_never_listed(tmp_path):
    root = tree(tmp_path)
    shop = root / "tests" / "test_shop.py"
    shop.write_text(shop.read_text().replace("def test_price_doubles():\n",
                                             "def test_price_doubles():\n    # a flag on the row, never a rejection\n"))
    assert set(by_test(test_audit.audit(a_map(), root, ("covered",)))) == {"test_the_doc_and_the_code_agree"}
    shop.rename(root / "tests" / "test_architecture.py")
    tmap = a_map()
    tmap["tests"] = [t.replace("test_shop.py", "test_architecture.py") for t in tmap["tests"]]
    assert test_audit.audit(tmap, root) == []


def test_lines_keep_a_pair_whose_lines_are_not_a_subset(tmp_path):
    root = tree(tmp_path)
    shop = str(root / "src" / "jobagent" / "shop.py")
    data = coverage.CoverageData(basename=str(tmp_path / "cov"))
    for ctx, lines in (("tests/test_shop.py::test_price_doubles|run", [2, 3]),
                       ("tests/test_shop.py::test_total_adds_the_prices|run", [6, 7])):
        data.set_context(ctx)
        data.add_lines({shop: lines})
    data.write()
    lines = test_audit.line_sets(tmp_path / "cov")
    found = by_test(test_audit.audit(a_map(), root, ("covered",), lines))
    assert "test_price_doubles" not in found                        # its lines 2 and 3 are no subset of 6 and 7
    assert "by function" in found["test_the_doc_and_the_code_agree"]["reason"]      # not measured: by function still
    data.set_context("tests/test_shop.py::test_total_adds_the_prices|run")
    data.add_lines({shop: [2, 3]})
    data.write()
    got = by_test(test_audit.audit(a_map(), root, ("covered",), test_audit.line_sets(tmp_path / "cov")))
    assert got["test_price_doubles"]["covering"] == ["tests/test_shop.py::test_total_adds_the_prices"]
    assert "by line" in got["test_price_doubles"]["reason"]


def test_line_sets_names_a_file_by_its_path_in_the_checkout_given(tmp_path, monkeypatch, capsys):
    root = tree(tmp_path)
    data = coverage.CoverageData(basename=str(tmp_path / "cov"))
    data.set_context("tests/test_shop.py::test_price_doubles|run")
    data.add_lines({str(root / "src" / "jobagent" / "shop.py"): [2, 3]})
    data.write()
    want = {"tests/test_shop.py::test_price_doubles": {("src/jobagent/shop.py", 2), ("src/jobagent/shop.py", 3)}}
    assert test_audit.line_sets(tmp_path / "cov", root) == want
    seen = []
    monkeypatch.setattr(test_audit, "audit", lambda tmap, root, kinds, lines: seen.append(lines) or [])
    (tmp_path / "map.json").write_text(json.dumps(a_map()))
    assert test_audit.main(["--map", str(tmp_path / "map.json"), "--root", str(root),
                            "--lines", str(tmp_path / "cov")]) == 0
    assert seen == [want]


def test_a_skipped_test_and_a_retired_prompt_are_listed(tmp_path):
    root = tree(tmp_path)
    (root / "src" / "jobagent" / "llm.py").write_text('RETIRED_PROMPTS = ("shop_list",)\nKNOB = "price_mode"\n')
    (root / "tests" / "test_old.py").write_text(
        "import pytest\n\n\n@pytest.mark.skip(reason='gone')\ndef test_skipped():\n    assert True\n\n\n"
        "def test_the_list_prompt():\n    assert llm.call('shop_list') is None\n\n\n"
        "def test_a_knob():\n    assert 'policy.price_mode and policy.gone_mode'\n")
    found = by_test(test_audit.audit(a_map(), root, ("retired",)))
    assert found["test_skipped"]["reason"] == "it is marked skip with no condition"
    assert found["test_the_list_prompt"]["reason"] == "it names the retired prompt shop_list"
    assert found["test_a_knob"]["reason"] == "it names policy.gone_mode, which no code of src/ names"


def test_the_command_prints_the_candidates(tmp_path, capsys):
    root = tree(tmp_path)
    (tmp_path / "map.json").write_text(json.dumps(a_map()))
    assert test_audit.main(["--map", str(tmp_path / "map.json"), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Test audit: 4 candidate(s)")
    assert "- `tests/test_shop.py::test_price_doubles`: " in out and "covered by `tests/test_shop.py::test_total" in out
