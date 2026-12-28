"""Accessibility and display settings (roundup/access.py): saving them, reading them back, the
phone and list choices, the CSS each one adds, and the high-contrast colors."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from roundup import access, calendars
from roundup import config as C
from roundup.access import Settings

from .test_branding import contrast

PHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
ANDROID_PHONE_UA = "Mozilla/5.0 (Linux; Android 14; Example Phone) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"
ANDROID_TABLET_UA = "Mozilla/5.0 (Linux; Android 14; Example Tab) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
IPAD_UA = "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


def test_settings_survive_the_cookie():
    s = Settings(text="xlarge", contrast=True, readable=True, targets=True, motion=True, show="lists",
                 layout="phone", calendar="compact")
    assert access.parse(access.dump(s)) == s
    assert access.parse(access.dump(Settings())) == Settings()


def test_cookie_text_is_safe_to_store():
    # Cookie values may not hold spaces, commas, semicolons or quotes.
    raw = access.dump(Settings(text="large", show="charts", layout="computer"))
    assert re.fullmatch(r"[a-z0-9.\-]+", raw), raw


@pytest.mark.parametrize("raw", [None, "", "garbage", "t-huge.c-yes.s-maybe", "x-1.y-2", "t-.c-", "c-1;evil=1"])
def test_unreadable_cookie_falls_back_to_defaults(raw):
    s = access.parse(raw)
    assert s.text in access.TEXT_SIZES and s.show in access.SHOW_AS and s.layout in access.LAYOUTS
    assert isinstance(s.contrast, bool)


def test_partial_cookie_keeps_what_it_can():
    s = access.parse("t-large.c-1.s-bogus")
    assert s == Settings(text="large", contrast=True)


def test_cookie_script_saves_for_a_long_time_in_this_browser_only():
    script = access.cookie_script(Settings(contrast=True))
    assert f"{access.COOKIE}={access.dump(Settings(contrast=True))}" in script
    assert "path=/" in script and "max-age=" in script
    assert "domain=" not in script.lower()


def test_text_scale():
    assert Settings().scale == 1.0
    assert Settings(text="large").scale > 1.0
    assert Settings(text="xlarge").scale > Settings(text="large").scale


def test_phone_guess_from_the_browser():
    assert access.is_phone_browser(PHONE_UA)
    assert access.is_phone_browser(ANDROID_PHONE_UA)
    assert not access.is_phone_browser(ANDROID_TABLET_UA)
    assert not access.is_phone_browser(IPAD_UA)
    assert not access.is_phone_browser(DESKTOP_UA)
    assert not access.is_phone_browser("")


def test_layout_setting_beats_the_guess():
    assert access.phone_layout(Settings(layout="phone"), DESKTOP_UA)
    assert not access.phone_layout(Settings(layout="computer"), PHONE_UA)
    assert access.phone_layout(Settings(), PHONE_UA)
    assert not access.phone_layout(Settings(), DESKTOP_UA)


def test_lists_on_phones_unless_chosen_otherwise():
    assert access.lists_instead_of_charts(Settings(), PHONE_UA)
    assert not access.lists_instead_of_charts(Settings(), DESKTOP_UA)
    assert access.lists_instead_of_charts(Settings(show="lists"), DESKTOP_UA)
    assert not access.lists_instead_of_charts(Settings(show="charts"), PHONE_UA)
    assert access.lists_instead_of_charts(Settings(layout="phone"), DESKTOP_UA)
    # Extra-large labels don't fit in timeline bars.
    assert access.lists_instead_of_charts(Settings(text="xlarge"), DESKTOP_UA)
    assert not access.lists_instead_of_charts(Settings(text="xlarge", show="charts"), DESKTOP_UA)


def test_default_settings_add_no_css():
    assert access.css(Settings()) == ""
    assert access.frame_css(Settings()) == ""


def test_each_setting_adds_its_css():
    assert "font-size: 150%" in access.css(Settings(text="xlarge"))
    assert "Atkinson Hyperlegible" in access.css(Settings(readable=True))
    assert "text-transform: none" in access.css(Settings(readable=True))
    assert f"{access.TARGET_PX}px" in access.css(Settings(targets=True))
    assert "animation: none" in access.css(Settings(motion=True))
    assert "text-decoration: underline" in access.css(Settings(contrast=True))


def test_calendar_text_follows_the_text_size():
    # The calendar puts its own class in front of every rule, so an `html` rule would never match:
    # the size travels as --rb-text and every rem font size in the calendar is multiplied by it.
    from roundup.views import calendar_view as cv

    frame = access.frame_css(Settings(text="xlarge"))
    assert "--rb-text: 1.5" in frame and "html" not in frame
    look = cv._scaled(cv._css(cv.ui.pal()) + cv._mini_css(cv.ui.pal()))
    assert all(part.startswith(" calc(") for part in look.split("font-size:")[1:]), look


def test_font_import_comes_first():
    # A stylesheet ignores an @import that isn't at the top.
    for css in (access.css(Settings(readable=True, text="large")),
                access.frame_css(Settings(readable=True, text="large"))):
        assert css.startswith("@import"), css[:60]


def test_readable_font_keeps_icons():
    # Streamlit's icons are a font too; swapping every span's font would turn them into words.
    css = access.css(Settings(readable=True))
    assert ":not([data-testid=\"stIconMaterial\"])" in css
    assert " span {" not in css and " span," not in css


def test_touch_screens_always_get_big_targets_and_phones_their_layout():
    css = access.RESPONSIVE_CSS
    assert "@media (pointer: coarse)" in css and f"{access.TARGET_PX}px" in css
    assert f"@media (max-width: {access.PHONE_MAX_PX}px)" in css
    assert "@media (forced-colors: active)" in css


def _phone_rules(css: str) -> str:
    """The rules inside the first phone-width @media block."""
    start = css.index("{", css.index(f"@media (max-width: {access.PHONE_MAX_PX}px)"))
    depth = 0
    for end in range(start, len(css)):
        depth += {"{": 1, "}": -1}.get(css[end], 0)
        if depth == 0:
            return css[start:end]
    raise AssertionError("an @media block is never closed")


def _rule(css: str, selector: str) -> str:
    """The declarations of the rule whose selector list ends with `selector`."""
    head = css.index(selector)
    return css[css.index("{", head) + 1:css.index("}", head)]


def test_phone_titles_wrap_on_their_own_line():
    phone = _phone_rules(access.RESPONSIVE_CSS)
    # Open needs' heading runs off a phone's edge otherwise: the page keeps a title on one line while a row of its
    # own has room (ui.py: min-width: fit-content), and a phone puts it on its own line, where it wraps.
    assert "white-space: normal !important" in _rule(phone, ".st-key-needs_title h1")
    own_line = _rule(phone, '[data-testid="stLayoutWrapper"]:has(> .st-key-needs_title)')
    assert "min-width: 0 !important" in own_line and "flex: 1 1 100% !important" in own_line
    for title in ("cal", "home", "prog"):
        assert f":has(> .st-key-{title}_title)" in phone
    # A title row outside a toolbar (the school district's term) is styled like them, but never moved to the
    # top of the page: that would put it above the header.
    assert ".st-key-prog_term_title h1" in phone and ":has(> .st-key-prog_term_title)" not in phone


def test_help_beside_a_title_never_splits_a_word():
    """A title with Help beside it (help.title, help.title_row) wraps between words, never inside one: at extra-large
    text on a phone, "Assignments" or "Team availability" broke in two once Help took its room. The title is never
    narrower than its longest word and always leaves Help its room; on a phone Help shows only its icon (still
    "Help" to a screen reader), so the title has the room it needs."""
    from datetime import date

    from roundup import ui
    rows = access.TITLE_ROWS
    for key in ("rb_title_", "cal_title", "home_title", "prog_title", "prog_term_title", "needs_title"):
        assert key in rows
    ui_src = Path(ui.__file__).read_text(encoding="utf-8")
    assert ('{access.TITLE_ROWS} > [data-testid="stElementContainer"]:has(h1) {{ min-width:auto !important;\n'
            '  max-width:calc(100% - 7rem) !important; }}') in ui_src
    assert "{access.TITLE_ROWS} h1 {{ word-break:normal !important; overflow-wrap:break-word !important; }}" in ui_src
    assert "white-space:nowrap" not in ui_src[ui_src.index(".st-key-cal_title h1, .st-key-home_title h1"):][:400]
    phone = _phone_rules(access.RESPONSIVE_CSS)
    label = _rule(phone, f'{rows} [data-testid="stPopoverButton"] [data-testid="stMarkdownContainer"]')
    assert "clip:rect(0,0,0,0)" in label and "display: none" not in label  # hidden on screen, still read out
    assert "display: none !important" in _rule(phone, f'{rows} [data-testid="stPopoverButton"] div[aria-hidden="true"]')
    assert "max-width: calc(100% - 3.5rem) !important" in _rule(
        phone, f'{rows} > [data-testid="stElementContainer"]:has(h1)')
    # Only Help beside a title: a Help button anywhere else keeps its word.
    assert '[class*="st-key-rb_help_"]' not in phone
    # Not only on a phone: a page's title row too narrow for its longest word and Help's label (extra-large text
    # with the side menu open, "Assignments" at 1024px) shows Help's icon alone, then a smaller title.
    row = access.PAGE_TITLE_ROW
    assert row in rows
    assert "{access.PAGE_TITLE_ROW} {{ container: rb-title / inline-size; }}" in ui_src
    narrow = ui_src[ui_src.index("@container rb-title (max-width: 22rem)"):][:600]
    assert '{access.PAGE_TITLE_ROW} [data-testid="stPopoverButton"] [data-testid="stMarkdownContainer"] {{ {access.SR_ONLY} }}' in narrow
    assert '{access.PAGE_TITLE_ROW} [data-testid="stPopoverButton"] div[aria-hidden="true"] {{ display:none !important; }}' in narrow
    assert "max-width:calc(100% - 3.5rem) !important" in narrow
    assert "@container rb-title (max-width: 18rem) {{ {access.PAGE_TITLE_ROW} h1 {{ font-size:1.6rem !important; }} }}" in ui_src
    assert "@container rb-title (max-width: 14.5rem) {{ {access.PAGE_TITLE_ROW} h1 {{ font-size:1.4rem !important; }} }}" in ui_src
    # A week's dates stay whole when a long title wraps ("December 14–18, 2026").
    from roundup.views import calendar_view
    assert "14\u2060–\u206018" in calendar_view._title("Week", date(2026, 12, 14), date(2026, 12, 18))


def test_a_title_beside_help_wraps_only_between_whole_parts():
    """A title beside Help that takes two lines or more wraps where its lines come out even, and never between
    parts that belong together (help.title_words): "Week of December 14 –" / "20, 2026" on Program schedules,
    "Saturday, December" / "19, 2026" on the Calendar's Day, a year alone, a line starting with "·", and a month
    apart from its day (cp3a #4: "December 28, 2026 – January" / "1, 2027"). Only a week inside one month may part
    after its month: "December 19–25, 2026" whole is wider than a phone's line at extra-large text."""
    from datetime import date

    from roundup import help as page_help
    from roundup import ui
    from roundup.views import programs
    ui_src = Path(ui.__file__).read_text(encoding="utf-8")
    assert "{access.TITLE_ROWS} h1 {{ text-wrap:balance; }}" in ui_src
    words = page_help.title_words
    assert words("Open needs · Saturday, December 19") == "Open needs\u00a0· Saturday, December\u00a019"
    assert words("Saturday, December 19, 2026") == "Saturday, December\u00a019,\u00a02026"
    assert words("December 28 – January 3, 2027") == "December\u00a028\u00a0– January\u00a03,\u00a02027"
    assert words("December 19\u2060–\u206025, 2026") == "December 19\u2060–\u206025,\u00a02026"
    # The Calendar's work week across two months on a weekend (cp3a #4): each date whole, as Program schedules
    # writes it, and no month apart from its day anywhere in it.
    from roundup.views import calendar_view
    ww = words(calendar_view.title_for("Work week", date(2026, 12, 28), date(2027, 1, 1), date(2026, 12, 27)))
    assert ww == "Dec\u00a028\u00a0– Jan\u00a01,\u00a02027\u00a0· Next work week"
    month_then_day = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d")
    for view, first, last in (("Day", date(2026, 9, 30), date(2026, 9, 30)), ("Week", date(2026, 12, 27),
                              date(2027, 1, 2)), ("Agenda", date(2026, 12, 21), date(2027, 1, 3))):
        said = words(calendar_view.title_for(view, first, last, date(2026, 12, 27)))
        assert not month_then_day.search(said), said
    assert words("Sam R.'s schedule") == "Sam\u00a0R.'s schedule"
    assert words("Assignments") == "Assignments"
    # Program schedules writes its week as the Calendar does, the days joined; across months each date whole.
    assert programs.week_span(date(2026, 12, 14)) == "December 14\u2060–\u206020, 2026"
    assert words(programs.week_span(date(2026, 12, 28))) == "Dec\u00a028\u00a0– Jan\u00a03,\u00a02027"


def test_a_phones_day_title_names_its_month_short_so_the_date_stays_whole():
    """cp3a layout check: at 375 px with extra-large text the Calendar's Day title broke inside its year ("December
    27, 20" / "26"): a date never parts from its month or its year, and whole it was wider than the line. A phone's
    Day names its month short; a computer's keeps it whole."""
    from datetime import date

    from roundup import help as page_help
    from roundup.views import calendar_view
    day = date(2026, 12, 27)
    phone = calendar_view.title_for("Day", day, day, day, short=True)
    assert phone == "Sunday, Dec\u00a027, 2026"
    assert page_help.title_words(phone) == "Sunday, Dec\u00a027,\u00a02026"
    assert calendar_view.title_for("Day", day, day, day) == "Sunday, December 27, 2026"


def test_phone_calendar_toolbar_keeps_to_one_line():
    # Today, back, forward and the view menu share one line: the menu (a drop-down on a phone) shrinks first.
    phone = _phone_rules(access.RESPONSIVE_CSS)
    menu = _rule(phone, '.st-key-cal_toolbar [data-testid="stLayoutWrapper"]:has(> .st-key-cal_view_menu)')
    assert "flex: 1 1 6rem !important" in menu and "min-width: 6rem !important" in menu
    from roundup.views import calendar_view
    src = Path(calendar_view.__file__).read_text(encoding="utf-8")
    assert 'st.selectbox("View", views, key=key' in src and '"cal_view_menu" if phone' in src


def test_table_tools_stay_off_tab_names_on_a_phone():
    phone = _phone_rules(access.RESPONSIVE_CSS)
    tools = _rule(phone, '[role="tabpanel"] [data-testid="stElementToolbar"]')
    assert "position: static !important" in tools


def test_agenda_rows_are_big_enough_to_tap_on_a_phone():
    # The calendar draws in its own frame, out of the page's CSS: this goes in with the calendar's own styles.
    css = access.FRAME_PHONE_CSS
    assert f"@media (max-width: {access.PHONE_MAX_PX}px), (pointer: coarse)" in css
    assert "height: calc(2.5rem * var(--rb-text, 1))" in _rule(css, ".fc .fc-list-event td")
    assert access.frame_css(Settings()) == ""  # the defaults still add nothing
    from roundup.views import calendar_view
    assert "access.FRAME_PHONE_CSS" in Path(calendar_view.__file__).read_text(encoding="utf-8")


def test_high_contrast_text_reaches_aaa():
    from roundup import ui
    for p in (ui.LIGHT_HC, ui.DARK_HC):
        for bg in ("card", "surface", "today"):
            for fg in ("ink", "heading", "muted", "link"):
                assert contrast(p[fg], p[bg]) >= 7, (fg, bg, round(contrast(p[fg], p[bg]), 2))
        # Lines, borders and the alert accent are parts of the page people need to see (3:1).
        for part in ("border", "accent"):
            assert contrast(p[part], p["card"]) >= 3, (part, round(contrast(p[part], p["card"]), 2))


def test_high_contrast_calendar_colors():
    for dark, page in ((False, "#FFFFFF"), (True, "#000000")):
        for key in C.CALENDARS:
            sw = calendars.swatch(key, dark, high_contrast=True)
            assert contrast(sw["text"], sw["fill"]) >= 7, key
            assert contrast(sw["bar"], page) >= 3, key


def test_high_contrast_keeps_no_instructor_red_and_a_double_booking_a_conflict():
    """High contrast gives every board cell a thick edge in its calendar's color, then gives back the edges that
    mean something: orange for what needs people, never on a lesson with no instructor (an equal !important rule
    later on the page made its red edge orange), and a conflict's color for a double booking, or the ski sheet and
    Salesforce apart (orange means "needs people" only)."""
    from .test_polish_shared_look import _rules
    found = _rules(access.css(Settings(contrast=True)))
    orange = [s for s, b, _ in found if ".rb-cell" in s and "var(--rb-accent)" in b]
    assert orange
    for part in (p.strip() for s in orange for p in s.split(",")):
        assert part.endswith(":not(.rb-st-no_instructor)"), part
    [clash] = [b for s, b, _ in found if s == ".rb-cell.rb-clash, .rb-cell.rb-sync.rb-sync-alert"]
    assert "border-left-color: var(--st-conflict-border) !important" in clash


def test_every_arrow_button_has_a_spoken_name():
    # A button with an icon and no words is read out as the icon's name ("chevron_left").
    from roundup import ui
    views = Path(__file__).resolve().parents[1] / "roundup" / "views"
    found = set()
    for path in views.glob("*.py"):
        found |= set(re.findall(r'button\(\s*""\s*,\s*key="([^"]+)"', path.read_text(encoding="utf-8")))
    assert found, "expected some icon-only buttons"
    missing = found - set(ui.BUTTON_NAMES)
    assert not missing, missing


def test_board_bookings_are_buttons_that_open_details():
    # A booking on an HTML board is a real button (reachable by keyboard) that names its events.
    import html as html_mod
    import json

    from roundup.views import programs
    cell = programs._cell('Ski lesson · A.B. "quoted" <b>', "ski", small="AM", ids=["ski:1", "ski:2"],
                          heading="Instructor · Tue Dec 8")
    assert cell.startswith('<button type="button" class="rb-cell rb-cal-ski')
    raw = re.search(r'data-rb-open="([^"]*)"', cell).group(1)
    assert json.loads(html_mod.unescape(raw)) == {"ids": ["ski:1", "ski:2"], "heading": "Instructor · Tue Dec 8"}
    assert "<b>" not in cell  # the text is escaped
    assert programs._cell("Off", cls="rb-off").startswith("<span")  # nothing to open


def test_side_lists_and_board_bookings_are_large_targets():
    from roundup import ui
    ui_src = Path(ui.__file__).read_text(encoding="utf-8")
    # The whole calendar row toggles (not just the box), and the program list rows are full-width buttons.
    assert '[class*="st-key-calon_"] label {{ display:flex !important;' in ui_src
    assert "min-height:2.5rem" in ui_src
    for target in ('[class*="st-key-calon_"] label', '[class*="st-key-prognav_"] button', "button.rb-cell"):
        assert target in access.TARGETS_CSS


def test_calendar_spacing_defaults_to_roomy_and_old_cookies_keep_it():
    assert Settings().calendar == "roomy"
    # A cookie saved before the setting existed still reads, with the default.
    assert access.parse("t-large.c-1.r-0.b-0.m-0.s-auto.l-auto").calendar == "roomy"
    assert access.parse(access.dump(Settings(calendar="compact"))).calendar == "compact"


def test_roomy_calendar_gives_days_room_and_compact_fits_the_screen(monkeypatch):
    from roundup import ui
    from roundup.views import calendar_view
    monkeypatch.setattr(ui, "settings", lambda: Settings(calendar="roomy"))
    roomy_week = calendar_view._spacing_css("Week")
    # The width grows with the text size; the frame's page scrolls sideways on its own past it.
    assert ".fc { min-width: calc((70rem + 4rem) * var(--rb-text, 1)); }" in roomy_week
    assert "min-width: calc((50rem + 4rem) * var(--rb-text, 1))" in calendar_view._spacing_css("Work week")
    # A frame that holds seven days at 7.5rem shows the whole week (beside the menu at 1366 px, the polish review,
    # Dec 19); a narrower one (a phone, a tablet) keeps 10rem days and scrolls, rather than squeeze its cards.
    fits = "{ .fc { min-width: calc((52.5rem + 4rem) * var(--rb-text, 1)); } }"
    assert f"@media (min-width: 904px) {fits}" in roomy_week
    assert f"@media (min-width: 1356px) {fits}" in calendar_view._spacing_css("Week", scale=1.5)  # bigger text
    assert roomy_week.index("70rem") < roomy_week.index("@media (min-width: 904px)")  # and after it, so it wins
    assert "@media" not in calendar_view._spacing_css("Work week")
    assert "min-width: calc" not in calendar_view._spacing_css("Day")  # one day always has the full width
    monkeypatch.setattr(ui, "settings", lambda: Settings(calendar="compact"))
    assert "min-width: calc" not in calendar_view._spacing_css("Week")


def test_no_calendar_card_carries_a_tag_its_color_bar_and_my_calendars_are_the_key():
    """No card carries a calendar tag ("REC", "SKI"): its color bar does, its words name the program, and My
    calendars is the key (Wave 17)."""
    from roundup.views import calendar_view
    css = calendar_view._short_css() + calendar_view._daygrid_css("Month") + calendar_view._daygrid_css("Week")
    assert "::before" not in css and not hasattr(calendar_view, "_tag_css")
    assert calendars.tag("ski") == "Ski" and calendars.tag("equestrian") == "Equestrian"
    assert calendars.tag("no-such-calendar") == calendars.tag("other")


VIEWS = Path(__file__).resolve().parents[1] / "roundup" / "views"


def test_every_page_title_is_one_plain_h1_and_headings_use_the_helpers():
    for path in VIEWS.glob("*.py"):
        src = path.read_text(encoding="utf-8")
        # A title with an anchor link adds a stray "link" stop after the heading for keyboard and screen readers.
        for line in re.findall(r"st\.title\(.*", src):
            assert "anchor=False" in line, (path.name, line)
        # Markdown "###" headings skip levels; ui.section (h2) and ui.subsection (h3) keep the outline in order.
        assert not re.search(r'markdown\(f?"#', src), path.name


def test_subsections_are_h3_and_escaped(monkeypatch):
    from roundup import ui
    seen = []
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: seen.append(body))
    ui.subsection("Lodge <rooms> & beds")
    assert seen == ["<h3 class='rb-h3'>Lodge &lt;rooms&gt; &amp; beds</h3>"]


