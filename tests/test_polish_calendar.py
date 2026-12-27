"""Polish for the Calendar page and the program boards' week (roundup/views/calendar_view.py, programs.py).

Nothing is cut, split inside a word or laid over something else: Month's one-line cards end in "…" and keep
their time whole, the time grid's "+2" has a lane of its own, Agenda's time wraps in a narrow frame, the line
under each day's name breaks between words, and the program week board keeps each day at least 9rem wide.
A click takes one run: the calendar, the small month and the program tables act in their callbacks (which run
before the page does), never with a second st.rerun().

Invented data only; page tests run the sample with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import functools
import re
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import ui
from roundup import config as C
from roundup.access import Settings
from roundup.views import calendar_view as cv
from roundup.views import programs

from .test_calendar_page import errors as cal_errors
from .test_calendar_page import open_calendar
from .test_calendar_view import TUE, FakeCtx
from .test_calendar_view import ev as card
from .test_pages import errors, run_page

DEC = date(2026, 12, 1)  # December 2026: five weeks on Month's grid, Mon Nov 30 to Sun Jan 3


@pytest.fixture(autouse=True)
def plain_settings(monkeypatch, tmp_path):
    """Default accessibility settings on a computer, whatever this machine's session holds; and never real
    data (data/raw/ is an empty folder)."""
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


@pytest.fixture
def state(monkeypatch):
    """A session's state as a plain dict, and st.rerun() made to fail: a click must never need a second run."""
    box: dict = {}
    monkeypatch.setattr(cv.st, "session_state", box)

    def no_rerun(*a, **k):
        raise AssertionError("a click took a second run (st.rerun)")

    monkeypatch.setattr(cv.st, "rerun", no_rerun)
    return box


def _click(event_id: str) -> dict:
    return {"callback": "eventClick", "eventClick": {"event": {"id": event_id}}}


# ---------------------------------------------------------------------------
# One run per click
# ---------------------------------------------------------------------------
def test_a_card_click_opens_details_and_a_fresh_calendar_in_its_callback(state):
    key = f"fc-Week-2026-12-15-0-abc-{ui.nonce('cal')}"
    state[key] = _click("e1")
    cv._clicked(key, {})
    assert state["_rb_dialog"] == {"ids": ["e1"], "page": cv.PAGE, "heading": ""}
    assert ui.nonce("cal") == 1  # the next run draws a fresh calendar, so the same card can be clicked again
    # Details closed, the same card clicked again on the fresh calendar: Details opens again.
    state.pop("_rb_dialog")
    again = f"fc-Week-2026-12-15-0-abc-{ui.nonce('cal')}"
    assert again != key
    state[again] = _click("e1")
    cv._clicked(again, {})
    assert state["_rb_dialog"]["ids"] == ["e1"] and ui.nonce("cal") == 2


def test_a_counted_block_or_a_days_chip_opens_its_list_in_the_callback(state):
    evs = [card("a"), card("b")]
    block = {"id": "grp-1", "cal": "ski", "start": evs[0]["start"], "end": evs[0]["end"], "events": evs}
    state["k"] = _click("grp-1")
    cv._clicked("k", {"grp-1": block})
    assert state["_rb_dialog"]["ids"] == ["a", "b"] and state["_rb_dialog"]["heading"] == cv._block_heading(block)


def test_a_day_clicked_in_month_opens_that_day_in_the_callback(state):
    state["k"] = {"callback": "dateClick", "dateClick": {"date": "2026-12-17T00:00:00Z"}}
    cv._clicked("k", {})
    assert state[ui.DAY_KEY] == date(2026, 12, 17) and state["cal_view"] == "Day" and ui.nonce("cal") == 1
    assert "_rb_dialog" not in state


def test_a_day_picked_in_the_small_month_goes_there_in_the_callback(state):
    state["m"] = {"callback": "dateClick", "dateClick": {"date": "2026-12-22"}}
    cv._mini_clicked("m")
    assert state[ui.DAY_KEY] == date(2026, 12, 22) and ui.nonce("mini") == 1
    state["m2"] = {"callback": "dateClick", "dateClick": {"date": "not a day"}}
    cv._mini_clicked("m2")
    assert state[ui.DAY_KEY] == date(2026, 12, 22) and ui.nonce("mini") == 1  # nothing changes


