"""
Issue 798: Postings reads GET /api/nightly and Tonight GET /api/tonight, under different keys (docs/architecture.md §6, The queries;
docs/console/postings.md, What it reads). Postings' useNightly asks queries.ts's `nightlyState`, key
["tonight", "nightly-state"], and Tonight asks `tonight`, key ["tonight"], so Postings never fills Tonight's cache and
Tonight's first visit shows its grey blocks (tests/ui/test_progress.py). Both entries have the same
refresh. Reads the sources: no build and no node.
"""

import re
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "ui"
QUERIES = UI / "src" / "api" / "queries.ts"
POSTINGS = UI / "src" / "pages" / "postings"
TONIGHT = UI / "src" / "pages" / "tonight"


def entries() -> dict[str, str]:
    """queries.ts's QUERIES block: each entry's name and its text, an entry opening a line `  <name>: {`."""
    text = QUERIES.read_text(encoding="utf-8")
    block = text[text.index("export const QUERIES = {"):text.index("} as const satisfies")]
    block = re.sub(r"^\s*//.*$", "", block, flags=re.M)                  # a comment line is no entry's text
    parts = re.split(r"^  (\w+): \{", block, flags=re.M)[1:]
    return {name: re.sub(r"\s+", " ", body) for name, body in zip(parts[::2], parts[1::2])}


def field(body: str, name: str) -> str:
    (value,) = re.findall(rf"\b{name}: (\[[^\]]*\]|[^,}}]+)", body)
    return value.strip()


def asked(folder: Path) -> set[str]:
    """Every queries.ts entry a page's sources ask through queryOptions."""
    return {m for f in folder.rglob("*.ts*") for m in re.findall(r'queryOptions\("(\w+)"', f.read_text(encoding="utf-8"))}


def test_the_two_entries_have_different_keys_and_one_refresh_and_postings_reads_the_switch_alone():
    table = entries()
    tonight, state = table["tonight"], table["nightlyState"]
    assert (field(tonight, "path"), field(state, "path")) == ('"/api/tonight"', '"/api/nightly"')
    assert re.search(r'key: \["tonight"\]', tonight), tonight
    assert re.search(r'key: \["tonight", "nightly-state"\]', state), state
    for name in ("everyMs", "while", "whileVisible", "waitForLast", "onOpen", "onFocus", "staleMs", "afterAction"):
        assert field(tonight, name) == field(state, name), name


def test_postings_reads_its_own_key_and_tonight_its_own():
    assert "nightlyState" in asked(POSTINGS) and "tonight" not in asked(POSTINGS), asked(POSTINGS)
    assert "tonight" in asked(TONIGHT) and "nightlyState" not in asked(TONIGHT), asked(TONIGHT)