def test_skip_link_jumps_past_the_menu_to_the_page_heading():
    from roundup import ui
    script = ui._theme_marker()
    assert "Skip to the page" in script and "rb-skip" in script
    assert "querySelector('h1')" in script and "h.focus()" in script
    assert ".rb-skip:focus" in Path(ui.__file__).read_text(encoding="utf-8")


def test_department_chips_say_the_full_name_to_screen_readers():
    from roundup import ui
    dept = next(iter(C.DEPARTMENTS))
    chip = ui.dept_chip(dept)
    assert f'<span class="rb-sr">{dept}</span>' in chip.replace("&amp;", "&")
    assert 'aria-hidden="true"' in chip  # the short tag isn't read out as well


# Parts of a page in a module of their own, and the page that draws them (Home, round 2: the chip line; Wave 17:
# Assignments' planning parts, whose page is views/assignments.py).
# Fill this booking's pop-up (fill.py) is drawn by ui.show_details on the page it opened over, which the router gives
# it as its page: its See it opens Details there. Home is one such page.
DRAWN_BY = {"chips.py": "manager_home.py", "assign.py": "assignments.py", "fill.py": "home.py"}


def test_every_page_that_opens_details_shows_them():
    # A click that asks for the pop-up on a page that never draws it would do nothing.
    for path in VIEWS.glob("*.py"):
        src = path.read_text(encoding="utf-8")
        if any(hook in src for hook in ("open_details", "event_table(", "board_clicks(", "day_list(")):
            page = VIEWS / DRAWN_BY.get(path.name, path.name)
            assert "ui.show_details(ctx, PAGE)" in page.read_text(encoding="utf-8"), path.name


