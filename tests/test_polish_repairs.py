"""Repairs after the polish review (Dec 19, 2026): nothing on screen jumps, flashes, tears or sits on anything else
while a page loads, a day is paged or a control is clicked. Each test fails without its repair. The layout itself
is checked in a browser with tests/layout_check.py. Invented data only: sample mode with data/raw/ pointed at an
empty folder."""
from __future__ import annotations

import re

import pytest

from roundup import brand, ui
from roundup import config as C

from .test_pages import errors, open_as, run_page
from .test_polish_shared_look import _calls, _one, _rules

PM = "Program manager"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# ---------------------------------------------------------------------------
# A page load: the top bar and the logo are their own size from the first frame
# ---------------------------------------------------------------------------
def _top_level(css: str, selector: str) -> str:
    """The declarations of `selector`'s rules outside any @media or @container."""
    return " ".join(b for s, b, at in _rules(css) if s == selector and not at)


def test_the_bar_and_the_logo_have_their_sizes_whichever_block_the_browser_draws_first(monkeypatch):
    """The browser often draws the main styles (with the page script that builds the bar) before the frame's text
    block. The bar's sizes lived only in the frame, so for a moment the NAC logo showed at its full size, white
    over the page, with no navy bar behind it."""
    calls = _calls(monkeypatch)
    frame = calls[0][1]
    main = next(body for kind, body in calls[1:] if ".rb-lockup .rb-nac" in body)
    for block in (frame, main):
        sizes = _top_level(block, ":root")
        assert "--rb-bar: 68px" in sizes and "--rb-logo: 48px" in sizes
        assert "--rb-logo: 40px" in _one(block, ":root", at=f"max-width: {ui.access.PHONE_MAX_PX}px")
        assert f"background: {C.NAVY} !important" in _top_level(block, 'header[data-testid="stHeader"]')
    # The live corner after the logos (date, time, Park City's weather) is sized in pixels, like the word
    # "Roundup", so larger text can't push it out of the bar; under 1100px it keeps only the time and the
    # temperature, and a phone, with no room left beside the two logos, has none of it.
    assert "font-size: 17px" in _one(main, ".rb-now .rb-time, .rb-now .rb-temp", exact=True)
    assert "display: none" in _one(main, ".rb-now .rb-date, .rb-now .rb-place", exact=True, at="max-width: 1099px")
    assert "display: none" in _one(main, ".rb-now", exact=True, at=f"max-width: {ui.access.PHONE_MAX_PX}px")
    # The bar is built only once its sizes are in the page.
    script = brand.bar_script("NAC logo")
    built = script.index("bar = D.createElement('div')")
    assert script.rindex("getPropertyValue('--rb-logo')", 0, built) > script.index("if (!bar) {")


# ---------------------------------------------------------------------------
# Paging Home's day: a tile is the same tile whatever its tone
# ---------------------------------------------------------------------------
def test_a_tile_keeps_its_key_whatever_its_tone_so_the_row_never_falls_apart(monkeypatch):
    """A key with the tone in it ("rb_kpi_g_4", then "rb_kpi_k_4" on a day with a conflict) made a new tile:
    Streamlit kept the old one beside it while the page ran, six tiles matched none of the row's layouts, and the
    row fell to two columns, pushing everything under it down 163 px for a moment."""
    from streamlit.testing.v1 import AppTest

    from .test_home import _ctx, _day_tiles
    from .test_polish_home import _draw_tiles
    # Home round 2 counts each role's day in a line of its own (the chips, Lodge's and Group reservations' count
    # lines, the volunteer team's coverage board: next test, tests/test_home_round2.py): no Home draws the tile row
    # now. The row itself (home._tiles) still keys each tile by its place alone, whatever its tone.
    at = run_page(monkeypatch, "home", "Volunteer team")
    assert errors(at) == [] and not [b for b in at.button if str(b.key or "").startswith("rb_kpi")]
    found = _day_tiles(_ctx("Volunteer team"))
    keys = []
    for tone in ("g", "k"):  # a calm day, then a day with a conflict: every tile in another tone
        at = AppTest.from_function(_draw_tiles, args=([{**t, "tone": tone} for t in found],), default_timeout=60)
        at.run()
        assert errors(at) == []
        keys.append([str(b.key) for b in at.button if str(b.key or "").startswith("rb_kpi")])
    assert keys[0] == keys[1] == [f"rb_kpi_{i}" for i in range(len(found))] and len(found) >= 4


