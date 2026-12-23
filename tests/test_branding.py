"""Brand colors must meet WCAG AA contrast wherever the app puts text on them,
and calendar colors must stay easy to tell apart, including with color blindness."""
from __future__ import annotations

import itertools
import math

import pytest

from roundup import config as C


def _linear(hex_color: str) -> list[float]:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]


def _lum(hex_color: str) -> float:
    r, g, b = _linear(hex_color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# Red-blind (protan) and green-blind (deutan) vision, Machado, Oliveira & Fernandes (2009), full severity.
_CVD = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
}


def _oklab(rgb: list[float]) -> tuple[float, float, float]:
    r, g, b = rgb
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def difference(a: str, b: str, vision: str | None = None) -> float:
    """How different two colors look (OKLab distance x100), optionally as seen with color blindness."""
    def seen(h: str) -> tuple[float, float, float]:
        rgb = _linear(h)
        if vision:
            rgb = [min(1.0, max(0.0, sum(m * c for m, c in zip(row, rgb)))) for row in _CVD[vision]]
        return _oklab(rgb)
    return 100 * math.dist(seen(a), seen(b))


def test_department_colors_meet_aa():
    for name, d in C.DEPARTMENTS.items():
        assert contrast(d["bg"], d["text"]) >= 4.5, (name, round(contrast(d["bg"], d["text"]), 2))


def test_core_text_pairs_meet_aa():
    assert contrast(C.NAVY, C.WHITE) >= 4.5
    assert contrast(C.INK, C.WHITE) >= 4.5
    assert contrast(C.GREY, C.WHITE) >= 4.5
    assert contrast(C.NAVY, C.NAVY_TINT_10) >= 4.5


def test_top_bar_logo_and_icon_are_in_the_repo():
    # The navy top bar shows the white logo in every mode; the icon is the browser tab's.
    for rel in (C.LOGO_ON_DARK_PATH, C.ICON_PATH):
        assert (C.ROOT / rel).read_bytes().startswith(bytes([0x89]) + b"PNG"), rel


def test_roundup_mark_has_one_source_and_a_tab_icon():
    # The top bar's mark is read from the SVG file (one copy), shown as decoration beside the word,
    # and the browser tab uses the same mark drawn at 192 pixels.
    import re

    from PIL import Image

    from roundup import brand
    assert brand.MARK_FILE.name == "roundup-mark.svg"
    assert brand.MARK_SVG.startswith('<svg class="rb-mark"') and 'aria-hidden="true"' in brand.MARK_SVG
    assert "<title>" not in brand.MARK_SVG and "<!--" not in brand.MARK_SVG
    assert brand.MARK_SVG.count("<svg") == 1
    # In the bar the drawing sits straight on the navy, with no tile or border (as NAC's own logo does), and its
    # roping arm turns light so it shows there. The file keeps the tile for the browser tab's icon.
    assert "rb-tile" not in brand.MARK_SVG and "rb-ground" not in brand.MARK_SVG and "rbMarkBg" not in brand.MARK_SVG
    assert f'class="rb-arm" d="M41.4 34.4L35.6 19" fill="none" stroke="{brand.BAR_ARM}"' in brand.MARK_SVG
    # The owner (Dec 21, 2026) couldn't tell the raised hand from the tail, so the rider swings a lasso: every part
    # of it (the arm, the loop, the rope into the fist and its knot) is light on the bar's navy, never navy.
    lasso = re.findall(r'<\w+ class="rb-(?:arm|rope)"[^>]*>', brand.MARK_SVG)
    assert len(lasso) == 4 and sum('class="rb-rope"' in part for part in lasso) == 3
    assert all("#003C69" not in part and (brand.BAR_ARM in part or "#FFFFFF" in part) for part in lasso), lasso
    x, y, w, h = brand.ART_BOX
    assert f'viewBox="{x} {y} {w} {h}"' in brand.MARK_SVG
    assert 'class="rb-tile"' in brand.MARK_FILE.read_text(encoding="utf-8")
    assert C.ICON_PATH == "assets/roundup-icon.png"
    icon = Image.open(C.ROOT / C.ICON_PATH).convert("RGBA")
    # The whole tile, edge to edge, with nothing drawn in the corners outside its rounded edge.
    assert icon.size == (192, 192)
    assert all(icon.getpixel(p)[3] == 0 for p in ((0, 0), (191, 0), (0, 191), (191, 191)))
    assert all(icon.getpixel(p)[3] == 255 for p in ((96, 0), (0, 96), (96, 191), (191, 96), (96, 96)))