class _Ticked:
    def __init__(self, rows):
        self.selection = type("Sel", (), {"rows": rows})()


@pytest.mark.parametrize("ids, headings, expected", [
    (["e1", "e2", "e3"], None, (["e2"], "resources", "")),
    ([["a", "b"], ["c"], ["d"]], ["Pat · Tue", "Sam · Tue", "Lee · Tue"], (["c"], "resources", "Sam · Tue")),
])
def test_ticking_a_table_row_opens_that_row(monkeypatch, ids, headings, expected):
    import pandas as pd

    from roundup import ui
    opened, bumped, reruns, drawn = [], [], [], {}
    state: dict = {}
    monkeypatch.setattr(ui.st, "session_state", state)
    monkeypatch.setattr(ui.st, "dataframe", lambda *a, **kw: drawn.update(kw))
    monkeypatch.setattr(ui.st, "caption", lambda *a, **kw: None)
    monkeypatch.setattr(ui.st, "rerun", lambda *a, **kw: reruns.append(True))
    monkeypatch.setattr(ui, "nonce", lambda key: 0)
    monkeypatch.setattr(ui, "bump", lambda key: bumped.append(key))
    monkeypatch.setattr(ui, "open_details", lambda *a: opened.append(a))
    ui.event_table(pd.DataFrame({"Event": ["x", "y", "z"]}), ids, "t", "resources", headings=headings)
    # The tick is read by a callback, before the page runs again: one click, one run.
    assert callable(drawn["on_select"]) and not opened
    state[drawn["key"]] = _Ticked([1])
    drawn["on_select"]()
    assert opened == [expected] and bumped == ["t"] and reruns == []


