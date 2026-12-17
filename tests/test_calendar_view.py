"""The Calendar page (roundup/views/calendar_view.py): cards that never tell their status by color alone,
the line under each day's name, the chips that count what is on screen, and the time grid's hours.

Invented data only. The clock is pinned: sample mode's "now" is 10 AM on the sample's own day."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import calendars, people, readiness, ui
from roundup import config as C
from roundup.access import Settings
from roundup.readiness import CANCELLED, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN
from roundup.views import calendar_view as cv

TUE = pd.Timestamp("2026-12-15")
MON, WED, SUN = date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 20)
WARN = "⚠︎"


@pytest.fixture(autouse=True)
def plain_settings(monkeypatch):
    """Default accessibility settings on a computer, whatever this machine's session holds."""
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")


class FakeCtx:
    """What the calendar reads from ui.Context, with invented people."""

    def __init__(self, conflicts=(), names_ok=False):
        self.conflict_ids = set(conflicts)
        self.volunteer_names_ok = names_ok
        self.roster = people.Roster(
            names={"s-sawyer": "Sawyer Tamarack", "v-robin": "Robin Example", "v-kit": "Kit Sample"},
            roles={"s-sawyer": "instructor", "v-robin": "volunteer", "v-kit": "volunteer"})
        self.snap = SimpleNamespace(mode="sample")
        self.default_day = TUE.date()

    def status(self, ev):
        return readiness.status_of(ev, {"v-robin", "v-kit"})


def ev(event_id="e1", hours=(9, 12), day=TUE, **kw):
    base = {"event_id": event_id, "cal": "ski", "source": "ski_schedule", "event_type": "individual lesson",
            "status": "confirmed", "title": "Ski lesson · J.Q.", "notes": "", "staff": ["s-sawyer"],
            "staff_roles": ["instructor"], "location": "McGrath Mountain Center", "all_day": False,
            "program_code": "SKI", "booked": None, "group_name": "",
            "start": day + pd.Timedelta(hours=hours[0]), "end": day + pd.Timedelta(hours=hours[1])}
    base.update(kw)
    return base


NOBODY = dict(staff=[], staff_roles=[], notes="NOT STAFFED: needs an instructor")
CASES = {READY: {}, NO_INSTRUCTOR: NOBODY, NEEDS: dict(notes="Volunteers: 2 needed"),
         UNKNOWN: dict(staff=[], staff_roles=[]), CANCELLED: dict(status="cancelled")}


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("view", list(cv.VIEWS))
@pytest.mark.parametrize("key", list(CASES))
def test_no_card_says_its_status_by_color_alone(view, key):
    ctx = FakeCtx(conflicts={"e1"})
    e = ev(**CASES[key])
    st_ = ctx.status(e)
    assert st_.key == key
    card = cv._fc_event(e, ctx, False, ui.LIGHT, view)
    # The status's mark and the conflict's mark are in the card's own text, whatever its colors.
    assert st_.icon in card["title"] and WARN in card["title"]
    if view != "Month":  # Month has room for one short line: the marks, then the program
        words = "NO INSTRUCTOR" if key == NO_INSTRUCTOR else st_.label
        assert words in card["title"] and f"{WARN} Conflict" in card["title"]
    assert f"rb-st-{key}" in card["classNames"] and "rb-conflict" in card["classNames"]


def test_week_cards_keep_the_ready_check():
    # A ready card says so in words too (the owner's never-color-alone ask beats a busy week).
    for view in ("Week", "Work week", "Day"):
        assert cv._fc_event(ev(), FakeCtx(), False, ui.LIGHT, view)["title"].startswith("✓ Ready")


def test_counted_blocks_say_their_problems_in_words():
    evs = [ev("a"), ev("b", **NOBODY), ev("c", **NOBODY), ev("d", notes="Volunteers: 1 more needed")]
    block = {"id": "grp-1", "cal": "ski", "start": evs[0]["start"], "end": evs[0]["end"], "events": evs}
    card = cv._fc_block(block, FakeCtx(conflicts={"a"}), False, ui.LIGHT)
    assert "✕ 2 no instructor" in card["title"] and "! 1 needs people" in card["title"]
    assert f"{WARN} Conflict" in card["title"] and "rb-st-no_instructor" in card["classNames"]


