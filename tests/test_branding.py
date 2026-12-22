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