def test_an_untouched_table_opens_nothing(monkeypatch):
    import pandas as pd

    from roundup import ui
    opened, drawn = [], {}
    state: dict = {}
    monkeypatch.setattr(ui.st, "session_state", state)
    monkeypatch.setattr(ui.st, "dataframe", lambda *a, **kw: drawn.update(kw))
    monkeypatch.setattr(ui.st, "caption", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "nonce", lambda key: 0)
    monkeypatch.setattr(ui, "open_details", lambda *a: opened.append(a))
    ui.event_table(pd.DataFrame({"Event": ["x"]}), ["e1"], "t", "resources")
    assert opened == []
    state[drawn["key"]] = _Ticked([])
    drawn["on_select"]()
    assert opened == []


def test_master_rows_say_how_many_are_on_in_words():
    from roundup import ui
    assert ui.how_many_on(9, 9) == "all on"
    assert ui.how_many_on(0, 9) == "all off"
    assert ui.how_many_on(5, 9) == "5 of 9 on"  # part on: words, not only a dash in the box


def test_each_group_has_its_own_master_row():
    from roundup import ui
    keys = [ui.group_key(g) for g in calendars.groups()] + [ui.group_key(None)]
    assert len(set(keys)) == len(keys)
    assert all(re.fullmatch(r"calgrp_[a-z0-9_]+|calall", k) for k in keys)
    # Master rows get the same large target as a calendar row.
    assert '[class*="st-key-calgrp_"] label' in access.TARGETS_CSS and ".st-key-calall label" in access.TARGETS_CSS