def test_week_hover_text_names_volunteers_only_where_allowed():
    e = ev(staff=["s-sawyer", "v-robin"], staff_roles=["instructor", "volunteer"])
    card = cv._fc_event(e, FakeCtx(names_ok=True), False, ui.LIGHT, "Week")
    assert "1 volunteer" in card["title"] and "Robin" not in card["title"]  # the card itself only counts
    assert cv._peek_class("e1") in card["classNames"]
    named = cv.peek_text(e, FakeCtx(names_ok=True))
    assert named.splitlines()[0] == "Ski & Snowboard · 9:00 AM–12:00 PM" and "1 volunteer: Robin E." in named
    counted = cv.peek_text(e, FakeCtx(names_ok=False))
    assert "1 volunteer" in counted and "Robin" not in counted
    css = cv._peeks_css([e], FakeCtx(names_ok=False), "Week", ui.LIGHT)
    assert cv._peek_class("e1") in css and "Robin" not in css
    assert cv._peeks_css([e], FakeCtx(), "Day", ui.LIGHT) == ""  # Day already says it all on the card


def test_hover_text_is_one_short_rule_per_card_and_never_on_cancelled_cards():
    css = cv._peeks_css([ev()], FakeCtx(), "Week", ui.LIGHT)
    assert f'.fc-timegrid-event.{cv._peek_class("e1")} {{ --rb-peek: "Ski & Snowboard' not in css  # escaped
    assert f'.fc-timegrid-event.{cv._peek_class("e1")} {{ --rb-peek: "Ski \\26 ' in css
    assert 'content: var(--rb-peek) / "";' in css  # drawn, not read out a second time
    # FullCalendar draws a focused card's overlay in the same spot: the hover text sizes itself instead.
    assert "right: auto; bottom: auto;" in css
    gone = ev("x", status="cancelled")
    assert not any(c.startswith("rb-pk-") for c in cv._fc_event(gone, FakeCtx(), False, ui.LIGHT, "Week")["classNames"])
    assert cv._peek_class("x") not in cv._peeks_css([gone], FakeCtx(), "Week", ui.LIGHT)


def test_hover_text_opens_upward_late_in_the_day():
    late = cv._fc_event(ev(hours=(16, 17)), FakeCtx(), False, ui.LIGHT, "Week", hours=(8, 18))
    early = cv._fc_event(ev(hours=(9, 10)), FakeCtx(), False, ui.LIGHT, "Week", hours=(8, 18))
    assert "rb-pk-up" in late["classNames"] and "rb-pk-up" not in early["classNames"]


def test_hover_text_cannot_break_out_of_its_style_sheet():
    out = cv.css_text('Pat\'s "group" </style> {x}; /* y */ \\ & z\nnext line')
    assert not any(ch in out for ch in "\"'<>{};*&/"), out
    assert out.endswith("\\A next line") and "Pat" in out and "group" in out


def test_cards_wrap_between_words_and_show_whole_lines():
    css = cv._spacing_css("Week")
    assert "hyphens: auto" not in css and "hyphens: manual" in css
    assert "max-height: max(var(--rb-lh), round(down, 100%, var(--rb-lh)))" in css
    assert ".fc-timegrid-event .fc-event-title::before { line-height: var(--rb-lh); }" in css
    fit = cv._spacing_css("Week", fit=True)
    assert "min-width: calc" not in fit and f"height: {cv.FIT_SLOT_EM}em" in fit


def test_a_short_card_keeps_its_program_and_status():
    css = cv._tag_css()
    assert ".fc-timegrid-event-short .fc-event-title::before { display: inline; }" in css
    for key in C.CALENDARS:
        assert f".fc-timegrid-event-short.rb-cal-{key} .fc-event-title::before" in css
    # The status is the card's first line, so it is what a one-line card shows after its program.
    short = cv._fc_event(ev(hours=(9, 9.5), notes="Volunteers: 1 more needed"), FakeCtx(), False, ui.LIGHT, "Week")
    assert short["title"].split(cv.LINE_BREAK)[0] == "! Needs 1 volunteer"
    opts = cv._options(FakeCtx(), "Week", TUE.date())
    assert opts["eventShortHeight"] > opts["eventMinHeight"] > 15  # room for two lines, and at least one


def test_red_orange_and_cancelled_cards_keep_their_calendar_bar():
    css = cv._bar_css(False, False, ui.LIGHT)
    for key in C.CALENDARS:
        bar = calendars.swatch(key)["bar"]
        assert (f".fc-event.rb-cal-{key}:is(.rb-st-no_instructor, .rb-st-needs, .rb-st-cancelled) "
                f"{{ border-left-color: {bar} !important; }}") in css
        assert f".fc .fc-list-event.rb-cal-{key} .fc-list-event-dot {{ border-color: {bar} !important; }}" in css