def test_the_page_hands_its_clicks_to_callbacks(monkeypatch):
    """The calendar and the small month are given on_change callbacks bound to their own keys."""
    calls = []
    real = cv.calendar

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(cv, "calendar", spy)
    at = open_calendar(monkeypatch, cal_side=True)
    assert cal_errors(at) == []
    main = [c for c in calls if c["key"].startswith("fc-")][-1]
    mini = [c for c in calls if c["key"].startswith("mini-")][-1]
    assert isinstance(main["on_change"], functools.partial) and main["on_change"].func is cv._clicked
    key, blocks = main["on_change"].args
    assert key == main["key"] and key.endswith("-0") and isinstance(blocks, dict)  # the nonce ends the key
    assert any(k.startswith("day-") for k in blocks)  # the days' "to fix" chips open their lists
    assert mini["on_change"].func is cv._mini_clicked and mini["on_change"].args == (mini["key"],)
    assert any(h.proto.body.startswith(cv.HOLD_CSS) for h in at.get("html"))


def test_a_calendar_drawn_again_keeps_its_box():
    """A new key draws a calendar in a new frame; until it is ready its box keeps its height, so the side
    panel under the small month (and the page under the calendar) doesn't jump up and back."""
    css = cv.HOLD_CSS
    assert f".st-key-cal_mini {{ min-height: {cv.MINI_HEIGHT}px; }}" in css
    assert ("@media (min-width: 768px) { .st-key-cal_frame { "
            "min-height: max(420px, calc(100dvh - var(--rb-cal-top, 300px) - 14px)); } }") in css


def test_the_program_tables_open_details_in_their_callbacks(state):
    state["ski-offers-0"] = {"selection": {"rows": [1], "columns": []}}
    programs._open_ticked("ski-offers-0", ["off-a", "off-b"], "skioffers")
    assert state["_rb_dialog"]["ids"] == ["off-b"] and ui.nonce("skioffers") == 1
    # The state may come as attributes too (Streamlit's own selection state).
    state.pop("_rb_dialog")
    state["school-term-0"] = SimpleNamespace(selection=SimpleNamespace(rows=[0]))
    programs._open_ticked("school-term-0", ["visit-1"], "schoolterm")
    assert state["_rb_dialog"]["ids"] == ["visit-1"] and ui.nonce("schoolterm") == 1
    # Nothing ticked (or a row that is no longer there): nothing opens.
    state.pop("_rb_dialog")
    state["ski-offers-1"] = {"selection": {"rows": []}}
    programs._open_ticked("ski-offers-1", ["off-a"], "skioffers")
    state["ski-offers-2"] = {"selection": {"rows": [5]}}
    programs._open_ticked("ski-offers-2", ["off-a"], "skioffers")
    assert "_rb_dialog" not in state and ui.nonce("skioffers") == 1


def test_a_ticked_ski_season_week_sets_the_day_in_its_callback(state):
    weeks = [date(2026, 12, 7), date(2026, 12, 14)]
    state["ski-season-0"] = {"selection": {"rows": [1]}}
    programs._week_ticked("ski-season-0", weeks)
    assert state[ui.DAY_KEY] == date(2026, 12, 14) and ui.nonce("skiseason") == 1


def test_no_program_table_asks_for_a_second_run():
    for fn in (programs._ski_bookings_week, programs._ski_season, programs.view_school):
        src = __import__("inspect").getsource(fn)
        assert "st.rerun" not in src and 'on_select="rerun"' not in src, fn.__name__
        assert "on_select=functools.partial(" in src, fn.__name__


