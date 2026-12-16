"""
The code runs on Python 3.11 as well as 3.12 (CLAUDE.md, machine constraints): the Mac's python.org build may be 3.11.
Python 3.12 lets an f-string's replacement field hold a backslash or the f-string's own quote; 3.11 refuses the whole
file. This reads every .py file's tokens, as 3.12 gives them, and fails on either (fix round 1 of #47, clarity.py's
record sentence).
"""
import io
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("src", "tools", "scripts", "tests")


def delimiter(token: str) -> str:
    """The quote an f-string or a string opens with: three of it when tripled."""
    body = token.lstrip("rRbBuUfF")
    return body[:3] if body[:3] in ('"""', "'''") else body[:1]


def clashes(inner: str, outer: str) -> bool:
    """Would 3.11 read this string's quote as closing the f-string around it? Its quote character, inside a single-quoted
    f-string; three of it, inside a triple-quoted one."""
    return inner[0] == outer[0] and (len(outer) == 1 or len(inner) == 3)


def problems(source: str) -> list[tuple[int, str]]:
    """(line, why) for each backslash or enclosing quote inside an f-string's replacement field, and, in one that isn't
    triple quoted, each line break or comment there, which 3.11 refuses too."""
    out, open_quotes = [], []                         # the delimiters of the f-strings the token sits in, outermost first
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.FSTRING_END:
            open_quotes.pop()
            continue
        inside = bool(open_quotes) and not (tok.type == tokenize.FSTRING_MIDDLE and len(open_quotes) == 1)
        if inside:
            if "\\" in tok.string:
                out.append((tok.start[0], "a backslash in a replacement field"))
            if tok.type in (tokenize.STRING, tokenize.FSTRING_START) and any(clashes(delimiter(tok.string), q) for q in open_quotes):
                out.append((tok.start[0], "the f-string's own quote in a replacement field"))
            if tok.type == tokenize.NL and any(len(q) == 1 for q in open_quotes):
                out.append((tok.start[0], "a line break in a replacement field"))
            if tok.type == tokenize.COMMENT and any(len(q) == 1 for q in open_quotes):
                out.append((tok.start[0], "a comment in a replacement field"))
        if tok.type == tokenize.FSTRING_START:
            open_quotes.append(delimiter(tok.string))
    return out


@pytest.mark.slow                                        # over 1.4 s on the server (issue 87)
@pytest.mark.skipif(sys.version_info < (3, 12), reason="3.11 can't import such a file at all, so the suite fails anyway")
def test_no_f_string_needs_python_3_12():
    found = {}
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if bad := problems(path.read_text(encoding="utf-8")):
                found[str(path.relative_to(ROOT))] = bad
    assert found == {}


@pytest.mark.skipif(sys.version_info < (3, 12), reason="the tokens read are 3.12's")
def test_the_check_finds_what_3_11_refuses():
    assert problems('x = f"a {y.strip(\' \\"\')} b"\n') == [(1, "a backslash in a replacement field")]
    assert problems('x = f"a {d["k"]} b"\n') == [(1, "the f-string's own quote in a replacement field")]
    assert problems('x = f"a {"""z"""!r}"\n') == [(1, "the f-string's own quote in a replacement field")]
    assert problems('x = f"a \\"{y}\\" {d[\'k\']}"\n') == []
    assert problems('x = f"""a {d["k"]}"""\n') == []
    assert problems('x = f"a {f(1,\n  2)}"\n') == [(1, "a line break in a replacement field")]
    assert problems('x = f"a {y  # why\n}"\n') == [(1, "a comment in a replacement field"), (1, "a line break in a replacement field")]
    assert problems('x = f"""a {f(1,\n  2)}"""\n') == []                     # triple quoted: 3.11 takes a line break