def test_a_program_managers_chips_are_one_box_whatever_the_day_counts(monkeypatch):
    """A program manager's and Leadership's Home counts the day in one chip line (views/chips.py, Home round 2) in
    place of the tiles: its box and its pills keep their keys while the day is paged, so the line is redrawn in
    place, and a new day clears the pick (a pick of yesterday's problems would hide today's)."""
    from datetime import date, datetime

    from roundup import data
    # A Wednesday and its Thursday, both with lessons (on the real clock a Saturday's Sunday has none to count).
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 9, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 16))
    at = run_page(monkeypatch, "home", PM)
    assert errors(at) == []
    assert not [b for b in at.button if str(b.key or "").startswith("rb_kpi")]
    from roundup.views import chips

    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    first = next(k for k in chips.KINDS if pills.options[0].startswith(chips.MARKS[k]))  # the options read as words
    pills.set_value([first]).run()
    assert errors(at) == [] and at.session_state["home_chips_pick"] == [first]
    at.button(key="home_next").click().run()
    assert errors(at) == []
    assert [p.key for p in at.button_group if p.key == "home_chips_pick"] == ["home_chips_pick"]
    assert not at.session_state["home_chips_pick"]


def test_each_tiles_tone_is_a_rule_for_its_place_in_the_row():
    css = ui.tile_tones_css(["n", "o", "r", "g", "k"])
    assert ".st-key-rb_kpi_0 " not in css  # neutral: the plain tile
    assert "var(--st-needs-fill)" in _one(css, ".st-key-rb_kpis .st-key-rb_kpi_1 button", exact=True)
    assert "var(--st-needs-text)" in _one(css, ".st-key-rb_kpis .st-key-rb_kpi_1 button strong")
    assert "var(--st-no_instructor-border)" in _one(css, ".st-key-rb_kpis .st-key-rb_kpi_2 button", exact=True)
    assert "border-left:5px solid var(--st-ready-border)" in _one(css, ".st-key-rb_kpis .st-key-rb_kpi_3 button",
                                                                  exact=True)
    assert "dashed var(--st-conflict-border)" in _one(css, ".st-key-rb_kpis .st-key-rb_kpi_4 button", exact=True)
    # Nothing in the page's styles reads a tone from a key any more.
    source = (C.ROOT / "roundup" / "ui.py").read_text(encoding="utf-8") + \
        (C.ROOT / "roundup" / "access.py").read_text(encoding="utf-8")
    assert not re.search(r"st-key-rb_kpi_[rokgn]_", source)
    # A tile is keyed by its place alone: home._tiles draws rb_kpi_0, rb_kpi_1, ... whatever their tones.
    from streamlit.testing.v1 import AppTest

    def draw():
        from datetime import date

        from roundup.views import home
        home._tiles([{"n": 2, "label": "need people", "icon": "people", "ids": ["a", "b"], "tone": "o"},
                     {"n": 1, "label": "conflict", "icon": "warning", "keys": ["k"], "tone": "k"}],
                    date(2026, 12, 16))

    tiles = AppTest.from_function(draw).run()
    assert not tiles.exception
    assert [str(b.key) for b in tiles.button] == ["rb_kpi_0", "rb_kpi_1"]


# ---------------------------------------------------------------------------
# Segmented controls: one whole track that grows a row, never a bar torn in two; one choice always made
# ---------------------------------------------------------------------------
SEGMENT = '[data-testid="stButtonGroup"] button[data-variant="segmented_control"]'


def test_a_segmented_control_that_wraps_stays_one_whole_track(monkeypatch):
    """Where the options didn't fit one row (Open needs' Show on a phone, the Ski and Equestrian days at 1366,
    Conflicts' Show), the bar broke: the first row ended in an open edge and the rest sat alone in a box of their
    own. Now the options sit inside one rounded track that grows a row, each option whole."""
    css = "\n".join(body for _, body in _calls(monkeypatch))
    track = _one(css, '[data-testid="stButtonGroup"] > div:has(> button[data-variant="segmented_control"])', exact=True)
    assert "border:1px solid var(--rb-border)" in track and "border-radius:10px" in track
    assert "width:fit-content" in track and "max-width:100%" in track
    assert "flex-wrap:wrap !important" in _one(css, '[data-testid="stButtonGroup"] > div', exact=True)
    option = _one(css, SEGMENT, exact=True)
    assert "border-radius:8px !important" in option and "margin:0 !important" in option  # every corner round
    chosen = _one(css, f'{SEGMENT}:is([aria-checked="true"], [aria-pressed="true"])', exact=True)
    assert "border-color:var(--rb-heading) !important" in chosen