def test_a_master_row_turns_its_whole_group_on_or_off(monkeypatch):
    from roundup import ui
    group, keys = next(iter(calendars.groups().items()))
    other = next(k for k in C.CALENDARS if k not in keys)
    state = {"cal_on": {keys[0], other}}
    monkeypatch.setattr(ui.st, "session_state", state)
    wkey = ui.group_key(group)
    state[wkey] = True  # ticked
    ui._set_group(keys, wkey)
    assert state["cal_on"] == set(keys) | {other}
    assert all(state[f"calon_{k}"] for k in keys)
    state[wkey] = False  # unticked
    ui._set_group(keys, wkey)
    assert state["cal_on"] == {other}  # calendars in other groups are left alone
    assert not any(state[f"calon_{k}"] for k in keys)


def test_master_row_is_ticked_only_when_all_are_on_and_its_label_is_plain(monkeypatch):
    from roundup import ui
    group, keys = next(iter(calendars.groups().items()))
    state, labels = {}, []
    monkeypatch.setattr(ui.st, "session_state", state)
    monkeypatch.setattr(ui.st, "checkbox", lambda label, **kw: labels.append(label))
    assert ui._master_row(group, keys, group, {keys[0]}) is (len(keys) > 1)  # part on
    assert state[ui.group_key(group)] is False
    assert ui._master_row(group, keys, group, set(keys)) is False
    assert state[ui.group_key(group)] is True
    # The label is also the spoken name: no markdown stars to be read out.
    assert labels[-1] == f"{group} · all on" and "*" not in "".join(labels)


