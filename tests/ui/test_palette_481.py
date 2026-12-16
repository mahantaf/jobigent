"""
Issue 481: the palette check of the charts' three series colors, in Python with no package (docs/architecture.md §6,
Proof, the new interface: Charts; the plan's §6.6), ported from the palette validator the plan's colors were checked
with: in each theme, every series color's OKLCH lightness inside the theme's band and its chroma at the floor or over;
neighbours in the fixed order apart by an OKLab ΔE×100 of at least 8 under protanopia and deuteranopia (Machado,
Oliveira and Fernandes 2009, severity 1.0) and of at least 6 under tritanopia, and of at least 15 with full color
vision; and each color's contrast against the theme's panel, `--raised`, at least 3 to 1, or, as the plan says of the
light green, under it with a warning, since the legend, the tooltip and the table carry every value in words, but never
under 2.5. The colors are the ones `ui/src/tokens.css` holds, the plan's table's, and none is a status color. In the
default run: it reads one file.
"""

import math
import re

from tests.ui.conftest import UI

TOKENS = UI / "src" / "tokens.css"
SERIES = ("s1", "s2", "s3")
PLAN = {"light": ("#2A78D6", "#EB6834", "#1BAF7A"), "dark": ("#3987E5", "#D95926", "#199E70")}
PANEL = {"light": "#F6F8FA", "dark": "#171D28"}
STATUS = ("go", "wait", "stop")

BAND = {"light": (0.43, 0.77), "dark": (0.48, 0.67)}     # OKLCH L
CHROMA_FLOOR = 0.10                                      # OKLCH C
CVD_TARGET = 8.0                                         # ΔE×100, protan and deutan, neighbours
TRITAN_FLOOR = 6.0                                       # ΔE×100, tritan, neighbours
NORMAL_FLOOR = 15.0                                      # ΔE×100, full color vision, neighbours
CONTRAST = 3.0                                           # against the panel; under it a warning
CONTRAST_FLOOR = 2.5                                     # never under this, warning or not

MACHADO = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}


def block(css: str, selector: str) -> dict[str, str]:
    start = css.index("{", css.index(selector)) + 1
    return {k: v.upper() for k, v in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})\b", css[start:css.index("}", start)])}


def themes() -> dict[str, dict[str, str]]:
    css = TOKENS.read_text(encoding="utf-8")
    light = block(css, ":root {")
    dark = {**light, **block(css, ':root[data-theme="dark"]')}
    system_dark = {**light, **block(css, ':root:not([data-theme="light"])')}
    assert system_dark == dark, "the system's dark theme and the picked one differ in tokens.css"
    return {"light": light, "dark": dark}


def linear(color: str) -> tuple[float, float, float]:
    def one(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (one(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return r, g, b


def oklab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = rgb
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def simulate(rgb: tuple[float, float, float], kind: str) -> tuple[float, float, float]:
    rows = MACHADO[kind]
    return tuple(min(1.0, max(0.0, sum(k * c for k, c in zip(row, rgb)))) for row in rows)  # type: ignore[return-value]


def delta(a: str, b: str, kind: str | None = None) -> float:
    la, lb = linear(a), linear(b)
    if kind:
        la, lb = simulate(la, kind), simulate(lb, kind)
    return 100 * math.dist(oklab(la), oklab(lb))


def lightness(color: str) -> float:
    return oklab(linear(color))[0]


def chroma(color: str) -> float:
    _, a, b = oklab(linear(color))
    return math.hypot(a, b)


def luminance(color: str) -> float:
    r, g, b = linear(color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def check(colors: tuple[str, ...], panel: str, theme: str) -> tuple[list[str], list[str]]:
    """The failures and the warnings of one theme's series colors against its panel."""
    fails, warns = [], []
    low, high = BAND[theme]
    for c in colors:
        if not low <= lightness(c) <= high:
            fails.append(f"{c}: lightness {lightness(c):.3f} outside {low} to {high}")
        if chroma(c) < CHROMA_FLOOR:
            fails.append(f"{c}: chroma {chroma(c):.3f} under {CHROMA_FLOOR}, it reads grey")
        ratio = contrast(c, panel)
        if ratio < CONTRAST_FLOOR:
            fails.append(f"{c}: {ratio:.2f} to 1 on {panel}, under {CONTRAST_FLOOR}")
        elif ratio < CONTRAST:
            warns.append(f"{c}: {ratio:.2f} to 1 on {panel}, under {CONTRAST}: the legend, tooltip and table carry it")
    for a, b in zip(colors, colors[1:]):
        for kind, least in (("protan", CVD_TARGET), ("deutan", CVD_TARGET), ("tritan", TRITAN_FLOOR), (None, NORMAL_FLOOR)):
            d = delta(a, b, kind)
            if d < least:
                fails.append(f"{a} and {b}: ΔE {d:.1f} under {kind or 'full color vision'}, under {least}")
    return fails, warns


def test_the_conversions_are_the_validators():
    assert round(lightness("#FFFFFF"), 3) == 1.0 and round(lightness("#000000"), 3) == 0.0
    assert chroma("#808080") < 0.001
    assert round(contrast("#000000", "#FFFFFF"), 2) == 21.0
    assert delta("#2A78D6", "#2A78D6", "deutan") == 0
    # red and green, far apart to full vision, close together to a deuteranope
    assert delta("#D03030", "#30A030") > 30 and delta("#D03030", "#30A030", "deutan") < delta("#D03030", "#30A030") / 2


def test_the_check_fails_a_bad_palette():
    fails, _ = check(("#D03030", "#C04040", "#A0A0A0"), PANEL["light"], "light")
    assert any("chroma" in f for f in fails) and any("ΔE" in f for f in fails)


def test_the_series_colors_are_the_plans_and_no_status_color():
    for theme, tokens in themes().items():
        assert tuple(tokens[s] for s in SERIES) == PLAN[theme], theme
        assert tokens["raised"] == PANEL[theme]
        assert not {tokens[s] for s in SERIES} & {tokens[s] for s in STATUS}, f"a series color is a status color in {theme}"


def test_the_palette_check_passes_in_both_themes():
    found, warned = [], {}
    for theme, tokens in themes().items():
        fails, warns = check(tuple(tokens[s] for s in SERIES), tokens["raised"], theme)
        found += [f"{theme}: {f}" for f in fails]
        warned[theme] = warns
    assert not found, "\n".join(found)
    # the plan's one warning: the light green a little under 3 to 1 on the panel
    assert [w.split(":")[0] for w in warned["light"]] == ["#1BAF7A"], warned["light"]
    assert warned["dark"] == [], warned["dark"]