def test_a_weeks_day_picker_fits_one_row_with_short_day_names():
    from datetime import date

    from roundup.views import programs
    today = date(2026, 12, 19)
    assert programs._day_pick(today, today) == "Sat 19 · today"
    assert programs._day_pick(date(2026, 12, 14), today) == "Mon 14"
    source = (C.ROOT / "roundup" / "views" / "programs.py").read_text(encoding="utf-8")
    assert source.count("format_func=lambda d: _day_pick(d, today)") == 2  # Ski's Day and Equestrian's Day sheet


def test_the_layout_check_finds_a_torn_bar():
    import sys
    sys.path.insert(0, str(C.ROOT / "tests"))
    import layout_check
    assert layout_check.SEVERITY["torn"] == layout_check.LEVELS["high"]
    assert "report('torn'" in layout_check.PROBE_JS or "report('torn'" in (C.ROOT / "tests" / "layout_check.py").read_text(
        encoding="utf-8")


def _segmented_calls() -> list[tuple[str, int, dict]]:
    """(file, line, keywords) of every st.segmented_control call in the app's pages and shared code."""
    import ast
    found = []
    for path in sorted((C.ROOT / "roundup").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "segmented_control":
                kw = {k.arg: (k.value.value if isinstance(k.value, ast.Constant) else k.value) for k in node.keywords}
                found.append((path.name, node.lineno, kw))
    return found


def test_a_one_choice_segmented_control_can_never_be_left_with_nothing_chosen():
    """Clicking the chosen option cleared it: Home fell back to the timeline with nothing highlighted (and Open
    needs, Assignments, Offer, Prepare files, Sales and Team availability the same way)."""
    calls = _segmented_calls()
    assert len(calls) >= 15
    single = [(f, n, kw) for f, n, kw in calls if kw.get("selection_mode") != "multi"]
    assert single and [(f, n) for f, n, kw in single if kw.get("required") is not True] == []


# ---------------------------------------------------------------------------
# Home's Time blocks: blocks that don't fit say so, with a way to them
# ---------------------------------------------------------------------------
def test_time_blocks_that_dont_all_fit_say_so_under_the_grid(monkeypatch):
    """At 1366 with the menu and the rail, or at 768, four of six blocks showed and nothing said there were more.
    Now a line under the grid says so, with Earlier and Later; it shows only when the grid is narrower than its
    blocks (a container query per number of blocks) and never on a phone, where the grid lays out as a list."""
    from roundup.views import home
    nav = home.OVERLAY_NAV
    assert "More time blocks to the side" in nav and "data-dir='-1' disabled" in nav and "data-dir='1'" in nav
    at = open_as(monkeypatch, "home", "Leadership", home_view="Time blocks")
    assert errors(at) == []
    assert any(str(m.value).endswith("</table></div>" + nav) for m in at.markdown)
    css = "\n".join(body for _, body in _calls(monkeypatch))
    assert "display:none" in _one(css, ".rb-ov-nav", exact=True)
    shown = re.findall(r"@container rb-ov \(width < ([\d.]+)rem\) \{ \.rb-overlay:has\(> \.rb-board thead "
                       r"th:nth-child\((\d+)\):last-child\) \+ \.rb-ov-nav \{ display:flex; \} \}", css)
    assert len(shown) == 11 and ("24.7", "3") in shown  # two blocks need 24.7rem: the hours column and 7.5rem each
    assert "display:none !important" in _one(css, ".rb-ov-nav", at=f"max-width: {ui.access.PHONE_MAX_PX}px")
    script = ui._theme_marker()
    assert "function ovNav(f)" in script and "closest('.rb-ov-nav button[data-dir]')" in script


# ---------------------------------------------------------------------------
# A week board's switches don't shrink the row under the board when they draw
# ---------------------------------------------------------------------------
def test_a_week_boards_switches_hold_their_size_while_they_load(monkeypatch):
    """Streamlit draws a widget's placeholder 2.5rem tall until its code has loaded; a switch is 1.5rem. The row
    of two switches above a program's week shrank 16px as they drew, and the board under it jumped up."""
    css = "\n".join(body for _, body in _calls(monkeypatch))
    hold = _one(css, '.st-key-rb_week_toggles [data-testid="stSkeleton"]', exact=True)
    assert "height:1.5rem !important" in hold and "width:9.25rem !important" in hold
    # With bigger targets (a phone) a switch is 44px tall, and so is its placeholder.
    assert ".st-key-rb_week_toggles [data-testid=\"stElementContainer\"] [data-testid=\"stSkeleton\"]" \
        in ui.access.TARGETS_CSS and "max(1.5rem, 44px) !important" in ui.access.TARGETS_CSS
    source = (C.ROOT / "roundup" / "views" / "programs.py").read_text(encoding="utf-8")
    row = source.index('st.container(key="rb_week_toggles"')
    assert source.index("st.toggle(", row) < source.index("\n    if not show_shifts", row)


# ---------------------------------------------------------------------------
# The Calendar: Back, Forward and Today move the calendar; they don't draw a new one
# ---------------------------------------------------------------------------
@pytest.fixture
def computer(monkeypatch):
    from roundup.access import Settings
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")


def test_a_day_or_a_week_keeps_one_calendar_per_view(monkeypatch, computer):
    """A key with the day in it drew a new calendar in a new frame for each Back, Forward or Today: the calendar
    went blank for a moment, its frame was briefly 886px tall, and the page under it moved three times."""
    from datetime import date

    from roundup.views import calendar_view as cv
    monkeypatch.setattr(cv.st, "session_state", {})
    tue, next_tue = date(2026, 12, 15), date(2026, 12, 22)

    def key(view, day, phone=False, content="a"):
        return cv.calendar_key(view, day, False, phone, content)

    for view in ("Day", "Work week", "Week", "Agenda"):
        assert key(view, tue) == key(view, next_tue) == key(view, next_tue, content="b")
    assert key("Day", tue) != key("Week", tue) != key("Month", tue)
    # Month: one calendar from this Monday on (five weeks), so the days after it stay on the same one (Wave 17).
    assert key("Month", tue) == key("Month", date(2026, 12, 31)) == key("Month", date(2027, 1, 4))
    # A phone's list is as tall as it needs, and a frame takes its height only when it is drawn: new each time.
    assert key("Agenda", tue, phone=True) != key("Agenda", next_tue, phone=True)
    assert key("Agenda", tue, phone=True, content="a") != key("Agenda", tue, phone=True, content="b")
    assert all(k.endswith("-0") for k in (key("Week", tue), key("Month", tue), key("Agenda", tue, phone=True)))


def test_the_calendar_moves_to_the_days_on_screen_through_its_options(computer):
    """FullCalendar reads initialDate only when it is drawn; a calendar kept from run to run moves when its
    valid range (or Agenda's own days) changes. A work week is a week, so moved back it starts on that Monday."""
    from datetime import date, timedelta

    from roundup.views import calendar_view as cv

    from .test_calendar_view import FakeCtx
    tue = date(2026, 12, 15)
    for view, (start, end) in {"Day": ("2026-12-15", "2026-12-16"), "Work week": ("2026-12-14", "2026-12-19"),
                               "Week": ("2026-12-14", "2026-12-21"), "Agenda": ("2026-12-15", "2026-12-22")}.items():
        assert cv._options(FakeCtx(), view, tue)["validRange"] == {"start": start, "end": end}, view
    month = cv._options(FakeCtx(), "Month", tue)
    assert month["validRange"] == {"start": "2026-12-14", "end": "2027-01-18"}  # five weeks from this Monday
    assert month["views"]["workWeek"]["duration"] == {"weeks": 1}
    agenda = cv._options(FakeCtx(), "Agenda", tue + timedelta(days=3))["views"]["agenda"]
    assert agenda["visibleRange"] == {"start": "2026-12-18", "end": "2026-12-25"} and "duration" not in agenda


def test_paging_the_calendar_keeps_its_frame_and_its_download(monkeypatch, computer):
    from datetime import date

    from roundup.views import calendar_view as cv

    from .test_calendar_page import open_calendar
    calls = []
    real = cv.calendar

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(cv, "calendar", spy)
    at = open_calendar(monkeypatch)
    assert errors(at) == []
    before = [c for c in calls if c["key"].startswith("fc-")][-1]
    at.button(key="cal_next").click().run()
    assert errors(at) == []
    after = [c for c in calls if c["key"].startswith("fc-")][-1]
    assert after["key"] == before["key"]
    moved = date.fromisoformat(after["options"]["validRange"]["start"]) - \
        date.fromisoformat(before["options"]["validRange"]["start"])
    assert moved.days == 7
    # The download waits in a container (not st.empty(), which took the last run's button away at the start of
    # each run): at the end of the chips' row on a computer, at the end of the folded panel on a phone. The page
    # script measures the calendar's own box, never a frame that is still loading.
    source = (C.ROOT / "roundup" / "views" / "calendar_view.py").read_text(encoding="utf-8")
    assert 'slot = st.container(key="cal_download", width="content")' in source
    assert 'download_slot = st.container(key="cal_download")' in source
    assert not re.search(r"^[^#\n]*\bst\.empty\(\)", source, flags=re.M)  # only a comment names it
    script = ui._theme_marker()
    fit = script[script.index("function fit()"):script.index("window.addEventListener('resize', fit)")]
    assert "querySelector('.st-key-cal_frame')" in fit and "iframe" not in fit
    assert "if (!r.width && !r.height) return;" in fit


def test_the_strip_always_holds_its_links_place(monkeypatch):
    """A day with links (See conflicts) then a day without: the last day's links stayed until the run ended, so
    the strip changed height twice and the page under it moved twice. An empty slot now takes their place at once."""
    drawn = []
    monkeypatch.setattr(ui.st, "empty", lambda: drawn.append("empty"))
    monkeypatch.setattr(ui, "_strip", lambda ctx, page: False)
    ctx = type("Ctx", (), {"view": type("V", (), {"role": next(iter(ui.STRIP_ROLES))})()})()
    ui.attention_strip(ctx, next(iter(ui.STRIP_PAGES)))
    assert drawn == ["empty"]
    monkeypatch.setattr(ui, "_strip", lambda ctx, page: True)
    ui.attention_strip(ctx, next(iter(ui.STRIP_PAGES)))
    assert drawn == ["empty"]

# ---------------------------------------------------------------------------
# Lodge Turnovers on a phone: a room with nothing that day says so
# ---------------------------------------------------------------------------
def test_a_board_row_with_nothing_in_it_says_none_as_a_card(monkeypatch):
    """Drawn as cards (a phone, or a week board in a narrow frame), a row with nothing in any cell was a card with
    only its name ("Room 104"), and Turnovers' "Housekeeping can turn" row was such a card on every day."""
    from roundup.views import programs
    drawn = []
    monkeypatch.setattr(programs.st, "markdown", lambda body, **kw: drawn.append(body))
    programs._board("Room", ["Mon 12/14", "Tue 12/15"],
                    [("Room 104", ["", "<span class='rb-muted'>—</span>"]),
                     ("Room 105", ["<span class='rb-cell'>Turn</span>", ""])])
    assert "<tr class='rb-blank'><th scope='row' class='rb-name'>Room 104</th>" in drawn[0]
    assert "<tr class=''><th scope='row' class='rb-name'>Room 105</th>" in drawn[0]
    phone = re.sub(r"\s+", " ", ui.access.RESPONSIVE_CSS)
    assert '.rb-board tr.rb-blank::after { content: "None"; display: block;' in phone
    css = "\n".join(body for _, body in _calls(monkeypatch))
    assert 'content:"None"' in _one(css, ".rb-board-wrap:has(td[data-label]):has(thead th:nth-child(6)) "
                                         "tr.rb-blank::after", exact=True, at="@container rb-bd (max-width: 36rem)")


def test_turnovers_say_what_housekeeping_can_turn_once_not_on_every_day(monkeypatch):
    """Wave 20: Turnovers is one button a day (lb_turn_ahead_*) that opens its stays; what housekeeping can turn is
    said once, under them, never on each day."""
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"tab": "turnovers", "day": "2026-12-15"})
    assert errors(at) == []
    days = [str(b.label) for b in at.button if str(b.key or "").startswith("lb_turn_ahead_")]
    assert days and not any("Housekeeping can turn" in d for d in days)
    assert sum(str(c.value).startswith("Housekeeping can turn ") for c in at.caption) == 1