@pytest.mark.parametrize("text", ["default", "xlarge"])
def test_view_as_names_each_person_whole_with_larger_text(monkeypatch, text):
    """The sidebar's Person picker draws the one picked in a one-line box that can't wrap: "Alpine Powder ·
    instructor" was cut off at 1366 px with extra-large text (layout_check). With larger text each choice is the
    name alone; at the usual size it keeps the role."""
    from streamlit.testing.v1 import AppTest

    from roundup import ui

    from .test_pages import RUNNER, errors
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "find")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Staff member"
    at.session_state[ui.ACCESS_KEY] = Settings(text=text)
    at.run()
    assert errors(at) == []
    choices = at.selectbox(key="view_person").options
    with_role = [c for c in choices if " · " in c]
    assert choices and (with_role == [] if text == "xlarge" else len(with_role) == len(choices))


def test_at_extra_large_text_the_view_as_box_keeps_its_longest_choice_whole():
    """The layout check cut "Group reservations" by 3 px inside the View as box at extra-large text (cp3a #20): its
    side padding gives way there, and only there."""
    assert access.XLARGE_SIDE_CSS in access.css(Settings(text="xlarge"))
    assert ".st-key-view_role" in access.XLARGE_SIDE_CSS and "stSidebar" in access.XLARGE_SIDE_CSS
    for other in ("default", "large"):
        assert access.XLARGE_SIDE_CSS not in access.css(Settings(text=other))