# ---------------------------------------------------------------------------
# Month and the all-day row: nothing cut; Month's cards wrap, the all-day row's are one line
# ---------------------------------------------------------------------------
def test_month_cards_wrap_between_words_and_keep_their_time_whole():
    """A seventh of the width held no line like \"9 AM ✓ CY - Sample Rehab Partners\": it ended \"9 AM ✓ CY - Sa…\".
    Month's cards now run on as one short paragraph, broken between words, up to three lines."""
    css = cv._daygrid_css("Month")
    assert (".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-main-frame { display: -webkit-box; "
            "-webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; white-space: normal; }") in css
    assert (".fc .fc-dayGridMonth-view .fc-daygrid-event :is(.fc-event-time, .fc-event-title-container, "
            ".fc-event-title) { display: inline; white-space: normal; overflow: visible; overflow-wrap: normal; "
            "word-break: normal; }") in css
    # Month's paragraph comes after the all-day row's one-line rules, so it wins in Month.
    assert css.index("-webkit-line-clamp: 3") > css.index("white-space: nowrap; text-overflow: ellipsis")
    assert "-webkit-line-clamp" not in cv._daygrid_css("Week")
    assert (".fc .fc-daygrid-event .fc-event-title { display: block; max-width: 100%; overflow: hidden; "
            "white-space: nowrap; text-overflow: ellipsis; }") in css
    # The time is never squeezed (FullCalendar lets it shrink and cuts it): it keeps its width, in bold.
    assert ".fc .fc-daygrid-event .fc-event-time { flex: none; max-width: none; overflow: visible;" in css
    assert ".fc .fc-daygrid-event { container-type: inline-size; }" in css
    # A narrow card leaves out its time, then (each by its own width) its program; the status mark stays. The
    # rule that hides the time is as specific as the paragraph's rule above and after it: at 375 px the
    # paragraph's "display: inline" won, and "10:30 AM" ran past a 33px card.
    hide = (f"@container (max-width: {cv.LINE_NO_TIME_EM}em) {{ .fc .fc-dayGridMonth-view .fc-daygrid-event "
            ".fc-event-time { display: none; } }")
    assert hide in css and css.index(hide) > css.index(":is(.fc-event-time, ")
    # A time shown stays whole: "10:30 AM", never "10:30" on one line and "AM" on the next.
    whole = ".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-time { white-space: nowrap; }"
    assert whole in css and css.index(whole) > css.index(":is(.fc-event-time, ")
    for key in C.CALENDARS:
        assert re.search(rf"@container \(max-width: [\d.]+em\) {{ \.fc-dayGridMonth-view \.fc-daygrid-event\.rb-cal-{key} "
                         r"\.fc-event-title::before { content: none; } }", css), key
    # A day's "to fix" chip wraps between its words rather than end in "…".
    assert ".fc .fc-daygrid-event.rb-daycount .fc-event-title { white-space: normal; overflow-wrap: normal; }" in css
    assert cv._daygrid_css("Agenda") == ""


def test_the_all_day_row_behaves_as_month_without_a_time():
    css = cv._daygrid_css("Week")
    assert "text-overflow: ellipsis" in css and ".fc-dayGridMonth-view" not in css
    month, week = cv._daygrid_css("Month"), css
    wide = lambda text, key: float(re.search(rf"max-width: ([\d.]+)em\) {{ \.[\w-]+ \.fc-daygrid-event\.rb-cal-{key} ",
                                             text).group(1))
    # The all-day row has no time, so a program fits a narrower card there than in Month.
    assert wide(week, "rec") == pytest.approx(wide(month, "rec") - cv.LINE_TIME_EM)
    assert wide(month, "slcsd") > wide(month, "rec")  # "SCHOOL DISTRICT ·" needs more room than "REC ·"


def test_month_and_all_day_cards_get_hover_text_that_stays_on_screen():
    ctx = FakeCtx()
    first_week, last_week = card("top", day=pd.Timestamp("2026-12-02")), card("low", day=pd.Timestamp("2026-12-30"))
    allday = card("all", all_day=True, day=TUE, hours=(0, 24))
    top = cv._fc_event(first_week, ctx, False, ui.LIGHT, "Month", month=DEC)
    low = cv._fc_event(last_week, ctx, False, ui.LIGHT, "Month", month=DEC)
    assert cv._peek_class("top") in top["classNames"] and "rb-pk-up" not in top["classNames"]
    assert "rb-pk-up" in low["classNames"]  # Month's lower weeks open upward
    week_allday = cv._fc_event(allday, ctx, False, ui.LIGHT, "Week", hours=(6, 22))
    assert cv._peek_class("all") in week_allday["classNames"] and "rb-pk-up" not in week_allday["classNames"]
    css = cv._peeks_css([first_week, last_week], ctx, "Month", ui.LIGHT)
    assert f'.fc-daygrid-event.{cv._peek_class("top")} {{ --rb-peek: "Ski \\26 ' in css
    assert ('.fc-daygrid-event[class*="rb-pk-"]:hover::after { content: var(--rb-peek) / ""; position: absolute; '
            "top: calc(100% - 1px); right: auto; bottom: auto; left: 0;") in css
    assert '.fc-daygrid-event.rb-pk-up[class*="rb-pk-"]:hover::after { top: auto; bottom: calc(100% - 1px); }' in css
    assert ".fc-day-sun .fc-daygrid-event" in css  # the last days open to the left
    assert "focus" not in css
    # The all-day row's hover text opens over the hours, so that row no longer clips it.
    week_css = cv._peeks_css([allday], ctx, "Week", ui.LIGHT)
    assert ".fc .fc-timegrid .fc-scroller:has(> .fc-daygrid-body) { overflow: visible !important; }" in week_css
    assert f'.fc-daygrid-event.{cv._peek_class("all")} {{ --rb-peek:' in week_css
    # A cancelled card is dimmed, and gets no hover text anywhere.
    gone = card("gone", status="cancelled")
    assert cv._peeks_css([gone], ctx, "Month", ui.LIGHT) == ""