# ---------------------------------------------------------------------------
# Never the word "demo" on screen
# ---------------------------------------------------------------------------
def test_no_invented_name_says_demo():
    """Sample groups were "Demo Youth League", "Demo Rotary Club" and so on: on Home's rail, Calendar, Conflicts and
    the Time blocks grid. They are "Sample …" now (tests/test_sample_names.py), and a vehicle's trip still finds its
    group by name ("sample" is too common a word to match on)."""
    from roundup import groupsplan, rules
    sample = C.ROOT / "data" / "sample"
    files = [f for f in sample.rglob("*") if f.is_file() and f.suffix in (".csv", ".json", ".txt")]
    assert len(files) > 10
    for f in files:
        assert not re.search(r"\bdemo\b", f.read_text(encoding="utf-8"), re.I), f.name
    assert "sample" in rules._STOPWORDS and "sample" in groupsplan._STOP
    tv = (C.ROOT / "roundup" / "views" / "tv.py").read_text(encoding="utf-8")
    assert "demo clock" not in tv and "clock set to the sample day" not in tv  # the wall always shows now


# ---------------------------------------------------------------------------
# The Calendar's now line runs under the cards, never through their words
# ---------------------------------------------------------------------------
def test_the_now_line_runs_under_the_cards():
    """FullCalendar draws its now line over the events (z-index 4): the dashed line struck through a card's words
    ("⚠ Conflict" on the Vehicles card in Day and Week)."""
    from roundup.views import calendar_view as cv
    line = re.search(r"\.fc \.fc-timegrid-now-indicator-line \{([^}]*)\}", cv._css(ui.LIGHT)).group(1)
    assert "z-index: 2" in line and "dashed" in line


