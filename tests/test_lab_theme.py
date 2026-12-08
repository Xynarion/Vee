"""The Lab look: one stylesheet, one script, readable by measurement.

lab/static/ holds index.html, lab.css (every colour and every shared component, then the shell and
each app under its own banner) and lab.js (the theme helpers, the shell and each app). These tests keep
the look a sci-fi command center that is still easy to read: contrast is computed from the real tokens,
small text has a floor, only the token block carries colours, and nothing is laid over the text.
"""

from __future__ import annotations

import re
from itertools import product

import pytest
from fastapi.testclient import TestClient

from lab.app import STATIC, create_app

LAB_CSS = STATIC / "lab.css"
LAB_JS = STATIC / "lab.js"

SURFACES = ["bg", "panel", "panel-2", "field"]
TEXT_COLOURS = ["text", "muted", "cyan", "blue", "violet", "green", "red", "amber"]
MIN_TEXT_CONTRAST = 7.0          # WCAG AAA for normal text
MIN_EDGE_CONTRAST = 3.0          # WCAG for the border of an input
MIN_FONT_PX = 11.5               # the smallest text anywhere
APP_SECTIONS = ["TRACER", "CALIBRATION BAY", "ACCESS BAY"]


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def read_root_block(css: str) -> str:
    root = re.search(r":root\s*\{(.*?)\n\}", css, re.S)
    assert root, "lab.css needs a :root block of tokens"
    return root.group(1)


def read_tokens() -> dict[str, str]:
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", read_root_block(LAB_CSS.read_text())))


def read_without_tokens() -> str:
    """The stylesheet with its comments and its one :root block taken out."""
    css = strip_comments(LAB_CSS.read_text())
    return css.replace(re.search(r":root\s*\{.*?\n\}", css, re.S).group(0), "", 1)


def read_section(css: str, title: str) -> str:
    """The part of a merged file that sits under the banner `title`."""
    banners = list(re.finditer(r"/\* =+\n\s+([A-Z][A-Z ]+)\n", css))
    for i, banner in enumerate(banners):
        if banner.group(1).strip() == title:
            end = banners[i + 1].start() if i + 1 < len(banners) else len(css)
            return css[banner.end():end]
    raise AssertionError(f"no section {title!r}")