def test_the_hover_text_grows_with_the_text_size_and_keeps_to_half_the_calendar():
    css = cv._peeks_css([card()], FakeCtx(), "Week", ui.LIGHT)
    assert css.count("max-width: min(calc(17rem * var(--rb-text, 1)), 50vw);") == 2  # time grid and one-line cards
    assert "max-width: 17rem;" not in css
    assert "font-size: calc(.78rem * var(--rb-text, 1))" in css


def test_month_rows_count_only_the_weeks_that_touch_the_month():
    assert cv._month_row(date(2026, 11, 30), DEC) == (0, 5)  # December 2026 starts on a Tuesday
    assert cv._month_row(date(2026, 12, 31), DEC) == (4, 5)
    assert cv._month_row(date(2027, 2, 28), date(2027, 2, 1)) == (3, 4)  # Feb 2027: four weeks exactly


# ---------------------------------------------------------------------------
# The time grid: words whole, "+2" beside the cards
# ---------------------------------------------------------------------------
def test_time_grid_cards_never_split_a_word():
    css = cv._spacing_css("Week")
    rule = next(line for line in css.splitlines() if line.startswith(".fc-timegrid-event .fc-event-title, "))
    assert "overflow-wrap: normal" in rule and "word-break: normal" in rule and "hyphens: manual" in rule
    assert "text-overflow: ellipsis" in rule  # a word too long for a narrow card ends in "…"
    assert "break-word" not in css and "anywhere" not in css


def test_the_more_link_has_a_lane_of_its_own():
    css = cv._spacing_css("Week")
    assert f".fc .fc-timegrid-col-events:has(> .fc-timegrid-more-link) {{ margin-right: {cv.MORE_LANE}; }}" in css
    assert f"right: calc(-1 * {cv.MORE_LANE}) !important; width: calc({cv.MORE_LANE} - 2px);" in css
    assert "var(--rb-text, 1)" in cv.MORE_LANE  # the lane grows with the text


# ---------------------------------------------------------------------------
# Agenda, Month's names and "+3" on a phone
# ---------------------------------------------------------------------------
def test_agenda_lets_the_time_wrap_in_a_narrow_frame():
    css = cv._agenda_css(1.5)
    assert css.startswith("@media (max-width: 840px) {")  # wider with extra-large text
    assert ".fc .fc-list-table .fc-list-event-time { white-space: normal; text-wrap: balance;" in css
    assert cv._agenda_css(1.0).startswith("@media (max-width: 560px) {")


def test_month_on_a_phone_or_with_extra_large_text_uses_short_names(monkeypatch):
    opts = cv._options(FakeCtx(), "Month", TUE.date())
    assert opts["dayHeaderFormat"] == {"weekday": "short"} and opts["moreLinkText"] == "more"
    assert opts["views"]["dayGridMonth"]["eventTimeFormat"]["omitZeroMinute"] is True  # "9 AM"
    monkeypatch.setattr(ui, "settings", lambda: Settings(text="xlarge"))
    assert cv._options(FakeCtx(), "Month", TUE.date())["dayHeaderFormat"] == {"weekday": "narrow"}
    monkeypatch.setattr(ui, "settings", lambda: Settings(layout="phone"))
    phone = cv._options(FakeCtx(), "Month", TUE.date())
    assert phone["dayHeaderFormat"] == {"weekday": "narrow"} and phone["moreLinkText"] == ""
    assert cv._options(FakeCtx(), "Week", TUE.date())["dayHeaderFormat"]["weekday"] == "short"