# ---------------------------------------------------------------------------
# A time, a date or a name never splits across two lines; no line starts with a dot
# ---------------------------------------------------------------------------
NB = "\u00a0"
WJ = "\u2060"  # ui.WJ
SPLIT = re.compile(r"\d [AP]M\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d|\d, \d{4}\b"
                   r"|\b[A-Z][a-z]+ [A-Z]\.(?![A-Za-z])| & | [·–] ")


def test_times_dates_and_names_keep_together():
    """Seen in the review: '12:45 / PM–2:00 PM', '9:30 / AM', 'Jan 11, / 2027', 'Harper / C.', '· 6 more kinds' at
    the start of a line, and 'Ski / & Snowboard'."""
    k = ui.keep_together
    assert k("Harper C. is booked 12:45 PM–2:00 PM") == f"Harper{NB}C. is booked 12:45{NB}PM–{WJ}2:00{NB}PM"
    # A range stays on one line too: seen on Home's "more on this day" pop-up as "(6:45 PM–" / "8:00 PM)." A word
    # joiner after the dash (no break on either side of it, nothing to see); once is enough.
    assert k("(6:45 PM–8:00 PM).") == f"(6:45{NB}PM–{WJ}8:00{NB}PM)." == k(k("(6:45 PM–8:00 PM)."))
    assert k("Dec 14–18") == f"Dec{NB}14–{WJ}18" and k("Ski–Snowboard") == "Ski–Snowboard"
    assert k("covers Dec 7 – Jan 11, 2027") == f"covers Dec{NB}7{NB}– Jan{NB}11,{NB}2027"
    assert k("Room double-booked (3) · Weekly hours (1) · 6 more kinds") == \
        f"Room double-booked (3){NB}· Weekly hours (1){NB}· 6 more kinds"
    assert k("Ski & Snowboard") == f"Ski{NB}&{NB}Snowboard" and k("Ski &amp; Snowboard") == f"Ski{NB}&amp;{NB}Snowboard"
    assert k("Thu Dec 17, 9:30 AM") == f"Thu{NB}Dec{NB}17, 9:30{NB}AM"
    # Hours stay with their h: seen in Conflicts' Ways to fix it as "has 16.8" / "h this week" (Wave 22).
    assert k("has 16.8 h this week") == f"has 16.8{NB}h this week" and k("8\u00be h") == f"8\u00be{NB}h"
    assert k("2 hikes") == "2 hikes"
    # The words still wrap between those; a date with a slash, a short pair and initials alone are left as they are.
    for kept in ("Sat 12/19", "AM/PM", "R&D", "K.G.", "a 2 AMP fuse", "Decided by: Program manager"):
        assert k(kept) == kept, kept