# ---------------------------------------------------------------------------
# WCAG 2.2 (Wave 22, lead item L6): focus not obscured, target size, and the toolbar's Today button
# ---------------------------------------------------------------------------
def test_a_control_brought_into_view_by_the_keyboard_stops_below_the_top_bar():
    """The bar is fixed over the page: whatever Tab brings into view scrolls to just under it (scroll-padding on the
    page's scroller and the document), never under it (WCAG 2.2, 2.4.11)."""
    from roundup import ui
    css = re.sub(r"/\*.*?\*/", "", ui._frame_css(), flags=re.S)
    rule = re.search(r'html, \[data-testid="stMain"\]\s*\{\{?\s*scroll-padding-top:\s*calc\(var\(--rb-bar\)[^}]*\}', css)
    assert rule, "scroll-padding-top under the top bar"


def test_the_toolbars_today_button_is_as_tall_as_its_arrows_on_a_phone():
    """Today and the arrows are one kind of button (st.button) in Home's and Open needs' toolbars, so on a touch
    screen the one 44 px rule (TARGETS_CSS on .stButton button) makes them one height: nothing sets Today's alone."""
    import inspect

    from roundup.views import home, needs
    assert ".stButton button" in access.TARGETS_CSS and f"min-height: {access.TARGET_PX}px" in access.TARGETS_CSS
    assert access.TARGET_PX >= 44
    assert f"@media (pointer: coarse) {{ {access.TARGETS_CSS} }}" in access.RESPONSIVE_CSS
    for src, keys in ((inspect.getsource(home._toolbar), ("home_today", "home_prev", "home_next")),
                      (inspect.getsource(needs), ("needs_today", "needs_prev", "needs_next"))):
        for key in keys:
            assert re.search(r'st\.button\([^)]*key="' + key + '"', src), key
    from roundup import ui
    every = ui._frame_css() + access.RESPONSIVE_CSS + access.TARGETS_CSS
    assert not re.search(r"st-key-(home|needs)_today[^{]*\{[^}]*(height|padding)", every)


def test_streamlits_help_mark_and_a_radios_choices_are_24_px_targets(monkeypatch):
    """Streamlit draws the "?" help mark beside a label as a 16 px button, right beside the label it explains: its
    target grows to 24 px and its margins give the room back, so nothing beside it moves. A radio's choices, one
    above the other, are each 24 px tall at least (the full layout check found both, WCAG 2.2 target size)."""
    from .test_polish_shared_look import _rules, _sent
    looks = {s.strip(): b for s, b, _ in _rules(_sent(monkeypatch))}
    mark = looks['[data-testid="stTooltipHoverTarget"] > button:not([data-testid])']
    assert all(part in mark for part in ("min-width:24px", "min-height:24px", "margin:-4px")), mark
    assert "min-height:24px" in looks['[data-testid="stRadio"] label:has(input[type="radio"])']