# ---------------------------------------------------------------------------
# The line under each day's name
# ---------------------------------------------------------------------------
def _week() -> list[dict]:
    return [ev("a"), ev("b", **NOBODY),
            ev("c", notes="Volunteers: 2 needed", staff=["s-sawyer", "v-robin"], staff_roles=["instructor", "volunteer"]),
            ev("van", event_type="vehicle", staff=[], staff_roles=[]),
            ev("gone", status="cancelled", **NOBODY),
            ev("w", day=TUE + pd.Timedelta(days=1), staff=["s-sawyer", "v-kit"], staff_roles=["instructor", "volunteer"]),
            ev("t", day=TUE + pd.Timedelta(days=2), staff=[], staff_roles=[])]


def test_day_lines_count_the_day_and_leave_out_zeros():
    lines = cv.day_lines(_week(), MON, SUN, FakeCtx(conflicts={"van"}))
    assert sorted(lines) == [MON + timedelta(days=i) for i in range(7)]
    tue = lines[TUE.date()]
    # Cancelled events need nothing, a van isn't a program (its conflict still counts), zeros are left out.
    assert tue.text == (f"3 programs · ✕ 1 no instructor · ! 1 needs people · {WARN} 1 with a conflict · "
                        "1 of 3 volunteers")
    assert tue.level == "red"
    assert tue.spoken == "3 programs, 1 no instructor, 1 needs people, 1 with a conflict, 1 of 3 volunteers"
    assert lines[WED].text == "1 program · ✓ All ready · 1 volunteer" and lines[WED].level == "ok"
    # Staffing nobody can vouch for is never called ready.
    assert lines[WED + timedelta(days=1)].text == "1 program · ? 1 staffing unknown"
    assert lines[WED + timedelta(days=1)].level == ""
    assert lines[MON].text == "" and lines[SUN].text == ""


def test_each_day_line_sits_under_its_own_day_name():
    lines = {TUE.date(): cv.DayLine(programs=14, red=2, needs=3, vols_have=18, vols_need=6), MON: cv.DayLine(),
             WED: cv.DayLine(programs=4), date(2026, 12, 17): cv.DayLine(programs=2, conflicts=1)}
    css = cv._day_lines_css(lines, ui.LIGHT, False, False)
    assert '[data-date="2026-12-15"]' in css and '[data-date="2026-12-14"]' not in css  # nothing on Monday
    # A line breaks only between its parts, after their dots.
    assert "14 programs · ✕ 2 no instructor" in css and "18 of 24 volunteers" in css
    # A screen reader hears the words without the marks.
    assert '/ "14 programs, 2 no instructor, 3 need people, 18 of 24 volunteers"' in css
    red = cv.day_bar("red", False, False, ui.LIGHT["card"])
    assert f"border-left-color: {red}; border-left-style: solid; color: {ui.LIGHT['ink']}; font-weight: 700;" in css
    assert "✓ All ready" in css  # a quiet day is said to be ready, in the quiet color
    assert f"border-left-style: dashed; color: {ui.LIGHT['ink']}" in css  # a conflict's bar is dashed, as on cards


# ---------------------------------------------------------------------------
# The chips above the calendar
# ---------------------------------------------------------------------------
def test_chips_count_what_is_on_screen():
    recs = [ev("a"), ev("a2"), ev("b", **NOBODY), ev("c", notes="Volunteers: 1 more needed"),
            ev("van", event_type="vehicle"), ev("x", status="cancelled")]
    counts = cv.chip_counts(recs, FakeCtx(conflicts={"b", "van"}))
    assert counts == {NO_INSTRUCTOR: 1, NEEDS: 1, "conflict": 2, READY: 2, UNKNOWN: 0, CANCELLED: 1}
    assert [cv.chip_phrase(k, n) for k, n in counts.items() if n] == [
        "✕ 1 no instructor", "! 1 needs people", f"{WARN} 2 with a conflict", "✓ 2 ready", "– 1 cancelled"]
    assert cv.chip_phrase(NEEDS, 3) == "! 3 need people" and cv.chip_phrase(UNKNOWN, 2) == "? 2 staffing unknown"