def _texts(at, *classes: str) -> list[str]:
    """The words (tags taken out) of every block on the page drawn with one of these classes."""
    return [re.sub(r"<[^>]+>", "", str(m.value)) for m in at.markdown if any(c in str(m.value) for c in classes)]


def test_home_and_conflicts_never_split_a_time_a_date_or_a_name(monkeypatch):
    at = run_page(monkeypatch, "home", PM)
    assert errors(at) == []
    texts = _texts(at, "rb-attn", "rb-todo", "rb-line")
    assert texts and [t for t in texts if SPLIT.search(t)] == []
    [meta] = [str(m.value) for m in at.markdown if "rb-meta-text" in str(m.value)]
    assert re.search(rf"covers \w{{3}}{NB}\d+{NB}– \w{{3}}{NB}\d+,{NB}\d{{4}}", meta)  # the header's dates
    from .test_conflicts_list import pin
    pin(monkeypatch)  # the sample's own week, so Conflicts has its hits to say
    at = run_page(monkeypatch, "conflicts", "Leadership")
    assert errors(at) == []
    texts = _texts(at, "rb-attn", "rb-check", "rb-alert", "rb-ok", "rb-cr-", "rb-cp-", "rb-cl-", "rb-way", "rb-bluf",
                   "rb-line", "rb-muted")
    assert len(texts) > 10 and [t for t in texts if SPLIT.search(t)] == []