def test_day_on_a_phone_puts_fewer_cards_side_by_side(monkeypatch):
    """A phone's one column: three cards across, two with larger text, so a card's time never shrinks to "1…"."""
    assert cv._options(FakeCtx(), "Day", TUE.date())["eventMaxStack"] == 4  # roomy, on a computer
    assert cv._options(FakeCtx(), "Day", TUE.date(), fit=True)["eventMaxStack"] == 5
    assert cv._options(FakeCtx(), "Week", TUE.date())["eventMaxStack"] == 2
    monkeypatch.setattr(ui, "settings", lambda: Settings(layout="phone"))
    assert cv._options(FakeCtx(), "Day", TUE.date())["eventMaxStack"] == 3
    monkeypatch.setattr(ui, "settings", lambda: Settings(layout="phone", text="xlarge"))
    assert cv._options(FakeCtx(), "Day", TUE.date())["eventMaxStack"] == 2
    assert cv._options(FakeCtx(), "Week", TUE.date())["eventMaxStack"] == 2


# ---------------------------------------------------------------------------
# The line under each day's name
# ---------------------------------------------------------------------------
def test_day_lines_hold_a_mark_its_number_and_the_next_word_together():
    nb = "\u00a0"
    assert cv._nbsp("14 lessons · ✕ 2 need an instructor · 18 of 24 volunteers") == (
        f"14{nb}lessons{nb}· ✕{nb}2{nb}need an instructor{nb}· 18{nb}of 24 volunteers")
    assert cv._nbsp("1 lesson · ✓ All ready") == f"1{nb}lesson{nb}· ✓{nb}All ready"
    css = cv._day_lines_css({TUE.date(): cv.DayLine(lessons=3, red=1)}, ui.LIGHT, False, False)
    assert "overflow-wrap: normal; word-break: normal;" in css.splitlines()[0]


# ---------------------------------------------------------------------------
# The program boards' week
# ---------------------------------------------------------------------------
def test_a_week_card_keeps_its_time_whole(monkeypatch):
    monkeypatch.setattr(programs.ui, "glance", lambda ev, ctx, style="md": "")  # who's on it: not what's tested
    ev = {"all_day": False, "start": pd.Timestamp("2026-12-15 10:30"), "title": "AR - Sample Group",
          "status": "confirmed", "staff_expected": None, "staff_assigned": None}
    assert programs._card_label(ev, SimpleNamespace()) == "**10:30\u00a0AM** AR - Sample Group"
    assert programs._card_label({**ev, "all_day": True}, SimpleNamespace()) == "**All\u00a0day** AR - Sample Group"


def test_the_week_board_keeps_days_wide_and_words_whole():
    css = programs.WEEK_CSS
    assert ".st-key-rb_week_days { container-type: inline-size; }" in css
    assert "grid-template-columns: repeat(7, minmax(0, 1fr))" in css
    for width, across in ((f"{programs.WEEK_7_REM}rem", "repeat(4, minmax(0, 1fr))"),
                          (f"{programs.WEEK_4_REM}rem", "repeat(2, minmax(0, 1fr))"),
                          (f"{programs.WEEK_2_REM}rem", "minmax(0, 1fr)")):
        assert re.search(rf"@container \(max-width: {re.escape(width)}\) {{ [^}}]*grid-template-columns: "
                         rf"{re.escape(across)}; }} }}", css), width
    assert "overflow-wrap: normal !important; word-break: normal !important;" in css
    assert ".st-key-rb_week .rb-dayhead { flex-wrap: wrap;" in css
    assert ".st-key-rb_week .rb-dayhead .rb-muted, .st-key-rb_week .rb-empty { white-space: nowrap; }" in css
    # Things running this week: tiles of one height a row (a grid that stretches them).
    assert ".st-key-rb_week_span { display: grid !important;" in css and "align-items: stretch" in css
    assert ".st-key-rb_week_span [data-testid=\"stButton\"] button { height: 100%; }" in css


def test_a_ski_days_short_line_wraps_its_counts_instead_of_cutting_them():
    """'! PM: 2 booked in Salesforce, not on the sheet' wraps inside its button, never ending in '…'."""
    css = programs.SHORT_STRIP_CSS
    assert '[class*="st-key-rb_strip_ski_"] button div, [class*="st-key-rb_strip_ski_"] button p' in css
    assert "white-space: normal !important; overflow: visible !important; text-overflow: clip !important;" in css
    assert "overflow-wrap: normal !important; word-break: normal !important;" in css


def test_the_week_board_draws_in_its_own_box(monkeypatch):
    at = run_page(monkeypatch, "programs", role="leadership", query={"cal": "rec"})
    assert errors(at) == []
    assert any("st-key-rb_week_days" in h.proto.body for h in at.get("html"))
    toggles = {t.key for t in at.toggle}
    assert {"prog_shifts_rec", "prog_cancelled_rec"} <= toggles