def test_the_bar_shows_the_date_time_and_park_city_weather_after_the_logos():
    # The owner asked (Dec 21, 2026) for a live date, clock and Park City weather to the right of both logos.
    import json

    from roundup import brand, icons
    bar = brand.bar_html("NAC logo")
    assert bar.index('class="rb-lockup"') < bar.index('class="rb-now"') and bar.endswith(brand.now_html())
    now = brand.now_html()
    assert 'class="rb-time"' in now and 'class="rb-date"' in now and 'class="rb-place">Park City<' in now
    # The weather waits hidden until a reading arrives, and its link opens the forecast in a new tab.
    assert f'<a class="rb-wx" href="{brand.WEATHER_PAGE}" target="_blank" rel="noopener noreferrer" hidden>' in now
    script = brand.bar_script("NAC logo")
    # Utah's clock wherever the screen is, and the National Weather Service's forecast (no key), asked by the
    # browser itself and kept in its own storage, so Roundup's server still reads only files.
    assert brand.TIME_ZONE == "America/Denver" and f"var tz = {json.dumps(brand.TIME_ZONE)}" in script
    assert brand.WEATHER_URL.startswith("https://api.weather.gov/gridpoints/") and json.dumps(brand.WEATHER_URL) in script
    assert "localStorage" in script and "rbNow();" in script and "__" not in script.replace("__rbWx", "")
    # Every icon the weather can pick is one of Roundup's icons, which the font draws (tests/test_icons.py).
    picks = {icon for _, icon in brand.WEATHER_WORDS} | {"wx-temp"}
    assert picks <= set(icons.ICONS) and {p + "-night" for p in ("wx-clear", "wx-partly")} <= set(icons.ICONS)
    # Storms, snow and rain win over clouds, and "partly" over "cloud".
    words = [w for w, _ in brand.WEATHER_WORDS]
    assert words.index("snow") < words.index("shower") < words.index("cloud") and words.index("partly") < words.index("cloud")


def test_page_scripts_survive_st_html_cleaning():
    # st.html cleans its body with DOMPurify, which deletes a whole <script> whose text looks like
    # markup ("<" then a letter, "/" or "!"). The script then never runs: no menu button, no skip link.
    import re

    from roundup import access, ui
    from roundup.views import tv
    theme = ui._theme_marker()
    assert "rbBar()" in theme and "/*RB_BAR*/" not in theme
    for html in (theme, access.cookie_script(access.Settings()), f"<script>{tv._SCRIPT}</script>"):
        bodies = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
        assert bodies
        for body in bodies:
            assert not re.search(r"<[/\w!]", body), re.search(r".{0,40}<[/\w!].{0,40}", body).group(0)