def test_a_program_boards_cells_never_split_a_time_or_a_name(monkeypatch):
    """A booking on a week board gives its time in a narrow column ("9:00 AM – 10:30 AM" under its name): the line
    broke after "10:30", leaving "AM" alone at the start of the next."""
    seen = 0
    for cal in ("vehicles", "volunteers", "staff"):
        at = run_page(monkeypatch, "programs", PM, {"cal": cal, "day": "2026-12-08"})
        assert errors(at) == []
        boards = [str(m.value) for m in at.markdown if "rb-board" in str(m.value)]
        cells = [re.sub(r"<[^>]+>", "", re.sub(r"<span class='rb-sr'>.*?</span>", "", c))
                 for b in boards for c in re.findall(r'<button type="button" class="rb-cell.*?</button>', b, flags=re.S)]
        seen += sum(1 for c in cells if re.search(r"\d[AP]M|\d\u00a0[AP]M", c))
        assert [c for c in cells if SPLIT.search(c)] == [], cal
    assert seen > 0  # the boards did show times


# ---------------------------------------------------------------------------
# A page lands in place: the scroll bar's room and the attention strip's size from the start
# ---------------------------------------------------------------------------
def test_the_page_keeps_its_scroll_bars_room_from_the_start():
    """A page that grew taller than the window while it was drawn got its scroll bar part-way: the page lost 10px
    of width, a row of program chips wrapped again, and the board under it moved down a row."""
    assert "scrollbar-gutter: stable" in _one(ui._frame_css(), '[data-testid="stMain"]', exact=True)
    # The TV board never scrolls: it takes that room back, on the wall and in the Display role.
    from roundup.views import tv as tv_view
    for kiosk in (True, False):
        css = re.sub(r"</?style[^>]*>", "", tv_view.page_css(kiosk))
        assert "scrollbar-gutter: auto !important" in _one(css, '[data-testid="stMain"]', exact=True)


def test_the_attention_strip_has_its_size_before_the_main_styles_arrive(monkeypatch):
    """Drawn before the main styles, the strip's row of links was 20px taller until they arrived (the page under it
    moved up as it loaded, for every planning role). Its size is in the first block now; its colors still come with
    the main styles, which follow it and win."""
    frame = ui._frame_css()
    assert "margin:-.55rem 0 .55rem 0" in _one(frame, ".st-key-rb_strip_links", exact=True)
    assert "min-height:2.25rem !important" in _one(frame, ".st-key-rb_strip button", exact=True)
    strip = _one(frame, ".st-key-rb_strip", exact=True)
    assert "padding:.3rem .6rem" in strip and "border-left-width:6px" in strip
    assert "font-size:.9rem" in _one(frame, ".rb-strip", exact=True)
    # The same sizes as the main styles' rules (the last ones sent), so nothing moves when they arrive.
    css = "\n".join(body for _, body in _calls(monkeypatch))
    last = {sel: body for sel, body, at in _rules(css) if not at}
    assert "margin:-.55rem 0 .55rem 0" in last[".st-key-rb_strip_links"]
    assert "padding:.3rem .6rem" in last[".st-key-rb_strip"] and "border-left:6px" in last[".st-key-rb_strip"]
    assert "min-height:2.25rem !important" in last[".st-key-rb_strip button"]


def test_the_strip_links_hold_their_height_while_they_load():
    """Streamlit draws a page link once it has loaded its code, with a placeholder in its place until then. The
    placeholder is as tall as the link that replaces it: its line of text (1.72rem), 2px above and below, less the
    .375rem Streamlit takes back on each side, and at least 44px tall on a touch screen or with bigger targets (on
    a phone the row grew from 19px to 36px as the links arrived, and the page under it moved down)."""
    sel = '.st-key-rb_strip_links [data-testid="stSkeleton"]'
    rules = _rules(ui._frame_css())
    assert [b for s, b, at in rules if s == sel and not at] == ["height:1.22rem !important;"]
    touch = [b for s, b, at in rules if s == sel and at == "@media (pointer: coarse)"]
    assert touch == [f"height:calc(max({ui.access.TARGET_PX}px, 1.72rem) - .5rem) !important;"]
    # Bigger targets on a computer (a setting, so with the main styles), over the first block's plain height.
    big = [b for s, b, at in _rules(ui.access.TARGETS_CSS) if "rb_strip_links" in s and "stSkeleton" in s]
    assert big == [f"height: calc(max({ui.access.TARGET_PX}px, 1.72rem) - .5rem) !important;"]


