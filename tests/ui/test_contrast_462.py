"""
Issue 462: the contrast of every text and control-edge pair kit one draws, computed from ui/src/tokens.css in both
themes against the plan's §9 (docs/architecture.md §6, Proof, the new interface: The kit): text 4.5 to 1; control edges,
off switches and hollow dots 3 to 1; a control that can't be used, dimmed, never under 3 to 1 (the plan's §6.2). In
the default run: it reads one file.

Every pair must pass: light `--line-strong` is #758193 since the fix round of Nov 24, 7:25 PM, 3.71 to 1 on
`--raised`, 3.21 on `--ground` and 3.03 on `--sunken` (docs/decisions/issue-462.md).
"""

import re

from tests.ui.conftest import UI

TOKENS = UI / "src" / "tokens.css"
TEXT, EDGE, DIMMED = 4.5, 3.0, 3.0

# (foreground, background, what draws it): each in both themes
TEXT_PAIRS = [
    ("ink", "ground", "a sentence on the page"),
    ("ink", "raised", "a panel's text, an outlined button, a field's label"),
    ("ink", "sunken", "the selected tab's words"),
    ("ink-2", "ground", "a field's value hint on the page"),
    ("ink-2", "raised", "a quiet button, a hint, a column's name, a chip, a tag, a count"),
    ("ink-2", "sunken", "a waiting button, a plain pill, a tab's words and count"),
    ("ink-3", "raised", "fit's unit"),
    ("accent", "raised", "a link, the current station's word"),
    ("accent", "ground", "a link on the page"),
    ("accent-ink", "accent", "the filled button"),
    ("accent-ink", "accent-hover", "the filled button under the pointer"),
    ("accent-strong", "accent-soft", "a tonal button, an accent pill"),
    ("ink", "accent-soft", "a ticked row's text"),
    ("ink-2", "accent-soft", "a ticked row's column names on a phone"),
    ("ground", "ink", "the ink button, a pressed chip"),
    ("stop", "raised", "the danger button, a field's error line"),
    ("go", "go-soft", "a go pill"),
    ("wait", "wait-soft", "a waiting pill"),
    ("stop", "stop-soft", "a stop pill"),
    ("wait", "raised", "a station that waits for him, in words"),
]
EDGE_PAIRS = [
    ("line-strong", "raised", "a control's edge, an off switch, a hollow dot on a panel"),
    ("line-strong", "ground", "a field's edge against its own fill"),
    ("accent", "raised", "the filled button's edge, an on switch, a focused field"),
    ("accent", "ground", "the focus ring on the page"),
    ("stop", "ground", "a field's edge with an error"),
    ("ink", "raised", "a pressed chip's edge"),
    ("ink-2", "raised", "a done station, fit's bar"),
    ("go", "sunken", "fit's bar, high"),
    ("wait", "sunken", "fit's bar, low"),
]
DIMMED_PAIRS = [
    ("ink-3", "raised", "a disabled button or chip"),
    ("ink-3", "sunken", "a disabled tab"),
]


def block(css: str, selector: str) -> dict[str, str]:
    start = css.index("{", css.index(selector)) + 1
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})\b", css[start:css.index("}", start)]))


def themes() -> dict[str, dict[str, str]]:
    css = TOKENS.read_text(encoding="utf-8")
    light = block(css, ":root {")
    dark = {**light, **block(css, ':root[data-theme="dark"]')}
    system_dark = {**light, **block(css, ':root:not([data-theme="light"])')}
    assert system_dark == dark, "the system's dark theme and the picked one differ in tokens.css"
    return {"light": light, "dark": dark}


def luminance(color: str) -> float:
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_ratio_is_wcags():
    assert round(ratio("#000000", "#FFFFFF"), 2) == 21.0
    assert round(ratio("#777777", "#FFFFFF"), 2) == 4.48
    assert ratio("#2446D8", "#2446D8") == 1.0


def test_every_text_and_control_edge_pair_meets_section_9_in_both_themes():
    found = []
    for theme, tokens in themes().items():
        for pairs, least, kind in ((TEXT_PAIRS, TEXT, "text"), (EDGE_PAIRS, EDGE, "edge"), (DIMMED_PAIRS, DIMMED, "dimmed")):
            for fg, bg, what in pairs:
                measured = ratio(tokens[fg], tokens[bg])
                if measured < least:
                    found.append(f"{kind} --{fg} on --{bg} in {theme}: {measured:.2f} to 1, under {least} ({what})")
    assert not found, "\n".join(found)