def convert_to_luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def compute_contrast(first: str, second: str) -> float:
    high, low = sorted([convert_to_luminance(first), convert_to_luminance(second)], reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_static_folder_holds_the_page_one_stylesheet_one_script_and_the_fonts() -> None:
    assert sorted(p.name for p in STATIC.iterdir()) == ["fonts", "index.html", "lab.css", "lab.js"]
    fonts = sorted(p.name for p in (STATIC / "fonts").iterdir())
    assert "JetBrainsMono-Regular.woff2" in fonts and "IBMPlexSans-Regular.woff2" in fonts
    assert "OFL-JetBrainsMono.txt" in fonts and "OFL-IBMPlexSans.txt" in fonts
    css = LAB_CSS.read_text()
    assert '@font-face' in css and 'url("/static/fonts/JetBrainsMono-Regular.woff2")' in css
    assert 'url("/static/fonts/IBMPlexSans-Regular.woff2")' in css
    assert "--mono:" in css and "JetBrains Mono" in css and "IBM Plex Sans" in css


def test_the_page_loads_one_stylesheet_and_one_script_and_nothing_from_outside() -> None:
    page = (STATIC / "index.html").read_text()
    assert re.findall(r'<link[^>]+rel="stylesheet"[^>]*href="([^"]+)"', page) == ["/static/lab.css"]
    assert re.findall(r'<script[^>]+src="([^"]+)"', page) == ["/static/lab.js"]
    for path in (STATIC / "index.html", LAB_CSS, LAB_JS):
        assert not re.search(r"https?://", path.read_text()), f"{path.name} reaches outside the Lab"


def test_the_stylesheet_has_one_token_block_and_a_section_for_each_part() -> None:
    css = LAB_CSS.read_text()
    assert len(re.findall(r":root\s*\{", strip_comments(css))) == 1
    for title in ["THEME", "SHELL", *APP_SECTIONS]:
        read_section(css, title)


def test_the_theme_defines_every_token_the_look_needs() -> None:
    tokens = read_tokens()
    for name in [*SURFACES, *TEXT_COLOURS, "line", "edge", "on-signal"]:
        assert name in tokens, f"lab.css is missing --{name}"


@pytest.mark.parametrize("colour,surface", list(product(TEXT_COLOURS, SURFACES)))
def test_every_text_colour_is_easy_to_read_on_every_surface(colour: str, surface: str) -> None:
    tokens = read_tokens()
    ratio = compute_contrast(tokens[colour], tokens[surface])
    assert ratio >= MIN_TEXT_CONTRAST, f"--{colour} on --{surface} is only {ratio:.2f}:1"


def test_text_on_a_filled_cyan_plate_is_easy_to_read() -> None:
    tokens = read_tokens()
    assert compute_contrast(tokens["on-signal"], tokens["cyan"]) >= MIN_TEXT_CONTRAST


def test_the_border_of_an_input_can_be_seen() -> None:
    tokens = read_tokens()
    assert compute_contrast(tokens["edge"], tokens["field"]) >= MIN_EDGE_CONTRAST


def test_the_main_text_is_bright_but_not_glaring() -> None:
    tokens = read_tokens()
    assert compute_contrast(tokens["text"], tokens["panel"]) <= 13.0, "body text is harsher than it needs to be"
    assert tokens["bg"].lower() not in {"#000000"}, "the background is pure black"


def test_the_glass_tokens_stay_readable_over_the_worst_backdrop() -> None:
    root = read_root_block(LAB_CSS.read_text())
    for name in ("glass-fill", "glass-fill-hover", "glass-edge", "glass-shine", "glass-blur", "glass-shadow", "glass-radius"):
        assert f"--{name}:" in root, f"lab.css is missing --{name}"
    tokens = read_tokens()
    # Glass is a wash of panel-2; text must stay readable on that solid plate and on the darkest field.
    assert compute_contrast(tokens["text"], tokens["panel-2"]) >= MIN_TEXT_CONTRAST
    assert compute_contrast(tokens["text"], tokens["field"]) >= MIN_TEXT_CONTRAST
    css = LAB_CSS.read_text()
    assert "backdrop-filter" in css and "prefers-reduced-transparency" in css and "forced-colors" in css


def test_no_text_is_smaller_than_the_floor() -> None:
    for size in re.findall(r"font-size:\s*([\d.]+)px", strip_comments(LAB_CSS.read_text())):
        assert float(size) >= MIN_FONT_PX, f"lab.css sets text at {size}px"
    label = re.search(r"--fs-label:\s*([\d.]+)px", LAB_CSS.read_text())
    assert label and float(label.group(1)) >= MIN_FONT_PX


def test_only_the_token_block_carries_colours() -> None:
    css = read_without_tokens()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), "a hex colour sits outside the token block"
    for value in re.findall(r"rgba?\([^)]*\)", css):
        assert re.fullmatch(r"rgba?\(\s*0\s*,\s*0\s*,\s*0\s*(,[^)]*)?\)", value), f"{value} sits outside the token block"


def test_the_script_reads_colours_from_the_theme_and_never_hard_codes_them() -> None:
    js = LAB_JS.read_text()
    assert not re.search(r"#[0-9a-fA-F]{6}\b", js), "lab.js hard-codes a colour"
    assert not re.search(r"\brgba?\(", js), "lab.js hard-codes a colour"


def test_nothing_is_laid_over_the_text() -> None:
    css = strip_comments(LAB_CSS.read_text())
    assert "mix-blend-mode" not in css, "a layer is blended over the content"
    assert not re.search(r"repeating-linear-gradient\(\s*0deg", css), "horizontal scan-lines are drawn"


def test_the_spine_motion_is_switched_off_for_people_who_ask_for_less_motion() -> None:
    section = read_section(LAB_CSS.read_text(), "TRACER")
    animated = set(re.findall(r"animation:\s*(spine-[\w-]+)", section))
    assert animated == {"spine-pulse", "spine-arrow"}
    reduced = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n\}", section, re.S)
    assert reduced, "the tracer needs a reduced-motion rule"
    assert ".spine-track .pulse" in reduced.group(1) and ".link::after" in reduced.group(1)
    assert reduced.group(1).count("animation: none") >= 2


def test_apps_do_not_define_their_own_chips() -> None:
    css = LAB_CSS.read_text()
    for title in APP_SECTIONS:
        section = read_section(css, title)
        assert not re.search(r"\.chip\b", section), f"{title} restyles the shared chip"
        assert not re.search(r"\.role-chip\b", section), f"{title} restyles the shared role chip"


def test_the_look_files_are_rechecked_every_time_so_an_edit_is_never_stale() -> None:
    client = TestClient(create_app())
    for path in ["/static/lab.css", "/static/lab.js"]:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-cache", path