def test_picking_chips_shows_only_those_cards():
    ctx = FakeCtx(conflicts={"van"})
    frame = pd.DataFrame([ev("a"), ev("b", **NOBODY), ev("c", notes="Volunteers: 1 more needed"),
                          ev("van", event_type="vehicle")])
    assert list(cv.only(frame, {NO_INSTRUCTOR}, ctx)["event_id"]) == ["b"]
    assert list(cv.only(frame, {"conflict"}, ctx)["event_id"]) == ["van"]
    assert list(cv.only(frame, {NEEDS, READY}, ctx)["event_id"]) == ["a", "c"]  # any of the picked ones
    assert cv.only(frame, set(), ctx) is frame  # nothing picked: everything


def test_each_chip_looks_like_the_cards_it_counts():
    css = cv.legend_css([NO_INSTRUCTOR, "conflict", READY, CANCELLED])
    # Streamlit's pill buttons carry no id, so each chip is found by its place in the row.
    assert "[id" not in css
    assert (".st-key-cal_chips button:nth-of-type(1) { background: var(--st-no_instructor-fill) !important; "
            "color: var(--st-no_instructor-text) !important; border: 2px solid var(--st-no_instructor-border)") in css
    assert "button:nth-of-type(2) { background: var(--st-conflict-fill)" in css
    assert "2px dashed var(--st-conflict-border)" in css
    assert "button:nth-of-type(3) { background: var(--st-ready-fill)" in css and "2px solid var(--st-ready-border)" in css
    assert "button:nth-of-type(4) { background: var(--st-cancelled-fill)" in css
    assert "2px solid var(--st-cancelled-mark)" in css and "nth-of-type(5)" not in css
    assert "button[data-selected]" in css  # a picked chip gets a ring, not only a color
    assert set(cv.CHIP_LOOK) == set(cv.CHIPS)


def test_the_chips_replace_the_problems_only_switch_and_the_key():
    src = Path(cv.__file__).read_text(encoding="utf-8")
    assert "Problems only" not in src and 'popover("Key"' not in src and "Vols " not in src
    assert 'st.pills("Show only"' in src


# ---------------------------------------------------------------------------
# Hours, scale and the now line
# ---------------------------------------------------------------------------
def test_hours_fit_the_events_on_screen():
    assert cv.fit_hours([], MON, SUN) == cv.WORK_HOURS == (8, 17)  # the working day at least
    assert cv.fit_hours([ev("a", hours=(6.5, 9)), ev("b", hours=(16, 19.25))], MON, SUN) == (6, 20)
    assert cv.fit_hours([ev("n", hours=(22, 26))], MON, SUN) == (0, 24)  # runs past midnight
    assert cv.fit_hours([ev("m", hours=(20, 24))], MON, SUN) == (8, 24)  # ends at midnight
    assert cv.fit_hours([ev("x", hours=(5, 7), day=TUE + pd.Timedelta(days=14))], MON, SUN) == (8, 17)  # not shown
    assert cv.fit_hours([ev("d", hours=(0, 24), all_day=True)], MON, SUN) == (8, 17)  # above the grid


def test_scale_hours_and_a_spoken_now_line():
    ctx = FakeCtx()
    opts = cv._options(ctx, "Week", TUE.date(), scale="15 min", hours=(6, 20))
    assert (opts["slotDuration"], opts["slotMinTime"], opts["slotMaxTime"]) == ("00:15:00", "06:00:00", "20:00:00")
    assert opts["scrollTime"] == "09:00:00"  # today is in view: an hour before now (10 AM in the sample)
    assert opts["nowIndicatorContent"] == {"html": "<span class='rb-sr'>Now, 10:00 AM</span>"}
    assert opts["expandRows"] is False  # roomy rows scroll
    whole = cv._options(ctx, "Week", TUE.date(), scale="1 hour", hours=(0, 24))
    assert (whole["slotDuration"], whole["slotMinTime"], whole["slotMaxTime"]) == ("01:00:00", "00:00:00", "24:00:00")
    later = cv._options(ctx, "Week", TUE.date() + timedelta(days=14), hours=(7, 17))
    assert later["scrollTime"] == "07:00:00"  # today isn't in view: the top of the grid
    assert cv._options(ctx, "Week", TUE.date(), fit=True)["expandRows"] is True
    assert cv.now_label(pd.Timestamp("2026-12-15 13:05")) == "Now, 1:05 PM"
    assert "Agenda" in cv.AGENDA_HINT and "rb-sr" in cv.AGENDA_HINT  # screen readers are pointed to the list
    assert ".fc .fc-timegrid-now-indicator-arrow .rb-sr { display: none !important; }" in cv._css(ui.LIGHT)
