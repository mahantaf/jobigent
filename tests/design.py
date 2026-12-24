"""
Where the design's text is (docs/architecture.md, the index; issue 1596). docs/architecture.md lists every section with
its file under docs/design/, and this reads that list, so no test keeps a copy of the layout: `files` is every file in
the index's order, `section` one section's text, and `text` the whole document, joined. Nothing is kept between calls,
so the test map sees each file a test opens.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs" / "architecture.md"
FOLDER = ROOT / "docs" / "design"

# An index line: `- §2.4 <name>: `docs/design/<file>.md``, or for a section in several files `- §5 <name>:` and under it
# one `  - <part>: `docs/design/<folder>/<file>.md`` a file.
SECTION_LINE = re.compile(r"- §(?P<number>\d+(?:\.\d+)?) (?P<name>.+?):(?: `docs/design/(?P<file>[^`]+)`)?")
PART_LINE = re.compile(r"  - (?P<name>.+): `docs/design/(?P<file>[^`]+)`")


def index() -> dict[str, tuple[str, list[Path]]]:
    """{section number: (its name, its files in order)}, in the index's order."""
    found: dict[str, tuple[str, list[Path]]] = {}
    paths: list[Path] = []
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        if m := SECTION_LINE.fullmatch(line):
            assert m["number"] not in found, f"the index lists §{m['number']} twice"
            paths = [FOLDER / m["file"]] if m["file"] else []
            found[m["number"]] = (m["name"], paths)
        elif m := PART_LINE.fullmatch(line):
            paths.append(FOLDER / m["file"])
        else:
            assert not line.lstrip().startswith("- "), f"index line not understood: {line!r}"
    return found


def files() -> list[Path]:
    return [path for _, paths in index().values() for path in paths]


def section(number: str) -> str:
    """The text of section `number`, its heading first. `2` is only the heading its subsections stand under."""
    return "".join(path.read_text(encoding="utf-8") for path in index()[number][1])


def text() -> str:
    """The whole design as one document: the index's opening, down to its first rule, then every file in order."""
    opening, rule, _ = INDEX.read_text(encoding="utf-8").partition("\n---\n\n")
    return opening + rule + "".join(path.read_text(encoding="utf-8") for path in files())