def test_the_layout_check_tabs_through_each_page_and_measures_each_target():
    """tests/layout_check.py fails on a focused thing under the top bar and on a crowded target under 24 x 24 px."""
    import sys
    sys.path.insert(0, str(C.ROOT / "tests"))
    import layout_check as lc
    assert lc.SEVERITY["focus"] == lc.SEVERITY["target"] == lc.LEVELS["high"]
    assert {"focus", "target"} <= set(lc.KINDS)
    opts = lc.parse_args([])
    assert (opts.targets, opts.focus, opts.focus_presses) == (True, True, 30)
    assert lc.parse_args(["--no-targets", "--no-focus"]).targets is False
    assert lc.parse_args(["--no-focus"]).focus is False
    js = lc.TARGETS_JS
    for part in ("MIN = 24", "inline(", "touches(", "el.disabled", "closest('label')", "data-lc"):
        assert part in js, part
    for part in ('header[data-testid="stHeader"]', "activeElement", '[data-testid="stDialog"]', "hidden"):
        assert part in lc.FOCUS_JS, part
    assert "Shift" in lc.Page.focus_check.__doc__ and "Tab" in lc.Page.focus_check.__doc__


def test_the_keyboard_step_runs_once_per_page_load_on_a_computer_and_target_size_in_every_state():
    import sys
    from types import SimpleNamespace
    sys.path.insert(0, str(C.ROOT / "tests"))
    import layout_check as lc

    def finding(kind):
        return {"kind": kind, "sev": lc.SEVERITY[kind], "text": "Today", "key": "st-key-home_today", "path": [],
                "cls": "", "tag": "button", "ref": "t1", "rel": {"dx": 0, "dy": 0, "w": 20, "h": 20},
                "box": {"x": 0, "y": 0, "w": 20, "h": 20}}

    class Page:
        def __init__(self):
            self.tabbed = self.measured = 0

        def top(self):
            pass

        def detect(self):
            return {"findings": [], "ms": 1}

        def targets_check(self, cap):
            self.measured += 1
            return [finding("target")]

        def focus_check(self, presses):
            self.tabbed += 1
            return [finding("focus")]

    opts = SimpleNamespace(cursor=False, shots="none", state_timeout=40, cap=80, focus_presses=30)
    for size, act, tabbed in (("1366", None, 1), ("1366", {"name": "tab: Week"}, 0), ("375", None, 0)):
        run, page = lc.Run(None, opts, [], None, []), Page()
        load = lc.Load("manager", "home", size, "default")
        res = run.visit(page, load, "http://127.0.0.1:9730/?as=manager", "default", act, {"ms": 10}, 0)
        assert (page.measured, page.tabbed) == (1, tabbed), (size, act)
        kinds = sorted(f["kind"] for f in res["findings"])
        assert kinds == (["focus", "target"] if tabbed else ["target"])
        assert all(f["severity"] == "high" for f in res["findings"])


def test_a_long_hint_is_shorter_on_a_phone_and_shortest_there_with_larger_text(monkeypatch):
    """A text box's hint never wraps (it is cut at the box's edge, or runs under its "0/200"): ui.hint gives the full
    one on a computer, a shorter one on a phone and the shortest on a phone with larger text, and every long hint
    goes through it (Find, the Calendar's search, Equipment, the review and rule notes)."""
    from roundup import ui
    from roundup.views import assign, calendar_view, conflicts, search
    phone, scale = [False], [1.0]
    monkeypatch.setattr(ui, "is_phone", lambda: phone[0])
    monkeypatch.setattr(ui, "text_scale", lambda: scale[0])
    assert ui.hint("The full words here", "Shorter words", "Short") == "The full words here"
    phone[0] = True
    assert ui.hint("The full words here", "Shorter words", "Short") == "Shorter words"
    scale[0] = 1.25
    assert ui.hint("The full words here", "Shorter words", "Short") == "Short"
    assert ui.hint("The full words here", "Shorter words") == "Shorter words"
    for full, on_phone, larger in (assign.EQUIPMENT_HINTS, conflicts.ON_IT_HINTS, conflicts.WHY_HINTS,
                                   (search.PLACEHOLDER, search.PHONE_PLACEHOLDER, search.SHORT_PLACEHOLDER),
                                   (calendar_view.SEARCH_HINT, calendar_view.SEARCH_HINT,
                                    calendar_view.SEARCH_HINT_SHORT)):
        assert len(larger) <= 21 and len(on_phone) <= 31 and len(full) >= len(on_phone) > len(larger), full
    for mod in (assign, calendar_view, conflicts, search):  # never a long hint written straight into a text box
        assert 'placeholder="For example' not in Path(mod.__file__).read_text(encoding="utf-8"), mod.__name__
