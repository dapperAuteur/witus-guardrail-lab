"""Table contrast in lab.css, checked as numbers in both color schemes.

BAM asked on 2026-12-07 for more contrast between rows and columns. These tests hold the result:

- the rules between cells reach 3:1 against every body cell (WCAG 2.2 success criterion 1.4.11,
  non-text contrast);
- a striped row, a banded column and the header row each differ from a plain cell by at least
  ROW_FLOOR (before the change they differed by 1.04 to 1.23, which read as no difference);
- the text colors used in table cells (body text and links) keep 4.5:1 (success criterion 1.4.3)
  on every background a cell can have, the row highlight included.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import guardrail_lab.web

CSS = Path(guardrail_lab.web.__file__).parent / "static" / "lab.css"
ROW_FLOOR = 1.24
RULE_FLOOR = 3.0
TEXT_FLOOR = 4.5

RGB = tuple[float, float, float]
Variables = dict[str, str]


def _block(css: str, start: int) -> str:
    opening = css.index("{", start)
    return css[opening + 1 : css.index("}", opening)]


def _variables(block: str) -> Variables:
    return {name: value.strip() for name, value in re.findall(r"--([\w-]+):\s*([^;]+);", block)}


def _dark_copies(css: str) -> tuple[Variables, Variables]:
    """The dark colors appear twice: from the system setting, and chosen with the page's switch."""
    media = css.index("@media (prefers-color-scheme: dark)")
    from_system = _variables(_block(css, css.index(':root:not([data-theme="light"])', media)))
    chosen = _variables(_block(css, css.index(':root[data-theme="dark"] {')))
    return from_system, chosen


def schemes() -> dict[str, Variables]:
    css = CSS.read_text(encoding="utf-8")
    light = _variables(_block(css, css.index(":root")))
    dark = {**light, **_dark_copies(css)[0]}
    return {"light": light, "dark": dark}


def _color(value: str) -> tuple[RGB, float]:
    if m := re.fullmatch(r"#([0-9a-fA-F]{6})", value):
        h = m.group(1)
        return (float(int(h[0:2], 16)), float(int(h[2:4], 16)), float(int(h[4:6], 16))), 1.0
    if m := re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)", value):
        r, g, b, a = m.groups()
        return (float(r), float(g), float(b)), float(a)
    raise ValueError(f"not a color this test reads: {value!r}")


def solid(v: Variables, name: str) -> RGB:
    rgb, alpha = _color(v[name])
    assert alpha == 1.0, f"--{name} should be opaque"
    return rgb


def over(v: Variables, layer: str, base: RGB) -> RGB:
    (r, g, b), a = _color(v[layer])
    return (a * r + (1 - a) * base[0], a * g + (1 - a) * base[1], a * b + (1 - a) * base[2])


def luminance(rgb: RGB) -> float:
    def channel(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else float(((c + 0.055) / 1.055) ** 2.4)

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: RGB, b: RGB) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def backgrounds(v: Variables) -> dict[str, RGB]:
    panel, band = solid(v, "panel"), solid(v, "band")
    return {
        "plain": panel,
        "striped": over(v, "stripe", panel),
        "band": band,
        "band, striped": over(v, "stripe", band),
        "header": solid(v, "head-bg"),
        "band header": solid(v, "band-head"),
        "restart row": solid(v, "note-bg"),
        "highlighted": over(v, "hover", panel),
        "band, highlighted": over(v, "hover", band),
        "header, highlighted": over(v, "hover", solid(v, "head-bg")),
        "band header, highlighted": over(v, "hover", solid(v, "band-head")),
    }


SCHEMES = schemes()
BODY = ("plain", "striped", "band", "band, striped")