# ---------------------------------------------------------------------------
# A Conflicts card's title sits as near its top as its sides
# ---------------------------------------------------------------------------
def test_a_cards_anchor_takes_no_room(monkeypatch):
    """The empty anchor "Fix first" jumps to spent the card's 1rem gap: the title sat 32px below the card's top
    edge, the sides 16px from the words."""
    css = "\n".join(body for _, body in _calls(monkeypatch))
    rule = _one(css, '[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] .rb-anchor)', exact=True)
    assert "position:absolute" in rule
    # Out of the flow, a full-width block reached from the card's left side past the page's edge, and the page
    # scrolled sideways (81px at 1366, the layout check's "sideways").
    assert "width:0 !important" in rule and "overflow:hidden" in rule


# ---------------------------------------------------------------------------
# Confirm and Can't make it: one height, side by side
# ---------------------------------------------------------------------------
def test_a_pop_overs_button_is_as_tall_as_the_button_beside_it():
    """On a phone "Confirm" was 44px tall and "Can't make it" (a pop-over) 40px, their tops 4px apart."""
    rules = _rules(ui.access.TARGETS_CSS)
    tall = [s for s, body, at in rules if not at and "min-height: 44px !important" in body]
    assert any('[data-testid="stPopoverButton"]' in s and ".stButton button" in s for s in tall)


# ---------------------------------------------------------------------------
# Program tabs fit one row; an orange edge on what needs something, in every color setting
# ---------------------------------------------------------------------------
def test_the_ski_tabs_have_short_names_and_old_links_still_open_them(monkeypatch):
    """At 1366 the Ski tabs wrapped, leaving "Salesforce match" alone on a second row."""
    from roundup.views import programs
    source = (C.ROOT / "roundup" / "views" / "programs.py").read_text(encoding="utf-8")
    assert '"Week at a glance"' not in source and '_role_tabs(ctx, ["Audit", "Day", "Week", "Season"' in source
    at = run_page(monkeypatch, "programs", PM, {"cal": "ski", "tab": "week-at-a-glance", "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_tab_ski"] == "Week" and programs._OLD_TABS["week-at-a-glance"] == "week"


def test_conflicts_program_lists_wrap_after_a_slash_never_inside_a_word(monkeypatch):
    """At 375px Conflicts' "Fix first" split "Camps/Community/Education" mid-word (layout check, Dec 21): the
    program lists on each row of the list and on the open conflict may now wrap after each slash, as every line of
    names does."""
    from .test_conflicts_list import pin
    pin(monkeypatch)  # the sample's own week, so Conflicts has its hits to list
    page = ""
    for role in ("Program manager", "Lodge & operations"):
        at = run_page(monkeypatch, "conflicts", role)
        assert errors(at) == []
        page += "\n".join(str(m.value) for m in at.markdown)
    parts = re.findall(r"<p class='rb-cr-2'>.*?</p>|<div class='rb-cp-meta'[^>]*>.*?</div>", page, flags=re.S)
    assert parts and any("/<wbr>" in p for p in parts)
    assert not any(re.search(r"[A-Za-z]{3}/(?!<wbr>)[A-Za-z]{3}", p) for p in parts)


def test_what_needs_something_has_an_orange_edge_in_every_setting(monkeypatch):
    """The Time blocks caption promises an orange edge on what needs something; it was as thin as a calendar's own
    edge, and high contrast (a 6px edge in the calendar's color on every cell) took it away."""
    # Every Time blocks cell that says it needs something carries the edge, a counted one ("7 sessions") too.
    # On a day of the sample with Equestrian lessons that need volunteers (today's date ran out of them).
    at = open_as(monkeypatch, "home", "Leadership", {"day": "2026-12-16"}, home_view="Time blocks")
    assert errors(at) == []
    [grid] = [str(m.value) for m in at.markdown if "rb-overlay" in str(m.value) and "<table" in str(m.value)]
    cells = re.findall(r'class="(rb-cell [^"]*)"[^>]*>(.*?)</button>', grid)
    needy = [cls for cls, inner in cells if re.search(r"<small>[^<]*\bneeds?\b", inner)]
    assert needy and all("rb-needs" in cls for cls in needy)
    css = "\n".join(body for _, body in _calls(monkeypatch))  # (after the page: this stands in for st.markdown)
    assert "border-left:6px solid var(--rb-accent)" in _one(css, ".rb-cell.rb-needs", exact=True)
    hc = [body for s, body, at in _rules(ui.access.HIGH_CONTRAST_CSS) if ".rb-cell.rb-needs" in s]
    assert hc and "border-left-color: var(--rb-accent) !important" in hc[0]