def test_top_bar_menu_words_meet_aa_when_hovered():
    # White words on navy, and on navy under the 14% white hover wash (ui.inject_css).
    r, g, b = (int(C.NAVY.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    hovered = "#" + "".join(f"{round(c + 0.14 * (255 - c)):02X}" for c in (r, g, b))
    assert contrast(C.WHITE, C.NAVY) >= 7
    assert contrast(C.WHITE, hovered) >= 4.5


def test_orange_never_used_for_small_text_on_white():
    # Moab Orange is an accent (borders, icons, stripes); white text on it is below AA.
    assert contrast(C.ORANGE, C.WHITE) < 4.5
    assert all(d["bg"].upper() != C.ORANGE.upper() for d in C.DEPARTMENTS.values())


def test_every_status_has_a_symbol_not_only_a_color():
    for key, s in C.STATUSES.items():
        assert s["icon"] and s["label"] and s["border"], key


def test_calendar_colors_meet_aa_in_light_and_dark():
    from roundup import calendars
    for key in C.CALENDARS:
        light, dark = calendars.swatch(key, False), calendars.swatch(key, True)
        # The stripe and checkbox are UI parts (3:1); event text sits on the tint (4.5:1).
        assert contrast(light["bar"], C.WHITE) >= 3, key
        assert contrast(light["text"], light["fill"]) >= 4.5, key
        assert contrast(dark["bar"], calendars.DARK_BG) >= 3, key
        assert contrast(dark["text"], dark["fill"]) >= 4.5, key


def test_calendars_share_a_few_color_families():
    # People can tell about six or seven colors apart at a glance, so related calendars share one.
    assert len(C.CALENDAR_FAMILIES) <= 7
    used = {cal["family"] for cal in C.CALENDARS.values()}
    assert used == set(C.CALENDAR_FAMILIES)  # every calendar has a family, and no family is unused
    for fam in C.CALENDAR_FAMILIES.values():
        assert fam["label"] and fam["light"].startswith("#") and fam["dark"].startswith("#")


def test_color_families_stay_apart_and_clear_of_alert_orange():
    # Any two calendars can sit side by side, so every pair of families is checked:
    # 15 apart for full color vision, 8 apart for red- or green-blind vision.
    # "other" is the neutral grey for anything no rule places.
    colored = [f for f in C.CALENDAR_FAMILIES if f != "other"]
    for mode in ("light", "dark"):
        for fa, fb in itertools.combinations(colored, 2):
            a, b = C.CALENDAR_FAMILIES[fa][mode], C.CALENDAR_FAMILIES[fb][mode]
            assert difference(a, b) >= 15, (mode, fa, fb, round(difference(a, b), 1))
            for vision in _CVD:
                assert difference(a, b, vision) >= 8, (mode, vision, fa, fb, round(difference(a, b, vision), 1))
        # Moab Orange means "needs attention", so no calendar may look like it.
        for f in C.CALENDAR_FAMILIES:
            c = C.CALENDAR_FAMILIES[f][mode]
            assert difference(c, C.ORANGE) >= 15, (mode, f, round(difference(c, C.ORANGE), 1))


def test_dark_palette_text_meets_aa():
    from roundup import ui
    for bg in ("card", "surface"):
        for fg in ("ink", "heading", "muted", "link"):
            assert contrast(ui.DARK[fg], ui.DARK[bg]) >= 4.5, (fg, bg)
            assert contrast(ui.LIGHT[fg], ui.LIGHT[bg]) >= 4.5, (fg, bg)


# The Calendar's chips and the line under each day's name, in every theme: (dark, high contrast).
THEMES = {"light": (False, False), "dark": (True, False), "light_hc": (False, True), "dark_hc": (True, True)}
PAGE_BACKGROUND = {False: "#FFFFFF", True: "#0E1117"}  # .streamlit/config.toml


def _palette(dark: bool, high_contrast: bool) -> dict[str, str]:
    from roundup import ui
    if high_contrast:
        return ui.DARK_HC if dark else ui.LIGHT_HC
    return ui.DARK if dark else ui.LIGHT


@pytest.mark.parametrize("name", THEMES)
def test_calendar_chips_read_in_every_theme(name):
    from roundup.views import calendar_view as cv
    dark, hc = THEMES[name]
    p = _palette(dark, hc)
    for kind in cv.CHIPS:
        c = cv.chip_colors(kind, dark, hc, p["card"], p["ink"])
        need = 7 if hc and kind != "cancelled" else 4.5
        assert contrast(c["text"], c["fill"]) >= need, (name, kind, round(contrast(c["text"], c["fill"]), 2))
        # The chip's edge shows on the page, so the quiet chips (ready, unknown) are still seen as chips.
        for bg in (PAGE_BACKGROUND[dark], p["card"]):
            assert contrast(c["border"], bg) >= 3, (name, kind, bg, round(contrast(c["border"], bg), 2))


@pytest.mark.parametrize("name", THEMES)
def test_the_changed_in_roundup_mark_reads_in_every_theme_and_is_never_orange(name):
    """"✎ Changed in Roundup" is news, not a problem: the heading's navy (on a red, orange or cancelled card the
    card's own text color, which has its contrast there), and its chip navy too; never Moab Orange, which means
    "needs people"."""
    from roundup import theme
    from roundup.views import calendar_view as cv
    dark, hc = THEMES[name]
    p = _palette(dark, hc)
    need = 7 if hc else 4.5
    css = cv._changed_css(p)
    assert f"color: {p['heading']}" in css and "color: inherit" in css
    assert contrast(p["heading"], p["card"]) >= need, (name, round(contrast(p["heading"], p["card"]), 2))
    c = theme.changed_colors(dark, hc)
    assert contrast(c["text"], c["fill"]) >= need, (name, round(contrast(c["text"], c["fill"]), 2))
    for bg in (PAGE_BACKGROUND[dark], p["card"]):
        assert contrast(c["border"], bg) >= 3, (name, bg, round(contrast(c["border"], bg), 2))
    for color in (p["heading"], c["text"], c["fill"], c["border"]):
        assert difference(color, C.ORANGE) >= 15, (name, color, round(difference(color, C.ORANGE), 1))
    assert C.ORANGE.lower() not in css.lower()
    assert cv.CHANGED in cv.CHIPS  # so test_calendar_chips_read_in_every_theme checks its chip as well


@pytest.mark.parametrize("name", THEMES)
def test_calendar_day_lines_read_in_every_theme(name):
    from roundup.views import calendar_view as cv
    dark, hc = THEMES[name]
    p = _palette(dark, hc)
    # The bar beside a day's line is a mark people need to see (3:1 against the header's card color) ...
    for level in ("red", "orange", "conflict", "ok"):
        bar = cv.day_bar(level, dark, hc, p["card"])
        assert contrast(bar, p["card"]) >= 3, (name, level, bar, round(contrast(bar, p["card"]), 2))
    # ... and red stays red where it can: the filled card's own red, unless that is too dark to see.
    if name != "dark_hc":
        from roundup import theme
        assert cv.day_bar("red", dark, hc, p["card"]) == theme.STATUS_COLORS[name]["no_instructor"]["fill"]
    # Its words: ink on a day with a problem, the quieter muted color on a ready day.
    need = 7 if hc else 4.5
    for word in ("ink", "muted"):
        assert contrast(p[word], p["card"]) >= need, (name, word)
    from datetime import date
    css = cv._day_lines_css({date(2026, 12, 15): cv.DayLine(lessons=2, red=1)}, p, dark, hc)
    assert f"color: {p['ink']}; font-weight: 700;" in css and f"color: {p['muted']}; }}" in css


# ---------------------------------------------------------------------------
# Orange means "needs people" only (improvement plan W4-E): a conflict has its own look (theme.CONFLICT), and today,
# the page you're on and something due are marked in navy (--rb-heading). NAC's logo stays on a phone.
# ---------------------------------------------------------------------------
# Every rule of the page's CSS that draws in orange, and what it marks: each needs someone or something.
ORANGE_MARKS = {
    ".rb-st-needs": "the Needs volunteers status, wherever it shows",
    ".rb-cell.rb-st-needs": "a board's booking whose status is Needs volunteers",
    '[class*="st-key-evb-"][class*="-so-"] button, [class*="st-key-evb-"][class*="-sok-"] button':
        "a schedule's booking whose status is Needs volunteers",
    ".rb-fixbox.rb-fixbox-needs": "Details' What needs fixing, for a booking that needs volunteers",
    '[class*="st-key-rb_strip_o_"] button': "the Needs attention strip's count of bookings that need people",
    ".rb-cell.rb-needs": "a Time blocks cell that needs someone or something",
    ".rb-cell.rb-unstaffed": "a board's booking short of people, or of a horse",
    ".rb-cell.rb-needs:not(.rb-st-no_instructor), .rb-cell.rb-unstaffed:not(.rb-st-no_instructor)":
        "the same two with high contrast",
    ".rb-attn.rb-attn-needs": "a line about volunteers or a horse still needed",
    ".rb-stat.rb-stat-alert": "a count of people or spots short",
    ".rb-shortlist li": "a ski shift short of volunteers",
    ".rb-cov-none": "a part of a day nobody is free for",
}
# The brand's thin rule under the top bar, as on NAC's website: the one orange that isn't a mark.
BRAND_RULE = ('header[data-testid="stHeader"]', "border-bottom")
# The same rule while a page loads: the barn cat draws it out behind it from the window's left edge (the bar's own
# rule goes navy meanwhile, ui._frame_css). Still the brand's line, never a mark; this one rule only.
BRAND_TRAIL = ('html:not(:has(.rb-calm)):has([data-testid="stStatusWidgetRunningIcon"]) header[data-testid="stHeader"]'
               "::before", "background")


def _orange(value: str) -> bool:
    """Orange in a CSS value: Moab Orange's variable, a "needs" status color's, or any orange of its own."""
    import colorsys
    import re
    if re.search(r"var\(--(?:rb-accent|st-needs-[a-z]+)\)", value):
        return True
    for hex_color in re.findall(r"#[0-9A-Fa-f]{6}\b", value):
        h, light, sat = colorsys.rgb_to_hls(*(int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        if 10 <= h * 360 <= 50 and sat >= .35 and .1 <= light <= .95:
            return True
    return False


@pytest.mark.parametrize("setting", [{}, {"contrast": True}], ids=["default", "high contrast"])
def test_orange_marks_only_what_needs_people(monkeypatch, setting):
    from .test_polish_shared_look import _rules, _sent
    css = _sent(monkeypatch, **setting)
    drawn = set()
    for selector, body, _ in _rules(css):
        for declaration in body.split(";"):
            prop, _, value = declaration.partition(":")
            if not prop.strip().startswith("--") and _orange(value):  # a color's name is no use of it
                drawn.add((selector, prop.strip()))
    assert BRAND_RULE in drawn and BRAND_TRAIL in drawn
    others = sorted((s, p) for s, p in drawn if s not in ORANGE_MARKS and (s, p) not in (BRAND_RULE, BRAND_TRAIL))
    assert others == [], "orange means needs people only: a conflict, today or the page you're on is marked otherwise"
    # Each of those still draws in orange (nothing left on the list that no rule uses).
    assert {s for s, _ in drawn} >= set(ORANGE_MARKS)


def test_a_conflict_today_and_something_due_are_never_orange(monkeypatch):
    from .test_polish_shared_look import _one, _sent
    css = _sent(monkeypatch)
    # A conflict: its own color (theme.CONFLICT), in a dashed line where it is a box, as on Home's tiles.
    for selector in (".rb-alert", ".rb-attn", ".rb-cell.rb-sync.rb-sync-alert"):
        assert "var(--st-conflict-border)" in _one(css, selector, exact=True), selector
    assert "2px dashed var(--st-conflict-border)" in _one(css, ".rb-kpi-alert", exact=True)
    clash = _one(css, ".rb-cell.rb-clash", exact=True)
    assert "var(--st-conflict-border)" in clash and "dashed" in clash
    # Today, the page you're on, what's due and the page's own notes: navy (light blue in dark mode) ...
    for selector in (".rb-agenda-day.rb-is-today", ".rb-dayhead.rb-is-today", ".rb-board tr.rb-is-today .rb-name",
                     '[class*="st-key-rb_todo_u0"]', ".rb-strip", ".st-key-rb_strip", ".st-key-rb_bluf",
                     ".rb-card-alert"):
        assert "var(--rb-heading)" in _one(css, selector, exact=True), selector
    # ... and a warning banner's edge, or the chip of someone who can't make it, the words' own color.
    for selector in (".rb-banner-warn", ".rb-chip-declined, .rb-chip-missing"):
        assert "var(--rb-ink)" in _one(css, selector, exact=True), selector
    # A count to check that isn't people short (two copies that differ) has a check's dashed edge.
    assert "dashed var(--rb-muted)" in _one(css, ".rb-stat.rb-stat-check", exact=True)


def test_of_homes_tile_tones_only_needs_people_is_orange():
    """Home's tiles take their tone from ui.TILE_TONES: orange is "o", what needs people, and nothing else; what waits
    for your yes (approvals) has its own navy tone, "a"."""
    from roundup import ui
    assert [t for t, (box, text) in ui.TILE_TONES.items() if _orange(box) or _orange(text)] == ["o"]
    assert "var(--rb-heading)" in ui.TILE_TONES["a"][0] and "dashed var(--st-conflict-border)" in ui.TILE_TONES["k"][0]
    css = ui.tile_tones_css(["o", "a", "k"], contrast=True)
    assert ".st-key-rb_kpi_1 button { border:2px solid var(--rb-heading) !important; }" in css


def test_orange_in_the_code_is_only_the_palettes_accent_and_the_bars_rule():
    """Moab Orange by name (C.ORANGE) in ui.py: the palettes' "accent" (--rb-accent, what needs people) and the top
    bar's thin rule (with the barn cat's trail, the same rule drawn out), nowhere else: the timeline's now line is
    navy (light blue in dark mode)."""
    import ast
    tree = ast.parse((C.ROOT / "roundup" / "ui.py").read_text(encoding="utf-8"))
    where = set()
    for top in tree.body:
        name = getattr(top, "name", "") or ",".join(t.id for t in getattr(top, "targets", ()) if isinstance(t, ast.Name))
        for node in ast.walk(top):
            if isinstance(node, ast.Attribute) and node.attr == "ORANGE" and getattr(node.value, "id", "") == "C":
                where.add(name)
    assert where == {"LIGHT", "DARK", "LIGHT_HC", "_frame_css"}
    from roundup import ui
    assert {ui.LIGHT["accent"], ui.DARK["accent"], ui.LIGHT_HC["accent"]} == {C.ORANGE}
    assert _orange(ui.DARK_HC["accent"]) and ui.DARK_HC["heading"] != ui.DARK_HC["accent"]


def test_nacs_logo_stays_on_a_380_pixel_screen(monkeypatch):
    """The owner's ask (W4-E): NAC's logo is never left out of the top bar. A narrow phone makes both logos and the
    word smaller in two steps (ui.LOCKUP_NARROW), html:root so they win over the frame's own phone size."""
    from roundup import brand, ui

    from .test_polish_shared_look import _rules, _sent
    for setting in ({}, {"text": "xlarge"}, {"contrast": True}):
        css = _sent(monkeypatch, **setting)
        for selector, body, at in _rules(css):
            if any(part in selector for part in (".rb-nac", ".rb-rule", ".rb-lockup", "#rb-brand")):
                assert "display:none" not in body.replace(" ", ""), (selector, at)
                assert "visibility:hidden" not in body.replace(" ", ""), (selector, at)
    css = _sent(monkeypatch)
    steps = sorted(ui.LOCKUP_NARROW, reverse=True)
    assert steps[0][0] >= 380 and steps[-1][0] < 360  # 380px phones get the first step, 320px ones the second
    for width, logo, mark in steps:
        at = f"@media (max-width: {width}px)"
        assert f"--rb-logo: {logo}px" in " ".join(b for s, b, a in _rules(css) if s == "html:root" and a == at)
        assert f"height: {mark}px" in " ".join(b for s, b, a in _rules(css) if s == ".rb-lockup .rb-mark" and a == at)
        assert f"width: {mark * brand.ART_RATIO:.1f}px" in " ".join(
            b for s, b, a in _rules(css) if s == ".rb-lockup .rb-mark" and a == at)
    # Smaller at each step, and never smaller than a logo that can still be read (28px tall, about 80px wide).
    assert [s[1] for s in steps] == sorted((s[1] for s in steps), reverse=True) and steps[-1][1] >= 28
    # The frame's own phone size is :root (less specific), so a narrow step wins wherever its block lands.
    assert any(s == ":root" and "--rb-logo: 40px" in b for s, b, _ in _rules(css))
    assert not any(s == "html:root" and "--rb-logo" in b and "max-width" not in a for s, b, a in _rules(css))