@pytest.mark.parametrize("scheme", SCHEMES)
def test_rules_between_cells_reach_3_to_1(scheme: str) -> None:
    v = SCHEMES[scheme]
    grid = solid(v, "grid")
    bg = backgrounds(v)
    low = {k: round(contrast(grid, bg[k]), 2) for k in BODY if contrast(grid, bg[k]) < RULE_FLOOR}
    assert not low, f"{scheme}: rules between cells too faint on {low}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_column_rules_are_stronger_than_row_rules(scheme: str) -> None:
    v = SCHEMES[scheme]
    bg = backgrounds(v)
    for k in BODY:
        column, row = contrast(solid(v, "grid-col"), bg[k]), contrast(solid(v, "grid"), bg[k])
        assert column > row * 1.3, f"{scheme}: {k}: columns {column:.2f}, rows {row:.2f}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_lit_row_column_and_cell_stand_out(scheme: str) -> None:
    """The highlight differs from every resting background, and its edges (the crossing cell's outline
    too) reach 3:1 on all of them."""
    v = SCHEMES[scheme]
    bg = backgrounds(v)
    lit = ("highlighted", "band, highlighted", "header, highlighted", "band header, highlighted")
    edge = solid(v, "hl-edge")
    faint = {k: round(contrast(edge, bg[k]), 2) for k in (*BODY, *lit) if contrast(edge, bg[k]) < RULE_FLOOR}
    assert not faint, f"{scheme}: highlight edges too faint on {faint}"
    pairs = {
        "lit plain cell": (bg["highlighted"], bg["plain"]),
        "lit band cell": (bg["band, highlighted"], bg["band"]),
    }
    weak = {k: round(contrast(a, b), 3) for k, (a, b) in pairs.items() if contrast(a, b) < 1.15}
    assert not weak, f"{scheme}: highlight too weak: {weak}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_rows_bands_and_header_stand_apart(scheme: str) -> None:
    bg = backgrounds(SCHEMES[scheme])
    pairs = {
        "striped row against a plain row": (bg["striped"], bg["plain"]),
        "striped row inside the band": (bg["band, striped"], bg["band"]),
        "band against a plain column": (bg["band"], bg["plain"]),
        "header against the body": (bg["header"], bg["plain"]),
    }
    weak = {k: round(contrast(a, b), 3) for k, (a, b) in pairs.items() if contrast(a, b) < ROW_FLOOR}
    assert not weak, f"{scheme}: too little difference: {weak}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_cell_text_keeps_4_5_to_1(scheme: str) -> None:
    v = SCHEMES[scheme]
    inks = {"text": solid(v, "text"), "link": solid(v, "accent")}
    low = {
        f"{ink} on {name}": round(contrast(color, bg), 2)
        for ink, color in inks.items()
        for name, bg in backgrounds(v).items()
        # Header cells hold text, never links.
        if not (ink == "link" and "header" in name) and contrast(color, bg) < TEXT_FLOOR
    }
    assert not low, f"{scheme}: {low}"


def test_tables_use_the_table_colors() -> None:
    css = CSS.read_text(encoding="utf-8")
    for rule in (
        r"th, td \{[^}]*border: 1px solid var\(--grid\)",
        r":is\(th, td\) \+ :is\(th, td\) \{ border-left: 2px solid var\(--grid-col\); \}",
        r"table\.striped \.col-hot \{ box-shadow",
        r"table\.striped \.cross \{ outline: 3px solid var\(--hl-edge\)",
        r"thead th \{ background: var\(--head-bg\); \}",
        r"thead tr:last-child > \* \{ border-bottom: 3px solid var\(--text\); \}",
        r"tr:nth-child\(even\) > \* \{ background-image: linear-gradient\(var\(--stripe\)",
        r"tr:is\(:hover, :focus-within\) > \*,\ntable\.striped \.col-hot \{ "
        r"background-image: linear-gradient\(var\(--hover\)",
        r"thead th\.band \{ background-color: var\(--band-head\); \}",
    ):
        assert re.search(rule, css), f"lab.css no longer has: {rule}"


def test_both_dark_copies_match() -> None:
    from_system, chosen = _dark_copies(CSS.read_text(encoding="utf-8"))
    assert from_system == chosen
    assert len(chosen) > 20
